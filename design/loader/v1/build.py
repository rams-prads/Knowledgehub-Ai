"""KnowledgeHub "IPU" loader: three small 3D animations that flow into each other.

Run with the bpy venv:
  python build.py --theme light --out out/light --fps 30 --res 180x120 [--frames a:b] [--samples 48]

Every animation starts and ends at the same rest pose (letters upright, gold dot
resting above the I), with zero velocity at both ends, so the three play back to
back and loop forever without a seam.
"""
import argparse
import math
import os
import sys

import bpy
from mathutils import Vector, Euler, Quaternion

# ---------------------------------------------------------------- arguments
argv = sys.argv[1:]
ap = argparse.ArgumentParser()
ap.add_argument("--theme", default="light")
ap.add_argument("--out", default="out/light")
ap.add_argument("--fps", type=int, default=30)
ap.add_argument("--res", default="180x120")
ap.add_argument("--frames", default="")
ap.add_argument("--samples", type=int, default=48)
ap.add_argument("--still", default="")  # comma list of seconds to render as stills
ap.add_argument("--blend", default="")
args = ap.parse_args(argv)

FPS = args.fps
RW, RH = (int(v) for v in args.res.split("x"))

# ---------------------------------------------------------------- geometry constants
R = 0.11          # tube radius of the letter strokes
RD = 0.125        # radius of the gold dot
TOP = 1.0         # cap height
GAP = 0.2         # visual gap between letters
DOT_Z = TOP + 0.13 + RD

# letter stem positions (before centring)
xI = 0.0
xP = R + GAP + R
P_L = 0.13        # straight run of the P bowl before it curves
P_BOT = 0.44      # where the P bowl closes on the stem (centreline)
P_RB = (TOP - R - P_BOT) / 2
P_RIGHT = xP + P_L + P_RB
xU = P_RIGHT + R + GAP + R
U_R = 0.2
U_RIGHT = xU + 2 * U_R
WORD_L = xI - R
WORD_R = U_RIGHT + R
SHIFT = -(WORD_L + WORD_R) / 2

# letter pivots (baseline, horizontal centre of each letter)
CX = {
    "I": xI + SHIFT,
    "P": (xP - R + P_RIGHT + R) / 2 + SHIFT,
    "U": xU + U_R + SHIFT,
}
DOT_REST = Vector((CX["I"], 0.0, DOT_Z))


# ---------------------------------------------------------------- easing helpers
def clamp(v, a=0.0, b=1.0):
    return a if v < a else b if v > b else v


def seg(t, a, b):
    """Map t in [a, b] to [0, 1]."""
    return clamp((t - a) / (b - a)) if b > a else (1.0 if t >= b else 0.0)


def smooth(u):
    return u * u * (3 - 2 * u)


def smoother(u):
    return u * u * u * (u * (u * 6 - 15) + 10)


def ease_io_cubic(u):
    return 4 * u ** 3 if u < 0.5 else 1 - (-2 * u + 2) ** 3 / 2


def ease_io_sine(u):
    return -(math.cos(math.pi * u) - 1) / 2


def lerp(a, b, u):
    return a + (b - a) * u


def vlerp(a, b, u):
    return a + (b - a) * u


def bump(u):
    """0 -> 1 -> 0 with zero slope at both ends."""
    return math.sin(math.pi * clamp(u)) ** 2


def damped(u, freq=2.0, decay=5.0):
    """A little spring: starts at 0 (with a kick), settles at 0."""
    u = clamp(u)
    return math.sin(math.pi * 2 * freq * u) * math.exp(-decay * u) * (1 - u) ** 0.5


def arc(p0, p1, height, u):
    """Ballistic-looking hop from p0 to p1, peak `height` above the higher end."""
    p = vlerp(p0, p1, u)
    top = max(p0.z, p1.z) + height
    # parabola through both ends with given apex
    a0 = top - p0.z
    a1 = top - p1.z
    # solve for apex position so shape is smooth
    s = math.sqrt(a0) / (math.sqrt(a0) + math.sqrt(a1)) if (a0 + a1) > 0 else 0.5
    if u <= s:
        k = u / s if s > 0 else 1
        z = p0.z + a0 * (1 - (1 - k) ** 2)
    else:
        k = (u - s) / (1 - s) if s < 1 else 1
        z = top - a1 * k * k
    p.z = z
    return p


# ---------------------------------------------------------------- pose model
class Pose:
    def __init__(self):
        self.letters = {k: dict(loc=Vector((0, 0, 0)), rot=Vector((0, 0, 0)), scl=Vector((1, 1, 1))) for k in CX}
        self.dot = Vector(DOT_REST)
        self.dot_squash = 1.0          # <1 squashes vertically when resting/landing
        self.dot_stretch = 1.0         # >1 stretches along velocity in flight
        self.dot_vel = Vector((0, 0, 1))


# Timeline (seconds)
A_LEN = 3.2   # orbit
B_LEN = 2.7   # turn
C_LEN = 3.6   # hop
HOLD = 0.55
T_A = 0.0
T_B = T_A + A_LEN + HOLD
T_C = T_B + B_LEN + HOLD
TOTAL = T_C + C_LEN + HOLD


def dot_land_squash(t, t_land, amount=0.22, dur=0.32):
    """Squash on impact (reached in ~40 ms, not in one jump), slight overshoot, settle."""
    u = (t - t_land) / dur
    if u < 0 or u > 1:
        return 1.0
    rise = 1 - math.exp(-u / 0.12)
    return 1.0 - amount * rise * math.exp(-4.0 * u) * math.cos(math.pi * 2.2 * u) * (1 - u)


def dot_launch_squash(t, t_launch, amount=0.16, dur=0.22):
    """Crouch before a jump: ramps down then snaps back exactly at launch."""
    u = (t - (t_launch - dur)) / dur
    if u < 0 or u > 1:
        return 1.0
    return 1.0 - amount * math.sin(math.pi * u) ** 1.0 * (1 - 0.0)


# ---- Animation A: the dot orbits the word, the letters turn to watch it
def anim_orbit(t, p):
    L = A_LEN
    launch = 0.28
    land = L - 0.42
    # orbit parameter: theta from pi (left) through the front, round the back, to pi again
    ax, ay, zc, tilt = 1.18, 0.62, 0.7, 0.34
    u = seg(t, launch, land)
    th = math.pi + 2 * math.pi * ease_io_sine(u)

    def ring(theta):
        return Vector((ax * math.cos(theta), ay * math.sin(theta), zc + tilt * math.sin(theta)))

    # blend from the rest spot into the ring and back out again
    w_in = smoother(seg(t, launch, launch + 0.55))
    w_out = smoother(seg(t, land - 0.55, land))
    w = w_in * (1 - w_out)
    pos = vlerp(DOT_REST, ring(th), w)
    # a little lift at take-off and touch-down so it never scrapes the I
    pos.z += 0.16 * bump(seg(t, launch, launch + 0.55)) + 0.16 * bump(seg(t, land - 0.55, land))
    p.dot = pos
    p.dot_squash = dot_launch_squash(t, launch) * dot_land_squash(t, land)
    # letters follow the dot with their faces (yaw) and lean a touch when it passes in front
    for k, cx in CX.items():
        dx = pos.x - cx
        yaw = 0.42 * w * math.tanh(1.6 * dx)
        lean = -0.10 * w * clamp(-pos.y / ay, 0, 1) * math.exp(-(dx * 2.2) ** 2)
        p.letters[k]["rot"] = Vector((lean, 0, yaw))
    # the I gives a small spring when the dot pushes off and when it comes home
    sI = 1 + 0.05 * damped(seg(t, launch - 0.02, launch + 0.5), 1.4, 4) - 0.06 * damped(seg(t, land, land + 0.45), 1.3, 4)
    p.letters["I"]["scl"] = Vector((1 / math.sqrt(sI), 1 / math.sqrt(sI), sI))


# ---- Animation B: the letters turn one after another, the dot hops clear of the I
def anim_turn(t, p):
    spin = 1.15
    offs = {"I": 0.18, "P": 0.42, "U": 0.66}
    for k, o in offs.items():
        u = seg(t, o, o + spin)
        e = ease_io_cubic(u)
        rise = 0.09 * bump(u)
        p.letters[k]["rot"] = Vector((0, 0, 2 * math.pi * e))
        p.letters[k]["loc"] = Vector((0, 0, rise))
    # dot: crouch, hop high while the I turns under it, land back on the I
    launch, land = 0.26, 0.26 + 1.08
    if launch <= t <= land:
        u = seg(t, launch, land)
        p.dot = arc(DOT_REST, DOT_REST, 0.27, u)
        p.dot.z += 0.09 * bump(u)  # rides on the I's rise
    p.dot_squash = dot_launch_squash(t, launch) * dot_land_squash(t, land)
    # after the U finishes, a tiny settle wave runs back across
    for i, k in enumerate(("U", "P", "I")):
        u = seg(t, 1.95 + 0.08 * i, 2.55 + 0.08 * i)
        s = 1 - 0.035 * damped(u, 1.0, 3)
        p.letters[k]["scl"] = Vector((1 / math.sqrt(s), 1 / math.sqrt(s), s))


# ---- Animation C: the dot hops along the tops of the letters and swings home behind them
HOP_PADS = None


def anim_hop(t, p):
    topP = Vector((CX["P"] - 0.03, 0, TOP + RD))
    topUl = Vector((xU + SHIFT, 0, TOP + RD))
    topUr = Vector((U_RIGHT + SHIFT, 0, TOP + RD))
    # (leave, arrive, from, to, height)
    hops = [
        (0.26, 0.64, DOT_REST, topP, 0.30, "P"),
        (0.74, 1.12, topP, topUl, 0.22, "Ul"),
        (1.22, 1.56, topUl, topUr, 0.17, "Ur"),
    ]
    home0, home1 = 1.70, C_LEN - 0.42

    # letters dip like keys when the dot lands on them
    def press(tk, amp, dur=0.46):
        return amp * damped(seg(t, tk, tk + dur), 1.1, 3.6)

    def sP_at(x):
        return 1 - 0.08 * damped(seg(x, 0.64, 0.64 + 0.46), 1.1, 3.6)

    def sU_at(x):
        return 1 - 0.03 * damped(seg(x, 1.12, 1.58), 1.1, 3.6) - 0.045 * damped(seg(x, 1.56, 2.02), 1.1, 3.6)

    def rock_at(x):
        return 0.11 * damped(seg(x, 1.12, 1.66), 1.0, 3.2) - 0.13 * damped(seg(x, 1.56, 2.25), 1.0, 3.2)

    def u_top(px, x):
        """Where the top of a U arm at world x=px sits at time x (dip and rock applied)."""
        th = -rock_at(x)
        lx, lz = px - CX["U"], TOP * sU_at(x)
        return Vector((CX["U"] + lx * math.cos(th) + lz * math.sin(th), 0, -lx * math.sin(th) + lz * math.cos(th) + RD))

    sP = sP_at(t)
    sU = sU_at(t)
    sI = 1 + 0.045 * damped(seg(t, 0.24, 0.66), 1.4, 4) - 0.06 * damped(seg(t, home1, home1 + 0.5), 1.3, 4)

    pos = Vector(DOT_REST)
    for i, (t0, t1, a, b, h, name) in enumerate(hops):
        if t0 <= t <= t1:
            a = Vector(a)
            if i == 1:
                a.z = TOP * sP_at(t0) + RD
            elif i == 2:
                a = u_top(a.x, t0)
            pos = arc(a, b, h, seg(t, t0, t1))
        nxt = hops[i + 1][0] if i + 1 < len(hops) else home0
        if t1 < t < nxt:  # standing on the pad, riding its dip
            pos = Vector(b)
            if name == "P":
                pos.z = TOP * sP + RD
            else:
                pos = u_top(b.x, t)
    if home0 <= t <= home1:
        u = ease_io_sine(seg(t, home0, home1))
        ang = math.pi * u
        topUr = u_top(topUr.x, home0)
        mid = (topUr + DOT_REST) / 2
        half = (DOT_REST - topUr) / 2
        pos = mid - half * math.cos(ang)
        pos.y += 0.95 * math.sin(ang)
        pos.z += 0.30 * math.sin(ang)
    p.dot = pos

    sq = dot_launch_squash(t, hops[0][0], 0.16, 0.24)
    for t0, t1, *_ in hops:
        sq *= dot_land_squash(t, t1, 0.20, 0.24)
    for t0, t1, *_ in hops[1:]:
        sq *= dot_launch_squash(t, t0, 0.10, 0.09)
    sq *= dot_launch_squash(t, home0, 0.12, 0.12)
    sq *= dot_land_squash(t, home1, 0.24, 0.36)
    p.dot_squash = sq

    p.letters["P"]["scl"] = Vector((1 / math.sqrt(sP), 1 / math.sqrt(sP), sP))
    p.letters["U"]["rot"] = Vector((0, -rock_at(t), 0))
    p.letters["U"]["scl"] = Vector((1 / math.sqrt(sU), 1 / math.sqrt(sU), sU))
    p.letters["I"]["scl"] = Vector((1 / math.sqrt(sI), 1 / math.sqrt(sI), sI))
    # letters glance round at the dot while it swings behind them
    if home0 <= t <= home1 + 0.3:
        w = bump(seg(t, home0, home1 + 0.3))
        for k, cx in CX.items():
            dx = pos.x - cx
            p.letters[k]["rot"].z += -0.28 * w * math.tanh(2 * dx)


def idle(t, p):
    """Very slow float of the whole word; period divides the loop exactly."""
    pass


def pose_at(t):
    t = t % TOTAL
    p = Pose()
    if T_A <= t < T_A + A_LEN:
        anim_orbit(t - T_A, p)
    elif T_B <= t < T_B + B_LEN:
        anim_turn(t - T_B, p)
    elif T_C <= t < T_C + C_LEN:
        anim_hop(t - T_C, p)
    if t >= T_B + B_LEN:
        # the turn left every letter one full turn round; keep counting from there
        for k in CX:
            p.letters[k]["rot"].z += 2 * math.pi
    # holds: a soft breath of the dot so the rest never looks frozen
    for t0 in (T_A + A_LEN, T_B + B_LEN, T_C + C_LEN):
        if t0 <= t < t0 + HOLD:
            u = seg(t, t0, t0 + HOLD)
            p.dot = Vector(DOT_REST) + Vector((0, 0, 0.035 * bump(u)))
    return p


# ---------------------------------------------------------------- scene
def srgb(h):
    h = h.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return (*lin, 1.0)


THEMES = {
    "light": dict(letter="#1b3266", letter_rough=0.34, coat=0.55, dot="#d4a23a", env=0.42, shadow=0.55, key=300, fill=70, rim=220, top=150),
    "dark": dict(letter="#6286d4", letter_rough=0.30, coat=0.55, dot="#e2b04c", env=0.3, shadow=0.75, key=250, fill=70, rim=260, top=150),
}
TH = THEMES[args.theme]

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = args.samples
scene.cycles.use_denoising = True
scene.cycles.use_adaptive_sampling = True
scene.render.film_transparent = True
scene.render.resolution_x = RW
scene.render.resolution_y = RH
scene.render.resolution_percentage = 100
scene.render.fps = FPS
scene.render.use_motion_blur = True
scene.render.motion_blur_shutter = 0.5
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.render.image_settings.color_depth = "8"
scene.view_settings.view_transform = "Standard"
scene.view_settings.look = "None"
scene.cycles.max_bounces = 6
scene.cycles.film_exposure = 1.0

world = bpy.data.worlds.new("w")
scene.world = world
world.use_nodes = True
wn = world.node_tree.nodes
bg = wn.get("Background")
# soft studio gradient for reflections: bright above, darker below
tex = wn.new("ShaderNodeTexCoord")
sep = wn.new("ShaderNodeSeparateXYZ")
ramp = wn.new("ShaderNodeValToRGB")
ramp.color_ramp.elements[0].position = 0.35
ramp.color_ramp.elements[0].color = (0.18, 0.2, 0.24, 1)
ramp.color_ramp.elements[1].position = 0.75
ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1)
mapr = wn.new("ShaderNodeMapRange")
mapr.inputs["From Min"].default_value = -1
mapr.inputs["From Max"].default_value = 1
world.node_tree.links.new(tex.outputs["Generated"], sep.inputs[0])
tex2 = wn.new("ShaderNodeTexCoord")
world.node_tree.links.new(tex2.outputs["Normal"], sep.inputs[0])
world.node_tree.links.new(sep.outputs["Z"], mapr.inputs["Value"])
world.node_tree.links.new(mapr.outputs["Result"], ramp.inputs["Fac"])
world.node_tree.links.new(ramp.outputs["Color"], bg.inputs["Color"])
bg.inputs["Strength"].default_value = TH["env"]


def mat_letter():
    m = bpy.data.materials.new("letter")
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = srgb(TH["letter"])
    b.inputs["Roughness"].default_value = TH["letter_rough"]
    b.inputs["Coat Weight"].default_value = TH["coat"]
    b.inputs["Coat Roughness"].default_value = 0.08
    b.inputs["Specular IOR Level"].default_value = 0.5
    return m


def mat_dot():
    m = bpy.data.materials.new("dot")
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = srgb(TH["dot"])
    b.inputs["Metallic"].default_value = 1.0
    b.inputs["Roughness"].default_value = 0.22
    b.inputs["Coat Weight"].default_value = 0.3
    return m


M_LET = mat_letter()
M_DOT = mat_dot()


def path_points(spec, step=0.02):
    """spec: list of ('L', (x,z)) points or ('A', (cx,cz), r, a0, a1) arcs; returns sampled (x,z)."""
    pts = []
    for s in spec:
        if s[0] == "L":
            if pts:
                x0, z0 = pts[-1]
                x1, z1 = s[1]
                n = max(1, int(math.hypot(x1 - x0, z1 - z0) / step))
                for i in range(1, n + 1):
                    pts.append((lerp(x0, x1, i / n), lerp(z0, z1, i / n)))
            else:
                pts.append(s[1])
        else:
            _, (cx, cz), r, a0, a1 = s
            n = max(4, int(abs(a1 - a0) * r / step))
            for i in range(0, n + 1):
                a = lerp(a0, a1, i / n)
                pts.append((cx + r * math.cos(a), cz + r * math.sin(a)))
    # dedupe near points
    out = [pts[0]]
    for q in pts[1:]:
        if math.hypot(q[0] - out[-1][0], q[1] - out[-1][1]) > 1e-4:
            out.append(q)
    return out


def make_tube(name, pts, ends, pivot_x, parent):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = R
    cu.bevel_resolution = 10
    cu.use_fill_caps = False
    sp = cu.splines.new("POLY")
    sp.points.add(len(pts) - 1)
    for i, (x, z) in enumerate(pts):
        sp.points[i].co = (x + SHIFT - pivot_x, 0, z, 1)
    sp.use_smooth = True
    ob = bpy.data.objects.new(name, cu)
    ob.data.materials.append(M_LET)
    bpy.context.collection.objects.link(ob)
    ob.parent = parent
    for j, (x, z) in enumerate(ends):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=R * 0.999, location=(x + SHIFT - pivot_x, 0, z))
        s = bpy.context.active_object
        s.name = f"{name}_cap{j}"
        bpy.ops.object.shade_smooth()
        s.data.materials.append(M_LET)
        s.parent = parent
    return ob


def letter_root(k):
    e = bpy.data.objects.new(f"root_{k}", None)
    bpy.context.collection.objects.link(e)
    e.location = (CX[k], 0, 0)
    e.rotation_mode = "XYZ"
    return e


roots = {k: letter_root(k) for k in CX}

# I
make_tube("I", path_points([("L", (xI, R)), ("L", (xI, TOP - R))]), [(xI, R), (xI, TOP - R)], CX["I"], roots["I"])
# P
rf = 0.12
p_spec = [
    ("L", (xP, R)),
    ("L", (xP, TOP - R - rf)),
    ("A", (xP + rf, TOP - R - rf), rf, math.pi, math.pi / 2),
    ("L", (xP + P_L, TOP - R)),
    ("A", (xP + P_L, TOP - R - P_RB), P_RB, math.pi / 2, -math.pi / 2),
    ("L", (xP, TOP - R - 2 * P_RB)),
]
make_tube("P", path_points(p_spec), [(xP, R), (xP + 0.0, TOP - R - 2 * P_RB)], CX["P"], roots["P"])
# U
u_spec = [
    ("L", (xU, TOP - R)),
    ("L", (xU, R + U_R)),
    ("A", (xU + U_R, R + U_R), U_R, math.pi, 2 * math.pi),
    ("L", (U_RIGHT, TOP - R)),
]
make_tube("U", path_points(u_spec), [(xU, TOP - R), (U_RIGHT, TOP - R)], CX["U"], roots["U"])

# the dot
bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=RD, location=(0, 0, 0))
dot_mesh = bpy.context.active_object
bpy.ops.object.shade_smooth()
dot_mesh.data.materials.append(M_DOT)
dot_mesh.name = "dot_mesh"
dot = bpy.data.objects.new("dot", None)
bpy.context.collection.objects.link(dot)
dot.rotation_mode = "QUATERNION"
dot_mesh.parent = dot

# shadow catcher floor
bpy.ops.mesh.primitive_plane_add(size=12, location=(0, 0, 0))
floor = bpy.context.active_object
floor.is_shadow_catcher = True
floor.visible_glossy = False

# lights
def area(name, loc, target, size, energy, color=(1, 1, 1), shadow=False):
    ld = bpy.data.lights.new(name, "AREA")
    ld.use_shadow = shadow
    ld.size = size
    ld.energy = energy
    ld.color = color
    lo = bpy.data.objects.new(name, ld)
    bpy.context.collection.objects.link(lo)
    lo.location = loc
    d = Vector(target) - Vector(loc)
    lo.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    return lo

area("key", (-2.6, -3.2, 3.6), (0, 0, 0.6), 2.6, TH["key"], (1.0, 0.98, 0.95))
area("fill", (3.2, -2.6, 1.4), (0, 0, 0.6), 3.5, TH["fill"], (0.92, 0.95, 1.0))
area("rim", (1.2, 3.4, 2.8), (0, 0, 0.7), 2.0, TH["rim"])
area("top", (-0.4, -0.9, 4.5), (0, 0, 0.6), 3.0, TH["top"], shadow=True)

# camera
cam_d = bpy.data.cameras.new("cam")
cam_d.lens = 54
cam = bpy.data.objects.new("cam", cam_d)
bpy.context.collection.objects.link(cam)
cam.location = (0, -4.6, 1.42)
look = Vector((0, 0, 0.82))
cam.rotation_euler = (look - cam.location).to_track_quat("-Z", "Y").to_euler()
scene.camera = cam


# ---------------------------------------------------------------- keyframes
def apply_pose(p, frame):
    for k, root in roots.items():
        L = p.letters[k]
        root.location = (CX[k] + L["loc"].x, L["loc"].y, L["loc"].z)
        root.rotation_euler = Euler((L["rot"].x, L["rot"].y, L["rot"].z), "XYZ")
        root.scale = L["scl"]
        root.keyframe_insert("location", frame=frame)
        root.keyframe_insert("rotation_euler", frame=frame)
        root.keyframe_insert("scale", frame=frame)
    # dot: squash vertically (keep bottom on its spot); stretch along velocity
    sq = p.dot_squash
    dot.location = p.dot - Vector((0, 0, (1 - sq) * RD))
    dot.scale = (1 / math.sqrt(sq), 1 / math.sqrt(sq), sq)
    dot.keyframe_insert("location", frame=frame)
    dot.keyframe_insert("scale", frame=frame)


SUB = 4
n_frames = int(round(TOTAL * FPS))
for i in range(0, n_frames * SUB + SUB + 1):
    f = i / SUB
    apply_pose(pose_at(f / FPS), 1 + f)

for ob in list(roots.values()) + [dot]:
    if ob.animation_data and ob.animation_data.action:
        act = ob.animation_data.action
        fcs = []
        try:
            fcs = list(act.fcurves)
        except AttributeError:
            for layer in act.layers:
                for strip in layer.strips:
                    for cb in strip.channelbags:
                        fcs.extend(cb.fcurves)
        for fc in fcs:
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"

scene.frame_start = 1
scene.frame_end = n_frames
print(f"TOTAL {TOTAL:.2f}s frames {n_frames} @ {FPS}fps; A {T_A} B {T_B} C {T_C}")

if args.blend:
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(args.blend))

os.makedirs(args.out, exist_ok=True)
if args.still:
    for s in args.still.split(","):
        fr = int(round(float(s) * FPS)) + 1
        scene.frame_set(fr)
        scene.render.filepath = os.path.abspath(os.path.join(args.out, f"still_{float(s):05.2f}.png"))
        bpy.ops.render.render(write_still=True)
else:
    a, b = 1, n_frames
    if args.frames:
        a, b = (int(v) for v in args.frames.split(":"))
    for fr in range(a, b + 1):
        scene.frame_set(fr)
        scene.render.filepath = os.path.abspath(os.path.join(args.out, f"f{fr:04d}.png"))
        bpy.ops.render.render(write_still=True)
