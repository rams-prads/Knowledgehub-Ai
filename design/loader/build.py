"""KnowledgeHub IPU loader v4: the letters IPU built from maroon voxel cubes.

Five patterns play back to back. Each starts and ends on the same resting word,
with zero speed at both ends, so they join without a seam and loop.

  Orbit  : cubes peel off the word left to right, fly in arcs onto a tilted ring
           that spins twice like a gyroscope, then drop back into the letters.
  Twist  : a twist wave runs along the word like a ribbon, then a hop wave runs back.
  Globe  : the word curls round into a ball (lengths kept, so it stays readable),
           the ball turns once, and it unrolls again.
  Swarm  : the cubes stream out as a flock along a 3D figure-eight and settle home.
  Build  : the word bursts into a drifting cloud and rebuilds itself row by row,
           each cube dropping in with a small squash.

Every cube has its own timing, curved path and tumble, so nothing moves in a
straight line or at a constant speed.
"""
import argparse
import math
import sys

import numpy as np

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import bpy  # noqa: E402
import scene as S  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--theme", default="light")
ap.add_argument("--out", default="out/test")
ap.add_argument("--fps", type=int, default=60)
ap.add_argument("--res", default="360x240")
ap.add_argument("--samples", type=int, default=32)
ap.add_argument("--frames", default="")
ap.add_argument("--col", default="")
ap.add_argument("--check", action="store_true")
ap.add_argument("--blend", default="")
ap.add_argument("--noblur", action="store_true")
ap.add_argument("--pick", default="")
a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])
FPS = a.fps
DARK = a.theme == "dark"
rng = np.random.default_rng(7)

# ------------------------------------------------------------------ glyphs
GLY = {
    "I": ["######",
          "######",
          "..##..",
          "..##..",
          "..##..",
          "..##..",
          "..##..",
          "..##..",
          "..##..",
          "######",
          "######"],
    "P": ["######.",
          "#######",
          "##...##",
          "##...##",
          "#######",
          "######.",
          "##.....",
          "##.....",
          "##.....",
          "##.....",
          "##....."],
    "U": ["##...##",
          "##...##",
          "##...##",
          "##...##",
          "##...##",
          "##...##",
          "##...##",
          "##...##",
          "##...##",
          "#######",
          ".#####."],
}
GAP = 2
WIDTH = sum(len(GLY[k][0]) for k in "IPU") + GAP * 2
ROWS = 11
home, letter, row = [], [], []
x0 = 0
for li, k in enumerate("IPU"):
    for r, line in enumerate(GLY[k]):
        for c, ch in enumerate(line):
            if ch == "#":
                for d in (0, 1):
                    home.append((x0 + c + 0.5 - WIDTH / 2, d - 0.5, (ROWS - 1) / 2 - r))
                    letter.append(li)
                    row.append(ROWS - 1 - r)  # 0 = bottom row
    x0 += len(GLY[k][0]) + GAP
H = np.array(home, float)
LETTER = np.array(letter)
ROW = np.array(row)
N = len(H)
X = H[:, 0]
XN = (X - X.min()) / (X.max() - X.min())  # 0 at the left edge, 1 at the right
RAND = rng.random((N, 6))


def unit(v):
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


AX1 = unit(rng.normal(size=(N, 3)))
AX2 = unit(rng.normal(size=(N, 3)))
AX3 = unit(rng.normal(size=(N, 3)))


# ------------------------------------------------------------------ maths
def E(x):
    """Smootherstep: 0 to 1 with zero speed and zero acceleration at both ends."""
    x = np.clip(x, 0.0, 1.0)
    return x * x * x * (x * (6 * x - 15) + 10)


def bump(x):
    """0 at both ends, 1 in the middle, zero slope at the ends."""
    x = np.clip(x, 0.0, 1.0)
    return np.sin(np.pi * x) ** 2


def qaxis(axis, ang):
    axis = np.broadcast_to(axis, (N, 3))
    ang = np.broadcast_to(np.asarray(ang, float), (N,))
    s = np.sin(ang / 2)[:, None]
    return np.concatenate([np.cos(ang / 2)[:, None], axis * s], axis=1)


def qax(axis, ang):
    """qaxis for any number of cubes."""
    ang = np.asarray(ang, float)
    axis = np.broadcast_to(axis, ang.shape + (3,))
    s = np.sin(ang / 2)[..., None]
    return np.concatenate([np.cos(ang / 2)[..., None], axis * s], axis=-1)


def qmul(p, q):
    w1, x1, y1, z1 = p[:, 0], p[:, 1], p[:, 2], p[:, 3]
    w2, x2, y2, z2 = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    return np.stack([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
                     w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
                     w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2], axis=1)


def qrot(q, v):
    u = q[:, 1:]
    w = q[:, :1]
    t = 2 * np.cross(u, v)
    return v + w * t + np.cross(u, t)


ID = np.tile([1.0, 0, 0, 0], (N, 1))
XA = np.array([1.0, 0, 0])
YA = np.array([0, 1.0, 0])
ZA = np.array([0, 0, 1.0])


def pose(P, Q=None, sc=None):
    return P, (ID.copy() if Q is None else Q), (np.ones((N, 3)) if sc is None else sc)


# ------------------------------------------------------------------ randomness
NF1 = rng.uniform(0.28, 0.75, (N, 3))
NF2 = rng.uniform(0.8, 1.7, (N, 3))
NP1 = rng.uniform(0, 2 * np.pi, (N, 3))
NP2 = rng.uniform(0, 2 * np.pi, (N, 3))


def wander(t, amp):
    """Smooth, never-repeating drift for each cube (amp in scene units)."""
    w = np.sin(2 * np.pi * NF1 * t + NP1) + 0.45 * np.sin(2 * np.pi * NF2 * t + NP2)
    return (amp / 1.45) * w


def pops(t, ids, t0, dur, vec, spin_ax):
    """A few cubes jump out and come back: offset and turn, zero at both ends."""
    off = np.zeros((N, 3))
    Q = ID.copy()
    u = (t - t0) / dur
    b = bump(u)
    off[ids] = b[:, None] * vec
    Q[ids] = qax(spin_ax, 2 * np.pi * E(u))
    return off, Q


def pop_set(seed, n, t_lo, t_hi, d_lo=0.5, d_hi=0.7):
    r = np.random.default_rng(seed)
    ids = r.choice(N, n, replace=False)
    t0 = np.sort(r.uniform(t_lo, t_hi, n))
    dur = r.uniform(d_lo, d_hi, n)
    return ids, t0, dur, r


# ------------------------------------------------------------------ patterns
# Times are seconds inside each pattern. Every pattern starts and ends on the
# still word with zero speed. Before each one, a few cubes pop out and back.
PRE = 0.85


def prelude_pops(seed):
    ids, t0, dur, r = pop_set(seed, 9, 0.05, 0.3, 0.45, 0.55)
    d = np.stack([r.normal(0, 0.6, 9), r.uniform(-1.6, -0.6, 9), r.uniform(0.7, 1.4, 9)], axis=1)
    vec = unit(d) * r.uniform(1.4, 2.4, (9, 1))
    ax = unit(r.normal(size=(9, 3)))
    return ids, t0, dur, vec, ax


def with_prelude(fn, seed):
    ids, t0, dur, vec, ax = prelude_pops(seed)
    D_main = fn(0.0)[1]

    def g(t):
        if t < PRE:
            off, Q = pops(np.full(len(ids), t), ids, t0, dur, vec, np.broadcast_to(ax, (len(ids), 3)))
            sq = np.ones((N, 3))
            u = np.zeros(N)
            u[ids] = (t - t0) / dur
            st = 1 + 0.18 * np.sin(np.pi * np.clip(u, 0, 1)) * (np.clip(u, 0, 1) < 1) * (u > 0)
            sq = np.stack([1 / np.sqrt(st), 1 / np.sqrt(st), st], axis=1)
            return pose(H + off, Q, sq), PRE + D_main
        return fn(t - PRE)[0], PRE + D_main
    return g


# Orbit: ring slots. Cubes sorted left to right fill the ring from the back-left,
# round the front, to the back-right, four lanes across.
_order = np.lexsort((H[:, 1], -H[:, 2], X))
RANK = np.empty(N, int)
RANK[_order] = np.arange(N)
SLOTS = math.ceil(N / 4)
SLOT = RANK // 4
LANE = RANK % 4
RING_PHI = np.pi / 2 + 2 * np.pi * (SLOT + 0.5) / SLOTS
RING_R = 11.0 + (LANE % 2) * 1.05
RING_H = (LANE // 2 - 0.5) * 1.05
O_IN = 0.3 + 1.3 * XN + 0.18 * RAND[:, 0]
O_OUT = 4.3 + 1.3 * XN + 0.18 * RAND[:, 1]
O_POP = pop_set(11, 14, 1.6, 3.9, 0.7, 0.95)
O_POPH = O_POP[3].uniform(1.4, 2.3, 14)
O_POPAX = unit(O_POP[3].normal(size=(14, 3)))


def orbit(t):
    D = 6.85
    ui = (t - O_IN) / 0.95
    uo = (t - O_OUT) / 0.95
    w = E(ui) - E(uo)
    env = E((t - 0.9) / 1.0) - E((t - 4.1) / 1.0)  # whole-ring liveliness
    psi = 5 * np.pi * E((t - 0.25) / 5.2)  # two and a half turns
    # tilt that swings round like a spinning coin settling, so the ring rises and dips
    tilt = 0.28 * (E((t - 0.2) / 1.5) - E((t - 4.6) / 1.4))
    zeta = 0.9 * np.sin(2 * np.pi * t / 4.6) * env
    ax_t = np.array([math.cos(zeta), math.sin(zeta), 0.0])
    phi = RING_PHI + psi
    breathe = 1 + 0.035 * env * np.sin(2 * np.pi * t / 2.1 + 2 * RING_PHI)
    heave = env * (0.75 * np.sin(2 * RING_PHI + 2 * np.pi * t / 1.8) + 0.35 * np.sin(3 * RING_PHI - 2 * np.pi * t / 2.6))
    local = np.stack([RING_R * breathe * np.cos(phi), RING_R * breathe * np.sin(phi), RING_H + heave], axis=1)
    qframe = qaxis(ax_t, tilt)
    ring = qrot(np.broadcast_to(qframe[0], (N, 4)).copy(), local)
    ring += wander(t, 0.22) * env
    # a few cubes leap out of the ring and drop back in
    ids, t0, dur, _ = O_POP
    u = (t - t0) / dur
    radial = unit(ring[ids] * np.array([1, 1, 0]) + 1e-6)
    pv = (radial * 0.2 + np.array([0, -0.35, 1.0])) * O_POPH[:, None]
    ring[ids] += bump(u)[:, None] * pv
    lift_in = np.array([0, -2.6, 3.2]) * (0.6 + 0.8 * RAND[:, 2:3])
    lift_out = np.array([0, -2.0, 2.8]) * (0.6 + 0.8 * RAND[:, 3:4])
    P = (1 - w)[:, None] * H + w[:, None] * ring + bump(ui)[:, None] * lift_in + bump(uo)[:, None] * lift_out
    P += (bump(ui) + bump(uo))[:, None] * wander(t + 3.0, 0.7)
    Q = qmul(qaxis(AX1, 2 * np.pi * E(ui)), qaxis(AX2, 2 * np.pi * E(uo)))
    Q = qmul(qaxis(ax_t, tilt * w), Q)
    Qp = qax(O_POPAX, 2 * np.pi * E(u))
    Q[ids] = qmul(Qp, Q[ids])
    s = 1 - 0.12 * w
    return pose(P, Q, np.repeat(s[:, None], 3, axis=1)), D


# Helix: the word unzips into a turning double helix that snakes like DNA, then zips back.
HL = np.zeros(N, int)
for d in (-0.5, 0.5):
    m = np.where(np.isclose(H[:, 1], d))[0]
    o = m[np.lexsort((-H[m, 2], X[m]))]
    HL[o] = np.arange(len(o))
HSTRAND = HL % 2
HPOS = HL // 2
NPOS = HPOS.max() + 1
HS = (HPOS + 0.5) / NPOS
HR = 3.3 + H[:, 1]  # inner and outer row of each strand
H_IN = 0.35 + 1.15 * XN + 0.15 * RAND[:, 4]
H_OUT = 4.05 + 1.15 * (1 - XN) + 0.15 * RAND[:, 5]
H_POP = pop_set(23, 12, 1.7, 3.6, 0.65, 0.9)
H_POPH = H_POP[3].uniform(1.5, 2.5, 12)
H_POPAX = unit(H_POP[3].normal(size=(12, 3)))


def helix(t):
    D = 6.3
    ui = (t - H_IN) / 0.95
    uo = (t - H_OUT) / 0.95
    w = E(ui) - E(uo)
    env = E((t - 0.8) / 1.0) - E((t - 4.0) / 1.0)
    spin = 2 * np.pi * 1.25 * E((t - 0.35) / 5.4)
    th = 2 * np.pi * 2.5 * HS + np.pi * HSTRAND + spin
    rf = 1 + 0.2 * env * np.sin(2 * np.pi * (1.5 * HS - t / 1.7))
    r = HR * rf
    sway_z = 1.0 * env * np.sin(2 * np.pi * (HS - t / 2.4))
    sway_y = 0.7 * env * np.cos(2 * np.pi * (0.8 * HS - t / 3.1))
    hx = np.stack([(HS - 0.5) * 25.0, r * np.cos(th) + sway_y, r * np.sin(th) + sway_z], axis=1)
    hx += wander(t, 0.18) * env
    ids, t0, dur, _ = H_POP
    u = (t - t0) / dur
    rad = unit(np.stack([np.zeros(len(ids)), np.cos(th[ids]), np.sin(th[ids])], axis=1))
    hx[ids] += bump(u)[:, None] * (rad * H_POPH[:, None] + np.array([0, 0, 0.6]))
    lift_in = np.array([0, -2.2, 2.6]) * (0.6 + 0.8 * RAND[:, 0:1])
    lift_out = np.array([0, -1.8, 2.4]) * (0.6 + 0.8 * RAND[:, 1:2])
    P = (1 - w)[:, None] * H + w[:, None] * hx + bump(ui)[:, None] * lift_in + bump(uo)[:, None] * lift_out
    P += (bump(ui) + bump(uo))[:, None] * wander(t + 7.0, 0.7)
    Q = qmul(qaxis(XA, (th - np.pi / 2) * w), qaxis(AX3, 2 * np.pi * (E(ui) + E(uo))))
    Qp = qax(H_POPAX, 2 * np.pi * E(u))
    Q[ids] = qmul(Qp, Q[ids])
    s = 1 - 0.22 * w
    return pose(P, Q, np.repeat(s[:, None], 3, axis=1)), D


RS = (X.max() + 0.5) / 1.35  # globe radius at curl 1: keeps letter lengths on the surface
SPIN_AX = np.array([math.sin(0.3), 0.0, math.cos(0.3)])
GSLOW = 1.45
G_POP = pop_set(37, 14, 1.9, 3.8, 0.6, 0.85)
G_POPH = G_POP[3].uniform(1.3, 2.3, 14)
G_POPAX = unit(G_POP[3].normal(size=(14, 3)))


def globe(t):
    D = 4.05 * GSLOW
    tt = t / GSLOW
    dl = 0.2 * np.abs(X) / 12 + 0.06 * RAND[:, 2]
    k = 2.2 * (E((tt - 0.3 - dl) / 1.05) - E((tt - 2.75 - dl) / 1.0))
    wk = k / 2.2
    k = np.maximum(k, 1e-5)
    R = RS / k
    lam = X / R
    ph = H[:, 2] / R
    r = R - H[:, 1]
    C = np.stack([np.zeros(N), R, np.zeros(N)], axis=1)
    P = C + r[:, None] * np.stack([np.sin(lam) * np.cos(ph), -np.cos(lam) * np.cos(ph), np.sin(ph)], axis=1)
    Q = qmul(qaxis(ZA, lam), qaxis(XA, -ph))
    om = 2 * np.pi * E((tt - 1.05) / 1.95)
    qs = qaxis(SPIN_AX, om)
    P = C + qrot(qs, P - C)
    Q = qmul(qs, Q)
    br = 1 + 0.05 * bump((tt - 1.0) / 2.0) * np.sin(2 * np.pi * (tt - 1.0) / 1.0 + 3 * XN)
    P = C + (P - C) * br[:, None]
    P += wander(t, 0.16) * (wk * wk)[:, None]
    ids, t0, dur, _ = G_POP
    u = (t - t0) / dur
    out = unit(P[ids] - C[ids])
    P[ids] += bump(u)[:, None] * out * G_POPH[:, None]
    Qp = qax(G_POPAX, 2 * np.pi * E(u))
    Q[ids] = qmul(Qp, Q[ids])
    return pose(P, Q), D


# swarm: a 3D figure-eight stream; I leads, U follows
LAG = 0.45 * XN + 0.06 * RAND[:, 4]
TUBE = (0.35 + 2.0 * RAND[:, 5] ** 0.7)
TUBE_V = unit(rng.normal(size=(N, 3))) * TUBE[:, None]
TUBE_W = 2.4 + 2.6 * RAND[:, 0]
SPINS = 1 + (RAND[:, 1] > 0.5)
WSLOW = 1.4


def path8(s):
    s = np.asarray(s)
    return np.stack([10.0 * np.sin(2 * np.pi * s),
                     2.4 * (1 - np.cos(2 * np.pi * s)) - 2.2 * np.sin(4 * np.pi * s),
                     3.9 * np.sin(4 * np.pi * s)], axis=1)


def swarm(t):
    D = 3.9 * WSLOW
    tt = t / WSLOW
    s = E((tt - 0.5 - LAG) / 2.6)
    cen = path8(s)
    off = qrot(qaxis(AX3, TUBE_W * tt), TUBE_V)
    flock = cen + off
    ui = (tt - 0.35 - LAG) / 0.6
    uo = (tt - 2.68 - LAG) / 0.65
    w = E(ui) - E(uo)
    P = (1 - w)[:, None] * H + w[:, None] * flock
    P[:, 1] -= 1.2 * bump(ui)
    P += wander(t, 0.75) * w[:, None]
    tum = E((tt - 0.35 - LAG) / 2.98)
    Q = qaxis(AX1, 2 * np.pi * SPINS * tum)
    s_ = 1 - 0.3 * w
    return pose(P, Q, np.repeat(s_[:, None], 3, axis=1)), D


CEN_B = np.array([0, 0, -3.0])
DIR_B = unit(H - CEN_B + rng.normal(size=(N, 3)) * 0.8)
CLOUD = H + DIR_B * (2.2 + 2.6 * RAND[:, 2:3]) + np.array([0, 0.6, 1.0])
_r = np.hypot(CLOUD[:, 0], CLOUD[:, 1])
CLOUD[:, :2] *= np.minimum(1.0, 12.2 / np.maximum(_r, 1e-6))[:, None]
CLOUD[:, 2] = np.clip(CLOUD[:, 2], -4.4, 7.2)
CLOUD[:, 1] = np.clip(CLOUD[:, 1], -3.5, 9.0)
HOVER = 3.2
G = 2 * HOVER / 0.32 ** 2
TDROP = math.sqrt(2 * HOVER / G)
ROWF = ROW / (ROWS - 1)
E0 = 0.4 + 0.4 * RAND[:, 3]
G0 = 2.1 + 1.95 * ROWF + 0.25 * XN + 0.1 * RAND[:, 4]
D0 = G0 + 0.7


def build(t):
    D = 6.2
    ue = (t - E0) / 1.15
    beta = 0.9 * E((t - 0.4) / 3.6)
    qb = qaxis(ZA, beta)
    cloud = qrot(qb, CLOUD)
    cloud[:, 1] = -3.5 + np.logaddexp(0, (cloud[:, 1] + 3.5) * 1.5) / 1.5
    ug = (t - G0) / 0.7
    wc = E(ue) * (1 - E(ug))
    off_cloud = (cloud - H) * E(ue)[:, None] + wander(t, 0.65) * wc[:, None]
    off_hover = np.zeros((N, 3))
    off_hover[:, 2] = HOVER
    off_hover += wander(t + 5.0, 0.12) * (E(ug) * (t < D0))[:, None]
    off = (1 - E(ug))[:, None] * off_cloud + E(ug)[:, None] * off_hover
    td = t - D0
    falling = (td >= 0) & (td < TDROP)
    landed = td >= TDROP
    z = np.where(falling, HOVER * (1 - (np.clip(td, 0, None) / TDROP) ** 2), off[:, 2])
    tl = np.clip(td - TDROP, 0, None)
    v_imp = G * TDROP
    bounce = 0.16 * v_imp / 30.0 * np.exp(-13 * tl) * np.sin(30.0 * tl)
    z = np.where(landed, bounce, z)
    off[:, 2] = z
    off[:, :2] = np.where((td >= 0)[:, None], 0.0, off[:, :2])
    P = H + off
    end = 1 - E((t - (D - 0.18)) / 0.16)
    P = H + (P - H) * end
    tum = E((t - E0) / (D0 - E0))
    Q = qaxis(AX2, 2 * np.pi * tum)
    sq = np.where(landed, 0.3 * np.exp(-16 * tl) * np.cos(2 * np.pi * 6.5 * tl), 0.0)
    sq *= end
    sz = 1 - sq
    sxy = 1 / np.sqrt(sz)
    sc = np.stack([sxy, sxy, sz], axis=1)
    P[:, 2] -= (1 - sz) * 0.45
    return pose(P, Q, sc), D


PATTERNS = [("Orbit", with_prelude(orbit, 101)), ("Helix", with_prelude(helix, 102)), ("Globe", with_prelude(globe, 103)),
            ("Swarm", with_prelude(swarm, 104)), ("Build", with_prelude(build, 105))]
STARTS, t0 = [], 0.0
for name, fn in PATTERNS:
    STARTS.append(t0)
    t0 += fn(0.0)[1]
TOTAL = t0
print("TIMELINE", [round(s, 3) for s in STARTS], "TOTAL", round(TOTAL, 3), "N", N)


def pose_at(t):
    t = t % TOTAL
    i = max(j for j in range(len(STARTS)) if STARTS[j] <= t + 1e-9)
    (P, Q, sc), D = PATTERNS[i][1](t - STARTS[i])
    return P, Q, sc


# ------------------------------------------------------------------ scene
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
S.setup_render(sc, tuple(int(v) for v in a.res.split("x")), FPS, a.samples, blur=not a.noblur)
sc.render.use_persistent_data = True
S.world(sc, 0.34 if DARK else 0.46)
COL = a.col or ("#7a1a2a" if DARK else "#6b1220")

mat = bpy.data.materials.new("vox")
mat.use_nodes = True
nt = mat.node_tree
bsdf = nt.nodes["Principled BSDF"]
bsdf.inputs["Roughness"].default_value = 0.34
bsdf.inputs["Coat Weight"].default_value = 0.55
bsdf.inputs["Coat Roughness"].default_value = 0.08
oi = nt.nodes.new("ShaderNodeObjectInfo")
hsv = nt.nodes.new("ShaderNodeHueSaturation")
mr = nt.nodes.new("ShaderNodeMapRange")
mr.inputs["To Min"].default_value = 0.9
mr.inputs["To Max"].default_value = 1.07
nt.links.new(oi.outputs["Random"], mr.inputs["Value"])
nt.links.new(mr.outputs["Result"], hsv.inputs["Value"])
hsv.inputs["Color"].default_value = S.srgb(COL)
nt.links.new(hsv.outputs["Color"], bsdf.inputs["Base Color"])

bpy.ops.mesh.primitive_cube_add(size=0.9)
base = bpy.context.active_object
bv = base.modifiers.new("bev", "BEVEL")
bv.width = 0.085
bv.segments = 4
bv.limit_method = "NONE"
bpy.ops.object.modifier_apply(modifier="bev")
bpy.ops.object.shade_auto_smooth(angle=math.radians(30))
mesh = base.data
mesh.materials.append(mat)
bpy.data.objects.remove(base)

VOX = []
for i in range(N):
    o = bpy.data.objects.new(f"v{i:03d}", mesh)
    sc.collection.objects.link(o)
    o.rotation_mode = "QUATERNION"
    o.location = H[i]
    VOX.append(o)

fl = S.floor_catcher()
fl.location.z = -6.9
fl.scale = (20, 20, 1)
SC = 10.0
S.area("key", (-2.6 * SC, -3.2 * SC, 3.6 * SC), (0, 0, 0), 2.6 * SC, (250 if DARK else 260) * SC * SC, (1, .98, .95))
S.area("fill", (3.2 * SC, -2.6 * SC, 1.4 * SC), (0, 0, 0), 3.5 * SC, 60 * SC * SC, (.95, .96, 1))
S.area("rim", (1.2 * SC, 3.4 * SC, 2.8 * SC), (0, 0, 0), 2.0 * SC, (260 if DARK else 210) * SC * SC)
S.area("top", (-0.4 * SC, -0.9 * SC, 4.8 * SC), (0, 0, 0), 3.0 * SC, 160 * SC * SC, shadow=True)
EL = math.radians(14)
DIST = 64.0
CAM = S.camera(sc, 70, (0, -DIST * math.cos(EL), DIST * math.sin(EL)), (0, 0, 0))

if a.check:
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector
    bpy.context.view_layer.update()
    lo, hi = [9, 9], [-9, -9]
    worst = {}
    tt = 0.0
    while tt < TOTAL:
        P, Q, s_ = pose_at(tt)
        seg = max(j for j in range(len(STARTS)) if STARTS[j] <= tt + 1e-9)
        for p in P[:: 1]:
            v = world_to_camera_view(sc, CAM, Vector(p))
            lo = [min(lo[0], v.x), min(lo[1], v.y)]
            hi = [max(hi[0], v.x), max(hi[1], v.y)]
            nm = PATTERNS[seg][0]
            wl = worst.setdefault(nm, [9, 9, -9, -9])
            worst[nm] = [min(wl[0], v.x), min(wl[1], v.y), max(wl[2], v.x), max(wl[3], v.y)]
        tt += 1 / 30
    print("FRAME x", round(lo[0], 3), round(hi[0], 3), "y", round(lo[1], 3), round(hi[1], 3))
    for k, v in worst.items():
        print(" ", k, [round(x, 3) for x in v])
    P, _, _ = pose_at(0.0)
    vs = [world_to_camera_view(sc, CAM, Vector(p)) for p in P]
    print("REST x", round(min(v.x for v in vs), 3), round(max(v.x for v in vs), 3), "y", round(min(v.y for v in vs), 3), round(max(v.y for v in vs), 3))
    # seam check: speed jump at each pattern join
    for st in STARTS[1:] + [TOTAL]:
        A = pose_at(st - 1e-3)[0]
        B = pose_at(st + 1e-3 if st < TOTAL else 1e-3)[0]
        print("JOIN", round(st, 3), "max gap", round(float(np.abs(A - B).max()), 5))
    sys.exit(0)

# ------------------------------------------------------------------ keyframes
SUB = 2
n_frames = int(round(TOTAL * FPS))
times = np.arange(0, n_frames * SUB + SUB + 1) / SUB  # frame offsets, a little past the end
K = len(times)
allP = np.zeros((K, N, 3))
allQ = np.zeros((K, N, 4))
allS = np.zeros((K, N, 3))
for j, f in enumerate(times):
    P, Q, s_ = pose_at(f / FPS)
    allP[j], allQ[j], allS[j] = P, Q, s_
# keep each cube's quaternion on one hemisphere so linear keys don't flip
for j in range(1, K):
    flip = np.sum(allQ[j] * allQ[j - 1], axis=1) < 0
    allQ[j][flip] *= -1
frames = 1 + times
for i, o in enumerate(VOX):
    act = bpy.data.actions.new(f"a{i}")
    o.animation_data_create()
    o.animation_data.action = act
    for path, arr, n in (("location", allP, 3), ("rotation_quaternion", allQ, 4), ("scale", allS, 3)):
        for c in range(n):
            fc = act.fcurve_ensure_for_datablock(o, path, index=c)
            fc.keyframe_points.add(K)
            co = np.empty(2 * K)
            co[0::2] = frames
            co[1::2] = arr[:, i, c]
            fc.keyframe_points.foreach_set("co", co)
            fc.keyframe_points.foreach_set("interpolation", [1] * K)
            fc.update()
sc.frame_start = 1
sc.frame_end = n_frames
if a.blend:
    bpy.ops.wm.save_as_mainfile(filepath=a.blend)
if a.frames:
    parts = a.frames.split(":")
    sc.frame_start, sc.frame_end = int(parts[0]), int(parts[1])
    if len(parts) > 2:
        sc.frame_step = int(parts[2])
if a.pick:
    for f in [int(v) for v in a.pick.split(",")]:
        sc.frame_set(f)
        sc.render.filepath = a.out.rstrip("/") + f"/p{f:04d}.png"
        bpy.ops.render.render(write_still=True)
    sys.exit(0)
sc.render.filepath = a.out.rstrip("/") + "/f"
bpy.ops.render.render(animation=True)
