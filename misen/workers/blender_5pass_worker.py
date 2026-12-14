"""Pure bpy worker run by Angelo or Blender with --python: textured semantic stage, anchor projection bake and
five synchronized passes per camera. Package data, never imported by the misen command line."""
import hashlib
import json
import math
import struct
import sys
import traceback
import zlib
from pathlib import Path

import bmesh
import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Euler, Matrix, Vector

JOB = None
OUT = None


def srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_rgb(value):
    if isinstance(value, (list, tuple)):
        return tuple(float(v) / (255.0 if max(value) > 1 else 1.0) for v in value[:3])
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def lin(value):
    return tuple(srgb_to_linear(c) for c in hex_rgb(value)) + (1.0,)


def write_png(path, arr):
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    channels = 1 if arr.ndim == 2 else arr.shape[2]
    depth = 16 if arr.dtype == np.uint16 else 8
    ctype = {1: 0, 3: 2, 4: 6}[channels]
    data = arr.astype(">u2") if depth == 16 else arr.astype(np.uint8)
    rows = data.reshape(h, -1)
    raw = b"".join(b"\x00" + rows[y].tobytes() for y in range(h))

    def chunk(tag, payload):
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
    Path(path).write_bytes(png)


def new_node(tree, kind, **props):
    node = tree.nodes.new(kind)
    for key, value in props.items():
        setattr(node, key, value)
    return node


def emission_material(name, spec, anchor=None):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    tree = mat.node_tree
    tree.nodes.clear()
    out = new_node(tree, "ShaderNodeOutputMaterial")
    base = new_node(tree, "ShaderNodeEmission")
    base.inputs["Strength"].default_value = 1.0
    color = spec.get("color", "#b0a090")
    summary = {"material": name, "base_color_hex": color if isinstance(color, str) else None,
               "texture": None, "procedural": spec.get("procedural"), "anchor_projected": bool(anchor)}
    if spec.get("texture"):
        img = bpy.data.images.load(spec["texture"], check_existing=True)
        tex = new_node(tree, "ShaderNodeTexImage", image=img)
        tree.links.new(tex.outputs["Color"], base.inputs["Color"])
        summary["texture"] = Path(spec["texture"]).name
    elif spec.get("procedural"):
        coord = new_node(tree, "ShaderNodeTexCoord")
        kind = spec["procedural"]
        if kind in ("wood", "fabric"):
            tex = new_node(tree, "ShaderNodeTexWave")
            tex.inputs["Scale"].default_value = 6.0 if kind == "wood" else 40.0
            tex.inputs["Distortion"].default_value = 4.0 if kind == "wood" else 0.5
        elif kind == "tile":
            tex = new_node(tree, "ShaderNodeTexChecker")
            tex.inputs["Scale"].default_value = 8.0
        else:
            tex = new_node(tree, "ShaderNodeTexNoise")
            tex.inputs["Scale"].default_value = 12.0
        tree.links.new(coord.outputs["Object"], tex.inputs["Vector"])
        ramp = new_node(tree, "ShaderNodeValToRGB")
        r, g, b, a = lin(color)
        ramp.color_ramp.elements[0].color = (r * 0.78, g * 0.78, b * 0.78, 1.0)
        ramp.color_ramp.elements[1].color = (r, g, b, 1.0)
        fac = tex.outputs["Fac"] if "Fac" in tex.outputs else tex.outputs[1]
        tree.links.new(fac, ramp.inputs["Fac"])
        tree.links.new(ramp.outputs["Color"], base.inputs["Color"])
    else:
        base.inputs["Color"].default_value = lin(color)
    shader = base.outputs["Emission"]
    if anchor is not None:
        uv = new_node(tree, "ShaderNodeUVMap", uv_map="anchor_proj")
        img = new_node(tree, "ShaderNodeTexImage", image=anchor, extension="EXTEND")
        tree.links.new(uv.outputs["UV"], img.inputs["Vector"])
        styled = new_node(tree, "ShaderNodeEmission")
        tree.links.new(img.outputs["Color"], styled.inputs["Color"])
        vis = new_node(tree, "ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name="anchor_vis")
        mix = new_node(tree, "ShaderNodeMixShader")
        tree.links.new(vis.outputs["Fac"], mix.inputs["Fac"])
        tree.links.new(base.outputs["Emission"], mix.inputs[1])
        tree.links.new(styled.outputs["Emission"], mix.inputs[2])
        shader = mix.outputs["Shader"]
    tree.links.new(shader, out.inputs["Surface"])
    return mat, summary


def new_bmesh():
    """bmesh with a 'UVMap' loop layer so calc_uvs gives builder meshes real texture coordinates."""
    bm = bmesh.new()
    bm.loops.layers.uv.new("UVMap")
    return bm


def box(bm, center, size, rot=None):
    m = Matrix.Translation(Vector(center)) @ (rot or Matrix.Identity(4)) @ Matrix.Diagonal((*size, 1.0))
    bmesh.ops.create_cube(bm, size=1.0, matrix=m, calc_uvs=True)


def cylinder(bm, center, radius, depth, segments=24):
    m = Matrix.Translation(Vector(center))
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segments, radius1=radius, radius2=radius,
                          depth=depth, matrix=m, calc_uvs=True)


def grid(bm, center, size, rot, cell=0.25):
    xs = max(1, int(round(size[0] / cell)))
    ys = max(1, int(round(size[1] / cell)))
    m = Matrix.Translation(Vector(center)) @ rot @ Matrix.Diagonal((size[0] / 2, size[1] / 2, 1.0, 1.0))
    bmesh.ops.create_grid(bm, x_segments=xs, y_segments=ys, size=1.0, matrix=m, calc_uvs=True)


def build_parts(bm, cls, d):
    w, dp, h = d
    if cls in ("desk", "table"):
        box(bm, (0, 0, h - 0.025), (w, dp, 0.05))
        for sx in (-1, 1):
            for sy in (-1, 1):
                box(bm, (sx * (w / 2 - 0.05), sy * (dp / 2 - 0.05), (h - 0.05) / 2), (0.05, 0.05, h - 0.05))
    elif cls == "chair":
        seat = h * 0.48
        box(bm, (0, 0, seat), (w, dp, 0.05))
        box(bm, (0, dp / 2 - 0.025, seat + (h - seat) / 2), (w, 0.05, h - seat))
        for sx in (-1, 1):
            for sy in (-1, 1):
                box(bm, (sx * (w / 2 - 0.03), sy * (dp / 2 - 0.03), seat / 2), (0.04, 0.04, seat))
    elif cls in ("window_frame", "window"):
        t = 0.06
        box(bm, (0, 0, h - t / 2), (w, dp, t))
        box(bm, (0, 0, t / 2), (w, dp, t))
        box(bm, (-w / 2 + t / 2, 0, h / 2), (t, dp, h))
        box(bm, (w / 2 - t / 2, 0, h / 2), (t, dp, h))
        box(bm, (0, 0, h / 2), (t * 0.6, dp, h))
        box(bm, (0, 0, h / 2), (w, dp, t * 0.6))
    elif cls == "bookshelf":
        box(bm, (-w / 2 + 0.02, 0, h / 2), (0.04, dp, h))
        box(bm, (w / 2 - 0.02, 0, h / 2), (0.04, dp, h))
        box(bm, (0, dp / 2 - 0.01, h / 2), (w, 0.02, h))
        for i in range(5):
            box(bm, (0, 0, 0.02 + i * (h - 0.04) / 4), (w, dp, 0.03))
    elif cls == "bed":
        box(bm, (0, 0, h * 0.3), (w, dp, h * 0.25))
        box(bm, (0, 0, h * 0.5), (w * 0.96, dp * 0.96, h * 0.18))
        box(bm, (0, -dp / 2 + 0.04, h * 0.6), (w, 0.08, h * 1.2))
    elif cls == "lamp":
        cylinder(bm, (0, 0, 0.02), w * 0.35, 0.04)
        cylinder(bm, (0, 0, h * 0.45), 0.015, h * 0.85)
        bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=24, radius1=w / 2, radius2=w / 3.2,
                              depth=h * 0.25, matrix=Matrix.Translation((0, 0, h * 0.86)), calc_uvs=True)
    elif cls == "rug":
        box(bm, (0, 0, 0.005), (w, dp, 0.01))
    elif cls == "door":
        box(bm, (0, 0, h / 2), (w, dp, h))
        box(bm, (w * 0.38, -dp / 2 - 0.02, h * 0.48), (0.03, 0.04, 0.12))
    elif cls == "sofa":
        box(bm, (0, 0, h * 0.25), (w, dp, h * 0.3))
        box(bm, (0, dp / 2 - 0.1, h * 0.6), (w, 0.2, h * 0.8))
        for sx in (-1, 1):
            box(bm, (sx * (w / 2 - 0.1), 0, h * 0.45), (0.2, dp, h * 0.55))
    else:
        box(bm, (0, 0, h / 2), (w, dp, h))


def mesh_object(name, bm):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(obj)
    return obj


def import_asset(path):
    before = set(bpy.data.objects)
    suffix = Path(path).suffix.lower()
    if suffix in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif suffix == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif suffix == ".obj":
        bpy.ops.wm.obj_import(filepath=path)
    else:
        raise ValueError("unsupported asset " + path)
    return [o for o in bpy.data.objects if o not in before]


def unlit_imported(objs, base_name, spec):
    """Swap imported PBR materials for emission of their base color texture or value (NPR plate).

    Meshes that arrive without any material get the prop's declared color/texture instead of a gray default.
    """
    summaries, fallback = [], None
    for obj in objs:
        if obj.type != "MESH":
            continue
        slots = [slot for slot in obj.material_slots if slot.material is not None]
        if not slots:
            if fallback is None:
                fallback, summary = emission_material(base_name + "_fallback", spec)
                summaries.append(summary)
            obj.data.materials.clear()
            obj.data.materials.append(fallback)
            continue
        for slot in slots:
            src = slot.material
            bsdf = next((n for n in src.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if src.use_nodes else None
            color = tuple(bsdf.inputs["Base Color"].default_value) if bsdf is not None else tuple(src.diffuse_color)
            image = None
            if bsdf is not None and bsdf.inputs["Base Color"].is_linked:
                from_node = bsdf.inputs["Base Color"].links[0].from_node
                if from_node.type == "TEX_IMAGE":
                    image = from_node.image
            mat = bpy.data.materials.new(base_name + "_" + src.name)
            mat.use_nodes = True
            tree = mat.node_tree
            tree.nodes.clear()
            out = new_node(tree, "ShaderNodeOutputMaterial")
            emit = new_node(tree, "ShaderNodeEmission")
            if image is not None:
                tex = new_node(tree, "ShaderNodeTexImage", image=image)
                tree.links.new(tex.outputs["Color"], emit.inputs["Color"])
            else:
                emit.inputs["Color"].default_value = color
            tree.links.new(emit.outputs["Emission"], out.inputs["Surface"])
            slot.material = mat
            srgb = [int(round(max(0.0, min(1.0, c)) ** (1 / 2.2) * 255)) for c in color[:3]]
            summaries.append({"material": mat.name, "base_color_hex": "#{:02x}{:02x}{:02x}".format(*srgb),
                              "texture": image.name if image is not None else None, "procedural": None,
                              "anchor_projected": False})
    return summaries


def build_room(room, created):
    if not room:
        return
    W, D, H = room.get("width", 4.0), room.get("depth", 4.0), room.get("height", 2.7)
    surfaces = [
        ("floor", "floor", (0, 0, 0), (W, D), Matrix.Identity(4)),
        ("wall_back", "wall", (0, D / 2, H / 2), (W, H), Matrix.Rotation(math.radians(90), 4, "X")),
        ("wall_left", "wall", (-W / 2, 0, H / 2), (D, H),
         Matrix.Rotation(math.radians(90), 4, "Z") @ Matrix.Rotation(math.radians(90), 4, "X")),
        ("wall_right", "wall", (W / 2, 0, H / 2), (D, H),
         Matrix.Rotation(math.radians(-90), 4, "Z") @ Matrix.Rotation(math.radians(90), 4, "X")),
    ]
    if room.get("ceiling"):
        surfaces.append(("ceiling", "ceiling", (0, 0, H), (W, D), Matrix.Rotation(math.radians(180), 4, "X")))
    loc = JOB["location_id"]
    for name, cls, center, size, rot in surfaces:
        bm = new_bmesh()
        grid(bm, center, size, rot)
        obj = mesh_object(f"{loc}_{name}", bm)
        spec = room.get(cls) if isinstance(room.get(cls), dict) else {"color": room.get(cls + "_color", "#d8d2c4")}
        created.append({"object_id": f"{loc}_{name}", "semantic_class": cls, "objects": [obj], "spec": spec,
                        "blocks_sightline": cls == "wall", "source": "builder:" + cls, "project_anchor": True})


def build_props(created):
    for prop in JOB["props"]:
        oid = prop["object_id"]
        cls = prop["semantic_class"]
        dims = prop.get("dimensions", [1.0, 0.6, 0.75])
        if prop.get("asset"):
            objs = import_asset(prop["asset"])
            root = bpy.data.objects.new(oid, None)
            bpy.context.collection.objects.link(root)
            for o in objs:
                if o.parent is None:
                    o.parent = root
            meshes = [o for o in objs if o.type == "MESH"]
            source = "asset:" + Path(prop["asset"]).name
        else:
            bm = new_bmesh()
            build_parts(bm, cls, dims)
            if JOB.get("anchor_projection") and prop.get("project_anchor", True):
                # Per-vertex projected UVs interpolate affinely; denser faces keep the anchor image straight.
                bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=2, use_grid_fill=True)
            root = mesh_object(oid, bm)
            meshes = [root]
            source = "builder:" + cls
        root.location = Vector(prop.get("location", [0, 0, 0]))
        root.rotation_euler = Euler([math.radians(a) for a in prop.get("rotation_euler", [0, 0, 0])], "XYZ")
        if prop.get("scale"):
            root.scale = Vector(prop["scale"])
        created.append({"object_id": oid, "semantic_class": cls, "objects": meshes, "spec": prop,
                        "blocks_sightline": prop.get("blocks_sightline", False), "source": source,
                        "pass_index": prop["pass_index"], "id_color_rgb": prop["id_color_rgb"],
                        "project_anchor": prop.get("project_anchor", True), "imported": bool(prop.get("asset"))})


def make_camera(cam):
    data = bpy.data.cameras.new(cam["camera_id"])
    data.lens = float(cam.get("lens_mm", 35.0))
    data.shift_x = float(cam.get("shift_x", 0.0))
    data.shift_y = float(cam.get("shift_y", 0.0))
    data.clip_start = float(cam.get("clip_start", 0.05))
    data.clip_end = float(cam.get("clip_end", 200.0))
    obj = bpy.data.objects.new(cam["camera_id"], data)
    bpy.context.collection.objects.link(obj)
    obj.location = Vector(cam["location"])
    obj.rotation_euler = Euler([math.radians(a) for a in cam["rotation_euler"]], "XYZ")
    return obj


def set_resolution(scene, res):
    scene.render.resolution_x, scene.render.resolution_y = int(res[0]), int(res[1])
    scene.render.resolution_percentage = 100
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1.0


def bake_anchor_projection(scene, created, cam_obj, image):
    """Camera-projection UV style bake: anchor UVs + per-face visibility glued to the mesh data."""
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    cam_loc = cam_obj.matrix_world.translation
    projected = 0
    for item in created:
        if not item.get("project_anchor", True):
            continue
        for obj in item["objects"]:
            me = obj.data
            uv = me.uv_layers.get("anchor_proj") or me.uv_layers.new(name="anchor_proj")
            attr = me.attributes.get("anchor_vis") or me.attributes.new(name="anchor_vis", type="FLOAT", domain="FACE")
            mw = obj.matrix_world
            rot = mw.to_3x3()
            for poly in me.polygons:
                center = mw @ poly.center
                normal = (rot @ poly.normal).normalized()
                to_cam = cam_loc - center
                ndc = world_to_camera_view(scene, cam_obj, center)
                visible = normal.dot(to_cam) > 0 and 0 <= ndc.x <= 1 and 0 <= ndc.y <= 1 and ndc.z > 0
                if visible:
                    hit, *_ = scene.ray_cast(depsgraph, center + normal * 1e-3, to_cam.normalized(),
                                             distance=max(0.0, to_cam.length - 2e-3))
                    visible = not hit
                attr.data[poly.index].value = 1.0 if visible else 0.0
                projected += int(visible)
                for li in poly.loop_indices:
                    p = world_to_camera_view(scene, cam_obj, mw @ me.vertices[me.loops[li].vertex_index].co)
                    uv.data[li].uv = (p.x, p.y)
    return projected


def flat_material(name, color=None, attr=None, depth=None, ao=None):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    tree = mat.node_tree
    tree.nodes.clear()
    out = new_node(tree, "ShaderNodeOutputMaterial")
    emit = new_node(tree, "ShaderNodeEmission")
    emit.inputs["Strength"].default_value = 1.0
    if attr:
        node = new_node(tree, "ShaderNodeAttribute", attribute_type="OBJECT", attribute_name=attr)
        tree.links.new(node.outputs["Color"], emit.inputs["Color"])
    elif depth:
        cam = new_node(tree, "ShaderNodeCameraData")
        rng = new_node(tree, "ShaderNodeMapRange", clamp=True)
        rng.inputs["From Min"].default_value = depth[0]
        rng.inputs["From Max"].default_value = depth[1]
        rng.inputs["To Min"].default_value = 1.0
        rng.inputs["To Max"].default_value = 0.0
        tree.links.new(cam.outputs["View Z Depth"], rng.inputs["Value"])
        tree.links.new(rng.outputs["Result"], emit.inputs["Color"])
    elif ao:
        node = new_node(tree, "ShaderNodeAmbientOcclusion", samples=int(ao[1]), only_local=False)
        node.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
        node.inputs["Distance"].default_value = float(ao[0])
        tree.links.new(node.outputs["AO"], emit.inputs["Color"])
    else:
        emit.inputs["Color"].default_value = color
    tree.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return mat


def set_world(scene, rgba_linear):
    world = scene.world or bpy.data.worlds.new("misen_world")
    scene.world = world
    world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs["Color"].default_value = rgba_linear
    bg.inputs["Strength"].default_value = 1.0


def render_exr(scene, path, samples, nearest=False):
    scene.cycles.samples = samples
    scene.cycles.pixel_filter_type = "BOX" if nearest else "BLACKMAN_HARRIS"
    scene.cycles.filter_width = 0.01 if nearest else 1.5
    settings = scene.render.image_settings
    settings.file_format = "OPEN_EXR"
    settings.color_depth = "32"
    settings.color_mode = "RGB"
    settings.exr_codec = "ZIP"
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(str(path), check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    bpy.data.images.remove(img)
    Path(path).unlink()
    return np.flipud(buf.reshape(h, w, 4))


def render_png(scene, path, samples):
    scene.cycles.samples = samples
    scene.cycles.pixel_filter_type = "BLACKMAN_HARRIS"
    scene.cycles.filter_width = 1.5
    settings = scene.render.image_settings
    settings.file_format = "PNG"
    settings.color_mode = "RGB"
    settings.color_depth = "8"
    settings.compression = 15
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def camera_depth_range(cam_obj, created):
    inv = cam_obj.matrix_world.inverted()
    depths = []
    for item in created:
        for obj in item["objects"]:
            for corner in obj.bound_box:
                z = -(inv @ (obj.matrix_world @ Vector(corner))).z
                if z > 0:
                    depths.append(z)
    near = max(cam_obj.data.clip_start, min(depths) * 0.98) if depths else cam_obj.data.clip_start
    far = max(depths) * 1.02 if depths else cam_obj.data.clip_end
    return round(near, 4), round(max(far, near + 1e-3), 4)


def bbox_world(objs):
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    if not pts:
        return [0, 0, 0], [0, 0, 0]
    return ([round(min(p[i] for p in pts), 4) for i in range(3)], [round(max(p[i] for p in pts), 4) for i in range(3)])


def main():
    global JOB, OUT
    JOB = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
    OUT = Path(JOB["out_dir"])
    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = False
    scene.cycles.seed = 0
    scene.cycles.max_bounces = 0
    scene.render.dither_intensity = 0.0
    scene.render.film_transparent = False
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0

    created = []
    build_room(JOB.get("room"), created)
    build_props(created)
    index = max([c.get("pass_index", 0) for c in created] + [0])
    for item in created:
        if "pass_index" not in item:
            index += 1
            item["pass_index"] = index
            hue = (index * 0.618033988749895) % 1.0
            import colorsys
            item["id_color_rgb"] = [int(round(c * 255)) for c in colorsys.hsv_to_rgb(hue, 0.55 + 0.4 * ((index * 7) % 5) / 4,
                                                                                     0.55 + 0.4 * ((index * 3) % 4) / 3)]
        for obj in item["objects"]:
            obj.pass_index = item["pass_index"]
            obj["misen_id_color"] = [c / 255.0 for c in item["id_color_rgb"]]
            obj["misen_object_id"] = item["object_id"]
    cams = {c["camera_id"]: make_camera(c) for c in JOB["cameras"]}
    anchor_img, projected = None, 0
    if JOB.get("anchor_projection"):
        anchor = JOB["anchor_projection"]
        anchor_img = bpy.data.images.load(anchor["image"], check_existing=False)
        cam_spec = next(c for c in JOB["cameras"] if c["camera_id"] == anchor["camera_id"])
        set_resolution(scene, cam_spec["resolution"])
        projected = bake_anchor_projection(scene, created, cams[anchor["camera_id"]], anchor_img)
    materials = {}
    for item in created:
        if item.get("imported"):
            item["material_summary"] = unlit_imported(item["objects"], item["object_id"], item["spec"])
            continue
        use_anchor = anchor_img if (anchor_img is not None and item.get("project_anchor", True)) else None
        mat, summary = emission_material(item["object_id"] + "_mat", item["spec"], use_anchor)
        for obj in item["objects"]:
            obj.data.materials.clear()
            obj.data.materials.append(mat)
        item["material_summary"] = [summary]
        materials[item["object_id"]] = mat
    bpy.context.view_layer.update()
    blend_path = OUT / "stage.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=False)
    blend_sha = hashlib.sha256(blend_path.read_bytes()).hexdigest()
    all_objs = [o for item in created for o in item["objects"]]
    bmin, bmax = bbox_world(all_objs)
    legend = {"background": [0, 0, 0], "objects": {item["object_id"]: {"pass_index": item["pass_index"],
                                                                        "id_color_rgb": item["id_color_rgb"],
                                                                        "semantic_class": item["semantic_class"]}
                                                    for item in created}}
    layout = {"location_id": JOB["location_id"], "layout_rev": JOB["layout_rev"], "blend_sha256": blend_sha,
              "bounds_min": bmin, "bounds_max": bmax, "objects": [], "cameras": []}
    for item in created:
        lo, hi = bbox_world(item["objects"])
        layout["objects"].append({"object_id": item["object_id"], "semantic_class": item["semantic_class"],
                                  "pass_index": item["pass_index"], "id_color_rgb": item["id_color_rgb"],
                                  "bbox_world_min": lo, "bbox_world_max": hi,
                                  "material_summary": item["material_summary"],
                                  "blocks_sightline": bool(item["blocks_sightline"]), "source": item["source"]})
    view_layer = scene.view_layers[0]
    report = {"ok": True, "run_id": JOB.get("run_id"), "blender_version": bpy.app.version_string, "objects": len(created),
              "anchor_faces_visible": projected, "cameras": {}}
    bg_linear = lin(JOB.get("background_color", "#c9d6e3"))
    id_colors = np.array([item["id_color_rgb"] for item in created] + [[0, 0, 0]], dtype=np.int32)
    for cam in JOB["cameras"]:
        cid = cam["camera_id"]
        cam_obj = cams[cid]
        scene.camera = cam_obj
        set_resolution(scene, cam["resolution"])
        cdir = OUT / cid
        cdir.mkdir(parents=True, exist_ok=True)
        near, far = camera_depth_range(cam_obj, created)
        view_layer.material_override = None
        scene.render.use_freestyle = False
        set_world(scene, bg_linear)
        render_png(scene, cdir / "pass1_color_plate.png", JOB["color_samples"])
        set_world(scene, (0.0, 0.0, 0.0, 1.0))
        view_layer.material_override = flat_material("misen_depth", depth=(near, far))
        px = render_exr(scene, cdir / "_depth.exr", 16)
        scale = 65535 if JOB["depth_bits"] == 16 else 255
        depth = np.clip(np.rint(px[..., 0] * scale), 0, scale).astype(np.uint16 if scale == 65535 else np.uint8)
        write_png(cdir / "pass2_zdepth.png", depth)
        set_world(scene, (1.0, 1.0, 1.0, 1.0))
        view_layer.material_override = flat_material("misen_line_white", color=(1.0, 1.0, 1.0, 1.0))
        scene.render.use_freestyle = True
        scene.render.line_thickness_mode = "ABSOLUTE"
        scene.render.line_thickness = JOB["line_thickness"]
        view_layer.use_freestyle = True
        fs = view_layer.freestyle_settings
        fs.crease_angle = math.radians(134)
        lineset = fs.linesets[0] if len(fs.linesets) else fs.linesets.new("misen_lines")
        lineset.select_silhouette = True
        lineset.select_border = True
        lineset.select_crease = True
        if lineset.linestyle is None:
            lineset.linestyle = bpy.data.linestyles.new("misen_linestyle")
        lineset.linestyle.color = (0.0, 0.0, 0.0)
        px = render_exr(scene, cdir / "_line.exr", 4)
        line = np.clip(np.rint(px[..., :3].mean(axis=-1) * 255), 0, 255).astype(np.uint8)
        if JOB.get("lineart_polarity", "white_on_black") == "white_on_black":
            line = 255 - line
        write_png(cdir / "pass3_lineart.png", line)
        scene.render.use_freestyle = False
        set_world(scene, (0.0, 0.0, 0.0, 1.0))
        view_layer.material_override = flat_material("misen_object_id", attr="misen_id_color")
        px = render_exr(scene, cdir / "_id.exr", 1, nearest=True)
        ids = np.clip(np.rint(px[..., :3] * 255), 0, 255).astype(np.int32)
        packed = (ids[..., 0] << 16) | (ids[..., 1] << 8) | ids[..., 2]
        known = np.isin(packed, (id_colors[:, 0] << 16) | (id_colors[:, 1] << 8) | id_colors[:, 2])
        write_png(cdir / "pass4_object_id.png", ids.astype(np.uint8))
        (cdir / "object_id_legend.json").write_text(json.dumps(legend, indent=2), encoding="utf-8")
        set_world(scene, (1.0, 1.0, 1.0, 1.0))
        view_layer.material_override = flat_material("misen_ao", ao=(JOB["ao_distance"], 16))
        px = render_exr(scene, cdir / "_ao.exr", JOB["ao_samples"])
        ao = np.clip(np.rint(px[..., :3].mean(axis=-1) * 255), 0, 255).astype(np.uint8)
        write_png(cdir / "pass5_contact_ao.png", ao)
        view_layer.material_override = None
        layout["cameras"].append({"camera_id": cid, "resolution": cam["resolution"], "lens_mm": cam.get("lens_mm", 35.0),
                                  "shift_x": cam.get("shift_x", 0.0), "location": cam["location"],
                                  "rotation_euler": cam["rotation_euler"], "depth_near": near, "depth_far": far})
        report["cameras"][cid] = {"depth_near": near, "depth_far": far,
                                  "id_unmatched_pixels": int((~known).sum())}
    (OUT / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "worker_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


try:
    main()
except Exception as exc:
    if OUT is not None:
        (OUT / "worker_report.json").write_text(json.dumps({"ok": False, "error": repr(exc),
                                                             "traceback": traceback.format_exc()}, indent=2),
                                                encoding="utf-8")
    traceback.print_exc()
    sys.exit(1)
