"""fal.ai queue API. Model input field names come from the registry entry, so new endpoints need no code."""
import base64
import os
import time

from .. import config
from .base import ProviderError, download, mime, request

QUEUE = os.environ.get("FRAMEFORGE_FAL_QUEUE", "https://queue.fal.run/")
STORAGE = os.environ.get("FRAMEFORGE_FAL_STORAGE", "https://rest.alpha.fal.ai/storage/upload/initiate?storage_type=fal-cdn-v3")


def _upload(path, auth):
    try:
        slot = request("POST", STORAGE, auth, {"file_name": os.path.basename(path), "content_type": mime(path)})
        with open(path, "rb") as f:
            request("PUT", slot["upload_url"], {"Content-Type": mime(path)}, f.read(), timeout=600, raw=True)
        return slot["file_url"]
    except (ProviderError, KeyError):
        if os.path.getsize(path) > 12 * 1024 * 1024:
            raise
        with open(path, "rb") as f:   # small files can travel inline
            return "data:%s;base64,%s" % (mime(path), base64.b64encode(f.read()).decode())


def build_payload(model, inputs, urls):
    """urls: {'images': [...], 'mask': str|None, 'videos': [...]} already uploaded."""
    m = model.get("inputs", {})
    p = dict(model.get("defaults", {}))
    p.update({k: v for k, v in (inputs.get("params") or {}).items() if v not in ("", None)})
    if inputs.get("prompt") and "prompt" in m:
        p[m["prompt"]] = inputs["prompt"]
    if urls["images"]:
        if "images" in m:
            p[m["images"]] = urls["images"]
        elif "image" in m:
            p[m["image"]] = urls["images"][0]
    if urls.get("mask") and "mask" in m:
        p[m["mask"]] = urls["mask"]
    if urls["videos"]:
        if "videos" in m:
            p[m["videos"]] = urls["videos"]
        elif "video" in m:
            p[m["video"]] = urls["videos"][0]
    return p


def find_urls(node, out=None):
    out = [] if out is None else out
    if isinstance(node, dict):
        u = node.get("url")
        if isinstance(u, str) and u.startswith(("http://", "https://", "data:")):
            out.append(u)
        for v in node.values():
            find_urls(v, out)
    elif isinstance(node, list):
        for v in node:
            find_urls(v, out)
    return out


def run(app, model, inputs, out_dir, progress):
    key = config.key(app.cfg, "fal")
    if not key:
        raise ProviderError("No fal.ai API key. Add one in Settings (or set FAL_KEY).")
    auth = {"Authorization": "Key " + key}
    progress("uploading inputs")
    urls = {"images": [_upload(p, auth) for p in inputs.get("images", [])],
            "mask": _upload(inputs["mask"], auth) if inputs.get("mask") else None,
            "videos": [_upload(p, auth) for p in inputs.get("videos", [])]}
    job = request("POST", QUEUE + model["endpoint"], auth, build_payload(model, inputs, urls))
    status_url, response_url = job.get("status_url"), job.get("response_url")
    if not status_url or not response_url:
        raise ProviderError("fal did not return a queue ticket: %s" % str(job)[:300])
    waited, delay = 0.0, 1.0
    while True:
        st = request("GET", status_url, auth)
        state = st.get("status")
        if state == "COMPLETED":
            break
        if state not in ("IN_QUEUE", "IN_PROGRESS"):
            raise ProviderError("fal job ended as %s: %s" % (state, str(st)[:300]))
        pos = st.get("queue_position")
        progress("queued (position %s)" % pos if state == "IN_QUEUE" and pos is not None else state.lower().replace("_", " "))
        if waited > 3600:
            raise ProviderError("fal job timed out after an hour")
        time.sleep(delay)
        waited += delay
        delay = min(delay * 1.4, 6.0)
    result = request("GET", response_url, auth)
    found = find_urls(result)
    if not found:
        raise ProviderError("fal returned no media: %s" % str(result)[:300])
    progress("downloading result")
    outs = []
    for u in found:
        if u.startswith("data:"):
            head, _, b64 = u.partition(",")
            ext = head.split("/")[-1].split(";")[0] or "png"
            dest = os.path.join(out_dir, "%s.%s" % (os.urandom(6).hex(), ext))
            with open(dest, "wb") as f:
                f.write(base64.b64decode(b64))
            outs.append(dest)
        else:
            outs.append(download(u, out_dir))
    return outs
