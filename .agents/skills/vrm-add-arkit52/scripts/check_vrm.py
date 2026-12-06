#!/usr/bin/env python3
"""Inspect facial topology and verify ARKit expression bindings in a VRM."""
import argparse
from functools import lru_cache
from numbers import Real
from pathlib import Path
from struct import error as StructError

import numpy as np

from vrm_io import CHANNELS, accessor, expressions, read_glb


def require(condition, message):
    if not condition:
        raise ValueError(message)


def without(mapping, *keys):
    return {key: value for key, value in mapping.items() if key not in keys}


def in_range(index, values):
    return type(index) is int and 0 <= index < len(values)


def inspect(doc, data):
    version, entries = expressions(doc)
    present = [name for name in CHANNELS if name in entries]
    absent = [name for name in CHANNELS if name not in entries]
    print(f"VRM {version}: {len(doc['meshes'])} meshes, {len(entries)} expression groups")
    print(f"Exact ARKit names: {len(present)}/{len(CHANNELS)}")
    if absent:
        print("Missing: " + ", ".join(absent))
    if present:
        print("Present: " + ", ".join(present))
        try:
            validate_channels(doc, data, names=present)
            print("Present ARKit bindings deform referenced vertices.")
        except ValueError as error:
            print(error)
    others = [name for name in entries if name not in CHANNELS]
    if others:
        print("Other expression groups: " + ", ".join(others))

    nodes = doc["nodes"]
    if version == "0.x":
        humanoid = doc["extensions"]["VRM"].get("humanoid", {}).get("humanBones", [])
        bones = {record["bone"]: record for record in humanoid}
    else:
        bones = doc["extensions"]["VRMC_vrm"].get("humanoid", {}).get("humanBones", {})
    for name in ("head", "leftEye", "rightEye", "jaw"):
        index = bones.get(name, {}).get("node")
        if in_range(index, nodes):
            print(f"Bone {name}: node {index} ({nodes[index].get('name', 'unnamed')})")

    for mesh_index, mesh in enumerate(doc["meshes"]):
        owners = [i for i, node in enumerate(nodes) if node.get("mesh") == mesh_index]
        print(f"Mesh {mesh_index} ({mesh.get('name', 'unnamed')}), nodes {owners}")
        mesh_names = mesh.get("extras", {}).get("targetNames", [])
        if mesh_names:
            print("  Mesh target names: " + ", ".join(map(str, mesh_names)))
        for primitive_index, primitive in enumerate(mesh["primitives"]):
            position = primitive.get("attributes", {}).get("POSITION")
            count = doc["accessors"][position]["count"] if in_range(position, doc["accessors"]) else "?"
            morph_count = len(primitive.get("targets", []))
            material = primitive.get("material")
            materials = doc.get("materials", [])
            material_name = materials[material].get("name", material) if in_range(material, materials) else "default"
            print(
                f"  Primitive {primitive_index}: POSITION accessor {position}, "
                f"{count} vertices, {morph_count} targets, material {material_name}"
            )
            if not mesh_names:
                names = primitive.get("extras", {}).get("targetNames", [])
                if names:
                    print("    Primitive target names: " + ", ".join(map(str, names)))


def validate_channels(doc, data, *, names=CHANNELS):
    """Return the VRM version and bound mesh count, or raise ValueError."""
    version, entries = expressions(doc)
    meshes, nodes, accessors = (doc[key] for key in ("meshes", "nodes", "accessors"))
    referenced = {node.get("mesh") for node in nodes}
    absent = [name for name in names if name not in entries]
    require(not absent, "Missing exact ARKit names: " + ", ".join(absent))

    @lru_cache(maxsize=12)
    def base_positions(position_index):
        require(in_range(position_index, accessors), "invalid base POSITION accessor")
        positions = accessor(doc, data, position_index)
        require(positions.ndim == 2 and positions.shape[1] == 3
                and np.isfinite(positions).all(), "invalid base POSITION values")
        return positions

    @lru_cache(maxsize=24)
    def used_vertices(indices_index, vertex_count):
        if indices_index is None:
            return slice(None)
        require(in_range(indices_index, accessors), "invalid primitive index accessor")
        indices = accessor(doc, data, indices_index)
        require(indices.ndim == 2 and indices.shape[1] == 1 and indices.dtype.kind == "u",
                "primitive indices must be unsigned scalars")
        used = np.unique(indices[:, 0])
        require(not len(used) or used[-1] < vertex_count, "primitive index is out of bounds")
        return used

    @lru_cache(maxsize=16)
    def morph_positions(delta_index):
        require(in_range(delta_index, accessors), "invalid morph POSITION accessor")
        meta = accessors[delta_index]
        require(meta.get("type") == "VEC3" and meta.get("componentType") == 5126,
                "morph POSITION must be a float VEC3")
        delta = accessor(doc, data, delta_index)
        require(np.isfinite(delta).all(), "non-finite morph POSITION values")
        return delta

    failures = []
    meshes_used = set()
    for name in names:
        group = entries[name]
        try:
            require(not group["preset"], "ARKit channel must be a custom expression")
            require(not group["binary"], "binary expression cannot interpolate")
            require(group["binds"], "no morph target bindings")
            bindings = {}
            for bind in group["binds"]:
                mesh_index, node_index, target_index, weight = (
                    bind["mesh"], bind["node"], bind["index"], bind["weight"]
                )
                require(in_range(mesh_index, meshes) and mesh_index in referenced, "invalid or unused mesh binding")
                if version == "1.0":
                    require(in_range(node_index, nodes) and nodes[node_index].get("mesh") == mesh_index,
                            "invalid node binding")
                require(isinstance(weight, Real) and not isinstance(weight, bool) and 0 < weight <= 1,
                        "binding weight must be positive and no greater than 1")
                bindings.setdefault((mesh_index, node_index), []).append((target_index, weight))

            has_movement = False
            for (mesh_index, _), morphs in bindings.items():
                primitives = meshes[mesh_index]["primitives"]
                require(primitives, "binding mesh has no primitives")
                for primitive in primitives:
                    require("KHR_draco_mesh_compression" not in primitive.get("extensions", {}),
                            "Draco-compressed bound primitive; verify the decoded mesh in Blender")
                    base = base_positions(primitive["attributes"].get("POSITION"))
                    used = used_vertices(primitive.get("indices"), len(base))
                    original = base[used]
                    combined = np.zeros(original.shape, dtype=np.float32)
                    targets = primitive.get("targets", [])
                    for target_index, weight in morphs:
                        require(in_range(target_index, targets),
                                f"target {target_index} is missing from a primitive of mesh {mesh_index}")
                        delta_index = targets[target_index].get("POSITION")
                        if delta_index is None:
                            continue
                        delta = morph_positions(delta_index)
                        require(delta.shape == base.shape, "morph and base POSITION values have different dimensions")
                        with np.errstate(over="ignore", invalid="ignore"):
                            combined += delta[used] * np.float32(weight)
                    with np.errstate(over="ignore", invalid="ignore"):
                        applied = original + combined
                    require(np.isfinite(applied).all(), "applied morph positions are non-finite")
                    has_movement |= bool(np.any(applied != original))
                meshes_used.add(mesh_index)
            require(has_movement, "binding produces no positional movement on referenced vertices")
        except (IndexError, KeyError, TypeError, ValueError) as error:
            failures.append(f"{name}: {error}")

    require(not failures, "Invalid ARKit expressions:\n  " + "\n  ".join(failures))
    return version, len(meshes_used)


def compare_names(before, after, where):
    before, after = before.get("extras", {}), after.get("extras", {})
    require(without(before, "targetNames") == without(after, "targetNames"), f"{where} extras changed")
    names = before.get("targetNames", [])
    require(after.get("targetNames", [])[:len(names)] == names, f"{where} original target names changed")


def compare_weights(before, after, where):
    old_weights = before.get("weights", [])
    new_weights = after.get("weights", [])
    require(new_weights[:len(old_weights)] == old_weights and all(value == 0 for value in new_weights[len(old_weights):]),
            f"{where} original default weights changed")


def verify_preservation(before, original_data, after, new_data):
    old_version, _ = expressions(before)
    new_version, _ = expressions(after)
    require(old_version == new_version, "VRM version changed")
    require(without(before, "buffers", "accessors", "bufferViews", "extensions", "meshes", "nodes")
            == without(after, "buffers", "accessors", "bufferViews", "extensions", "meshes", "nodes"),
            "non-morph top-level JSON changed")

    for name in ("accessors", "bufferViews"):
        prefix = before.get(name, [])
        require(after.get(name, [])[:len(prefix)] == prefix, f"original {name} changed")
    old_buffers, new_buffers = before["buffers"], after["buffers"]
    require(len(old_buffers) == len(new_buffers) == 1, "--source requires one embedded glTF buffer")
    old_size, new_size = old_buffers[0]["byteLength"], new_buffers[0]["byteLength"]
    require(0 <= old_size <= len(original_data) and old_size <= new_size <= len(new_data),
            "declared binary buffer length changed unexpectedly")
    require(without(old_buffers[0], "byteLength") == without(new_buffers[0], "byteLength"),
            "buffer metadata changed")
    require(original_data[:old_size] == new_data[:old_size], "original binary payload changed")

    for kind in ("meshes", "nodes"):
        require(len(before[kind]) == len(after[kind]), f"{kind} count changed")
    for index, (old, new) in enumerate(zip(before["nodes"], after["nodes"])):
        require(without(old, "weights") == without(new, "weights"), f"node {index} changed")
        compare_weights(old, new, f"node {index}")
    for index, (old, new) in enumerate(zip(before["meshes"], after["meshes"])):
        where = f"mesh {index}"
        require(without(old, "primitives", "weights", "extras") == without(new, "primitives", "weights", "extras"),
                f"{where} changed")
        compare_names(old, new, where)
        compare_weights(old, new, where)
        require(len(old["primitives"]) == len(new["primitives"]), f"{where} primitive count changed")
        for primitive_index, (original, updated) in enumerate(zip(old["primitives"], new["primitives"])):
            where = f"mesh {index} primitive {primitive_index}"
            require(without(original, "targets", "extras") == without(updated, "targets", "extras"),
                    f"{where} changed")
            compare_names(original, updated, where)
            targets = original.get("targets", [])
            require(updated.get("targets", [])[:len(targets)] == targets, f"{where} original targets changed")

    key = "VRM" if old_version == "0.x" else "VRMC_vrm"
    old_extensions, new_extensions = before["extensions"], after["extensions"]
    require(without(old_extensions, key) == without(new_extensions, key), "unrelated glTF extensions changed")
    original, updated = old_extensions[key], new_extensions[key]

    if old_version == "0.x":
        field = "blendShapeMaster"
        old_master, new_master = original.get(field, {}), updated.get(field, {})
        require(without(old_master, "blendShapeGroups") == without(new_master, "blendShapeGroups"),
                "original VRM blendShapeMaster metadata changed")
        groups = old_master.get("blendShapeGroups", [])
        require(new_master.get("blendShapeGroups", [])[:len(groups)] == groups, "original VRM expression groups changed")
    else:
        field = "expressions"
        old_expr, new_expr = original.get(field, {}), updated.get(field, {})
        require(without(old_expr, "custom") == without(new_expr, "custom"), "original VRM expression presets changed")
        require(all(new_expr.get("custom", {}).get(name) == raw for name, raw in old_expr.get("custom", {}).items()),
                "original VRM custom expressions changed")
    require(without(original, field) == without(updated, field), "unrelated VRM rig, metadata, or extensions changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("inspect", help="List expression groups, meshes, and vertex domains").add_argument("input", type=Path)
    verify = commands.add_parser("verify", help="Verify 52 continuous, deforming ARKit expressions")
    verify.add_argument("input", type=Path)
    verify.add_argument("--source", type=Path, help="Compare against source after an append-only write")
    args = parser.parse_args()
    try:
        doc, data = read_glb(args.input)
        if args.command == "inspect":
            inspect(doc, data)
        else:
            version, meshes_used = validate_channels(doc, data)
            print(f"VRM {version}: {len(CHANNELS)} continuously weighted ARKit expressions deform "
                  f"referenced vertices on {meshes_used} mesh(es).")
            if args.source:
                original, original_data = read_glb(args.source)
                verify_preservation(original, original_data, doc, data)
                print("Original binary payload, geometry, rig, materials, and expression groups are preserved.")
    except (OSError, IndexError, KeyError, TypeError, ValueError, StructError) as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
