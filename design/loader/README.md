# IPU waiting animation

The small 3D "IPU" that plays while Knowledge Hub waits (answers, opening a
conversation, uploads, indexing, the source viewer and the first load).

Three animations play back to back and loop. Each starts and ends on the same
resting pose (letters upright, gold dot resting above the I), with no movement
at either end, so the joins don't show:

1. **Orbit** (0 to 3.2 s): the dot lifts off and circles the word, passing in
   front of the letters and round the back; the letters turn to follow it.
2. **Turn** (3.75 to 6.45 s): the letters turn round one after another while
   the dot hops clear of the I.
3. **Hop** (7.0 to 10.6 s): the dot hops along the tops of P and U, which dip
   like keys, then swings home behind the word.

Short rests (0.55 s) sit between them. Total loop 11.15 s at 60 fps.

## Rebuild

```bash
python3 -m venv bvenv && bvenv/bin/pip install bpy        # Blender as a Python module (5.3)
bvenv/bin/python build.py --theme light --out out/light --res 300x200 --fps 60 --samples 40
bvenv/bin/python build.py --theme dark  --out out/dark  --res 300x200 --fps 60 --samples 40
python3 video.py out/light ../../frontend/public/loader/ipu-light --bg "#ffffff"
python3 video.py out/dark  ../../frontend/public/loader/ipu-dark  --bg "#0f1420"
```

`build.py --still 0,1.2,4.45` renders single frames for quick checks.
Rendering uses Cycles on the CPU with motion blur (about 20 minutes per theme on 4 cores).

The clips are drawn on the page colour (white, or the dark theme's `#0f1420`)
and shown with `mix-blend-mode` (multiply in light, lighten in dark), so the
surface underneath shows through without a box. If the page colours change,
re-run `video.py` with the new `--bg`.

`LOADER_SEGMENTS` in `frontend/src/components/common/IpuLoader.tsx` must match
the start times above.
