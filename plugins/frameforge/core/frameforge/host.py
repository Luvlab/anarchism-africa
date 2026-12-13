"""What a host application (Resolve, Blender) must provide, plus a mock for development and tests."""
import queue
import threading

from . import media


class Dispatcher:
    """Runs host calls on the host's main thread. HTTP worker threads call(); the host pumps."""

    def __init__(self):
        self.q = queue.Queue()
        self.main = threading.get_ident()

    def call(self, fn, *args, timeout=1800):
        if threading.get_ident() == self.main:
            return fn(*args)
        box, done = {}, threading.Event()
        self.q.put((fn, args, box, done))
        if not done.wait(timeout):
            raise TimeoutError("The host application did not respond.")
        if "err" in box:
            raise box["err"]
        return box.get("val")

    def pump(self, block=0.0):
        self.main = threading.get_ident()
        try:
            fn, args, box, done = self.q.get(timeout=block) if block else self.q.get_nowait()
        except queue.Empty:
            return False
        try:
            box["val"] = fn(*args)
        except Exception as e:  # handed back to the caller's thread
            box["err"] = e
        done.set()
        return True


class Host:
    name = "Host"
    capture_sources = [["default", "Current frame"]]
    motion_sources = [["source", "Source clip"]]
    placements = [["pool", "Import only"]]
    verify_modes = []

    def info(self):
        return {}

    def capture_frame(self, dest_png, source):
        raise NotImplementedError

    def motion_reference(self, workdir, source):
        """Return {'path', 'start_s', 'duration_s'} (to be trimmed) or {'path', 'ready': True}."""
        raise NotImplementedError

    def import_media(self, path, placement):
        raise NotImplementedError

    def verify(self, path, mode):
        raise NotImplementedError

    def describe(self):
        return {"name": self.name, "capture_sources": self.capture_sources, "motion_sources": self.motion_sources,
                "placements": self.placements, "verify_modes": self.verify_modes}


class MockHost(Host):
    name = "Mock host"
    placements = [["timeline_above", "Timeline, track above"], ["pool", "Import only"]]
    verify_modes = [["diff", "Difference"], ["normal", "Normal"]]

    def __init__(self):
        self.imported, self.verified = [], []

    def info(self):
        return {"project": "Demo", "timeline": "Shot 01", "fps": 24, "clip": "demo.mov"}

    def capture_frame(self, dest_png, source):
        w, h = 1280, 720
        gx = bytes(x * 255 // w for x in range(w))
        def row(y):
            b = bytearray(w * 3)
            b[0::3] = bytes([y * 255 // h]) * w
            b[1::3] = gx
            b[2::3] = bytes(60 + 120 * (((x // 40) + (y // 40)) % 2) for x in range(w))
            return bytes(b)
        return media.write_png(dest_png, w, h, row)

    def motion_reference(self, workdir, source):
        raise RuntimeError("The mock host has no clips.")

    def import_media(self, path, placement):
        self.imported.append((path, placement))
        return {"message": "Imported (%s)" % placement}

    def verify(self, path, mode):
        self.verified.append((path, mode))
        return {"message": "Verify mode: %s" % mode}
