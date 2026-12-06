"""Extract source mesh arrays and append authored ARKit morphs without re-exporting the rig."""
import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import re
import struct
import tempfile

import numpy as np

from vrm_io import CHANNELS, accessor, expressions, read_glb


DELTA_KEY = re.compile(r"m(\d+)_p(\d+)__(\w+?)(?:__(NORMAL))?$")


def target_names(mesh):
    primitives = mesh["primitives"]
    count = len(primitives[0].get("targets", []))
    known = mesh.get("extras", {}).get("targetNames")
    if known is None:
        known = next((prim.get("extras", {}).get("targetNames") for prim in primitives
                      if "targetNames" in prim.get("extras", {})), None)
    if known is not None and len(known) != count:
        raise ValueError("Source targetNames length does not match the morph target count.")
    return list(known) if known is not None else [f"Target_{index}" for index in range(count)]


def pack_view(doc, blob, array):
    blob.extend(b"\0" * (-len(blob) % 4))
    offset = len(blob)
    blob.extend(array.tobytes())
    view = {"buffer": 0, "byteOffset": offset, "byteLength": len(blob) - offset}
    doc.setdefault("bufferViews", []).append(view)
    return len(doc["bufferViews"]) - 1


def pack_delta(doc, blob, array, is_position):
    count = len(array)
    info = {"componentType": 5126, "count": count, "type": "VEC3"}
    if is_position:
        info["min"] = array.min(axis=0).tolist()
        info["max"] = array.max(axis=0).tolist()
    indices = np.flatnonzero(np.any(array, axis=1))
    if len(indices):
        small = indices[-1] <= 65535
        index_view = pack_view(doc, blob, indices.astype("<u2" if small else "<u4"))
        values_view = pack_view(doc, blob, array[indices])
        info["sparse"] = {
            "count": len(indices),
            "indices": {"bufferView": index_view, "componentType": 5123 if small else 5125},
            "values": {"bufferView": values_view},
        }
    doc["accessors"].append(info)
    return len(doc["accessors"]) - 1


def extract(doc, data, output, meshes, include_targets):
    output = Path(output)
    result = {}
    for mesh_index in meshes:
        if not 0 <= mesh_index < len(doc["meshes"]):
            raise ValueError(f"Mesh index {mesh_index} is out of range.")
        mesh = doc["meshes"][mesh_index]
        for prim_index, prim in enumerate(mesh["primitives"]):
            if "KHR_draco_mesh_compression" in prim.get("extensions", {}):
                raise ValueError("Use Blender to author this Draco-compressed mesh.")
            prefix = f"m{mesh_index}_p{prim_index}__"
            for attribute, index in prim["attributes"].items():
                result[prefix + attribute] = accessor(doc, data, index)
            if "indices" in prim:
                result[prefix + "INDICES"] = accessor(doc, data, prim["indices"])[:, 0]
            if include_targets:
                for target_index, target in enumerate(prim.get("targets", [])):
                    for attribute, index in target.items():
                        result[f"{prefix}target{target_index}__{attribute}"] = accessor(doc, data, index)
    if output.suffix.lower() != ".npz":
        raise ValueError("Geometry output should end in .npz.")
    with output.open("xb") as stream:
        np.savez_compressed(stream, **result)
    print(f"Saved {len(result)} arrays to {output}")


def delta_arrays(doc, filename):
    if filename is None:
        return {}
    result = defaultdict(dict)
    with np.load(filename, allow_pickle=False) as arrays:
        for key in arrays.files:
            match = DELTA_KEY.fullmatch(key)
            if not match or match[3] not in CHANNELS:
                raise ValueError(f"Unrecognized array key {key!r}.")
            mesh_index, prim_index = int(match[1]), int(match[2])
            try:
                prim = doc["meshes"][mesh_index]["primitives"][prim_index]
                count = doc["accessors"][prim["attributes"]["POSITION"]]["count"]
            except (IndexError, KeyError) as exc:
                raise ValueError(f"{key} references an invalid mesh or primitive.") from exc
            array = arrays[key]
            if array.dtype.kind != "f" or array.shape != (count, 3):
                raise ValueError(f"{key} must be a float array with shape ({count}, 3).")
            with np.errstate(over="ignore", invalid="ignore"):
                delta = np.asarray(array, dtype="<f4")
            if not np.isfinite(delta).all():
                raise ValueError(f"{key} has nonfinite float32 components.")
            attribute = match[4] or "POSITION"
            if attribute == "NORMAL" and "NORMAL" not in prim["attributes"]:
                raise ValueError(f"{key} requires source vertex normals.")
            coords = (mesh_index, prim_index, attribute)
            if coords in result[match[3]]:
                raise ValueError(f"Duplicate primitive array for {key}.")
            result[match[3]][coords] = delta
    for name, values in result.items():
        for mesh_index, prim_index, attribute in values:
            if attribute == "NORMAL" and (mesh_index, prim_index, "POSITION") not in values:
                raise ValueError(f"{name}: normal deltas require a position array on the same primitive.")
    return result


def append_target(doc, blob, mesh_index, name, arrays, normal_primitives, zero_accessors):
    mesh = doc["meshes"][mesh_index]
    names = target_names(mesh)
    index = len(names)
    if name in names:
        raise ValueError(f"Mesh {mesh_index} already has a target named {name}. Reuse its index "
                         "or revise that target with the VRM editor.")
    for prim_index, prim in enumerate(mesh["primitives"]):
        if "KHR_draco_mesh_compression" in prim.get("extensions", {}):
            raise ValueError("Use Blender to author the Draco-compressed face mesh.")
        targets = prim.setdefault("targets", [])
        if len(targets) != index:
            raise ValueError(f"Mesh {mesh_index} primitives have different target counts.")
        pos_index = prim["attributes"]["POSITION"]
        size = doc["accessors"][pos_index]["count"]
        attributes = ["POSITION"]
        if (mesh_index, prim_index) in normal_primitives:
            attributes.append("NORMAL")
        new_target = {}
        for attribute in attributes:
            delta = arrays.get((mesh_index, prim_index, attribute))
            is_position = attribute == "POSITION"
            if delta is not None and np.any(delta):
                new_target[attribute] = pack_delta(doc, blob, delta, is_position)
            else:
                zero_key = (size, attribute)
                if zero_key not in zero_accessors:
                    zero = np.zeros((size, 3), "<f4")
                    zero_accessors[zero_key] = pack_delta(doc, blob, zero, is_position)
                new_target[attribute] = zero_accessors[zero_key]
        targets.append(new_target)
        if "targetNames" in prim.get("extras", {}):
            prim_names = prim["extras"]["targetNames"]
            if len(prim_names) != index:
                raise ValueError(f"Mesh {mesh_index} primitive {prim_index} has inconsistent targetNames.")
            prim_names.append(name)

    mesh.setdefault("extras", {})["targetNames"] = names + [name]
    for owner in [mesh, *(n for n in doc.get("nodes", []) if n.get("mesh") == mesh_index)]:
        if "weights" in owner:
            if len(owner["weights"]) != index:
                raise ValueError(f"Mesh {mesh_index} has invalid default morph weights.")
            owner["weights"].append(0)
    # Animated morph weights are packed per target. Changing the count would
    # require rewriting the corresponding animation sampler as well.
    for animation in doc.get("animations", []):
        for channel in animation.get("channels", []):
            target = channel.get("target", {})
            if target.get("path") == "weights" and doc["nodes"][target["node"]].get("mesh") == mesh_index:
                raise ValueError(f"Mesh {mesh_index} has animated morph weights. Use an animation-aware export.")
    return index


def append_expression(doc, version, name, binds):
    if not isinstance(binds, list) or not binds:
        raise ValueError(f"{name}: expected at least one binding.")
    native = []
    for bind in binds:
        mesh, index = bind["mesh"], bind["index"]
        weight = bind.get("weight", 1)
        if (type(mesh) is not int or not 0 <= mesh < len(doc["meshes"])
                or type(index) is not int or index < 0 or type(weight) not in (int, float)
                or not 0 < weight <= 1):
            raise ValueError(f"{name}: invalid mesh, target index or bind weight.")
        if any(index >= len(p.get("targets", [])) for p in doc["meshes"][mesh]["primitives"]):
            raise ValueError(f"{name}: target index {index} is absent from mesh {mesh}.")
        if version == "0.x":
            native.append({"mesh": mesh, "index": index, "weight": weight * 100})
        else:
            nodes = [i for i, node in enumerate(doc.get("nodes", [])) if node.get("mesh") == mesh]
            if "node" in bind:
                nodes = [bind["node"]] if bind["node"] in nodes else []
            if not nodes:
                raise ValueError(f"{name}: no node instances found for mesh {mesh}.")
            native.extend({"node": node, "index": index, "weight": weight} for node in nodes)
    if version == "0.x":
        master = doc["extensions"]["VRM"].setdefault("blendShapeMaster", {})
        master.setdefault("blendShapeGroups", []).append({
            "name": name, "presetName": "unknown", "isBinary": False,
            "binds": native, "materialValues": [],
        })
    else:
        ext = doc["extensions"]["VRMC_vrm"]
        ext.setdefault("expressions", {}).setdefault("custom", {})[name] = {
            "isBinary": False, "morphTargetBinds": native,
        }


def write_new_glb(output, doc, data):
    output = Path(output)
    if output.suffix.lower() != ".vrm":
        raise ValueError("VRM output should end in .vrm.")
    doc["buffers"][0]["byteLength"] = len(data)
    raw = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    raw += b" " * (-len(raw) % 4)
    padding = b"\0" * (-len(data) % 4)
    with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".arkit52-", suffix=".vrm") as temp:
        total = 28 + len(raw) + len(data) + len(padding)
        temp.write(struct.pack("<4sIII4s", b"glTF", 2, total, len(raw), b"JSON"))
        temp.write(raw)
        temp.write(struct.pack("<I4s", len(data) + len(padding), b"BIN\0"))
        temp.write(data)
        temp.write(padding)
        temp.flush()
        # Link only a complete file and refuse to replace an existing path.
        os.link(temp.name, output)


def pack(source, output, deltas, reuse):
    if Path(output).exists():
        raise FileExistsError(f"Output already exists: {output}")
    doc, original = read_glb(source)
    version, existing = expressions(doc)
    arrays = delta_arrays(doc, deltas)
    reused = json.loads(Path(reuse).read_text(encoding="utf-8")) if reuse else {}
    if not isinstance(reused, dict):
        raise ValueError("Reuse data must be a JSON object with ARKit name keys.")
    unexpected = (set(reused) - set(CHANNELS)) | (set(reused) & set(arrays))
    unexpected |= set(existing) & (set(reused) | set(arrays))
    if unexpected:
        raise ValueError("Conflicting or unknown authoring data for " + ", ".join(sorted(unexpected)))

    mesh_names = [target_names(mesh) for mesh in doc["meshes"]]
    # Some viewers substitute base normals for a missing relative normal
    # target. Write explicit zero normals on primitives that use morph normals.
    normal_primitives = {
        (mi, pi) for mi, mesh in enumerate(doc["meshes"])
        for pi, prim in enumerate(mesh["primitives"])
        if "NORMAL" in prim["attributes"] and any("NORMAL" in t for t in prim.get("targets", []))
    }
    normal_primitives.update((mi, pi) for values in arrays.values()
                             for mi, pi, attr in values if attr == "NORMAL")
    zero_accessors = {}
    blob = bytearray(original[:doc["buffers"][0]["byteLength"]])
    missing = []
    for name in CHANNELS:
        if name in existing:
            continue
        if name in reused:
            binds = reused[name]
        elif name in arrays:
            values = arrays[name]
            mesh_ids = sorted({mi for (mi, _, attribute), arr in values.items()
                               if attribute == "POSITION" and np.any(arr)})
            binds = [{"mesh": mi, "index": append_target(
                doc, blob, mi, name, values, normal_primitives, zero_accessors)}
                     for mi in mesh_ids]
        else:
            binds = []
            for mesh_id, names in enumerate(mesh_names):
                if names.count(name) > 1:
                    raise ValueError(f"{name}: target name is ambiguous on mesh {mesh_id}; use --reuse.")
                if name in names:
                    binds.append({"mesh": mesh_id, "index": names.index(name)})
        if binds:
            append_expression(doc, version, name, binds)
        else:
            missing.append(name)
    if missing:
        raise ValueError("No authored or reusable shapes for " + ", ".join(missing))

    from check_vrm import validate_channels
    validate_channels(doc, blob)
    write_new_glb(output, doc, blob)
    print(f"Saved {output} ({version}, {len(CHANNELS)} verified ARKit bindings)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    save = commands.add_parser("pack", help="Append authored morphs and bind 52 ARKit expressions.")
    save.add_argument("source")
    save.add_argument("output")
    save.add_argument("--deltas", help="Authored .npz arrays with source vertex order.")
    save.add_argument("--reuse", help="Optional JSON mapping legacy morph targets.")
    geometry = commands.add_parser("extract", help="Write original vertex arrays to an NPZ.")
    geometry.add_argument("source")
    geometry.add_argument("output")
    geometry.add_argument("--mesh", type=int, action="append", required=True)
    geometry.add_argument("--targets", action="store_true", help="Also extract existing target deltas.")
    args = parser.parse_args()
    try:
        if args.command == "pack":
            pack(args.source, args.output, args.deltas, args.reuse)
        else:
            doc, binary = read_glb(args.source)
            extract(doc, binary, args.output, args.mesh, args.targets)
    except (ValueError, OSError, KeyError, IndexError, TypeError, struct.error) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
