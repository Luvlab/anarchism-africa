"""DaVinci Resolve host for FrameForge.

Runs from Workspace > Scripts > Utility > FrameForge (free and Studio), or externally with
`python3 frameforge_resolve.py` (Studio, with external scripting enabled).
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else None


def _core_path():
    env = os.environ.get("FRAMEFORGE_CORE")
    if env:
        return env
    return os.path.join(os.path.dirname(HERE), "core") if HERE else None


def _external_resolve():
    """Connect from outside Resolve (Studio only; Preferences > System > General > External scripting = Local)."""
    api = os.environ.get("RESOLVE_SCRIPT_API") or {
        "darwin": "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting",
        "win32": os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "Blackmagic Design", "DaVinci Resolve", "Support", "Developer", "Scripting"),
    }.get(sys.platform, "/opt/resolve/Developer/Scripting")
    sys.path.append(os.path.join(api, "Modules"))
    try:
        import DaVinciResolveScript as dvr
    except ImportError:
        return None
    return dvr.scriptapp("Resolve")


def tc_to_frame(tc, fps):
    parts = tc.replace(";", ":").split(":")
    h, m, s, f = (int(p) for p in parts[-4:])
    return int(round(((h * 60 + m) * 60 + s) * round(fps) + f))


def build_host(resolve):
    from frameforge.host import Host

    class ResolveHost(Host):
        name = "DaVinci Resolve"
        capture_sources = [["timeline", "Current timeline frame (graded)"]]
        motion_sources = [["source", "Source clip under playhead (ffmpeg trim)"],
                          ["render", "Render clip range from timeline (grade and effects baked in)"]]
        placements = [["timeline_above", "Timeline: track above the current clip"], ["pool", "Media Pool only"]]
        verify_modes = [["timeline_diff", "Timeline: Difference composite"], ["timeline_normal", "Timeline: back to Normal"],
                        ["fusion_diff", "Fusion: Merge (Difference) + Transform"], ["fusion_normal", "Fusion: Merge Normal (blend)"]]

        def _ctx(self, need_item=False):
            proj = resolve.GetProjectManager().GetCurrentProject()
            if not proj:
                raise RuntimeError("Open a project in DaVinci Resolve first.")
            tl = proj.GetCurrentTimeline()
            if not tl:
                raise RuntimeError("Open a timeline first.")
            item = tl.GetCurrentVideoItem()
            if need_item and not item:
                raise RuntimeError("Park the playhead on a video clip first.")
            return proj, tl, item

        def info(self):
            try:
                proj, tl, item = self._ctx()
            except RuntimeError:
                return {}
            return {"project": proj.GetName(), "timeline": tl.GetName(), "fps": float(proj.GetSetting("timelineFrameRate") or 24),
                    "clip": item.GetName() if item else "", "timecode": tl.GetCurrentTimecode()}

        def capture_frame(self, dest_png, source):
            proj, tl, _ = self._ctx()
            ok = False
            if hasattr(proj, "ExportCurrentFrameAsStill"):
                ok = bool(proj.ExportCurrentFrameAsStill(dest_png))
            if not ok or not os.path.isfile(dest_png):     # older builds: go through the gallery
                still = tl.GrabStill()
                album = proj.GetGallery().GetCurrentStillAlbum()
                folder = os.path.dirname(dest_png)
                prefix = "ffgrab_%d" % int(time.time() * 1000)
                if not still or not album.ExportStills([still], folder, prefix, "png"):
                    raise RuntimeError("Resolve could not export the current frame. Open the Color page once and try again.")
                album.DeleteStills([still])
                hits = sorted(f for f in os.listdir(folder) if f.startswith(prefix) and f.lower().endswith(".png"))
                if not hits:
                    raise RuntimeError("Resolve exported no still.")
                os.replace(os.path.join(folder, hits[0]), dest_png)
                for f in os.listdir(folder):
                    if f.startswith(prefix):
                        os.remove(os.path.join(folder, f))
            return dest_png

        def motion_reference(self, workdir, source):
            proj, tl, item = self._ctx(need_item=True)
            tl_fps = float(proj.GetSetting("timelineFrameRate") or 24)
            if source == "render":
                return self._render_range(proj, item, workdir)
            mpi = item.GetMediaPoolItem()
            path = mpi.GetClipProperty("File Path") if mpi else ""
            if not path or not os.path.isfile(path):
                raise RuntimeError("This clip has no single media file (generator, compound or image sequence). Use the 'render from timeline' source.")
            try:
                clip_fps = float(mpi.GetClipProperty("FPS") or tl_fps)
            except ValueError:
                clip_fps = tl_fps
            start = item.GetSourceStartFrame() if hasattr(item, "GetSourceStartFrame") else item.GetLeftOffset()
            return {"path": path, "start_s": float(start or 0) / clip_fps, "duration_s": item.GetDuration() / tl_fps, "name": item.GetName()}

        def _render_range(self, proj, item, workdir):
            name = "ffmotion_%d" % int(time.time())
            proj.SetCurrentRenderFormatAndCodec("mp4", "H264")
            if not proj.SetRenderSettings({"SelectAllFrames": False, "MarkIn": item.GetStart(), "MarkOut": item.GetEnd() - 1,
                                           "TargetDir": workdir, "CustomName": name, "ExportVideo": True, "ExportAudio": False}):
                raise RuntimeError("Resolve rejected the render settings.")
            jid = proj.AddRenderJob()
            if not jid:
                raise RuntimeError("Resolve could not queue the render job.")
            proj.StartRendering([jid], False)
            while proj.IsRenderingInProgress():
                time.sleep(0.5)
            status = proj.GetRenderJobStatus(jid) or {}
            proj.DeleteRenderJob(jid)
            hits = [f for f in os.listdir(workdir) if f.startswith(name)]
            if not hits:
                raise RuntimeError("Render failed: %s" % status.get("Error", status.get("JobStatus", "no file written")))
            return {"path": os.path.join(workdir, hits[0]), "start_s": 0.0, "duration_s": None, "name": item.GetName()}

        # ---- placing results
        def _track_of(self, tl, item):
            if hasattr(item, "GetTrackTypeAndIndex"):
                try:
                    return int(item.GetTrackTypeAndIndex()[1])
                except Exception:
                    pass
            for i in range(1, int(tl.GetTrackCount("video")) + 1):
                for it in tl.GetItemListInTrack("video", i) or []:
                    if it.GetStart() == item.GetStart() and it.GetName() == item.GetName():
                        return i
            return 1

        def _free_track(self, tl, above, start, end):
            i = above + 1
            while True:
                if i > int(tl.GetTrackCount("video")):
                    tl.AddTrack("video")
                    return i
                if not any(it.GetStart() < end and it.GetEnd() > start for it in tl.GetItemListInTrack("video", i) or []):
                    return i
                i += 1

        def _bin(self, mp):
            root = mp.GetRootFolder()
            for f in root.GetSubFolderList() or []:
                if f.GetName() == "FrameForge":
                    return f
            return mp.AddSubFolder(root, "FrameForge") or root

        def import_media(self, path, placement):
            proj, tl, item = self._ctx(need_item=(placement == "timeline_above"))
            mp = proj.GetMediaPool()
            previous = mp.GetCurrentFolder()
            mp.SetCurrentFolder(self._bin(mp))
            items = mp.ImportMedia([path])
            mp.SetCurrentFolder(previous)
            if not items:
                raise RuntimeError("Resolve could not import %s" % os.path.basename(path))
            if placement != "timeline_above":
                return {"message": "Imported into the FrameForge bin."}
            mpi = items[0]
            start, dur = item.GetStart(), item.GetDuration()
            try:
                frames = int(mpi.GetClipProperty("Frames") or 0)
            except ValueError:
                frames = 0
            length = dur if frames <= 1 else min(frames, dur)      # stills cover the clip; video is cut to it
            track = self._free_track(tl, self._track_of(tl, item), start, start + length)
            placed = mp.AppendToTimeline([{"mediaPoolItem": mpi, "startFrame": 0, "endFrame": length - 1,
                                           "trackIndex": track, "recordFrame": start, "mediaType": 1}])
            if not placed:
                raise RuntimeError("Imported to the Media Pool, but Resolve refused to place it on the timeline.")
            return {"message": "Placed on V%d above '%s'." % (track, item.GetName())}

        # ---- registration check
        def _overlay_item(self, tl, path):
            for i in range(int(tl.GetTrackCount("video")), 0, -1):
                for it in tl.GetItemListInTrack("video", i) or []:
                    mpi = it.GetMediaPoolItem()
                    if mpi and os.path.normpath(mpi.GetClipProperty("File Path") or "") == os.path.normpath(path):
                        return it
            return None

        def verify(self, path, mode):
            proj, tl, item = self._ctx(need_item=True)
            if mode.startswith("timeline"):
                ov = self._overlay_item(tl, path)
                if not ov:
                    self.import_media(path, "timeline_above")
                    ov = self._overlay_item(tl, path)
                if not ov:
                    raise RuntimeError("Could not find the generated clip on the timeline.")
                diff = mode == "timeline_diff"
                value = getattr(resolve, "COMPOSITE_DIFF", 3) if diff else getattr(resolve, "COMPOSITE_NORMAL", 0)
                if not ov.SetProperty("CompositeMode", value):
                    raise RuntimeError("Resolve refused to change the composite mode.")
                return {"message": "Overlay set to Difference: black means a perfect match. Nudge with Inspector > Transform."
                        if diff else "Overlay back to Normal."}
            comp = item.GetFusionCompByIndex(1) if item.GetFusionCompCount() else item.AddFusionComp()
            if not comp:
                raise RuntimeError("Could not open a Fusion composition on this clip.")
            comp.Lock()
            try:
                src = comp.FindTool("MediaIn1")
                out = comp.FindTool("MediaOut1")
                if not src or not out:
                    raise RuntimeError("This Fusion comp has no MediaIn1/MediaOut1 to build on.")
                def tool(reg, name):
                    t = comp.FindTool(name)
                    if not t:
                        t = comp.AddTool(reg, -32768, -32768)
                        t.SetAttrs({"TOOLS_Name": name})
                    return t
                loader, align, merge = tool("Loader", "FF_Generated"), tool("Transform", "FF_Align"), tool("Merge", "FF_Merge")
                loader.Clip = path
                align.ConnectInput("Input", loader)
                merge.ConnectInput("Background", src)
                merge.ConnectInput("Foreground", align)
                merge.ApplyMode = "Difference" if mode == "fusion_diff" else "Normal"
                out.ConnectInput("Input", merge)
            finally:
                comp.Unlock()
            resolve.OpenPage("fusion")
            return {"message": "Fusion: MediaIn1 + FF_Generated > FF_Align > FF_Merge (%s). Adjust FF_Align, then mask FF_Merge to blend."
                    % ("Difference" if mode == "fusion_diff" else "Normal")}

    return ResolveHost()


def main(resolve=None):
    core = _core_path()
    if core and core not in sys.path:
        sys.path.insert(0, core)
    from frameforge import server
    from frameforge.core import App

    running = server.existing()
    if running:
        import webbrowser
        webbrowser.open(running)
        print("FrameForge is already running: reopened the panel.")
        return
    if resolve is None:
        resolve = _external_resolve()
    if resolve is None:
        raise SystemExit("Could not connect to DaVinci Resolve. Is it running?")
    app = App(build_host(resolve))
    print("FrameForge panel: " + server.serve(app, open_browser="--no-browser" not in getattr(sys, "argv", [])), flush=True)
    server.run_blocking(app)


if __name__ == "__main__":
    main(globals().get("resolve"))
