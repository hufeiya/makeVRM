#!/usr/bin/env node
import { spawn } from 'node:child_process';
import { constants, createReadStream } from 'node:fs';
import { access, lstat, mkdtemp, readFile, realpath, rm, stat, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { basename, delimiter, dirname, extname, join, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { setTimeout as delay } from 'node:timers/promises';

const usage = `Usage: node render_model.mjs INPUT.vrm|INPUT.glb OUTPUT.png [options]

  --pose rest|relaxed       Use a T-to-A preview pose for VRM (default: rest).
  --expression NAME         Preview one existing VRM expression at full weight.
  --front-degrees N         Camera yaw from the +Z front (default: 0).
  --center X,Y,Z            Shared body view target in world coordinates.
  --frame-height N          Shared body framing height in world units.
  --detail-center X,Y,Z     Close-up view target in world coordinates.
  --detail-height N         Close-up framing height in world units.

Requires Node.js 22+, Chrome or Chromium, and a compatible local three.js/three-vrm build.
Set THREE_VRM_DIR to a directory containing either a built three-vrm checkout
with node_modules/three and packages/three-vrm/lib, or with both packages under
node_modules. For GLB only, the standalone three npm package directory works too.
CHROME_BIN optionally selects the Chrome executable. The output must be a new file.
`;

function placement(values, key, length, positive = false) {
  if (values[key] === undefined) return undefined;
  const fields = values[key].split(',');
  const numbers = fields.map(Number);
  if (fields.length !== length || fields.some(value => !value.trim()) ||
      numbers.some(value => !Number.isFinite(value) || (positive && value <= 0))) {
    throw new Error(`Invalid --${key}: ${values[key]}`);
  }
  return length === 1 ? numbers[0] : numbers;
}

async function firstReadable(candidates, mode = constants.R_OK) {
  for (const path of candidates) {
    if (!path) continue;
    try {
      await access(path, mode);
      if ((await stat(path)).isFile()) return await realpath(path);
    } catch {
      // Try the next local candidate.
    }
  }
  return undefined;
}

async function findLibraries(type) {
  const directory = resolve(process.env.THREE_VRM_DIR || process.cwd());
  const threeFile = await firstReadable([
    join(directory, 'node_modules/three/build/three.module.js'),
    join(directory, 'build/three.module.js'),
  ]);
  const vrmFile = await firstReadable([
    join(directory, 'packages/three-vrm/lib/three-vrm.module.js'),
    join(directory, 'node_modules/@pixiv/three-vrm/lib/three-vrm.module.js'),
  ]);
  if (!threeFile || (type === 'vrm' && !vrmFile)) {
    throw new Error(`Could not locate the required local builds under ${directory}. Set THREE_VRM_DIR. See --help for the supported directory layouts.`);
  }
  return { threeDirectory: dirname(dirname(threeFile)), vrmFile };
}

async function findBrowser() {
  const executableNames = ['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'chrome.exe', 'msedge.exe'];
  const candidates = process.env.CHROME_BIN ? [resolve(process.env.CHROME_BIN)] : [
    ...((process.env.PATH || '').split(delimiter).filter(Boolean).flatMap(directory =>
      executableNames.map(executable => join(directory, executable)))),
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Chromium.app/Contents/MacOS/Chromium',
    ...[process.env.ProgramFiles, process.env['ProgramFiles(x86)'], process.env.LOCALAPPDATA]
      .filter(Boolean).map(directory => join(directory, 'Google/Chrome/Application/chrome.exe')),
  ];
  const browser = await firstReadable(candidates, constants.X_OK);
  if (!browser) throw new Error('Chrome or Chromium could not be found. Set CHROME_BIN to its executable path.');
  return browser;
}

function startServer(input, threeDirectory, vrmFile) {
  const page = fileURLToPath(new URL('./preview.html', import.meta.url));
  const mime = new Map([['.html', 'text/html; charset=utf-8'], ['.js', 'text/javascript; charset=utf-8'],
    ['.wasm', 'application/wasm'], ['.vrm', 'model/gltf-binary'], ['.glb', 'model/gltf-binary']]);
  const csp = "default-src 'none'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; style-src 'unsafe-inline'; " +
    "connect-src 'self' blob: data:; img-src 'self' blob: data:; worker-src 'self' blob:; object-src 'none'; base-uri 'none'";
  return createServer(async (request, response) => {
    if (!['GET', 'HEAD'].includes(request.method)) return response.writeHead(405).end();
    try {
      const path = decodeURIComponent(new URL(request.url, 'http://127.0.0.1').pathname);
      let filename;
      if (path === '/') filename = page;
      else if (path === '/model') filename = input;
      else if (path === '/three-vrm.js') filename = vrmFile;
      else if (/^\/three\/(build|examples\/jsm)\/.+\.(js|wasm)$/.test(path)) {
        const candidate = await realpath(resolve(threeDirectory, path.slice('/three/'.length)));
        if (candidate.startsWith(`${threeDirectory}${sep}`)) filename = candidate;
      }
      if (!filename) return response.writeHead(404).end();
      const info = await stat(filename);
      if (!info.isFile()) return response.writeHead(404).end();
      response.writeHead(200, { 'Content-Type': mime.get(extname(filename).toLowerCase()),
        'Content-Length': info.size, 'Content-Security-Policy': csp, 'X-Content-Type-Options': 'nosniff' });
      if (request.method === 'HEAD') return response.end();
      const stream = createReadStream(filename);
      stream.on('error', error => response.destroy(error));
      stream.pipe(response);
    } catch {
      response.writeHead(404).end();
    }
  });
}

async function until(check, timeout, message) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    const result = await check();
    if (result) return result;
    await delay(150);
  }
  throw new Error(message);
}

async function connectToPage(port) {
  const endpoints = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const endpoint = endpoints.find(target => target.type === 'page');
  if (!endpoint) throw new Error('Could not find the local Chromium preview page.');
  const socket = new WebSocket(endpoint.webSocketDebuggerUrl);
  const pending = new Map();
  let sequence = 0;
  socket.addEventListener('message', ({ data }) => {
    const message = JSON.parse(data);
    const entry = pending.get(message.id);
    if (entry) entry(message);
  });
  await new Promise((accept, reject) => {
    const timer = setTimeout(() => { socket.close(); reject(new Error('Chromium connection timed out.')); }, 10000);
    socket.addEventListener('open', () => { clearTimeout(timer); accept(); }, { once: true });
    socket.addEventListener('error', () => { clearTimeout(timer); reject(new Error('Could not connect to Chromium.')); }, { once: true });
  });
  return {
    close: () => socket.close(),
    call: (method, params = {}) => new Promise((accept, reject) => {
      const id = ++sequence;
      const timer = setTimeout(() => { pending.delete(id); reject(new Error(`Chromium command timed out: ${method}.`)); }, 25000);
      pending.set(id, message => {
        clearTimeout(timer);
        pending.delete(id);
        if (message.error) reject(new Error(`${method}: ${message.error.message}`));
        else accept(message.result);
      });
      socket.send(JSON.stringify({ id, method, params }));
    }),
  };
}

async function run() {
  const { values, positionals } = parseArgs({ allowPositionals: true, options: {
    help: { type: 'boolean', short: 'h' }, pose: { type: 'string', default: 'rest' }, expression: { type: 'string' },
    'front-degrees': { type: 'string' }, center: { type: 'string' }, 'frame-height': { type: 'string' },
    'detail-center': { type: 'string' }, 'detail-height': { type: 'string' },
  } });
  if (values.help) { console.log(usage); return; }
  if (positionals.length !== 2) throw new Error(usage);
  if (typeof WebSocket !== 'function') throw new Error('Node.js 22 or later is required.');
  const [input, output] = positionals.map(path => resolve(path));
  const type = extname(input).toLowerCase().slice(1);
  if (!['vrm', 'glb'].includes(type) || extname(output).toLowerCase() !== '.png') throw new Error(usage);
  if (!['rest', 'relaxed'].includes(values.pose) || (type === 'glb' && values.pose !== 'rest')) {
    throw new Error('--pose relaxed is available for VRM input. Valid poses are rest and relaxed.');
  }
  const expression = values.expression?.trim();
  if (values.expression !== undefined && (!expression || type !== 'vrm')) {
    throw new Error('--expression needs an existing expression name and a VRM input.');
  }
  if (!await firstReadable([input])) throw new Error(`Cannot read input model: ${input}`);
  const outputExists = await lstat(output).then(() => true, error => {
    if (error.code === 'ENOENT') return false;
    throw error;
  });
  if (outputExists) throw new Error(`Choose a new PNG path. The output already exists: ${output}`);
  const settings = { type, pose: values.pose, expression, front: placement(values, 'front-degrees', 1) ?? 0,
    center: placement(values, 'center', 3), frameHeight: placement(values, 'frame-height', 1, true),
    detailCenter: placement(values, 'detail-center', 3), detailHeight: placement(values, 'detail-height', 1, true) };
  const [libraries, executable] = await Promise.all([findLibraries(type), findBrowser()]);
  const profile = await mkdtemp(join(tmpdir(), 'vrm-preview-'));
  const server = startServer(input, libraries.threeDirectory, libraries.vrmFile);
  let browser, client, browserError;
  let diagnostic = '';
  try {
    await new Promise((accept, reject) => {
      server.once('error', reject);
      server.listen(0, '127.0.0.1', accept);
    });
    const args = ['--headless=new', '--remote-debugging-port=0', '--no-first-run', '--no-default-browser-check',
      '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--disable-dev-shm-usage',
      '--disable-background-networking', `--user-data-dir=${profile}`, 'about:blank'];
    if (process.env.VRM_PREVIEW_NO_SANDBOX === '1') args.unshift('--no-sandbox');
    browser = spawn(executable, args, { stdio: ['ignore', 'ignore', 'pipe'] });
    browser.once('error', error => { browserError = error; });
    browser.stderr.on('data', bytes => { diagnostic = (diagnostic + bytes).slice(-2400); });
    const port = await until(async () => {
      if (browserError) throw browserError;
      if (browser.exitCode !== null) throw new Error(`Chromium stopped at startup.\n${diagnostic.trim()}`);
      try { return (await readFile(join(profile, 'DevToolsActivePort'), 'utf8')).split('\n')[0]; }
      catch { return undefined; }
    }, 12000, 'Chromium did not open a debugging port.');
    client = await connectToPage(port);
    await client.call('Emulation.setDeviceMetricsOverride', { width: 1760, height: 620, deviceScaleFactor: 1, mobile: false });
    const url = new URL(`http://127.0.0.1:${server.address().port}/`);
    url.searchParams.set('settings', JSON.stringify(settings));
    await client.call('Page.navigate', { url: url.toString() });
    const status = await until(async () => {
      const { result } = await client.call('Runtime.evaluate', {
        expression: 'window.previewStatus ?? null', returnByValue: true,
      });
      return result.value;
    }, 120000, 'Rendering did not finish within two minutes. Check local WebGL, model size, and build compatibility.');
    if (status.error) throw new Error(status.error);
    const preview = await client.call('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
    await writeFile(output, Buffer.from(preview.data, 'base64'), { flag: 'wx' });
    console.log(JSON.stringify({ input: basename(input), output, ...status }, null, 2));
  } finally {
    client?.close();
    browser?.kill();
    server.close();
    server.closeAllConnections();
    await delay(250);
    await rm(profile, { recursive: true, force: true, maxRetries: 3 });
  }
}

run().catch(error => { console.error(error.message); process.exitCode = 1; });
