# SPDX-License-Identifier: GPL-3.0-or-later
"""FrameForge for Blender: opens the FrameForge panel and bridges it to the current scene."""
bl_info = {
    "name": "FrameForge",
    "author": "FrameForge",
    "version": (0, 1, 0),
    "blender": (4, 2, 0),
    "location": "Sidebar (N) > FrameForge, in the 3D Viewport, Sequencer and Image Editor",
    "description": "Non-destructive AI frame edits, relighting and still-to-video",
    "category": "Render",
}

import contextlib
import os
import sys
import time
import webbrowser

import bpy

try:                                    # packaged add-on: the engine is vendored next to this file
    from .frameforge import server as ff_server
    from .frameforge.core import App
    from .frameforge.host import Host
except ImportError:                     # running from the source tree
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "core"))
    from frameforge import server as ff_server
    from frameforge.core import App
    from frameforge.host import Host

VIDEO_EXT = (".mp4", ".mov", ".webm", ".mkv", ".avi")
_app = None


def _strips(scene, create=False):
    se = scene.sequence_editor_create() if create else scene.sequence_editor
    if not se:
        return None, None
    return se, (se.strips if hasattr(se, "strips") else se.sequences)


def _first(s, *names):
    """Strip timing under its Blender 5.x name, falling back to the pre-5 name."""
    for n in names:
        if hasattr(s, n):
            return getattr(s, n)
    return 0


def _start(s):
    return _first(s, "left_handle", "frame_final_start")


def _end(s):
    return _first(s, "right_handle", "frame_final_end")


def _length(s):
    return _end(s) - _start(s)


def _strip_path(s):
    if s.type == "MOVIE":
        return bpy.path.abspath(s.filepath)
    if s.type == "IMAGE" and s.elements:
        return os.path.join(bpy.path.abspath(s.directory), s.elements[0].filename)
    return ""


def _area(kind):
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == kind:
                region = next((r for r in area.regions if r.type == "WINDOW"), None)
                if region:
                    return {"window": win, "screen": win.screen, "area": area, "region": region}
    return None


@contextlib.contextmanager
def _output(scene, path, video=False):
    """Point render output at `path` as PNG (or H.264 MP4), then put every setting back."""
    r, s = scene.render, scene.render.image_settings
    saved = {"filepath": r.filepath, "use_file_extension": r.use_file_extension, "format": s.file_format, "color": s.color_mode,
             "media": getattr(s, "media_type", None), "container": r.ffmpeg.format, "codec": r.ffmpeg.codec}
    try:
        if hasattr(s, "media_type"):
            s.media_type = "VIDEO" if video else "IMAGE"
        s.file_format = "FFMPEG" if video else "PNG"
        if video:
            r.ffmpeg.format, r.ffmpeg.codec = "MPEG4", "H264"
        else:
            s.color_mode = "RGB"
        r.filepath, r.use_file_extension = path, False
        yield
    finally:
        r.filepath, r.use_file_extension = saved["filepath"], saved["use_file_extension"]
        if saved["media"] is not None:
            s.media_type = saved["media"]
        s.file_format = saved["format"]
        with contextlib.suppress(Exception):
            s.color_mode = saved["color"]
        r.ffmpeg.format, r.ffmpeg.codec = saved["container"], saved["codec"]


class BlenderHost(Host):
    name = "Blender"
    capture_sources = [["render", "Render current frame (F12)"], ["render_result", "Last render result"],
                       ["viewport", "3D viewport"], ["sequencer", "Sequencer frame"]]
    motion_sources = [["vse_strip", "Active movie strip (ffmpeg trim)"], ["playblast", "Viewport playblast of the frame range"],
                      ["sequencer", "Sequencer playblast of the frame range"]]
    placements = [["vse_above", "Sequencer: channel above the active strip"], ["camera_bg", "Camera background"],
                  ["image_editor", "Image Editor / data-block only"]]
    verify_modes = [["vse_diff", "Sequencer: Difference blend"], ["vse_normal", "Sequencer: back to Alpha Over"]]

    def info(self):
        scene = bpy.context.scene
        return {"project": bpy.path.basename(bpy.data.filepath) or "untitled.blend", "timeline": scene.name,
                "fps": scene.render.fps / scene.render.fps_base, "clip": "frame %d" % scene.frame_current}

    def _opengl(self, kind, **kw):
        ov = _area(kind)
        if not ov:
            raise RuntimeError("Open a %s editor in this window first." % ("3D Viewport" if kind == "VIEW_3D" else "Sequencer"))
        with bpy.context.temp_override(**ov):
            bpy.ops.render.opengl(**kw)

    def capture_frame(self, dest_png, source):
        scene = bpy.context.scene
        if source == "render_result":
            img = bpy.data.images.get("Render Result")
            if not img or not img.has_data:
                raise RuntimeError("There is no render result yet. Render once (F12) or pick another source.")
            with _output(scene, dest_png):
                img.save_render(dest_png, scene=scene)
            return dest_png
        with _output(scene, dest_png):
            if source == "viewport":
                self._opengl("VIEW_3D", write_still=True, view_context=True)
            elif source == "sequencer":
                self._opengl("SEQUENCE_EDITOR", write_still=True, sequencer=True)
            else:
                bpy.ops.render.render(write_still=True)
        return dest_png

    def motion_reference(self, workdir, source):
        scene = bpy.context.scene
        fps = scene.render.fps / scene.render.fps_base
        if source == "vse_strip":
            se, _ = _strips(scene)
            strip = se.active_strip if se else None
            if not strip or strip.type != "MOVIE":
                raise RuntimeError("Select a movie strip in the Sequencer, or use a playblast source.")
            return {"path": bpy.path.abspath(strip.filepath), "start_s": _first(strip, "left_handle_offset", "frame_offset_start") / fps,
                    "duration_s": _length(strip) / fps, "name": strip.name}
        prefix = "ffplay_%d" % int(time.time())
        with _output(scene, os.path.join(workdir, prefix + ".mp4"), video=True):
            if source == "sequencer":
                self._opengl("SEQUENCE_EDITOR", animation=True, sequencer=True)
            else:
                self._opengl("VIEW_3D", animation=True, view_context=True)
        hits = sorted(f for f in os.listdir(workdir) if f.startswith(prefix))
        if not hits:
            raise RuntimeError("The playblast wrote no file.")
        return {"path": os.path.join(workdir, hits[-1]), "ready": True, "name": "playblast %d-%d" % (scene.frame_start, scene.frame_end)}

    def _add_strip(self, scene, path):
        se, strips = _strips(scene, create=True)
        active = se.active_strip
        start = _start(active) if active else scene.frame_start
        length = _length(active) if active else scene.frame_end - scene.frame_start + 1
        used = {s.channel for s in strips if _start(s) < start + length and _end(s) > start}
        channel = (active.channel if active else 0) + 1
        while channel in used:
            channel += 1
        name = "FF " + os.path.basename(path)
        make = strips.new_movie if path.lower().endswith(VIDEO_EXT) else strips.new_image
        try:
            strip = make(name, path, channel, start, fit_method="FIT")
        except TypeError:
            strip = make(name, path, channel, start)
        if strip.type == "IMAGE":
            with contextlib.suppress(Exception):
                if hasattr(strip, "right_handle"):
                    strip.right_handle = start + length
                else:
                    strip.frame_final_duration = length
        return strip

    def _find_strip(self, scene, path):
        _, strips = _strips(scene)
        for s in strips or []:
            if os.path.normpath(_strip_path(s)) == os.path.normpath(path):
                return s
        return None

    def import_media(self, path, placement):
        scene = bpy.context.scene
        video = path.lower().endswith(VIDEO_EXT)
        if placement == "vse_above":
            strip = self._add_strip(scene, path)
            return {"message": "Added strip '%s' on channel %d." % (strip.name, strip.channel)}
        if placement == "camera_bg":
            cam = scene.camera
            if not cam:
                raise RuntimeError("The scene has no active camera.")
            bg = cam.data.background_images.new()
            if video:
                bg.source, bg.clip = "MOVIE_CLIP", bpy.data.movieclips.load(path)
            else:
                bg.image = bpy.data.images.load(path, check_existing=True)
            cam.data.show_background_images = True
            bg.alpha = 1.0
            return {"message": "Set as background of camera '%s'." % cam.name}
        if video:
            clip = bpy.data.movieclips.load(path)
            return {"message": "Loaded movie clip '%s'." % clip.name}
        img = bpy.data.images.load(path, check_existing=True)
        ov = _area("IMAGE_EDITOR")
        if ov:
            ov["area"].spaces.active.image = img
        return {"message": "Loaded image '%s'%s." % (img.name, " into the Image Editor" if ov else "")}

    def verify(self, path, mode):
        scene = bpy.context.scene
        strip = self._find_strip(scene, path) or self._add_strip(scene, path)
        diff = mode == "vse_diff"
        strip.blend_type = "DIFFERENCE" if diff else "ALPHA_OVER"
        return {"message": "Strip '%s' set to Difference: black means a perfect match. Nudge it with Strip > Transform." % strip.name
                if diff else "Strip '%s' back to Alpha Over." % strip.name}


def _pump():
    global _app
    if _app is None:
        return None
    for _ in range(8):
        if not _app.dispatcher.pump():
            break
    if not _app.running:
        ff_server.stop(_app)
        _app = None
        return None
    return 0.1


def start(open_browser=True):
    global _app
    if _app is None:
        _app = App(BlenderHost())
        ff_server.serve(_app, open_browser=False)
        bpy.app.timers.register(_pump, persistent=True)
    if open_browser:
        webbrowser.open(_app.url)
    return _app


def stop():
    global _app
    if _app is not None:
        ff_server.stop(_app)
        _app = None


class FRAMEFORGE_OT_open(bpy.types.Operator):
    bl_idname = "frameforge.open"
    bl_label = "Open FrameForge"
    bl_description = "Start the FrameForge panel and open it in your browser"

    def execute(self, context):
        if not getattr(bpy.app, "online_access", True):
            self.report({"ERROR"}, "Enable Preferences > System > Network > Allow Online Access to use FrameForge.")
            return {"CANCELLED"}
        start()
        return {"FINISHED"}


class FRAMEFORGE_OT_stop(bpy.types.Operator):
    bl_idname = "frameforge.stop"
    bl_label = "Stop FrameForge"
    bl_description = "Stop the FrameForge panel server"

    def execute(self, context):
        stop()
        return {"FINISHED"}


def _draw(self, context):
    col = self.layout.column()
    col.operator("frameforge.open", icon="RENDER_STILL", text="Open panel" if _app else "Start FrameForge")
    if _app:
        col.label(text="Running on port %d" % _app.port, icon="CHECKMARK")
        col.operator("frameforge.stop", icon="X")
    else:
        col.label(text="Grab frames, edit in layers, animate.")


def _panel(space, suffix):
    return type("FRAMEFORGE_PT_" + suffix, (bpy.types.Panel,), {
        "bl_label": "FrameForge", "bl_space_type": space, "bl_region_type": "UI", "bl_category": "FrameForge", "draw": _draw})


CLASSES = (FRAMEFORGE_OT_open, FRAMEFORGE_OT_stop, _panel("VIEW_3D", "view3d"), _panel("SEQUENCE_EDITOR", "sequencer"), _panel("IMAGE_EDITOR", "image"))


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    stop()
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
