# IPU waiting animation (v2)

The small 3D "IPU" that plays while Knowledge Hub waits (answers, opening a
conversation, uploads, indexing, the source viewer and the first load).

Three animations play back to back and loop. Each starts and ends on the same
resting pose (letters upright, the dot hovering above the I) with no movement
at either end, so the joins don't show:

1. **Bounce** (0 to 4.13 s): the dot crouches and hops off the I, bounces on
   the P like a trampoline, is caught in the U's cradle, and the U winds up and
   flings it home in a big arc.
2. **Rally** (4.33 to 7.62 s): the letters jump to head the dot to each other,
   like a volleyball rally, and the I catches it.
3. **Swirl** (7.82 to 11.93 s): the dot swoops round the word in 3D, in front
   of the U and back behind the letters, while they turn to watch it.

Total loop 12.13 s at 60 fps.

## How the motion is made

Nothing is keyframed by hand. `build.py` builds the motion from physics:

- flights are true gravity arcs (one gravity value for everything), so the dot
  slows at the top and speeds up as it falls;
- every contact is a velocity-matched curve, so the dot never changes speed in
  a jump; the letter squashes exactly as far as the dot sinks into it;
- letters are damped springs (squash, side wobble, nod, turn), so they wobble
  like jelly after each hit and settle on their own;
- the swirl is a smooth 3D curve travelled faster when it dives and slower when
  it climbs;
- the dot stretches along its speed in flight and squashes on contact, and it
  lands back on its hover spot on a soft spring.

`--check` runs a collision test (dot against moving letters) and prints the
timeline without rendering.

## Rebuild

```bash
python3 -m venv bvenv && bvenv/bin/pip install bpy        # Blender as a Python module (5.3)
# letters use the site's font, Google Sans Flex (OFL), at weight 560 with rounded ends:
python3 make_font.py google-sans-flex-latin-full-normal.woff2 GSF-560-R.ttf wght=560 ROND=100 opsz=72
bvenv/bin/python build.py --check
bvenv/bin/python build.py --theme light --ball "#ff5a4f" --out out/light --res 300x200 --fps 60 --samples 32
bvenv/bin/python build.py --theme dark  --ball "#ff5a4f" --out out/dark  --res 300x200 --fps 60 --samples 32
python3 video.py out/light ../../frontend/public/loader/ipu-light --bg "#ffffff"
python3 video.py out/dark  ../../frontend/public/loader/ipu-dark  --bg "#0f1420"
```

The font file comes from the `@fontsource-variable/google-sans-flex` package.
Rendering uses Cycles on the CPU with motion blur (about 18 minutes per theme on 4 cores).

The clips are drawn on the page colour (white, or the dark theme's `#0f1420`)
and shown with `mix-blend-mode` (multiply in light, lighten in dark), so the
surface underneath shows through without a box. If the page colours change,
re-run `video.py` with the new `--bg`.

`LOADER_SEGMENTS` in `frontend/src/components/common/IpuLoader.tsx` must match
the start times above (the script prints them as `TIMELINE`).

The first version (orbit, turn, hop with tube letters) is in `v1/`.
