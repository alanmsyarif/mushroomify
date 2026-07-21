# Growth Forge — Pink Oyster Mushroom Cluster
# v1.9.0: Fan/ear caps (not spheres), overlapping rosette placement,
#         funnel-cupped profile, decurrent gills, self-limiting maturation.
#
# Shape reference: Pleurotus djamor (pink oyster) — laterally attached
# spoon/ear-shaped caps with uplifted wavy margins, growing in shingled
# overlapping tiers that radiate from a shared base on a mossy log.

bl_info = {
    "name": "Growth Forge",
    "author": "amsy3d",
    "version": (1, 9, 6),
    "blender": (4, 0, 0),
    "location": "N-panel > Growth Forge / Add > Mesh > Growth Forge Cluster",
    "description": "Pink oyster mushroom cluster — fan-shaped ears, rosette growth",
    "category": "Add Mesh",
}

import bpy
import bmesh
import math
import random
from mathutils import Vector, Matrix

NG_NAME = "GrowthForge Cap"
MAT_NAME = "GrowthForge Pink Oyster"
MOSS_MAT_NAME = "GrowthForge Moss"
SUBSTRATE_NAME = "GrowthForge Log"
GF_VERSION = "1.9.6"

_LOG = []


def _log(msg):
    _LOG.append(msg)
    print("[Growth Forge] " + msg)


# ---------------------------------------------------------------------------
# Socket-by-name helpers (Blender 4.x / 5.x safe)
# ---------------------------------------------------------------------------
def _sock(node, name, idx=None):
    s = node.inputs.get(name)
    if s is None and idx is not None and idx < len(node.inputs):
        s = node.inputs[idx]
    return s


def _osock(node, name, idx=None):
    s = node.outputs.get(name)
    if s is None and idx is not None and idx < len(node.outputs):
        s = node.outputs[idx]
    return s


def _link(links, a, b, tag=""):
    if a is None or b is None:
        _log("skipped link (%s): socket missing" % tag)
        return False
    links.new(a, b)
    return True


def _set(node, key, value):
    sock = node.inputs.get(key) if isinstance(key, str) else (
        node.inputs[key] if key < len(node.inputs) else None)
    if sock is not None:
        try:
            sock.default_value = value
        except (TypeError, AttributeError):
            _log("could not set default '%s' on %s" % (key, node.bl_idname))


def _new(nodes, idname, loc):
    try:
        nd = nodes.new(idname)
    except RuntimeError:
        _log("node type not available: " + idname)
        return None
    nd.location = loc
    return nd


def _fsock(iface, name, default, mn=None, mx=None, desc=""):
    it = iface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketFloat')
    it.default_value = default
    if mn is not None:
        it.min_value = mn
    if mx is not None:
        it.max_value = mx
    it.description = desc
    return it


# ---------------------------------------------------------------------------
# Geometry-nodes solver — FRAME-DRIVEN growth (no simulation zone).
# Each ear is scaled about its stem from a bud to full fan based on the
# current frame, so it always updates when you scrub or play — no cache to
# prime. The margin ruffle, edge curl and decurrent gills mature with it.
# ---------------------------------------------------------------------------
def build_cap_group():
    _LOG.clear()
    ng = bpy.data.node_groups.get(NG_NAME)
    if ng is not None:
        if ng.get('gf_version') == GF_VERSION:
            return ng
        ng.name = NG_NAME + ".stale"
        _log("retired stale solver group, rebuilding")

    ng = bpy.data.node_groups.new(NG_NAME, 'GeometryNodeTree')
    ng.is_modifier = True
    iface = ng.interface
    iface.new_socket(name="Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    iface.new_socket(name="Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')

    # Frame-driven growth (no simulation zone) — always updates on scrub/play.
    _fsock(iface, "Start Frame",   1.0,    0.0, 1000.0, "Frame the lowest bud starts growing")
    _fsock(iface, "Grow Frames",   120.0,  1.0, 1000.0, "Frames from bud to fully mature")
    _fsock(iface, "Stagger",       160.0,  0.0, 600.0,  "Growth delay per unit of height (higher ears unfurl later)")
    _fsock(iface, "Seed Size",     0.10,   0.02, 1.0,  "Bud size at Start Frame (fraction of mature)")
    _fsock(iface, "Edge Waviness", 0.55,   0.0, 1.5,   "Margin ruffle, as a fraction of cap radius")
    _fsock(iface, "Noise Scale",   13.0,   0.1, 30.0,  "Ruffle frequency")
    _fsock(iface, "Gill Count",    58.0,   4.0, 120.0, "Radial (decurrent) gill count")
    _fsock(iface, "Gill Depth",    0.028,  0.0, 0.08,  "How far the gill sheets protrude down")
    _fsock(iface, "Gill Sharpness", 6.0,   1.0, 16.0,  "Higher = thinner, sharper blade-like gills")
    _fsock(iface, "Curl Amount",   0.60,   0.0, 1.2,   "How far the margin rolls over and under (fraction of radius)")

    n = ng.nodes
    lk = ng.links
    gin = _new(n, 'NodeGroupInput', (-1600, 0))
    gout = _new(n, 'NodeGroupOutput', (2600, 0))
    # ---- Frame-driven grow factor t: 0 at Start Frame -> 1 at maturity -------
    stime = _new(n, 'GeometryNodeInputSceneTime', (-1600, -700))

    # Per-ear stagger WITHOUT touching modifier inputs: each cap reads its own
    # world height and delays its start proportionally, so higher/younger ears
    # in the rosette unfurl later. (Avoids the Blender 5.x modifier-subscript
    # API entirely — nothing is written per-object from Python.)
    self_obj = _new(n, 'GeometryNodeSelfObject', (-1600, -900))
    obj_info = _new(n, 'GeometryNodeObjectInfo', (-1420, -900))
    _link(lk, _osock(self_obj, 'Self Object', 0), _sock(obj_info, 'Object', 0), "self")
    loc_sep = _new(n, 'ShaderNodeSeparateXYZ', (-1240, -900))
    _link(lk, _osock(obj_info, 'Location'), loc_sep.inputs[0], "loc")

    stagger = _new(n, 'ShaderNodeMath', (-1240, -1040))
    stagger.operation = 'MULTIPLY'
    _link(lk, _osock(loc_sep, 'Z'), stagger.inputs[0], "z")
    _link(lk, _osock(gin, 'Stagger'), stagger.inputs[1], "k")

    eff_start = _new(n, 'ShaderNodeMath', (-1420, -650))
    eff_start.operation = 'ADD'
    _link(lk, _osock(gin, 'Start Frame'), eff_start.inputs[0], "start")
    _link(lk, stagger.outputs[0], eff_start.inputs[1], "off")

    grow_end = _new(n, 'ShaderNodeMath', (-1240, -650))
    grow_end.operation = 'ADD'
    _link(lk, eff_start.outputs[0], grow_end.inputs[0], "estart")
    _link(lk, _osock(gin, 'Grow Frames'), grow_end.inputs[1], "span")

    t_map = _new(n, 'ShaderNodeMapRange', (-1060, -650))
    t_map.interpolation_type = 'SMOOTHSTEP'
    t_map.clamp = True
    _link(lk, _osock(stime, 'Frame', 1), _sock(t_map, 'Value', 0), "frame")
    _link(lk, eff_start.outputs[0], _sock(t_map, 'From Min'), "fmin")
    _link(lk, grow_end.outputs[0], _sock(t_map, 'From Max'), "fmax")
    _set(t_map, 'To Min', 0.0); _set(t_map, 'To Max', 1.0)
    t = _osock(t_map, 'Result', 0)

    # scale factor s = Seed + (1-Seed)*t  -> bud grows to full size about the stem
    one_minus = _new(n, 'ShaderNodeMath', (-1000, -780))
    one_minus.operation = 'SUBTRACT'
    _set(one_minus, 0, 1.0)
    _link(lk, _osock(gin, 'Seed Size'), one_minus.inputs[1], "seed")

    grow_mul = _new(n, 'ShaderNodeMath', (-820, -780))
    grow_mul.operation = 'MULTIPLY'
    _link(lk, one_minus.outputs[0], grow_mul.inputs[0], "1-seed")
    _link(lk, t, grow_mul.inputs[1], "t")

    s_fac = _new(n, 'ShaderNodeMath', (-640, -780))
    s_fac.operation = 'ADD'
    _link(lk, grow_mul.outputs[0], s_fac.inputs[0], "growmul")
    _link(lk, _osock(gin, 'Seed Size'), s_fac.inputs[1], "seed2")

    # ---- Scale geometry about the stem (local origin) by s -------------------
    pos = _new(n, 'GeometryNodeInputPosition', (-640, -560))
    scaled = _new(n, 'ShaderNodeVectorMath', (-460, -560))
    scaled.operation = 'SCALE'
    _link(lk, _osock(pos, 'Position', 0), scaled.inputs[0], "pos")
    _link(lk, s_fac.outputs[0], _sock(scaled, 'Scale'), "s")

    grow_set = _new(n, 'GeometryNodeSetPosition', (-200, 0))
    _link(lk, _osock(gin, 'Geometry', 0), _sock(grow_set, 'Geometry', 0), "geo")
    _link(lk, scaled.outputs[0], _sock(grow_set, 'Position'), "newpos")

    # Smooth/subdivide INSIDE the tree, BEFORE the gills are cut. The old
    # external Subsurf ran after the node modifier and rounded the gills off;
    # doing it here means the sharp gill/ruffle displacement below lands on the
    # dense, already-smooth mesh and survives to the final surface.
    subdiv = _new(n, 'GeometryNodeSubdivisionSurface', (0, 0))
    _link(lk, _osock(grow_set, 'Geometry', 0), _sock(subdiv, 'Mesh', 0), "subdiv")
    _set(subdiv, 'Level', 2)
    grown = _osock(subdiv, 'Mesh', 0)

    # ---- Post-grow static detailing: margin ruffle, curl, decurrent gills -----
    p_pos = _new(n, 'GeometryNodeInputPosition', (2400, -200))
    p_nrm = _new(n, 'GeometryNodeInputNormal', (2400, -400))
    p_sep = _new(n, 'ShaderNodeSeparateXYZ', (2580, -200))
    _link(lk, _osock(p_pos, 'Position', 0), p_sep.inputs[0], "p sep")

    p_dist = _new(n, 'ShaderNodeVectorMath', (2400, -600))
    p_dist.operation = 'DISTANCE'
    _set(p_dist, 0, (0.0, 0.0, 0.0))
    _link(lk, _osock(p_pos, 'Position', 0), p_dist.inputs[1], "p dist")

    # margin band scales with current size so it always tracks the rim
    band_hi = _new(n, 'ShaderNodeMath', (2400, -480))
    band_hi.operation = 'MULTIPLY'
    _link(lk, s_fac.outputs[0], band_hi.inputs[0], "s")
    _set(band_hi, 1, 0.22)
    band_lo = _new(n, 'ShaderNodeMath', (2400, -420))
    band_lo.operation = 'MULTIPLY'
    _link(lk, s_fac.outputs[0], band_lo.inputs[0], "s")
    _set(band_lo, 1, 0.10)

    p_edge = _new(n, 'ShaderNodeMapRange', (2580, -600))
    p_edge.interpolation_type = 'SMOOTHSTEP'
    _link(lk, band_lo.outputs[0], _sock(p_edge, 'From Min'), "blo")
    _link(lk, band_hi.outputs[0], _sock(p_edge, 'From Max'), "bhi")
    _set(p_edge, 'To Min', 0.0); _set(p_edge, 'To Max', 1.0)
    _link(lk, _osock(p_dist, 'Value', 0), _sock(p_edge, 'Value', 0), "edge")

    p_noise = _new(n, 'ShaderNodeTexNoise', (2580, -800))
    _link(lk, _osock(p_pos, 'Position', 0), _sock(p_noise, 'Vector'), "noise vec")
    _link(lk, _osock(gin, 'Noise Scale'), _sock(p_noise, 'Scale'), "noise scale")
    _set(p_noise, 'Detail', 5.0)

    wave_center = _new(n, 'ShaderNodeMath', (2760, -820))
    wave_center.operation = 'SUBTRACT'
    _link(lk, _osock(p_noise, 'Fac', 0), wave_center.inputs[0], "fac")
    _set(wave_center, 1, 0.5)

    wave_val = _new(n, 'ShaderNodeMath', (2940, -700))
    wave_val.operation = 'MULTIPLY'
    _link(lk, wave_center.outputs[0], wave_val.inputs[0], "fac")
    _link(lk, _osock(p_edge, 'Result', 0), wave_val.inputs[1], "edge")

    # amplitude matures with t (buds smooth, mature ears ruffle) AND scales
    # with the local radius, so the shape is size-proportional — a big absolute
    # curl no longer closes a small cap into a vase.
    wave_amp0 = _new(n, 'ShaderNodeMath', (3120, -700))
    wave_amp0.operation = 'MULTIPLY'
    _link(lk, wave_val.outputs[0], wave_amp0.inputs[0], "val")
    _link(lk, _osock(gin, 'Edge Waviness'), wave_amp0.inputs[1], "amp")
    wave_ampt = _new(n, 'ShaderNodeMath', (3300, -700))
    wave_ampt.operation = 'MULTIPLY'
    _link(lk, wave_amp0.outputs[0], wave_ampt.inputs[0], "amp0")
    _link(lk, t, wave_ampt.inputs[1], "t")
    wave_amp = _new(n, 'ShaderNodeMath', (3480, -700))
    wave_amp.operation = 'MULTIPLY'
    _link(lk, wave_ampt.outputs[0], wave_amp.inputs[0], "ampt")
    _link(lk, _osock(p_dist, 'Value', 0), wave_amp.inputs[1], "radius")

    curl_z0 = _new(n, 'ShaderNodeMath', (2940, -980))
    curl_z0.operation = 'MULTIPLY'
    _link(lk, _osock(p_edge, 'Result', 0), curl_z0.inputs[0], "edge")
    _link(lk, _osock(gin, 'Curl Amount'), curl_z0.inputs[1], "curl")
    curl_zt = _new(n, 'ShaderNodeMath', (3120, -980))
    curl_zt.operation = 'MULTIPLY'
    _link(lk, curl_z0.outputs[0], curl_zt.inputs[0], "curl0")
    _link(lk, t, curl_zt.inputs[1], "t")
    curl_z = _new(n, 'ShaderNodeMath', (3300, -980))
    curl_z.operation = 'MULTIPLY'
    _link(lk, curl_zt.outputs[0], curl_z.inputs[0], "curlt")
    _link(lk, _osock(p_dist, 'Value', 0), curl_z.inputs[1], "radius")

    wave_vec = _new(n, 'ShaderNodeCombineXYZ', (3660, -700))
    _link(lk, wave_amp.outputs[0], _sock(wave_vec, 'X'), "wx")
    _link(lk, wave_amp.outputs[0], _sock(wave_vec, 'Y'), "wy")
    _link(lk, wave_amp.outputs[0], _sock(wave_vec, 'Z'), "wz")

    # ---- Margin ROLL: curl the rim over and under (inward + down), like a
    # breaking wave / inrolled oyster margin — not an upward cup. curl_z above
    # is reused as the roll *magnitude*; here we build the roll *direction*.
    radial_xy = _new(n, 'ShaderNodeCombineXYZ', (3300, -1120))
    _link(lk, _osock(p_sep, 'X'), _sock(radial_xy, 'X'), "rx")
    _link(lk, _osock(p_sep, 'Y'), _sock(radial_xy, 'Y'), "ry")
    _set(radial_xy, 'Z', 0.0)
    radial_dir = _new(n, 'ShaderNodeVectorMath', (3480, -1120))
    radial_dir.operation = 'NORMALIZE'
    _link(lk, radial_xy.outputs[0], radial_dir.inputs[0], "rxy")
    # inward component (points back toward the stem)
    inward = _new(n, 'ShaderNodeVectorMath', (3660, -1120))
    inward.operation = 'SCALE'
    _link(lk, radial_dir.outputs[0], inward.inputs[0], "rdir")
    _set(inward, 'Scale', -0.6)
    # roll direction = inward + straight down
    roll_dir = _new(n, 'ShaderNodeVectorMath', (3840, -1120))
    roll_dir.operation = 'ADD'
    _link(lk, inward.outputs[0], roll_dir.inputs[0], "inw")
    _set(roll_dir, 1, (0.0, 0.0, -1.0))
    curl_offset = _new(n, 'ShaderNodeVectorMath', (4020, -1120))
    curl_offset.operation = 'SCALE'
    _link(lk, roll_dir.outputs[0], curl_offset.inputs[0], "rolldir")
    _link(lk, curl_z.outputs[0], _sock(curl_offset, 'Scale'), "mag")

    # decurrent gills — radial grooves on the underside, fanning from the stem
    p_nsep = _new(n, 'ShaderNodeSeparateXYZ', (2580, -400))
    _link(lk, _osock(p_nrm, 'Normal', 0), p_nsep.inputs[0], "nsep")

    p_under = _new(n, 'ShaderNodeMath', (2760, -400))
    p_under.operation = 'LESS_THAN'; _set(p_under, 1, -0.10)
    _link(lk, _osock(p_nsep, 'Z'), p_under.inputs[0], "nz")

    p_angle = _new(n, 'ShaderNodeMath', (2940, -400))
    p_angle.operation = 'ARCTAN2'
    _link(lk, _osock(p_sep, 'Y'), p_angle.inputs[0], "y")
    _link(lk, _osock(p_sep, 'X'), p_angle.inputs[1], "x")

    p_ang = _new(n, 'ShaderNodeMath', (3120, -400))
    p_ang.operation = 'MULTIPLY'
    _link(lk, p_angle.outputs[0], p_ang.inputs[0], "ang")
    _link(lk, _osock(gin, 'Gill Count'), p_ang.inputs[1], "count")

    p_sin = _new(n, 'ShaderNodeMath', (3300, -400))
    p_sin.operation = 'SINE'
    _link(lk, p_ang.outputs[0], p_sin.inputs[0], "sin")

    p_abs = _new(n, 'ShaderNodeMath', (3480, -400))
    p_abs.operation = 'ABSOLUTE'
    _link(lk, p_sin.outputs[0], p_abs.inputs[0], "abs")

    # sharpen |sin| into thin blades: pow pushes everything but the ridge line
    # toward zero, so each gill becomes a crisp thin sheet instead of a soft bump
    p_pow = _new(n, 'ShaderNodeMath', (3560, -260))
    p_pow.operation = 'POWER'
    _link(lk, p_abs.outputs[0], p_pow.inputs[0], "abs")
    _link(lk, _osock(gin, 'Gill Sharpness'), p_pow.inputs[1], "sharp")

    gill = _new(n, 'ShaderNodeMath', (3660, -400))
    gill.operation = 'MULTIPLY'
    _link(lk, p_pow.outputs[0], gill.inputs[0], "pow")
    _link(lk, _osock(gin, 'Gill Depth'), gill.inputs[1], "depth")

    gill_mask = _new(n, 'ShaderNodeMath', (3840, -400))
    gill_mask.operation = 'MULTIPLY'
    _link(lk, gill.outputs[0], gill_mask.inputs[0], "gill")
    _link(lk, p_under.outputs[0], gill_mask.inputs[1], "under")

    gill_vec = _new(n, 'ShaderNodeVectorMath', (4020, -400))
    gill_vec.operation = 'SCALE'
    _link(lk, _osock(p_nrm, 'Normal', 0), gill_vec.inputs[0], "nrm")
    _link(lk, gill_mask.outputs[0], _sock(gill_vec, 'Scale'), "scale")

    detail = _new(n, 'ShaderNodeVectorMath', (4200, -600))
    detail.operation = 'ADD'
    _link(lk, wave_vec.outputs[0], detail.inputs[0], "wave")
    _link(lk, gill_vec.outputs[0], detail.inputs[1], "gill")

    detail2 = _new(n, 'ShaderNodeVectorMath', (4290, -760))
    detail2.operation = 'ADD'
    _link(lk, detail.outputs[0], detail2.inputs[0], "wg")
    _link(lk, curl_offset.outputs[0], detail2.inputs[1], "roll")

    detail_set = _new(n, 'GeometryNodeSetPosition', (4470, 0))
    _link(lk, grown, _sock(detail_set, 'Geometry', 0), "grown")
    _link(lk, detail2.outputs[0], _sock(detail_set, 'Offset'), "off")

    smooth = _new(n, 'GeometryNodeSetShadeSmooth', (4560, 0))
    _link(lk, _osock(detail_set, 'Geometry', 0), _sock(smooth, 'Geometry', 0), "sm")
    _link(lk, _osock(smooth, 'Geometry', 0), _sock(gout, 'Geometry', 0), "out")

    ng['gf_version'] = GF_VERSION
    ng['gf_build_ok'] = 1
    _log("build ok")
    return ng


# ---------------------------------------------------------------------------
# Pink-oyster material — thin translucent flesh, no metallic, radial-ish
# gradient (paler wavy rim, deeper salmon toward the stem), pink velvet gills.
# ---------------------------------------------------------------------------
def build_material():
    mat = bpy.data.materials.get(MAT_NAME)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(MAT_NAME)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    out.location = (700, 0)
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.location = (300, 0)
    bsdf.inputs['Base Color'].default_value = (0.88, 0.40, 0.42, 1.0)
    bsdf.inputs['Roughness'].default_value = 0.42
    bsdf.inputs['Subsurface Weight'].default_value = 0.85
    bsdf.inputs['Subsurface Radius'].default_value = (0.30, 0.12, 0.09)
    bsdf.inputs['Subsurface Scale'].default_value = 0.05
    bsdf.inputs['Specular IOR Level'].default_value = 0.40
    # thin, waxy sheen for the fresh/wet look — no metallic on flesh
    bsdf.inputs['Coat Weight'].default_value = 0.15
    bsdf.inputs['Coat Roughness'].default_value = 0.30
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])

    geo = nt.nodes.new('ShaderNodeNewGeometry')
    geo.location = (-1100, 200)

    # Crown gradient (per-cap, position-independent): the up-facing crown
    # reads deep salmon, the sideways wavy margin reads pale coral.
    c_sep = nt.nodes.new('ShaderNodeSeparateXYZ')
    c_sep.location = (-800, 200)
    nt.links.new(geo.outputs['Normal'], c_sep.inputs[0])
    radial = nt.nodes.new('ShaderNodeMapRange')
    radial.location = (-600, 200)
    radial.interpolation_type = 'SMOOTHSTEP'
    # normal.z high (crown, up) -> 0 (center color); low (margin, sideways) -> 1 (rim color)
    radial.inputs['From Min'].default_value = 0.85
    radial.inputs['From Max'].default_value = 0.15
    nt.links.new(c_sep.outputs['Z'], radial.inputs['Value'])

    # underside mask (gills face down)
    n_sep = nt.nodes.new('ShaderNodeSeparateXYZ')
    n_sep.location = (-800, -150)
    nt.links.new(geo.outputs['Normal'], n_sep.inputs[0])
    under_mask = nt.nodes.new('ShaderNodeMapRange')
    under_mask.location = (-600, -150)
    under_mask.interpolation_type = 'SMOOTHSTEP'
    under_mask.inputs['From Min'].default_value = -0.6
    under_mask.inputs['From Max'].default_value = -0.05
    under_mask.inputs['To Min'].default_value = 1.0
    under_mask.inputs['To Max'].default_value = 0.0
    nt.links.new(n_sep.outputs['Z'], under_mask.inputs['Value'])

    noise = nt.nodes.new('ShaderNodeTexNoise')
    noise.location = (-800, -450)
    noise.inputs['Scale'].default_value = 24.0
    noise.inputs['Detail'].default_value = 12.0
    noise.inputs['Roughness'].default_value = 0.6
    nt.links.new(geo.outputs['Position'], noise.inputs['Vector'])

    center_col = nt.nodes.new('ShaderNodeRGB')   # deep salmon at the stem
    center_col.location = (-300, 250)
    center_col.outputs[0].default_value = (0.78, 0.26, 0.28, 1.0)
    rim_col = nt.nodes.new('ShaderNodeRGB')       # pale coral at the margin
    rim_col.location = (-300, 100)
    rim_col.outputs[0].default_value = (0.98, 0.72, 0.66, 1.0)
    gill_col = nt.nodes.new('ShaderNodeRGB')      # saturated pink gills
    gill_col.location = (-300, -300)
    gill_col.outputs[0].default_value = (0.92, 0.40, 0.44, 1.0)

    # center -> rim by radial factor
    mix_radial = nt.nodes.new('ShaderNodeMix')
    mix_radial.location = (0, 150)
    mix_radial.data_type = 'RGBA'
    nt.links.new(radial.outputs['Result'], mix_radial.inputs['Factor'])
    nt.links.new(center_col.outputs[0], mix_radial.inputs['A'])
    nt.links.new(rim_col.outputs[0], mix_radial.inputs['B'])

    # subtle mottling
    mott = nt.nodes.new('ShaderNodeMix')
    mott.location = (200, 0)
    mott.data_type = 'RGBA'
    mott.inputs['Factor'].default_value = 0.12
    nt.links.new(mix_radial.outputs['Result'], mott.inputs['A'])
    nt.links.new(noise.outputs['Color'], mott.inputs['B'])

    # gills override on the underside
    mix_gill = nt.nodes.new('ShaderNodeMix')
    mix_gill.location = (450, -100)
    mix_gill.data_type = 'RGBA'
    nt.links.new(mott.outputs['Result'], mix_gill.inputs['A'])
    nt.links.new(gill_col.outputs[0], mix_gill.inputs['B'])
    nt.links.new(under_mask.outputs['Result'], mix_gill.inputs['Factor'])
    nt.links.new(mix_gill.outputs['Result'], bsdf.inputs['Base Color'])

    # rim reads slightly rougher/dryer; gills a touch velvety
    rough = nt.nodes.new('ShaderNodeMath')
    rough.location = (200, -400)
    rough.operation = 'MULTIPLY_ADD'
    rough.inputs[1].default_value = 0.25
    rough.inputs[2].default_value = 0.40
    nt.links.new(radial.outputs['Result'], rough.inputs[0])
    nt.links.new(rough.outputs['Value'], bsdf.inputs['Roughness'])
    return mat


def build_moss_material():
    mat = bpy.data.materials.get(MOSS_MAT_NAME)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(MOSS_MAT_NAME)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    out.location = (400, 0)
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.location = (0, 0)
    bsdf.inputs['Base Color'].default_value = (0.08, 0.24, 0.06, 1.0)
    bsdf.inputs['Roughness'].default_value = 0.92
    bsdf.inputs['Subsurface Weight'].default_value = 0.10
    bsdf.inputs['Subsurface Radius'].default_value = (0.04, 0.14, 0.03)
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    geo = nt.nodes.new('ShaderNodeNewGeometry')
    geo.location = (-600, 0)
    noise = nt.nodes.new('ShaderNodeTexNoise')
    noise.location = (-400, 0)
    noise.inputs['Scale'].default_value = 50.0
    noise.inputs['Detail'].default_value = 16.0
    nt.links.new(geo.outputs['Position'], noise.inputs['Vector'])
    var = nt.nodes.new('ShaderNodeMix')
    var.location = (-100, 0)
    var.data_type = 'RGBA'
    var.inputs['A'].default_value = (0.06, 0.18, 0.03, 1.0)
    var.inputs['B'].default_value = (0.14, 0.32, 0.09, 1.0)
    nt.links.new(noise.outputs['Fac'], var.inputs['Factor'])
    nt.links.new(var.outputs['Result'], bsdf.inputs['Base Color'])
    return mat


# ---------------------------------------------------------------------------
# Fan / ear base mesh  (replaces the flattened icosphere)
# Built in local space: stem attachment at origin, fan opens toward +X,
# crown faces +Z, gills face -Z. A SHALLOW oyster fan — gently convex near
# the stem, thinning to an undulating (frilly) margin. No deep folds.
# ---------------------------------------------------------------------------
def build_ear_bmesh(R, sweep, crown, wave_amp, waves, jitter, rng):
    NU = 12   # radial rings (stem -> margin)
    NV = 48   # angular samples across the fan sweep (dense enough for fine gills)

    bm = bmesh.new()
    grid = []
    for i in range(NU + 1):
        u = i / NU
        # radius: narrow at the stem, broad at the margin
        r = R * (0.06 + 0.94 * u)
        row = []
        for j in range(NV + 1):
            v = j / NV
            a = (-0.5 + v) * sweep                     # angle about +X

            x = r * math.cos(a)
            y = r * math.sin(a)

            # convex canopy: arches up off the stem to a crown, then the margin
            # descends — a shelf that curves OVER (the GN roll then curls the
            # rim under). This replaces the old concave bowl profile.
            arch = math.sin(math.pi * min(u, 1.0) * 0.80)   # peak near u~0.62
            z = crown * arch
            # margin rolls downward past the crown
            mt = max(0.0, (u - 0.58) / 0.42)
            mt = mt * mt * (3.0 - 2.0 * mt)                 # smoothstep
            z -= crown * 0.85 * mt
            # undulating (frilly) margin
            z += wave_amp * math.sin(a * waves) * (u * u)
            # organic wobble so no two ears match
            z += jitter * math.sin(a * 2.3 + u * 5.0) * u * 0.6

            row.append(bm.verts.new((x, y, z)))
        grid.append(row)

    bm.verts.ensure_lookup_table()
    for i in range(NU):
        for j in range(NV):
            v00 = grid[i][j]
            v10 = grid[i + 1][j]
            v11 = grid[i + 1][j + 1]
            v01 = grid[i][j + 1]
            try:
                bm.faces.new((v00, v10, v11, v01))
            except ValueError:
                pass  # duplicate/degenerate near the stem — skip

    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    # ensure the crown faces up (+Z); flip the whole sheet if it came out down
    avg_nz = sum(f.normal.z for f in bm.faces) / max(len(bm.faces), 1)
    if avg_nz < 0.0:
        bmesh.ops.reverse_faces(bm, faces=list(bm.faces))
    return bm


def create_cap(name, matrix, R, sweep, crown, wave_amp, waves, jitter, rng, mat):
    """Build one fan-shaped ear, place it with `matrix`, and stack modifiers."""
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)

    # Build the ear at the LOCAL ORIGIN (stem at 0,0,0). Placement is applied
    # to the object transform, not baked into the mesh — this keeps the stem at
    # the origin so the node-graph growth scales about the stem and the gill
    # arctan2 fans from the correct centre.
    bm = build_ear_bmesh(R, sweep, crown, wave_amp, waves, jitter, rng)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()

    # thin flesh — gives a real downward-facing underside for the gills
    sol = obj.modifiers.new("Flesh", 'SOLIDIFY')
    sol.thickness = max(R * 0.06, 0.004)
    sol.offset = 1.0
    sol.use_even_offset = True

    mod = obj.modifiers.new("Growth Forge", 'NODES')
    mod.node_group = build_cap_group()

    # NOTE: no external Subsurf modifier — subdivision happens inside the node
    # tree (before the gills) so the sharp gill sheets are not smoothed away.

    obj.data.materials.append(mat)

    # place the whole ear via the object transform (stem stays at local origin)
    obj.matrix_basis = matrix
    return obj


def create_substrate():
    mesh = bpy.data.meshes.new("GrowthForgeSubstrate")
    obj = bpy.data.objects.new(SUBSTRATE_NAME, mesh)
    bpy.context.collection.objects.link(obj)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, verts=list(bm.verts), vec=(3.2, 1.8, 0.30))
    bmesh.ops.translate(bm, verts=list(bm.verts), vec=(0.35, 0.0, -0.34))
    bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=8)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    disp = obj.modifiers.new("Moss Displace", 'DISPLACE')
    tex = bpy.data.textures.new("MossBump", 'CLOUDS')
    tex.noise_scale = 0.12
    tex.noise_depth = 2
    disp.texture = tex
    disp.strength = 0.06
    obj.data.materials.append(build_moss_material())
    obj.select_set(False)
    return obj


# ---------------------------------------------------------------------------
# Cluster layout — a blooming rosette. Ears share a base but each opens in its
# own direction (golden-angle spiral) so the fans splay into distinct petals
# instead of piling up. Outer ears are larger, lower and splayed nearly flat;
# inner ears are smaller, higher and more upright — a pink-oyster bouquet.
# ---------------------------------------------------------------------------
GOLDEN = math.radians(137.508)


def build_cluster_specs(rng, count=15):
    specs = []
    base = Vector((0.25, 0.0, 0.0))
    for i in range(count):
        f = i / (count - 1)                 # 0 = outermost/oldest, 1 = inner/youngest
        ring = 1.0 - f

        az = i * GOLDEN + rng.uniform(-0.10, 0.10)
        # stems spread outward for the outer ring so bases aren't coincident
        radial = 0.03 + 0.12 * ring + rng.uniform(0.0, 0.02)
        z = 0.02 + 0.16 * f + rng.uniform(-0.015, 0.015)
        # outer ears lie almost flat and splay out; inner ears stand up
        pitch = math.radians(16 + 55 * f + rng.uniform(-6, 6))
        roll = rng.uniform(-0.22, 0.22)

        pos = base + Vector((
            radial * math.cos(az),
            radial * math.sin(az),
            z,
        ))

        R = (0.20 - 0.085 * f) * rng.uniform(0.90, 1.10)
        sweep = math.radians(rng.uniform(150, 195))
        crown = R * rng.uniform(0.28, 0.40)
        wave_amp = R * rng.uniform(0.08, 0.14)
        waves = float(rng.choice((2, 3, 3, 4)))
        jitter = R * rng.uniform(0.03, 0.06)

        # orient: fan opens outward (yaw=az), tilts up (pitch), slight roll
        M = (Matrix.Translation(pos)
             @ Matrix.Rotation(az, 4, 'Z')
             @ Matrix.Rotation(-pitch, 4, 'Y')
             @ Matrix.Rotation(roll, 4, 'X'))
        specs.append((M, R, sweep, crown, wave_amp, waves, jitter))
    return specs


class GROWTHFORGE_OT_add_seed(bpy.types.Operator):
    bl_idname = "growthforge.add_seed"
    bl_label = "Growth Forge Cluster"
    bl_description = "Add a pink oyster mushroom cluster"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        mat = build_material()
        rng = random.Random(42)

        empty = bpy.data.objects.new("GrowthForge", None)
        empty.empty_display_type = 'PLAIN_AXES'
        empty.empty_display_size = 0.2
        bpy.context.collection.objects.link(empty)

        specs = build_cluster_specs(rng)
        for i, (M, R, sweep, crown, wave_amp, waves, jitter) in enumerate(specs):
            cap = create_cap(f"GrowthForge_Ear{i:02d}", M, R, sweep,
                             crown, wave_amp, waves, jitter, rng, mat)
            cap.parent = empty
            cap.matrix_parent_inverse.identity()
            # NOTE: growth stagger is driven inside the node tree from each
            # cap's own world height (the "Stagger" input) — no per-modifier
            # writes here, which the Blender 5.x API no longer allows.

        create_substrate()

        scn = context.scene
        scn.frame_start = 1
        if scn.frame_end < 200:
            scn.frame_end = 200
        scn.frame_current = 1

        bpy.context.view_layer.objects.active = empty
        empty.select_set(True)

        if _LOG and any("skipped" in s or "not available" in s for s in _LOG):
            self.report({'WARNING'}, "Seeded with warnings — see system console")
        else:
            self.report({'INFO'}, "Pink Oyster rosette seeded — scrub or play the timeline to grow")
        return {'FINISHED'}


class GROWTHFORGE_PT_panel(bpy.types.Panel):
    bl_label = "Growth Forge"
    bl_idname = "GROWTHFORGE_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Growth Forge"

    def draw(self, context):
        col = self.layout.column()
        col.operator(GROWTHFORGE_OT_add_seed.bl_idname,
                     text="Add Mushroom Cluster", icon='OUTLINER_OB_POINTCLOUD')

        obj = context.active_object
        mod = None
        if obj is not None:
            mod = next((mo for mo in obj.modifiers
                        if mo.type == 'NODES' and mo.node_group
                        and mo.node_group.name.startswith(NG_NAME)), None)

        if mod is not None:
            ng = mod.node_group
            col.separator()
            col.label(text="Solver: " + obj.name, icon='MOD_FLUIDSIM')
            if ng.get('gf_version') != GF_VERSION:
                col.label(text="Old build — delete & re-add", icon='ERROR')
            box = col.box().column(align=True)
            for key in ("Start Frame", "Grow Frames", "Stagger", "Seed Size",
                        "Edge Waviness", "Noise Scale", "Gill Count",
                        "Gill Depth", "Gill Sharpness", "Curl Amount"):
                idn = _mod_input_id(mod, key)
                if idn is not None:
                    box.prop(mod, f'["{idn}"]', text=key)
            col.separator()
            col.label(text="Space = play, frame 1 = reset", icon='PLAY')


def _mod_input_id(mod, name):
    for item in mod.node_group.interface.items_tree:
        if getattr(item, 'in_out', None) == 'INPUT' and item.name == name:
            return item.identifier
    return None


def menu_func(self, context):
    self.layout.operator(GROWTHFORGE_OT_add_seed.bl_idname, icon='OUTLINER_OB_POINTCLOUD')


CLASSES = (GROWTHFORGE_OT_add_seed, GROWTHFORGE_PT_panel)


def _evict_ghosts():
    for cls in CLASSES:
        stale = getattr(bpy.types, cls.__name__, None)
        if stale is not None:
            try:
                bpy.utils.unregister_class(stale)
            except RuntimeError:
                pass


def register():
    _evict_ghosts()
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_MT_mesh_add.append(menu_func)


def unregister():
    bpy.types.VIEW3D_MT_mesh_add.remove(menu_func)
    for cls in CLASSES:
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass


if __name__ == "__main__":
    register()
