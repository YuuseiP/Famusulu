# 手部关键点模型和抖动（2026-12-13 调研）

问题：手指被挡住或出画时，MediaPipe 会猜手指位置，相邻两帧之间来回跳（「抽搐」）。

## 有没有更强的模型

| 候选 | 结论 |
| --- | --- |
| MediaPipe Hand Landmarker（现用，`hand_landmarker.task`） | 2026 年仍然只有这一个手部模型，没有更大的版本。不提供逐点置信度，只有整只手的 presence 分数和左右手分数。 |
| RTMPose 手部模型（OpenMMLab，经 rtmlib 用 ONNX Runtime 推理） | 最现实的替换候选：ONNX 格式，CPU 能跑，需要另配 RTMDet 手部检测器，不输出左右手。对遮挡的表现没有公开对比，要用实际录像和 MediaPipe 并排测。 |
| RTMW / DWPose（全身模型，含手） | 要先检测人体，对只看手的场景太重。 |
| WiLoR（CVPR 2025）、HaMeR（CVPR 2024） | 3D 手部网格重建，只有 PyTorch 版本，需要较强的 GPU；HaMeR 达不到实时。不适合打包成 exe 发给普通玩家。 |
| Ultralytics YOLO 手部关键点 | 官方没有提供训练好的手部权重，需要自己训练。 |
| SPLite Hand 等 2025 年论文 | 没有找到发布的代码和权重。 |

## 已经做的（不换模型）

- 左右手标签：MediaPipe 文档写明，输入水平镜像的画面会让左右手结果反过来（HandLandmarkerResult：「Passing a horizontally mirrored image will invert these outputs」）。识别程序先镜像再检测，所以把标签反转回来（`vision.user_hand_label`）。
- 手指防抽搐门控（`famu_gesture/guard.py`，在 One Euro 平滑之前）：在以手为中心的世界坐标里，某根手指 1 帧内移动超过 2 m/s，或者骨长和这只手平时的长度差超过 35%，就保持上一帧的形状，最多 0.2 秒；持续更久的变化视为真实动作，放行。理由：One Euro 遇到跳变时，速度估计会变大，反而会跟着跳。
- 摄像头从 640×480 升到 1280×720（开发机的摄像头实测 30 fps），手部区域的像素更多。720p 下检测中位数 10 ms。

## 来源

- MediaPipe Hand Landmarker 指南：https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker
- HandLandmarkerResult（左右手和镜像）：https://developers.google.com/edge/api/mediapipe/python/mp/tasks/vision/HandLandmarkerResult
- rtmlib：https://github.com/Tau-J/rtmlib
- RTMW：https://arxiv.org/abs/2407.08634
- WiLoR：https://github.com/rolpotamias/WiLoR
- HaMeR：https://github.com/geopavlakos/hamer
- Ultralytics 手部关键点数据集：https://docs.ultralytics.com/datasets/pose/hand-keypoints
