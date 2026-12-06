import { createViewer } from './viewer.js';

const models = new Map([
  ['deepseek', {
    name: 'DeepSeek 鲸鱼',
    url: '/deepseek/deepseek_whale_v2_ARKit52.vrm',
    faceFraming: { width: 0.245, height: 0.25, offsetY: 0.028 },
  }],
  ['miku', { name: 'Miku', url: '/HatsuneMikuNT_ARKit52.vrm', optional: true }],
]);
const defaultCharacter = 'deepseek';
const preferenceKey = 'expression-viewer.character';
const characterName = document.querySelector('#character-name');
const characterFile = document.querySelector('#character-file');
const settingsDialog = document.querySelector('#settings-dialog');
const characterSelect = document.querySelector('#character-select');
const viewport = document.querySelector('#viewport');
const status = document.querySelector('#status');
const statusText = document.querySelector('#status-text');
const loadCard = document.querySelector('#load-card');
const loadMessage = document.querySelector('#load-message');
const loadProgress = document.querySelector('#load-progress');
const retryModel = document.querySelector('#retry-model');
const list = document.querySelector('#expression-list');
const search = document.querySelector('#filter');
const filterButtons = Array.from(document.querySelectorAll('[data-filter]'));
const frameButtons = Array.from(document.querySelectorAll('[data-frame]'));
const resetView = document.querySelector('#reset-view');
const clearExpression = document.querySelector('#clear-expression');
const strength = document.querySelector('#strength');
const strengthValue = document.querySelector('#strength-value');
const selectedName = document.querySelector('#selected-name');
const selectedKind = document.querySelector('#selected-kind');
const bindingDetail = document.querySelector('#binding-detail');
const viewportCaption = document.querySelector('#viewport-caption');
const totalCount = document.querySelector('#total-count');

const groups = [
  { label: '眉毛', match: /^brow/ },
  { label: '眼睛与视线', match: /^eye/ },
  { label: '脸颊与鼻翼', match: /^(cheek|nose)/ },
  { label: '下颌', match: /^jaw/ },
  { label: '嘴唇与舌头', match: /^(mouth|tongue)/ },
  { label: '原有 VRM 表情', match: /.*/ },
];

let viewer;
let selected = null;
let source = 'all';
let visibleButtons = new Map();

async function readCharacter() {
  try {
    const id = localStorage.getItem(preferenceKey);
    const model = models.get(id);
    if (model && (!model.optional || (await fetch(model.url, { method: 'HEAD' })).ok)) return id;
  } catch {
    // Storage can be disabled in the browser.
  }
  return defaultCharacter;
}

function updateSelection(weight) {
  const result = viewer.setExpression(selected?.id ?? null, weight / 100);
  const applied = Math.round(result.weight * 100);
  strength.value = String(applied);
  strengthValue.value = `${applied}%`;
  clearExpression.disabled = applied === 0;
  if (!selected) return;

  if (selected.targets.length) {
    bindingDetail.textContent = result.targets.map(({ name, weight: influence }) =>
      `${name} ${Math.round(influence * 100)}%`
    ).join('  ·  ');
  } else {
    bindingDetail.textContent = selected.note || '这个表情没有绑定形态键。';
  }
  viewportCaption.textContent = applied > 0 ? `${selected.name} · ${applied}%` : '中性姿态';
}

function selectExpression(expression) {
  visibleButtons.get(selected?.id)?.setAttribute('aria-pressed', 'false');
  selected = expression;
  visibleButtons.get(expression.id)?.setAttribute('aria-pressed', 'true');
  selectedName.textContent = expression.name;
  selectedName.setAttribute('data-selected', '');
  selectedKind.textContent = expression.kind === 'arkit' ? 'ARKit' : '原有 VRM';
  selectedKind.hidden = false;
  const adjustable = expression.mode !== 'neutral';
  strength.disabled = !adjustable;
  updateSelection(adjustable ? 100 : 0);
}

function makeExpressionRow(expression) {
  const item = document.createElement('li');
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'expression';
  button.dataset.expression = expression.id;
  button.setAttribute('aria-pressed', String(selected?.id === expression.id));
  const name = document.createElement('span');
  name.className = 'name';
  name.textContent = expression.name;
  button.append(name);
  if (expression.targets.length === 0) {
    const unbound = document.createElement('span');
    unbound.className = 'unbound';
    unbound.textContent = expression.mode === 'gaze' ? '眼部骨骼' : '中性姿态';
    button.append(unbound);
  }
  button.addEventListener('click', () => selectExpression(expression));
  visibleButtons.set(expression.id, button);
  item.append(button);
  return item;
}

function renderCatalog() {
  const query = search.value.trim().toLowerCase();
  const matching = viewer.expressions.filter(expression =>
    (source === 'all' || expression.kind === source) &&
    (expression.name.toLowerCase().includes(query) || expression.id.toLowerCase().includes(query))
  );
  const categories = new Map();
  for (const expression of matching) {
    const category = expression.kind === 'original' ? groups.at(-1) : groups.find(group => group.match.test(expression.name));
    if (!categories.has(category)) categories.set(category, []);
    categories.get(category).push(expression);
  }

  visibleButtons = new Map();
  const fragment = document.createDocumentFragment();
  for (const category of groups) {
    const entries = categories.get(category);
    if (!entries) continue;
    const section = document.createElement('section');
    section.className = 'expression-group';
    const heading = document.createElement('h3');
    heading.textContent = category.label;
    const rows = document.createElement('ul');
    rows.className = 'expression-list';
    for (const expression of entries) rows.append(makeExpressionRow(expression));
    section.append(heading, rows);
    fragment.append(section);
  }
  if (matching.length === 0) {
    const empty = document.createElement('p');
    empty.className = 'empty';
    empty.textContent = '没有匹配的表情';
    fragment.append(empty);
  }
  list.replaceChildren(fragment);
  list.scrollTop = 0;
}

function showProgress(fraction) {
  if (fraction === null) {
    loadProgress.removeAttribute('value');
    return;
  }
  const percent = Math.min(100, Math.round(fraction * 100));
  loadProgress.value = percent;
  loadMessage.textContent = percent === 100 ? '正在准备 3D 预览' : `正在读取 VRM 模型 · ${percent}%`;
}

function enableControls() {
  const counts = { all: viewer.expressions.length, arkit: 0, original: 0 };
  for (const expression of viewer.expressions) counts[expression.kind]++;
  totalCount.textContent = String(counts.all);
  totalCount.hidden = false;
  for (const button of filterButtons) {
    button.querySelector('span').textContent = String(counts[button.dataset.filter]);
    button.disabled = false;
  }
  for (const button of frameButtons) button.disabled = false;
  search.disabled = false;
  resetView.disabled = false;
  renderCatalog();
}

function resetInspector() {
  selected = null;
  source = 'all';
  visibleButtons.clear();
  list.replaceChildren();
  selectedName.textContent = '选择一个表情';
  selectedName.removeAttribute('data-selected');
  selectedKind.hidden = true;
  bindingDetail.textContent = '每次预览一个表情。';
  viewportCaption.textContent = '中性姿态';
  totalCount.hidden = true;
  clearExpression.disabled = true;
  strength.disabled = true;
  strength.value = '0';
  strengthValue.value = '0%';
  search.disabled = true;
  search.value = '';
  resetView.disabled = true;
  for (const button of filterButtons) {
    button.disabled = true;
    button.querySelector('span').textContent = '';
    button.setAttribute('aria-pressed', String(button.dataset.filter === 'all'));
  }
  for (const button of frameButtons) {
    button.disabled = true;
    button.setAttribute('aria-pressed', String(button.dataset.frame === 'face'));
  }
}

async function loadCharacter(id) {
  const model = models.get(id);
  characterSelect.disabled = true;
  characterSelect.value = id;
  characterName.textContent = model.name;
  characterFile.textContent = model.url.split('/').at(-1);
  document.title = `${model.name} 表情检查器`;
  status.dataset.state = 'loading';
  statusText.textContent = '正在加载模型';
  loadCard.hidden = false;
  loadCard.removeAttribute('data-error');
  loadCard.removeAttribute('role');
  retryModel.hidden = true;
  loadMessage.textContent = '正在读取 VRM 模型';
  loadProgress.removeAttribute('value');
  resetInspector();

  try {
    viewer?.dispose();
    viewer = undefined;
    viewer = await createViewer(viewport, { model, onProgress: showProgress });
    enableControls();
    status.dataset.state = 'ready';
    statusText.textContent = '模型已加载';
    loadCard.hidden = true;
    try {
      localStorage.setItem(preferenceKey, id);
    } catch {
      // Switching remains available without storage.
    }
  } catch (error) {
    status.dataset.state = 'error';
    statusText.textContent = '加载失败';
    loadCard.setAttribute('data-error', '');
    loadCard.setAttribute('role', 'alert');
    const optionalFile = model.optional ? ` 可选模型文件需放在项目根目录：${characterFile.textContent}。` : '';
    loadMessage.textContent = `无法打开 3D 预览。 ${error.message}${optionalFile}`;
    retryModel.hidden = false;
    console.error(error);
  } finally {
    characterSelect.disabled = false;
  }
}

for (const [id, model] of models) {
  characterSelect.add(new Option(model.optional ? `${model.name}（可选）` : model.name, id));
}
document.querySelector('#open-settings').addEventListener('click', () => settingsDialog.showModal());
characterSelect.addEventListener('change', () => loadCharacter(characterSelect.value));
retryModel.addEventListener('click', () => loadCharacter(characterSelect.value));

for (const button of filterButtons) {
  button.addEventListener('click', () => {
    source = button.dataset.filter;
    for (const filter of filterButtons) filter.setAttribute('aria-pressed', String(filter === button));
    renderCatalog();
  });
}
for (const button of frameButtons) {
  button.addEventListener('click', () => {
    viewer.setFraming(button.dataset.frame);
    for (const frame of frameButtons) frame.setAttribute('aria-pressed', String(frame === button));
  });
}
search.addEventListener('input', renderCatalog);
resetView.addEventListener('click', () => viewer.resetView());
clearExpression.addEventListener('click', () => updateSelection(0));
strength.addEventListener('input', () => updateSelection(Number(strength.value)));

loadCharacter(await readCharacter());
