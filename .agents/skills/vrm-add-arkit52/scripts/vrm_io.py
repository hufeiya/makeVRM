"""Shared GLB access and normalized VRM expression metadata."""
import json
from pathlib import Path
import struct

import numpy as np


CHANNELS = tuple("""
browDownLeft browDownRight browInnerUp browOuterUpLeft browOuterUpRight
cheekPuff cheekSquintLeft cheekSquintRight
eyeBlinkLeft eyeBlinkRight eyeLookDownLeft eyeLookDownRight eyeLookInLeft eyeLookInRight
eyeLookOutLeft eyeLookOutRight eyeLookUpLeft eyeLookUpRight eyeSquintLeft eyeSquintRight eyeWideLeft eyeWideRight
jawForward jawLeft jawOpen jawRight
mouthClose mouthDimpleLeft mouthDimpleRight mouthFrownLeft mouthFrownRight mouthFunnel mouthLeft
mouthLowerDownLeft mouthLowerDownRight mouthPressLeft mouthPressRight mouthPucker mouthRight
mouthRollLower mouthRollUpper mouthShrugLower mouthShrugUpper mouthSmileLeft mouthSmileRight
mouthStretchLeft mouthStretchRight mouthUpperUpLeft mouthUpperUpRight
noseSneerLeft noseSneerRight tongueOut
""".split())

DTYPES = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
DIMENSIONS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def read_glb(path):
    with Path(path).open("rb") as stream:
        header = stream.read(12)
        if len(header) != 12:
            raise ValueError("The file is too short for a GLB header.")
        magic, version, length = struct.unpack("<4sII", header)
        if (magic, version) != (b"glTF", 2):
            raise ValueError("Expected a VRM in a glTF 2 GLB container.")
        chunks = {}
        while stream.tell() < length:
            chunk_header = stream.read(8)
            if len(chunk_header) != 8:
                raise ValueError("The GLB chunk header is incomplete.")
            size, tag = struct.unpack("<I4s", chunk_header)
            chunk = stream.read(size)
            if size % 4 or len(chunk) != size or tag in chunks:
                raise ValueError("Invalid GLB chunk.")
            if tag not in (b"JSON", b"BIN\0"):
                raise ValueError(f"Unsupported GLB chunk {tag!r}.")
            chunks[tag] = chunk
        if stream.tell() != length or stream.read(1):
            raise ValueError("GLB header length does not match the file.")

    doc = json.loads(chunks[b"JSON"])
    data = chunks.get(b"BIN\0", b"")
    buffers = doc.get("buffers", [])
    if len(buffers) != 1 or "uri" in buffers[0]:
        raise ValueError("The numeric workflow requires one embedded GLB buffer.")
    if not 0 <= len(data) - buffers[0]["byteLength"] <= 3:
        raise ValueError("GLB buffer length does not match the BIN chunk.")
    return doc, data


def _view(doc, data, index, offset, count, columns, dtype):
    view = doc["bufferViews"][index]
    if view["buffer"] != 0 or view.get("extensions", {}).get("EXT_meshopt_compression"):
        raise ValueError("Read positions through Blender when the mesh buffer is compressed or external.")
    width = dtype.itemsize * columns
    stride = view.get("byteStride", width)
    length = offset if count == 0 else offset + (count - 1) * stride + width
    if offset < 0 or stride < width or length > view["byteLength"]:
        raise ValueError(f"Accessor exceeds bufferView {index}.")
    return np.ndarray((count, columns), dtype=dtype, buffer=data,
                      offset=view.get("byteOffset", 0) + offset, strides=(stride, dtype.itemsize))


def accessor(doc, data, index):
    """Decode a vertex or index accessor into an independent [count, components] array."""
    info = doc["accessors"][index]
    count = info["count"]
    columns = DIMENSIONS[info["type"]]
    dtype = np.dtype(DTYPES[info["componentType"]])
    view = info.get("bufferView")
    result = np.zeros((count, columns), dtype=dtype) if view is None else _view(
        doc, data, view, info.get("byteOffset", 0), count, columns, dtype).copy()
    sparse = info.get("sparse")
    if sparse:
        n = sparse["count"]
        indices = sparse["indices"]
        values = sparse["values"]
        index_type = np.dtype(DTYPES[indices["componentType"]])
        ids = _view(doc, data, indices["bufferView"], indices.get("byteOffset", 0), n, 1, index_type)[:, 0]
        if np.any(ids >= count) or np.any(ids[1:] <= ids[:-1]):
            raise ValueError(f"Invalid sparse indices in accessor {index}.")
        result[ids] = _view(doc, data, values["bufferView"], values.get("byteOffset", 0), n, columns, dtype)
    if info.get("normalized") and dtype.kind in "iu":
        result = np.maximum(result.astype(np.float64) / np.iinfo(dtype).max, -1.0)
    return result


def expressions(doc):
    """Return version and native groups normalized to mesh, node and 0–1 weights."""
    entries = {}
    extensions = doc.get("extensions", {})
    if "VRMC_vrm" in extensions:
        version = "1.0"
        blocks = extensions["VRMC_vrm"].get("expressions", {})
        nodes = doc.get("nodes", [])
        for kind in ("preset", "custom"):
            for name, group in blocks.get(kind, {}).items():
                if name in entries:
                    raise ValueError(f"Duplicate VRM expression {name!r}.")
                binds = [
                    {"mesh": nodes[node].get("mesh") if isinstance(node, int) and 0 <= node < len(nodes) else None,
                     "node": node, "index": bind["index"], "weight": bind["weight"]}
                    for bind in group.get("morphTargetBinds", []) for node in [bind["node"]]
                ]
                entries[name] = {"name": name, "binary": group.get("isBinary", False),
                                 "binds": binds, "preset": kind == "preset", "raw": group}
    elif "VRM" in extensions:
        version = "0.x"
        groups = extensions["VRM"].get("blendShapeMaster", {}).get("blendShapeGroups", [])
        for group in groups:
            name = group["name"]
            if name in entries:
                raise ValueError(f"Duplicate VRM expression {name!r}.")
            binds = [{"mesh": bind["mesh"], "node": None, "index": bind["index"], "weight": bind["weight"] / 100}
                     for bind in group.get("binds", [])]
            entries[name] = {"name": name, "binary": group.get("isBinary", False), "binds": binds,
                             "preset": group.get("presetName", "unknown") != "unknown", "raw": group}
    else:
        raise ValueError("The file has neither the VRM nor the VRMC_vrm extension.")
    return version, entries
