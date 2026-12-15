"""Add soft motion trails behind moving voxel cubes.

Usage: python3 trails.py SRC_DIR OUT_DIR [K] [W0] [DECAY]

For every frame, the cubes of the previous K frames are laid underneath it as
fading ghosts.  A ghost only shows where it is stronger than what the frame
already has, so cubes and shadows that stand still never change.  Only cube
colour (red) leaves a trail, not the grey shadow.  The loop wraps, so frame 1
gets its trail from the last frames and the seam stays invisible.
"""
import os
import sys

import numpy as np
from PIL import Image

src, out = sys.argv[1], sys.argv[2]
K = int(sys.argv[3]) if len(sys.argv) > 3 else 9
W0 = float(sys.argv[4]) if len(sys.argv) > 4 else 0.5
DECAY = float(sys.argv[5]) if len(sys.argv) > 5 else 0.76
os.makedirs(out, exist_ok=True)
names = sorted(f for f in os.listdir(src) if f.endswith(".png"))
N = len(names)
W = [W0 * DECAY ** k for k in range(K)]


def load(i):
    a = np.asarray(Image.open(os.path.join(src, names[i % N])).convert("RGBA"),
                   dtype=np.float32) / 255.0
    rgb, al = a[..., :3], a[..., 3:4]
    # how "cube" a pixel is: red well above blue means maroon, grey means shadow
    red = np.clip((rgb[..., 0:1] - rgb[..., 2:3] - 0.06) / 0.14, 0.0, 1.0)
    return rgb, al, al * red


cache = {}


def get(i):
    i %= N
    if i not in cache:
        cache[i] = load(i)
        for j in [j for j in cache if (i - j) % N > K + 1 and (j - i) % N > K + 1]:
            cache.pop(j)
    return cache[i]


for i in range(N):
    rgb, al, _ = get(i)
    g_a = np.zeros_like(al)
    g_c = np.zeros_like(rgb)
    for k in range(K):
        prgb, _, pcube = get(i - 1 - k)
        a = pcube * W[k]
        take = a > g_a
        g_a = np.where(take, a, g_a)
        g_c = np.where(take, prgb, g_c)
    # ghost only where it is stronger than the frame itself
    g_a = np.clip(g_a - al, 0.0, 1.0)
    out_a = al + g_a * (1.0 - al)
    out_c = (rgb * al + g_c * g_a * (1.0 - al)) / np.maximum(out_a, 1e-6)
    img = np.concatenate([out_c, out_a], axis=-1)
    Image.fromarray((np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8), "RGBA").save(
        os.path.join(out, names[i]))
    if i % 200 == 0:
        print(i, "/", N, flush=True)
print("done", N)
