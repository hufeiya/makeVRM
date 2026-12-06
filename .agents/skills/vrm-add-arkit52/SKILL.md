---
name: vrm-add-arkit52
description: 为新的或已有部分通道的 VRM 0.x 或 VRM 1.0 模型制作、复用、绑定和验证 52 个 ARKit 面部形态键，并另存为 VRM。适用于角色面捕、Perfect Sync 和 ARKit blendshape 制作请求。
---

# 给 VRM 添加 52 个 ARKit 表情

交付一个能由 ARKit 系数连续驱动的新 VRM，默认另存为 `<原文件名>_ARKit52.vrm`。保留项目中的源文件以及原版模型的骨架、材质、授权元数据、物理和原有表情。按当前模型和用户给定的目的地工作。

1. 定位用户指定的 VRM。运行 `check_vrm.py inspect` 确认版本、原有表情、脸部 primitive 和索引。检查现有的同名通道有无实际绑定和位移。已经完整有效的通道直接复用。若目标已有同名但错误的表情，在副本内修正并重新验证。
2. 阅读 [面部形态键制作参考](references/facial-authoring.md)。先观察中性脸和已有口型、眨眼，按真实的眼睑、眼球、唇缘、牙齿和舌头制作位移。只有确认顶点对应时才在模型之间转移形态键。保留细节和左右控制的独立性。准确的 52 个大小写敏感通道名见 [vrm_io.py](scripts/vrm_io.py) 中的 `CHANNELS`。
3. 根据改动选择导出方式。
   - 能在原始 glTF 顶点域计算位移时，使用 [原文件追加流程](references/append-workflow.md)，将新增目标和同名表情绑定写到新文件。用已有目标时可只添加表情绑定。
   - 需要在 Blender 内雕刻、改拓扑、制作口腔部件或修复旧通道时，用 Blender 的 VRM 插件导入副本，制作以中性态为基准的相对形态键，保持导出版本。VRM 0.x 新建同名用户表情，设 `presetName=unknown`，按 mesh 和形态键绑定，权重使用 0–100。VRM 1.0 新建 `expressions.custom` 同名表情，按 node 和形态键绑定，权重使用 0–1。关闭二值开关，清零所有新增形态键后导出。
4. 对输出运行 `check_vrm.py verify`，确认 52 个确切名称、连续权重、有效绑定和至少一处实际顶点位移。然后用 Blender 或现有的本地 VRM 查看器重新导入，按制作参考做单项和叠加检查。若经过 Blender 重新导出，另比较骨架、材质、物理、元数据和原有表情。报告验证范围和仍有局限的动作。不能凭空完成缺失的解剖动作时，列清通道与原因。

`scripts/check_vrm.py inspect INPUT.vrm` 和 `scripts/check_vrm.py verify OUTPUT.vrm` 由当前可用的 Python 3 环境运行，依赖 NumPy。数值校验确认实际位移，表情方向、闭合和穿模要靠预览检查。
