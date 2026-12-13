"""Live test against a running DaVinci Resolve Studio (external scripting = Local).
   python3 tests/resolve_live.py        Creates/opens a project named "FrameForge Test"; your other projects are untouched."""
import os
import subprocess
import sys
import tempfile
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("FRAMEFORGE_HOME", tempfile.mkdtemp(prefix="ffhome-"))
sys.path[:0] = [os.path.join(ROOT, "core"), os.path.join(ROOT, "resolve")]
import frameforge_resolve                                   # noqa: E402
from frameforge import media                                # noqa: E402
from frameforge.core import App                             # noqa: E402

resolve = frameforge_resolve._external_resolve()
assert resolve, "Could not connect to Resolve"
print("Resolve", resolve.GetVersionString())
work = os.environ.get("FF_TEST_MEDIA") or os.path.join(os.path.expanduser("~/Movies"), "FrameForgeTest")
os.makedirs(work, exist_ok=True)
clip = os.path.join(work, "plate.mov")
if not os.path.isfile(clip):
    subprocess.run([media.tool("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=24:duration=4",
                    "-c:v", "prores_ks", "-profile:v", "1", "-pix_fmt", "yuv422p10le", clip], check=True)

pm = resolve.GetProjectManager()
proj = pm.LoadProject("FrameForge Test") or pm.CreateProject("FrameForge Test")
assert proj, "could not open/create the test project"
mp = proj.GetMediaPool()
import time                                                 # noqa: E402
items = mp.ImportMedia([clip])
assert items, "Resolve could not import %s (sandbox?)" % clip
tl = mp.CreateTimelineFromClips("FF Shot %d" % int(time.time()), items)
assert tl, "no timeline"
start_tc = tl.GetStartTimecode()
h, m, s, f = start_tc.replace(";", ":").split(":")
tl.SetCurrentTimecode("%s:%s:%02d:%s" % (h, m, int(s) + 1, f))
resolve.OpenPage("edit")

app = App(frameforge_resolve.build_host(resolve))
host = app.host
results = []


def step(name, fn):
    try:
        out = fn()
        results.append((name, True, out))
        print("ok   %-22s %s" % (name, str(out)[:150]))
        return out
    except Exception as e:
        results.append((name, False, e))
        print("FAIL %-22s %s: %s" % (name, e.__class__.__name__, e))
        if os.environ.get("FF_TRACE"):
            traceback.print_exc()


step("info", host.info)
frame = step("capture", lambda: (lambda a: (a, media.png_size(app.assets.path(a))))(app.capture()))
step("motion (source trim)", lambda: app.motion_ref("source"))
if frame:
    path = app.assets.path(frame[0])
    step("import still above", lambda: host.import_media(path, "timeline_above"))
    step("verify timeline diff", lambda: host.verify(path, "timeline_diff"))
    step("verify timeline normal", lambda: host.verify(path, "timeline_normal"))
    step("import to pool", lambda: host.import_media(path, "pool"))
mot = step("motion (render range)", lambda: app.motion_ref("render"))
if mot:
    vpath = app.assets.path(mot["asset"])
    step("import video above", lambda: host.import_media(vpath, "timeline_above"))
    step("verify fusion diff", lambda: host.verify(vpath, "fusion_diff"))
    step("verify fusion normal", lambda: host.verify(vpath, "fusion_normal"))


def geometry():
    plate = tl.GetItemListInTrack("video", 1)[0]
    rows = [(i, it.GetName(), it.GetStart() - plate.GetStart(), it.GetEnd() - plate.GetEnd())
            for i in range(2, int(tl.GetTrackCount("video")) + 1) for it in tl.GetItemListInTrack("video", i) or []]
    assert rows and all(r[2] == 0 and r[3] == 0 for r in rows), "overlay not cut to the clip: %s" % rows
    assert tl.GetCurrentTimecode().endswith("01:00"), "playhead moved to %s" % tl.GetCurrentTimecode()
    comp = plate.GetFusionCompByIndex(1)
    merge = comp.FindTool("FF_Merge")
    wired = (merge.Background.GetConnectedOutput().GetTool().Name, merge.Foreground.GetConnectedOutput().GetTool().Name,
             comp.FindTool("MediaOut1").Input.GetConnectedOutput().GetTool().Name)
    assert wired == ("MediaIn1", "FF_Align", "FF_Merge"), wired
    return "%d overlays exactly on the clip, playhead held, Fusion wired %s" % (len(rows), ">".join(wired))


resolve.OpenPage("edit")                                    # the Fusion page reports no timeline timecode
step("timeline + fusion state", geometry)
if mot:                                                     # the timeline render must show the plate moving, not a stacked still
    step("render ref has motion", lambda: (lambda d: d if d["count"] < d["frames"] // 2 else (_ for _ in ()).throw(
        AssertionError("render is static: %s" % d)))(media.duplicate_frames(app.assets.path(mot["asset"]))))
bad = [r for r in results if not r[1]]
print("\n%d/%d steps passed" % (len(results) - len(bad), len(results)))
sys.exit(1 if bad else 0)
