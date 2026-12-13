from . import comfy, fal, gemini, mock
from .base import ProviderError

REGISTRY = {"fal": fal, "gemini": gemini, "comfy": comfy, "mock": mock}


def get(name):
    if name not in REGISTRY:
        raise ProviderError("Unknown provider '%s'" % name)
    return REGISTRY[name]
