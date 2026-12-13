"""Google Generative Language API, for people who would rather use a Gemini key directly."""
import base64

from .. import config
from .base import ProviderError, mime, new_path, request

BASE = "https://generativelanguage.googleapis.com/v1beta/models/"


def run(app, model, inputs, out_dir, progress):
    key = config.key(app.cfg, "gemini")
    if not key:
        raise ProviderError("No Gemini API key. Add one in Settings (or set GEMINI_API_KEY).")
    parts = [{"text": inputs.get("prompt") or "Edit this image."}]
    for p in inputs.get("images", []):
        with open(p, "rb") as f:
            parts.append({"inline_data": {"mime_type": mime(p), "data": base64.b64encode(f.read()).decode()}})
    progress("generating")
    res = request("POST", BASE + model["endpoint"] + ":generateContent", {"x-goog-api-key": key},
                  {"contents": [{"parts": parts}]}, timeout=600)
    outs = []
    for cand in res.get("candidates", []):
        for part in (cand.get("content") or {}).get("parts", []):
            blob = part.get("inlineData") or part.get("inline_data")
            if blob and blob.get("data"):
                ext = (blob.get("mimeType") or blob.get("mime_type") or "image/png").split("/")[-1]
                dest = new_path(out_dir, ext)
                with open(dest, "wb") as f:
                    f.write(base64.b64decode(blob["data"]))
                outs.append(dest)
    if not outs:
        raise ProviderError("Gemini returned no image: %s" % str(res)[:300])
    return outs
