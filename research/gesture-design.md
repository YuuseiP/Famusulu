# 摄像头手势驱动对局：设计说明

## 目标

玩家解压一个压缩包、双击一个文件就能用：不装 Python、不装驱动、不手动配置。
因此不用虚拟手柄（ViGEmBus 是内核驱动），改为在游戏内部操作游戏自己的界面，加上发给游戏窗口的按键消息。

## 已查证的前提

- RE-UE4SS v4.0.0 能注入本游戏（UE 5.8），Lua mod 可用，对象和 `.usmap` 都能导出。
- 游戏存在 `EnhancedInputSubsystemInterface:InjectInputForAction` / `InjectInputVectorForAction`，可在游戏内部直接触发输入动作。
- 对局输入动作（标题画面已加载）：`/Game/Bacchus/Gameplay/Input/IA_Interact`、`IA_Select_Up/Down/Left/Right`、
  `IA_Look`、`IA_LookGamepad`、`IA_MouseMove`、`IA_Move`、`IA_Common_Next`、`IA_OpenSettingMenu`；
  映射上下文 `IMC_Common / IMC_MainGame / IMC_Menu / IMC_Search / IMC_SettingMenu`。
- 菜单与对话（UINavigation 插件）同样走 Enhanced Input：`/UINavigation/Input/IA_MenuSelect`、`IA_MenuReturn`、
  `IA_MenuUp/Down/Left/Right`、`IA_MenuNext/Previous`，上下文 `IC_UINav`。
- 手柄默认绑定（`xbox_controller.vdf`）：A = Interact，B = Back，十字键 = 上下左右，右摇杆 = Camera，Start = Menu，LB / RB = 切页。
- 主角双手是预渲染 2D 动画（`T2DArray_Player_*`、`Movie/Player/T_PLAYER_*.mp4`），由游戏流程触发播放，无法逐指驱动。

## 实测结论（2026-12-13 12:10）

| 通道 | 做法 | 覆盖 | 结果 |
| --- | --- | --- | --- |
| 按键消息 | 识别程序对 `UnrealWindow` 投递 `WM_KEYDOWN / WM_KEYUP`（`PostMessage`） | 菜单（UINavigation 自己读 Slate 按键）、对局按键动作 | 标题菜单高亮下移 ✅；探索模式按住 D 平移 ✅；游戏窗口在后台也生效 |
| 游戏内注入 | Lua mod 调 `InjectInputVectorForAction` | 对局里的 Enhanced Input 动作，含视角这类连续量 | 探索模式注入 `IA_Look` 视角转动 ✅；对标题菜单无效（UINav 不走动作事件） |

实测键位（运行时从 IMC 读出）：
- Search：`IA_Move` = WASD / 方向键，`IA_Interact` = E / 空格 / 回车，`IA_Look` = 鼠标。
- MainGame：只有 `IA_Look`（鼠标 / 右摇杆）和 `IA_Interact`（空格 / 回车 / A）。
- Common：`IA_Select_*` = WASD / 方向键，`IA_Common_Next` = 左键 / 空格 / 回车。
- Menu / UINav：确认 = 回车 / 空格，返回 = Esc / Tab，切页 = Q / E。
- SettingMenu：`IA_OpenSettingMenu` = Esc / O。
- 空格同时绑在 Interact、Common_Next、MenuSelect 上，所以「确认」一律投递空格即可。

于是分成两层：
- **识别程序**：认手势，决定做什么，按键类操作走按键消息，不需要焦点。
- **mod**：告诉识别程序现在是哪个画面，把焦点移到手势对应的选项上。mod 不在线时识别程序什么都不发。

## 架构

```
游戏进程                                         识别程序（由 start.cmd 启动，随游戏退出）
UE4SS ─ FamuGesture mod (Lua)                    FamuGestureTracker.exe（PyInstaller 打包，含模型）
  ├ 每帧读命令文件 ◄──── 移焦点、选杯、选卡 ─────── 摄像头 → MediaPipe 双手 21 点 → 防抽搐 → One Euro 滤波
  ├ 游戏线程里移动焦点 / 选杯 / 按下选项             → 手势判定（每个画面只看用得到的手势）
  └ 画面变化时写状态文件 ──── 当前画面、手牌数 ───► → 按当前画面把手势翻译成操作
游戏窗口 ◄────────────── 确认键（空格）等按键消息 ── └ 透明浮层显示识别结果
```

- 不需要驱动，游戏窗口没有焦点也生效，不和真实键鼠冲突。
- 通信用 `%TEMP%` 下的两个文件（UE4SS 的 Lua 没有网络库）：识别程序往 `famugesture_cmd.txt` 追加带序号的命令行；
  mod 把画面和心跳写进 `famugesture_state.txt`。协议写在 `mods/FamuGesture/Scripts/main.lua` 开头。
- 识别程序只由启动脚本拉起。mod 也能自己拉起 `<mod 目录>\tracker\FamuGestureTracker.exe`，发布包不往那里放文件：
  这样不必往游戏目录复制两百多 MB，玩家不想用手势、直接从 Steam 开游戏时摄像头也不会打开。

## 手势映射（照抄局内主角手套）

规则：只有和游戏里主角手套动画**相同的姿势**才触发。张开、举手、放下、随手握拳都不触发。

手套动画来源：`Content/Bacchus/Art/Character/Player/Media/`，可以用 CUE4Parse.CLI 解出（见 [README](README.md#工具)）。

| 手套动画 | 姿势 | 游戏里什么时候播 |
| --- | --- | --- |
| `T2DArray_Choise_No`（6 帧） | 只伸食指、其余握起，左右摇（「不行」） | 二选一时左手「更改」 |
| `T2DArray_Choise_Yes`（5 帧） | 打响指：拇指压中指蓄力 → 中指弹进掌心 | 二选一时右手「就是它了 / 接受」；单只右手按钮「对决 / 弃牌」 |
| `T2DArray_Choise_Wait`（4 帧） | 摊开手掌，掌心朝上 | 待机，不触发任何操作 |

`WB_Choise` 的 `Hand_L` 和 `Hand_R` 都是 `WB_PlayerAnimation`，左手做了 X 轴镜像。`WB_ChoiseHandItem_Right` 只引用 Wait 和 Yes 两组。

| 画面 | 玩家的手势 | 发出的操作 |
| --- | --- | --- |
| 二选一（上酒、改规则） | 左手摇食指 | 焦点移到左手 →「更改」 |
| | 右手打响指 | 焦点移到右手 →「就是它了 / 接受」 |
| | 用错手 | 不触发，浮层提示该用哪只手 |
| 诡计卡 | 左手放在画面左半边的某个位置（手掌朝哪都行，没握起来就跟随） | 选中对应的卡（按手牌数等分） |
| | 左手从任意状态握成拳（抓取） | 用这张卡（只能这样打卡） |
| | 右手打响指 | 「开始 / 对决」（右手在这个画面只负责这一件事） |
| 弃牌 | 左手定位 | 选中对应的卡 |
| | 左手握拳 | 勾选 / 取消这张卡 |
| | 右手打响指 | 「弃牌」 |
| 选杯 | 右手放在画面右半边的左 / 中 / 右区（手掌朝哪都行，没握起来就跟随） | 高亮对应的杯 |
| | 右手握住（松握即可） | 选定 |
| | 左手摇食指 | 返回（取消诡计卡目标；mod 调取消按钮的 `HandleButtonClicked()`，菜单的返回键在这里无效） |
| 对局中的对话、动画 | 打响指 | 确认键（空格） |
| | 左手摇食指 | 返回键 |
| 对局外 | 任何手势 | 什么都不发 |

已去掉：捏合、张掌左右划、张掌前推、双手张掌开菜单、上下挥、伸食指转视角。除选卡、选杯画面外，张开的手不触发任何操作（这两个画面里张掌只移动高亮，握拳才选定）。

选卡、弃牌画面里，左手的卡和右手的按钮都由 mod 的 `press card <n>` / `press right` 执行：先把焦点设到目标上，
读回 `CurrentComponent` 确认确实落在目标上，再调 UINavigation 自己的 `UINavPCComponent:SimulateSelect()`（等同确认键）。
焦点没落到目标上就什么都不按，所以右手的「开始」不可能打出左手选中的卡，左手也不可能误按「开始」。

每个画面只检测用得到的手势（`gestures.py: SCENE_ACTIONS`）：二选一 = 响指 + 摇食指；选卡 / 弃牌 = 抓取 + 响指；
选杯 = 抓取 + 摇食指；对局里其他画面 = 响指 + 摇食指。

分区：右手的操作放在画面右半边，选杯区 `glass_aim_range = [0.5, 0.95]` 三等分；左手选卡对称放在左半边，`card_aim_range = [0.05, 0.5]` 按手牌数等分（摄像头画面已镜像，左右和玩家自己的左右一致）。

## 识别算法

- 所有距离除以手掌尺寸（手腕到中指根），与离摄像头远近无关。
- 手指伸直：弯曲角小于 60°；弯曲：大于 100°。
- 打响指（`gestures.py: _snap`）：
  - 「蓄力」：拇指尖到中指尖小于 0.5 掌长，中指向前伸（到手腕距离 ≥ 1.0 掌长，区别于握拳），无名指和小指至少收起一根，保持 ≥ 0.03 秒。
  - 「弹出」：0.5 秒内拇指离开中指尖（大于 0.45 掌长），中指弯进掌心。蓄力后张开手，算放弃。
  - 2026-12-13 实测：原阈值（0.35 / 1.2 / 0.6 / 0.35 秒）太严，右手响指识别率低，按日志里弹出时的 0.62 放宽到上面的值。
- 摇食指（`_wag`）：
  - 稳定的「指向」姿势（只伸食指），食指大致朝上（偏离竖直不超过 70°）。
  - 姿势要先稳住 0.3 秒（`wag_settle_s`），抬手、摆姿势那一段不算；只摆出姿势不会触发（早期版本只摆出姿势就触发了「更改」）。
  - 之后 1.5 秒窗口内，指尖横向位移按 0.5 掌长的迟滞取转折点，最近连续至少 3 段（换向 2 次），每段 0.06–0.6 秒、≤ 2.5 掌长。
  - 单向移动（比如挪去指另一杯）不算。
- 张合程度：四指平均弯曲角（`hand.py: hand_curl`，三维关键点算，和手掌朝哪无关）。平摊手掌约 10°，握杯约 110°，攥拳约 170°。
  实际玩的时候常常手背朝镜头、手指横着朝自己，这时姿势分类多半是「其他」，所以选卡、选杯不再看姿势类别。
- 位置选择（`match.py: _aim_card / _aim_glass`）：手的平均弯曲小于 90°（`aim_max_curl`，即没握起来）时按手心横坐标分区
  （卡：`card_aim_range` 按手牌数等分；杯：`glass_aim_range` 三等分），分区边界带 0.04 的迟滞。手开始握起来，选择就锁住。
- 抓取（`gestures.py: _grab`）：从任意状态（张开、半握、指向、手背朝镜头……）变成「握住」并保持 0.08 秒就算抓取，
  不要求先张开。手要先被看到「没握住」一次：一出现就是拳头的手、抓取后一直握着的手都不会重复触发。
  按画面分灵敏度：
  - 选杯：握住 = 平均弯曲 ≥ 100° 且每指 ≥ 70°（松握即可）。
  - 选卡 / 弃牌：握住 = 平均 ≥ 130° 且每指 ≥ 100°（真握拳）。
  - 浮层的「张开 / 半握」标签用 `grab_open_max_curl`（70）/ `card_grab_open_max_curl`（45）划分，只用于显示。2026-12-13 实测：专心打右手响指时，
    左手跟着收到 103/117/98/123 被当成抓取打出了卡；刻意握拳的几次都在 150–200。
  - 另一只手正在打响指（蓄力、刚弹出或 0.6 秒内刚触发）时，这只手的抓取不算，要先松开再握。
- 防抽搐：FingerGuard 在手指速度超过 2 m/s 或骨长突变时保持上一帧形状，最多 0.2 秒；响指的检测窗口已留出这段余量。
- 每次触发后冷却 0.6 秒。

## 待验证 / 风险

- 杀毒软件 / SmartScreen 可能对 `dwmapi.dll` 代理加载和未签名的打包 exe 报警：用 PyInstaller onedir、不加壳不用 UPX、发布 SHA256。
- 游戏更新：UE4SS 靠特征码扫描，小更新通常不受影响；资产路径改了需要更新 mod。
- 光线差、背景杂会降低识别率；MediaPipe 默认按镜像判断左右手，需要校正。
- 长期可选：把识别也做进 C++ mod（ONNX Runtime + 手部关键点模型 + Media Foundation 采集），只剩一个 dll、没有外部 exe，体积更小，但工作量大很多。

## 游戏内浮层（`famu_gesture/hud.py`）

- 默认不再弹摄像头预览窗，而是在游戏窗口客户区上叠一层 Win32 分层窗口：`WS_POPUP`，`WS_EX_LAYERED | TRANSPARENT | TOPMOST | TOOLWINDOW | NOACTIVATE`，
  每帧 `UpdateLayeredWindow` 加逐像素 alpha（预乘 BGRA）。无边框，背景全透明，鼠标点击穿透到游戏，不抢焦点，不出现在任务栏。
- 只画：手部骨架和关节、当前画面的分区（当前格淡红）、姿势标签（蓄力时显示「响指就绪」）、左上角一行状态、右上角淡出的操作文字。
  快捷键提示只在启动后 12 秒内显示。
- 只在游戏处于前台时显示；游戏最小化或切到别的窗口时隐藏；还没找到游戏窗口时铺满主屏（方便单独测试）。
- 绘制在独立线程上，最多 30 帧/秒，识别线程只交一份快照（2560×1600 单帧约 19 毫秒，识别线程每帧只多约 0.04 毫秒）。
  只重画有内容的小块，下一帧只清这些块；文字遮罩带缓存。
- 浮层不接收键盘，改用全局快捷键：Ctrl+Alt+P 暂停 / 恢复输出，Ctrl+Alt+R 开始 / 停止录制，Ctrl+Alt+X 退出。
  P、R、X 在游戏的六个输入映射里都没有绑定（菜单用 Q 切页，所以退出不用 Q）；UE4SS 的热重载要求修饰键完全一致（只有 Ctrl），不会被 Ctrl+Alt+R 误触。
- 调试时用 `--camera-preview` 换回带摄像头画面的普通窗口；`--no-preview` 什么窗口都不开。
