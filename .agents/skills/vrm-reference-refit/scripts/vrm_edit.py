"""Inspect embedded GLB assets and append model-specific VRM edits."""
import argparse
import json
import os
from pathlib import Path
import struct
from tempfile import NamedTemporaryFile

import numpy as np

JSON_CHUNK = 0x4E4F534A
BIN_CHUNK = 0x004E4942
COMPONENTS = {5120: 'i1', 5121: 'u1', 5122: '<i2', 5123: '<u2', 5125: '<u4', 5126: '<f4'}
WIDTHS = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT2': 4, 'MAT3': 9, 'MAT4': 16}


class Glb:
    def __init__(self, path, doc, binary, other_chunks):
        self.path = Path(path).resolve()
        self.doc = doc
        self.binary = bytearray(binary)
        self.other_chunks = other_chunks

    @classmethod
    def load(cls, path):
        raw = Path(path).read_bytes()
        header = struct.Struct('<4sII')
        chunk_header = struct.Struct('<II')
        if len(raw) < header.size or header.unpack_from(raw) != (b'glTF', 2, len(raw)):
            raise ValueError('Expected a complete glTF 2 binary file')
        chunks = []
        pos = header.size
        while pos < len(raw):
            if pos + chunk_header.size > len(raw):
                raise ValueError('Truncated GLB chunk header')
            length, kind = chunk_header.unpack_from(raw, pos)
            start = pos + chunk_header.size
            pos = start + length
            if pos > len(raw) or length % 4:
                raise ValueError('Invalid GLB chunk length')
            chunks.append((kind, raw[start:pos]))
        if not chunks or chunks[0][0] != JSON_CHUNK:
            raise ValueError('Missing first GLB JSON chunk')
        doc = json.loads(chunks[0][1])
        buffers = doc.get('buffers', [])
        stored = [c for kind, c in chunks[1:] if kind == BIN_CHUNK]
        if len(buffers) != 1 or 'uri' in buffers[0] or len(stored) != 1:
            raise ValueError('Expected one embedded GLB buffer')
        length = buffers[0]['byteLength']
        if length < 0 or not 0 <= len(stored[0]) - length <= 3:
            raise ValueError('GLB BIN chunk disagrees with its buffer length')
        other = [(kind, c) for kind, c in chunks[1:] if kind != BIN_CHUNK]
        return cls(path, doc, stored[0][:length], other)

    def save_as(self, path):
        path = Path(path).resolve()
        if path == self.path:
            raise ValueError('Specify a new output path')
        self.doc['buffers'][0]['byteLength'] = len(self.binary)
        encoded = json.dumps(self.doc, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
        encoded += b' ' * (-len(encoded) % 4)
        binary = bytes(self.binary) + bytes(-len(self.binary) % 4)
        chunks = [(JSON_CHUNK, encoded), (BIN_CHUNK, binary), *self.other_chunks]
        size = 12 + sum(8 + len(data) for _, data in chunks)
        with NamedTemporaryFile(dir=path.parent, prefix=f'.{path.name}.') as temporary:
            temporary.write(struct.pack('<4sII', b'glTF', 2, size))
            for kind, data in chunks:
                temporary.write(struct.pack('<II', len(data), kind))
                temporary.write(data)
            temporary.flush()
            # Publish only after the result is complete, and never replace an existing file.
            os.link(temporary.name, path)

    def _rows(self, view_index, offset, count, dtype, width):
        view = self.doc['bufferViews'][view_index]
        if view.get('buffer') != 0 or 'EXT_meshopt_compression' in view.get('extensions', {}):
            raise ValueError('Accessor requires a different buffer or meshopt decoding')
        width_bytes = width * dtype.itemsize
        stride = view.get('byteStride', width_bytes)
        start = view.get('byteOffset', 0)
        end = offset + ((count - 1) * stride + width_bytes if count else 0)
        if offset < 0 or stride < width_bytes or end > view['byteLength'] or start + end > len(self.binary):
            raise ValueError('Accessor exceeds its buffer view')
        return np.ndarray((count, width), dtype, self.binary, start + offset, (stride, dtype.itemsize))

    def accessor(self, index, *, normalize=False):
        data = self.doc['accessors'][index]
        kind = data['type']
        dtype = np.dtype(COMPONENTS[data['componentType']])
        width = WIDTHS[kind]
        if kind.startswith('MAT') and dtype.itemsize < 4:
            raise ValueError('Padded integer matrices require a dedicated decoder')
        count = data['count']
        if 'bufferView' in data:
            values = self._rows(data['bufferView'], data.get('byteOffset', 0), count, dtype, width).copy()
        elif 'sparse' in data:
            values = np.zeros((count, width), dtype=dtype)
        else:
            raise ValueError('Accessor has no buffer view or sparse data; check for compressed geometry')
        if 'sparse' in data:
            sparse = data['sparse']
            indices = sparse['indices']
            overrides = sparse['values']
            unsigned = np.dtype(COMPONENTS[indices['componentType']])
            selected = self._rows(indices['bufferView'], indices.get('byteOffset', 0), sparse['count'], unsigned, 1)[:, 0]
            values[selected] = self._rows(overrides['bufferView'], overrides.get('byteOffset', 0), sparse['count'], dtype, width)
        if normalize and data.get('normalized') and dtype.kind in 'ui':
            values = np.maximum(values.astype(np.float32) / np.iinfo(dtype).max, -1.)
        return values

    def add_view(self, encoded, *, target=None):
        self.binary.extend(bytes(-len(self.binary) % 4))
        view = {'buffer': 0, 'byteOffset': len(self.binary), 'byteLength': len(encoded)}
        if target is not None:
            view['target'] = target
        self.binary.extend(encoded)
        views = self.doc.setdefault('bufferViews', [])
        views.append(view)
        return len(views) - 1

    def add_accessor(self, data, kind, *, component=5126, target=None, bounds=False):
        dtype = np.dtype(COMPONENTS[component])
        raw = np.asarray(data)
        if dtype.kind in 'ui':
            limits = np.iinfo(dtype)
            if raw.dtype.kind not in 'iu' or np.any(raw < limits.min) or np.any(raw > limits.max):
                raise ValueError(f'Values are outside the integer component type {component}')
        if kind.startswith('MAT') and dtype.itemsize < 4:
            raise ValueError('Padded integer matrices require a dedicated encoder')
        values = np.asarray(raw, dtype=dtype).reshape(-1, WIDTHS[kind])
        if not len(values) or not np.isfinite(values).all():
            raise ValueError('An accessor needs a nonempty finite array')
        accessor = {'componentType': component, 'count': len(values), 'type': kind}
        if bounds:
            accessor['min'] = values.min(axis=0).tolist()
            accessor['max'] = values.max(axis=0).tolist()
        accessor['bufferView'] = self.add_view(values.tobytes(), target=target)
        items = self.doc.setdefault('accessors', [])
        items.append(accessor)
        return len(items) - 1

    def replace_image(self, index, encoded):
        if encoded.startswith(b'\x89PNG\r\n\x1a\n'):
            mime = 'image/png'
        elif encoded.startswith(b'\xff\xd8\xff'):
            mime = 'image/jpeg'
        else:
            raise ValueError('Expected PNG or JPEG image bytes')
        image = self.doc['images'][index]
        image['bufferView'] = self.add_view(encoded)
        image['mimeType'] = mime
        image.pop('uri', None)

    def world_matrix(self, index):
        nodes = self.doc['nodes']
        parents = {child: parent for parent, node in enumerate(nodes) for child in node.get('children', [])}
        current = index
        seen = set()
        result = np.eye(4)
        while current is not None:
            if current in seen:
                raise ValueError('Node hierarchy contains a cycle')
            seen.add(current)
            result = local_matrix(nodes[current]) @ result
            current = parents.get(current)
        return result

    def triangle_primitive(self, vertices, triangles, material, *, normals=None, uv=None, joints=None, weights=None):
        vertices = np.asarray(vertices, dtype=float)
        faces = np.asarray(triangles)
        if (vertices.ndim != 2 or vertices.shape[1] != 3 or not len(vertices)
                or faces.ndim != 2 or faces.shape[1] != 3 or not len(faces)
                or faces.dtype.kind not in 'iu' or faces.min() < 0 or faces.max() >= len(vertices)):
            raise ValueError('Expected XYZ vertices and valid triangle indices')
        if normals is None:
            normals = smooth_normals(vertices, faces)
        normals = normalize_rows(np.asarray(normals, dtype=float))
        if normals.shape != vertices.shape or not np.allclose(np.linalg.norm(normals, axis=1), 1):
            raise ValueError('Each vertex needs a nonzero normal; check degenerate faces and unused vertices')
        if int(material) not in range(len(self.doc.get('materials', []))):
            raise ValueError('The triangle primitive requires an existing material')
        if uv is not None and np.shape(uv) != (len(vertices), 2):
            raise ValueError('Provide one UV per vertex')
        if (joints is None) != (weights is None):
            raise ValueError('JOINTS_0 and WEIGHTS_0 belong together')
        if joints is not None:
            joints = np.asarray(joints).copy()
            weights = np.asarray(weights, dtype=float)
            if (joints.shape != (len(vertices), 4) or weights.shape != joints.shape
                    or joints.dtype.kind not in 'iu' or np.any(joints < 0) or np.any(joints > 65535)
                    or not np.isfinite(weights).all() or np.any(weights < 0)
                    or not np.allclose(weights.sum(axis=1), 1)):
                raise ValueError('Each vertex needs four joint lanes and four weights summing to 1')
            joints[weights == 0] = 0
        attributes = {
            'POSITION': self.add_accessor(vertices, 'VEC3', target=34962, bounds=True),
            'NORMAL': self.add_accessor(normals, 'VEC3', target=34962),
        }
        if uv is not None:
            attributes['TEXCOORD_0'] = self.add_accessor(uv, 'VEC2', target=34962)
        if joints is not None:
            attributes['JOINTS_0'] = self.add_accessor(joints, 'VEC4', component=5123, target=34962)
            attributes['WEIGHTS_0'] = self.add_accessor(weights, 'VEC4', target=34962)
        index = self.add_accessor(faces, 'SCALAR', component=5123 if faces.max() < 65535 else 5125, target=34963)
        return {'attributes': attributes, 'indices': index, 'material': int(material)}

    def _add_mesh_node(self, name, primitives, *, parent=None, skin=None):
        meshes = self.doc.setdefault('meshes', [])
        meshes.append({'name': name, 'primitives': primitives})
        nodes = self.doc.setdefault('nodes', [])
        node = {'name': name, 'mesh': len(meshes) - 1}
        if skin is not None:
            node['skin'] = skin
        nodes.append(node)
        index = len(nodes) - 1
        if parent is None:
            self.doc['scenes'][self.doc.get('scene', 0)].setdefault('nodes', []).append(index)
        else:
            nodes[parent].setdefault('children', []).append(index)
        return index

    def attach_rigid(self, name, parent, vertices, triangles, material, *, normals=None, uv=None):
        world = self.world_matrix(parent)
        inv = np.linalg.inv(world)
        local = np.asarray(vertices) @ inv[:3, :3].T + inv[:3, 3]
        transformed_normals = np.asarray(normals) @ world[:3, :3] if normals is not None else None
        primitive = self.triangle_primitive(local, triangles, material, normals=transformed_normals, uv=uv)
        return self._add_mesh_node(name, [primitive], parent=parent)

    def attach_skinned(self, name, primitives, joint_nodes, *, skeleton=None):
        joint_nodes = [int(index) for index in joint_nodes]
        if not joint_nodes or len(set(joint_nodes)) != len(joint_nodes) or not primitives:
            raise ValueError('Expected unique skin joint nodes and at least one primitive')
        for primitive in primitives:
            attrs = primitive.get('attributes', {})
            if not {'JOINTS_0', 'WEIGHTS_0'} <= attrs.keys():
                raise ValueError('Skin attributes are required for each primitive')
            if self.accessor(attrs['JOINTS_0']).max() >= len(joint_nodes):
                raise ValueError('Joint indices must refer to lanes in the skin joint list')
        inverse = [np.linalg.inv(self.world_matrix(index)).T.reshape(16) for index in joint_nodes]
        skin = {'joints': joint_nodes, 'inverseBindMatrices': self.add_accessor(inverse, 'MAT4')}
        if skeleton is not None:
            skin['skeleton'] = int(skeleton)
        skins = self.doc.setdefault('skins', [])
        skins.append(skin)
        return self._add_mesh_node(name, primitives, skin=len(skins) - 1)


def local_matrix(node):
    if 'matrix' in node:
        return np.asarray(node['matrix'], dtype=float).reshape(4, 4).T
    rotation = np.asarray(node.get('rotation', [0, 0, 0, 1]), dtype=float)
    x, y, z, w = rotation / np.linalg.norm(rotation)
    basis = np.array([
        [1 - 2*(y*y + z*z), 2*(x*y - z*w), 2*(x*z + y*w)],
        [2*(x*y + z*w), 1 - 2*(x*x + z*z), 2*(y*z - x*w)],
        [2*(x*z - y*w), 2*(y*z + x*w), 1 - 2*(x*x + y*y)],
    ])
    result = np.eye(4)
    result[:3, :3] = basis * node.get('scale', [1, 1, 1])
    result[:3, 3] = node.get('translation', [0, 0, 0])
    return result


def normalize_rows(vectors):
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)


def smooth_normals(vertices, faces):
    a, b, c = np.moveaxis(vertices[faces], 1, 0)
    normals = np.zeros_like(vertices)
    surface = np.cross(b - a, c - a)
    for corner in range(3):
        np.add.at(normals, faces[:, corner], surface)
    return normals


def summarize(doc):
    extensions = doc.get('extensions', {})
    vrm = extensions.get('VRMC_vrm')
    legacy = extensions.get('VRM')
    if vrm:
        version = vrm.get('specVersion')
        bones = {name: value['node'] for name, value in vrm['humanoid']['humanBones'].items()}
        groups = vrm.get('expressions', {})
        expressions = [key for group in ('preset', 'custom') for key in groups.get(group, {})]
    elif legacy:
        version = legacy.get('specVersion', '0.x')
        bones = {value['bone']: value['node'] for value in legacy['humanoid']['humanBones']}
        expressions = [g.get('name', g.get('presetName')) for g in legacy.get('blendShapeMaster', {}).get('blendShapeGroups', [])]
    else:
        version, bones, expressions = None, {}, []
    accessors = doc.get('accessors', [])
    materials = doc.get('materials', [])
    meshes = []
    for index, mesh in enumerate(doc.get('meshes', [])):
        parts = []
        for primitive in mesh['primitives']:
            positions = primitive.get('attributes', {}).get('POSITION')
            material = primitive.get('material')
            info = accessors[positions] if positions is not None else {}
            parts.append({'material': material, 'materialName': materials[material].get('name') if material is not None else None,
                          'vertices': info.get('count'), 'bounds': [info.get('min'), info.get('max')],
                          'morphTargets': len(primitive.get('targets', []))})
        meshes.append({'index': index, 'name': mesh.get('name'), 'primitives': parts})
    return {'vrmVersion': version, 'extensions': doc.get('extensionsUsed', []),
            'humanBones': bones, 'expressions': expressions, 'meshes': meshes,
            'nodes': len(doc.get('nodes', [])), 'skins': len(doc.get('skins', [])), 'images': len(doc.get('images', []))}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='List source VRM or GLB anatomy, materials, and geometry')
    parser.add_argument('path')
    args = parser.parse_args()
    try:
        print(json.dumps(summarize(Glb.load(args.path).doc), ensure_ascii=False, indent=2))
    except (ValueError, OSError) as error:
        parser.exit(1, f'{error}\n')
