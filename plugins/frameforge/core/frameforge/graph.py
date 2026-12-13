"""Node Studio executor. A graph is {"nodes": [{id, type, params}], "wires": [{from, to, port}]}.

Node values are either text or an asset id. Types:
  frame, image, clip, prompt          sources
  assistant (prompt, image)           -> text
  edit (image, reference, prompt)     -> image asset
  video (start, motion, prompt)       -> video asset
  output (media)                      -> imports into the host
"""
import base64
import re

from . import assistant

_ASSET = re.compile(r"^[a-f0-9]{12}\.[a-z0-9]{2,5}$")


def run(app, g, job):
    nodes = {n["id"]: n for n in g.get("nodes", [])}
    ins = {}
    for w in g.get("wires", []):
        ins.setdefault(w["to"], {})[w["port"]] = w["from"]
    values, visiting = {}, set()
    job.meta["nodes"] = values

    def val(nid):
        if nid in values:
            return values[nid]
        if nid in visiting:
            raise ValueError("The graph has a loop.")
        visiting.add(nid)
        n = nodes[nid]
        p = n.get("params") or {}
        arg = {port: val(src) for port, src in ins.get(nid, {}).items() if src in nodes}
        job.progress("running %s" % n["type"])
        t = n["type"]
        if t == "frame":
            out = app.capture(p.get("source"))
        elif t == "image":
            out = p.get("asset") or None
            if not out:
                raise ValueError("An Image node has no picture loaded.")
        elif t == "clip":
            out = app.motion_ref(p.get("source"))["asset"]
        elif t == "prompt":
            out = p.get("text", "")
        elif t == "assistant":
            b64 = None
            if arg.get("image"):
                with open(app.assets.path(arg["image"]), "rb") as f:
                    b64 = base64.b64encode(f.read()).decode()
            out = assistant.expand(app, arg.get("prompt", "") or p.get("text", ""), p.get("mode", "free"), b64, "image/png")
        elif t == "edit":
            if not arg.get("image"):
                raise ValueError("An Edit node needs an image input.")
            out = app.generate_sync(p["model"], arg.get("prompt", ""), [arg["image"], arg.get("reference")], None, [],
                                    p.get("options"), job.progress)[0]
        elif t == "video":
            out = app.generate_sync(p["model"], arg.get("prompt", ""), [arg.get("start")], None, [arg.get("motion")],
                                    p.get("options"), job.progress)[0]
        elif t == "output":
            out = arg.get("media")
            if out:
                app.host_call("import_media", app.assets.path(out), p.get("placement") or app.host.placements[0][0])
        else:
            raise ValueError("Unknown node type '%s'" % t)
        visiting.discard(nid)
        values[nid] = out
        return out

    sinks = [n["id"] for n in nodes.values() if n["type"] == "output"] or \
            [nid for nid in nodes if not any(w["from"] == nid for w in g.get("wires", []))]
    for nid in sinks:
        v = val(nid)
        if isinstance(v, str) and _ASSET.match(v) and v not in job.outputs:
            job.outputs.append(v)
