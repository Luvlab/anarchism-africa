import json
import os
from pathlib import Path

ENV_KEYS = {"fal": "FAL_KEY", "anthropic": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY"}
DEFAULTS = {
    "keys": {},
    "comfy_url": "http://127.0.0.1:8188",
    "comfy_workflows": {},      # model id -> path of a workflow exported with "Save (API format)"
    "assistant_model": "claude-opus-5-5",
    "custom_models": [],
    "port": 47821,
}


def home():
    p = Path(os.environ.get("FRAMEFORGE_HOME") or Path.home() / ".frameforge")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _write_private(path, text):
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    try:
        os.chmod(str(path), 0o600)
    except OSError:
        pass


def load():
    cfg = json.loads(json.dumps(DEFAULTS))
    f = home() / "config.json"
    if f.exists():
        try:
            cfg.update(json.loads(f.read_text()))
        except ValueError:
            pass
    return cfg


def save(cfg):
    _write_private(home() / "config.json", json.dumps(cfg, indent=2))


def key(cfg, name):
    return os.environ.get(ENV_KEYS.get(name, "")) or cfg.get("keys", {}).get(name) or ""


def public(cfg):
    """Config as shown to the UI: keys are reported as present/absent, never echoed."""
    out = {k: v for k, v in cfg.items() if k != "keys"}
    out["keys"] = {n: bool(key(cfg, n)) for n in ENV_KEYS}
    return out


def update(cfg, patch):
    for k, v in (patch.get("keys") or {}).items():
        if k in ENV_KEYS and isinstance(v, str):
            if v:
                cfg.setdefault("keys", {})[k] = v.strip()
            else:
                cfg.get("keys", {}).pop(k, None)
    for k in ("comfy_url", "comfy_workflows", "assistant_model", "custom_models"):
        if k in patch:
            cfg[k] = patch[k]
    save(cfg)
    return cfg
