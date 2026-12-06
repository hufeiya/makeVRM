import {
  Box3, DirectionalLight, HemisphereLight, MathUtils, PerspectiveCamera,
  Scene, Vector3, WebGLRenderer,
} from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import {
  VRMExpressionLoaderPlugin, VRMExpressionMorphTargetBind, VRMLoaderPlugin, VRMLookAtBoneApplier, VRMUtils,
} from '@pixiv/three-vrm';

function getBoneGazes(lookAt) {
  const applier = lookAt?.applier;
  if (!(applier instanceof VRMLookAtBoneApplier)) return new Map();

  const horizontal = Math.max(
    applier.rangeMapHorizontalInner.inputMaxValue,
    applier.rangeMapHorizontalOuter.inputMaxValue,
  );
  // The look-at API uses positive yaw toward the avatar's left and
  // positive pitch downward. The bone applier chooses its own range maps.
  return new Map([
    ['lookLeft', { yaw: horizontal, pitch: 0 }],
    ['lookRight', { yaw: -horizontal, pitch: 0 }],
    ['lookUp', { yaw: 0, pitch: -applier.rangeMapVerticalDown.inputMaxValue }],
    ['lookDown', { yaw: 0, pitch: applier.rangeMapVerticalUp.inputMaxValue }],
  ]);
}

function getExpressionNames(extensions) {
  const expressions = extensions.VRMC_vrm?.expressions;
  if (expressions) {
    return [
      ...Object.keys(expressions.preset ?? {}).map(name => ({ id: name, name, kind: 'original' })),
      ...Object.keys(expressions.custom ?? {}).map(name => ({ id: name, name, kind: 'arkit' })),
    ];
  }

  const groups = extensions.VRM?.blendShapeMaster?.blendShapeGroups ?? [];
  const aliases = VRMExpressionLoaderPlugin.v0v1PresetNameMap;
  return groups.map(({ name, presetName }) => ({
    id: aliases[presetName] ?? name,
    name,
    kind: presetName === 'unknown' ? 'arkit' : 'original',
  }));
}

function describeExpressions(gltf, manager, boneGazes) {
  return getExpressionNames(gltf.parser.json.extensions).map(({ id, name, kind }) => {
    const runtime = manager.getExpression(id);
    if (!runtime) throw new Error(`无法读取表情 ${name}。`);

    const targets = runtime.binds.filter(bind => bind instanceof VRMExpressionMorphTargetBind)
      .map(({ primitives: [primitive], index }) => {
        const dictionary = primitive?.morphTargetDictionary ?? {};
        const targetName = Object.keys(dictionary).find(key => dictionary[key] === index);
        return { name: targetName ?? `形态键 ${index}`, primitive, index };
      });
    const mode = targets.length > 0 ? 'morph' : boneGazes.has(id) ? 'gaze' : 'neutral';
    let note;
    if (mode === 'gaze') note = '使用原模型的眼球骨骼和视线角度范围。';
    else if (mode === 'neutral') {
      note = id === 'neutral' ? '模型的自然表情。' : '原模型的预设没有形态键绑定。';
    }
    return { id, name, kind, mode, targets, note };
  });
}

function getFraming(vrm, { width = 0.135, height = 0.152, offsetY = -0.0045 } = {}) {
  const bounds = new Box3().setFromObject(vrm.scene);
  const size = bounds.getSize(new Vector3());
  const body = bounds.getCenter(new Vector3());
  const worldPosition = bone => vrm.humanoid.getRawBoneNode(bone)?.getWorldPosition(new Vector3());
  const head = worldPosition('head');
  const left = worldPosition('leftEye');
  const right = worldPosition('rightEye');
  const face = left && right ? left.clone().add(right).multiplyScalar(0.5)
    : head ?? body.clone().add(new Vector3(0, size.y * 0.35, 0));

  face.y += size.y * offsetY;
  return {
    face: { target: face, width: size.y * width, height: size.y * height },
    body: { target: body, width: size.x * 1.16, height: size.y * 1.10 },
  };
}

export async function createViewer(container, { model, onProgress }) {
  const loader = new GLTFLoader();
  loader.register(parser => new VRMLoaderPlugin(parser));
  const gltf = await loader.loadAsync(model.url, event => {
    onProgress?.(event.lengthComputable && event.total > 0
      ? MathUtils.clamp(event.loaded / event.total, 0, 1)
      : null);
  });
  try {
    return mountViewer(container, gltf, model);
  } catch (error) {
    VRMUtils.deepDispose(gltf.scene);
    throw error;
  }
}

function mountViewer(container, gltf, model) {
  const vrm = gltf.userData.vrm;
  const manager = vrm?.expressionManager;
  if (!manager) throw new Error('无法读取模型的 VRM 表情。');
  const boneGazes = getBoneGazes(vrm.lookAt);
  const expressions = describeExpressions(gltf, manager, boneGazes);
  const byId = new Map(expressions.map(expression => [expression.id, expression]));

  VRMUtils.rotateVRM0(vrm);
  // Trim shared vertex buffers before WebGL builds per-primitive morph textures.
  VRMUtils.removeUnnecessaryVertices(vrm.scene);
  vrm.scene.traverse(object => {
    if (object.isMesh) object.frustumCulled = false;
  });
  if (vrm.lookAt) vrm.lookAt.autoUpdate = false;
  vrm.update(0);
  vrm.scene.updateMatrixWorld(true);
  const frames = getFraming(vrm, model.faceFraming);

  const scene = new Scene();
  scene.add(vrm.scene, new HemisphereLight(0xf6f8ff, 0xd5cad7, 1.55));
  const key = new DirectionalLight(0xfffbf5, 2.1);
  key.position.set(0.65, 1.1, 1.75);
  scene.add(key);

  const renderer = new WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.domElement.className = 'vrm-canvas';
  renderer.domElement.setAttribute('role', 'img');
  renderer.domElement.setAttribute('aria-label', `${model.name} 实时三维表情预览`);
  container.prepend(renderer.domElement);

  const camera = new PerspectiveCamera(32, 1, 0.005, 100);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.12;
  controls.screenSpacePanning = true;

  let framing = 'face';
  let pendingFrame = 0;
  function render() {
    pendingFrame = 0;
    controls.update();
    renderer.render(scene, camera);
  }

  function requestRender() {
    if (!pendingFrame) pendingFrame = requestAnimationFrame(render);
  }

  function resetView() {
    const { target, width, height } = frames[framing];
    const viewHeight = Math.max(height, width / camera.aspect);
    const distance = viewHeight / (2 * Math.tan(MathUtils.degToRad(camera.fov / 2)));

    controls.enableDamping = false;
    controls.update();
    controls.target.copy(target);
    camera.position.set(target.x, target.y, target.z + distance);
    controls.minDistance = distance * 0.34;
    controls.maxDistance = distance * 4;
    controls.update();
    controls.enableDamping = true;
    requestRender();
  }

  function resize() {
    const width = Math.max(1, container.clientWidth);
    const height = Math.max(1, container.clientHeight);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
    requestRender();
  }

  controls.addEventListener('change', requestRender);
  const observer = new ResizeObserver(resize);
  observer.observe(container);
  resize();
  resetView();

  function setExpression(id, weight = 1) {
    const expression = byId.get(id);
    if (id != null && !expression) throw new Error(`未知表情 ${id}。`);

    const appliedWeight = Number.isFinite(weight) ? MathUtils.clamp(weight, 0, 1) : 0;
    manager.resetValues();
    if (expression?.mode === 'morph') manager.setValue(id, appliedWeight);
    if (boneGazes.size > 0) {
      const gaze = expression?.mode === 'gaze' ? boneGazes.get(id) : null;
      vrm.lookAt.yaw = appliedWeight * (gaze?.yaw ?? 0);
      vrm.lookAt.pitch = appliedWeight * (gaze?.pitch ?? 0);
      vrm.lookAt.update(0);
    }
    manager.update();
    requestRender();

    if (expression?.mode !== 'morph') {
      return { weight: expression?.mode === 'gaze' ? appliedWeight : 0, targets: [] };
    }
    const targets = expression.targets.map(({ name, primitive, index }) => ({
      name,
      weight: primitive?.morphTargetInfluences?.[index] ?? 0,
    }));
    return { weight: manager.getValue(id), targets };
  }

  return {
    expressions,
    setExpression,
    setFraming(mode) {
      if (!Object.hasOwn(frames, mode)) throw new Error(`未知取景 ${mode}。`);
      framing = mode;
      resetView();
    },
    resetView,
    dispose() {
      observer.disconnect();
      controls.removeEventListener('change', requestRender);
      controls.dispose();
      cancelAnimationFrame(pendingFrame);
      VRMUtils.deepDispose(vrm.scene);
      renderer.dispose();
      renderer.forceContextLoss();
      renderer.domElement.remove();
    },
  };
}
