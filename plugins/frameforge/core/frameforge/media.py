"""ffmpeg helpers and a tiny PNG reader/writer (no Pillow in the host interpreters)."""
import json
import os
import re
import shutil
import struct
import subprocess
import zlib

_EXTRA = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", r"C:\ffmpeg\bin", r"C:\Program Files\ffmpeg\bin"]


def tool(name):
    """Find ffmpeg/ffprobe. GUI apps on macOS do not inherit the shell PATH, so look in the usual places too."""
    hit = shutil.which(name)
    if hit:
        return hit
    for d in _EXTRA:
        for cand in (os.path.join(d, name), os.path.join(d, name + ".exe")):
            if os.path.isfile(cand):
                return cand
    return None


def _run(cmd, timeout=600):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def probe(path):
    ff = tool("ffprobe")
    if not ff:
        return {}
    code, out, _ = _run([ff, "-v", "error", "-select_streams", "v:0", "-show_entries",
                         "stream=width,height,r_frame_rate,nb_frames,duration", "-of", "json", path], 60)
    try:
        s = json.loads(out)["streams"][0]
    except (ValueError, KeyError, IndexError):
        return {}
    num, _, den = (s.get("r_frame_rate") or "0/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0.0
    return {"width": s.get("width"), "height": s.get("height"), "fps": round(fps, 3),
            "frames": int(s["nb_frames"]) if str(s.get("nb_frames", "")).isdigit() else None,
            "duration": float(s["duration"]) if s.get("duration") else None}


def trim(src, dest, start_s=0.0, duration_s=None, max_height=720):
    """Cut the used range of a source clip into a small H.264 proxy suitable as a motion reference."""
    ff = tool("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg not found. Install it (macOS: brew install ffmpeg) to trim motion references.")
    cmd = [ff, "-y", "-v", "error", "-ss", "%.4f" % max(0.0, start_s), "-i", src]
    if duration_s:
        cmd += ["-t", "%.4f" % duration_s]
    cmd += ["-an", "-vf", "scale=-2:'min(%d,ih)'" % max_height, "-c:v", "libx264", "-crf", "20",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", dest]
    code, _, err = _run(cmd)
    if code != 0 or not os.path.exists(dest):
        raise RuntimeError("ffmpeg could not read this clip (%s). Use the 'render from timeline' motion source instead."
                           % (err.strip().splitlines()[-1] if err.strip() else "unknown error"))
    return dest


def duplicate_frames(path):
    """Report frames that repeat the previous one: how generated video shows up when the model skipped a frame."""
    ff = tool("ffmpeg")
    info = probe(path)
    if not ff or not info.get("fps"):
        raise RuntimeError("ffmpeg/ffprobe not found; cannot scan for repeated frames.")
    code, _, err = _run([ff, "-v", "info", "-i", path, "-vf", "mpdecimate=hi=64*4:lo=64*2:frac=0.2,showinfo", "-an", "-f", "null", "-"])
    fps = info["fps"]
    kept = sorted({int(round(float(t) * fps)) for t in re.findall(r"pts_time:\s*([0-9.]+)", err)})
    total = info.get("frames") or (kept[-1] + 1 if kept else 0)
    missing = sorted(set(range(total)) - set(kept))
    return {"fps": fps, "frames": total, "repeated": missing, "count": len(missing)}


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


def write_png(path, width, height, row_fn):
    """row_fn(y) -> bytes of width*3 RGB."""
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    comp = zlib.compressobj(3)
    body = bytearray()
    for y in range(height):
        body += comp.compress(b"\x00" + row_fn(y))
    body += comp.flush()
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", bytes(body)) + chunk(b"IEND", b""))
    return path
