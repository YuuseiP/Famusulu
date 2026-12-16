用摄像头手势玩《酒鬼女神的酒诡游戏》（PUKEY GODDESS SHOT TRICK）的对局。打响指是同意，摇食指是更改，和主角手套的动作一样。

## 怎么用

1. 下载下面的 `{zip}`，完整解压。
2. 退出游戏，双击 `start.cmd`。

它会自己找到 Steam 里的游戏，装好 mod，备份存档，再打开游戏和手势识别。每个画面的手势、更新、卸载和常见问题见 [部署教程](https://github.com/YuuseiP/Famusulu/blob/main/docs/deploy.md)。

需要 Windows 10/11 64 位、Steam 版游戏和一个摄像头。不用装 Python 和驱动。

## 这是 demo 版

- **尚未在干净的电脑上实机验证。** 安装、重复运行和卸载脚本在模拟的 Steam 目录里测过，识别程序用录制数据和测试图片跑通过；打包版还没有接真实的摄像头和游戏试过。
- 程序没有代码签名，Windows 会弹安全提示，教程里写了怎么处理。开着「智能应用控制」的电脑用不了。
- 响指不是每次都能认出来，先按住中指、看到「响指就绪」再弹，成功率会高一些。
- 针对游戏版本 1.0.1.3088 制作，游戏更新后可能要等新版。

摄像头画面只在本机处理。识别用的 Google MediaPipe 会向 Google 发送性能和使用情况的统计数据，不包含画面（[说明](https://developers.google.com/edge/mediapipe/solutions/privacy)）。

## 校验

`{zip}`（{size} MB）的 SHA256：

```
{sha256}
```

包里带有 [RE-UE4SS v4.0.0](https://github.com/UE4SS-RE/RE-UE4SS/releases/tag/v4.0.0)（MIT）。
