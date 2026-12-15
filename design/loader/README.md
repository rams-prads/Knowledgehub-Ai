# IPU waiting animation (v3, voxel)

The small 3D "IPU" that plays while Knowledge Hub waits (answers, opening a
conversation, uploads, indexing and the source viewer). The start screen
does not use it; it shows the crest and a quiet bar instead.

The capital letters IPU are built from 260 small cubes in the maroon of the
GGSIPU logo (`#6b1220` on the light theme, `#7a1a2a` on the dark theme, which
reads as the same maroon on navy). Five patterns play back to back and loop.
Each starts and ends on the same resting word with no movement at either end,
so the joins don't show:

1. **Orbit** (0 to 4.35 s): the cubes peel off the word left to right, arc
   onto a tilted ring that spins twice like a gyroscope, and drop back home.
2. **Twist** (4.35 to 7.6 s): a twist wave turns each column of the word
   over like a ribbon, then a hop wave runs back the other way.
3. **Globe** (7.6 to 11.65 s): the word curls round into a ball (lengths kept,
   so it stays readable while it bends), the ball turns once and unrolls.
4. **Swarm** (11.65 to 15.55 s): the cubes stream out as one flock along a 3D
   figure-eight and settle back into the letters.
5. **Build** (15.55 to 19.65 s): the word bursts into a swirling cloud and
   rebuilds row by row from the bottom, each cube dropping in with a small
   bounce and squash.

Total loop 19.65 s at 60 fps (1179 frames).

## How the motion is made

Nothing is keyframed by hand. `build.py` works out every cube's position,
turn and scale in numpy for each frame and writes them as linear keys:

- every cube has its own start time, curved path and tumble, so nothing moves
  in a straight line or at a constant speed;
- all easing is smootherstep, so speed and acceleration are zero where a
  pattern meets the rest pose;
- turns are quaternions, kept on one hemisphere so a cube never flips;
- drops in Build use one gravity value, with a damped bounce and a squash
  from the bottom of the cube.

`--check` prints how far the cubes reach in the frame for each pattern and the
speed jump at each join (all under 0.0001), without rendering.

## Rebuild

```bash
python3 -m venv bvenv && bvenv/bin/pip install bpy        # Blender as a Python module (5.3)
bvenv/bin/python build.py --theme light --check
bvenv/bin/python build.py --theme light --out out/light --res 360x240 --fps 60 --samples 32
bvenv/bin/python build.py --theme dark  --out out/dark  --res 360x240 --fps 60 --samples 32
python3 video.py out/light ../../frontend/public/loader/voxel-light --bg "#ffffff" --no-webm --crf264 26
python3 video.py out/dark  ../../frontend/public/loader/voxel-dark  --bg "#0f1420" --no-webm --crf264 26
```

For now the dark clip is the light render (`out/light`) laid on the dark
page colour; a dedicated dark render (lighter `#7a1a2a` cubes) is left for
later.

Rendering uses Cycles on the CPU with motion blur (about 28 minutes per theme
on 4 cores). `--col "#rrggbb"` overrides the cube colour.

The clips are drawn on the page colour (white, or the dark theme's `#0f1420`)
and shown with `mix-blend-mode` (multiply in light, lighten in dark), so the
surface underneath shows through without a box. If the page colours change,
re-run `video.py` with the new `--bg`.

`LOADER_SEGMENTS` in `frontend/src/components/common/IpuLoader.tsx` must match
the start times above (the script prints them as `TIMELINE`).

Earlier versions: `v2/` (coral dot bouncing on the letters) and `v1/` (orbit,
turn, hop with tube letters).
