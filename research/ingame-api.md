# 局内函数和方法记录（手势适配用）

2026-12-13 在对局中（选杯阶段）用 UE4SS 导出全部对象（游戏版本 1.0.1.3088），经 `tools/apidump.py` 整理：

- 全量：`ingame-api/native.md`（`/Script/Bacchus` 和 UINavigation 的 568 个原生类）、`ingame-api/blueprint.md`（`/Game/Bacchus` 的 156 个蓝图类）。
- 本文只挑手势要用的部分。「✅ 已验证」是在游戏里实际调用过并看到效果；其余是按名字和签名推断。现在的 mod 实际用了哪些，以 `mods/FamuGesture/Scripts/main.lua` 为准。
- 游戏更新后重跑：游戏停在对局里，FamuProbe 执行 `dumpAll()`（或 Ctrl+F9），然后
  `python -I tools/apidump.py <ue4ss>/UE4SS_ObjectDump.txt ingame-api`。

## 1. 当前是哪个阶段

| 对象 | 用法 |
| --- | --- |
| `GA_MainGameState_*`（父类 `BCS_MainGameStateAbility`） | 每个阶段一个能力。挂 `K2_ActivateAbility` / `K2_OnEndAbility` 就知道进出阶段 ✅。注意：在激活函数里就结束的阶段，END 会先于 ACTIVATE 触发。 |
| `BCS_MainGameStateAbility.StatusCheckPhase` | 阶段大类，枚举 `EBCS_StatusCheckPhase`：None=0, CardSelect=1, GlassSelect=2, HandCheck=3 ✅（选杯阶段读到 2） |
| `BCS_MainGameSubsystem`（WorldSubsystem） | 对局总状态：`CurrentTurn`、`Player`、`Bartender`、`GlassPlacementHandler`、`MainGameDirector`、`bIsReverseGlassSelect`、`TrickCancelButton` ✅ 可读 |
| `BCS_MainGameDirector` | `HandCardsWidget`（当前手牌控件）、`GetCameraMode()` → `EBCS_MainGameCameraMode`：Far, Near, WatchBoard, BeforeStart |

## 2. 两套选择机制

### 2.1 界面选项（手、卡、按钮）走 UINavigation

| 函数 / 属性 | 作用 |
| --- | --- |
| `UINavComponent:SetFocus()`（UWidget 自带） | 把焦点直接设到某个选项上，游戏照常播放抬手、高亮动画 ✅ |
| `UINavWidget.CurrentComponent` | 当前焦点在哪个选项 ✅ |
| `UINavComponent:IsBeingNavigated()` / `CanBeNavigated()` | 是否被选中、能不能选 |
| `UINavPCComponent:SimulateSelect()` / `SimulateReturn()` | 用游戏自己的「确认 / 返回」，跟按键效果相同；mod 用 `SimulateSelect()` 打卡和对决 |
| `UINavPCComponent:NavigateInDirection(Direction, UserIndex)` | 按方向移动一格 |
| `UINavPCComponent:GetActiveWidget()`、`AllowsSelectInput()`、`IsWaitingForInputCooldown()` | 当前活动界面，是否允许确认 |
| `BCS_MenuRootWidget:IsMenuInputLocked()`、`LockInputAfterSelectSeconds` | 选完后有 0.5～1 秒输入锁 |

### 2.2 桌上的杯子走 `BCS_ActorSelectionSubsystem`

| 函数 / 属性 | 作用 |
| --- | --- |
| `BCS_ActorSelectionSubsystem:SetSelectedActor(Actor)` | 直接选中某只杯子（红色问号移过去）✅ |
| `GetSelectedActor()`、`IsSelectionEnabled()`、`GetCurrentInputMode()` | 当前选中、是否允许选、输入模式（`EBCS_SelectionInputMode`：Mouse=0, Gamepad=1）✅ |
| 事件 `OnSelectedActorChanged` / `OnSelectedActorConfirmed` | 选中变化、确认选中 |
| `BCS_GlassPlacementHandler:GetGlassLeft()` / `GetGlassCenter()` / `GetGlassRight()` | 按画面位置取杯子 ✅ |
| `GlassesOnBoard`、`GetDisplayIndex(Glass)` | 桌上的杯子数组（顺序不是左中右），显示位置 |
| `BP_Glass_C.IsFocused`、`BCS_Glass.bIsFocusing`、`IsSelected`、`CanSelect()` | 单只杯子的状态 ✅ |

键盘选杯是一个 -1～3 的位置：-1 和 3 表示没有焦点，不会循环。阶段刚开始时没有焦点 ✅。

### 2.3 输入锁

`BCS_InputLockSubsystem:IsInputLocked()` ✅。手势发确认之前先查它，以及 `UINavPCComponent:AllowsSelectInput()`。

## 3. 每个阶段：控件和函数

| 阶段 | 画面 | 控件 / 函数 |
| --- | --- | --- |
| PlayDrinkToBoard 上酒 | 左手「更改」/ 右手「就是它了」/ 上「查看手牌」 | `WB_Choise_C`（父类 `BCS_HandChoiceWidget`）：`NavButtonLeft`、`NavButtonRight`、`HandCheckNav` ✅。阶段逻辑：`Reroll()`、`Accept()`、`Update Reroll Cost()` |
| SuggestChangeRules 改规则 | 左手「更改」/ 右手「接受」 | 同样是左右两只手的布局，推测也是 `BCS_HandChoiceWidget`。阶段逻辑：`Change()`、`Accept()`、`On Pressed Right Fast()` |
| SelectTrickCard 选诡计卡 | 一排卡 + 右手「对决」+ 上「查看状态」 | `WB_MainGame_BeforeStart_V2_C`（父类 `BCS_HandCardsWidget`）：卡是 `WB_MainGame_SkillCard_C`，放在一个 `HorizontalBox` 里（名字会变，mod 从当前焦点的卡向上找父容器）✅；右手 `WB_ChoiseHandItem_Right`（一个 `UINavComponent`）✅；`StatusCheckNav`。阶段逻辑：`OnSelected_Card(SkillItemData)`、`Run Skill Item V2`、`IsCanRunSkill?` |
| 用卡选目标（如 `GA_SkillEffect_SelectGlass_CheckGlassAlcohol`） | 三只杯子 +「返回」 | 杯子走 2.2，`OnSelected(Glass)`；返回按钮是 `BCS_MainGameSubsystem.TrickCancelButton`（`BCS_SkipButton`），回调 `OnTrickUseCanceled()` |
| SelectGlassPlayer 选杯 | 三只杯子，「选吧」 | `SetSelectedActor(GetGlassLeft/Center/Right())` ✅；阶段的 `OnGlassSelected(Glass)`、`Watch Input()` |
| DrawCard 抽卡（超出手牌上限时） | 一排卡 + 右手「弃牌 (n/N)」 | `BCS_HandCardsWidget.bDiscardMode`、`DiscardSelection`（`BCS_HandDiscardSelection`：`Toggle(Item)`、`GetSelectedCount()`、`GetRequiredCount()`、`CanConfirm()`）、`HandleDiscardCardSelected(Card)`、`ConfirmDiscard()`、事件 `OnDiscardConfirmed` |
| BustPlayer 醉倒，以及对话 | 一句一句的台词 | `BCS_AbilityTask_WaitNextInput`（事件 `OnNext`）；阶段 `OnPressed_Event*`、`Result()` |
| 自动阶段 | — | ShuffleDrinksOnBoard、SelectGlassBartender（`Random Choice`）、SelectedGlassBoth、Cheer |

## 4. 还没在对局里遇到的阶段（只有签名）

- **BustBartender**（对方醉倒）：`OnPressedLeft_Event()`、`OnPressedRight_Event()`、`OnSelectGoOutBar()`、`OnSelectDrinkCoutinue()`、`Start Select Reward Item()`、`Wait Item Select()`。这里又是左右手二选一（离开酒吧或继续喝），之后还要选奖励道具。
- **ChoiseSkillItem**（选技能道具）：`Wait Hover()`、`Wait Select()`、`Start Select Card()`，界面 `WB_MainGame_SelectSkillItem`。
- **CoinFlip**（抛硬币）：界面 `WB_CoinFlip`、`WB_CoinFlipResult`。
- **1stCheers**、**ReduceAlcohol**、**BustBoth**、**GameOver**、**Ending**：导出里没有可调用的函数，或者还没加载。

## 5. mod 怎么判断当前画面

mod 每 6 帧判断一次，写进状态文件的 `mode=`。识别程序按它决定每个手势的意思，映射见 [gesture-design.md](gesture-design.md)。

| mode | 判断依据 |
| --- | --- |
| choice 左右手二选一 | UINav 当前活动控件是 `BCS_HandChoiceWidget` |
| cards 选诡计卡 | 活动控件是 `BCS_HandCardsWidget` |
| discard 弃牌 | 同上且 `bDiscardMode` |
| glass 选杯 | 选择系统开着，并且 SelectGlassPlayer 阶段或某个 `*SelectGlass*` 技能正在进行 |
| menu / other | 其他情况 |

二选一画面不接「返回」，因为游戏的返回键在这里等于按左手（要花金币）。
mod 日志会记下每次画面切换和用来判断的信号（`mode A -> B (phase=… widget=… selection=… pick=…)`）。

## 6. 接 mod 时的原则

- 推荐的做法是「设焦点 + 游戏自己的确认」：`SetFocus` 或 `SetSelectedActor`，再用 `SimulateSelect` 或确认键。这样走的还是游戏原本的流程，输入锁、音效、动画、扣金币都照常。
- 不推荐直接调 `WB_Choise_C:ChobiChoiceLeft/Right()`，或者阶段的 `Accept()`、`Reroll()`。它们会跳过界面和输入锁。
- 用 UE4SS 读属性值时只读简单类型（数字、布尔、名字、对象引用）。泛读全部属性时，读到某个复杂类型曾让游戏崩溃。
