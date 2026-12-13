"""Prompt assistant: Claude turns a rough instruction (plus the frame) into a precise model prompt.

Uses plain HTTPS because Resolve and Blender embed their own Python without the anthropic package.
"""
import shutil
import subprocess

from . import config
from .providers.base import ProviderError, request

API = "https://api.anthropic.com/v1/messages"
SYSTEM = (
    "You write prompts for generative image-editing and video models used for VFX shot work. "
    "Given the artist's rough instruction, the task type, and usually the frame being edited, write one prompt "
    "the model can follow exactly. Describe what you see only as far as needed to anchor the edit: name the target by "
    "its position and appearance, state what must stay untouched, and ask for matching lighting direction, shadows, "
    "reflections, lens, grain and perspective. For video prompts, describe camera motion and timing in seconds and say "
    "which reference supplies the look and which supplies the motion. Keep it under 120 words. "
    "Reply with the prompt text only, no preamble and no quotation marks."
)
TASKS = {
    "remove": "Remove something and rebuild the background behind it.",
    "change": "Replace or restyle the selected object.",
    "add": "Add a new element into the scene so it sits naturally.",
    "relight": "Relight the whole frame without changing its content.",
    "free": "General image edit.",
    "video": "Animate a still (look reference) using a clip (motion and camera reference).",
}


def _auth(cfg):
    key = config.key(cfg, "anthropic")
    if key:
        return {"x-api-key": key}
    ant = shutil.which("ant")
    if ant:  # browser sign-in from `ant auth login`
        try:
            tok = subprocess.run([ant, "auth", "print-credentials", "--access-token"], capture_output=True, text=True, timeout=20).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            tok = ""
        if tok:
            return {"Authorization": "Bearer " + tok}
    raise ProviderError("Prompt assistant needs Claude credentials: run `ant auth login`, or add an Anthropic API key in Settings.")


def expand(app, prompt, mode="free", image_b64=None, media_type="image/jpeg"):
    content = []
    if image_b64:
        content.append({"type": "image", "source": {"type": "base64", "media_type": media_type, "data": image_b64}})
    content.append({"type": "text", "text": "Task: %s\nArtist's instruction: %s" % (TASKS.get(mode, TASKS["free"]), prompt.strip() or "(none given; infer a sensible edit)")})
    headers = dict(_auth(app.cfg))
    headers.update({"anthropic-version": "2023-06-01", "anthropic-beta": "server-side-fallback-2026-07-01"})
    res = request("POST", API, headers, {
        "model": app.cfg.get("assistant_model") or "claude-opus-5-5",
        "max_tokens": 8000,
        "output_config": {"effort": "low"},
        "fallbacks": "default",
        "system": SYSTEM,
        "messages": [{"role": "user", "content": content}],
    }, timeout=180)
    if res.get("stop_reason") == "refusal":
        raise ProviderError("The assistant declined this request.")
    text = "".join(b.get("text", "") for b in res.get("content", []) if b.get("type") == "text").strip()
    if not text:
        raise ProviderError("The assistant returned no text (stop reason: %s)." % res.get("stop_reason"))
    return text
