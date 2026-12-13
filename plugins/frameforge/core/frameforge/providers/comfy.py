"""Local ComfyUI. Point a model at a workflow saved with "Save (API format)" whose inputs use the
placeholders {{prompt}}, {{image}}, {{image2}}, {{mask}}, {{video}}; they are replaced before queueing."""
import json
import os
import time
import urllib.parse
import uuid

from .base import ProviderError, mime, new_path, request


def _upload(base, path):
    boundary = uuid.uuid4().hex
    with open(path, "rb") as f:
        blob = f.read()
    body = (("--%s\r\nContent-Disposition: form-data; name=\"image\"; filename=\"%s\"\r\nContent-Type: %s\r\n\r\n"
             % (boundary, os.path.basename(path), mime(path))).encode() + blob
            + ("\r\n--%s\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n--%s--\r\n" % (boundary, boundary)).encode())
    res = request("POST", base + "/upload/image", {"Content-Type": "multipart/form-data; boundary=" + boundary}, body)
    return (res.get("subfolder") + "/" if res.get("subfolder") else "") + res["name"]


def _fill(node, values):
    if isinstance(node, dict):
        return {k: _fill(v, values) for k, v in node.items()}
    if isinstance(node, list):
        return [_fill(v, values) for v in node]
    if isinstance(node, str):
        for k, v in values.items():
            node = node.replace("{{%s}}" % k, v)
    return node


def run(app, model, inputs, out_dir, progress):
    base = (app.cfg.get("comfy_url") or "http://127.0.0.1:8188").rstrip("/")
    wf_path = (app.cfg.get("comfy_workflows") or {}).get(model["id"])
    if not wf_path or not os.path.isfile(os.path.expanduser(wf_path)):
        raise ProviderError("No ComfyUI workflow set for '%s'. Add its API-format JSON path in Settings." % model["id"])
    with open(os.path.expanduser(wf_path)) as f:
        workflow = json.load(f)
    progress("uploading to ComfyUI")
    values = {"prompt": inputs.get("prompt") or ""}
    for i, p in enumerate(inputs.get("images", [])):
        values["image" if i == 0 else "image%d" % (i + 1)] = _upload(base, p)
    if inputs.get("mask"):
        values["mask"] = _upload(base, inputs["mask"])
    if inputs.get("videos"):
        values["video"] = _upload(base, inputs["videos"][0])
    pid = request("POST", base + "/prompt", None, {"prompt": _fill(workflow, values), "client_id": uuid.uuid4().hex})["prompt_id"]
    start = time.time()
    while True:
        hist = request("GET", base + "/history/" + pid).get(pid)
        if hist and (hist.get("outputs") or (hist.get("status") or {}).get("completed")):
            break
        if time.time() - start > 3600:
            raise ProviderError("ComfyUI job timed out")
        progress("ComfyUI running")
        time.sleep(1.5)
    outs = []
    for node in (hist.get("outputs") or {}).values():
        for kind in ("images", "gifs", "videos"):
            for item in node.get(kind, []):
                q = urllib.parse.urlencode({"filename": item["filename"], "subfolder": item.get("subfolder", ""), "type": item.get("type", "output")})
                data, _ = request("GET", base + "/view?" + q, raw=True, timeout=600)
                dest = new_path(out_dir, os.path.splitext(item["filename"])[1] or "png")
                with open(dest, "wb") as f:
                    f.write(data)
                outs.append(dest)
    if not outs:
        raise ProviderError("ComfyUI finished without saved outputs. Does the workflow end in a Save node?")
    return outs
