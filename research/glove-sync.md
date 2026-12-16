# 手套动画跟随玩家手势：可行性调查（2026-12-14）

目标：玩家刚开始做手势（还没确认）时，局内的白手套就跟着动；确认后再走游戏原本的流程。
本次只做调查：没有改 mod 和识别程序，没有启动游戏，没有碰存档。

标记：**✅ 已验证** = 从游戏蓝图字节码、资源或 UE4SS 对象导出里直接读到；**🔶 推测** = 按引擎和 UE4SS 的常规行为推断，还没在游戏里跑过。

## 结论

1. **可行，不用改资源包。** 手套是 UMG 控件 `WB_PlayerAnimation_C`。它用一个每秒 24 次的计时器把材质参数 `Index`（贴图数组的切片号）加一。mod 能拿到手套控件实例，所以能触发 Yes / No 动画、逐帧控制，也能完全不碰游戏逻辑。✅（实际调用 🔶）
2. **手套和游戏逻辑只通过一处连在一起：控件的 `OnFinished` 事件。** 玩家真按下某只手时，游戏才把「播完后执行」绑到这只手套的 `OnFinished` 上，等手套动画播完才真正执行「就是它了 / 更改」。mod 预演时只要做到两点就不会误确认：不让绑定过事件的手套「非循环地播完」；不让手套在播完时被自动移除。✅
3. **当前手感差的一个直接原因**：响指识别成立后才发确认，游戏收到后从第 0 帧重播 Yes，蓄力 8 帧（0.33 秒），弹出后等第 15 帧和 0.15 秒延迟才执行，确认要约 0.82 秒才生效。玩家已经弹完指，屏幕上的手套却还要再蓄一次力。若 mod 在游戏开播的那一帧把 `CurrentFrame` 拨到第 8 帧，手套立刻弹出，确认也会提前约 0.37 秒（9 次计时器触发）生效。✅（时间按字节码推算）
4. **限制**：帧数很少（Yes 5 张、No 6 张、Wait 4 张，见 1.3 节），能做的是「姿势切换 + 少量位置映射」，不能连续跟手。选杯画面在选定之前没有手套，可以联动的只有二选一画面（两只手）和选卡 / 弃牌画面（只有右手）。

## 1. 谁在播放这些 T2DArray

### 1.1 控件、材质、帧表

| 层 | 对象 | 说明 |
| --- | --- | --- |
| 控件类 | `/Game/Bacchus/Art/UI/PlayerAnimation/WB_PlayerAnimation.WB_PlayerAnimation_C`（父类 `UserWidget`） | 里面两张 `Image`（`Image`、镜像用的 `Image_Reverse`），画刷是材质 ✅ |
| 材质 | `/Game/Bacchus/Art/Shared/BaseMaterial/BaseM_T2DArrayAnimation`（UI 材质） | 参数：纹理 `TextureArray`、标量 `Index`（切片号）、标量 `UseChromaKey`（抠绿幕）✅ |
| 动态材质 | 控件属性 `Material`（`MaterialInstanceDynamic`） | `PreConstruct` 时 `CreateDynamicMaterialInstance(BaseM_T2DArrayAnimation)`，设给 `Image` ✅ |
| 帧 → 切片 | 每张 T2DArray 的 AssetUserData `BCS_TextureArrayFrameMap.FrameToSlice` | 时间轴第 n 帧用第几张切片；`BCS_MaterialLibrary:GetTextureArraySliceForFrame(Texture, Frame)` 查表 ✅ |

控件属性（全部可读写）✅：`Texture2DArray`、`CurrentFrame`（int）、`MaxFrame`（int）、`Loop`、`Auto Remove When Finished`、`AutoStart`、`UseFadeInAnimation`、`Use Reverse`、`Only Use Reverse`、`Image Offset`、`UseChromaKey`、`Timer_UpdateTextureIndex`（`FTimerHandle`）、事件 `OnFinished`。

控件函数 ✅：`Change Animation(Texture2DArray, Loop, Auto Remove When Finished, MaxFrame)`、`Start Timer()`、`Update Texture Index()`，以及接口 `BCS_ChobiWidgetInterface` 的 `ChobiSetTextureArray(InTextureArray, bInLoop, InMaxFrame, bInAutoRemove)`。

### 1.2 播放循环（反编译，✅）

```text
Change Animation(tex, loop, autoRemove, maxFrame):     # 立即生效
    self.Auto Remove When Finished = autoRemove; self.Loop = loop; self.Texture2DArray = tex
    Material.SetTextureParameterValue("TextureArray", tex); Material.SetScalarParameterValue("Index", 0)
    K2_ClearAndInvalidateTimerHandle(Timer_UpdateTextureIndex); CurrentFrame = 0; MaxFrame = maxFrame
    Start Timer()

Start Timer():
    K2_ClearAndInvalidateTimerHandle(Timer_UpdateTextureIndex); CurrentFrame = -1
    Timer_UpdateTextureIndex = K2_SetTimerDelegate(<self."Update Texture Index">, 0.041667 s, looping)

Update Texture Index():                                # 每 1/24 秒
    CurrentFrame += 1
    Material.SetScalarParameterValue("Index", GetTextureArraySliceForFrame(Texture2DArray, CurrentFrame))
    if MaxFrame == CurrentFrame:                       # 注意是「等于」
        if Loop: CurrentFrame = -1
        else:    清计时器; broadcast OnFinished(); if Auto Remove When Finished: RemoveFromParent()

ChobiSetTextureArray(...):  DelayUntilNextTick → Change Animation(...)   # 晚一帧
```

### 1.3 三组手套动画（✅）

| 动画 | 切片 | 帧表 FrameToSlice | 游戏调用时的 MaxFrame | 时长 |
| --- | --- | --- | --- | --- |
| `T2DArray_Choise_Wait` 待机 | 4：掌心朝上摊开，轻微起伏 | 每张 6 帧（24 帧一圈） | 24，循环 | 1 秒一圈 |
| `T2DArray_Choise_Yes` 响指 | 0–2：拇指压中指（蓄力），手腕慢慢转；3–4：中指已弹下、食指竖起 | `0,0,0,1,1,1,2,2,3,3,4,4,…`（共 24） | 15，不循环 | 第 0–7 帧蓄力，第 8–15 帧弹出后停住 |
| `T2DArray_Choise_No` 摇食指 | 6：食指竖起，左右摆。0 右倾、1 竖直、2–3 左倾、4–5 回到右倾 | `0,0,0,1,1,1,2,2,2,3,3,3,3,4,4,4,5,5,5,0,…,3`（共 41） | 32，不循环 | 约摆一个半来回，1.38 秒 |

Wait 和 Yes 画的是右手，No 画的是左手。左手套平时用 `RenderScale(-1, 1)` 把右手图镜像成左手，播 No 时改成 `(1, 1)`，回到 Wait 再改回去（下一节）。✅

### 1.4 局内有哪些手套实例（✅）

| 画面 | 手套实例 | 默认状态 |
| --- | --- | --- |
| 二选一（上酒 PlayDrinkToBoard、改规则 SuggestChangeRules、对方醉倒 BustBartender） | `WB_Choise_C.Hand_L`（左，镜像）、`WB_Choise_C.Hand_R`（右） | Wait 循环 |
| 选诡计卡 SelectTrickCard，以及弃牌（同一个手牌控件的弃牌模式 🔶） | `WB_MainGame_BeforeStart_V2_C.WB_ChoiseHandItem_Right`（`WB_ChoiseHandItem_Right_C`）里的 `Hand_R` | Wait 循环；没有左手套 |
| 选杯 SelectGlassPlayer | 选定**之前**没有手套。选定后阶段才 `Create` 一个新的 `WB_PlayerAnimation_C`（`T2DArray_Player_WaitCheer`，1 帧，淡入）拿着酒杯，干杯阶段 `GA_MainGameState_Cheer` 再换成 Cheer / Drink | — |

`WB_Choise_C` 就是 mod 现在判断「二选一」用的 `BCS_HandChoiceWidget`（UINav 当前活动控件），拿到它就能读 `Hand_L` / `Hand_R`。12-13 的对象导出里，`T2DArray_Choise_Yes / No / Wait` 三张贴图都已常驻内存（WB_Choise 类直接引用它们），`StaticFindObject` 就能找到。✅

## 2. 游戏什么时候播 Yes / No（✅，读自 `WB_Choise` 和 `WB_ChoiseHandItem_Right` 的字节码）

**焦点移动**（`OnNavigatedTo` / `OnNavigatedFrom`）只播 UMG 动画 `Focus_HandLeft` / `Focus_HandRight`（抬手，约 0.25 秒）、换腰带贴图、放 `FocusHand` 音效，**不换帧**。

**按下右手**（`WB_Choise_C` 的 `NavButtonRight.OnPressed`；`WB_ChoiseHandItem_Right_C` 的按钮按下，且仅在 `Focused` 时）：

1. 一次性开关（DoOnce），之后同一控件实例不再响应。
2. `Hand_R:Change Animation(T2DArray_Choise_Yes, Loop=false, AutoRemove=false, MaxFrame=15)`。
3. 把一个自定义事件绑到 `Hand_R.OnFinished`。
4. 播 UMG 动画 `Yes`（作用在另一只手和两侧文字上，约 0.65 秒），广播 `OnPressedRightFast`，放 `ClickHand` 音效，0.3 秒后放 `ClickRightHand2`；二选一里还会 `Disable Press Left`。
5. Yes 播到第 15 帧 → `OnFinished` → `Delay 0.15` → 广播 **`OnPressedRight`**：阶段的 `Accept`、对决、弃牌在这一步才执行。

**按下左手**（`NavButtonLeft.OnPressed`）：

1. DoOnce，`DisablePressRight`。
2. `Hand_L:Change Animation(T2DArray_Choise_No, false, false, MaxFrame=32)`，把 `OnFinished_Event_Left` 绑到 `Hand_L.OnFinished`，`Hand_L:SetRenderScale(1, 1)`（取消镜像）。
3. 播 UMG 动画 `No`（或 `No_Loop`），广播 `OnPressedLeftFast`，放音效。
4. 分两种：
   - `IsNoLoop = true`（**上酒和改规则**两个阶段创建 WB_Choise 时都这样设）：按下当时就广播 **`OnPressedLeft`**（`Reroll` / 换规则，扣金币）。No 播完后 `OnFinished_Event_Left` 把左手换回 Wait 循环、镜像改回 `(-1, 1)`、重置 DoOnce、`EnablePressRight`，可以再按一次。
   - `IsNoLoop = false`（例如 BustBartender）：No 播完才广播 `OnPressedLeft`。

由此得出两点：
- 确认之后，游戏一定从第 0 帧重播 Yes / No。mod 的预演会在这一刻被游戏的 `Change Animation` 覆盖（它会清掉旧计时器，包括被 mod 暂停的那一个），不需要特别交接。
- 在上酒、改规则画面按过一次左手之后，`Hand_L.OnFinished` 上会一直挂着 `OnFinished_Event_Left`。

## 3. mod 能不能从外部控制

### a) 直接触发 Yes / No 动画（只动画）

能。✅ 函数和参数都在字节码里；从 Lua 调用 🔶。

```lua
local MEDIA = "/Game/Bacchus/Art/Character/Player/Media/"
local yes = StaticFindObject(MEDIA .. "T2DArray_Choise_Yes.T2DArray_Choise_Yes")
local choise = activeNavWidget()                 -- mod 现有函数；二选一时是 WB_Choise_C
local hand = choise.Hand_R                       -- 选卡/弃牌画面：handCards.WB_ChoiseHandItem_Right.Hand_R
hand["Change Animation"](hand, yes, true, false, 15)   -- Loop（tex 后面那个参数）一定要 true，原因见 c)
```

`ChobiSetTextureArray(tex, loop, maxFrame, autoRemove)` 也行，但会晚一帧，而且参数顺序和 `Change Animation` 不同。蓝图函数名带空格，Lua 要用 `hand["Change Animation"](hand, ...)` 这种写法 🔶。

### b) 逐帧控制

能，有两种做法，推荐第一种。

**做法 1：暂停计时器，由 mod 直接写材质（推荐）**

```lua
local KSL = StaticFindObject("/Script/Engine.Default__KismetSystemLibrary")
KSL:K2_PauseTimer(hand, "Update Texture Index")        -- 按「对象 + 函数名」找到控件自己的计时器
hand.Material:SetTextureParameterValue(FName("TextureArray"), yes)
hand.Material:SetScalarParameterValue(FName("Index"), 1)   -- 停在 Yes 切片 1
-- 交还给游戏：
hand["Change Animation"](hand, wait, true, false, 24)  -- 清计时器，重开游戏自己的 Wait 循环
```

- `K2_PauseTimer(Object, FunctionName)`、`K2_UnPauseTimer`、`K2_ClearTimer` 在这一版引擎里都存在（UE4SS 对象导出 ✅）。它们找计时器靠的是「对象 + 函数名」，和控件 `K2_SetTimerDelegate(self."Update Texture Index")` 设下的计时器对得上 🔶。
- 暂停后，切片完全由 mod 决定，不会和 24 Hz 的计时器抢着写（不暂停就会闪）。
- 动画曲线可以由 mod 自己的主循环按经过时间换切片（mod 的 `LoopInGameThreadAfterFrames` 每帧都跑），例如「弹出」播切片 3→4。

**做法 2：只写属性（备用，不用计时器 API）**

计时器每次都会读 `CurrentFrame` / `MaxFrame` / `Loop`，直接改这些属性就能控制播放 ✅：

- 蓄力循环：`Change Animation(yes, true, false, 7)` → 在第 0–7 帧（切片 0,0,0,1,1,1,2,2）之间循环。
- 跳到弹出：`hand.CurrentFrame = 8`；下一次计时器触发就显示第 9 帧（切片 3）。
- 缺点：只能按 24 fps 前进，不能停在某一张；要「停住」只能让它播到 `MaxFrame` 后结束，而结束会广播 `OnFinished`（见 c）。

**确认时跳过重复蓄力**：游戏的按下处理会同步调用 `Change Animation(Yes, …, 15)`。在这之后把 `hand.CurrentFrame` 设为 8，手套立刻显示弹出，`OnFinished` 提前 9 次计时器触发（约 0.37 秒）✅。mod 现在是「发 mod 命令，0.12 秒后由识别程序按确认键」，两步不同步，所以要在主循环里盯着：0.5 秒内看到 `hand.Texture2DArray == Yes`、`hand.MaxFrame == 15`、`hand.CurrentFrame < 8`，就设一次 8。若改用 `SimulateSelect` 同步确认，调用后马上设即可。

### c) 只动画、不触发游戏逻辑

能。`WB_PlayerAnimation_C` 的字节码已全部读完，它只做四件事：换帧、淡入、广播 `OnFinished`、按开关 `RemoveFromParent`，内部没有任何游戏逻辑 ✅。需要避开的坑都在这四件事里：

| 风险 | 什么时候会发生 | 后果 | 规避 |
| --- | --- | --- | --- |
| 播完广播 `OnFinished` | 手套被 mod 设成 `Loop=false` 并播到 `MaxFrame`，而这只手套的 `OnFinished` 已经绑了游戏事件 | 右手：0.15 秒后 `OnPressedRight` = **真确认**。左手：`IsNoLoop=false` 时 `OnPressedLeft` = **真的换酒并扣金币**；上酒、改规则画面（`IsNoLoop=true`）会重置左手并恢复右手可按，不触发逻辑 | mod 的预演一律 `Loop=true` 或暂停计时器，永远不让预演自然播完 ✅ |
| 播完自动移除 | `Hand_L` / `Hand_R` 实例没有覆盖 `Auto Remove When Finished`，类默认值是 **true**。游戏每次 `Change Animation` 都传 false，但初始的 Wait 循环如果被 mod 改成非循环并播完 | 手套 `RemoveFromParent`，这一画面里永久消失 | 只用 `Change Animation(…, AutoRemove=false, …)`，或先写 `hand["Auto Remove When Finished"] = false` ✅ |
| `CurrentFrame` 越过 `MaxFrame` | 结束判定是 `MaxFrame == CurrentFrame`；在游戏确认之后把 `CurrentFrame` 设成 ≥ `MaxFrame` | 动画永不结束，`OnPressedRight` 永不广播，**对局卡住** | 跳帧只能设成小于 `MaxFrame` 的值（Yes 设 8，最多 14）✅ |
| 左手镜像 | 左手套平时镜像；No 图本身是左手 | 预演 No 时左手显示成反手 | 预演 No 前 `Hand_L:SetRenderScale({X=1.0, Y=1.0})`，交还时改回 `{X=-1.0, Y=1.0}` ✅（结构体传参 🔶） |
| 控件生命周期 | 每次进入二选一都是新的 `WB_Choise_C`；`FadeOut` 之后控件会被移除 | 拿着旧对象调用会报错 | 每次从当前活动控件现取，调用前判断 `IsValid` |

另外：预演不播 UMG 动画（抬手、另一只手和文字的位移），也不放音效。这些留给真确认时由游戏自己播。

## 4. 实现方案草案

### 4.1 体验

| 玩家在做什么（识别程序已有的状态） | 手套 | 画面 |
| --- | --- | --- |
| 右手拇指压上中指（`snap_ready_since` 开始） | `Hand_R` → Yes 切片 0 | 二选一、选卡、弃牌 |
| 蓄力保持到 `snap_ready_s`（`snap_loaded`） | 切片 0→2 按保持时间推进，到 2 停住 | 同上 |
| 响指成立（`snap` 事件） | 交给游戏确认；游戏开播后 mod 把 `CurrentFrame` 拨到 8，立刻弹出 | 同上 |
| 蓄力后张开手 / 超时（`snap missed`） | 回 Wait 循环 | 同上 |
| 左手食指竖起并稳住（`wag` 的 settle 阶段） | `Hand_L` → No 切片 1（竖直），取消镜像 | 二选一 |
| 左右摆动中 | 按食指横向位置相对摆动中心的偏移选切片：右 → 0，中 → 1，左 → 3（经过 2）。镜像方向以「玩家在镜像画面里看到的方向」为准 | 二选一 |
| 摇食指成立（`wag` 事件） | 交给游戏确认（游戏重播 No） | 二选一 |
| 姿势散了、手离开画面、超过 0.5 秒没收到更新 | 回 Wait 循环 | 全部 |

选杯画面不做（选定前没有手套）。手套「不跟着动」本身就是「姿势没被认出来」的反馈，可以替代浮层上的一部分文字提示。

### 4.2 mod 侧（新命令，草案）

```text
<seq> glove <L|R> hold <yes|no|wait> <slice>   暂停计时器，换纹理，写 Index；L+no 时取消镜像
<seq> glove <L|R> play snap                    mod 自己的主循环按 24 fps 播切片 3→4 后停住（只预演，不确认）
<seq> glove <L|R> release                      Change Animation(Wait, true, false, 24)；L 恢复镜像 (-1, 1)
<seq> glove R handoff                          接下来 0.5 s 内看到游戏开播 Yes（Texture==Yes、MaxFrame==15、CurrentFrame<8）就设 CurrentFrame=8
```

- 手套查找：`mode=choice` 用 `activeNavWidget().Hand_L / Hand_R`；`mode=cards|discard` 用手牌控件（`BCS_HandCardsWidget`，即 `WB_MainGame_BeforeStart_V2_C`）的 `WB_ChoiseHandItem_Right.Hand_R`；其他画面忽略命令。
- 状态表 `glove[side] = {hand, tex, slice, lastUpdate}`；模式切换、控件失效、0.5 秒没收到 hold 时自动 release（仿照现有 `look.frames` 的超时）。
- 处于 mod 预演时，如果检测到游戏自己调了 `Change Animation`（`Texture2DArray` 或 `MaxFrame` 被换掉），立刻放手，不再写 Index。
- 状态文件可以多写一行 `glove=L:no:1,R:wait`，方便浮层和日志核对。

### 4.3 识别程序侧（草案）

- `gestures.py` 在现有状态机上加「预备进度」输出（不改判定）：响指的 ready / loaded / missed，摇食指的 settle / 摆动相位（`zigzag` 已经在算 xs）。
- `match.py` 按画面把它翻译成 `glove` 命令，只在状态变化时发（另每 0.2 秒补发一次当心跳）；`snap` 事件发出确认之前先发 `glove R handoff`。
- 只在 `choice`（L、R）、`cards` / `discard`（只有 R）发。

### 4.4 延迟估计（🔶）

摄像头 30 fps（每帧 33 ms）+ 手部模型推理 + 写文件 + mod 每帧轮询（60 fps 时约 16 ms）+ 手套本身 24 fps（每帧 42 ms），从玩家动作到手套变化大约 80–130 ms。确认响应：现在约 0.82 秒，拨帧后约 0.45 秒（字节码推算，未实测）。

### 4.5 待验证（按先后）

1. 在二选一画面用 FamuProbe 手动调用：`K2_PauseTimer` + 写 `Index`，看手套是否停在指定切片；`Change Animation(Wait…)` 是否恢复。**不按确认。**
2. `hand["Change Animation"]` 这种带空格的蓝图函数名能否从 UE4SS Lua 调用；`SetRenderScale` 传 `{X=…, Y=…}` 是否生效。
3. 真确认时设 `CurrentFrame = 8`：确认是否照常执行、有没有卡住。
4. 选卡画面 `WB_ChoiseHandItem_Right.Hand_R` 是否同样可控；弃牌画面是否同一个控件。
5. 游戏更新后重跑 `tools/bpdump`（见第 6 节），核对类名、属性名和帧表有没有变。mod 找不到对象时只放弃预演，不影响确认。

## 5. 替代方案

- **浮层里自己叠手套帧图**：帧图已有（1920×1080 绿幕 PNG），但要抠像、对齐游戏里手套的位置和缩放（`CanvasPanelSlot` 布局 + UMG 抬手动画位移），还会和游戏自己的手套叠在一起，除非把游戏手套藏掉。对齐成本高、效果差，只在游戏内方案走不通时兜底。
- **改资源包**：不能实时联动，没意义。

结论：游戏内驱动没有卡点，不需要替代方案。

## 6. 依据与复现

- 蓝图字节码：读了 `WB_PlayerAnimation`、`WB_Choise`、`WB_ChoiseHandItem_Right`、`GA_MainGameState_SelectGlassPlayer`、`GA_MainGameState_PlayDrinkToBoard`、`GA_MainGameState_SuggestChangeRules`。反编译结果和帧图来自游戏资源，不放进仓库，用下面的命令可以自己导出。伪代码行首的数字是字节码偏移，`goto` / `push_flow` 指向这些偏移。
- 材质参数：用 CUE4Parse.CLI 导出 `BaseM_T2DArrayAnimation` 的 `CachedExpressionData`。
- 帧表：用 CUE4Parse.CLI 把 `T2DArray_Choise_*` 导出成 JSON，看 `FrameToSlice`。
- 计时器函数是否存在：游戏目录 `ue4ss/UE4SS_ObjectDump.txt`（用 FamuProbe 导出）。
- 带字节码的导出工具（`CUE4Parse.CLI` 不读字节码）：

```powershell
pwsh -NoProfile -File tools\bpdump\dump.ps1 -OutDir $env:TEMP\bpdump -Packages "Art/UI/Choice/WB_Choise,Art/UI/PlayerAnimation/WB_PlayerAnimation"
```

```powershell
python -I tools\bpdump\kdis.py $env:TEMP\bpdump\WB_Choise.json
```

  需要 PowerShell 7.6（.NET 10）。`tools/bpdump/lib/` 要自己准备，做法见 [research/README.md](README.md#工具)。只读游戏文件。
