# 按模型制作 ARKit 形态键

以模型的中性姿势为基准。权重从 0 到 1，顶点位移通常可线性叠加。Left 和 Right 始终按角色自身的左右命名。先核对面朝方向和两眼骨骼的位置，再在正面渲染中验证单侧闭眼。表中 `{Side}` 展开成 `Left` 或 `Right`。准确的通道名及定义见 Apple 文档，雕刻时可参考示范照片。 [Apple ARKit BlendShapeLocation](https://developer.apple.com/documentation/arkit/arfaceanchor/blendshapelocation) · [Pooya Deperson / Melinda Ozel 表情指南](https://pooyadeperson.com/the-ultimate-guide-to-creating-arkits-52-facial-blendshapes/)

## 选择现有素材和制作方法

- 打开模型并在中性态查看正面、四分之三侧面和侧面。用已有口型和眨眼通道找出唇缘、眼睑缘和形变影响范围。检查网格对象、材质、连通片、皮肤权重及所用顶点索引，分别定位皮肤、眉毛、睫毛、虹膜、眼球、上下牙、口腔和舌头。确定这些部件所在的 mesh / primitive 后再编写选区。发帘遮挡时可在临时预览里隐藏。
- 已有 ARKit 目标时，检查是否存在有效的 VRM 表情绑定及可见形变。若只有 morph target，确认内容后可给它新增同名表情绑定。有合适的原生目标时也可复用其位移。例如 VRoid 的单眼闭合和作者制作的日语口型可分别提供闭眼、开唇与前突的参考。先预览，再按动作拆分对称或混合表情，避免把整张笑脸复用为单侧嘴角动作。
- 对拓扑相同且顶点对应已确认的模型，可转移位移并重新检查方向和幅度。对新拓扑，在 Blender 相对形态键上雕刻，或在原始网格局部坐标中用顶点组、现有形态键权重或地标构建平滑位移场。地标包括眼角、上下眼睑、嘴角、上下唇环和下巴。用眼距或嘴宽等本模型尺度校准，沿网格做平滑衰减。闭合时上下唇缘的位置可能重合，但属于不同的顶点环，宜根据连通性或张嘴位移区分。UV / 法线 / 材质分缝造成的同表面重复顶点应共享位移，睫毛和眉片跟随对应皮肤。保护远处顶点、发饰和衣服。
- 若用骨骼试做眼球或下巴动作，将选定姿态的几何变化烘焙为相对中性网格的位移，再清除试做骨骼姿态。单独的眼骨控制可用于原有 VRM 视线预设，新增 ARKit 视线要以调用方可触发的目标形式交付。计算位移时使用导出前后对应的顶点顺序。若把 Blender 中雕刻的形态键写回原 VRM，先验证 Blender 导入曾做过的坐标轴转换、对象变换及顶点拆分 / 合并，或直接以原始 glTF primitive 为索引构建位移。
- 若嘴部只有实心外壳，或舌头只画在贴图上，真正的开口或吐舌需要编辑基础网格。必要时在副本中建口腔和带合适皮肤权重的舌头，把中性状态藏在口内，再绑定目标。若受模型或当前范围限制，列明无法完成的通道和所缺部件；交付前据实区分实作通道与近似通道。

## 按动作雕刻

| 位置 | 通道 | 权重达到 1 时应看到的动作 |
| --- | --- | --- |
| 眉 | `browDown{Side}`、`browOuterUp{Side}`、`browInnerUp` | 压低单侧眉毛并可略向眉间收拢；抬高单侧眉尾；同时抬高两眉的内端。结合预览检查眉形衔接。 |
| 眼 | `eyeBlink{Side}`、`eyeSquint{Side}`、`eyeWide{Side}` | 单眼闭合时上下睑在眼球外相接，睫毛贴住边缘；眯眼主要抬下睑并略降上睑；睁大主要提升上睑。保持眼角稳定。 |
| 视线 | `eyeLookDown{Side}`、`eyeLookIn{Side}`、`eyeLookOut{Side}`、`eyeLookUp{Side}` | 围绕单侧眼球中心转动眼球或虹膜层，带动可移动的眼部层和适量眼睑跟随。In 朝鼻梁，Out 朝太阳穴。 |
| 脸颊 | `cheekPuff`、`cheekSquint{Side}` | 双颊向外鼓起；单侧眼下脸颊上提，与局部下睑相接。 |
| 鼻 | `noseSneer{Side}` | 抬单侧鼻翼和鼻孔周围，可有轻微的同侧上唇跟随。 |
| 下颌 | `jawOpen`、`jawForward`、`jawLeft`、`jawRight` | 绕颌关节张开，或沿指定方向移动下颌。下唇、下巴、下牙和口腔下部协调移动，上牙与上颌保持相对稳定。 |
| 双唇 | `mouthClose`、`mouthFunnel`、`mouthPucker`、`mouthLeft`、`mouthRight` | 嘴唇合拢同时保留下颌姿势；前突成开口圆唇；收拢前突成闭口噘嘴；整组双唇向角色指定侧偏移。 |
| 嘴角 | `mouthSmile{Side}`、`mouthFrown{Side}`、`mouthDimple{Side}`、`mouthStretch{Side}` | 上提并向外牵拉；下压；向内后方牵拉并略凹；主要向外水平牵拉。各自保持另一侧稳定。 |
| 唇缘 | `mouthRollLower`、`mouthRollUpper`、`mouthShrugLower`、`mouthShrugUpper` | 相应唇缘向口腔内卷；相应唇缘推出，按模型结构可略抬高。 |
| 单侧唇 | `mouthPress{Side}`、`mouthLowerDown{Side}`、`mouthUpperUp{Side}` | 单侧下唇向上压紧并收窄唇缘；单侧下唇向下；单侧上唇向上。 |
| 舌头 | `tongueOut` | 将舌身从口腔内向前伸出，舌根保留锚定。给伸出路径留空间，并与适度张嘴叠加检查。 |

## 检查实际变形

- 在 Blender 或 VRM 查看器里以 0、0.5、1 检查表情的过渡和极限姿态。正面看左右、眉眼和嘴角，四分之三侧面看拱起和唇缘，侧面看鼓腮、下颌前移、噘嘴和伸舌。检查穿模、露缝、硬折、眼白或口腔漏空和牙齿跟随。若渲染中材质异常，先用同一视角对照原模型及原表情，并用另一个支持 VRM 材质的查看方式确认。
- 混合检查 `jawOpen + mouthClose` 是否保留降低的下巴并闭合双唇、`jawOpen + tongueOut` 是否沿双唇间隙伸出、双侧 `mouthSmile` 是否在中线平顺、闭眼叠加视线是否露出虹膜。看向角色左侧时，同时激活 `eyeLookOutLeft` 和 `eyeLookInRight`。看向角色右侧时交换 In 与 Out。
- 在最终 VRM 中检查各通道的形态键绑定和实际顶点位移。重新导入确认中性状态可恢复，已有口型、眨眼以及身体、骨架和材质可用。记录实测查看器、简化的动作和仍需调整的变形。
