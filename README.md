# makeVRM

[简体中文](#简体中文) · [English](#english)

## 简体中文

从一张角色参考图出发，用两个 Codex 技能制作带有 52 个 ARKit 表情通道的 VRM 角色。仓库包含 DeepSeek 鲸鱼示例、两个技能和一个浏览器表情检查器。

<img src="deepseek/deepseek.png" alt="DeepSeek 鲸鱼角色参考图 / DeepSeek whale character reference" height="300">

[VRM](https://vrm.dev/en/vrm/vrm_about/) 是基于 glTF 的人形 3D 角色格式。模型可携带人形骨骼和表情映射，供支持 VRM 的应用读取。[ARKit 表情通道](https://developer.apple.com/documentation/arkit/arfaceanchor/blendshapes) 把动作拆成可组合的系数，例如左眼眨眼和张嘴。每个系数从 0（中性）到 1（最大幅度）连续变化。

### 从一张图到可面捕的 VRM

1. **准备素材。** 在 [VRoid Studio](https://vroid.com/en/studio) 参照角色图捏一个底稿并导出 `.vrm`，用 [腾讯混元 3D Studio](https://3d.hunyuan.tencent.com/studio/creation/model/high) 从同一张图生成参考 `.glb`（本示例免费生成）。底稿提供骨骼和已有表情，GLB 用来观察衣服、发饰等部件的立体造型。
2. **改造外观。** 把角色图、底稿 VRM 和参考 GLB 交给 [`vrm-reference-refit`](.agents/skills/vrm-reference-refit/SKILL.md)。它沿用底稿的骨骼和已有表情，按参考制作并绑定造型部件，另存改造后的 VRM。
3. **添加面捕通道。** 用 [`vrm-add-arkit52`](.agents/skills/vrm-add-arkit52/SKILL.md) 给改造后的 VRM 制作或复用面部形态键，绑定并验证 52 个通道，另存为 `*_ARKit52.vrm`。已有满意的 VRM 时，可以直接从这一步开始。

### 在 Codex 中使用

克隆仓库后，从项目根目录打开 Codex。两个技能存放在 [`.agents/skills/`](.agents/skills)，Codex 可在项目内加载它们。需要细调拓扑、蒙皮或面部形变时，可按技能说明使用 Blender 和 VRM 插件。[Codex 技能文档](https://learn.chatgpt.com/docs/build-skills)

```bash
git clone https://github.com/hufeiya/makeVRM.git
cd makeVRM
python3 -m venv .venv
source .venv/bin/activate
python -m pip install numpy
```

可以分别向 Codex 提出这两条请求。

> 用 $vrm-reference-refit，根据角色参考图和参考 GLB 改造底稿 VRM，保留原骨骼和已有表情。

> 用 $vrm-add-arkit52 给上一步的 VRM 补齐 52 个 ARKit 通道，逐项验证后另存成品。

### 预览和验证

使用 Node.js 22 或更新版本启动 [表情检查器](expression-viewer/README.md)，在支持 WebGL 2 的浏览器里打开 [本地预览](http://127.0.0.1:5188/)。选中 `jawOpen` 或 `eyeBlinkLeft` 后，可以拖动滑块观察形变。实时面捕需要在支持相应 ARKit 通道的应用中运行。

```bash
npm --prefix expression-viewer ci
npm --prefix expression-viewer start
```

在仓库根目录运行以下命令，检查示例的 52 个通道是否具有绑定和有效位移，同时校验追加写入是否保留原始数据。

```bash
python .agents/skills/vrm-add-arkit52/scripts/check_vrm.py verify \
  deepseek/deepseek_whale_v2_ARKit52.vrm \
  --source deepseek/deepseek_whale_v2.vrm
```

### 示例文件

| 文件 | 用途 |
| --- | --- |
| [`deepseek.png`](deepseek/deepseek.png) | 一张起始角色图 |
| [`deepseek.glb`](deepseek/deepseek.glb) | 混元 3D 生成的三维造型参考 |
| [`deepseek.vrm`](deepseek/deepseek.vrm) | VRoid Studio 制作的底稿 |
| [`deepseek_whale.vrm`](deepseek/deepseek_whale.vrm) 和 [`deepseek_whale_v2.vrm`](deepseek/deepseek_whale_v2.vrm) | 两版外观改造结果 |
| [`deepseek_whale_v2_ARKit52.vrm`](deepseek/deepseek_whale_v2_ARKit52.vrm) | 绑定 52 个表情通道的成品 |

项目代码和技能采用 [Apache-2.0](LICENSE)。示例素材的使用遵循各自的素材授权，VRM 文件保留了作者署名和原始使用条件。

## English

Start with one character image and use two Codex skills to build a VRM avatar with 52 ARKit face-tracking channels. The repository includes the DeepSeek whale example, both skills, and a browser-based expression viewer.

[VRM](https://vrm.dev/en/vrm/vrm_about/) is a glTF-based format for humanoid 3D avatars. Compatible apps can read the model's humanoid rig and expression mappings. [ARKit blend shape coefficients](https://developer.apple.com/documentation/arkit/arfaceanchor/blendshapes) describe individual actions, such as blinking the left eye or opening the jaw. Each coefficient ranges continuously from 0 (neutral) to 1 (maximum movement), and several can drive the face at once.

### From one image to a face-tracking avatar

1. **Prepare the inputs.** Use the character image to sculpt a base avatar in [VRoid Studio](https://vroid.com/en/studio) and export a `.vrm`. Generate a reference `.glb` from the same image in [Tencent Hunyuan 3D Studio](https://3d.hunyuan.tencent.com/studio/creation/model/high). For the example, this generation was free. The base provides the rig and existing expressions. The GLB shows the character's clothing and accessories from other angles.
2. **Refit the avatar.** Give the image, base VRM, and reference GLB to [`vrm-reference-refit`](.agents/skills/vrm-reference-refit/SKILL.md). The workflow builds and binds the required parts around the base avatar, keeps the original rig and expressions, and saves a new VRM.
3. **Add face tracking.** Run [`vrm-add-arkit52`](.agents/skills/vrm-add-arkit52/SKILL.md) on the refitted model to create or reuse facial morph targets, bind and verify the 52 channels, and save `*_ARKit52.vrm`. Start here if you already have a base avatar you like.

### Use the skills in Codex

Clone the repository and open its root directory in Codex. The two skills are available under [`.agents/skills/`](.agents/skills). For work that needs detailed topology, skin weights, or facial edits, the skill guides also describe a Blender workflow with the VRM add-on. [Codex skills documentation](https://learn.chatgpt.com/docs/build-skills)

```bash
git clone https://github.com/hufeiya/makeVRM.git
cd makeVRM
python3 -m venv .venv
source .venv/bin/activate
python -m pip install numpy
```

Example prompts to send to Codex in order.

> Use $vrm-reference-refit to refit the base VRM from my character image and reference GLB. Keep its original rig and expressions.

> Use $vrm-add-arkit52 to complete and verify the 52 ARKit channels on the refitted VRM, then save a new file.

### Preview and validate

Start the [expression viewer](expression-viewer/README.md) with Node.js 22 or later and open the [local preview](http://127.0.0.1:5188/) in a WebGL 2 browser. Select `jawOpen` or `eyeBlinkLeft` and move the slider to inspect the deformation. Live face tracking requires an app that supports the corresponding ARKit channels.

```bash
npm --prefix expression-viewer ci
npm --prefix expression-viewer start
```

From the repository root, run the following command to verify that all 52 channels are bound and deform the example mesh, and that the original payload is preserved.

```bash
python .agents/skills/vrm-add-arkit52/scripts/check_vrm.py verify \
  deepseek/deepseek_whale_v2_ARKit52.vrm \
  --source deepseek/deepseek_whale_v2.vrm
```

### Example files

| File | Purpose |
| --- | --- |
| [`deepseek.png`](deepseek/deepseek.png) | Starting character image |
| [`deepseek.glb`](deepseek/deepseek.glb) | 3D reference generated with Hunyuan 3D |
| [`deepseek.vrm`](deepseek/deepseek.vrm) | Base avatar made in VRoid Studio |
| [`deepseek_whale.vrm`](deepseek/deepseek_whale.vrm) and [`deepseek_whale_v2.vrm`](deepseek/deepseek_whale_v2.vrm) | Two appearance revisions |
| [`deepseek_whale_v2_ARKit52.vrm`](deepseek/deepseek_whale_v2_ARKit52.vrm) | Finished avatar with 52 expression bindings |

The project code and skills are licensed under [Apache-2.0](LICENSE). The example assets follow their respective usage terms. The VRM files retain their original attribution and embedded permissions.
