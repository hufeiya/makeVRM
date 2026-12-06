import { createReadStream, existsSync } from 'node:fs';
import { stat } from 'node:fs/promises';
import { createServer } from 'node:http';
import { homedir } from 'node:os';
import { extname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const viewerDirectory = fileURLToPath(new URL('.', import.meta.url));
const host = '127.0.0.1';
const port = Number(process.env.PORT ?? 5188);
const projectsDirectory = join(homedir(), 'projects');
const readCheckout = directory => ({
  label: directory,
  threeDirectory: join(directory, 'node_modules', 'three'),
  vrmModule: join(directory, 'packages', 'three-vrm', 'lib', 'three-vrm.module.js'),
});
const npmRuntime = {
  label: join(viewerDirectory, 'node_modules'),
  threeDirectory: join(viewerDirectory, 'node_modules', 'three'),
  vrmModule: join(viewerDirectory, 'node_modules', '@pixiv', 'three-vrm', 'lib', 'three-vrm.module.js'),
};
const candidates = process.env.THREE_VRM_DIR
  ? [readCheckout(resolve(process.env.THREE_VRM_DIR))]
  : [
      npmRuntime,
      readCheckout(join(projectsDirectory, 'three-vrm')),
      readCheckout(join(projectsDirectory, 'mtoon', 'three-vrm')),
    ];
const runtime = candidates.find(({ vrmModule, threeDirectory }) =>
  existsSync(vrmModule) && existsSync(join(threeDirectory, 'build', 'three.module.js'))
);

if (!Number.isInteger(port) || port < 1 || port > 65535) {
  console.error('PORT 必须是 1 到 65535 之间的整数。');
  process.exit(1);
}
if (!runtime) {
  console.error('找不到 three.js 和 three-vrm。请在 expression-viewer 目录运行 npm ci，或将 THREE_VRM_DIR 指向已构建并安装依赖的本地仓库。');
  console.error(`已检查 ${candidates.map(({ label }) => label).join('、')}`);
  process.exit(1);
}

const { threeDirectory, vrmModule } = runtime;
const routes = new Map([
  ['/', join(viewerDirectory, 'index.html')],
  ['/index.html', join(viewerDirectory, 'index.html')],
  ['/style.css', join(viewerDirectory, 'style.css')],
  ['/app.js', join(viewerDirectory, 'app.js')],
  ['/viewer.js', join(viewerDirectory, 'viewer.js')],
  ['/HatsuneMikuNT_ARKit52.vrm', join(viewerDirectory, '..', 'HatsuneMikuNT_ARKit52.vrm')],
  ['/deepseek/deepseek_whale_v2_ARKit52.vrm', join(viewerDirectory, '..', 'deepseek', 'deepseek_whale_v2_ARKit52.vrm')],
  ['/deps/three/build/three.module.js', join(threeDirectory, 'build/three.module.js')],
  ['/deps/three/build/three.core.js', join(threeDirectory, 'build/three.core.js')],
  ['/deps/three/addons/loaders/GLTFLoader.js', join(threeDirectory, 'examples/jsm/loaders/GLTFLoader.js')],
  ['/deps/three/addons/controls/OrbitControls.js', join(threeDirectory, 'examples/jsm/controls/OrbitControls.js')],
  ['/deps/three/addons/utils/BufferGeometryUtils.js', join(threeDirectory, 'examples/jsm/utils/BufferGeometryUtils.js')],
  ['/deps/three-vrm/three-vrm.module.js', vrmModule],
]);
const contentTypes = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.vrm': 'model/gltf-binary',
};

function sendError(response, status, message) {
  response.writeHead(status, { 'Content-Type': 'text/plain; charset=utf-8' });
  response.end(message);
}

const server = createServer(async (request, response) => {
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    response.setHeader('Allow', 'GET, HEAD');
    return sendError(response, 405, 'Method not allowed.');
  }

  let pathname;
  try {
    pathname = new URL(request.url, `http://${host}`).pathname;
  } catch {
    return sendError(response, 400, 'Invalid URL.');
  }

  const file = routes.get(pathname);
  if (!file) return sendError(response, 404, 'Not found.');

  let info;
  try {
    info = await stat(file);
  } catch {
    return sendError(response, 404, 'File not found.');
  }
  if (!info.isFile()) return sendError(response, 404, 'File not found.');

  response.writeHead(200, {
    'Content-Type': contentTypes[extname(file)],
    'Content-Length': info.size,
    'Cache-Control': 'no-cache',
    'X-Content-Type-Options': 'nosniff',
  });
  if (request.method === 'HEAD') return response.end();

  const stream = createReadStream(file);
  stream.on('error', () => response.destroy());
  response.on('close', () => stream.destroy());
  stream.pipe(response);
});

server.on('error', (error) => {
  console.error(`无法启动表情检查页。 ${error.message}`);
  process.exitCode = 1;
});
server.listen(port, host, () => {
  console.log(`VRM 表情检查页 http://${host}:${port}/`);
  console.log(`three-vrm ${runtime.label}`);
});
