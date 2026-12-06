# 在原 VRM 上追加形态键和绑定

使用这条流程处理有一个内嵌 glTF 2 缓冲区的 VRM。它在原始 glTF 顶点索引下追加稀疏 morph target 与表情绑定，保留原始缓冲区、目标顺序、骨架、物理、材质和其他扩展。若模型使用压缩的脸部网格，或受影响的 mesh 已有 glTF 权重动画，优先用支持相应格式的 Blender 流程。

## 获取顶点域

令 `skill_dir` 为本技能目录。用检查结果中的 mesh 索引替换示例的 `0`，多个 mesh 可重复传入 `--mesh`。

```sh
python "$skill_dir/scripts/check_vrm.py" inspect Source.vrm
python "$skill_dir/scripts/build_vrm.py" extract Source.vrm face.npz --mesh 0 --targets
```

`face.npz` 存储原有 primitive 的顶点属性和可选的索引与目标。数组名如 `m0_p1__POSITION`、`m0_p1__INDICES`、`m0_p1__target4__POSITION`。`m0_p1__target4__POSITION` 是已有目标的局部坐标位移。可用 `INDICES` 查出每个 primitive 实际引用的顶点。若多个 primitive 共享一个 POSITION accessor，按可见材质和关联的面部部件考虑各 primitive 应接受的位移。保证同一曲面在切缝两侧的位移一致。

## 提供数值或复用现有目标

- 把本模型制作好的位移保存为 `authored.npz`。如 `m0_p1__eyeBlinkLeft` 指 mesh 0、primitive 1 上该通道的浮点 `N×3` POSITION 位移。可选的 `m0_p1__eyeBlinkLeft__NORMAL` 为同一顶点域中的法线位移。使用原 glTF 局部坐标和顶点顺序，以中性态为零。没有改动的 primitive 可省略，对应索引会以零位移填齐。
- 复用不同名称的现有目标时，用 `reuse.json` 指明对应关系。例如 `{"jawOpen":[{"mesh":0,"index":7,"weight":1.0}]}`。只有确认该目标确实代表相应动作时才绑定。一个通道可有多个绑定，权重用 0–1。VRM 1.0 可用 `node` 精确选择具体 mesh 实例，省略时会绑定使用该 mesh 的所有实例。
- 现有有效的同名表情沿用。若模型只有一个合适的同名 morph target 而无表情，可省略该通道数据，由脚本绑定。若有多个部件共享同名目标，先检查其含义，必要时用复用表明确选择。

```sh
python "$skill_dir/scripts/build_vrm.py" pack Source.vrm Source_ARKit52.vrm --deltas authored.npz --reuse reuse.json
python "$skill_dir/scripts/check_vrm.py" verify Source_ARKit52.vrm --source Source.vrm
```

按实际输入省略 `--deltas` 或 `--reuse`。脚本要求全部 52 个通道都有可用变形才会提交文件，并拒绝覆盖已有路径。`--source` 专门核对追加写入的原始数据前缀和原 VRM 元数据。使用 Blender 重新导出的文件应单独做语义和视觉比较。外置纹理按源文件的相对路径解析，按原目录结构管理。
