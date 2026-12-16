# 研究笔记

《酒鬼女神的酒诡游戏》（PUKEY GODDESS SHOT TRICK）的 mod 调查记录，2026 年 12 月针对游戏版本 1.0.1.3088 整理。游戏更新后类名、属性名可能会变。

| 文件 | 内容 |
| --- | --- |
| [gesture-design.md](gesture-design.md) | 整套手势控制的设计：架构、每个画面的手势、识别算法、浮层 |
| [match-flow.md](match-flow.md) | 一局对战的完整流程，每个阶段要玩家做什么 |
| [ingame-api.md](ingame-api.md) | 局内能用的函数和属性，按用途整理 |
| [ingame-api/](ingame-api/) | 全部原生类和蓝图类的属性、函数签名 |
| [glove-sync.md](glove-sync.md) | 让局内手套跟着玩家动：可行性调查，还没做 |
| [hand-model-options.md](hand-model-options.md) | 手部识别模型的比较，防抽搐的做法 |
| [input-ideas.md](input-ideas.md) | 抬手之外的输入方式 |

## 游戏概况

| 项目 | 值 |
| --- | --- |
| Steam AppID | 4150720 |
| 开发商 | Alliance Arts Inc. |
| 引擎 | UE 5.8（`++UE5+Release-5.8-CL-58902052`），单个 Shipping exe |
| 项目代号 | `Bacchus`：资源在 `/Game/Bacchus/`，C++ 模块 `/Script/Bacchus`，类名前缀 `BCS_` |
| 打包 | `.pak`（v12：ini、mp4、locres、字体）加 `.utoc/.ucas`（IoStore，TOC v8：全部 uasset），Oodle 压缩，没有加密和签名 |
| 反作弊 | 没有发现，单机游戏 |
| 存档 | `%USERPROFILE%\AppData\LocalLow\AllianceArts\PUKEY_GODDESS_SHOT_TRICK\*.sav`，GVAS v3，由 Steam 云同步 |
| 游戏设置 | `%LOCALAPPDATA%\PUKEY_GODDESS_SHOT_TRICK\Saved\Config\Windows\` |

玩法数据在 DataAsset 里（`DA_Drink_*`、`DA_SkillItemV2_*`、`DA_GameLevel_*` 等），效果是 GAS 能力（`GA_SkillEffect_*`），
对局由 `BP_MainGameDirector` 调度，对话用 ChobiScript（`CS_*`），角色动画是 PaperZD 加 mp4。

## 工具

仓库里只有自己写的脚本。从游戏导出的资源和第三方程序不放进来，需要时按下表准备，都放在 `tools/` 下（已写进 `.gitignore`）。

| 工具 | 版本和来源 | 放在 |
| --- | --- | --- |
| CUE4Parse.CLI | [cli-0.2.0](https://github.com/joric/CUE4Parse.CLI/releases/tag/cli-0.2.0)，`CUE4Parse.CLI-0.2.0-Win64-bin.zip` | `tools/cue4parse/` |
| FModel（图形界面，可选） | 4.4.4.0，[nov-2026](https://github.com/4sval/FModel/releases/tag/nov-2026) | `tools/FModel/` |
| `oodle-data-shared.dll`、`zlib-ng2.dll` | FModel 第一次运行时自动下载到 `Output/.data/` | 复制到 `tools/cue4parse/` |
| `PUKEY.usmap` | 用 FamuProbe 导出，见下 | `tools/cue4parse/` |
| CUE4Parse 和依赖（给 `bpdump` 用） | NuGet，见下 | `tools/bpdump/lib/` |

**FamuProbe**：开发用的探针 mod，`tools\deploy.ps1 -Mods FamuProbe` 装进游戏。它会记录阶段和控件，进游戏时和按 Ctrl+F9 时导出
`ue4ss\UE4SS_ObjectDump.txt` 和 `ue4ss\*.usmap`。它会执行 `%TEMP%\famuprobe_eval.lua`，只在自己的开发机上用。

**整理类和函数**：在对局中导出后运行，得到 `ingame-api/native.md` 和 `blueprint.md`：

```powershell
python -I research\tools\apidump.py <游戏目录>\ue4ss\UE4SS_ObjectDump.txt research\ingame-api
```

**导出资源**（手套帧图、控件 JSON 等，结果在 `research/assets/`）：

```powershell
$paks = "<游戏目录>\PUKEY_GODDESS_SHOT_TRICK\Content\Paks"
tools\cue4parse\cue4parse.exe -i $paks -m tools\cue4parse\PUKEY.usmap -g GAME_UE5_8 -p "*/Character/Player/Media/T2DArray_*" -o research\assets -f png -y
tools\cue4parse\cue4parse.exe -i $paks -m tools\cue4parse\PUKEY.usmap -g GAME_UE5_8 -p "*/Art/UI/Choice/*" -p "*/Art/Character/Player/*" -p "*/Art/UI/PlayerAnimation/*" -p "*/Gameplay/MainGame/State/*" -p "*/Gameplay/Input/IMC_*" -o research\assets\json -f json -y
tools\cue4parse\cue4parse.exe -i $paks -m tools\cue4parse\PUKEY.usmap -g GAME_UE5_8 -p "*/Art/UI/Choice/*" -p "*/Art/UI/MainGame/*" -p "*/Gameplay/MainGame/*" -p "*/Art/UI/PlayerAnimation/*" -o research\assets\raw -f raw -y
```

**导出蓝图字节码**：`tools/bpdump/dump.ps1` 导出，`kdis.py` 转成伪代码，用法见 [glove-sync.md](glove-sync.md#6-依据与复现)。
需要 PowerShell 7.6。`lib/` 里放以下 NuGet 包的 dll（取最高的 .NET 版本，加上 `runtimes/win-x64/native`），以及上表的两个 dll：

> CUE4Parse 1.2.2.202612、Berrysoft.XXTea 4.0.9、Blake3 3.0.2、BouncyCastle.Cryptography 2.6.2、FixedMathSharp 4.0.1、GenericReader 2.3.0、
> Infrablack.UE4Config 0.7.2.97、K4os.Compression.LZ4 1.3.8、K4os.Compression.LZ4.Streams 1.3.8、K4os.Hash.xxHash 1.0.8、LZMA-SDK 22.1.1、
> Microsoft.Bcl.Memory 11.0.0、Newtonsoft.Json 13.0.4、OffiUtils 3.2.0、Oodle.NET 2.2.0、OodleSharp 0.0.1、Serilog 4.3.1、
> Serilog.Sinks.Console 6.1.1、SubstreamSharp 1.0.3、System.IO.Hashing 10.0.8、Zlib-ng.NET 1.2.0、ZstdSharp.Port 0.8.8、Fmod5Sharp 3.1.0、
> NAudio.Core 2.2.1、MemoryPack.Core 1.21.4、VGAudio 2.2.1、System.Numerics.Tensors 10.0.10、OggVorbisEncoder 1.2.2、BCnEncoder.Net 2.1.0、
> CommunityToolkit.HighPerformance 8.2.2

`research/tools/` 里还有三个读打包文件的小脚本：`ueinfo.py`（引擎和打包信息）、`paklist.py`（列 `.pak` 的文件）、`toclist.py`（列 `.utoc` 的文件）。
