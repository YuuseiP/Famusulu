-- FamuGesture: in-game half of the webcam gesture controller.
-- Reads commands written by FamuGestureTracker and injects the game's own Enhanced Input actions.
-- Protocol (UTF-8 text, one command per line, appended by the tracker):
--   <seq> act <semantic>        semantic action, routed by the active mapping contexts
--   <seq> ia <key> [x y z]      inject one input action directly (key from IA table or a full object path)
--   <seq> bindings              log every mapping context's action -> key bindings
--   <seq> contexts              log which mapping contexts are active
--   <seq> focus <target>        match: move the menu focus (left | right | up | card)
--   <seq> card <prev|next>      match: move the focus to the neighbouring hand card (no wrap)
--   <seq> card <n>              match: move the focus to hand card n (0 = leftmost; clamped to the hand)
--   <seq> glass <0|1|2>         match: select the glass at that screen position (left, centre, right)
--   <seq> cancel                match: press the trick's 返回 button (BCS_MainGameSubsystem.TrickCancelButton)
--   <seq> press right|card [n]  card / discard screens: focus the target (right hand = 对决 / 弃牌, or hand card n,
--                               0-based; default the card in focus), check the focus landed there, then select it
-- Confirming is left to the tracker, which presses the game's own confirm key after these commands.
-- State file (rewritten by this mod): key=value lines, includes a heartbeat timestamp and the match mode:
--   mode=choice   two-hand choice (WB_Choise: left hand / right hand)
--   mode=cards    trick cards + duel hand;  mode=discard  the same widget in discard mode
--   mode=glass    picking one of the glasses on the board
--   mode=menu     some other menu widget;   mode=other  anything else (dialogue, animations, exploring)
--   match=1       a match is running (the tracker sends no keys at all outside a match): the game's MainGame
--                 input context is active, or a match phase is running

local VERSION = "0.2.8"
local TAG = "[FamuGesture] "
local function log(fmt, ...)
    print(TAG .. string.format(fmt, ...) .. "\n")
end

local function try(fn, ...)
    local ok, res = pcall(fn, ...)
    if not ok then log("error: %s", tostring(res)) return nil end
    return res
end

-- Paths -----------------------------------------------------------------------------------------
local scriptPath = debug.getinfo(1, "S").source:gsub("^@", "")
local modDir = scriptPath:match("^(.*)[/\\][Ss]cripts[/\\][^/\\]+$") or "."
local tmpDir = os.getenv("TEMP") or os.getenv("TMP") or "."
local CMD_FILE = tmpDir .. "\\famugesture_cmd.txt"
local STATE_FILE = tmpDir .. "\\famugesture_state.txt"

log("v%s loaded; os.execute=%s io.popen=%s", VERSION, type(os.execute), type(io.popen))
log("mod dir %s", modDir)
log("cmd file %s", CMD_FILE)

-- Input actions ---------------------------------------------------------------------------------
local G = "/Game/Bacchus/Gameplay/Input/"
local U = "/UINavigation/Input/"
local IA = {
    interact = G .. "IA_Interact.IA_Interact",
    up = G .. "IA_Select_Up.IA_Select_Up",
    down = G .. "IA_Select_Down.IA_Select_Down",
    left = G .. "IA_Select_Left.IA_Select_Left",
    right = G .. "IA_Select_Right.IA_Select_Right",
    next = G .. "IA_Common_Next.IA_Common_Next",
    setting = G .. "IA_OpenSettingMenu.IA_OpenSettingMenu",
    m_select = U .. "IA_MenuSelect.IA_MenuSelect",
    m_return = U .. "IA_MenuReturn.IA_MenuReturn",
    m_up = U .. "IA_MenuUp.IA_MenuUp",
    m_down = U .. "IA_MenuDown.IA_MenuDown",
    m_left = U .. "IA_MenuLeft.IA_MenuLeft",
    m_right = U .. "IA_MenuRight.IA_MenuRight",
    m_next = U .. "IA_MenuNext.IA_MenuNext",
    m_prev = U .. "IA_MenuPrevious.IA_MenuPrevious",
    look = G .. "IA_Look.IA_Look",
}

local IMC = {
    Common = G .. "IMC_Common.IMC_Common",
    MainGame = G .. "IMC_MainGame.IMC_MainGame",
    Menu = G .. "IMC_Menu.IMC_Menu",
    Search = G .. "IMC_Search.IMC_Search",
    SettingMenu = G .. "IMC_SettingMenu.IMC_SettingMenu",
    UINav = U .. "IC_UINav.IC_UINav",
}

-- Semantic action -> candidate input actions, tried in order; the first one whose
-- owning context is active wins. Without context info, the first candidate is used.
local SEMANTIC = {
    confirm = { "m_select", "interact" },
    back = { "m_return" },
    up = { "m_up", "up" },
    down = { "m_down", "down" },
    left = { "m_left", "left" },
    right = { "m_right", "right" },
    tab_next = { "m_next", "next" },
    tab_prev = { "m_prev" },
    menu = { "setting" },
}

local objCache = {}
local function findObject(path)
    local o = objCache[path]
    if o and o:IsValid() then return o end
    o = StaticFindObject(path)
    if o and o:IsValid() then
        objCache[path] = o
        return o
    end
    return nil
end

-- First live (non-CDO) instance of a class, cached until it becomes invalid.
local liveCache = {}
local function findLive(className)
    local o = liveCache[className]
    if o and o:IsValid() then return o end
    liveCache[className] = nil
    local all = FindAllOf(className)
    if all then
        for _, s in ipairs(all) do
            if s:IsValid() and not s:GetFullName():find("Default__", 1, true) then
                liveCache[className] = s
                return s
            end
        end
    end
    return nil
end

local function getSubsystem()
    return findLive("EnhancedInputLocalPlayerSubsystem")
end

local dtProbeLogged = false
local function deltaSeconds()
    local ok, dt = pcall(function()
        local gs = findObject("/Script/Engine.Default__GameplayStatics")
        return gs:GetWorldDeltaSeconds(findLive("PlayerController"))
    end)
    if not dtProbeLogged then
        dtProbeLogged = true
        log("deltaSeconds probe: ok=%s type=%s value=%s", tostring(ok), type(dt), tostring(dt))
    end
    if ok and type(dt) == "number" and dt > 0 and dt < 0.5 then return dt end
    return 1 / 60
end

-- Which mapping contexts are active, with priority.
local function activeContexts()
    local ss = getSubsystem()
    local res = {}
    if not ss then return res end
    for name, path in pairs(IMC) do
        local imc = findObject(path)
        if imc then
            local out = {}
            local has = ss:HasMappingContext(imc, out)
            if has then res[name] = out.OutFoundPriority or 0 end
        end
    end
    return res
end

-- Action key -> set of context names that map it (filled lazily from the IMC assets).
local actionContexts = nil
local function forEachMapping(imc, fn)
    local function walk(arr)
        if not arr then return end
        arr:ForEach(function(_, elem)
            local m = elem:get()
            local action = m.Action
            local keyName = "?"
            pcall(function() keyName = m.Key.KeyName:ToString() end)
            if action and action:IsValid() then fn(action:GetFullName(), keyName) end
        end)
    end
    pcall(function() walk(imc.DefaultKeyMappings.Mappings) end)
    pcall(function() walk(imc.Mappings) end)
end

local function buildActionContexts()
    actionContexts = {}
    for ctxName, path in pairs(IMC) do
        local imc = findObject(path)
        if imc then
            forEachMapping(imc, function(actionFull)
                for key, iaPath in pairs(IA) do
                    if actionFull:find(iaPath, 1, true) then
                        actionContexts[key] = actionContexts[key] or {}
                        actionContexts[key][ctxName] = true
                    end
                end
            end)
        end
    end
end

local function logBindings()
    for ctxName, path in pairs(IMC) do
        local imc = findObject(path)
        if not imc then
            log("bindings %s: not loaded", ctxName)
        else
            local lines = {}
            forEachMapping(imc, function(actionFull, keyName)
                local short = actionFull:match("([^%.]+)$") or actionFull
                lines[#lines + 1] = short .. "=" .. keyName
            end)
            log("bindings %s: %s", ctxName, table.concat(lines, ", "))
        end
    end
end

local function inject(key, x, y, z)
    local path = IA[key] or key
    local ss = getSubsystem()
    if not ss then log("inject %s: no input subsystem", key) return false end
    local ia = findObject(path)
    if not ia then log("inject %s: action not found", key) return false end
    ss:InjectInputVectorForAction(ia, { X = x or 1.0, Y = y or 0.0, Z = z or 0.0 }, {}, {})
    return true
end

local function routeSemantic(name)
    local candidates = SEMANTIC[name]
    if not candidates then log("unknown semantic action %s", name) return end
    if not actionContexts then buildActionContexts() end
    local active = activeContexts()
    local best, bestPrio = nil, nil
    for _, key in ipairs(candidates) do
        local ctxs = actionContexts[key]
        if ctxs then
            for ctxName in pairs(ctxs) do
                local prio = active[ctxName]
                if prio and (bestPrio == nil or prio > bestPrio) then
                    best, bestPrio = key, prio
                end
            end
        end
    end
    best = best or candidates[1]
    log("act %s -> %s", name, best)
    inject(best)
end

-- Match: phase tracking -------------------------------------------------------------------------------
-- Each match phase is a GA_MainGameState_* ability; target picking during a trick is a GA_SkillEffect_*SelectGlass*.
-- Blueprint hook callbacks run after the function body, so a phase that ends inside its own activation reports
-- END before ACTIVATE (same frame); such a phase is treated as already over.
local frame = 0
local lastContexts = "" -- active mapping contexts, refreshed about once a second by writeState
local phase = { name = "", endedAt = {}, active = {}, lastFrame = -100000 }
local GA_DIR = { "/Game/Bacchus/Gameplay/MainGame/State/", "/Game/Bacchus/Gameplay/MainGame/SkillItem/Skill/Ability/" }
local KNOWN_ABILITIES = {
    "GA_MainGameState_PlayDrinkToBoard", "GA_MainGameState_SelectTrickCard", "GA_MainGameState_SelectGlassPlayer",
    "GA_MainGameState_DrawCard", "GA_MainGameState_SuggestChangeRules", "GA_MainGameState_BustPlayer",
    "GA_MainGameState_BustBartender", "GA_MainGameState_ChoiseSkillItem",
    "GA_SkillEffect_SelectGlassTwice", "GA_SkillEffect_SelectGlassTwice_Fam", "GA_SkillEffect_SelectGlass_ChangeDrinkByCoinflip",
    "GA_SkillEffect_SelectGlass_CheckGlassAlcohol", "GA_SkillEffect_SelectGlass_MultiplyAlcohol", "GA_SkillEffect_SelectGlass_RemoveGlass",
}

local function isTracked(short)
    return short:find("^GA_MainGameState_") ~= nil or short:find("SelectGlass", 1, true) ~= nil
end

local function onAbility(short, activate)
    if short:find("^GA_MainGameState_") then phase.lastFrame = frame end
    if activate then
        if phase.endedAt[short] == frame then return end -- ended inside its own activation
        phase.active[short] = true
        if short:find("^GA_MainGameState_") then phase.name = short:sub(18) end
    else
        phase.endedAt[short] = frame
        phase.active[short] = nil
        if short:find("^GA_MainGameState_") and phase.name == short:sub(18) then phase.name = "" end
    end
    log("ability %s %s", activate and "ACTIVATE" or "END", short)
end

local hookedClasses = {}
local function hookAbilityClass(classPath)
    if hookedClasses[classPath] then return end
    local short = classPath:match("%.([^.]+)_C$")
    if not short or not isTracked(short) then return end
    hookedClasses[classPath] = true
    for _, fnName in ipairs({ "K2_ActivateAbility", "K2_OnEndAbility" }) do
        local activate = fnName == "K2_ActivateAbility"
        local ok = pcall(RegisterHook, classPath .. ":" .. fnName, function() try(onAbility, short, activate) end)
        if not ok then log("could not hook %s:%s", short, fnName) end
    end
end

NotifyOnNewObject("/Script/GameplayAbilities.GameplayAbility", function(obj)
    pcall(function()
        local cls = obj:GetClass():GetFullName()
        local path = cls:match("^%S+%s+(.+)$") or cls
        if path:find("/Game/Bacchus", 1, true) and not hookedClasses[path] then
            ExecuteWithDelay(50, function()
                ExecuteInGameThread(function() try(hookAbilityClass, path) end)
            end)
        end
    end)
end)

local function abilityPackage(short)
    return (short:find("^GA_MainGameState_") and GA_DIR[1] or GA_DIR[2]) .. short
end

local function abilityClass(short)
    local path = abilityPackage(short) .. "." .. short .. "_C"
    local c = StaticFindObject(path)
    return (c and c:IsValid()) and path or nil
end

-- Classes already loaded (e.g. after a hot reload in the middle of a match).
for _, short in ipairs(KNOWN_ABILITIES) do
    local path = abilityClass(short)
    if path then try(hookAbilityClass, path) end
end

-- A phase blueprint is normally loaded and instanced right when its phase starts, too late for a hook added on
-- NotifyOnNewObject to see that first activation. Loading them up front (game thread, shortly after start) means
-- every phase is hooked before the first match. Loading only reads the game's own assets into memory.
local function preloadAbilities()
    local hooked, missing = 0, {}
    for _, short in ipairs(KNOWN_ABILITIES) do
        local path = abilityClass(short)
        if not path and LoadAsset then
            -- LoadAsset looks the asset up in the asset registry by object path ("<package>.<object>"); loading
            -- the package is what matters, the class is then found by abilityClass.
            local pkg = abilityPackage(short)
            for _, obj in ipairs({ pkg .. "." .. short .. "_C", pkg .. "." .. short }) do
                pcall(LoadAsset, obj)
                path = abilityClass(short)
                if path then break end
            end
        end
        if path then
            try(hookAbilityClass, path)
            hooked = hooked + 1
        else
            missing[#missing + 1] = short
        end
    end
    log("phase hooks ready: %d/%d%s", hooked, #KNOWN_ABILITIES,
        #missing > 0 and (" (missing " .. table.concat(missing, ", ") .. ")") or "")
    return #missing == 0
end

local function glassPickActive()
    if phase.active["GA_MainGameState_SelectGlassPlayer"] then return true end
    for short in pairs(phase.active) do
        if short:find("SelectGlass", 1, true) and not short:find("^GA_MainGameState_") then return true end
    end
    return false
end

-- Match: what is on screen ----------------------------------------------------------------------------
local CLS_HAND_CHOICE = "/Script/Bacchus.BCS_HandChoiceWidget"
local CLS_HAND_CARDS = "/Script/Bacchus.BCS_HandCardsWidget"

local function valid(o)
    if o == nil then return false end
    local ok, v = pcall(function() return o:IsValid() end)
    return ok and v == true
end

local function objName(o)
    if not valid(o) then return "-" end
    local ok, n = pcall(function() return o:GetFName():ToString() end)
    return ok and n or "?"
end

local function same(a, b)
    return valid(a) and valid(b) and a:GetAddress() == b:GetAddress()
end

local function visible(w)
    local ok, v = pcall(function() return w:IsVisible() end)
    return ok and v
end

local function activeNavWidget()
    local pc = findLive("UINavPCComponent")
    if not pc then return nil end
    local w = pc:GetActiveWidget()
    if valid(w) and visible(w) then return w end
    return nil
end

local function selectionSubsystem()
    return findLive("BCS_ActorSelectionSubsystem")
end

local function glassHandler()
    local mg = findLive("BCS_MainGameSubsystem")
    if not mg then return nil end
    local h = mg.GlassPlacementHandler
    if valid(h) then return h end
    return nil
end

local function boardGlasses()
    local h = glassHandler()
    if not h then return {} end
    return { h:GetGlassLeft(), h:GetGlassCenter(), h:GetGlassRight() }
end

local function selectionEnabled()
    local sel = selectionSubsystem()
    if not sel then return false end
    local ok, v = pcall(function() return sel:IsSelectionEnabled() end)
    return ok and v
end

-- In a match: a match phase is running, one ended moments ago (gaps between phases), or the match director
-- pawn is possessed by the player.
local function directorPossessed()
    local mg = findLive("BCS_MainGameSubsystem")
    if not mg then return false end
    local d = mg.MainGameDirector
    if not valid(d) then return false end
    local ok, c = pcall(function() return d:GetController() end)
    return ok and valid(c)
end

local function phaseRunning()
    for short in pairs(phase.active) do
        if short:find("^GA_MainGameState_") then return true end
    end
    return false
end

-- The game adds IMC_MainGame while a match is on (exploring uses IMC_Search instead).
local function matchContextActive()
    return lastContexts:find("MainGame:", 1, true) ~= nil
end

local function inMatch()
    return matchContextActive() or phaseRunning() or frame - phase.lastFrame < 120 or directorPossessed()
end

-- The mode decides what each gesture means; the tracker maps gestures per mode.
local function computeMode()
    local w = activeNavWidget()
    local pick = selectionEnabled() and glassPickActive()
    if pick then return "glass", w end
    if w then
        if w:IsA(CLS_HAND_CHOICE) then return "choice", w end
        if w:IsA(CLS_HAND_CARDS) then return (w.bDiscardMode and "discard" or "cards"), w end
    end
    if selectionEnabled() and not w and valid(boardGlasses()[2]) then return "glass", nil end
    if w then return "menu", w end
    return "other", nil
end

-- Hand cards in screen order (left to right).
-- The card container is not a widget variable in every version of the hand widget (WB_MainGame_BeforeStart_V2 keeps
-- the cards in an unnamed HorizontalBox_6), so it is found from a card: the focused one (the game focuses the first
-- card when the screen opens), else the remembered one, else FirstComponent, else HorizontalBox_1.
local function isCard(c)
    return valid(c) and objName(c:GetClass()):find("SkillCard", 1, true) ~= nil
end

local cardBoxCache = { widget = nil, box = nil }
local function cardBox(w)
    local key = objName(w)
    local cur = w.CurrentComponent
    if isCard(cur) then -- the most reliable: remember it for when the focus is on the duel hand
        local ok, p = pcall(function() return cur:GetParent() end)
        if ok and valid(p) then
            cardBoxCache.widget, cardBoxCache.box = key, p
            return p
        end
    end
    if cardBoxCache.widget == key and valid(cardBoxCache.box) then return cardBoxCache.box end
    local first = w.FirstComponent
    if isCard(first) then
        local ok, p = pcall(function() return first:GetParent() end)
        if ok and valid(p) then return p end
    end
    local box = w.HorizontalBox_1
    if valid(box) then return box end
    return nil
end

local function handCards(w)
    local cards = {}
    local box = cardBox(w)
    if not box then return cards end
    for i = 0, box:GetChildrenCount() - 1 do
        local c = box:GetChildAt(i)
        if isCard(c) and visible(c) then cards[#cards + 1] = c end
    end
    return cards
end

local function cardIndex(w, cards)
    local cur = w.CurrentComponent
    for i, c in ipairs(cards) do
        if same(c, cur) then return i end
    end
    return nil
end

local function focusWidget(target, why)
    if not valid(target) then log("focus %s: target missing", why) return false end
    target:SetFocus()
    log("focus %s -> %s", why, objName(target))
    return true
end

local lastCard = nil -- 1-based index of the last hand card the focus was on

local function focusCommand(what)
    local mode, w = computeMode()
    if mode == "choice" then
        if what == "left" then return focusWidget(w.NavButtonLeft, "left") end
        if what == "right" then return focusWidget(w.NavButtonRight, "right") end
        if what == "up" then return focusWidget(w.HandCheckNav, "up") end
    elseif mode == "cards" or mode == "discard" then
        if what == "right" then return focusWidget(w.WB_ChoiseHandItem_Right, "right") end
        if what == "up" then return focusWidget(w.StatusCheckNav, "up") end
        if what == "card" then
            local cards = handCards(w)
            if #cards == 0 then log("focus card: no cards") return false end
            local i = cardIndex(w, cards)
            if i then lastCard = i return true end -- already on a card: keep it
            i = math.min(lastCard or 1, #cards)
            lastCard = i
            return focusWidget(cards[i], "card " .. i)
        end
    end
    log("focus %s: nothing to do in mode %s", what, mode)
    return false
end

-- Select `target` with UINavigation's own select (UINavPCComponent:SimulateSelect: pressed + clicked + released
-- on the screen's current component, exactly what the confirm key does), but only once the current component
-- really is the target. If the focus did not land, nothing is pressed: the right hand's 对决 can never play the
-- card in focus, and the left hand's card can never press 对决.
local PRESS_SETTLE_MS = 150

local function selectWhenFocused(w, target, why, tries)
    local _, now = computeMode()
    if not same(now, w) then log("press %s: screen changed, not pressing", why) return end
    if not same(w.CurrentComponent, target) then
        if tries > 0 then
            ExecuteWithDelay(40, function()
                ExecuteInGameThread(function() try(selectWhenFocused, w, target, why, tries - 1) end)
            end)
        else
            log("press %s: focus is on %s, not pressing", why, objName(w.CurrentComponent))
        end
        return
    end
    local pc = findLive("UINavPCComponent")
    local ok, err = false, "no UINavPCComponent"
    if pc then ok, err = pcall(function() pc:SimulateSelect() end) end
    if ok then log("press %s -> SimulateSelect on %s", why, objName(target)) return end
    log("press %s: SimulateSelect failed (%s); confirm injected", why, tostring(err))
    routeSemantic("confirm")
end

local function pressCommand(what, n)
    local mode, w = computeMode()
    if mode ~= "cards" and mode ~= "discard" then log("press %s: mode is %s", tostring(what), mode) return false end
    local target, why = nil, what
    if what == "right" then
        target = w.WB_ChoiseHandItem_Right
    elseif what == "card" then
        local cards = handCards(w)
        if #cards == 0 then log("press card: no cards") return false end
        local i = tonumber(n) and math.max(1, math.min(#cards, math.floor(tonumber(n)) + 1))
            or cardIndex(w, cards) or lastCard
        if not i or not cards[i] then log("press card: no card picked") return false end
        lastCard = i
        target, why = cards[i], ("card %d/%d"):format(i, #cards)
    end
    if not valid(target) then log("press %s: nothing to press", tostring(what)) return false end
    if same(w.CurrentComponent, target) then
        selectWhenFocused(w, target, why, 3)
        return true
    end
    -- A select in the same frame as the focus change is ignored by the game (seen 2026-12-13: the first 对决 after
    -- the focus sat on a card never went through, the second did), so let the focus settle first.
    target:SetFocus()
    ExecuteWithDelay(PRESS_SETTLE_MS, function()
        ExecuteInGameThread(function() try(selectWhenFocused, w, target, why, 3) end)
    end)
    return true
end

local function cardCommand(dir)
    local mode, w = computeMode()
    if mode ~= "cards" and mode ~= "discard" then log("card %s: mode is %s", dir, mode) return false end
    local cards = handCards(w)
    if #cards == 0 then log("card %s: no cards", dir) return false end
    local i = cardIndex(w, cards)
    local n = tonumber(dir)
    if n then
        i = math.max(1, math.min(math.floor(n) + 1, #cards))
    elseif i then
        i = dir == "prev" and math.max(i - 1, 1) or math.min(i + 1, #cards)
    elseif lastCard then
        i = math.min(lastCard, #cards)
    else
        i = dir == "prev" and #cards or 1
    end
    lastCard = i
    return focusWidget(cards[i], "card " .. i .. "/" .. #cards)
end

local function glassCommand(index)
    local g = boardGlasses()[(index or -1) + 1]
    local sel = selectionSubsystem()
    if not valid(g) or not sel then log("glass %s: no glass there", tostring(index)) return false end
    sel:SetSelectedActor(g)
    log("glass %d -> %s", index, objName(g))
    return true
end

-- The 返回 shown while a trick card picks its target glass is a BCS_SkipButton, not a menu item: the menu's
-- return key does nothing there. HandleButtonClicked() is the button's own click handler (what a mouse click
-- runs); RequestSkip(FName Source) is the fallback ("TrickCancel" is a name the game itself uses).
local function cancelTrick()
    local mg = findLive("BCS_MainGameSubsystem")
    local b = mg and mg.TrickCancelButton
    if not valid(b) then log("cancel: no trick cancel button") return false end
    local ok, avail = pcall(function() return b:IsSkipAvailable() end)
    if ok and avail == false then log("cancel: button not available now") return false end
    local ok1, err1 = pcall(function() return b:HandleButtonClicked() end)
    if ok1 then log("cancel -> HandleButtonClicked ok") return true end
    local ok2, res = pcall(function() return b:RequestSkip(FName("TrickCancel")) end)
    log("cancel -> HandleButtonClicked failed (%s); RequestSkip %s", tostring(err1), ok2 and tostring(res) or tostring(res))
    return ok2
end

local function matchState()
    local mode, w = computeMode()
    local st = { mode = mode, phase = phase.name, widget = objName(w and w:GetClass()), match = inMatch() and 1 or 0 }
    if mode == "cards" or mode == "discard" then
        local cards = handCards(w)
        st.cards = #cards
        st.card = cardIndex(w, cards) or 0
        if mode == "discard" then
            pcall(function()
                local d = w.DiscardSelection
                st.discard = string.format("%d/%d", d:GetSelectedCount(), d:GetRequiredCount())
            end)
        end
    elseif mode == "choice" then
        local cur = w.CurrentComponent
        st.focus = same(cur, w.NavButtonLeft) and "left" or same(cur, w.NavButtonRight) and "right" or objName(cur)
    end
    if mode == "glass" then
        local sel = selectionSubsystem()
        local selected = sel and sel:GetSelectedActor()
        st.glass = -1
        for i, g in ipairs(boardGlasses()) do
            if same(g, selected) then st.glass = i - 1 end
        end
    end
    local lock = findLive("BCS_InputLockSubsystem")
    if lock then
        local ok, v = pcall(function() return lock:IsInputLocked() end)
        st.locked = (ok and v) and 1 or 0
    end
    return st
end

-- Command file ------------------------------------------------------------------------------------
local cmdOffset = 0
local function fileSize(path)
    local f = io.open(path, "rb")
    if not f then return nil end
    local size = f:seek("end")
    f:close()
    return size
end
cmdOffset = fileSize(CMD_FILE) or 0 -- ignore commands left over from an earlier session

local function readCommands()
    local f = io.open(CMD_FILE, "rb")
    if not f then return nil end
    local size = f:seek("end")
    if size < cmdOffset then cmdOffset = 0 end -- tracker truncated the file
    if size == cmdOffset then f:close() return nil end
    f:seek("set", cmdOffset)
    local data = f:read(size - cmdOffset)
    f:close()
    local lastNewline = data:match(".*()\n")
    if not lastNewline then return nil end
    cmdOffset = cmdOffset + lastNewline
    local cmds = {}
    for line in data:sub(1, lastNewline):gmatch("[^\r\n]+") do cmds[#cmds + 1] = line end
    return cmds
end

-- Continuous look: the tracker sends a rate (units per second) ~30 times a second; it is applied every
-- frame, scaled by the frame time, and stops by itself if updates stop arriving.
local look = { x = 0, y = 0, frames = 0 }

local function handleCommand(line)
    local parts = {}
    for w in line:gmatch("%S+") do parts[#parts + 1] = w end
    local verb = parts[2]
    if verb == "look" then
        look.x, look.y, look.frames = tonumber(parts[3]) or 0, tonumber(parts[4]) or 0, 20
    elseif verb == "act" then
        routeSemantic(parts[3])
    elseif verb == "ia" then
        local ok = inject(parts[3], tonumber(parts[4]), tonumber(parts[5]), tonumber(parts[6]))
        log("ia %s -> %s", tostring(parts[3]), tostring(ok))
    elseif verb == "focus" then
        focusCommand(parts[3])
    elseif verb == "card" then
        cardCommand(parts[3])
    elseif verb == "glass" then
        glassCommand(tonumber(parts[3]))
    elseif verb == "cancel" then
        cancelTrick()
    elseif verb == "press" then
        pressCommand(parts[3], parts[4])
    elseif verb == "bindings" then
        logBindings()
    elseif verb == "contexts" then
        local names = {}
        for n, p in pairs(activeContexts()) do names[#names + 1] = n .. ":" .. p end
        log("contexts %s", table.concat(names, ", "))
    elseif verb then
        log("unknown command %s", line)
    end
end

-- State file --------------------------------------------------------------------------------------
-- Rewritten whenever the match state changes (checked every few frames) and at least once a second.
local lastMode = ""
local lastWritten = ""
local lastWriteTime = 0
local fpsMark = { time = os.time(), frame = 0 }
local measuredFps = 0
local function writeState(force)
    local now = os.time()
    if now - fpsMark.time >= 5 then
        measuredFps = (frame - fpsMark.frame) / (now - fpsMark.time)
        fpsMark.time, fpsMark.frame = now, frame
    end
    local lines = {}
    local st = try(matchState) or { mode = "other" }
    local keys = {}
    for k in pairs(st) do keys[#keys + 1] = k end
    table.sort(keys)
    for _, k in ipairs(keys) do lines[#lines + 1] = k .. "=" .. tostring(st[k]) end
    local modeKey = st.mode .. "/" .. tostring(st.match)
    if modeKey ~= lastMode then
        log("mode %s -> %s (phase=%s widget=%s selection=%s pick=%s running=%s director=%s ctx=%s)", lastMode, modeKey,
            tostring(st.phase), tostring(st.widget), tostring(selectionEnabled()), tostring(glassPickActive()),
            tostring(phaseRunning()), tostring(directorPossessed()), lastContexts)
        lastMode = modeKey
    end
    if force then
        local names = {}
        for n, p in pairs(activeContexts()) do names[#names + 1] = n .. ":" .. p end
        table.sort(names)
        local ctx = table.concat(names, ",")
        if ctx ~= lastContexts then
            log("contexts changed: %s", ctx)
            lastContexts = ctx
        end
    end
    lines[#lines + 1] = "contexts=" .. lastContexts
    local body = table.concat(lines, "\n")
    if body == lastWritten and not force then return end
    lastWritten, lastWriteTime = body, now
    local f = io.open(STATE_FILE, "wb")
    if not f then return end
    f:write("version=" .. VERSION .. "\n")
    f:write("heartbeat=" .. now .. "\n")
    f:write(string.format("fps=%.0f\n", measuredFps))
    f:write(body .. "\n")
    f:close()
end

-- Main loop: commands every frame, state about once a second.
local preloadDone = false
LoopInGameThreadAfterFrames(1, function()
    frame = frame + 1
    if not preloadDone and (frame == 30 or frame % 600 == 0) then
        preloadDone = try(preloadAbilities) -- retried every ~10 s until every phase is hooked
    end
    local cmds = try(readCommands)
    if cmds then
        for _, c in ipairs(cmds) do try(handleCommand, c) end
    end
    if look.frames > 0 then
        look.frames = look.frames - 1
        if look.x ~= 0 or look.y ~= 0 then
            local dt = deltaSeconds()
            try(inject, "look", look.x * dt, look.y * dt, 0)
        end
    end
    if frame % 60 == 0 then
        try(writeState, true)
    elseif frame % 6 == 0 then
        try(writeState, false)
    end
end)

-- Tracker auto-start ------------------------------------------------------------------------------
local function launchTracker()
    local exe = modDir .. "\\tracker\\FamuGestureTracker.exe"
    local f = io.open(exe, "rb")
    if not f then
        log("tracker not bundled (dev mode), not launching")
        return
    end
    f:close()
    log("launching tracker %s", exe)
    os.execute('start "" "' .. exe .. '" --exit-with-game')
end
ExecuteWithDelay(3000, function() try(launchTracker) end)

-- Exposed for the offline tests (tests/test_mod.py); not used by the game.
FamuGestureTest = {
    handleCommand = handleCommand, computeMode = computeMode, matchState = matchState, onAbility = onAbility,
    setFrame = function(n) frame = n end, preloadAbilities = preloadAbilities,
}
