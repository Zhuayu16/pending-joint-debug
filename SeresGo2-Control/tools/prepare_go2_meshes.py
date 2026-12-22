"""Convert URDF DAE scene geometry to Qt preview assets in link-local Z-up coordinates."""

import argparse
from pathlib import Path

import collada
import numpy as np

TRIANGLES = {"base": 2000, "hip": 330, "thigh": 420, "calf": 230, "foot": 100}
B2W_TRIANGLES = {"base_link": 16000, **{
    f"{leg}_{part}": budget
    for leg in ("FL", "FR", "RL", "RR")
    for part, budget in (("hip", 800), ("thigh", 1400), ("calf", 1000), ("foot", 1000))
}}
GO2W_TRIANGLES = {"base": 10000, "hip": 1400, "thigh": 2000,
                  "thigh_mirror": 2000, "calf": 2200, "calf_mirror": 2200,
                  "left_wheel": 1800, "right_wheel": 1800}


def simplify(vertices, faces, budget):
    import fast_simplification

    used, remapped = np.unique(faces.ravel(), return_inverse=True)
    points = np.ascontiguousarray(vertices[used], dtype=np.float64)
    triangles = np.ascontiguousarray(remapped.reshape(-1, 3), dtype=np.int32)
    if len(triangles) <= budget:
        return points, triangles
    return fast_simplification.simplify(points, triangles, target_count=budget)


def mesh_colors(part, positions, name):
    if part.material is not None:
        return np.tile(part.material.effect.diffuse[:3], (len(positions), 1))
    if name in ("left_wheel", "right_wheel"):
        # The official wheel DAE has no bound material. Apply a neutral hub
        # and dark rubber tread using its radial geometry.
        radius = np.linalg.norm(positions[:, (0, 2)], axis=1)
        return np.where(radius[:, None] > 0.061, (0.055, 0.055, 0.055), (0.40, 0.42, 0.44))
    return np.ones((len(positions), 3))


def full_detail(parts, unit, name):
    vertices, indices = [], []
    offset = 0
    for part in parts:
        corners = np.column_stack((part.vertex_index.ravel(), part.normal_index.ravel()))
        unique, mapping = np.unique(corners, axis=0, return_inverse=True)
        positions = part.vertex[unique[:, 0]] * unit
        normals = part.normal[unique[:, 1]]
        normals = normals / np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
        colors = mesh_colors(part, positions, name)
        vertices.append(np.column_stack((positions, normals, colors)))
        indices.append(mapping + offset)
        offset += len(unique)
    return np.vstack(vertices).astype(np.float32), np.concatenate(indices).astype(np.uint32)


def build(source, output, detailed=False):
    asset = {}
    budgets = GO2W_TRIANGLES if (source / "left_wheel.dae").is_file() else B2W_TRIANGLES if (source / "base_link.dae").is_file() else {
        **TRIANGLES, "thigh_mirror": TRIANGLES["thigh"], "calf_mirror": TRIANGLES["calf"]
    }
    for name, budget in budgets.items():
        stl = source / f"{name}.stl"
        if stl.is_file():
            import trimesh

            mesh = trimesh.load_mesh(stl)
            # The official Go2-W calf geometry is STL with a white URDF material.
            color = np.ones(3)
            if detailed:
                points = mesh.vertices[mesh.faces].reshape(-1, 3)
                normals = np.repeat(mesh.face_normals, 3, axis=0)
                asset[f"{name}_vertices"] = np.column_stack((points, normals, np.tile(color, (len(points), 1)))).astype(np.float32)
                asset[f"{name}_indices"] = np.arange(len(points), dtype=np.uint32)
            else:
                points, faces = simplify(mesh.vertices, mesh.faces, budget)
                asset[f"{name}_points"] = points.astype(np.float32)
                asset[f"{name}_faces"] = faces.astype(np.int32)
                asset[f"{name}_colors"] = np.tile(color, (len(faces), 1)).astype(np.float32)
            continue
        model = collada.Collada(str(source / f"{name}.dae"))
        if model.assetInfo.upaxis != collada.asset.UP_AXIS.Z_UP:
            raise ValueError(f"Expected a Z-up mesh: {name}")
        # Bound primitives include COLLADA nodes' rotations and scales.
        # Do not convert Z_UP to a different up axis: the URDF uses Z-up too.
        parts = [part for geom in model.scene.objects("geometry") for part in geom.primitives()]
        parts = [part.triangleset() if hasattr(part, "triangleset") else part for part in parts]
        if detailed:
            asset[f"{name}_vertices"], asset[f"{name}_indices"] = full_detail(parts, model.assetInfo.unitmeter, name)
            continue
        face_count = sum(len(part) for part in parts)
        offset = 0
        points, faces, materials = [], [], []
        for part in parts:
            quota = max(40, round(budget * len(part) / face_count))
            vertices, indices = simplify(part.vertex, part.vertex_index, quota)
            points.append(vertices * model.assetInfo.unitmeter)
            faces.append(indices + offset)
            materials.append(mesh_colors(part, vertices[indices].mean(axis=1) * model.assetInfo.unitmeter, name))
            offset += len(vertices)
        asset[f"{name}_points"] = np.vstack(points).astype(np.float32)
        asset[f"{name}_faces"] = np.vstack(faces).astype(np.int32)
        asset[f"{name}_colors"] = np.vstack(materials).astype(np.float32)
    output.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(output, **asset)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dae_directory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--full-detail", action="store_true", help="Keep original triangles and authored normals")
    args = parser.parse_args()
    build(args.dae_directory, args.output, args.full_detail)
