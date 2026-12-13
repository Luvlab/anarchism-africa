"""Offline stand-in used by --mock and the tests: returns a flat teal image the size of the input."""
import shutil
import time

from .. import media
from .base import new_path


def run(app, model, inputs, out_dir, progress):
    progress("mock generating")
    time.sleep(0.2)
    if model.get("kind") == "video":
        dest = new_path(out_dir, "mp4")
        if inputs.get("videos"):
            shutil.copyfile(inputs["videos"][0], dest)
        else:
            with open(dest, "wb") as f:
                f.write(b"mock video")
        return [dest]
    size = media.png_size(inputs["images"][0]) if inputs.get("images") else None
    w, h = size or (512, 512)
    row = bytes((20, 200, 180)) * w
    return [media.write_png(new_path(out_dir, "png"), w, h, lambda y: row)]
