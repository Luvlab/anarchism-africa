"""The application object: config, asset store, job queue, model registry, sessions."""
import json
import os
import re
import shutil
import threading
import time
import traceback
import uuid

from . import config, graph, media, providers
from .host import Dispatcher

ASSET_RE = re.compile(r"^[a-f0-9]{12}\.[a-z0-9]{2,5}$")


class Assets:
    def __init__(self, root):
        self.root = root
        os.makedirs(root, exist_ok=True)

    def new(self, ext):
        ext = re.sub(r"[^a-z0-9]", "", ext.lower())[:5] or "bin"
        aid = uuid.uuid4().hex[:12] + "." + ext
        return aid, os.path.join(self.root, aid)

    def path(self, aid):
        if not isinstance(aid, str) or not ASSET_RE.match(aid):
            raise ValueError("Bad asset id")
        p = os.path.join(self.root, aid)
        if not os.path.isfile(p):
            raise ValueError("Asset %s not found" % aid)
        return p

    def adopt(self, path):
        if os.path.dirname(os.path.abspath(path)) == os.path.abspath(self.root) and ASSET_RE.match(os.path.basename(path)):
            return os.path.basename(path)
        aid, dest = self.new(os.path.splitext(path)[1])
        shutil.move(path, dest)
        return aid

    def add_bytes(self, data, ext):
        aid, dest = self.new(ext)
        with open(dest, "wb") as f:
            f.write(data)
        return aid


class Job:
    def __init__(self, kind, title, cost=None):
        self.id = uuid.uuid4().hex[:10]
        self.kind, self.title, self.cost = kind, title, cost
        self.status, self.message, self.error = "queued", "", None
        self.outputs, self.meta, self.created = [], {}, time.time()

    def progress(self, msg):
        self.message = str(msg)

    def to_dict(self):
        return {k: getattr(self, k) for k in ("id", "kind", "title", "cost", "status", "message", "error", "outputs", "meta", "created")}


class App:
    def __init__(self, host, mock=False):
        self.host = host
        self.dispatcher = Dispatcher()
        self.cfg = config.load()
        self.home = str(config.home())
        self.assets = Assets(os.path.join(self.home, "assets"))
        self.jobs, self.lock = {}, threading.Lock()
        self.mock = mock
        self.running = True

    # ---- registry
    def models(self):
        with open(os.path.join(os.path.dirname(__file__), "models.json")) as f:
            items = json.load(f)
        items += [m for m in (self.cfg.get("custom_models") or []) if isinstance(m, dict) and m.get("id")]
        if self.mock:
            items = [{"id": "mock-image", "label": "Mock image (offline)", "provider": "mock", "kind": "image", "est_cost": 0},
                     {"id": "mock-video", "label": "Mock video (offline)", "provider": "mock", "kind": "video", "est_cost": 0}] + items
        return items

    def model(self, mid):
        for m in self.models():
            if m["id"] == mid:
                return m
        raise ValueError("Unknown model '%s'" % mid)

    # ---- host bridge (always on the host's main thread)
    def host_call(self, name, *args):
        return self.dispatcher.call(getattr(self.host, name), *args)

    def capture(self, source=None):
        aid, dest = self.assets.new("png")
        self.host_call("capture_frame", dest, source or self.host.capture_sources[0][0])
        if not os.path.isfile(dest) or os.path.getsize(dest) == 0:
            raise RuntimeError("The host did not write a frame. Is a timeline/scene open?")
        return aid

    def motion_ref(self, source=None):
        ref = self.host_call("motion_reference", self.assets.root, source or self.host.motion_sources[0][0])
        aid, dest = self.assets.new("mp4")
        if ref.get("ready"):
            shutil.move(ref["path"], dest)
        else:
            media.trim(ref["path"], dest, ref.get("start_s", 0.0), ref.get("duration_s"))
            if ref.get("cleanup"):
                try:
                    os.remove(ref["path"])
                except OSError:
                    pass
        info = media.probe(dest)
        return {"asset": aid, "info": info, "name": ref.get("name", "")}

    # ---- generation
    def generate_sync(self, model_id, prompt, images=(), mask=None, videos=(), params=None, progress=lambda m: None):
        model = self.model(model_id)
        inputs = {"prompt": prompt or "", "images": [self.assets.path(a) for a in images if a],
                  "mask": self.assets.path(mask) if mask else None,
                  "videos": [self.assets.path(a) for a in videos if a], "params": params or {}}
        outs = providers.get(model["provider"]).run(self, model, inputs, self.assets.root, progress)
        return [self.assets.adopt(p) for p in outs]

    def start(self, job, work):
        with self.lock:
            self.jobs[job.id] = job

        def runner():
            job.status = "running"
            try:
                work(job)
                job.status = "done"
                job.message = ""
            except Exception as e:
                job.status, job.error = "error", str(e) or e.__class__.__name__
                if not isinstance(e, (providers.ProviderError, ValueError, RuntimeError)):
                    traceback.print_exc()
        threading.Thread(target=runner, daemon=True).start()
        return job

    def start_generate(self, req):
        model = self.model(req["model"])
        job = Job(model["kind"], model.get("label", model["id"]), model.get("est_cost"))
        job.meta = {"prompt": req.get("prompt", ""), "model": model["id"], "tag": req.get("tag")}

        def work(j):
            j.outputs = self.generate_sync(model["id"], req.get("prompt"), req.get("images") or [], req.get("mask"),
                                           req.get("videos") or [], req.get("params"), j.progress)
        return self.start(job, work)

    def start_graph(self, g):
        job = Job("graph", "Node graph")
        return self.start(job, lambda j: graph.run(self, g, j))

    def job_list(self):
        with self.lock:
            jobs = sorted(self.jobs.values(), key=lambda j: -j.created)
        spent = sum(j.cost or 0 for j in jobs if j.status == "done")
        return {"jobs": [j.to_dict() for j in jobs], "spent": round(spent, 4)}

    # ---- sessions (the layer stack) persist per host project
    def _session_file(self, key):
        name = re.sub(r"[^A-Za-z0-9_.-]+", "_", key or "default")[:80] or "default"
        d = os.path.join(self.home, "sessions")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, name + ".json")

    def session_load(self, key):
        try:
            with open(self._session_file(key)) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def session_save(self, key, data):
        with open(self._session_file(key), "w") as f:
            json.dump(data, f)
