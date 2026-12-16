FamuGesture demo
用摄像头手势玩《酒鬼女神的酒诡游戏》（PUKEY GODDESS SHOT TRICK）的对局

完整教程和常见问题：https://github.com/YuuseiP/Famusulu/blob/main/docs/deploy.md


怎么用

  1. 先把整个压缩包解压出来，不要在压缩包里直接双击。
  2. 退出游戏，双击 start.cmd。它会装好 mod、备份存档、打开游戏、启动手势识别。
  3. Windows 弹出安全提示时，点「更多信息」→「仍要运行」，或者「运行」。
  4. 黑色窗口一直留着，退出游戏后它会自己关掉。
  5. 用键盘、鼠标或手柄走到吧台开始对局，手势只在对局里有用。


手势

  二选一（上酒、改规则）  左手摇食指 = 更改          右手打响指 = 就是它了 / 接受
  选诡计卡                左手移动选卡，握拳 = 用卡    右手打响指 = 对决
  弃牌                    左手移动选卡，握拳 = 勾选    右手打响指 = 弃牌
  选杯                    左手摇食指 = 返回          右手移动选杯，握住 = 选定
  对话                    左手摇食指 = 返回          任意一只手打响指 = 下一句

  打响指：拇指按住中指指尖停一下，看到「响指就绪」再弹。
  摇食指：只竖起食指，停稳后左右摇至少三下。


快捷键

  Ctrl+Alt+P  暂停或恢复手势
  Ctrl+Alt+R  开始或停止录制（只记录手的坐标，没有画面）
  Ctrl+Alt+X  退出手势识别


设置    用记事本改 famugesture.yaml：换摄像头、降低分辨率、左右手反了
卸载    退出游戏，双击 uninstall.cmd，再删掉这个文件夹
日志    %LOCALAPPDATA%\FamuGesture\tracker.log
备份    %LOCALAPPDATA%\FamuGesture\backup

隐私    摄像头画面只在本机处理，不保存，也不会发出去。识别用的 Google MediaPipe
        会向 Google 发送性能和使用情况的统计数据，不包含画面：
        https://developers.google.com/edge/mediapipe/solutions/privacy

这是 demo 版，尚未在干净的电脑上实机验证。
UE4SS 和识别程序用到的组件的许可在 app\ue4ss-payload\ue4ss\LICENSE 和 app\licenses。
