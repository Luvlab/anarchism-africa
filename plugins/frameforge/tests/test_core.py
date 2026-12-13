"""python3 -m unittest discover -s tests   (from plugins/frameforge)"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["FRAMEFORGE_HOME"] = tempfile.mkdtemp(prefix="ffhome-")
sys.path[:0] = [os.path.join(ROOT, "core"), os.path.join(ROOT, "resolve")]

from frameforge import config, media, server            # noqa: E402
from frameforge.core import App, Job                    # noqa: E402
from frameforge.host import MockHost                    # noqa: E402
from frameforge.providers import fal                    # noqa: E402
import frameforge_resolve                               # noqa: E402


class FakeFal(BaseHTTPRequestHandler):
    seen = {}

    def log_message(self, *a):
        pass

    def _json(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        base = "http://127.0.0.1:%d" % self.server.server_address[1]
        if self.path.startswith("/storage"):
            n = len(FakeFal.seen.setdefault("uploads", []))
            return self._json({"upload_url": "%s/put/%d" % (base, n), "file_url": "%s/file/%d.png" % (base, n)})
        FakeFal.seen.update(auth=self.headers["Authorization"], path=self.path, payload=json.loads(body), polls=0)
        self._json({"request_id": "r1", "status_url": base + "/status", "response_url": base + "/result"})

    def do_PUT(self):
        FakeFal.seen["uploads"].append(self.rfile.read(int(self.headers["Content-Length"])))
        self._json({})

    def do_GET(self):
        if self.path == "/status":
            FakeFal.seen["polls"] += 1
            return self._json({"status": "IN_QUEUE", "queue_position": 0} if FakeFal.seen["polls"] < 2 else {"status": "COMPLETED"})
        if self.path == "/result":
            return self._json({"images": [{"url": "http://127.0.0.1:%d/out.png" % self.server.server_address[1], "content_type": "image/png"}]})
        data = b"\x89PNG fake"
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class CoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = App(MockHost(), mock=True)

    def test_fal_queue_round_trip(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeFal)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        fal.QUEUE, fal.STORAGE = base + "/", base + "/storage"
        self.app.cfg["keys"] = {"fal": "test-key"}
        os.environ.pop("FAL_KEY", None)
        frame = self.app.capture()
        outs = self.app.generate_sync("nb3-edit", "remove the plate", [frame], frame, [], {"resolution": "4K", "thinking_level": ""})
        srv.shutdown()
        self.assertEqual(len(outs), 1)
        self.assertTrue(outs[0].endswith(".png"))
        p = FakeFal.seen["payload"]
        self.assertEqual(FakeFal.seen["path"], "/google/nano-banana-3/edit")
        self.assertEqual(FakeFal.seen["auth"], "Key test-key")
        self.assertEqual(p["prompt"], "remove the plate")
        self.assertEqual(len(p["image_urls"]), 1)
        self.assertIn("mask_url", p)
        self.assertEqual(p["resolution"], "4K")
        self.assertNotIn("thinking_level", p)          # blank options are not sent

    def test_payload_mapping_per_model(self):
        urls = {"images": ["i1", "i2"], "mask": "m", "videos": ["v1"]}
        ref = fal.build_payload(self.app.model("happywan-ref"), {"prompt": "p", "params": {"duration": 5}}, urls)
        self.assertEqual((ref["reference_image_urls"], ref["reference_video_urls"], ref["duration"], ref["audio"]), (["i1", "i2"], ["v1"], 5, False))
        i2v = fal.build_payload(self.app.model("happywan-i2v"), {"prompt": "p"}, urls)
        self.assertEqual(i2v["start_image_url"], "i1")
        self.assertNotIn("reference_video_urls", i2v)
        up = fal.build_payload(self.app.model("topaz-precision"), {"prompt": ""}, urls)
        self.assertEqual(up["image_url"], "i1")
        self.assertNotIn("prompt", up)

    def test_graph_runs_and_imports(self):
        g = {"nodes": [{"id": "a", "type": "frame", "params": {}}, {"id": "b", "type": "prompt", "params": {"text": "teal"}},
                       {"id": "c", "type": "edit", "params": {"model": "mock-image"}}, {"id": "d", "type": "output", "params": {}}],
             "wires": [{"from": "a", "to": "c", "port": "image"}, {"from": "b", "to": "c", "port": "prompt"}, {"from": "c", "to": "d", "port": "media"}]}
        job = Job("graph", "t")
        from frameforge import graph
        graph.run(self.app, g, job)
        self.assertEqual(len(job.outputs), 1)
        self.assertEqual(self.app.host.imported[-1][1], "timeline_above")
        g["wires"].append({"from": "c", "to": "c", "port": "reference"})
        with self.assertRaises(ValueError):
            graph.run(self.app, g, Job("graph", "loop"))

    def test_server_requires_token_and_local_host_header(self):
        app = App(MockHost(), mock=True)
        app.cfg["port"] = 0
        url = server.serve(app, open_browser=False)
        base = url.split("/?")[0]

        def get(path, headers=None):
            try:
                with urllib.request.urlopen(urllib.request.Request(base + path, headers=headers or {})) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()
        self.assertEqual(get("/api/state")[0], 401)
        self.assertEqual(get("/api/state", {"X-FF-Token": "wrong"})[0], 401)
        self.assertEqual(get("/api/state", {"X-FF-Token": app.token, "Host": "evil.example:80"})[0], 403)
        t = threading.Thread(target=lambda: [app.dispatcher.pump(0.05) for _ in range(40)])
        t.start()
        code, body = get("/api/state", {"X-FF-Token": app.token})
        t.join()
        self.assertEqual(code, 200)
        state = json.loads(body)
        self.assertEqual(state["config"]["keys"], {"fal": False, "anthropic": bool(os.environ.get("ANTHROPIC_API_KEY")), "gemini": bool(os.environ.get("GEMINI_API_KEY"))})
        self.assertEqual(get("/api/asset/../../etc/passwd", {"X-FF-Token": app.token})[0], 404)
        server.stop(app)

    def test_keys_are_private_and_never_echoed(self):
        cfg = config.load()
        config.update(cfg, {"keys": {"fal": "secret-value"}})
        f = os.path.join(os.environ["FRAMEFORGE_HOME"], "config.json")
        if os.name == "posix":
            self.assertEqual(os.stat(f).st_mode & 0o777, 0o600)
        self.assertNotIn("secret-value", json.dumps(config.public(cfg)))
        config.update(cfg, {"keys": {"fal": ""}})

    @unittest.skipUnless(media.tool("ffmpeg"), "ffmpeg not installed")
    def test_trim_and_repeated_frame_scan(self):
        d = tempfile.mkdtemp()
        src, cut, dup = (os.path.join(d, n) for n in ("src.mp4", "cut.mp4", "dup.mp4"))
        ff = media.tool("ffmpeg")
        subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=2", "-pix_fmt", "yuv420p", src], check=True)
        media.trim(src, cut, 0.5, 1.0)
        info = media.probe(cut)
        self.assertEqual(info["height"], 180)
        self.assertAlmostEqual(info["duration"], 1.0, delta=0.15)
        self.assertEqual(media.duplicate_frames(src)["count"], 0)
        # hold the last frame for 6 extra frames, the way a generator that stalls looks
        subprocess.run([ff, "-y", "-v", "error", "-i", src, "-vf", "tpad=stop_mode=clone:stop_duration=0.25", "-pix_fmt", "yuv420p", "-crf", "10", dup], check=True)
        self.assertGreaterEqual(media.duplicate_frames(dup)["count"], 4)


class FakeItem:
    def __init__(self, name, start, dur, track, path=None):
        self.name, self.start, self.dur, self.track, self.path, self.props = name, start, dur, track, path, {}

    def GetName(self): return self.name
    def GetStart(self): return self.start
    def GetEnd(self): return self.start + self.dur
    def GetDuration(self): return self.dur
    def GetLeftOffset(self): return 12
    def GetTrackTypeAndIndex(self): return ["video", self.track]
    def GetMediaPoolItem(self): return FakeMPI(self.path) if self.path else None
    def SetProperty(self, k, v): self.props[k] = v; return True


class FakeMPI:
    def __init__(self, path): self.path = path
    def GetClipProperty(self, k): return {"File Path": self.path, "FPS": "24", "Frames": "48" if self.path.endswith(".mp4") else "1"}[k]


class FakeResolve:
    COMPOSITE_DIFF = 3

    def __init__(self):
        self.tracks = {1: [FakeItem("plate.mov", 86400, 120, 1, "/media/plate.mov")], 2: [FakeItem("title", 86400, 50, 2)]}
        self.appended = []
        r = self

        class Folder:
            def GetName(self): return "Master"
            def GetSubFolderList(self): return []

        class Pool:
            def GetRootFolder(self): return Folder()
            def GetCurrentFolder(self): return Folder()
            def AddSubFolder(self, root, name): return Folder()
            def SetCurrentFolder(self, f): return True
            def ImportMedia(self, paths): return [FakeMPI(paths[0])]
            def AppendToTimeline(self, clips):
                c = clips[0]
                r.appended.append(c)
                r.tracks.setdefault(c["trackIndex"], []).append(FakeItem("gen", c["recordFrame"], c["endFrame"] + 1, c["trackIndex"], c["mediaPoolItem"].path))
                return [True]

        class Timeline:
            def GetName(self): return "Edit 1"
            def GetCurrentTimecode(self): return "01:00:02:00"
            def SetCurrentTimecode(self, tc): return True
            def GetCurrentVideoItem(self): return r.tracks[1][0]
            def GetTrackCount(self, kind): return max(r.tracks)
            def AddTrack(self, kind): r.tracks[max(r.tracks) + 1] = []; return True
            def GetItemListInTrack(self, kind, i): return r.tracks.get(i, [])

        class Project:
            def GetName(self): return "Feature"
            def GetCurrentTimeline(self): return Timeline()
            def GetSetting(self, k): return "24"
            def GetMediaPool(self): return Pool()
            def ExportCurrentFrameAsStill(self, path):
                open(path, "wb").write(b"\x89PNG")
                return True

        class PM:
            def GetCurrentProject(self): return Project()
        self.pm = PM()

    def GetProjectManager(self): return self.pm


class ResolveHostTests(unittest.TestCase):
    def test_capture_place_and_verify(self):
        r = FakeResolve()
        host = frameforge_resolve.build_host(r)
        self.assertEqual(host.info()["project"], "Feature")
        dest = os.path.join(tempfile.mkdtemp(), "f.png")
        host.capture_frame(dest, "timeline")
        self.assertTrue(os.path.isfile(dest))
        ref = host.motion_reference(tempfile.mkdtemp(), "source") if os.path.isfile("/media/plate.mov") else None
        self.assertIsNone(ref)
        # V2 is occupied over the clip's range, so the still must go to a new V3 and span the whole clip
        d = tempfile.mkdtemp()
        os.environ["FRAMEFORGE_EXCHANGE"] = os.path.join(d, "exchange")
        host.exchange = os.environ["FRAMEFORGE_EXCHANGE"]
        png, mp4 = os.path.join(d, "gen.png"), os.path.join(d, "gen.mp4")
        for f in (png, mp4):
            with open(f, "wb") as fh:
                fh.write(b"x")
        msg = host.import_media(png, "timeline_above")["message"]
        self.assertIn("V3", msg)
        self.assertEqual((r.appended[0]["trackIndex"], r.appended[0]["recordFrame"], r.appended[0]["endFrame"]), (3, 86400, 120))
        host.import_media(mp4, "timeline_above")
        self.assertEqual((r.appended[1]["trackIndex"], r.appended[1]["endFrame"]), (4, 48))       # video keeps its own length
        host.verify(mp4, "timeline_diff")
        self.assertEqual(r.tracks[4][0].props["CompositeMode"], 3)
        host.verify(mp4, "timeline_normal")
        self.assertEqual(r.tracks[4][0].props["CompositeMode"], 0)
        self.assertEqual(frameforge_resolve.tc_to_frame("01:00:02:00", 24), 86448)


if __name__ == "__main__":
    unittest.main()
