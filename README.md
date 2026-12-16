# FamuGesture

用摄像头认手势，玩《酒鬼女神的酒诡游戏》（PUKEY GODDESS SHOT TRICK，[Steam](https://store.steampowered.com/app/4150720/)）的对局：做和主角手套一样的动作，打响指是同意，摇食指是更改。

## [下载 demo](https://github.com/YuuseiP/Famusulu/releases) · [部署教程](docs/deploy.md)

解压后双击 `start.cmd` 就能玩，不用装 Python 和驱动。需要 Windows 10/11 64 位、Steam 版游戏和一个摄像头。demo 还没有在干净的电脑上实机验证过。

| 画面 | 左手 | 右手 |
| --- | --- | --- |
| 二选一（上酒、改规则） | 摇食指 = 更改 | 打响指 = 就是它了 / 接受 |
| 选诡计卡 | 移动选卡，握拳 = 用这张 | 打响指 = 对决 |
| 弃牌 | 移动选卡，握拳 = 勾选 | 打响指 = 弃牌 |
| 选杯 | 摇食指 = 返回 | 移动选杯，握住 = 选定 |
| 对局里的对话 | 打响指 = 下一句，摇食指 = 返回 | 打响指 = 下一句 |

快捷键：`Ctrl+Alt+P` 暂停或恢复，`Ctrl+Alt+R` 录制手的坐标，`Ctrl+Alt+X` 退出识别。手势只在对局里生效，键盘、鼠标和手柄照常能用。

摄像头画面只在本机处理。识别用的 Google MediaPipe 会向 Google 发送性能和使用情况的统计数据，不包含画面（[说明](https://developers.google.com/edge/mediapipe/solutions/privacy)）。

## 组成

识别程序（Python、MediaPipe）认手势，游戏里的 UE4SS Lua mod 报告当前画面、移动选项焦点，两边靠 `%TEMP%` 下的两个文件通信。设计说明见 [research/gesture-design.md](research/gesture-design.md)。

| 目录 | 内容 |
| --- | --- |
| `gesture/` | 识别程序、手部模型和测试 |
| `mods/FamuGesture/` | 游戏里的 mod |
| `mods/FamuProbe/` | 开发用的探针 mod，不给玩家用 |
| `install/` | 安装、启动、卸载脚本，以及随包分发的 UE4SS（`ue4ss-payload/`） |
| `tools/` | 打包、部署和查看游戏蓝图的脚本 |
| `research/` | 游戏结构、局内函数和设计笔记 |
| `docs/` | 给玩家的教程 |

## 在开发机上运行

需要 [uv](https://docs.astral.sh/uv/) 和 Windows。

```powershell
cd gesture
uv sync
uv run python -m pytest -q
uv run python -m famu_gesture --dry-run --camera-preview
```

最后一条打开摄像头预览，只识别，不给游戏发任何东西。去掉这两个参数就是正式运行。

调参数时把 `gesture/famugesture.example.yaml` 复制成 `gesture/famugesture.yaml` 再改，后者不进仓库。`--record` 和 `--replay` 可以录下手的坐标再回放，不用一直对着摄像头。

改了 mod 之后，用 `tools\deploy.ps1` 复制进游戏。

## 在另一台电脑上测源码版

把仓库克隆过去，建好 `gesture\.venv`：有 `uv` 就运行 `uv sync`；没有的话用 Python 3.12：

```powershell
cd gesture
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install mediapipe pyyaml numpy pytest lupa
```

然后双击 `start-test.cmd`。它会找到 Steam 里的游戏，装好 UE4SS 和 mod，备份存档到 `backup/`，启动游戏和识别程序。也可以在终端里加参数：

| 参数 | 作用 |
| --- | --- |
| `-CheckOnly` | 只看游戏在哪、装了什么，不做改动 |
| `-NoLaunch` | 只安装，不启动 |
| `-Uninstall` | 移除 mod；UE4SS 是它装的就一起移除，玩家自己的 UE4SS 和其他 mod 不动 |
| `-GameDir "<文件夹>"` | 自动找不到游戏时手动指定 |
| 其他 | 传给识别程序，例如 `--camera 1` |

## 打包

```powershell
pwsh tools\build-release.ps1
```

产物在 `dist/`：zip、SHA256 和 release 说明。版本号取自 `mods/FamuGesture/Scripts/main.lua` 的 `VERSION`。需要 PowerShell 7 和 uv。

打包后可以用同一套安装测试检查成品：

```powershell
$env:FAMU_PACKAGE = (Resolve-Path dist\FamuGesture-demo-v0.2.8)
uv run --project gesture python -m pytest -q gesture\tests\test_installer.py
```

## 第三方内容

- `install/ue4ss-payload/` 是 [RE-UE4SS v4.0.0](https://github.com/UE4SS-RE/RE-UE4SS/releases/tag/v4.0.0)（MIT，许可在 `ue4ss/LICENSE`），文件直接放在仓库里，克隆后不用另外准备。和原版相比只改了两处：`mods.txt` 多了一行启用 FamuGesture；`UE4SS-settings.ini` 打开了热重载（Ctrl+R）和图形控制台（Ctrl+O，默认隐藏）。
- `gesture/models/hand_landmarker.task` 是 Google 的 [MediaPipe 手部模型](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker)。
- 从游戏解包的资源和解包工具不在仓库里，工具的版本、来源和导出方法见 [research/README.md](research/README.md#工具)。
