"""Text-first spatial linter: bounds, floating parts, BVH overlaps, mesh hygiene, budgets, and GLB export."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def _world_bbox(obj: bpy.types.Object) -> tuple[Vector, Vector]:
    pts = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return mn, mx


def _aabb_gap(a: tuple[Vector, Vector], b: tuple[Vector, Vector]) -> float:
    dx = max(0.0, max(a[0].x - b[1].x, b[0].x - a[1].x))
    dy = max(0.0, max(a[0].y - b[1].y, b[0].y - a[1].y))
    dz = max(0.0, max(a[0].z - b[1].z, b[0].z - a[1].z))
    return (dx * dx + dy * dy + dz * dz) ** 0.5


def _build_world_bvh(obj: bpy.types.Object, depsgraph: Any) -> tuple[BVHTree, int, dict[str, int]]:
    eval_obj = obj.evaluated_get(depsgraph)
    mesh = eval_obj.to_mesh()
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bm.transform(obj.matrix_world)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    tris = len(bm.faces)
    non_manifold = sum(1 for e in bm.edges if not e.is_manifold)
    has_uv = len(mesh.uv_layers) > 0
    bvh = BVHTree.FromBMesh(bm)
    bm.free()
    eval_obj.to_mesh_clear()
    return bvh, tris, {"non_manifold": non_manifold, "missing_uv": 0 if has_uv else 1}


def run_lint(req: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    depsgraph = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and not o.hide_render]
    attached = {tuple(sorted(pair)) for pair in manifest.get("attached_pairs", [])}

    bboxes: dict[str, tuple[Vector, Vector]] = {}
    bvhs: dict[str, BVHTree] = {}
    parts_info: list[dict[str, Any]] = []
    hygiene: list[str] = []
    total_tris = 0
    mats_used: set[str] = set()

    for obj in meshes:
        mn, mx = _world_bbox(obj)
        bboxes[obj.name] = (mn, mx)
        bvh, tris, hyg = _build_world_bvh(obj, depsgraph)
        bvhs[obj.name] = bvh
        total_tris += tris
        for m in obj.data.materials:
            if m:
                mats_used.add(m.name)
        sz = mx - mn
        parts_info.append({"name": obj.name, "size": [round(sz.x, 3), round(sz.y, 3), round(sz.z, 3)], "tris": tris})
        if hyg["non_manifold"] > 0:
            hygiene.append(f"{obj.name}:non_manifold={hyg['non_manifold']}")
        if hyg["missing_uv"]:
            hygiene.append(f"{obj.name}:missing_uv")
        if any(abs(s - 1.0) > 1e-3 for s in obj.scale):
            hygiene.append(f"{obj.name}:unapplied_scale")

    # Overall bounds
    if bboxes:
        gmin = Vector((min(v[0].x for v in bboxes.values()), min(v[0].y for v in bboxes.values()), min(v[0].z for v in bboxes.values())))
        gmax = Vector((max(v[1].x for v in bboxes.values()), max(v[1].y for v in bboxes.values()), max(v[1].z for v in bboxes.values())))
        overall = [round(gmax.x - gmin.x, 3), round(gmax.y - gmin.y, 3), round(gmax.z - gmin.z, 3)]
    else:
        overall = [0.0, 0.0, 0.0]

    # Floating parts (above ground z > 0.015 and not touching any other mesh within 0.015m)
    floating: list[str] = []
    eps = 0.015
    names = list(bboxes.keys())
    for n in names:
        mn, _ = bboxes[n]
        if mn.z <= eps:
            continue
        touches_other = any(_aabb_gap(bboxes[n], bboxes[m]) <= eps for m in names if m != n)
        if not touches_other:
            floating.append(n)

    # BVH exact interpenetration (exclude intentionally attached pairs)
    overlaps: list[dict[str, Any]] = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            if tuple(sorted((a, b))) in attached:
                continue
            if _aabb_gap(bboxes[a], bboxes[b]) > 0.0:
                continue
            hits = bvhs[a].overlap(bvhs[b])
            if len(hits) > 4:
                overlaps.append({"a": a, "b": b, "faces": len(hits)})

    # Budget check
    atype = req.get("asset_type", "prop")
    bcfg = req.get("budgets", {}).get("assets", {}).get(atype, {"max_tris": 4000, "max_draws": 2})
    est_draws = max(1, len(mats_used)) if meshes else 0
    budget_issues: list[str] = []
    if total_tris > bcfg.get("max_tris", 999999):
        budget_issues.append(f"tris {total_tris}>{bcfg['max_tris']}")
    if est_draws > bcfg.get("max_draws", 999):
        budget_issues.append(f"draws {est_draws}>{bcfg['max_draws']}")

    exported = ""
    if req.get("export_glb"):
        out_glb = Path(req["workspace"]) / req["export_glb"]
        out_glb.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.export_scene.gltf(filepath=str(out_glb), export_format="GLB", export_yup=True, export_apply=True)
        exported = req["export_glb"]

    return {
        "ok": True,
        "scene": req["scene"],
        "bounds_m": overall,
        "parts": parts_info,
        "floating": floating,
        "overlaps": overlaps[:20],
        "tris": total_tris,
        "mats": len(mats_used),
        "est_draws": est_draws,
        "hygiene": hygiene[:20],
        "budget_pass": len(budget_issues) == 0,
        "budget_issues": budget_issues,
        **({"exported": exported} if exported else {}),
    }
