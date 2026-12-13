import json
import mimetypes
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid


class ProviderError(Exception):
    pass


def request(method, url, headers=None, body=None, timeout=120, raw=False):
    data = body
    headers = dict(headers or {})
    if body is not None and not isinstance(body, (bytes, bytearray)):
        data = json.dumps(body).encode()
        headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = r.read()
            ctype = r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:600]
        raise ProviderError("%s %s -> HTTP %s: %s" % (method, url.split("?")[0], e.code, detail))
    except (urllib.error.URLError, OSError) as e:
        raise ProviderError("%s %s failed: %s" % (method, url.split("?")[0], e))
    if raw:
        return payload, ctype
    try:
        return json.loads(payload or b"{}")
    except ValueError:
        raise ProviderError("Non-JSON reply from %s" % url.split("?")[0])


def mime(path):
    return mimetypes.guess_type(path)[0] or "application/octet-stream"


def new_path(out_dir, ext):
    return os.path.join(out_dir, uuid.uuid4().hex[:12] + "." + ext.lstrip(".").lower())


def download(url, out_dir, headers=None):
    data, ctype = request("GET", url, headers=headers, raw=True, timeout=600)
    ext = os.path.splitext(urllib.parse.urlparse(url).path)[1].lstrip(".").lower()
    if not ext or len(ext) > 5:
        ext = (mimetypes.guess_extension(ctype.split(";")[0].strip()) or ".bin").lstrip(".")
    ext = {"jpe": "jpg", "jpeg": "jpg"}.get(ext, ext)
    dest = new_path(out_dir, ext)
    with open(dest, "wb") as f:
        f.write(data)
    return dest
