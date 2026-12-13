"""Local web panel. Bound to 127.0.0.1, gated by a per-launch token cookie and a Host-header check."""
import base64
import json
import mimetypes
import os
import secrets
import threading
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, assistant, config, media

UI = os.path.join(os.path.dirname(__file__), "ui")
MAX_BODY = 400 * 1024 * 1024


def make_handler(app, token, port):
    hosts = {"127.0.0.1:%d" % port, "localhost:%d" % port}

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _send(self, code, body=b"", ctype="application/json", extra=None):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _authed(self):
            if self.headers.get("X-FF-Token") == token:
                return True
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == "fft" and secrets.compare_digest(v, token):
                    return True
            return False

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ValueError("Upload too large")
            return self.rfile.read(n) if n else b""

        def _route(self, method):
            if self.headers.get("Host") not in hosts:
                return self._send(403, {"error": "bad host"})
            url = urllib.parse.urlparse(self.path)
            q = dict(urllib.parse.parse_qsl(url.query))
            path = url.path
            if path == "/api/ping":
                return self._send(200, {"app": "frameforge", "version": __version__})
            if method == "GET" and path == "/" and q.get("t"):
                if not secrets.compare_digest(q["t"], token):
                    return self._send(403, b"Bad token", "text/plain")
                return self._send(302, b"", "text/plain", {"Location": "/", "Set-Cookie": "fft=%s; Path=/; HttpOnly; SameSite=Strict" % token})
            if not self._authed():
                return self._send(401, b"Open FrameForge from DaVinci Resolve or Blender to get a session.", "text/plain")
            if method == "GET" and (path == "/" or path.startswith("/static/")):
                name = "index.html" if path == "/" else os.path.basename(path)
                f = os.path.join(UI, name)
                if not os.path.isfile(f):
                    return self._send(404, b"not found", "text/plain")
                with open(f, "rb") as fh:
                    return self._send(200, fh.read(), mimetypes.guess_type(f)[0] or "application/octet-stream")
            if not path.startswith("/api/"):
                return self._send(404, b"not found", "text/plain")
            if method == "GET" and path.startswith("/api/asset/"):
                try:
                    f = app.assets.path(path.rsplit("/", 1)[1])
                except ValueError:
                    return self._send(404, b"not found", "text/plain")
                with open(f, "rb") as fh:
                    return self._send(200, fh.read(), mimetypes.guess_type(f)[0] or "application/octet-stream")
            try:
                out = self._api(method, path, q)
            except Exception as e:
                return self._send(400, {"error": str(e) or e.__class__.__name__})
            return self._send(200, out if out is not None else {"ok": True})

        def _api(self, method, path, q):
            if method == "GET":
                if path == "/api/state":
                    info = app.host_call("info")
                    return {"version": __version__, "host": app.host.describe(), "info": info,
                            "config": config.public(app.cfg), "models": app.models(),
                            "ffmpeg": bool(media.tool("ffmpeg")), "session_key": "%s-%s" % (app.host.name, info.get("project", ""))}
                if path == "/api/jobs":
                    return app.job_list()
                if path == "/api/session":
                    return {"session": app.session_load(q.get("key"))}
                raise ValueError("Unknown endpoint")
            if path == "/api/upload":
                return {"asset": app.assets.add_bytes(self._body(), q.get("ext", "png"))}
            req = json.loads(self._body() or b"{}")
            if path == "/api/capture":
                return {"asset": app.capture(req.get("source"))}
            if path == "/api/motion_ref":
                return app.motion_ref(req.get("source"))
            if path == "/api/generate":
                return {"job": app.start_generate(req).id}
            if path == "/api/graph":
                return {"job": app.start_graph(req.get("graph") or {}).id}
            if path == "/api/assist":
                img, mt = None, "image/jpeg"
                if req.get("image", "").startswith("data:"):
                    head, _, img = req["image"].partition(",")
                    mt = head[5:].split(";")[0] or mt
                return {"prompt": assistant.expand(app, req.get("prompt", ""), req.get("mode", "free"), img, mt)}
            if path == "/api/import":
                return app.host_call("import_media", app.assets.path(req["asset"]), req.get("placement") or app.host.placements[0][0])
            if path == "/api/verify":
                return app.host_call("verify", app.assets.path(req["asset"]), req["mode"])
            if path == "/api/scan":
                return media.duplicate_frames(app.assets.path(req["asset"]))
            if path == "/api/config":
                config.update(app.cfg, req)
                return {"config": config.public(app.cfg)}
            if path == "/api/session":
                app.session_save(q.get("key"), req)
                return None
            if path == "/api/quit":
                app.running = False
                return None
            raise ValueError("Unknown endpoint")

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

    return H


def _info_file():
    return os.path.join(str(config.home()), "server.json")


def existing():
    """URL of a panel that is already running, if any."""
    try:
        with open(_info_file()) as f:
            info = json.load(f)
        with urllib.request.urlopen("http://127.0.0.1:%d/api/ping" % info["port"], timeout=1.5) as r:
            if json.loads(r.read()).get("app") == "frameforge":
                return info["url"]
    except Exception:
        pass
    return None


def serve(app, open_browser=True):
    token = secrets.token_urlsafe(24)
    httpd = None
    for port in (int(app.cfg.get("port") or 47821), 0):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", port), None)
            break
        except OSError:
            continue
    port = httpd.server_address[1]
    httpd.RequestHandlerClass = make_handler(app, token, port)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/?t=%s" % (port, token)
    config._write_private(_info_file(), json.dumps({"port": port, "url": url, "pid": os.getpid()}))
    app.httpd, app.url, app.token, app.port = httpd, url, token, port
    if open_browser:
        webbrowser.open(url)
    return url


def stop(app):
    app.running = False
    httpd = getattr(app, "httpd", None)
    if httpd:
        threading.Thread(target=httpd.shutdown, daemon=True).start()
        httpd.server_close()
        app.httpd = None
    try:
        os.remove(_info_file())
    except OSError:
        pass


def run_blocking(app):
    """Main-thread loop for hosts without their own event loop (Resolve scripts, the mock)."""
    try:
        while app.running:
            app.dispatcher.pump(0.1)
    except KeyboardInterrupt:
        pass
    stop(app)
