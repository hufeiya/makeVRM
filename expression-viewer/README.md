# VRM 表情检查页

需要 Node.js 22 或更新版本。在本目录安装依赖并启动。

```bash
npm ci
npm start
```

在支持 WebGL 2 的浏览器中打开 [表情检查页](http://127.0.0.1:5188/)。页面默认读取项目中的 `deepseek/deepseek_whale_v2_ARKit52.vrm`。点选表情后可拖动权重滑块，观察角色的变化。

如已有自己的 `HatsuneMikuNT_ARKit52.vrm`，可将它放在项目根目录，并在右上角「设置」中选择「Miku（可选）」。刷新会恢复上次成功加载的人物。可选文件缺失时会回到 DeepSeek 鲸鱼。

可用 `PORT=5190 npm start` 更换端口。使用本地构建时，将 `THREE_VRM_DIR` 指向已构建且安装依赖的 three-vrm checkout，再运行 `npm start`。没有安装 npm 依赖且未设置该变量时，服务器依次查找 `~/projects/three-vrm` 和 `~/projects/mtoon/three-vrm`。
