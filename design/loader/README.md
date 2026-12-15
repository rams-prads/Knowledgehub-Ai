# IPU waiting animation (v4, voxel)

The small 3D "IPU" that plays while Knowledge Hub waits (answers, opening a
conversation, uploads, indexing and the source viewer). The start screen
does not use it; it shows the crest and a quiet bar instead.

The capital letters IPU are built from 260 small cubes in the maroon of the
GGSIPU logo (`#6b1220`). Five patterns play back to back and loop. Each
starts and ends on the same resting word with no movement at either end, so
the joins don't show. Before each pattern a few random cubes pop out of the
word, spin and drop back, so the word feels alive while it rests:

1. **Orbit** (0 to 7.7 s): the cubes peel off left to right onto a ring that
   turns two and a half times. The ring rises and dips in a travelling wave,
   breathes, and its tilt wobbles like a coin settling; now and then a cube
   leaps off the ring and lands back on it.
2. **Helix** (7.7 to 14.85 s): the word unzips into two strands that wind
   round each other as a turning double helix, with a wave running along it,
   and zips back into the letters right to left.
3. **Globe** (14.85 to 21.57 s): the word curls round into a ball (lengths
   kept, so it stays readable while it bends), the ball turns once and unrolls.
4. **Swarm** (21.57 to 27.88 s): the cubes stream out as one flock along a 3D
   figure-eight and settle back into the letters.
5. **Build** (27.88 to 34.93 s): the word bursts into a drifting cloud and
   rebuilds row by row from the bottom, each cube dropping in with a small
   bounce and squash.

Total loop 34.93 s at 60 fps (2096 frames).

## How the motion is made

Nothing is keyframed by hand. `build.py` works out every cube's position,
turn and scale in numpy for each frame and writes them as linear keys:

- every cube has its own start time, curved path and tumble, so nothing moves
  in a straight line or at a constant speed;
- all easing is smootherstep, so speed and acceleration are zero where a
  pattern meets the rest pose;
- turns are quaternions, kept on one hemisphere so a cube never flips;
- drops in Build use one gravity value, with a damped bounce and a squash
  from the bottom of the cube;
- every cube also drifts on its own slow two-frequency wander (random speeds
  and phases), and random cubes pop out and spin, so no two cubes move alike.

After rendering, `trails.py` adds soft fading trails behind moving cubes: the
cubes of the previous 9 frames are laid under each frame as ghosts, only where
they are stronger than the frame itself, so still cubes and shadows never
change. Only cube colour leaves a trail, not the grey shadow, and the trail
wraps round the loop so the seam stays clean.

`--check` prints how far the cubes reach in the frame for each pattern and the
speed jump at each join (all under 0.0001), without rendering.

## Rebuild

```bash
python3 -m venv bvenv && bvenv/bin/pip install bpy        # Blender as a Python module (5.3)
bvenv/bin/python build.py --theme light --check
bvenv/bin/python build.py --theme light --out out/light --res 360x240 --fps 60 --samples 32
python3 trails.py out/light out/light-trails
python3 video.py out/light-trails ../../frontend/public/loader/voxel-light --bg "#ffffff" --no-webm --crf264 26
python3 video.py out/light-trails ../../frontend/public/loader/voxel-dark  --bg "#0f1420" --no-webm --crf264 26
```

There is no separate dark render: the dark theme is being removed, so until
then its clip is the light render laid on the dark page colour.

`v3/build.py` keeps the earlier 20-second version (with Twist in place of
Helix) for reference.

Rendering uses Cycles on the CPU with motion blur (about 100 minutes for the
loop on 4 cores). `--col "#rrggbb"` overrides the cube colour.

The clips are drawn on the page colour (white, or the dark theme's `#0f1420`)
and shown with `mix-blend-mode` (multiply in light, lighten in dark), so the
surface underneath shows through without a box. If the page colours change,
re-run `video.py` with the new `--bg`.

`LOADER_SEGMENTS` in `frontend/src/components/common/IpuLoader.tsx` must match
the start times above (the script prints them as `TIMELINE`).

Earlier versions: `v2/` (coral dot bouncing on the letters) and `v1/` (orbit,
turn, hop with tube letters).
