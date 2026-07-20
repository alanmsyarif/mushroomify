# Growth Forge — Pink Oyster Mushroom Cluster
# v1.8.0: Each cap is a separate object — no merging, no intersection, stable growth

bl_info = {
    "name": "Growth Forge",
    "author": "amsy3d",
    "version": (1, 8, 0),
    "blender": (4, 0, 0),
    "location": "N-panel > Growth Forge / Add > Mesh > Growth Forge Cluster",
    "description": "Pink oyster mushroom cluster — separate objects, no intersection",
    "category": "Add Mesh",
}

import bpy
import bmesh
import random
from mathutils import Vector, Matrix

NG_NAME = "GrowthForge Cap"
MAT_NAME = "GrowthForge Pink Oyster"
MOSS_MAT_NAME = "GrowthForge Moss"
SUBSTRATE_NAME = "GrowthForge Log"
GF_VERSION = "1.8.0"

_LOG = []


def _log(msg):
    _LOG.append(msg)
    print("[Growth Forge] " + msg)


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


def build_cap_group():
    """Simple per-cap growth: normal displacement + upward dome."""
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

    _fsock(iface, "Grow Rate",     0.012,  0.0, 0.05, "Displacement per frame")
    _fsock(iface, "Dome Amount",   0.008,  0.0, 0.03, "Upward dome per frame")
    _fsock(iface, "Fan Width",     0.55,   0.1, 2.0,  "How much cap fans horizontally")
    _fsock(iface, "Stem Hold",     0.20,   0.0, 1.0,  "Bottom fraction kept thick")
    _fsock(iface, "Edge Waviness", 0.025,  0.0, 0.15, "Ruffle amplitude")
    _fsock(iface, "Noise Scale",   5.0,    0.1, 20.0, "Edge noise frequency")
    _fsock(iface, "Gill Count",    40.0,   4.0, 80.0, "Radial gill count")
    _fsock(iface, "Gill Depth",    0.005,  0.0, 0.02, "Gill indentation")
    _fsock(iface, "Curl Amount",   0.08,   0.0, 0.3,  "Edge curl upward")
    _fsock(iface, "Height Limit",  3.5,    0.0, 10.0, "World-Z ceiling")

    n = ng.nodes
    lk = ng.links
    gin = _new(n, 'NodeGroupInput', (-1600, 0))
    gout = _new(n, 'NodeGroupOutput', (2600, 0))

    sim_out = _new(n, 'GeometryNodeSimulationOutput', (2200, 0))
    sim_in = _new(n, 'GeometryNodeSimulationInput', (-1400, 0))
    sim_in.pair_with_output(sim_out)
    _link(lk, _osock(gin, 'Geometry', 0), _sock(sim_in, 'Geometry', 0), "sim seed")
    geo = _osock(sim_in, 'Geometry', 1)

    pos = _new(n, 'GeometryNodeInputPosition', (-1200, -200))
    nrm = _new(n, 'GeometryNodeInputNormal', (-1200, -400))

    # Separate position
    sep = _new(n, 'ShaderNodeSeparateXYZ', (-1000, -200))
    _link(lk, _osock(pos, 'Position', 0), sep.inputs[0], "sep")

    # Height factor: 0 at bottom, 1 at top (based on Z)
    h_fac = _new(n, 'ShaderNodeMapRange', (-820, -200))
    h_fac.interpolation_type = 'SMOOTHSTEP'
    _set(h_fac, 'From Min', -0.05); _set(h_fac, 'From Max', 0.25)
    _set(h_fac, 'To Min', 0.0);     _set(h_fac, 'To Max', 1.0)
    _link(lk, _osock(sep, 'Z'), _sock(h_fac, 'Value', 0), "h fac")

    # Cap mask: upper normals
    n_up = _new(n, 'ShaderNodeVectorMath', (-1000, -400))
    n_up.operation = 'DOT_PRODUCT'
    _link(lk, _osock(nrm, 'Normal', 0), n_up.inputs[0], "n_up")
    _set(n_up, 1, (0.0, 0.0, 1.0))

    cap_mask = _new(n, 'ShaderNodeMapRange', (-820, -400))
    cap_mask.interpolation_type = 'SMOOTHSTEP'
    _set(cap_mask, 'From Min', 0.0); _set(cap_mask, 'From Max', 0.50)
    _set(cap_mask, 'To Min', 0.0);   _set(cap_mask, 'To Max', 1.0)
    _link(lk, _osock(n_up, 'Value', 1), _sock(cap_mask, 'Value', 0), "cap mask")

    # Stem guard: bottom stays thick
    stem_guard = _new(n, 'ShaderNodeMapRange', (-640, -400))
    stem_guard.interpolation_type = 'SMOOTHSTEP'
    _set(stem_guard, 'From Min', 0.0); _set(stem_guard, 'From Max', 0.10)
    _set(stem_guard, 'To Min', 0.0);   _set(stem_guard, 'To Max', 1.0)
    _link(lk, _osock(sep, 'Z'), _sock(stem_guard, 'Value', 0), "stem guard")

    # Max radius clamp (fade growth near limit)
    dist2d = _new(n, 'ShaderNodeVectorMath', (-1000, -600))
    dist2d.operation = 'DISTANCE'
    _set(dist2d, 0, (0.0, 0.0, 0.0))
    _link(lk, _osock(pos, 'Position', 0), dist2d.inputs[1], "dist2d")

    radius_clamp = _new(n, 'ShaderNodeMapRange', (-820, -600))
    radius_clamp.interpolation_type = 'SMOOTHSTEP'
    _set(radius_clamp, 'From Min', 0.0); _set(radius_clamp, 'From Max', 0.85)
    _set(radius_clamp, 'To Min', 1.0);   _set(radius_clamp, 'To Max', 0.0)
    _link(lk, _osock(dist2d, 'Value', 0), _sock(radius_clamp, 'Value', 0), "rad clamp")
    _link(lk, _osock(gin, 'Fan Width'), _sock(radius_clamp, 'From Max'), "fan width")

    # Growth amount = GrowRate * cap_mask * stem_guard * radius_clamp * h_fac
    g1 = _new(n, 'ShaderNodeMath', (-460, -300))
    g1.operation = 'MULTIPLY'
    _link(lk, _osock(gin, 'Grow Rate'), g1.inputs[0], "rate")
    _link(lk, _osock(cap_mask, 'Result', 0), g1.inputs[1], "cap")

    g2 = _new(n, 'ShaderNodeMath', (-280, -300))
    g2.operation = 'MULTIPLY'
    _link(lk, g1.outputs[0], g2.inputs[0], "g1")
    _link(lk, _osock(stem_guard, 'Result', 0), g2.inputs[1], "stem")

    g3 = _new(n, 'ShaderNodeMath', (-100, -300))
    g3.operation = 'MULTIPLY'
    _link(lk, g2.outputs[0], g3.inputs[0], "g2")
    _link(lk, _osock(radius_clamp, 'Result', 0), g3.inputs[1], "clamp")

    g4 = _new(n, 'ShaderNodeMath', (80, -300))
    g4.operation = 'MULTIPLY'
    _link(lk, g3.outputs[0], g4.inputs[0], "g3")
    _link(lk, _osock(h_fac, 'Result', 0), g4.inputs[1], "h")

    # Displacement direction: normal + upward dome
    # lateral = normal with reduced Z
    lateral = _new(n, 'ShaderNodeVectorMath', (-460, -500))
    lateral.operation = 'MULTIPLY'
    _link(lk, _osock(nrm, 'Normal', 0), lateral.inputs[0], "nrm")
    _set(lateral, 1, (1.0, 1.0, 0.25))

    # dome = up vector * DomeAmount * h_fac
    dome = _new(n, 'ShaderNodeVectorMath', (-280, -500))
    dome.operation = 'SCALE'
    _set(dome, 0, (0.0, 0.0, 1.0))
    dome_amt = _new(n, 'ShaderNodeMath', (-460, -650))
    dome_amt.operation = 'MULTIPLY'
    _link(lk, _osock(gin, 'Dome Amount'), dome_amt.inputs[0], "dome rate")
    _link(lk, _osock(h_fac, 'Result', 0), dome_amt.inputs[1], "dome h")
    _link(lk, dome_amt.outputs[0], _sock(dome, 'Scale'), "dome scale")

    # combine
    dir_vec = _new(n, 'ShaderNodeVectorMath', (-100, -500))
    dir_vec.operation = 'ADD'
    _link(lk, lateral.outputs[0], dir_vec.inputs[0], "lat")
    _link(lk, dome.outputs[0], dir_vec.inputs[1], "dome")

    dir_norm = _new(n, 'ShaderNodeVectorMath', (80, -500))
    dir_norm.operation = 'NORMALIZE'
    _link(lk, dir_vec.outputs[0], dir_norm.inputs[0], "dir")

    # scale by growth
    disp = _new(n, 'ShaderNodeVectorMath', (260, -400))
    disp.operation = 'SCALE'
    _link(lk, dir_norm.outputs[0], disp.inputs[0], "dir")
    _link(lk, g4.outputs[0], _sock(disp, 'Scale'), "amt")

    # Height ceiling
    h_ceil = _new(n, 'ShaderNodeMath', (-1000, -800))
    h_ceil.operation = 'SUBTRACT'
    _link(lk, _osock(gin, 'Height Limit'), h_ceil.inputs[0], "lim")
    _link(lk, _osock(sep, 'Z'), h_ceil.inputs[1], "z")
    h_mask = _new(n, 'ShaderNodeMath', (-820, -800))
    h_mask.operation = 'MAXIMUM'; _set(h_mask, 1, 0.0)
    _link(lk, h_ceil.outputs[0], h_mask.inputs[0], "mask")
    h_norm = _new(n, 'ShaderNodeMath', (-640, -800))
    h_norm.operation = 'MULTIPLY'; _set(h_norm, 1, 0.5)
    _link(lk, h_mask.outputs[0], h_norm.inputs[0], "norm")
    h_clamp = _new(n, 'ShaderNodeMath', (-460, -800))
    h_clamp.operation = 'MINIMUM'; _set(h_clamp, 1, 1.0)
    _link(lk, h_norm.outputs[0], h_clamp.inputs[0], "clamp")

    # Apply ceiling
    disp_masked = _new(n, 'ShaderNodeVectorMath', (440, -400))
    disp_masked.operation = 'SCALE'
    _link(lk, disp.outputs[0], disp_masked.inputs[0], "disp")
    _link(lk, h_clamp.outputs[0], _sock(disp_masked, 'Scale'), "ceil")

    set_pos = _new(n, 'GeometryNodeSetPosition', (620, 0))
    _link(lk, geo, _sock(set_pos, 'Geometry', 0), "geo")
    _link(lk, disp_masked.outputs[0], _sock(set_pos, 'Offset'), "off")

    sim_geo = _osock(set_pos, 'Geometry', 0)
    _link(lk, sim_geo, _sock(sim_out, 'Geometry', 1), "sim out")

    # Post-sim: gills + edge ruffles
    post = _osock(sim_out, 'Geometry', 0)

    p_pos = _new(n, 'GeometryNodeInputPosition', (2400, -200))
    p_nrm = _new(n, 'GeometryNodeInputNormal', (2400, -400))
    p_sep = _new(n, 'ShaderNodeSeparateXYZ', (2580, -200))
    _link(lk, _osock(p_pos, 'Position', 0), p_sep.inputs[0], "p sep")

    # Edge waviness
    p_dist = _new(n, 'ShaderNodeVectorMath', (2400, -600))
    p_dist.operation = 'DISTANCE'
    _set(p_dist, 0, (0.0, 0.0, 0.0))
    _link(lk, _osock(p_pos, 'Position', 0), p_dist.inputs[1], "p dist")

    p_edge = _new(n, 'ShaderNodeMapRange', (2580, -600))
    p_edge.interpolation_type = 'SMOOTHSTEP'
    _set(p_edge, 'From Min', 0.08); _set(p_edge, 'From Max', 0.35)
    _set(p_edge, 'To Min', 0.0);    _set(p_edge, 'To Max', 1.0)
    _link(lk, _osock(p_dist, 'Value', 0), _sock(p_edge, 'Value', 0), "edge")

    p_noise = _new(n, 'ShaderNodeTexNoise', (2580, -800))
    _link(lk, _osock(p_pos, 'Position', 0), _sock(p_noise, 'Vector'), "noise vec")
    _link(lk, _osock(gin, 'Noise Scale'), _sock(p_noise, 'Scale'), "noise scale")
    _set(p_noise, 'Detail', 6.0)

    wave_val = _new(n, 'ShaderNodeMath', (2760, -600))
    wave_val.operation = 'MULTIPLY'
    _link(lk, _osock(p_noise, 'Fac', 0), wave_val.inputs[0], "fac")
    _link(lk, _osock(p_edge, 'Result', 0), wave_val.inputs[1], "edge")

    wave_amp = _new(n, 'ShaderNodeMath', (2940, -600))
    wave_amp.operation = 'MULTIPLY'
    _link(lk, wave_val.outputs[0], wave_amp.inputs[0], "val")
    _link(lk, _osock(gin, 'Edge Waviness'), wave_amp.inputs[1], "amp")

    wave_z = _new(n, 'ShaderNodeMath', (2760, -750))
    wave_z.operation = 'MULTIPLY'
    _link(lk, wave_amp.outputs[0], wave_z.inputs[0], "wz")
    _link(lk, _osock(gin, 'Curl Amount'), wave_z.inputs[1], "curl")

    wave_vec = _new(n, 'ShaderNodeCombineXYZ', (3120, -600))
    _link(lk, wave_amp.outputs[0], _sock(wave_vec, 'X'), "wx")
    _link(lk, wave_amp.outputs[0], _sock(wave_vec, 'Y'), "wy")
    _link(lk, wave_z.outputs[0], _sock(wave_vec, 'Z'), "wz")

    # Gills
    p_nsep = _new(n, 'ShaderNodeSeparateXYZ', (2580, -400))
    _link(lk, _osock(p_nrm, 'Normal', 0), p_nsep.inputs[0], "nsep")

    p_under = _new(n, 'ShaderNodeMath', (2760, -400))
    p_under.operation = 'LESS_THAN'; _set(p_under, 1, -0.15)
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

    gill = _new(n, 'ShaderNodeMath', (3660, -400))
    gill.operation = 'MULTIPLY'
    _link(lk, p_abs.outputs[0], gill.inputs[0], "abs")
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

    detail_set = _new(n, 'GeometryNodeSetPosition', (4380, 0))
    _link(lk, post, _sock(detail_set, 'Geometry', 0), "post")
    _link(lk, detail.outputs[0], _sock(detail_set, 'Offset'), "off")

    smooth = _new(n, 'GeometryNodeSetShadeSmooth', (4560, 0))
    _link(lk, _osock(detail_set, 'Geometry', 0), _sock(smooth, 'Geometry', 0), "sm")
    _link(lk, _osock(smooth, 'Geometry', 0), _sock(gout, 'Geometry', 0), "out")

    ng['gf_version'] = GF_VERSION
    ng['gf_build_ok'] = 1
    _log("build ok")
    return ng


def build_material():
    mat = bpy.data.materials.get(MAT_NAME)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(MAT_NAME)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    out.location = (600, 0)
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.location = (200, 0)
    bsdf.inputs['Base Color'].default_value = (0.92, 0.48, 0.50, 1.0)
    bsdf.inputs['Roughness'].default_value = 0.32
    bsdf.inputs['Subsurface Weight'].default_value = 0.60
    bsdf.inputs['Subsurface Radius'].default_value = (0.25, 0.10, 0.07)
    bsdf.inputs['Subsurface Scale'].default_value = 0.22
    bsdf.inputs['Specular IOR Level'].default_value = 0.45
    bsdf.inputs['Coat Weight'].default_value = 0.25
    bsdf.inputs['Coat Roughness'].default_value = 0.15
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])

    geo = nt.nodes.new('ShaderNodeNewGeometry')
    geo.location = (-1000, 200)
    sep = nt.nodes.new('ShaderNodeSeparateXYZ')
    sep.location = (-800, 200)
    nt.links.new(geo.outputs['Normal'], sep.inputs[0])
    crown = nt.nodes.new('ShaderNodeMapRange')
    crown.location = (-600, 200)
    crown.interpolation_type = 'SMOOTHSTEP'
    crown.inputs['From Min'].default_value = 0.45
    crown.inputs['From Max'].default_value = 0.90
    nt.links.new(sep.outputs['Z'], crown.inputs['Value'])

    n_sep = nt.nodes.new('ShaderNodeSeparateXYZ')
    n_sep.location = (-800, -100)
    nt.links.new(geo.outputs['Normal'], n_sep.inputs[0])
    under_mask = nt.nodes.new('ShaderNodeMapRange')
    under_mask.location = (-600, -100)
    under_mask.interpolation_type = 'SMOOTHSTEP'
    under_mask.inputs['From Min'].default_value = -1.0
    under_mask.inputs['From Max'].default_value = -0.15
    under_mask.inputs['To Min'].default_value = 1.0
    under_mask.inputs['To Max'].default_value = 0.0
    nt.links.new(n_sep.outputs['Z'], under_mask.inputs['Value'])

    noise = nt.nodes.new('ShaderNodeTexNoise')
    noise.location = (-800, -400)
    noise.inputs['Scale'].default_value = 28.0
    noise.inputs['Detail'].default_value = 14.0
    noise.inputs['Roughness'].default_value = 0.65
    nt.links.new(geo.outputs['Position'], noise.inputs['Vector'])

    dark = nt.nodes.new('ShaderNodeRGB')
    dark.location = (-600, -600)
    dark.outputs[0].default_value = (0.72, 0.30, 0.32, 1.0)
    light = nt.nodes.new('ShaderNodeRGB')
    light.location = (-600, -750)
    light.outputs[0].default_value = (0.98, 0.75, 0.75, 1.0)
    gill_col = nt.nodes.new('ShaderNodeRGB')
    gill_col.location = (-600, -900)
    gill_col.outputs[0].default_value = (0.85, 0.42, 0.45, 1.0)

    mix_dark = nt.nodes.new('ShaderNodeMix')
    mix_dark.location = (-200, 100)
    mix_dark.data_type = 'RGBA'
    mix_dark.inputs['A'].default_value = (0.92, 0.48, 0.50, 1.0)
    nt.links.new(crown.outputs['Result'], mix_dark.inputs['Factor'])
    nt.links.new(dark.outputs[0], mix_dark.inputs['B'])

    noise_inv = nt.nodes.new('ShaderNodeMath')
    noise_inv.location = (-600, -300)
    noise_inv.operation = 'SUBTRACT'
    noise_inv.inputs[0].default_value = 1.0
    nt.links.new(noise.outputs['Fac'], noise_inv.inputs[1])

    mix_light = nt.nodes.new('ShaderNodeMix')
    mix_light.location = (0, -100)
    mix_light.data_type = 'RGBA'
    nt.links.new(mix_dark.outputs['Result'], mix_light.inputs['A'])
    nt.links.new(light.outputs[0], mix_light.inputs['B'])
    nt.links.new(noise_inv.outputs['Value'], mix_light.inputs['Factor'])

    mix_gill = nt.nodes.new('ShaderNodeMix')
    mix_gill.location = (200, -300)
    mix_gill.data_type = 'RGBA'
    nt.links.new(mix_light.outputs['Result'], mix_gill.inputs['A'])
    nt.links.new(gill_col.outputs[0], mix_gill.inputs['B'])
    nt.links.new(under_mask.outputs['Result'], mix_gill.inputs['Factor'])
    nt.links.new(mix_gill.outputs['Result'], bsdf.inputs['Base Color'])

    met = nt.nodes.new('ShaderNodeMath')
    met.location = (-200, -500)
    met.operation = 'MULTIPLY'
    met.inputs[1].default_value = 0.35
    nt.links.new(crown.outputs['Result'], met.inputs[0])
    nt.links.new(met.outputs['Value'], bsdf.inputs['Metallic'])

    rough_under = nt.nodes.new('ShaderNodeMath')
    rough_under.location = (0, -600)
    rough_under.operation = 'MULTIPLY'
    rough_under.inputs[0].default_value = 0.30
    nt.links.new(under_mask.outputs['Result'], rough_under.inputs[1])

    rough_mix = nt.nodes.new('ShaderNodeMath')
    rough_mix.location = (200, -600)
    rough_mix.operation = 'ADD'
    rough_mix.inputs[0].default_value = 0.32
    nt.links.new(rough_under.outputs['Value'], rough_mix.inputs[1])
    nt.links.new(rough_mix.outputs['Value'], bsdf.inputs['Roughness'])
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


def create_cap(name, center, radius, flat, rot_z, mat):
    """Create a single mushroom cap object."""
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)

    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=3, radius=radius)
    bmesh.ops.scale(bm, verts=list(bm.verts), vec=(1.0, 1.0, flat))
    if abs(rot_z) > 0.01:
        rot_mat = Matrix.Rotation(rot_z, 3, 'Z')
        bmesh.ops.rotate(bm, verts=list(bm.verts), cent=(0,0,0), matrix=rot_mat)
    bmesh.ops.translate(bm, verts=list(bm.verts), vec=center)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()

    mod = obj.modifiers.new("Growth Forge", 'NODES')
    mod.node_group = build_cap_group()
    obj.data.materials.append(mat)

    sub = obj.modifiers.new("Subsurf", 'SUBSURF')
    sub.levels = 2
    sub.render_levels = 3
    sub.subdivision_type = 'CATMULL_CLARK'

    return obj


def create_substrate():
    mesh = bpy.data.meshes.new("GrowthForgeSubstrate")
    obj = bpy.data.objects.new(SUBSTRATE_NAME, mesh)
    bpy.context.collection.objects.link(obj)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, verts=list(bm.verts), vec=(3.5, 1.8, 0.28))
    bmesh.ops.translate(bm, verts=list(bm.verts), vec=(0.0, 0.0, -0.38))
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


class GROWTHFORGE_OT_add_seed(bpy.types.Operator):
    bl_idname = "growthforge.add_seed"
    bl_label = "Growth Forge Cluster"
    bl_description = "Add a pink oyster mushroom cluster"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        mat = build_material()
        random.seed(42)

        # Create cluster empty as parent
        empty = bpy.data.objects.new("GrowthForge", None)
        empty.empty_display_type = 'PLAIN_AXES'
        empty.empty_display_size = 0.2
        bpy.context.collection.objects.link(empty)

        specs = []
        for i in range(18):
            dist = random.uniform(0.0, 0.45)
            x = dist * random.uniform(-1.0, 1.0)
            y = dist * random.uniform(-1.0, 1.0)
            z = random.uniform(0.0, 0.10)
            radius = random.uniform(0.05, 0.10)
            flat = random.uniform(0.18, 0.32)
            rot_z = random.uniform(-1.0, 1.0)
            specs.append((Vector((x, y, z)), radius, flat, rot_z))

        for i, (center, radius, flat, rot_z) in enumerate(specs):
            cap = create_cap(f"GrowthForge_Cap{i:02d}", center, radius, flat, rot_z, mat)
            cap.parent = empty

        create_substrate()

        scn = context.scene
        scn.frame_start = 1
        if scn.frame_end < 400:
            scn.frame_end = 400
        scn.frame_current = 1

        bpy.context.view_layer.objects.active = empty
        empty.select_set(True)

        if _LOG and any("skipped" in s or "not available" in s for s in _LOG):
            self.report({'WARNING'}, "Seeded with warnings — see system console")
        else:
            self.report({'INFO'}, "Pink Oyster cluster seeded — press Space, ~400 frames")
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
            for key in ("Grow Rate", "Dome Amount", "Fan Width", "Stem Hold",
                        "Edge Waviness", "Noise Scale", "Gill Count",
                        "Gill Depth", "Curl Amount", "Height Limit"):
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
