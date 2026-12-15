"""Composite rendered frames onto the page colour and encode web video + stills.

python3 video.py SRC_DIR OUT_BASE --bg "#ffffff" [--fps 60] [--limit N]
writes OUT_BASE.mp4 (H.264), OUT_BASE.webm (VP9, unless --no-webm), OUT_BASE-still.webp (transparent rest pose)
"""
import argparse
import glob
import os
import shutil
import subprocess
import tempfile

from PIL import Image

ap = argparse.ArgumentParser()
ap.add_argument("src")
ap.add_argument("out")
ap.add_argument("--bg", default="#ffffff")
ap.add_argument("--fps", type=int, default=60)
ap.add_argument("--limit", type=int, default=0)
ap.add_argument("--crf264", type=int, default=20)
ap.add_argument("--crf9", type=int, default=30)
ap.add_argument("--no-webm", action="store_true", help="H.264 only (the voxel clip compresses better that way)")
a = ap.parse_args()

files = sorted(glob.glob(os.path.join(a.src, "f*.png")))
if a.limit:
    files = files[: a.limit]
bg = tuple(int(a.bg.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
tmp = tempfile.mkdtemp()
for i, f in enumerate(files):
    im = Image.open(f).convert("RGBA")
    base = Image.new("RGBA", im.size, bg + (255,))
    base.alpha_composite(im)
    base.convert("RGB").save(os.path.join(tmp, f"c{i:04d}.png"))

color = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
vf = "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p"
inp = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(a.fps), "-i", os.path.join(tmp, "c%04d.png")]
subprocess.run(inp + ["-vf", vf, "-c:v", "libx264", "-preset", "veryslow", "-crf", str(a.crf264), "-profile:v", "high",
                      "-g", str(a.fps * 2), *color, "-movflags", "+faststart", "-an", a.out + ".mp4"], check=True)
if not a.no_webm:
    subprocess.run(inp + ["-vf", vf, "-c:v", "libvpx-vp9", "-crf", str(a.crf9), "-b:v", "0", "-row-mt", "1", "-deadline", "good",
                          "-cpu-used", "1", "-g", str(a.fps * 2), *color, "-an", a.out + ".webm"], check=True)
still = Image.open(files[0]).convert("RGBA")
still.save(a.out + "-still.webp", quality=92, alpha_quality=100, method=6)
shutil.rmtree(tmp)
for ext in (".mp4", "-still.webp") if a.no_webm else (".mp4", ".webm", "-still.webp"):
    print(ext, os.path.getsize(a.out + ext) // 1024, "KB")
