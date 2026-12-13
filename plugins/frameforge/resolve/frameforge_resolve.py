"""DaVinci Resolve host for FrameForge.

Runs from Workspace > Scripts > Utility > FrameForge (free and Studio), or externally with
`python3 frameforge_resolve.py` (Studio, with external scripting enabled).
"""
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else None


def _core_path():
    env = os.environ.get("FRAMEFORGE_CORE")
    if env:
        return env
    for cand in ((os.path.join(HERE, "core"), os.path.join(os.path.dirname(HERE), "core")) if HERE else ()):
        if os.path.isdir(os.path.join(cand, "frameforge")):      # installed copy: beside this file; repo: one level up
            return cand
    return None


def find_resolve_app():
    """macOS: the Resolve bundle, wherever it lives (App Store and external-drive installs are not in /Applications)."""
    import subprocess
    cands = [os.environ.get("RESOLVE_APP", "")]
    try:        # a running Resolve is the best answer
        out = subprocess.run(["ps", "-axo", "comm="], capture_output=True, text=True, timeout=10).stdout
        cands += [l.split(".app/")[0] + ".app" for l in out.splitlines() if l.endswith(".app/Contents/MacOS/Resolve")]
    except (OSError, subprocess.SubprocessError):
        pass
    cands += ["/Applications/DaVinci Resolve/DaVinci Resolve.app", "/Applications/DaVinci Resolve Studio.app", "/Applications/DaVinci Resolve.app"]
    try:
        out = subprocess.run(["mdfind", "kMDItemCFBundleIdentifier == 'com.blackmagic-design.DaVinciResolve*'"], capture_output=True, text=True, timeout=10).stdout
        cands += out.splitlines()
    except (OSError, subprocess.SubprocessError):
        pass
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "Contents", "Libraries", "Fusion", "fusionscript.so")):
            return c
    return None


def script_env():
    """RESOLVE_SCRIPT_API / RESOLVE_SCRIPT_LIB for this machine, honouring values already set."""
    api, lib = os.environ.get("RESOLVE_SCRIPT_API"), os.environ.get("RESOLVE_SCRIPT_LIB")
    if sys.platform == "darwin":
        app = find_resolve_app()
        d_api = "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting"
        d_lib = "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so"
        if app:
            d_lib = os.path.join(app, "Contents", "Libraries", "Fusion", "fusionscript.so")
            inside = os.path.join(app, "Contents", "Resources", "Developer", "Scripting")
            if not os.path.isdir(d_api) and os.path.isdir(inside):
                d_api = inside
    elif sys.platform == "win32":
        d_api = os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "Blackmagic Design", "DaVinci Resolve", "Support", "Developer", "Scripting")
        d_lib = r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll"
    else:
        d_api, d_lib = "/opt/resolve/Developer/Scripting", "/opt/resolve/libs/Fusion/fusionscript.so"
    return {"RESOLVE_SCRIPT_API": api or d_api, "RESOLVE_SCRIPT_LIB": lib or d_lib}


def _external_resolve():
    """Connect from outside Resolve (Studio only; Preferences > System > General > External scripting = Local)."""
    env = script_env()
    os.environ.update(env)
    sys.path.append(os.path.join(env["RESOLVE_SCRIPT_API"], "Modules"))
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

        # Resolve reads and writes media through this folder. The Mac App Store edition is sandboxed and can
        # only reach its own container and ~/Movies, so nothing is exchanged through hidden or temp folders.
        exchange = os.environ.get("FRAMEFORGE_EXCHANGE") or os.path.join(os.path.expanduser("~"), "Movies", "FrameForge")

        def _exchange(self, name=""):
            os.makedirs(self.exchange, exist_ok=True)
            return os.path.join(self.exchange, name) if name else self.exchange

        def _staged(self, path):
            """A copy of an engine file where Resolve can read it; it must persist because the Media Pool links to it."""
            if os.path.dirname(os.path.abspath(path)) == self.exchange:
                return path
            dest = self._exchange(os.path.basename(path))
            if not os.path.isfile(dest) or os.path.getsize(dest) != os.path.getsize(path):
                shutil.copyfile(path, dest)
            return dest

        def _ctx(self, need_item=False):
            proj = resolve.GetProjectManager().GetCurrentProject()
            if not proj:
                raise RuntimeError("Open a project in DaVinci Resolve first.")
            tl = proj.GetCurrentTimeline()
            if not tl:
                raise RuntimeError("Open a timeline first.")
            item = tl.GetCurrentVideoItem()
            for _ in range(10 if need_item else 0):        # Resolve can answer None for a moment after the timeline changes
                if item:
                    break
                time.sleep(0.2)
                item = tl.GetCurrentVideoItem()
            item = self._below_overlay(tl, item)
            if need_item and not item:
                raise RuntimeError("Park the playhead on a video clip first.")
            return proj, tl, item

        def _is_ours(self, item):
            mpi = item.GetMediaPoolItem() if item else None
            path = (mpi.GetClipProperty("File Path") or "") if mpi else ""
            return bool(path) and os.path.dirname(os.path.normpath(path)) == self.exchange

        def _below_overlay(self, tl, item):
            """With a FrameForge result stacked on top, the clip being worked on is the one underneath it."""
            while item and self._is_ours(item):
                at, found = item.GetStart(), None
                for i in range(self._track_of(tl, item) - 1, 0, -1):
                    found = next((it for it in tl.GetItemListInTrack("video", i) or [] if it.GetStart() <= at < it.GetEnd()), None)
                    if found:
                        break
                if not found:
                    break
                item = found
            return item

        def _overlays(self, tl, item):
            """Enabled FrameForge results stacked over this clip."""
            out = []
            for i in range(self._track_of(tl, item) + 1, int(tl.GetTrackCount("video")) + 1):
                for it in tl.GetItemListInTrack("video", i) or []:
                    if it.GetStart() < item.GetEnd() and it.GetEnd() > item.GetStart() and self._is_ours(it) \
                            and (not hasattr(it, "GetClipEnabled") or it.GetClipEnabled()):
                        out.append(it)
            return out

        def info(self):
            try:
                proj, tl, item = self._ctx()
            except RuntimeError:
                return {}
            return {"project": proj.GetName(), "timeline": tl.GetName(), "fps": float(proj.GetSetting("timelineFrameRate") or 24),
                    "clip": item.GetName() if item else "", "timecode": tl.GetCurrentTimecode()}

        def capture_frame(self, dest_png, source):
            proj, tl, _ = self._ctx()
            prefix = "ffgrab_%d" % int(time.time() * 1000)
            tmp = self._exchange(prefix + ".png")
            ok = False
            if hasattr(proj, "ExportCurrentFrameAsStill"):
                ok = bool(proj.ExportCurrentFrameAsStill(tmp)) and os.path.isfile(tmp)
            if ok:
                shutil.move(tmp, dest_png)
            else:                                          # older builds: go through the gallery
                still = tl.GrabStill()
                album = proj.GetGallery().GetCurrentStillAlbum()
                folder = self._exchange()
                if not still or not album.ExportStills([still], folder, prefix, "png"):
                    raise RuntimeError("Resolve could not export the current frame. Open the Color page once and try again.")
                album.DeleteStills([still])
                hits = sorted(f for f in os.listdir(folder) if f.startswith(prefix) and f.lower().endswith(".png"))
                if not hits:
                    raise RuntimeError("Resolve exported no still.")
                shutil.move(os.path.join(folder, hits[0]), dest_png)
                for f in os.listdir(folder):
                    if f.startswith(prefix):
                        os.remove(os.path.join(folder, f))
            return dest_png

        def motion_reference(self, workdir, source):
            proj, tl, item = self._ctx(need_item=True)
            tl_fps = float(proj.GetSetting("timelineFrameRate") or 24)
            if source == "render":
                page, playhead = resolve.GetCurrentPage() or "edit", tl.GetCurrentTimecode()
                hidden = self._overlays(tl, item)          # the reference is the plate's motion, not our results
                for it in hidden:
                    it.SetClipEnabled(False)
                try:
                    return self._render_range(proj, item, self._exchange())
                finally:
                    for it in hidden:
                        it.SetClipEnabled(True)
                    resolve.OpenPage(page)
                    tl.SetCurrentTimecode(playhead)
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
            return {"path": os.path.join(workdir, hits[0]), "start_s": 0.0, "duration_s": None, "name": item.GetName(), "cleanup": True}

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
            path = self._staged(path)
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
            playhead = tl.GetCurrentTimecode()
            placed = mp.AppendToTimeline([{"mediaPoolItem": mpi, "startFrame": 0, "endFrame": length,
                                           "trackIndex": track, "recordFrame": start, "mediaType": 1}])
            tl.SetCurrentTimecode(playhead)                # appending moves the playhead to the end of the new clip
            new = placed[0] if isinstance(placed, (list, tuple)) and placed else None
            if new and hasattr(new, "SetEnd") and new.GetEnd() != start + length:
                new.SetEnd(start + length)                 # stills arrive at the project's default still length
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
            path = self._staged(path)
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
            playhead = tl.GetCurrentTimecode()
            hidden = self._overlays(tl, item)              # the Fusion page opens the top clip; the comp replaces these
            for it in hidden:
                it.SetClipEnabled(False)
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
            tl.SetCurrentTimecode(playhead)
            return {"message": "Fusion: MediaIn1 + FF_Generated > FF_Align > FF_Merge (%s). Adjust FF_Align, then mask FF_Merge to blend.%s"
                    % ("Difference" if mode == "fusion_diff" else "Normal",
                       " Disabled %d stacked FrameForge clip(s) on the timeline; the comp replaces them." % len(hidden) if hidden else "")}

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
