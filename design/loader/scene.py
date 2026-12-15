"""Shared scene for the v2 IPU loader: letters from a real font, soft bevel, studio light."""
import math
import bpy
from mathutils import Vector


def srgb(h):
    h = h.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return (*lin, 1.0)


def setup_render(scene, res, fps, samples, blur=True):
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.use_adaptive_sampling = True
    scene.render.film_transparent = True
    scene.render.resolution_x, scene.render.resolution_y = res
    scene.render.resolution_percentage = 100
    scene.render.fps = fps
    scene.render.use_motion_blur = blur
    scene.render.motion_blur_shutter = 0.5
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.view_settings.view_transform = "Standard"
    scene.cycles.max_bounces = 6


def world(scene, strength):
    w = bpy.data.worlds.new("w")
    scene.world = w
    w.use_nodes = True
    nt = w.node_tree
    bg = nt.nodes.get("Background")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = -1
    mr.inputs["From Max"].default_value = 1
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.35
    ramp.color_ramp.elements[0].color = (0.16, 0.18, 0.22, 1)
    ramp.color_ramp.elements[1].position = 0.8
    ramp.color_ramp.elements[1].color = (1, 1, 1, 1)
    nt.links.new(tc.outputs["Normal"], sep.inputs[0])
    nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = strength


def principled(name, color, rough, coat=0.0, coat_rough=0.1, metal=0.0, sss=0.0, sheen=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = srgb(color)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["Coat Weight"].default_value = coat
    b.inputs["Coat Roughness"].default_value = coat_rough
    if sss:
        b.inputs["Subsurface Weight"].default_value = sss
        b.inputs["Subsurface Radius"].default_value = (0.06, 0.04, 0.03)
        b.inputs["Subsurface Scale"].default_value = 0.05
    if sheen:
        b.inputs["Sheen Weight"].default_value = sheen
    return m


def glyph(ch, font, depth, bevel, mat, res=3):
    cu = bpy.data.curves.new("g_" + ch, "FONT")
    cu.body = ch
    cu.font = font
    cu.size = 1.0
    cu.extrude = depth
    cu.bevel_depth = bevel
    cu.bevel_resolution = res
    cu.offset = 0.0
    cu.resolution_u = 20
    ob = bpy.data.objects.new("tmp_" + ch, cu)
    bpy.context.collection.objects.link(ob)
    ob.rotation_euler = (math.pi / 2, 0, 0)  # stand up: text lies in XY, rotate so it faces -Y
    bpy.context.view_layer.objects.active = ob
    for o in bpy.context.selected_objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.ops.object.convert(target="MESH")
    ob = bpy.context.active_object
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=False)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=1e-5)
    bpy.ops.mesh.quads_convert_to_tris(quad_method="BEAUTY", ngon_method="BEAUTY")
    bpy.ops.mesh.tris_convert_to_quads()
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.shade_smooth_by_angle(angle=math.radians(40))
    wn = ob.modifiers.new("wn", "WEIGHTED_NORMAL")
    wn.keep_sharp = True
    wn.weight = 100
    bpy.ops.object.modifier_apply(modifier="wn")
    ob.data.materials.clear()
    ob.data.materials.append(mat)
    return ob


def bounds(ob):
    xs = [v.co.x for v in ob.data.vertices]
    ys = [v.co.y for v in ob.data.vertices]
    zs = [v.co.z for v in ob.data.vertices]
    return min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)


def build_word(font_path, mat, depth=0.11, bevel=0.06, tracking=0.17, text="IPU"):
    """Make one mesh per letter, cap height 1, origin at baseline centre, word centred on x=0.
    Returns dict letter -> object, and info dict with geometry facts."""
    font = bpy.data.fonts.load(font_path)
    obs = [glyph(ch, font, depth, bevel, mat) for ch in text]
    # scale so cap height (I height) == 1
    b = bounds(obs[0])
    s = 1.0 / (b[5] - b[4])
    for o in obs:
        for v in o.data.vertices:
            v.co *= s
    # lay out by ink bounds with even gaps
    x = 0.0
    info = {"w": {}}
    placed = []
    for ch, o in zip(text, obs):
        x0, x1, y0, y1, z0, z1 = bounds(o)
        dx = x - x0
        for v in o.data.vertices:
            v.co.x += dx
            v.co.z -= z0
            v.co.y -= (y0 + y1) / 2
        placed.append((ch, o, x, x + (x1 - x0)))
        x += (x1 - x0) + tracking
    total = x - tracking
    letters = {}
    for ch, o, a, bb in placed:
        cx = (a + bb) / 2 - total / 2
        # move mesh so origin is baseline centre, and object sits at cx
        for v in o.data.vertices:
            v.co.x -= (a + bb) / 2
        o.location = (cx, 0, 0)
        o.name = ch
        letters[ch] = o
        info["w"][ch] = (bb - a)
    info["total"] = total
    info["half_depth"] = (bounds(letters[text[0]])[3] - bounds(letters[text[0]])[2]) / 2
    return letters, info


def area(name, loc, target, size, energy, color=(1, 1, 1), shadow=False):
    ld = bpy.data.lights.new(name, "AREA")
    ld.use_shadow = shadow
    ld.size = size
    ld.energy = energy
    ld.color = color
    lo = bpy.data.objects.new(name, ld)
    bpy.context.collection.objects.link(lo)
    lo.location = loc
    lo.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    return lo


def floor_catcher():
    bpy.ops.mesh.primitive_plane_add(size=14, location=(0, 0, 0))
    f = bpy.context.active_object
    f.is_shadow_catcher = True
    f.visible_glossy = False
    return f


def camera(scene, lens, loc, look):
    cd = bpy.data.cameras.new("cam")
    cd.lens = lens
    c = bpy.data.objects.new("cam", cd)
    bpy.context.collection.objects.link(c)
    c.location = loc
    c.rotation_euler = (Vector(look) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    scene.camera = c
    return c


def ball(radius, mat):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=radius)
    m = bpy.context.active_object
    bpy.ops.object.shade_smooth()
    m.data.materials.append(mat)
    m.name = "ball_mesh"
    return m
