"""KnowledgeHub IPU loader v2: three playful, physically-timed animations.

  Bounce : the dot hops off the I, bounces on the P like a trampoline, lands in the U's
           cradle, and the U flings it back home in a big arc.
  Rally  : the letters jump to head the dot to each other, like a volleyball rally.
  Swirl  : the dot swoops around the word in 3D; the letters turn to watch it.

All motion uses gravity arcs, velocity-matched contacts and damped springs, so nothing
moves in straight lines or at constant speed. Every animation starts and ends at rest.
"""
import argparse, math, sys
import os
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bpy
from mathutils import Vector, Matrix, Quaternion
from mathutils.bvhtree import BVHTree
import scene as S

ap = argparse.ArgumentParser()
ap.add_argument("--theme", default="light")
ap.add_argument("--ball", default="")
ap.add_argument("--out", default="out/test")
ap.add_argument("--fps", type=int, default=30)
ap.add_argument("--res", default="300x200")
ap.add_argument("--samples", type=int, default=40)
ap.add_argument("--frames", default="")
ap.add_argument("--check", action="store_true")
ap.add_argument("--blend", default="")
ap.add_argument("--dump", default="")
a = ap.parse_args(sys.argv[1:])
FPS = a.fps
DARK = a.theme == "dark"

# ------------------------------------------------------------------ scene
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
S.setup_render(sc, tuple(int(v) for v in a.res.split("x")), FPS, a.samples, blur=True)
sc.render.use_persistent_data = True
S.world(sc, 0.30 if DARK else 0.42)
LET_COL = "#7d97d6" if DARK else "#1b2f5e"
BALL_COL = a.ball or "#ff5a4f"
M_LET = S.principled("let", LET_COL, 0.46, coat=0.22, coat_rough=0.12)
M_BALL = S.principled("ball", BALL_COL, 0.2, coat=1.0, coat_rough=0.03)
LET, INFO = S.build_word(os.path.join(HERE, "GSF-560-R.ttf"), M_LET, depth=0.13, bevel=0.035, tracking=0.2)
for o in LET.values():
    o.rotation_mode = "XYZ"
CX = {k: LET[k].location.x for k in LET}
bI = S.bounds(LET["I"])
R = round((bI[1] - bI[0]) * 0.6, 4)
GAP = 0.15
TOP = 1.0
HOVER = Vector((CX["I"], 0.0, TOP + GAP + R))

bm = S.ball(R, M_BALL)
BALL = bpy.data.objects.new("ball", None)
sc.collection.objects.link(BALL)
BALL.rotation_mode = "QUATERNION"
bm.parent = BALL
S.floor_catcher()
S.area("key", (-2.6, -3.2, 3.6), (0, 0, 0.7), 2.6, 250 if DARK else 260, (1, .98, .95))
S.area("fill", (3.2, -2.6, 1.4), (0, 0, .7), 3.5, 60, (.92, .95, 1))
S.area("rim", (1.2, 3.4, 2.8), (0, 0, .8), 2.0, 240 if DARK else 200)
S.area("top", (-0.4, -0.9, 4.8), (0, 0, .7), 3.0, 160, shadow=True)
CAM = S.camera(sc, 50, (0, -5.6, 1.55), (0, 0, 1.0))

# geometry probes on the rest pose
bpy.context.view_layer.update()
BVH = {}
for k, o in LET.items():
    me = o.data
    BVH[k] = BVHTree.FromPolygons([v.co.copy() for v in me.vertices], [list(p.vertices) for p in me.polygons])


def rest_z(k, x, y=0.0, r=R):
    """Lowest z for a ball centre over world x where it just touches letter k (rest pose)."""
    lo, hi = 0.2, 3.0
    for _ in range(40):
        mid = (lo + hi) / 2
        p = Vector((x - CX[k], y, mid))
        hit = BVH[k].find_nearest(p)
        d = (hit[0] - p).length if hit[0] else 9
        inside = BVH[k].ray_cast(p, Vector((0, 0, -1)))
        if d < r:
            lo = mid
        else:
            hi = mid
    return hi


xP_land = CX["P"] - INFO["w"]["P"] * 0.12
zP_land = rest_z("P", xP_land)
xU = CX["U"]
zU_land = rest_z("U", xU)
TOPS = {"I": TOP, "P": zP_land - R, "U": zU_land - R}
print("GEOM R", R, "CX", CX, "P land", xP_land, zP_land, "U cradle", zU_land, "total", INFO["total"])

# ------------------------------------------------------------------ maths helpers
G = 9.0


def clamp(v, a=0.0, b=1.0):
    return a if v < a else b if v > b else v


def smooth(u):
    u = clamp(u)
    return u * u * (3 - 2 * u)


def smoother(u):
    u = clamp(u)
    return u * u * u * (u * (u * 6 - 15) + 10)


class Seg:
    def __init__(s, t0, t1):
        s.t0, s.t1 = t0, t1


class Hermite(Seg):
    """Cubic Hermite in time for position, with given end velocities."""
    def __init__(s, t0, dur, p0, v0, p1, v1, mode="contact", letter=None, share=0.3):
        super().__init__(t0, t0 + dur)
        s.p0, s.v0, s.p1, s.v1, s.T = Vector(p0), Vector(v0), Vector(p1), Vector(v1), dur
        s.mode, s.letter, s.share = mode, letter, share

    def at(s, t):
        u = clamp((t - s.t0) / s.T)
        h00 = 2 * u ** 3 - 3 * u ** 2 + 1
        h10 = u ** 3 - 2 * u ** 2 + u
        h01 = -2 * u ** 3 + 3 * u ** 2
        h11 = u ** 3 - u ** 2
        p = s.p0 * h00 + s.v0 * (h10 * s.T) + s.p1 * h01 + s.v1 * (h11 * s.T)
        d00 = (6 * u ** 2 - 6 * u) / s.T
        d10 = 3 * u ** 2 - 4 * u + 1
        d01 = (-6 * u ** 2 + 6 * u) / s.T
        d11 = 3 * u ** 2 - 2 * u
        v = s.p0 * d00 + s.v0 * d10 + s.p1 * d01 + s.v1 * d11
        return p, v


class Ballistic(Seg):
    """Gravity arc from p0 to p1 that peaks at absolute height apex."""
    def __init__(s, t0, p0, p1, apex):
        p0, p1 = Vector(p0), Vector(p1)
        apex = max(apex, p0.z + 1e-3, p1.z + 1e-3)
        vz = math.sqrt(2 * G * (apex - p0.z))
        T = vz / G + math.sqrt(2 * (apex - p1.z) / G)
        super().__init__(t0, t0 + T)
        s.p0, s.T = p0, T
        s.v0 = Vector(((p1.x - p0.x) / T, (p1.y - p0.y) / T, vz))
        s.mode = "fly"

    def at(s, t):
        tt = t - s.t0
        p = s.p0 + s.v0 * tt + Vector((0, 0, -0.5 * G * tt * tt))
        v = s.v0 + Vector((0, 0, -G * tt))
        return p, v

    def v1(s):
        return s.at(s.t1)[1]


class Settle(Seg):
    """Arrive at a hover point with velocity v and settle on a soft spring."""
    def __init__(s, t0, dur, p, v, f=2.1, zeta=0.42):
        super().__init__(t0, t0 + dur)
        s.p, s.v, s.T = Vector(p), Vector(v), dur
        s.w = 2 * math.pi * f
        s.z = zeta
        s.wd = s.w * math.sqrt(1 - zeta * zeta)
        s.mode = "hover"

    def at(s, t):
        tt = t - s.t0
        e = math.exp(-s.z * s.w * tt)
        k = e * math.sin(s.wd * tt) / s.wd
        dk = e * (s.wd * math.cos(s.wd * tt) - s.z * s.w * math.sin(s.wd * tt)) / s.wd
        win = 1 - smoother((tt - 0.55 * s.T) / (0.45 * s.T))
        dwin = 0.0
        return s.p + s.v * (k * win), s.v * (dk * win)


class Spline(Seg):
    """Smooth 3D path (centripetal Catmull-Rom) travelled with gravity-like speed."""
    def __init__(s, t0, pts, v_top=1.6, gfac=0.55):
        s.pts = [Vector(p) for p in pts]
        P = [s.pts[0] * 2 - s.pts[1]] + s.pts + [s.pts[-1] * 2 - s.pts[-2]]
        samples = []
        for i in range(1, len(P) - 2):
            p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
            for j in range(200):
                samples.append(s._cr(p0, p1, p2, p3, j / 200))
        samples.append(s.pts[-1].copy())
        zmax = max(q.z for q in samples)
        times = [0.0]
        for q0, q1 in zip(samples, samples[1:]):
            zm = (q0.z + q1.z) / 2
            v = math.sqrt(v_top ** 2 + 2 * G * gfac * (zmax - zm))
            times.append(times[-1] + (q1 - q0).length / v)
        s.samples, s.times = samples, times
        super().__init__(t0, t0 + times[-1])
        s.mode = "fly"

    @staticmethod
    def _cr(p0, p1, p2, p3, u, alpha=0.5):
        def tj(ti, a, b):
            return ti + max((b - a).length, 1e-6) ** alpha
        t0 = 0
        t1 = tj(t0, p0, p1)
        t2 = tj(t1, p1, p2)
        t3 = tj(t2, p2, p3)
        t = t1 + (t2 - t1) * u
        A1 = p0 * ((t1 - t) / (t1 - t0)) + p1 * ((t - t0) / (t1 - t0))
        A2 = p1 * ((t2 - t) / (t2 - t1)) + p2 * ((t - t1) / (t2 - t1))
        A3 = p2 * ((t3 - t) / (t3 - t2)) + p3 * ((t - t2) / (t3 - t2))
        B1 = A1 * ((t2 - t) / (t2 - t0)) + A2 * ((t - t0) / (t2 - t0))
        B2 = A2 * ((t3 - t) / (t3 - t1)) + A3 * ((t - t1) / (t3 - t1))
        return B1 * ((t2 - t) / (t2 - t1)) + B2 * ((t - t1) / (t2 - t1))

    def at(s, t):
        tt = clamp(t - s.t0, 0, s.times[-1])
        import bisect
        i = min(max(bisect.bisect_right(s.times, tt) - 1, 0), len(s.times) - 2)
        u = (tt - s.times[i]) / max(s.times[i + 1] - s.times[i], 1e-9)
        p = s.samples[i].lerp(s.samples[i + 1], u)
        v = (s.samples[i + 1] - s.samples[i]) / max(s.times[i + 1] - s.times[i], 1e-9)
        return p, v

    def v_start(s):
        return s.at(s.t0 + 1e-4)[1]

    def v_end(s):
        return s.at(s.t1 - 1e-4)[1]


class Hold(Seg):
    def __init__(s, t0, t1, p):
        super().__init__(t0, t1)
        s.p = Vector(p)
        s.mode = "hover"

    def at(s, t):
        return s.p.copy(), Vector()


def contact_dip_end(p0, v_in, v_out, Tc):
    """Contact keeps moving horizontally with the average horizontal speed."""
    d = (v_in + v_out) * 0.5 * Tc
    return Vector((p0.x + d.x, p0.y + d.y, p0.z))


# ------------------------------------------------------------------ letter channels
class Channel:
    """A damped spring per letter channel, with couplings, targets and kicks."""
    def __init__(s, f, zeta, rest=0.0):
        s.w = 2 * math.pi * f
        s.zeta = zeta
        s.rest = rest
        s.couple = []     # (t0, t1, fn(t) -> value)
        s.kicks = []      # (t, dv)
        s.target = None   # fn(t) -> target value
        s.vel_keep = 0.6  # share of coupled velocity kept when released

    def simulate(s, t0, t1, dt=1 / 1200):
        n = int(math.ceil((t1 - t0) / dt)) + 2
        xs, x, v = [], s.rest, 0.0
        kicks = sorted(s.kicks)
        ki = 0
        prev_c = None
        for i in range(n):
            t = t0 + i * dt
            c = None
            for (ca, cb, fn) in s.couple:
                if ca <= t <= cb:
                    c = fn(t)
                    break
            if c is not None:
                if prev_c is not None:
                    v = (c - prev_c) / dt
                x = c
                prev_c = c
            else:
                if prev_c is not None:
                    v *= s.vel_keep
                    prev_c = None
                while ki < len(kicks) and kicks[ki][0] <= t:
                    v += kicks[ki][1]
                    ki += 1
                tgt = s.rest + (s.target(t) if s.target else 0.0)
                acc = -s.w * s.w * (x - tgt) - 2 * s.zeta * s.w * v
                v += acc * dt
                x += v * dt
            xs.append(x)
        s.t0s, s.dt, s.xs = t0, dt, xs

    def at(s, t):
        i = (t - s.t0s) / s.dt
        i0 = int(math.floor(i))
        if i0 < 0:
            return s.xs[0]
        if i0 >= len(s.xs) - 1:
            return s.xs[-1]
        f = i - i0
        return s.xs[i0] * (1 - f) + s.xs[i0 + 1] * f


def new_letters():
    L = {}
    for k in LET:
        L[k] = {
            "sz": Channel(3.1, 0.16, 1.0),   # vertical squash/stretch (jelly)
            "tilt": Channel(2.4, 0.2),        # rotation about y (side wobble)
            "yaw": Channel(1.7, 0.55),        # rotation about z (turning to watch)
            "lean": Channel(2.0, 0.35),       # rotation about x (nod)
            "lz": Channel(1.0, 1.0),          # lift (jumps, coupled only)
        }
    return L


# ------------------------------------------------------------------ animations
class Anim:
    def __init__(s, name, t0):
        s.name, s.t0 = name, t0
        s.segs = []
        s.L = new_letters()
        s.tie_I = True   # hover follows the I's top

    def ball_at(s, t):
        for g in s.segs:
            if g.t0 <= t <= g.t1:
                return g
        return s.segs[-1] if t > s.segs[-1].t1 else s.segs[0]

    def finish(s, t_end):
        s.t1 = t_end
        for k in s.L:
            for ch in s.L[k].values():
                ch.simulate(s.t0, t_end + 0.01)


def launch(t0, p0, v_out, dur):
    """Anticipation: the dot dips, then springs away with v_out (cubic Hermite from rest)."""
    p1 = Vector(p0) + Vector((v_out.x * dur / 3, v_out.y * dur / 3, 0))
    return Hermite(t0, dur, p0, Vector(), p1, v_out, mode="launch")


def add_contact(A, t, p_in, v_in, v_out, Tc, letter, share=0.3):
    p_out = contact_dip_end(p_in, v_in, v_out, Tc)
    seg = Hermite(t, Tc, p_in, v_in, p_out, v_out, mode="contact", letter=letter, share=share)
    A.segs.append(seg)
    top0 = TOPS[letter]

    def coupled(tt, seg=seg, top0=top0):
        p, _ = seg.at(tt)
        rest_c = seg.p0.z + (seg.p1.z - seg.p0.z) * clamp((tt - seg.t0) / seg.T)
        d = max(0.0, rest_c - p.z)
        return 1.0 - d * (1 - seg.share) / top0
    A.L[letter]["sz"].couple.append((seg.t0, seg.t1, coupled))
    # sideways wobble from the horizontal push
    A.L[letter]["tilt"].kicks.append((seg.t1, (v_in.x + v_out.x) * 0.25))
    return seg, p_out


def add_chain(A, letter, t, p_start, v_start, chain, share=0.3):
    """Ball stays in contact with a letter through several Hermite pieces; the letter
    squashes exactly as much as the ball sinks. Returns the last piece."""
    top0 = TOPS[letter]
    ref = p_start.z
    p, v = Vector(p_start), Vector(v_start)
    seg = None
    for (p1, v1, dur) in chain:
        seg = Hermite(t, dur, p, v, p1, v1, mode="contact", letter=letter, share=share)
        seg.ref = ref
        A.segs.append(seg)

        def coupled(tt, seg=seg):
            q, _ = seg.at(tt)
            d = max(0.0, seg.ref - q.z)
            return 1.0 - d * (1 - seg.share) / top0
        A.L[letter]["sz"].couple.append((seg.t0, seg.t1, coupled))
        t, p, v = seg.t1, Vector(p1), Vector(v1)
    return seg


def tie_hover_letter(A, letter, seg_launch):
    """While the dot loads up for a launch, the letter under it compresses in sympathy."""
    def coupled(tt, seg=seg_launch):
        p, _ = seg.at(tt)
        d = max(0.0, seg.p0.z - p.z)
        return 1.0 - d * 0.55 / TOPS[letter]
    A.L[letter]["sz"].couple.append((seg_launch.t0, seg_launch.t1, coupled))


# ---- A: Bounce ------------------------------------------------------------
def anim_bounce(t0):
    A = Anim("Bounce", t0)
    pP = Vector((xP_land, 0, zP_land))
    pU = Vector((xU, 0, zU_land))
    Tc = 0.13
    # arcs
    arc1 = Ballistic(0, HOVER, pP, HOVER.z + 0.42)
    seg_l = launch(t0, HOVER, arc1.v0, 0.30)
    A.segs.append(seg_l)
    tie_hover_letter(A, "I", seg_l)
    A.L["I"]["sz"].vel_keep = 0.35
    arc1 = Ballistic(seg_l.t1, seg_l.p1, pP, HOVER.z + 0.42)
    A.segs.append(arc1)
    # bounce on P towards U
    pPo = contact_dip_end(pP, arc1.v1(), Vector((1.2, 0, 3.2)), Tc)
    arc2 = Ballistic(0, pPo, pU, zU_land + 0.62)
    c1, pPo = add_contact(A, arc1.t1, pP, arc1.v1(), arc2.v0, Tc, "P")
    arc2 = Ballistic(c1.t1, pPo, pU, zU_land + 0.62)
    A.segs.append(arc2)
    # the U catches it, bounces it once in its cradle, winds up, and flings it home
    home = Ballistic(0, pU, HOVER, HOVER.z + 0.62)
    v_in = arc2.v1()
    low1 = pU + Vector((0.03, 0, -0.10))
    mid = pU + Vector((0.035, 0, 0.035))
    low2 = pU + Vector((0.02, 0, -0.14))
    chain = [
        (low1, Vector((0.05, 0, 0)), 0.13),      # catch: sinks in
        (mid, Vector((0, 0, 0)), 0.20),           # springs back up a little
        (low2, Vector((0, 0, 0)), 0.30),          # slow squeeze (wind-up)
        (pU, home.v0, 0.11),                      # fling
    ]
    c3 = add_chain(A, "U", arc2.t1, pU, v_in, chain, share=0.28)
    A.L["U"]["tilt"].kicks.append((c3.t1, -0.9))
    A.L["U"]["lean"].kicks.append((c3.t1, 0.6))
    home = Ballistic(c3.t1, pU, HOVER, HOVER.z + 0.62)
    A.segs.append(home)
    st = Settle(home.t1, 0.78, HOVER, home.v1())
    A.segs.append(st)
    # the I catches: dips with the dot's arrival
    A.L["I"]["sz"].kicks.append((home.t1, home.v1().z * 0.32))
    A.L["P"]["lean"].kicks.append((c1.t1, -0.5))
    A.finish(st.t1)
    return A


# ---- B: Rally -------------------------------------------------------------
def letter_jump(A, k, t_apex, h, crouch=0.17, squat=0.16):
    """Letter k crouches, jumps so its apex lands at t_apex, then lands and wobbles."""
    vz = math.sqrt(2 * G * h)
    t_up = vz / G
    t_take = t_apex - t_up
    t_crouch = t_take - crouch
    t_land = t_apex + t_up
    ch = A.L[k]

    def lift(tt):
        if tt < t_take or tt > t_land:
            return 0.0
        x = tt - t_take
        return vz * x - 0.5 * G * x * x
    ch["lz"].couple.append((t_crouch - 0.2, t_land + 0.0001, lift))

    def crouch_fn(tt):
        u = (tt - t_crouch) / crouch
        return 1.0 - squat * math.sin(math.pi * 0.5 * clamp(u)) ** 2
    ch["sz"].couple.append((t_crouch, t_take, crouch_fn))
    ch["sz"].kicks.append((t_take + 1e-3, 2.6))     # takeoff stretch
    ch["sz"].kicks.append((t_land, -vz * 0.55))     # landing squash
    return t_take, t_land


def anim_rally(t0):
    A = Anim("Rally", t0)
    hP, hU = 0.30, 0.30
    Tc = 0.09
    pP = Vector((CX["P"] - 0.05, 0, TOPS["P"] + hP + R))
    pU = Vector((CX["U"], 0, TOPS["U"] + hU + R + 0.0))
    pU.z = TOP + hU + R
    arc1 = Ballistic(0, HOVER, pP, HOVER.z + 0.55)
    seg_l = launch(t0, HOVER, arc1.v0, 0.30)
    A.segs.append(seg_l)
    tie_hover_letter(A, "I", seg_l)
    A.L["I"]["sz"].vel_keep = 0.35
    arc1 = Ballistic(seg_l.t1, seg_l.p1, pP, HOVER.z + 0.55)
    A.segs.append(arc1)
    letter_jump(A, "P", arc1.t1 + Tc * 0.5, hP)
    arc2 = Ballistic(0, pP, pU, pU.z + 0.42)
    c1, pPo = add_contact(A, arc1.t1, pP, arc1.v1(), arc2.v0, Tc, "P", share=0.45)
    A.L["P"]["sz"].couple[-1] = (c1.t0, c1.t1, lambda tt: 1.0)   # P is in the air: no squash coupling
    A.L["P"]["tilt"].kicks.append((c1.t1, 0.9))
    arc2 = Ballistic(c1.t1, pPo, pU, pU.z + 0.42)
    A.segs.append(arc2)
    letter_jump(A, "U", arc2.t1 + Tc * 0.5, hU)
    home = Ballistic(0, pU, HOVER, HOVER.z + 0.72)
    c2, pUo = add_contact(A, arc2.t1, pU, arc2.v1(), home.v0, Tc, "U", share=0.45)
    A.L["U"]["sz"].couple[-1] = (c2.t0, c2.t1, lambda tt: 1.0)
    A.L["U"]["tilt"].kicks.append((c2.t1, -1.1))
    home = Ballistic(c2.t1, pUo, HOVER, HOVER.z + 0.72)
    A.segs.append(home)
    # the I hops up to meet it and they land together
    st = Settle(home.t1, 0.78, HOVER, home.v1())
    A.segs.append(st)
    A.L["I"]["sz"].kicks.append((home.t1, home.v1().z * 0.36))
    A.L["I"]["tilt"].kicks.append((home.t1, home.v1().x * 0.25))
    A.finish(st.t1)
    return A


# ---- C: Swirl -------------------------------------------------------------
def anim_swirl(t0):
    A = Anim("Swirl", t0)
    xI, xP, xU2 = CX["I"], CX["P"], CX["U"]
    pts = [
        HOVER + Vector((0.16, -0.12, 0.40)),
        Vector((xP - 0.05, -0.62, 1.55)),
        Vector((xU2 + 0.36, -0.58, 0.8)),
        Vector((xU2 + 0.62, 0.12, 1.02)),
        Vector((xU2 - 0.05, 0.62, 1.22)),
        Vector((xP - 0.2, 0.62, 1.30)),
        Vector((xI - 0.45, 0.2, 1.58)),
        Vector((xI - 0.22, -0.22, 1.72)),
        HOVER + Vector((0.0, 0.0, 0.0)),
    ]
    sp = Spline(0, pts)
    seg_l = Hermite(t0, 0.36, HOVER, Vector(), pts[0], sp.v_start(), mode="launch")
    # replace launch with anticipation dip: start moving down first
    A.segs.append(seg_l)
    sp = Spline(seg_l.t1, pts)
    A.segs.append(sp)
    st = Settle(sp.t1, 0.8, HOVER, sp.v_end())
    A.segs.append(st)
    A.L["I"]["sz"].kicks.append((sp.t1, sp.v_end().z * 0.3))
    t_on, t_off = seg_l.t1 - 0.1, sp.t1 - 0.25

    def env(t):
        return smooth((t - t_on) / 0.35) * (1 - smooth((t - t_off) / 0.4))
    for k in LET:
        def yaw_t(t, k=k):
            p, _ = A.ball_at(t).at(t)
            dx, dy = p.x - CX[k], p.y
            return env(t) * clamp(math.atan2(dx, 1.4 - dy) * 0.55, -0.5, 0.5)

        def lean_t(t, k=k):
            p, _ = A.ball_at(t).at(t)
            return env(t) * clamp(-(p.z - 1.0) * 0.18, -0.25, 0.25)
        A.L[k]["yaw"].target = yaw_t
        A.L[k]["lean"].target = lean_t
    A.finish(st.t1)
    return A


# ------------------------------------------------------------------ timeline
HOLD = 0.2
ANIMS = []
t = 0.0
for fn in (anim_bounce, anim_rally, anim_swirl):
    an = fn(t)
    ANIMS.append(an)
    t = an.t1 + HOLD
TOTAL = t
SEGMENTS = [round(an.t0, 3) for an in ANIMS]
print("TIMELINE", [(an.name, round(an.t0, 3), round(an.t1, 3)) for an in ANIMS], "TOTAL", round(TOTAL, 3))


def anim_at(t):
    for an in ANIMS:
        if an.t0 <= t <= an.t1:
            return an
    return None


def pose_at(t):
    an = anim_at(t)
    letters = {}
    for k in LET:
        if an is None:
            letters[k] = dict(sz=1.0, tilt=0.0, yaw=0.0, lean=0.0, lz=0.0)
        else:
            win = 1 - smoother((t - (an.t1 - 0.22)) / 0.22)
            c = an.L[k]
            letters[k] = dict(
                sz=1.0 + (c["sz"].at(t) - 1.0) * win,
                tilt=c["tilt"].at(t) * win, yaw=c["yaw"].at(t) * win,
                lean=c["lean"].at(t) * win, lz=c["lz"].at(t) * win)
    if an is None:
        return letters, HOVER.copy(), Vector((0, 0, 1)), 1.0, "hover"
    g = an.ball_at(t)
    p, v = g.at(t)
    mode = g.mode
    # deformation
    if mode == "contact":
        rest_c = getattr(g, "ref", g.p0.z + (g.p1.z - g.p0.z) * clamp((t - g.t0) / g.T))
        d = max(0.0, rest_c - p.z)
        fac = max(0.76, 1.0 - g.share * d / R)
        dirv = Vector((0, 0, 1))
        p = p + Vector((0, 0, -(1 - fac) * R * 0.0))
    else:
        sp = v.length
        # fade stretch near contacts
        near = 1.0
        for h in an.segs:
            if getattr(h, "mode", "") == "contact":
                dt = min(abs(t - h.t0), abs(t - h.t1))
                if h.t0 <= t <= h.t1:
                    dt = 0
                near = min(near, smooth(dt / 0.07))
        fac = 1.0 + min(0.16, 0.028 * sp) * near
        dirv = v.normalized() if sp > 1e-4 else Vector((0, 0, 1))
        if mode == "hover":
            # soft squash when the spring compresses below the hover point
            d = HOVER.z - p.z
            if d > 0:
                fac = 1.0 - min(0.18, d * 0.9)
                dirv = Vector((0, 0, 1))
    # hover rides with the I's top
    if mode in ("hover", "launch"):
        p = p + Vector((0, 0, (letters["I"]["sz"] - 1.0) * TOP + letters["I"]["lz"]))
    return letters, p, dirv, fac, mode


# ------------------------------------------------------------------ framing
from bpy_extras.object_utils import world_to_camera_view


def frame_points():
    pts = []
    tt = 0.0
    while tt < TOTAL:
        letters, p, _, _, _ = pose_at(tt)
        for d in ((R, 0, 0), (-R, 0, 0), (0, 0, R * 1.1), (0, 0, -R), (0, -R, 0)):
            pts.append(p + Vector(d))
        for k in LET:
            lz = letters[k]["lz"]
            sz = letters[k]["sz"]
            w = INFO["w"][k] / 2 + 0.05
            pts += [Vector((CX[k] - w, -0.12, 0)), Vector((CX[k] + w, -0.12, lz + TOP * sz + 0.03))]
        tt += 1 / 60
    return pts


PTS = frame_points()
margin = 0.05
for it in range(30):
    bpy.context.view_layer.update()
    cs = [world_to_camera_view(sc, CAM, q) for q in PTS]
    xs = [c.x for c in cs]
    ys = [c.y for c in cs]
    span = max(max(xs) - min(xs), (max(ys) - min(ys)))
    need = max((max(xs) - min(xs)) / (1 - 2 * margin), (max(ys) - min(ys)) / (1 - 2 * margin))
    CAM.data.lens *= 1 / need
    cy = (max(ys) + min(ys)) / 2
    cx = (max(xs) + min(xs)) / 2
    CAM.data.shift_y += (cy - 0.5) * (RH := sc.render.resolution_y) / max(sc.render.resolution_x, RH) * 1.0
    CAM.data.shift_x += (cx - 0.5)
print("FRAMING lens", round(CAM.data.lens, 2), "shift", round(CAM.data.shift_x, 3), round(CAM.data.shift_y, 3), "x", round(min(xs), 3), round(max(xs), 3), "y", round(min(ys), 3), round(max(ys), 3))

# ------------------------------------------------------------------ keyframes
_prev_dir = [Vector((0, 0, 1))]


def apply(t, frame):
    letters, p, dirv, fac, mode = pose_at(t)
    for k, o in LET.items():
        q = letters[k]
        sz = q["sz"]
        sxy = 1 / math.sqrt(max(sz, 0.3))
        o.location = (CX[k], 0, q["lz"])
        o.rotation_euler = (q["lean"], q["tilt"], q["yaw"])
        o.scale = (sxy, sxy, sz)
        o.keyframe_insert("location", frame=frame)
        o.keyframe_insert("rotation_euler", frame=frame)
        o.keyframe_insert("scale", frame=frame)
    if dirv.dot(_prev_dir[0]) < 0:
        dirv = -dirv
    _prev_dir[0] = dirv
    q = Vector((0, 0, 1)).rotation_difference(dirv)
    BALL.location = p
    BALL.rotation_quaternion = q
    s = 1 / math.sqrt(fac)
    BALL.scale = (s, s, fac)
    BALL.keyframe_insert("location", frame=frame)
    BALL.keyframe_insert("rotation_quaternion", frame=frame)
    BALL.keyframe_insert("scale", frame=frame)


if a.check:
    # collision check: ball vs letters outside contact phases
    worst = []
    tt = 0.0
    while tt < TOTAL:
        letters, p, dirv, fac, mode = pose_at(tt)
        if mode not in ("contact",):
            for k, o in LET.items():
                q = letters[k]
                sz = q["sz"]
                sxy = 1 / math.sqrt(max(sz, 0.3))
                from mathutils import Euler
                M = Matrix.Translation((CX[k], 0, q["lz"])) @ Euler((q["lean"], q["tilt"], q["yaw"])).to_matrix().to_4x4() @ Matrix.Diagonal((sxy, sxy, sz, 1))
                lp = M.inverted() @ p
                hit = BVH[k].find_nearest(lp)
                if hit[0] is not None:
                    d = ((M @ hit[0]) - p).length
                    inside = BVH[k].ray_cast(lp, Vector((0, 0, 1)))
                    if d < R * 0.97:
                        worst.append((round(tt, 3), k, round(d / R, 3), mode))
        tt += 1 / 240
    print("COLLISIONS", len(worst), worst[:40])
    zs = []
    tt = 0.0
    while tt < TOTAL:
        _, p, _, _, _ = pose_at(tt)
        zs.append((p.z, p.x, p.y, tt))
        tt += 1 / 120
    print("BALL z max", max(zs), "x range", min(z[1] for z in zs), max(z[1] for z in zs), "y range", min(z[2] for z in zs), max(z[2] for z in zs))
    if a.dump:
        import json
        rows = []
        tt = 0.0
        while tt < TOTAL:
            L_, p, d_, f_, m_ = pose_at(tt)
            rows.append([round(tt, 4), p.x, p.y, p.z, f_, m_] + [L_[k]["sz"] for k in "IPU"] + [L_[k]["lz"] for k in "IPU"])
            tt += 1 / 120
        json.dump(rows, open(a.dump, "w"))
    sys.exit(0)

SUB = 4
n_frames = int(round(TOTAL * FPS))
for i in range(0, n_frames * SUB + SUB + 1):
    f = i / SUB
    apply(f / FPS, 1 + f)
for ob in list(LET.values()) + [BALL]:
    ad = ob.animation_data
    if ad and ad.action:
        fcs = []
        try:
            fcs = list(ad.action.fcurves)
        except AttributeError:
            for layer in ad.action.layers:
                for strip in layer.strips:
                    for cb in strip.channelbags:
                        fcs.extend(cb.fcurves)
        for fc in fcs:
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"
sc.frame_start = 1
sc.frame_end = n_frames
if a.blend:
    bpy.ops.wm.save_as_mainfile(filepath=a.blend)
if a.frames:
    f0, f1 = (int(v) for v in a.frames.split(":"))
    sc.frame_start, sc.frame_end = f0, f1
sc.render.filepath = a.out.rstrip("/") + "/f"
bpy.ops.render.render(animation=True)
