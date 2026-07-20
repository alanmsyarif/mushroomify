# Growth Forge — mushroomify-style growth solver for Blender Geometry Nodes
# Port of Konstantin Magnus's "Simulating growth on meshes" (Houdini) to a GN Simulation Zone.
# https://procegen.konstantinmagnus.de/simulating-growth-on-meshes
#
#   float h = max(0.5 - v@P.y, 0.0);          -> height headroom mask (Z-up here)
#   float d = dot(v@N, {0,1,0});              -> up-alignment of normal
#   float a = fit11(cos(@Time*0.5), -.25,.9); -> oscillating growth band (up <-> sideways)
#   float m = 1 - smooth(.2,.3, abs(d - a));  -> band mask
#   v@P += v@N * m * f@mask * h * 0.02;       -> displace along normal (mask = light exposure)
#   + remesh every step
#
# v1.0.2: tolerant socket linking (no hard KeyErrors), version-tagged node group
# that rebuilds itself after updates, and a remesh chain that tries the classic
# Mesh to Volume / Volume to Mesh pair first, then falls back to the Blender 5.x
# SDF grid nodes (Mesh to SDF Grid -> Grid to Mesh). Build problems are logged
# to the system console instead of silently producing a dead tree.

bl_info = {
    "name": "Growth Forge",
    "author": "amsy3d",
    "version": (1, 0, 2),
    "blender": (4, 0, 0),
    "location": "N-panel > Growth Forge / Add > Mesh > Growth Forge Seed",
    "description": "Mushroomify growth solver (simulation zone + volume remesh)",
    "category": "Add Mesh",
}

import bpy

NG_NAME = "GrowthForge Solver"
MAT_NAME = "GrowthForge Porcelain Gold"
GF_VERSION = "1.0.2"

_LOG = []


# ------------------------------------------------------------------ helpers

def _log(msg):
    _LOG.append(msg)
    print("[Growth Forge] " + msg)


def _sock(node, name, idx=None):
    """Input socket by name, optional index fallback. None if absent."""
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
    """Set an input default by socket name or index, skip quietly if missing."""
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


# ------------------------------------------------------------------ remesh chain

def _build_remesh(nodes, links, gin, src_sock, loc):
    """Voxel remesh round-trip. Classic volume nodes first, 5.x SDF grid
    fallback second. Returns the remeshed geometry socket or None."""
    x, y = loc
    voxel = _osock(gin, 'Voxel Size')

    # --- classic: Mesh to Volume -> Volume to Mesh
    m2v = _new(nodes, 'GeometryNodeMeshToVolume', (x, y))
    if m2v is not None:
        try:
            m2v.resolution_mode = 'VOXEL_SIZE'
        except AttributeError:
            pass
        ok = _link(links, src_sock, _sock(m2v, 'Mesh', 0), "m2v mesh")
        ok &= _link(links, voxel, _sock(m2v, 'Voxel Size'), "m2v voxel")
        _set(m2v, 'Interior Band Width', 0.05)
        v2m = _new(nodes, 'GeometryNodeVolumeToMesh', (x + 180, y))
        if ok and v2m is not None:
            try:
                v2m.resolution_mode = 'VOXEL_SIZE'
            except AttributeError:
                pass
            ok2 = _link(links, _osock(m2v, 'Volume', 0), _sock(v2m, 'Volume', 0), "v2m volume")
            ok2 &= _link(links, voxel, _sock(v2m, 'Voxel Size'), "v2m voxel")
            _set(v2m, 'Threshold', 0.1)
            if ok2:
                _log("remesh: classic volume round-trip")
                return _osock(v2m, 'Mesh', 0)
        # classic path incomplete — clean up and fall through
        for nd in (m2v, v2m):
            if nd is not None:
                nodes.remove(nd)

    # --- 5.x grids: Mesh to SDF Grid -> Grid to Mesh
    sdf = _new(nodes, 'GeometryNodeMeshToSDFGrid', (x, y))
    g2m = _new(nodes, 'GeometryNodeGridToMesh', (x + 180, y))
    if sdf is not None and g2m is not None:
        ok = _link(links, src_sock, _sock(sdf, 'Mesh', 0), "sdf mesh")
        ok &= _link(links, voxel, _sock(sdf, 'Voxel Size'), "sdf voxel")
        _set(sdf, 'Band Width', 3)
        grid_out = _osock(sdf, 'SDF Grid', 0) or _osock(sdf, 'Grid', 0)
        ok &= _link(links, grid_out, _sock(g2m, 'Grid', 0), "g2m grid")
        _set(g2m, 'Threshold', 0.0)  # SDF iso surface
        if ok:
            _log("remesh: SDF grid round-trip (5.x)")
            return _osock(g2m, 'Mesh', 0)
        for nd in (sdf, g2m):
            if nd is not None:
                nodes.remove(nd)

    _log("remesh unavailable — solver will run without it (enable Remesh has no effect)")
    return None


# ------------------------------------------------------------------ node group

def build_solver_group():
    _LOG.clear()

    ng = bpy.data.node_groups.get(NG_NAME)
    if ng is not None:
        if ng.get('gf_version') == GF_VERSION:
            return ng
        # stale build from an older/broken run — retire it, never reuse
        ng.name = NG_NAME + ".stale"
        _log("retired stale solver group, rebuilding")

    ng = bpy.data.node_groups.new(NG_NAME, 'GeometryNodeTree')
    ng.is_modifier = True
    iface = ng.interface

    iface.new_socket(name="Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    iface.new_socket(name="Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')

    _fsock(iface, "Height Limit", 1.4, 0.0, 20.0, "World-Z ceiling; growth fades to zero here")
    _fsock(iface, "Grow Amount", 0.02, 0.0, 0.2, "Displacement per step (Houdini's 0.02)")
    _fsock(iface, "Cycle Speed", 0.5, 0.0, 5.0, "Speed of the up<->sideways cosine cycle")
    _fsock(iface, "Band Min", -0.25, -1.0, 1.0, "Cosine remap low: sideways/underside growth")
    _fsock(iface, "Band Max", 0.9, -1.0, 1.0, "Cosine remap high: upward growth")
    _fsock(iface, "Band Inner", 0.15, 0.0, 1.0, "Band mask smoothstep start")
    _fsock(iface, "Band Outer", 0.3, 0.0, 1.0, "Band mask smoothstep end")
    _fsock(iface, "Occlusion Dist", 0.25, 0.01, 5.0, "Self-AO ray length; kills growth under caps")
    _fsock(iface, "Shadow Influence", 0.7, 0.0, 1.0, "How much cast shadow suppresses growth")

    ld = iface.new_socket(name="Light Direction", in_out='INPUT', socket_type='NodeSocketVector')
    ld.default_value = (0.4, -0.2, -1.0)
    ld.description = "Direction light travels (sun-style). Growth leans toward it."

    _fsock(iface, "Seed Bumps", 0.08, 0.0, 0.5, "Initial nucleation bumps (frame 1 only)")
    _fsock(iface, "Bump Scale", 5.0, 0.1, 50.0, "Noise scale of nucleation bumps")
    _fsock(iface, "Voxel Size", 0.025, 0.005, 0.2, "Remesh resolution (smaller = slower)")

    rm = iface.new_socket(name="Remesh", in_out='INPUT', socket_type='NodeSocketBool')
    rm.default_value = True
    rm.description = "Volume remesh each step so the surface never runs out of detail"

    n = ng.nodes
    lk = ng.links

    gin = _new(n, 'NodeGroupInput', (-1600, 0))
    gout = _new(n, 'NodeGroupOutput', (2400, 0))

    # ---- pre-sim: nucleation bumps (consumed on frame 1 only) ----
    pos0 = _new(n, 'GeometryNodeInputPosition', (-1600, -300))
    noise = _new(n, 'ShaderNodeTexNoise', (-1420, -300))
    _link(lk, _osock(pos0, 'Position', 0), _sock(noise, 'Vector'), "noise vec")
    _link(lk, _osock(gin, 'Bump Scale'), _sock(noise, 'Scale'), "noise scale")

    bump_map = _new(n, 'ShaderNodeMapRange', (-1240, -300))
    bump_map.interpolation_type = 'SMOOTHSTEP'
    _set(bump_map, 'From Min', 0.6); _set(bump_map, 'From Max', 0.85)
    _set(bump_map, 'To Min', 0.0);   _set(bump_map, 'To Max', 1.0)
    _link(lk, _osock(noise, 'Fac', 0), _sock(bump_map, 'Value', 0), "bump map")

    bump_amt = _new(n, 'ShaderNodeMath', (-1060, -300))
    bump_amt.operation = 'MULTIPLY'
    _link(lk, _osock(bump_map, 'Result', 0), bump_amt.inputs[0], "bump amt a")
    _link(lk, _osock(gin, 'Seed Bumps'), bump_amt.inputs[1], "bump amt b")

    bump_vec = _new(n, 'ShaderNodeCombineXYZ', (-880, -300))
    _link(lk, bump_amt.outputs[0], _sock(bump_vec, 'Z'), "bump z")

    seed_sp = _new(n, 'GeometryNodeSetPosition', (-880, 0))
    _link(lk, _osock(gin, 'Geometry', 0), _sock(seed_sp, 'Geometry', 0), "seed geo")
    _link(lk, _osock(bump_vec, 'Vector', 0), _sock(seed_sp, 'Offset'), "seed offset")

    # ---- simulation zone ----
    sim_out = _new(n, 'GeometryNodeSimulationOutput', (2000, 0))
    sim_in = _new(n, 'GeometryNodeSimulationInput', (-680, 0))
    sim_in.pair_with_output(sim_out)
    _link(lk, _osock(seed_sp, 'Geometry', 0), _sock(sim_in, 'Geometry', 0), "sim seed")

    geo = _osock(sim_in, 'Geometry', 1)  # 0 is Delta Time on outputs

    pos = _new(n, 'GeometryNodeInputPosition', (-480, -260))
    nrm = _new(n, 'GeometryNodeInputNormal', (-480, -420))

    # h = max(HeightLimit - P.z, 0)
    sep = _new(n, 'ShaderNodeSeparateXYZ', (-300, -260))
    _link(lk, _osock(pos, 'Position', 0), sep.inputs[0], "sep pos")
    h_sub = _new(n, 'ShaderNodeMath', (-120, -200))
    h_sub.operation = 'SUBTRACT'
    _link(lk, _osock(gin, 'Height Limit'), h_sub.inputs[0], "h limit")
    _link(lk, _osock(sep, 'Z'), h_sub.inputs[1], "h z")
    h = _new(n, 'ShaderNodeMath', (60, -200))
    h.operation = 'MAXIMUM'; _set(h, 1, 0.0)
    _link(lk, h_sub.outputs[0], h.inputs[0], "h max")

    # d = dot(N, up)
    d = _new(n, 'ShaderNodeVectorMath', (-120, -420))
    d.operation = 'DOT_PRODUCT'
    _link(lk, _osock(nrm, 'Normal', 0), d.inputs[0], "dot n")
    _set(d, 1, (0.0, 0.0, 1.0))

    # a = fit11(cos(t * speed), BandMin, BandMax)
    t = _new(n, 'GeometryNodeInputSceneTime', (-480, -620))
    t_mul = _new(n, 'ShaderNodeMath', (-300, -620))
    t_mul.operation = 'MULTIPLY'
    _link(lk, _osock(t, 'Seconds', 0), t_mul.inputs[0], "time")
    _link(lk, _osock(gin, 'Cycle Speed'), t_mul.inputs[1], "cycle speed")
    t_cos = _new(n, 'ShaderNodeMath', (-120, -620))
    t_cos.operation = 'COSINE'
    _link(lk, t_mul.outputs[0], t_cos.inputs[0], "cos")
    a = _new(n, 'ShaderNodeMapRange', (60, -620))
    _set(a, 'From Min', -1.0); _set(a, 'From Max', 1.0)
    _link(lk, t_cos.outputs[0], _sock(a, 'Value', 0), "a val")
    _link(lk, _osock(gin, 'Band Min'), _sock(a, 'To Min'), "a min")
    _link(lk, _osock(gin, 'Band Max'), _sock(a, 'To Max'), "a max")

    # m = 1 - smoothstep(inner, outer, abs(d - a))
    da = _new(n, 'ShaderNodeMath', (240, -480))
    da.operation = 'SUBTRACT'
    _link(lk, _osock(d, 'Value', 1), da.inputs[0], "d-a d")
    _link(lk, _osock(a, 'Result', 0), da.inputs[1], "d-a a")
    da_abs = _new(n, 'ShaderNodeMath', (420, -480))
    da_abs.operation = 'ABSOLUTE'
    _link(lk, da.outputs[0], da_abs.inputs[0], "abs")
    m = _new(n, 'ShaderNodeMapRange', (600, -480))
    m.interpolation_type = 'SMOOTHSTEP'
    _set(m, 'To Min', 1.0); _set(m, 'To Max', 0.0)
    _link(lk, da_abs.outputs[0], _sock(m, 'Value', 0), "m val")
    _link(lk, _osock(gin, 'Band Inner'), _sock(m, 'From Min'), "m inner")
    _link(lk, _osock(gin, 'Band Outer'), _sock(m, 'From Max'), "m outer")

    # ray origin = P + N * 0.02 (avoid self-hit at origin)
    n_eps = _new(n, 'ShaderNodeVectorMath', (-120, -820))
    n_eps.operation = 'SCALE'; _set(n_eps, 'Scale', 0.02)
    _link(lk, _osock(nrm, 'Normal', 0), n_eps.inputs[0], "eps n")
    origin = _new(n, 'ShaderNodeVectorMath', (60, -820))
    origin.operation = 'ADD'
    _link(lk, _osock(pos, 'Position', 0), origin.inputs[0], "origin p")
    _link(lk, n_eps.outputs[0], origin.inputs[1], "origin eps")

    # AO ray: along normal against self. Hit = occluded.
    ray_ao = _new(n, 'GeometryNodeRaycast', (300, -820))
    _link(lk, geo, _sock(ray_ao, 'Target Geometry', 0), "ao target")
    _link(lk, origin.outputs[0], _sock(ray_ao, 'Source Position'), "ao origin")
    _link(lk, _osock(nrm, 'Normal', 0), _sock(ray_ao, 'Ray Direction'), "ao dir")
    _link(lk, _osock(gin, 'Occlusion Dist'), _sock(ray_ao, 'Ray Length'), "ao len")
    ao = _new(n, 'ShaderNodeMath', (520, -820))
    ao.operation = 'SUBTRACT'; _set(ao, 0, 1.0)
    _link(lk, _osock(ray_ao, 'Is Hit', 0), ao.inputs[1], "ao invert")

    # shadow ray: toward the light
    to_light = _new(n, 'ShaderNodeVectorMath', (60, -1060))
    to_light.operation = 'SCALE'; _set(to_light, 'Scale', -1.0)
    _link(lk, _osock(gin, 'Light Direction'), to_light.inputs[0], "to light")
    ray_sh = _new(n, 'GeometryNodeRaycast', (300, -1060))
    _link(lk, geo, _sock(ray_sh, 'Target Geometry', 0), "sh target")
    _link(lk, origin.outputs[0], _sock(ray_sh, 'Source Position'), "sh origin")
    _link(lk, to_light.outputs[0], _sock(ray_sh, 'Ray Direction'), "sh dir")
    _set(ray_sh, 'Ray Length', 10.0)
    sh_amt = _new(n, 'ShaderNodeMath', (520, -1060))
    sh_amt.operation = 'MULTIPLY'
    _link(lk, _osock(ray_sh, 'Is Hit', 0), sh_amt.inputs[0], "sh hit")
    _link(lk, _osock(gin, 'Shadow Influence'), sh_amt.inputs[1], "sh amt")
    shadow = _new(n, 'ShaderNodeMath', (700, -1060))
    shadow.operation = 'SUBTRACT'; _set(shadow, 0, 1.0)
    _link(lk, sh_amt.outputs[0], shadow.inputs[1], "sh invert")

    # total = m * h * ao * shadow * grow_amount
    prev = None
    for i, (sock_a, sock_b) in enumerate((
            (_osock(m, 'Result', 0), h.outputs[0]),
            (None, ao.outputs[0]),
            (None, shadow.outputs[0]),
            (None, _osock(gin, 'Grow Amount')))):
        mul = _new(n, 'ShaderNodeMath', (820 + i * 180, -420 - i * 60))
        mul.operation = 'MULTIPLY'
        _link(lk, sock_a if prev is None else prev.outputs[0], mul.inputs[0], "mul%d a" % i)
        _link(lk, sock_b, mul.inputs[1], "mul%d b" % i)
        prev = mul

    offset = _new(n, 'ShaderNodeVectorMath', (1540, -420))
    offset.operation = 'SCALE'
    _link(lk, _osock(nrm, 'Normal', 0), offset.inputs[0], "offset n")
    _link(lk, prev.outputs[0], _sock(offset, 'Scale'), "offset scale")

    grow = _new(n, 'GeometryNodeSetPosition', (1540, -100))
    _link(lk, geo, _sock(grow, 'Geometry', 0), "grow geo")
    _link(lk, offset.outputs[0], _sock(grow, 'Offset'), "grow offset")

    grown = _osock(grow, 'Geometry', 0)

    # remesh round-trip so we never run out of detail
    remeshed = _build_remesh(n, lk, gin, grown, (1720, -260))

    if remeshed is not None:
        sw = _new(n, 'GeometryNodeSwitch', (2000, 200))
        sw.input_type = 'GEOMETRY'
        _link(lk, _osock(gin, 'Remesh'), _sock(sw, 'Switch', 0), "sw bool")
        _link(lk, grown, _sock(sw, 'False'), "sw false")
        _link(lk, remeshed, _sock(sw, 'True'), "sw true")
        _link(lk, _osock(sw, 'Output', 0), _sock(sim_out, 'Geometry', 1), "sim out")
    else:
        _link(lk, grown, _sock(sim_out, 'Geometry', 1), "sim out direct")

    # ---- post-sim ----
    smooth = _new(n, 'GeometryNodeSetShadeSmooth', (2200, 0))
    _link(lk, _osock(sim_out, 'Geometry', 0), _sock(smooth, 'Geometry', 0), "smooth in")
    _link(lk, _osock(smooth, 'Geometry', 0), _sock(gout, 'Geometry', 0), "group out")

    ng['gf_version'] = GF_VERSION
    ng['gf_build_ok'] = int(not _LOG or all("remesh:" in s or "retired" in s for s in _LOG))
    if not ng['gf_build_ok']:
        _log("build finished WITH WARNINGS — check links above")
    else:
        _log("build ok")
    return ng


# ------------------------------------------------------------------ material

def build_material():
    mat = bpy.data.materials.get(MAT_NAME)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(MAT_NAME)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    if bsdf is None:
        return mat

    _set(bsdf, 'Base Color', (0.92, 0.90, 0.86, 1.0))
    _set(bsdf, 'Roughness', 0.55)
    _set(bsdf, 'Subsurface Weight', 0.35)
    _set(bsdf, 'Subsurface Radius', (0.12, 0.10, 0.07))

    geo = _new(nt.nodes, 'ShaderNodeNewGeometry', (-800, 0))
    sep = _new(nt.nodes, 'ShaderNodeSeparateXYZ', (-620, 0))
    _link(nt.links, _osock(geo, 'Normal'), sep.inputs[0], "mat n")
    crown = _new(nt.nodes, 'ShaderNodeMapRange', (-440, 0))
    crown.interpolation_type = 'SMOOTHSTEP'
    _set(crown, 'From Min', 0.75); _set(crown, 'From Max', 0.98)
    _link(nt.links, _osock(sep, 'Z'), _sock(crown, 'Value', 0), "mat crown")

    noise = _new(nt.nodes, 'ShaderNodeTexNoise', (-620, -250))
    _set(noise, 'Scale', 14.0)
    breakup = _new(nt.nodes, 'ShaderNodeMath', (-260, -100))
    breakup.operation = 'MULTIPLY'
    _link(nt.links, _osock(crown, 'Result', 0), breakup.inputs[0], "mat b1")
    _link(nt.links, _osock(noise, 'Fac', 0), breakup.inputs[1], "mat b2")

    gold = _new(nt.nodes, 'ShaderNodeRGB', (-440, -420))
    gold.outputs[0].default_value = (0.72, 0.45, 0.12, 1.0)
    mix = _new(nt.nodes, 'ShaderNodeMix', (-80, -200))
    mix.data_type = 'RGBA'
    _set(mix, 'A', (0.92, 0.90, 0.86, 1.0))
    _link(nt.links, breakup.outputs[0], _sock(mix, 'Factor', 0), "mat fac")
    _link(nt.links, gold.outputs[0], _sock(mix, 'B'), "mat gold")
    _link(nt.links, _osock(mix, 'Result'), _sock(bsdf, 'Base Color'), "mat base")

    met = _new(nt.nodes, 'ShaderNodeMath', (-80, -420))
    met.operation = 'MULTIPLY'; _set(met, 1, 0.6)
    _link(nt.links, breakup.outputs[0], met.inputs[0], "mat met")
    _link(nt.links, met.outputs[0], _sock(bsdf, 'Metallic'), "mat met out")
    return mat


# ------------------------------------------------------------------ operator / panel

class GROWTHFORGE_OT_add_seed(bpy.types.Operator):
    bl_idname = "growthforge.add_seed"
    bl_label = "Growth Forge Seed"
    bl_description = "Add a seed blob with the mushroomify growth solver. Press Space to grow"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=4, radius=0.5)
        obj = context.active_object
        obj.name = "GrowthForge"
        obj.scale = (1.0, 1.0, 0.35)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

        mod = obj.modifiers.new("Growth Forge", 'NODES')
        mod.node_group = build_solver_group()
        obj.data.materials.append(build_material())

        scn = context.scene
        scn.frame_start = 1
        if scn.frame_end < 450:
            scn.frame_end = 450
        scn.frame_current = 1

        if _LOG and any("skipped" in s or "not available" in s for s in _LOG):
            self.report({'WARNING'}, "Seeded with build warnings — see system console")
        else:
            self.report({'INFO'}, "Growth Forge seeded — press Space, ~450 frames")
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
                     text="Add Growth Seed", icon='OUTLINER_OB_POINTCLOUD')

        obj = context.active_object
        mod = None
        if obj is not None:
            mod = next((mo for mo in obj.modifiers
                        if mo.type == 'NODES' and mo.node_group
                        and mo.node_group.name.startswith(NG_NAME)), None)

        if mod is not None:
            ng = mod.node_group
            col.separator()
            col.label(text="Solver on: " + obj.name, icon='MOD_FLUIDSIM')
            if ng.get('gf_version') != GF_VERSION:
                col.label(text="Old solver build — delete object,", icon='ERROR')
                col.label(text="re-add seed to rebuild")
            elif not ng.get('gf_build_ok', 1):
                col.label(text="Build warnings — see console", icon='ERROR')
            box = col.box().column(align=True)
            for key in ("Grow Amount", "Cycle Speed", "Band Min", "Band Max",
                        "Occlusion Dist", "Shadow Influence", "Seed Bumps",
                        "Voxel Size", "Remesh"):
                idn = _mod_input_id(mod, key)
                if idn is not None:
                    box.prop(mod, f'["{idn}"]', text=key)
            col.separator()
            col.label(text="Space = grow, frame 1 = reset", icon='PLAY')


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
