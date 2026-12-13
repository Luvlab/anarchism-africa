"""Run inside Blender:  blender -b --factory-startup --python tests/blender_smoke.py
Builds the add-on zip, loads it the way Blender would, and drives the host through the panel's HTTP API."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.request
import zipfile

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["FRAMEFORGE_HOME"] = tempfile.mkdtemp(prefix="ffhome-")
sys.path.insert(0, ROOT)
import install                                                   # noqa: E402

pkg_dir = tempfile.mkdtemp(prefix="ffaddon-")
with zipfile.ZipFile(install.build_blender()) as z:
    z.extractall(os.path.join(pkg_dir, "frameforge_blender"))
sys.path.insert(0, pkg_dir)
import frameforge_blender as addon                               # noqa: E402

addon.register()
assert hasattr(bpy.ops.frameforge, "open"), "operator not registered"
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.samples = 1
scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = 96, 54, 100
before = (scene.render.filepath, scene.render.image_settings.file_format)

app = addon.start(open_browser=False)
results = {}


def client():
    def call(path, body=None):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (app.port, path), headers={"X-FF-Token": app.token, "Content-Type": "application/json"},
                                     data=json.dumps(body).encode() if body is not None else None)
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read())
    try:
        results["state"] = call("/api/state")
        frame = call("/api/capture", {"source": "render"})["asset"]
        results["frame"] = frame
        results["import"] = call("/api/import", {"asset": frame, "placement": "vse_above"})
        results["diff"] = call("/api/verify", {"asset": frame, "mode": "vse_diff"})
        results["camera"] = call("/api/import", {"asset": frame, "placement": "camera_bg"})
        results["image"] = call("/api/import", {"asset": frame, "placement": "image_editor"})
        if results["clip"]:
            results["motion"] = call("/api/motion_ref", {"source": "vse_strip"})
    except Exception as e:
        results["error"] = repr(e)
    results["done"] = True


from frameforge_blender.frameforge import media                  # noqa: E402
results["clip"] = False
if media.tool("ffmpeg"):
    clip = os.path.join(pkg_dir, "clip.mp4")
    subprocess.run([media.tool("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=2", "-pix_fmt", "yuv420p", clip], check=True)
    se = scene.sequence_editor_create()
    strips = se.strips if hasattr(se, "strips") else se.sequences
    se.active_strip = strips.new_movie("plate", clip, 1, 1)
    results["clip"] = True

threading.Thread(target=client, daemon=True).start()
while not results.get("done"):                                   # background mode has no event loop, so pump by hand
    app.dispatcher.pump(0.1)

assert "error" not in results, results["error"]
assert results["state"]["host"]["name"] == "Blender"
png = app.assets.path(results["frame"])
assert media.png_size(png) == (96, 54), media.png_size(png)
assert (scene.render.filepath, scene.render.image_settings.file_format) == before, "render settings were not restored"
se = scene.sequence_editor
strips = list(se.strips if hasattr(se, "strips") else se.sequences)
ff = [s for s in strips if s.name.startswith("FF ")]
assert len(ff) == 1 and ff[0].blend_type == "DIFFERENCE", [(s.name, s.blend_type) for s in strips]
if results["clip"]:
    plate = next(s for s in strips if s.name == "plate")
    assert ff[0].channel == 2 and addon._start(ff[0]) == 1 and addon._length(ff[0]) == addon._length(plate) == 48, (ff[0].channel, addon._start(ff[0]), addon._length(ff[0]), addon._length(plate))
    assert results["motion"]["info"]["height"] == 180, results["motion"]
assert scene.camera.data.background_images and scene.camera.data.show_background_images
addon.unregister()
assert addon._app is None
print("BLENDER SMOKE OK:", bpy.app.version_string, {k: v.get("message") for k, v in results.items() if isinstance(v, dict) and "message" in v})
