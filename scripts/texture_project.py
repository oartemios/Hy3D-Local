#!/usr/bin/env python3
"""Project a reference render onto a mesh and transfer baseColor to a low-poly.

Two-stage, game-ready baseColor:
1. Project the reference (capture azimuth + mirrored azimuth for the back)
   onto the HIGH-poly mesh, whose silhouette matches the render; every HP
   face gets a color (ray-tested), hidden faces inherit the nearest visible
   one in 3D. Colors are written as HP vertex colors.
2. Bake HP vertex colors onto the LOW-poly UV layout with a Cycles
   selected-to-active EMIT bake (margin in px). No HP UVs are needed.

Projecting straight onto the LP fails: remeshed thin bars and domes deviate
from the reference silhouette, ray tests reject them and the texture tears.

Optional de-lighting (``--delight``) flattens the reference's shading so the
result is albedo-like and composes with baked AO/normal.

Usage (inside Blender):
    blender -b -P scripts/texture_project.py -- <hp.glb> <lp.glb> <ref_png> <out_prefix> <azimuth_deg>
    blender -b -P scripts/texture_project.py -- hp.glb lp.glb ref.png out 30 \
        --delight --res 1024 --unwrap seams --margin 16 \
        --normal-map normal_1024.png --orm-map orm_1024.png

Writes <out>_texture.png (LP baseColor), <out>_splat.png (debug) and, when
LP is given, <out>_textured.glb. Summary printed as `TEXTURE_RESULT {json}`.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time

import numpy as np

try:  # guarded so unit tests can import the pure helpers without Blender
    import bpy
except ImportError:  # pragma: no cover
    bpy = None

EL = 18.0
FIT = 0.86  # object bbox fraction of the reference frame (matches prepare_ref margin)


# ---------------------------------------------------------------------------
# pure helpers (numpy only, unit-tested)
# ---------------------------------------------------------------------------

def parse_args(raw: list[str] | None = None) -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1:] if raw is None else raw
    p = argparse.ArgumentParser(description="Project reference onto HP, transfer baseColor to LP")
    p.add_argument("hp")
    p.add_argument("lp", nargs="?", default=None,
                   help="low-poly target; omit to only project onto the HP mesh")
    p.add_argument("ref")
    p.add_argument("out")
    p.add_argument("azimuth", type=float)
    p.add_argument("--res", type=int, default=1024, help="transferred texture resolution")
    p.add_argument("--unwrap", choices=("seams", "smart", "none"), default="seams",
                   help="UV method for the LP (none: keep existing UVs)")
    p.add_argument("--margin", type=int, default=16, help="bake margin in pixels")
    p.add_argument("--cage-scale", type=float, default=0.05)
    p.add_argument("--ray-scale", type=float, default=0.2)
    p.add_argument("--delight", action="store_true",
                   help="divide the reference by its low-frequency luminance")
    p.add_argument("--normal-map", default=None, help="tangent-space normal PNG to hook up")
    p.add_argument("--orm-map", default=None, help="ORM PNG (G=roughness, B=metalness)")
    return p.parse_args(argv)


def box_blur(a: np.ndarray, radius: int) -> np.ndarray:
    """Separable box blur (3 passes ~ Gaussian) via cumulative sums. a: (H,W[,C])."""
    if radius < 1:
        return a
    out = a.astype(np.float64, copy=True)
    for _ in range(3):
        for axis in (0, 1):
            n = out.shape[axis]
            pad = [(0, 0)] * out.ndim
            pad[axis] = (radius, radius)
            c = np.cumsum(np.pad(out, pad, mode="edge"), axis=axis)
            idx = np.arange(n)
            hi = np.take(c, idx + 2 * radius, axis=axis)
            lo_raw = idx - 1
            lo = np.take(c, np.clip(lo_raw, 0, None), axis=axis)
            shape = [1] * out.ndim
            shape[axis] = n
            lo = np.where((lo_raw >= 0).reshape(shape), lo, 0.0)
            out = (hi - lo) / (2 * radius + 1)
    return out


def delight(rgb: np.ndarray, size: int) -> np.ndarray:
    """Remove low-frequency shading: rgb / blurred_luma, renormalized.

    The reference has a black background (prepare_ref), so the luminance is
    blurred with a normalized masked blur: averaging only over object pixels.
    A plain blur would drag thin metal bars toward the black border's value,
    making the gain crush the object's albedo instead of flattening shading.
    """
    luma = rgb.mean(axis=2)
    # pixels here are scene-linear (Blender decodes PNG on load): the black
    # background is exactly 0, so a small linear threshold separates object
    mask = (luma > 0.01).astype(np.float64)
    if mask.sum() < 16:
        return rgb
    r = max(size // 16, 2)
    blurred = box_blur(luma * mask, r) / np.clip(box_blur(mask, r), 1e-6, None)
    inside = mask > 0.5
    gain = np.median(blurred[inside]) / np.clip(blurred, 1e-4, None)
    out = np.clip(rgb * gain[..., None], 0.0, 1.0)
    out[~inside] = rgb[~inside]
    # de-lighting flattens shading around the median, which brightens dark
    # objects; restore the object's mean brightness so albedo stays true
    mi, mo = rgb[inside].mean(), out[inside].mean()
    if mo > 1e-6:
        out = np.clip(out * (mi / mo), 0.0, 1.0)
        out[~inside] = rgb[~inside]
    return out


def face_colors_to_vertex_colors(face_col: np.ndarray, faces: np.ndarray,
                                 n_verts: int) -> np.ndarray:
    """Average per-face colors into per-vertex colors (mean of adjacent faces)."""
    k = faces.shape[1]
    flat_idx = faces.reshape(-1)
    acc = np.zeros((n_verts, 3), dtype=np.float64)
    for c in range(3):
        acc[:, c] = np.bincount(flat_idx, weights=np.repeat(face_col[:, c], k),
                                minlength=n_verts)
    cnt = np.bincount(flat_idx, minlength=n_verts).astype(np.float64)
    cnt[cnt == 0] = 1.0
    return (acc / cnt[:, None]).astype(np.float32)


def build_report(args, timings: dict, stats: dict) -> dict:
    return {
        "hp": args.hp, "lp": args.lp, "ref": args.ref, "res": args.res,
        "unwrap": args.unwrap, "delight": bool(args.delight),
        "margin": args.margin, "azimuth": args.azimuth,
        "seconds": {k: round(v, 2) for k, v in timings.items()},
        "total_seconds": round(sum(timings.values()), 2),
        "stats": stats,
    }


# ---------------------------------------------------------------------------
# Blender side
# ---------------------------------------------------------------------------

def unwrap_seams(obj, angle_deg=40.0, margin=0.003) -> None:
    """Mark seams at boundaries/non-manifolds/sharp bends, then unwrap."""
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.normal_update()
    cos_limit = math.cos(math.radians(angle_deg))
    for e in bm.edges:
        lf = e.link_faces
        if len(lf) != 2 or lf[0].normal.dot(lf[1].normal) < cos_limit:
            e.seam = True
    bm.to_mesh(obj.data)
    bm.free()
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.unwrap(method="ANGLE_BASED", margin=margin)
    bpy.ops.object.mode_set(mode="OBJECT")


def import_mesh(path: str, name: str):
    before = {o.name for o in bpy.data.objects if o.type == "MESH"}
    if path.lower().endswith(".obj"):
        bpy.ops.wm.obj_import(filepath=path)
    else:
        bpy.ops.import_scene.gltf(filepath=path)
    meshes = [o for o in bpy.data.objects
              if o.type == "MESH" and o.name not in before]
    if not meshes:
        raise RuntimeError(f"no mesh found in {path}")
    if len(meshes) > 1:
        bpy.ops.object.select_all(action="DESELECT")
        for o in meshes:
            o.select_set(True)
        bpy.context.view_layer.objects.active = meshes[0]
        bpy.ops.object.join()
        meshes = [bpy.context.object]
    obj = meshes[0]
    obj.name = name
    return obj


def main_blender(args: argparse.Namespace) -> int:
    import os
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    from mathutils.kdtree import KDTree
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    timings: dict[str, float] = {}

    t = time.perf_counter()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    hp = import_mesh(args.hp, "HP")
    bpy.context.view_layer.objects.active = hp
    hp.select_set(True)
    me = hp.data
    mw = hp.matrix_world
    verts = np.array([(mw @ v.co)[:] for v in me.vertices])
    faces = np.array([p.vertices[:] for p in me.polygons])
    center = (verts.min(0) + verts.max(0)) / 2
    max_dim = float((verts.max(0) - verts.min(0)).max())
    bvh = BVHTree.FromPolygons(verts.tolist(), faces.tolist())
    timings["import"] = time.perf_counter() - t

    t = time.perf_counter()
    ref_img = bpy.data.images.load(args.ref)
    ref_size = ref_img.size[0]
    ref = np.array(ref_img.pixels[:], dtype=np.float32).reshape(ref_size, ref_size, 4)[::-1, :, :3]
    # Blender 5.x returns raw sRGB-encoded bytes from .pixels; vertex colors and
    # bakes are scene-linear, so decode here to avoid double encoding on save
    ref = np.where(ref <= 0.04045, ref / 12.92, ((ref + 0.055) / 1.055) ** 2.4).astype(np.float32)
    if args.delight:
        ref = delight(ref, ref_size)
    ref_mirror = ref[:, ::-1, :]
    timings["ref"] = time.perf_counter() - t

    n_faces = len(faces)
    face_cov = np.zeros(n_faces, dtype=bool)
    face_col = np.zeros((n_faces, 3))

    t = time.perf_counter()

    def project_view(az_deg, image):
        az, el = math.radians(az_deg), math.radians(EL)
        c = np.array([math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)])
        fwd = -c
        right = np.cross(fwd, [0, 0, 1.0]); right /= np.linalg.norm(right)
        upv = np.cross(right, fwd)
        rel = verts - center
        xs, ys = rel @ right, rel @ upv
        s = FIT * ref_size / max(xs.max() - xs.min(), ys.max() - ys.min())
        cx, cy = (xs.max() + xs.min()) / 2, (ys.max() + ys.min()) / 2
        px = (xs - cx) * s + ref_size / 2
        py = ref_size / 2 - (ys - cy) * s
        er = image.sum(axis=2) > 0.03  # linear-space silhouette mask (bg is pure black)
        for _ in range(5):
            er = er & np.roll(er, 1, 0) & np.roll(er, -1, 0) & np.roll(er, 1, 1) & np.roll(er, -1, 1)
        vu = np.clip(px.astype(int), 0, ref_size - 1)
        vv = np.clip(py.astype(int), 0, ref_size - 1)
        vcol = image[vv, vu]
        vvalid = er[vv, vu]
        splat = np.zeros((ref_size, ref_size, 3))
        origin_base = center + c * 10.0
        covered = 0
        for fi in range(n_faces):
            a, b, d = faces[fi]
            n = np.cross(verts[b] - verts[a], verts[d] - verts[a])
            nl = np.linalg.norm(n)
            if nl < 1e-12:
                continue
            n /= nl
            facing = abs(float(np.dot(n, c)))
            if facing < 0.15:
                continue
            fc = verts[faces[fi]].mean(0)
            direction = Vector(fc - origin_base)
            dist = direction.length
            direction.normalize()
            hit = bvh.ray_cast(Vector(origin_base), direction, dist + 1e-3)
            if hit[0] is None or hit[2] != fi:
                continue
            u = int(np.clip(px[faces[fi]].mean(), 0, ref_size - 1))
            v = int(np.clip(py[faces[fi]].mean(), 0, ref_size - 1))
            if not er[v, u]:
                continue
            va, vb, vd = faces[fi]
            smooth = vvalid[va] and vvalid[vb] and vvalid[vd]
            new = ((vcol[va] + vcol[vb] + vcol[vd]) / 3 if smooth else image[v, u])
            face_col[fi] = (face_col[fi] + new) / 2 if face_cov[fi] else new
            face_cov[fi] = True
            covered += 1
            if abs(az_deg - args.azimuth) < 1e-6:
                splat[v, u] = new
        if abs(az_deg - args.azimuth) < 1e-6:
            dbg = bpy.data.images.new("Splat", ref_size, ref_size, alpha=False)
            dbg.pixels = np.concatenate([splat[::-1], np.ones((ref_size, ref_size, 1))],
                                        axis=2).astype(np.float32).ravel().tolist()
            dbg.filepath_raw = f"{args.out}_splat.png"
            dbg.file_format = "PNG"
            dbg.save()
        return covered

    cov1 = project_view(args.azimuth, ref)
    cov2 = project_view(180 - args.azimuth, ref_mirror)
    uncovered = int((~face_cov).sum())
    if uncovered:
        kd = KDTree(max(int(face_cov.sum()), 1))
        for fi in np.where(face_cov)[0]:
            kd.insert(Vector(verts[faces[fi]].mean(0)), int(fi))
        kd.balance()
        for fi in np.where(~face_cov)[0]:
            _, idx, _ = kd.find(Vector(verts[faces[fi]].mean(0)))
            face_col[fi] = face_col[idx]
            face_cov[fi] = True
    timings["project"] = time.perf_counter() - t
    stats = {"hp_faces": n_faces, "view1": cov1, "view2": cov2,
             "inherited": uncovered,
             "coverage": round(float(face_cov.mean()), 3)}

    t = time.perf_counter()
    vcol_arr = face_colors_to_vertex_colors(face_col, faces, len(verts))
    loop_verts = np.array([me.loops[i].vertex_index for i in range(len(me.loops))])
    loop_col = vcol_arr[loop_verts]
    attr = hp.data.color_attributes.new("proj", type='FLOAT_COLOR', domain='CORNER')
    attr.data.foreach_set("color", np.concatenate(
        [loop_col, np.ones((len(loop_col), 1))], axis=1).ravel())
    timings["vertex_colors"] = time.perf_counter() - t

    if args.lp is None:  # HP-only mode: material with vertex colors
        mat = bpy.data.materials.new("ProjectedVC")
        mat.use_nodes = True
        nt = mat.node_tree
        vc = nt.nodes.new("ShaderNodeVertexColor")
        vc.layer_name = "proj"
        nt.links.new(vc.outputs["Color"], nt.nodes["Principled BSDF"].inputs["Base Color"])
        me.materials.clear()
        me.materials.append(mat)
        bpy.ops.export_scene.gltf(filepath=f"{args.out}_textured.glb",
                                  export_format="GLB", use_selection=True)
        print("TEXTURE_RESULT " + json.dumps(build_report(args, timings, stats)))
        return 0

    # --- transfer to LP via EMIT bake ---
    t = time.perf_counter()
    lp = import_mesh(args.lp, "LP")
    if args.unwrap == "seams" and not lp.data.uv_layers:
        unwrap_seams(lp)
    elif args.unwrap == "smart" and not lp.data.uv_layers:
        bpy.ops.object.select_all(action="DESELECT")
        lp.select_set(True)
        bpy.context.view_layer.objects.active = lp
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.002)
        bpy.ops.object.mode_set(mode="OBJECT")
    if not lp.data.uv_layers:
        raise RuntimeError("LP has no UV layers; run remesh.py --unwrap or use --unwrap seams")
    lp.data.uv_layers.active = lp.data.uv_layers[0]
    try:
        lp.data.uv_layers.active_render = lp.data.uv_layers[0]
    except AttributeError:
        pass

    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 8
    bk = sc.render.bake
    bk.use_selected_to_active = True
    bk.cage_extrusion = args.cage_scale * max_dim
    bk.max_ray_distance = args.ray_scale * max_dim
    bk.margin = args.margin

    emit = bpy.data.materials.new("VCEmit")
    emit.use_nodes = True
    nt = emit.node_tree
    nt.nodes.clear()
    vc = nt.nodes.new("ShaderNodeVertexColor")
    vc.layer_name = "proj"
    em = nt.nodes.new("ShaderNodeEmission")
    outn = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(vc.outputs["Color"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], outn.inputs["Surface"])
    hp.data.materials.clear()
    hp.data.materials.append(emit)

    lmat = bpy.data.materials.new("BaseColorTarget")
    lmat.use_nodes = True
    lp.data.materials.clear()
    lp.data.materials.append(lmat)
    node = lmat.node_tree.nodes.new("ShaderNodeTexImage")
    img = bpy.data.images.new("baseColor", args.res, args.res, alpha=False)
    node.image = img
    node.select = True
    node.id_data.nodes.active = node

    bpy.ops.object.select_all(action="DESELECT")
    hp.select_set(True)
    lp.select_set(True)
    bpy.context.view_layer.objects.active = lp
    bpy.ops.object.bake(type='EMIT')
    img.filepath_raw = f"{args.out}_texture.png"
    img.file_format = "PNG"
    img.save()
    timings["transfer"] = time.perf_counter() - t

    # --- assemble material + export ---
    t = time.perf_counter()
    bsdf = lmat.node_tree.nodes["Principled BSDF"]
    lmat.node_tree.links.new(node.outputs["Color"], bsdf.inputs["Base Color"])
    if args.normal_map:
        nimg = bpy.data.images.load(args.normal_map)
        nimg.colorspace_settings.name = "Non-Color"
        nnode = lmat.node_tree.nodes.new("ShaderNodeTexImage"); nnode.image = nimg
        mapnode = lmat.node_tree.nodes.new("ShaderNodeNormalMap")
        lmat.node_tree.links.new(nnode.outputs["Color"], mapnode.inputs["Color"])
        lmat.node_tree.links.new(mapnode.outputs["Normal"], bsdf.inputs["Normal"])
    if args.orm_map:
        oimg = bpy.data.images.load(args.orm_map)
        oimg.colorspace_settings.name = "Non-Color"
        onode = lmat.node_tree.nodes.new("ShaderNodeTexImage"); onode.image = oimg
        sep = lmat.node_tree.nodes.new("ShaderNodeSeparateColor")
        lmat.node_tree.links.new(onode.outputs["Color"], sep.inputs["Color"])
        lmat.node_tree.links.new(sep.outputs["Green"], bsdf.inputs["Roughness"])
        lmat.node_tree.links.new(sep.outputs["Blue"], bsdf.inputs["Metallic"])
    bpy.ops.object.select_all(action="DESELECT")
    lp.select_set(True)
    bpy.context.view_layer.objects.active = lp
    bpy.ops.export_scene.gltf(filepath=f"{args.out}_textured.glb",
                              export_format="GLB", use_selection=True)
    timings["export"] = time.perf_counter() - t

    print("TEXTURE_RESULT " + json.dumps(build_report(args, timings, stats)))
    return 0


def main() -> int:
    args = parse_args()
    if bpy is None:
        raise SystemExit("run inside Blender: blender -b -P scripts/texture_project.py -- ...")
    return main_blender(args)


if __name__ == "__main__":
    raise SystemExit(main())
