#!/usr/bin/env python3
"""Bake game-ready texture maps from a high-poly mesh onto a low-poly one.

Selected-to-active Cycles bake (Blender headless): Normal, AO, Curvature
(pointiness via emission on the source) and an assembled ORM map. Maps are
written as PNGs next to ``--out``; a machine-readable summary is printed as
``BAKE_RESULT {json}``.

Timing budget (M1, Cycles CPU, measured 2026-12-02, see docs/bake-timing.md):
1024^2 full set ~4 s, 2048^2 with AO 64 samples ~40 s. AO denoising is NOT
applied by Cycles during baking; ``--denoise`` runs OpenImageDenoise over the
baked AO through the compositor instead.

Usage (inside Blender):
    blender -b -P scripts/bake_maps.py -- hp.glb lp.glb out_dir
    blender -b -P scripts/bake_maps.py -- hp.glb lp.glb out_dir \
        --res 2048 --ao-samples 64 --denoise
    blender -b -P scripts/bake_maps.py -- hp.glb lp.glb out_dir \
        --maps normal,ao --cage-scale 0.08 --ray-scale 0.3
"""

from __future__ import annotations

import argparse
import json
import math
import resource
import sys
import time

import numpy as np

try:  # imported outside Blender only by unit tests of the pure helpers
    import bpy
except ImportError:  # pragma: no cover - exercised in CI without Blender
    bpy = None

MAP_CHOICES = ("normal", "ao", "curvature", "orm")


def parse_args(raw: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Bake Normal/AO/Curvature/ORM maps HP->LP")
    p.add_argument("hp", help="high-poly source GLB/OBJ (e.g. raw 40k Hunyuan3D mesh)")
    p.add_argument("lp", help="low-poly target GLB/OBJ (must have UVs)")
    p.add_argument("out", help="output directory for the PNG maps")
    p.add_argument("--res", type=int, default=1024, help="map resolution (default 1024)")
    p.add_argument("--maps", default="normal,ao,curvature,orm",
                   help=f"comma-separated subset of {','.join(MAP_CHOICES)}")
    p.add_argument("--ao-samples", type=int, default=32)
    p.add_argument("--curvature-samples", type=int, default=16)
    p.add_argument("--cage-scale", type=float, default=0.05,
                   help="cage extrusion as a fraction of the HP bounding-box size")
    p.add_argument("--ray-scale", type=float, default=0.2,
                   help="max ray distance as a fraction of the HP bounding-box size")
    p.add_argument("--margin", type=int, default=16, help="bake margin in pixels")
    p.add_argument("--denoise", action="store_true",
                   help="post-denoise the AO map with OpenImageDenoise (compositor)")
    p.add_argument("--roughness", type=float, default=0.6, help="ORM green channel constant")
    p.add_argument("--metalness", type=float, default=0.0, help="ORM blue channel constant")
    p.add_argument("--device", choices=("cpu", "gpu"), default="cpu")
    args = p.parse_args(sys.argv[sys.argv.index("--") + 1:] if raw is None else raw)
    names = [m.strip() for m in args.maps.split(",") if m.strip()]
    bad = [m for m in names if m not in MAP_CHOICES]
    if bad:
        p.error(f"unknown map(s): {','.join(bad)}; choose from {','.join(MAP_CHOICES)}")
    if "orm" in names and "ao" not in names:
        names.insert(names.index("orm"), "ao")  # ORM needs the AO channel
        args.maps = ",".join(names)
    args.map_list = names
    return args


def cage_ray_values(cage_scale: float, ray_scale: float, max_dim: float) -> tuple[float, float]:
    """Ray-volume settings scaled to the mesh size (scene units are arbitrary)."""
    if max_dim <= 0:
        raise ValueError(f"degenerate bounding box: {max_dim}")
    cage = cage_scale * max_dim
    ray = max(ray_scale * max_dim, cage + 1e-6)  # rays must reach beyond the cage
    return cage, ray


def pack_orm(ao: np.ndarray, roughness: float, metalness: float) -> np.ndarray:
    """Assemble an ORM image: R=ambient occlusion, G=roughness, B=metalness.

    ``ao`` is a float array of shape (H, W) or (H, W, >=1) in 0..1.
    Returns (H, W, 3) float32.
    """
    if ao.ndim == 3:
        ao = ao[..., 0]
    if ao.ndim != 2:
        raise ValueError(f"ao must be 2D or 3D, got shape {ao.shape}")
    if not (0.0 <= roughness <= 1.0 and 0.0 <= metalness <= 1.0):
        raise ValueError("roughness/metalness must be within 0..1")
    orm = np.empty(ao.shape + (3,), dtype=np.float32)
    orm[..., 0] = ao
    orm[..., 1] = roughness
    orm[..., 2] = metalness
    return orm


def build_report(args: argparse.Namespace, written: dict[str, str],
                 timings: dict[str, float]) -> dict:
    return {
        "hp": args.hp,
        "lp": args.lp,
        "res": args.res,
        "maps": sorted(written),
        "files": written,
        "seconds": {k: round(v, 2) for k, v in timings.items()},
        "total_seconds": round(sum(timings.values()), 2),
        "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 1),
        "denoise": bool(args.denoise) and "ao" in args.map_list,
    }


# --------------------------------------------------------------------------
# Blender-side helpers (require bpy)
# --------------------------------------------------------------------------

def hp_max_dim(obj) -> float:
    from mathutils import Vector
    corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    return max(max(v[i] for v in corners) - min(v[i] for v in corners) for i in range(3))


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


def setup_cycles(args: argparse.Namespace, cage: float, ray: float) -> None:
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "GPU" if args.device == "gpu" else "CPU"
    if args.device == "gpu":
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for ctype in ("METAL", "OPTIX", "CUDA"):
            try:
                prefs.compute_device_type = ctype
            except TypeError:
                continue
            prefs.get_devices()
            if any(d.type == ctype for d in prefs.devices):
                for d in prefs.devices:
                    d.use = True
                break
        else:
            sc.cycles.device = "CPU"
    bk = sc.render.bake
    bk.use_selected_to_active = True
    bk.cage_extrusion = cage
    bk.max_ray_distance = ray
    bk.margin = args.margin
    bk.use_pass_direct = False
    bk.use_pass_indirect = False


def make_target(lp, res: int):
    """Create a material with one image node used as the bake target."""
    mat = bpy.data.materials.new("BakeTarget")
    mat.use_nodes = True
    lp.data.materials.clear()
    lp.data.materials.append(mat)
    node = mat.node_tree.nodes.new("ShaderNodeTexImage")
    bpy.ops.object.select_all(action="DESELECT")
    return mat, node


def bake_map(node, name: str, bake_type: str, samples: int, res: int,
             out_dir: str, noncolor: bool = True):
    img = bpy.data.images.new(name, res, res, alpha=False, float_buffer=False)
    if noncolor:
        img.colorspace_settings.name = "Non-Color"
    node.image = img
    node.select = True
    node.id_data.nodes.active = node
    bpy.context.scene.cycles.samples = samples
    bpy.ops.object.bake(type=bake_type)
    img.filepath_raw = f"{out_dir}/{name}_{res}.png"
    img.file_format = "PNG"
    img.save()
    return img


def pointiness_emission():
    """Material for the HP source so EMIT bake produces a curvature map."""
    mat = bpy.data.materials.new("PointinessEmit")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    emit = nt.nodes.new("ShaderNodeEmission")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(geo.outputs["Pointiness"], emit.inputs["Color"])
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return mat


def denoise_ao(ao_img, res: int, out_dir: str) -> str:
    """OpenImageDenoise over the baked AO via the compositor.

    Cycles ignores use_denoising for bakes (verified 2026-12-02: identical
    output with and without), so denoising is a separate compositor render
    of the AO image through a Denoise node (~1.6 s at 1024^2 on M1 CPU).
    """
    sc = bpy.context.scene
    path = f"{out_dir}/ao_{res}_denoised.png"
    if not hasattr(bpy.types, "CompositorNodeDenoise"):
        print("[bake_maps] compositor Denoise node unavailable; keeping raw AO")
        return None
    if hasattr(sc, "compositing_node_group"):  # Blender >= 4.5 scene node groups
        ng = bpy.data.node_groups.new("hy3d_ao_denoise", "CompositorNodeTree")
        ng.interface.new_socket(name="Image", in_out='OUTPUT', socket_type='NodeSocketColor')
        tex = ng.nodes.new("CompositorNodeImage")
        tex.image = ao_img
        den = ng.nodes.new("CompositorNodeDenoise")
        gout = ng.nodes.new("NodeGroupOutput")
        ng.links.new(tex.outputs["Image"], den.inputs["Image"])
        ng.links.new(den.outputs["Image"], gout.inputs["Image"])
        prev_group = sc.compositing_node_group
        sc.compositing_node_group = ng
    elif hasattr(sc, "node_tree"):  # Blender 4.x legacy compositor
        ng = None
        prev_group = sc.node_tree
        sc.use_nodes = True
        tree = sc.node_tree
        tree.nodes.clear()
        tex = tree.nodes.new("CompositorNodeImage"); tex.image = ao_img
        den = tree.nodes.new("CompositorNodeDenoise")
        comp = tree.nodes.new("CompositorNodeComposite")
        tree.links.new(tex.outputs["Image"], den.inputs["Image"])
        tree.links.new(den.outputs["Image"], comp.inputs["Image"])
    else:
        print("[bake_maps] no known compositor API; keeping raw AO")
        return None
    sc.render.resolution_x = res
    sc.render.resolution_y = res
    sc.render.resolution_percentage = 100
    sc.cycles.samples = 1
    bpy.ops.render.render()
    result = bpy.data.images.get("Render Result")
    result.filepath_raw = path
    result.file_format = "PNG"
    result.save()
    if hasattr(sc, "compositing_node_group"):
        sc.compositing_node_group = prev_group
        if ng is not None:
            bpy.data.node_groups.remove(ng)
    return path


def main_blender(args: argparse.Namespace) -> int:
    import os
    os.makedirs(args.out, exist_ok=True)
    timings: dict[str, float] = {}
    written: dict[str, str] = {}

    t = time.perf_counter()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    hp = import_mesh(args.hp, "HP")
    lp = import_mesh(args.lp, "LP")
    if not lp.data.uv_layers:
        raise RuntimeError(f"{lp.name} has no UV layers; run remesh.py --unwrap first")
    lp.data.uv_layers.active = lp.data.uv_layers[0]
    try:
        lp.data.uv_layers.active_render = lp.data.uv_layers[0]
    except AttributeError:  # Blender < 4.x
        pass
    max_dim = hp_max_dim(hp)
    cage, ray = cage_ray_values(args.cage_scale, args.ray_scale, max_dim)
    setup_cycles(args, cage, ray)
    mat, node = make_target(lp, args.res)
    bpy.ops.object.select_all(action="DESELECT")
    hp.select_set(True)
    lp.select_set(True)
    bpy.context.view_layer.objects.active = lp
    timings["setup"] = time.perf_counter() - t

    maps = args.map_list
    if "normal" in maps:
        t = time.perf_counter()
        img = bake_map(node, "normal", "NORMAL", 1, args.res, args.out)
        written["normal"] = img.filepath_raw
        timings["normal"] = time.perf_counter() - t

    ao_img = None
    if "ao" in maps:
        t = time.perf_counter()
        ao_img = bake_map(node, "ao", "AO", args.ao_samples, args.res, args.out)
        written["ao"] = ao_img.filepath_raw
        if args.denoise:
            den_path = denoise_ao(ao_img, args.res, args.out)
            if den_path:
                written["ao_denoised"] = den_path
                ao_img = bpy.data.images.load(den_path)
        timings["ao"] = time.perf_counter() - t

    if "curvature" in maps:
        t = time.perf_counter()
        hp.data.materials.clear()
        hp.data.materials.append(pointiness_emission())
        img = bake_map(node, "curvature", "EMIT", args.curvature_samples,
                       args.res, args.out)
        written["curvature"] = img.filepath_raw
        timings["curvature"] = time.perf_counter() - t

    if "orm" in maps:
        t = time.perf_counter()
        if ao_img is None:
            ao_img = bpy.data.images.load(written["ao"])
        px = np.array(ao_img.pixels[:], dtype=np.float32).reshape(args.res, args.res, 4)
        orm = pack_orm(px[..., :3], args.roughness, args.metalness)
        out_img = bpy.data.images.new("orm", args.res, args.res, alpha=False)
        out_img.colorspace_settings.name = "Non-Color"
        rgba = np.concatenate([orm, np.ones((args.res, args.res, 1), np.float32)], axis=2)
        out_img.pixels = rgba.ravel().tolist()
        out_img.filepath_raw = f"{args.out}/orm_{args.res}.png"
        out_img.file_format = "PNG"
        out_img.save()
        written["orm"] = out_img.filepath_raw
        timings["orm"] = time.perf_counter() - t

    report = build_report(args, written, timings)
    print("BAKE_RESULT " + json.dumps(report))
    return 0


def main() -> int:
    args = parse_args()
    if bpy is None:
        raise SystemExit("run inside Blender: blender -b -P scripts/bake_maps.py -- ...")
    return main_blender(args)


if __name__ == "__main__":
    raise SystemExit(main())
