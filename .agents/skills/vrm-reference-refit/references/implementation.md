# 直接编辑与预览

以下命令从技能目录运行，或使用对应脚本的绝对路径。在独立工作目录放制作脚本、中间网格和预览。

## 读取与直接编辑

`python scripts/vrm_edit.py INPUT.vrm` 或 `python scripts/vrm_edit.py REFERENCE.glb` 生成 JSON 模型清单。导入 `vrm_edit.Glb` 可使用单内嵌缓冲区的 GLB 编辑工具，依赖 Python 3 和 NumPy。

- `Glb.load(path)` 读取文档及二进制区。用 `accessor(index)` 获取原始值，`accessor(index, normalize=True)` 按 glTF 规则归一化整数属性。该助手支持常见交错及稀疏 accessor。压缩几何应先通过支持其压缩格式的工具解码。
- 用 `add_accessor(...)` 追加二进制顶点或索引，用 `replace_image(index, encoded_bytes)` 更新原内嵌 PNG/JPEG，并保留原图片的引用。服装和表皮共享顶点属性时，只为目标 primitive 创建专用副本。
- 用 `triangle_primitive(...)` 生成 glTF primitive，`attach_rigid(...)` 将世界空间静态部件变换到指定骨骼的局部空间。需要皮肤时，`attach_skinned(...)` 以静止世界坐标和指定骨骼创建独立皮肤和逆绑定矩阵。按当前 VRM 版本补齐材质、物理与可见性扩展。VRM 0.x 新增材质时同时检查 `extensions.VRM.materialProperties` 与 glTF 材质索引的对应关系。
- `save_as(path)` 将结果写入新文件。保持原网格、节点和形态键索引稳定。VRM 0.x 表情常按 mesh 索引绑定，VRM 1.0 按 node 索引绑定，两者的弹簧骨和第一人称结构也不同。制作后核对原引用，普通 GLB 查看器主要用于核对几何和纹理。

## 本地预览

```bash
THREE_VRM_DIR=/path/to/built/three-vrm node scripts/render_model.mjs INPUT.vrm PREVIEW.png
```

同一命令也接受内嵌资源的普通 `.glb`。脚本输出正面、四分之三侧面、背面和细节 PNG，并在终端打印取景参数。需要 Node.js 22+ 和 Chrome 或 Chromium，可设 `CHROME_BIN` 指定浏览器。`THREE_VRM_DIR` 可指向构建好的 three-vrm 源码目录，也可指向同时装有 `three` 和 `@pixiv/three-vrm` 的 npm 目录（例如运行过 `npm ci` 的 `expression-viewer/`）。只看 GLB 时可将变量指到本地 `three` 包。脚本通过本机回环地址提供文件和解码器。

- 对前后两版传入同一组 `--center=X,Y,Z --frame-height=H` 和相同姿势，避免尾巴、裙摆等边界变化触发自动缩放。细节可传 `--detail-center=X,Y,Z --detail-height=H`。
- 需要放下 VRM 的 T 姿态手臂时可用 `--pose relaxed`，只改变预览。GLB 默认以 +Z 为正面，可用 `--front-degrees=N` 对齐镜头。
- 用 `--expression=blink` 或 `--expression=aa` 输出单个已有表情的四视图，名称以该模型为准。配件摆动和多关节动作可在交互查看器检查。
- 缺少本地依赖时，复用项目的查看器，或用已配置对应 VRM 导入插件的 Blender。核对动作和表情需使用支持 VRM 的环境。

## 验证

VRM 二进制比较器面向保留原索引的直接编辑，仅依赖 Python 3。允许有意改变的 primitive，用示例 `python scripts/vrm_check.py BASE.vrm OUTPUT.vrm --allow-primitive 1:2`，也可按实际范围重复指定。衣服和人体共用 mesh 时，优先只放行目标 primitive。模型通过结构比较后，用运行预览确认绑定效果和视觉质量。若用户要求改动骨骼、表情或比例，以其需求为验收目标并单列差异。
