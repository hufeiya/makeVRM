#!/usr/bin/env python3
"""Check preservation across an index-stable VRM 0.x or 1.0 appearance edit."""

import argparse
import base64
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import sys
from urllib.parse import unquote_to_bytes


COMPONENT_SIZE = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
VECTOR_WIDTH = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}
IDENTITY = tuple(tuple(float(row == col) for col in range(4)) for row in range(4))


class FormatError(ValueError):
    """The file cannot be checked without further inspection."""


def read_glb(path):
    raw = Path(path).read_bytes()
    if len(raw) < 20 or struct.unpack_from('<4sII', raw) != (b'glTF', 2, len(raw)):
        raise FormatError(f'{path} is not a complete glTF 2 binary file')
    offset = 12
    chunks = {}
    while offset < len(raw):
        length, kind = struct.unpack_from('<I4s', raw, offset)
        start = offset + 8
        end = start + length
        if end > len(raw) or length % 4 or kind in chunks:
            raise FormatError(f'{path} has an invalid GLB chunk at byte {offset}')
        chunks[kind] = memoryview(raw)[start:end]
        offset = end
    if b'JSON' not in chunks:
        raise FormatError(f'{path} has no glTF JSON chunk')
    return json.loads(bytes(chunks[b'JSON']).rstrip(b'\0')), chunks.get(b'BIN\0')


def element_layout(kind, component_size):
    if kind in VECTOR_WIDTH:
        size = VECTOR_WIDTH[kind] * component_size
        return size, ((0, size),)
    if kind not in {'MAT2', 'MAT3', 'MAT4'}:
        raise FormatError(f'Unknown accessor type {kind}')
    columns = int(kind[-1])
    column_size = columns * component_size
    column_stride = (column_size + 3) // 4 * 4
    return column_stride * columns, tuple(
        (column * column_stride, column_size) for column in range(columns)
    )


def digest_elements(data, count, stride, size, pieces):
    if count == 0:
        return sha256(b'').hexdigest()
    final_element_size = max(offset + length for offset, length in pieces)
    if count < 0 or stride < size or len(data) < (count - 1) * stride + final_element_size:
        raise FormatError('An accessor extends beyond its buffer view')
    if stride == size and pieces == ((0, size),):
        return sha256(data[:count * size]).hexdigest()
    digest = sha256()
    for index in range(count):
        start = stride * index
        for offset, length in pieces:
            digest.update(data[start + offset:start + offset + length])
    return digest.hexdigest()


def local_transform(node):
    if 'matrix' in node:
        matrix = node['matrix']
        return tuple(tuple(matrix[col * 4 + row] for col in range(4)) for row in range(4))
    x, y, z, w = node.get('rotation', (0, 0, 0, 1))
    norm = math.hypot(x, y, z, w)
    if not norm:
        raise FormatError('A rig node has a zero rotation quaternion')
    x, y, z, w = x / norm, y / norm, z / norm, w / norm
    rotation = (
        (1 - 2 * (y*y + z*z), 2 * (x*y - z*w), 2 * (x*z + y*w)),
        (2 * (x*y + z*w), 1 - 2 * (x*x + z*z), 2 * (y*z - x*w)),
        (2 * (x*z - y*w), 2 * (y*z + x*w), 1 - 2 * (x*x + y*y)),
    )
    scale = node.get('scale', (1, 1, 1))
    translation = node.get('translation', (0, 0, 0))
    return tuple(
        tuple(rotation[row][col] * scale[col] for col in range(3)) + (translation[row],)
        for row in range(3)
    ) + ((0.0, 0.0, 0.0, 1.0),)


def multiply(a, b):
    columns = tuple(zip(*b))
    return tuple(tuple(sum(x*y for x, y in zip(row, col)) for col in columns) for row in a)


class Model:
    def __init__(self, path):
        self.doc, self.binary = read_glb(path)
        self.nodes = self.doc.get('nodes', [])
        self.meshes = self.doc.get('meshes', [])
        self.skins = self.doc.get('skins', [])
        self.parents = {}
        self.compression = set()
        self.buffers = {}
        extensions = self.doc.get('extensions', {})
        families = [key for key in ('VRM', 'VRMC_vrm') if key in extensions]
        if len(families) != 1:
            raise FormatError(f'{path} must declare one VRM 0.x or VRM 1.x model')
        self.family = families[0]
        self.vrm = extensions[self.family]
        self.humanoid = self.vrm['humanoid']
        bones = self.humanoid['humanBones']
        if self.family == 'VRM':
            self.bones = {bone['bone']: bone for bone in bones}
            if len(self.bones) != len(bones):
                raise FormatError(f'{path} has duplicate humanoid bone names')
            self.expressions = self.vrm.get('blendShapeMaster', {})
        else:
            self.bones = bones
            self.expressions = self.vrm.get('expressions', {})
        for parent, node in enumerate(self.nodes):
            for child in node.get('children', []):
                if not 0 <= child < len(self.nodes) or child in self.parents:
                    raise FormatError(f'{path} has an invalid child reference at node {parent}')
                self.parents[child] = parent
        self.accessor_signatures = {}

    def active_nodes(self):
        scenes = self.doc.get('scenes', [])
        roots = scenes[self.doc.get('scene', 0)].get('nodes', []) if scenes else []
        active = set()
        pending = list(roots)
        while pending:
            node = pending.pop()
            if not 0 <= node < len(self.nodes) or node in active:
                raise FormatError('A selected scene has an invalid or repeated node')
            active.add(node)
            pending.extend(self.nodes[node].get('children', []))
        return active

    def buffer(self, index):
        if index in self.buffers:
            return self.buffers[index]
        if not 0 <= index < len(self.doc['buffers']):
            raise FormatError(f'Unknown buffer {index}')
        spec = self.doc['buffers'][index]
        uri = spec.get('uri')
        if uri is None and index == 0 and self.binary is not None:
            data = self.binary
        elif isinstance(uri, str) and uri.startswith('data:'):
            header, payload = uri.split(',', 1)
            raw = unquote_to_bytes(payload)
            data = memoryview(base64.b64decode(raw, validate=True) if header.endswith(';base64') else raw)
        else:
            raise FormatError(f'Cannot compare external buffer {index}; embed it before checking')
        if len(data) < spec['byteLength']:
            raise FormatError(f'Buffer {index} is truncated')
        self.buffers[index] = data[:spec['byteLength']]
        return self.buffers[index]

    def data_slice(self, ref):
        start = ref.get('byteOffset', 0)
        end = start + ref['byteLength']
        buf = self.buffer(ref['buffer'])
        if start < 0 or end < start or end > len(buf):
            raise FormatError('A buffer view extends beyond its buffer')
        return buf[start:end]

    def view_signature(self, ref, count, size, pieces):
        view = self.doc['bufferViews'][ref['bufferView']]
        offset = ref.get('byteOffset', 0)
        meshopt = view.get('extensions', {}).get('EXT_meshopt_compression')
        if meshopt is not None:
            self.compression.add('meshopt')
            # The encoded blocks can be compared without a native decoder.
            fields = tuple(meshopt.get(field) for field in ('byteStride', 'count', 'mode', 'filter'))
            return ('meshopt', offset, fields, sha256(self.data_slice(meshopt)).hexdigest())
        stride = view.get('byteStride', size)
        if offset < 0:
            raise FormatError('An accessor has a negative buffer view offset')
        return digest_elements(self.data_slice(view)[offset:], count, stride, size, pieces)

    def accessor(self, index):
        if index in self.accessor_signatures:
            return self.accessor_signatures[index]
        desc = self.doc['accessors'][index]
        kind, component, count = (desc[k] for k in ('type', 'componentType', 'count'))
        size, pieces = element_layout(kind, COMPONENT_SIZE[component])
        metadata = (kind, component, count, bool(desc.get('normalized', False)),
                    desc.get('min'), desc.get('max'))
        dense = self.view_signature(desc, count, size, pieces) if 'bufferView' in desc else None
        sparse_data = None
        if 'sparse' in desc:
            sparse = desc['sparse']
            count = sparse['count']
            indices, values = sparse['indices'], sparse['values']
            component = indices['componentType']
            width = COMPONENT_SIZE[component]
            sparse_data = (
                count, component,
                self.view_signature(indices, count, width, ((0, width),)),
                self.view_signature(values, count, size, pieces),
            )
        signature = (metadata, dense, sparse_data)
        self.accessor_signatures[index] = signature
        return signature

    def draco(self, primitive):
        ref = primitive.get('extensions', {}).get('KHR_draco_mesh_compression')
        if ref is None:
            return None
        self.compression.add('Draco')
        view = self.doc['bufferViews'][ref['bufferView']]
        return ref['attributes'], sha256(self.data_slice(view)).hexdigest()

    def world(self, node):
        path = self.ancestry(node)
        world = IDENTITY
        for ancestor in reversed(path):
            world = multiply(world, local_transform(self.nodes[ancestor]))
        return world

    def ancestry(self, node):
        path = []
        while node is not None:
            if not 0 <= node < len(self.nodes) or node in path:
                raise FormatError(f'Invalid rig ancestry at node {node}')
            path.append(node)
            node = self.parents.get(node)
        return path

    def bone_position(self, name):
        if name in self.bones:
            matrix = self.world(self.bones[name]['node'])
            return tuple(row[3] for row in matrix[:3])
        return None

    def expression_count(self):
        if self.family == 'VRM':
            return len(self.expressions.get('blendShapeGroups', ()))
        return sum(len(self.expressions.get(group, {})) for group in ('preset', 'custom'))


def same_shape(a, b):
    for row_a, row_b in zip(a, b):
        for x, y in zip(row_a, row_b):
            if not math.isclose(x, y, rel_tol=1e-7, abs_tol=1e-7):
                return False
    return True


def attribute_map(model, refs):
    return {semantic: model.accessor(index) for semantic, index in refs.items()}


def primitive_geometry(model, primitive):
    index = primitive.get('indices')
    return (
        primitive.get('mode', 4),
        attribute_map(model, primitive['attributes']),
        model.accessor(index) if index is not None else None,
        model.draco(primitive),
    )


def morph_payload(model, primitive):
    return [attribute_map(model, target) for target in primitive.get('targets', ())]


def target_names(mesh):
    extras = mesh.get('extras')
    return extras.get('targetNames') if isinstance(extras, dict) else None


def validate_expression_bindings(model):
    if model.family == 'VRM':
        groups = model.expressions.get('blendShapeGroups', ())
        bindings = [(group.get('name', ''), bind['mesh'], bind['index'])
                    for group in groups for bind in group.get('binds', ())]
    else:
        groups = (group for key in ('preset', 'custom') for group in model.expressions.get(key, {}).items())
        bindings = []
        for name, expression in groups:
            for bind in expression.get('morphTargetBinds', ()):
                node = bind['node']
                if not 0 <= node < len(model.nodes) or 'mesh' not in model.nodes[node]:
                    yield f'Expression {name!r} references node {node} without a mesh.'
                    continue
                bindings.append((name, model.nodes[node]['mesh'], bind['index']))
    for name, mesh_index, index in bindings:
        if not 0 <= mesh_index < len(model.meshes) or index < 0:
            yield f'Expression {name!r} references invalid mesh {mesh_index} or target {index}.'
            continue
        primitives = model.meshes[mesh_index]['primitives']
        if not primitives or any(index >= len(p.get('targets', ())) for p in primitives):
            yield f'Expression {name!r} references missing target {index} on mesh {mesh_index}.'


def compare(source, output, allowed_meshes, allowed_primitives):
    errors = []
    stats = {'geometry_primitives': 0, 'morph_primitives': 0, 'skins': 0, 'nodes': 0,
             'existing_binding_issues': 0}
    if source.family != output.family or source.vrm.get('specVersion') != output.vrm.get('specVersion'):
        return ['VRM family or spec version changed.'], stats, {}
    if source.bones != output.bones:
        errors.append('Humanoid bone assignments changed.')
    if {key: value for key, value in source.humanoid.items() if key != 'humanBones'} != {
        key: value for key, value in output.humanoid.items() if key != 'humanBones'
    }:
        errors.append('Humanoid retargeting settings changed.')
    if source.expressions != output.expressions:
        errors.append('VRM expression definitions or bindings changed.')
    # Preserve legacy gaze settings without freezing mesh annotations for added assets.
    if source.family == 'VRM':
        source_gaze, output_gaze = (
            {k: v for k, v in model.vrm.get('firstPerson', {}).items() if k != 'meshAnnotations'}
            for model in (source, output)
        )
    else:
        source_gaze, output_gaze = (model.vrm.get('lookAt') for model in (source, output))
    if source_gaze != output_gaze:
        errors.append('Look-at settings changed.')
    existing_bindings = set(validate_expression_bindings(source))
    current_bindings = set(validate_expression_bindings(output))
    errors.extend(sorted(current_bindings - existing_bindings))
    stats['existing_binding_issues'] = len(current_bindings & existing_bindings)

    editable_meta = {'title', 'name', 'version', 'texture', 'thumbnailImage'}
    source_meta, output_meta = (
        {key: value for key, value in model.vrm.get('meta', {}).items() if key not in editable_meta}
        for model in (source, output)
    )
    if source_meta != output_meta:
        errors.append('VRM attribution or permission metadata changed.')

    protected_nodes = {bone['node'] for bone in source.bones.values()}
    original_mesh_nodes = {
        i for i, node in enumerate(source.nodes) if 'mesh' in node
    }
    protected_nodes.update(original_mesh_nodes)
    for i, skin in enumerate(source.skins):
        protected_nodes.update(skin['joints'])
        if 'skeleton' in skin:
            protected_nodes.add(skin['skeleton'])
        if i >= len(output.skins):
            errors.append(f'Original skin {i} is missing.')
            continue
        replacement = output.skins[i]
        if any(skin.get(k) != replacement.get(k) for k in ('joints', 'skeleton')):
            errors.append(f'Skin {i} joint order or skeleton root changed.')
        original_bind, new_bind = (
            model.accessor(entry['inverseBindMatrices']) if 'inverseBindMatrices' in entry else None
            for model, entry in ((source, skin), (output, replacement))
        )
        if original_bind != new_bind:
            errors.append(f'Skin {i} inverse-bind transforms changed.')
        stats['skins'] += 1

    relevant_nodes = {ancestor for node in protected_nodes for ancestor in source.ancestry(node)}
    source_active, output_active = source.active_nodes(), output.active_nodes()
    for i in sorted(relevant_nodes):
        old = source.nodes[i]
        label = f'Node {i} ({old.get("name", "unnamed")})'
        if i >= len(output.nodes):
            errors.append(f'{label} is missing.')
            continue
        new = output.nodes[i]
        if source.parents.get(i) != output.parents.get(i):
            errors.append(f'{label} changed parent.')
        if i in source_active and i not in output_active:
            errors.append(f'{label} disappeared from the selected scene.')
        if not same_shape(local_transform(old), local_transform(new)):
            errors.append(f'{label} changed its rest transform.')
        if i in original_mesh_nodes and any(old.get(k) != new.get(k) for k in ('mesh', 'skin', 'weights')):
            errors.append(f'{label} changed its mesh, skin, or morph weights.')
        stats['nodes'] += 1

    for i, old in enumerate(source.meshes):
        if i >= len(output.meshes):
            errors.append(f'Original mesh {i} is missing.')
            continue
        new = output.meshes[i]
        label = f'Mesh {i} ({old.get("name", "unnamed")})'
        if old.get('weights') != new.get('weights') or target_names(old) != target_names(new):
            errors.append(f'{label} changed morph names, order, or default weights.')
        orig, updated = old['primitives'], new['primitives']
        if i not in allowed_meshes and len(orig) != len(updated):
            errors.append(f'{label} changed its number of primitives.')
        for j, old_primitive in enumerate(orig):
            allow = i in allowed_meshes or (i, j) in allowed_primitives
            morphs = old_primitive.get('targets', ())
            if j >= len(updated):
                if morphs or not allow:
                    errors.append(f'{label} is missing protected primitive {j}.')
                continue
            replacement = updated[j]
            if morphs or replacement.get('targets', ()):
                if morph_payload(source, old_primitive) != morph_payload(output, replacement):
                    errors.append(f'{label} primitive {j} changed morph target data.')
                stats['morph_primitives'] += 1
            # A morph must retain its vertex base, including any shared index topology.
            if not allow or morphs:
                if primitive_geometry(source, old_primitive) != primitive_geometry(output, replacement):
                    errors.append(f'{label} primitive {j} changed protected geometry or skin weights.')
                stats['geometry_primitives'] += 1

    legs = {}
    for side in ('left', 'right'):
        for proximal, distal in (('UpperLeg', 'LowerLeg'), ('LowerLeg', 'Foot')):
            points = [model.bone_position(side + name) for model in (source, output)
                      for name in (proximal, distal)]
            if points[0] is None or points[1] is None:
                continue
            label = f'{side} {proximal} to {distal}'
            old_distance = math.dist(points[0], points[1])
            if points[2] is None or points[3] is None:
                errors.append(f'{label} is missing in the output.')
                continue
            distance = math.dist(points[2], points[3])
            if not math.isclose(old_distance, distance, rel_tol=1e-7, abs_tol=1e-7):
                errors.append(f'{label} changed from {old_distance:.6f} m to {distance:.6f} m.')
            legs[label] = distance
    return errors, stats, legs


def primitive_id(value):
    try:
        mesh, primitive = (int(number) for number in value.split(':'))
    except ValueError as exc:
        raise argparse.ArgumentTypeError('use MESH:PRIMITIVE with integer indices') from exc
    return mesh, primitive


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        'Mesh and primitive indices are zero-based in the source file. Allowlisted geometry'
        ' may change while morph primitives and their vertex bases remain protected.'
        ' Accessor and buffer view indices may change. Node, mesh, skin, and primitive'
        ' ordering should be stable. Use a glTF validator for full format validation.'
    ))
    parser.add_argument('source', help='Original embedded .vrm')
    parser.add_argument('output', help='Edited embedded .vrm')
    parser.add_argument('--allow-mesh', action='extend', nargs='+', default=[], type=int,
                        metavar='INDEX', help='Allow geometry edits to each listed mesh')
    parser.add_argument('--allow-primitive', action='append', default=[], type=primitive_id,
                        metavar='MESH:PRIMITIVE', help='Allow one primitive geometry edit; repeat as needed')
    args = parser.parse_args(argv)

    try:
        source, output = Model(args.source), Model(args.output)
        meshes, primitives = set(args.allow_mesh), set(args.allow_primitive)
        for i in meshes:
            if not 0 <= i < len(source.meshes):
                parser.error(f'--allow-mesh {i} is not a source mesh')
        for i, j in primitives:
            if not 0 <= i < len(source.meshes) or not 0 <= j < len(source.meshes[i]['primitives']):
                parser.error(f'--allow-primitive {i}:{j} is not a source primitive')
        errors, stats, legs = compare(source, output, meshes, primitives)
    except (OSError, ValueError, TypeError, KeyError, IndexError, struct.error) as exc:
        print(f'Cannot complete preservation check: {exc}', file=sys.stderr)
        return 2

    if errors:
        print(f'FAIL — {len(errors)} preservation issue(s).')
        for error in errors[:40]:
            print(f'  - {error}')
        if len(errors) > 40:
            print(f'  - {len(errors) - 40} more issue(s).')
        return 1

    print(f'PASS — {source.family} {source.vrm.get("specVersion", "")}.')
    print(f'  Checked {len(source.bones)} humanoid assignments, {stats["nodes"]} rig and mesh nodes, '
          f'{stats["skins"]} skin definitions, and {source.expression_count()} expressions.')
    print(f'  Preserved {stats["geometry_primitives"]} protected geometry primitives and '
          f'{stats["morph_primitives"]} morph-bearing primitives.')
    print(f'  Meshes: {len(source.meshes)} → {len(output.meshes)}.')
    for name, length in legs.items():
        print(f'  {name}: {length:.6f} m, unchanged.')
    if not legs:
        print('  No complete leg segment was available for measurement.')
    if stats['existing_binding_issues']:
        print(f'  {stats["existing_binding_issues"]} source expression binding issue(s) remain.')
    if source.compression or output.compression:
        names = ', '.join(sorted(source.compression | output.compression))
        print(f'  Checked protected {names} data by comparing compressed bytes.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
