"""Runs the FamuGesture UE4SS mod (mods/FamuGesture/Scripts/main.lua) against a fake UE4SS API in Lua 5.4.

The fakes mimic only what the mod touches: live-object lookup, UINavigation focus, the actor-selection
subsystem and the glass placement handler. It checks the mod's own logic (mode detection, focus/card/glass
commands, state file), not the game."""
from pathlib import Path

import pytest

lupa = pytest.importorskip("lupa.lua54")

MOD = Path(__file__).resolve().parents[2] / "mods" / "FamuGesture" / "Scripts" / "main.lua"

PRELUDE = r"""
TMPDIR = ...
local realGetenv = os.getenv
os.getenv = function(k) if k == "TEMP" or k == "TMP" then return TMPDIR end return realGetenv(k) end
LOG = {}
print = function(s) LOG[#LOG + 1] = s end
HOOKS, LOOP, LIVE = {}, nil, {}
function RegisterHook(path, fn) HOOKS[path] = fn end
function NotifyOnNewObject() end
function StaticFindObject() return nil end
DELAYED = {}
function ExecuteWithDelay(ms, fn) DELAYED[#DELAYED + 1] = fn end
function flushDelayed()
    for _ = 1, 20 do
        if #DELAYED == 0 then return end
        local q = DELAYED; DELAYED = {}
        for _, fn in ipairs(q) do fn() end
    end
end
function ExecuteInGameThread(fn) fn() end
function LoopInGameThreadAfterFrames(_, fn) LOOP = fn end
function FindAllOf(cls) return LIVE[cls] end

-- Fake UObject: a table with the handful of methods the mod calls.
function U(name, isa, fields)
    local o = fields or {}
    o._name, o._isa = name, {}
    for _, c in ipairs(isa or {}) do o._isa[c] = true end
    o.IsValid = function(self) return self._valid ~= false end
    o.GetFName = function(self) return { ToString = function() return self._name end } end
    o.GetFullName = function(self) return "Object /Fake." .. self._name end
    o.GetAddress = function(self) return tostring(self) end
    o.GetClass = function(self) return U(self._class or (self._name .. "_C")) end
    o.IsA = function(self, path) return self._isa[path] == true end
    o.IsVisible = function(self) return self._visible ~= false end
    o.SetFocus = function(self)
        FOCUSED = self
        if self._parent then self._parent.CurrentComponent = self end
    end
    return o
end
NULL = U("null"); NULL._valid = false

function setActive(w) LIVE.UINavPCComponent = { U("UINavPC", nil, { GetActiveWidget = function() return w or NULL end }) } end

function makeChoice()
    local w = U("WB_Choise_C_1", { "/Script/Bacchus.BCS_HandChoiceWidget" })
    w.NavButtonLeft = U("NavButtonLeft", nil, { _parent = w })
    w.NavButtonRight = U("NavButtonRight", nil, { _parent = w })
    w.HandCheckNav = U("HandCheckNav", nil, { _parent = w })
    w.CurrentComponent = w.NavButtonLeft
    return w
end

function makeCards(n, discard, boxName)
    local w = U("WB_MainGame_BeforeStart_V2_C_1", { "/Script/Bacchus.BCS_HandCardsWidget" })
    local kids = { U("Spacer", nil, { _class = "Spacer" }) }
    for i = 1, n do kids[#kids + 1] = U("Card_" .. i, nil, { _class = "WB_MainGame_SkillCard_C", _parent = w }) end
    local box = U(boxName or "HorizontalBox_1", nil, {
        GetChildrenCount = function() return #kids end,
        GetChildAt = function(_, i) return kids[i + 1] end,
    })
    for _, k in ipairs(kids) do k.GetParent = function() return box end end
    if not boxName then w.HorizontalBox_1 = box end
    w.WB_ChoiseHandItem_Right = U("WB_ChoiseHandItem_Right", nil, { _parent = w })
    w.StatusCheckNav = U("StatusCheckNav", nil, { _parent = w })
    w.CurrentComponent = NULL
    w.bDiscardMode = discard or false
    w.DiscardSelection = U("Sel", nil, { GetSelectedCount = function() return 1 end, GetRequiredCount = function() return 2 end })
    w.cards = kids
    return w
end

function makeBoard(enabled)
    local L, C, R = U("Glass_L"), U("Glass_C"), U("Glass_R")
    local handler = U("Handler", nil, {
        GetGlassLeft = function() return L end, GetGlassCenter = function() return C end, GetGlassRight = function() return R end,
    })
    local sel = U("Sel", nil, { selected = NULL })
    sel.IsSelectionEnabled = function() return enabled end
    sel.SetSelectedActor = function(self, a) self.selected = a end
    sel.GetSelectedActor = function(self) return self.selected end
    LIVE.BCS_MainGameSubsystem = { U("MainGame", nil, { GlassPlacementHandler = handler, MainGameDirector = DIRECTOR or NULL }) }
    LIVE.BCS_ActorSelectionSubsystem = { sel }
    return sel, L, C, R
end
"""


@pytest.fixture
def lua(tmp_path):
    L = lupa.LuaRuntime(unpack_returned_tuples=True)
    L.execute(PRELUDE, str(tmp_path))
    L.execute("local f = assert(loadfile(...)); f()", str(MOD))
    L.execute("DELAYED = {}")  # drop the start-up timers (tracker launch)
    return L


def mode(L):
    return L.eval("(FamuGestureTest.computeMode())")


def cmd(L, line):
    L.execute("FamuGestureTest.handleCommand(...)", "1 " + line)


def focused(L):
    return L.eval("FOCUSED and FOCUSED._name or ''")


def state(L):
    st = L.eval("FamuGestureTest.matchState()")
    return {k: st[k] for k in st}


def test_loads_and_registers_loop(lua):
    assert lua.eval("LOOP ~= nil")
    assert lua.eval("FamuGestureTest ~= nil")
    assert mode(lua) == "other"


def test_choice_focus_left_and_right(lua):
    lua.execute("W = makeChoice(); setActive(W)")
    assert mode(lua) == "choice"
    cmd(lua, "focus right")
    assert focused(lua) == "NavButtonRight"
    assert state(lua)["focus"] == "right"
    cmd(lua, "focus left")
    assert focused(lua) == "NavButtonLeft"
    cmd(lua, "focus up")
    assert focused(lua) == "HandCheckNav"


def test_hidden_widget_is_not_a_choice(lua):
    lua.execute("W = makeChoice(); W._visible = false; setActive(W)")
    assert mode(lua) == "other"


def test_cards_move_without_wrapping(lua):
    lua.execute("W = makeCards(3); setActive(W)")
    assert mode(lua) == "cards"
    cmd(lua, "card next")  # nothing focused yet -> first card
    assert focused(lua) == "Card_1"
    for _ in range(4):
        cmd(lua, "card next")
    assert focused(lua) == "Card_3"  # clamped, never jumps to the duel hand
    cmd(lua, "card prev")
    assert focused(lua) == "Card_2"
    st = state(lua)
    assert (st["cards"], st["card"]) == (3, 2)


def test_cards_duel_then_back_to_last_card(lua):
    lua.execute("W = makeCards(3); setActive(W)")
    cmd(lua, "card next")
    cmd(lua, "card next")
    cmd(lua, "focus right")
    assert focused(lua) == "WB_ChoiseHandItem_Right"
    cmd(lua, "focus card")  # left-hand confirm: go back to the card, not the duel hand
    assert focused(lua) == "Card_2"
    lua.execute("FOCUSED = nil")
    cmd(lua, "focus card")  # already on a card: focus stays, nothing re-focused
    assert focused(lua) == ""


def test_discard_mode_and_counter(lua):
    lua.execute("W = makeCards(4, true); setActive(W)")
    assert mode(lua) == "discard"
    assert state(lua)["discard"] == "1/2"


def test_glass_pick_during_select_glass_phase(lua):
    lua.execute("SEL = makeBoard(true); setActive(makeChoice())")  # a menu widget may stay active underneath
    assert mode(lua) == "choice"
    lua.execute("FamuGestureTest.setFrame(10); FamuGestureTest.onAbility('GA_MainGameState_SelectGlassPlayer', true)")
    assert mode(lua) == "glass"
    cmd(lua, "glass 0")
    assert lua.eval("SEL.selected._name") == "Glass_L"
    assert state(lua)["glass"] == 0
    cmd(lua, "glass 2")
    assert state(lua)["glass"] == 2
    lua.execute("FamuGestureTest.onAbility('GA_MainGameState_SelectGlassPlayer', false)")
    assert mode(lua) == "choice"


def test_trick_target_pick_counts_as_glass(lua):
    lua.execute("SEL = makeBoard(true); setActive(makeCards(3))")
    lua.execute("FamuGestureTest.setFrame(3); FamuGestureTest.onAbility('GA_SkillEffect_SelectGlass_CheckGlassAlcohol', true)")
    assert mode(lua) == "glass"


def test_phase_that_ends_inside_its_activation_is_not_active(lua):
    lua.execute("""SEL = makeBoard(true); setActive(makeChoice())
        FamuGestureTest.setFrame(7)
        FamuGestureTest.onAbility('GA_MainGameState_SelectGlassPlayer', false)
        FamuGestureTest.onAbility('GA_MainGameState_SelectGlassPlayer', true)""")
    assert mode(lua) == "choice"


def test_glass_without_widget_when_selection_enabled(lua):
    lua.execute("SEL = makeBoard(true); setActive(nil)")
    assert mode(lua) == "glass"
    lua.execute("SEL.IsSelectionEnabled = function() return false end")
    assert mode(lua) == "other"


def test_commands_in_wrong_mode_do_nothing(lua):
    cmd(lua, "focus right")
    cmd(lua, "card next")
    cmd(lua, "glass 1")
    assert focused(lua) == ""
    assert any("nothing to do" in s for s in lua.eval("LOG").values())


def test_state_file_follows_mode(lua, tmp_path):
    lua.execute("W = makeChoice(); setActive(W)")
    for _ in range(6):
        lua.eval("LOOP()")
    text = (tmp_path / "famugesture_state.txt").read_text(encoding="utf-8")
    assert "mode=choice" in text and "heartbeat=" in text and "focus=left" in text


def test_command_file_is_read_every_frame(lua, tmp_path):
    lua.execute("W = makeChoice(); setActive(W)")
    (tmp_path / "famugesture_cmd.txt").write_text("1 focus right\n", encoding="utf-8")
    lua.eval("LOOP()")
    assert focused(lua) == "NavButtonRight"


def test_match_flag_outside_and_inside_a_match(lua):
    lua.execute("SEL = makeBoard(false); setActive(U('WB_Title_C'))")
    lua.execute("FamuGestureTest.setFrame(1000)")
    st = state(lua)
    assert (st["mode"], st["match"]) == ("menu", 0)  # title screen: no keys
    lua.execute("FamuGestureTest.onAbility('GA_MainGameState_BustPlayer', true)")
    assert state(lua)["match"] == 1  # dialogue phase running
    lua.execute("FamuGestureTest.onAbility('GA_MainGameState_BustPlayer', false); FamuGestureTest.setFrame(1060)")
    assert state(lua)["match"] == 1  # just ended: still counts (gap between phases)
    lua.execute("FamuGestureTest.setFrame(1300)")
    assert state(lua)["match"] == 0


def test_possessed_director_means_in_match(lua):
    lua.execute("""DIRECTOR = U('Director', nil, { GetController = function() return U('PC') end })
        SEL = makeBoard(false); setActive(nil); FamuGestureTest.setFrame(5000)""")
    assert state(lua)["match"] == 1
    lua.execute("DIRECTOR.GetController = function() return NULL end")
    assert state(lua)["match"] == 0


def _set_contexts(L, *names):
    L.execute("""
        ACTIVE_IMC = {}
        for _, n in ipairs({...}) do ACTIVE_IMC[n] = true end
        function StaticFindObject(p) return U(p) end
        LIVE.EnhancedInputLocalPlayerSubsystem = { U("EI", nil, { HasMappingContext = function(self, imc, out)
            for n in pairs(ACTIVE_IMC) do
                if imc._name:find("IMC_" .. n .. ".", 1, true) then out.OutFoundPriority = 0; return true end
            end
            return false
        end }) }
    """, *names)


def test_main_game_input_context_means_in_match(lua):
    """Entering a match swaps IMC_Search for IMC_MainGame; that alone marks the match (seen in the real log)."""
    lua.execute("SEL = makeBoard(false); setActive(nil)")
    _set_contexts(lua, "Common", "Search")
    lua.execute("FamuGestureTest.setFrame(5999); LOOP()")  # frame 6000: full state write refreshes the contexts
    assert state(lua)["match"] == 0
    _set_contexts(lua, "Common", "MainGame")
    lua.execute("FamuGestureTest.setFrame(6059); LOOP()")
    st = state(lua)
    assert (st["mode"], st["match"]) == ("other", 1)


def test_phase_blueprints_are_preloaded_and_hooked(lua):
    lua.execute("""
        LOADED = {}
        function LoadAsset(objectPath)  -- the real one wants "<package>.<object>"
            local pkg = assert(objectPath:match("^(.-)%.[^/]+$"), "LoadAsset needs an object path")
            LOADED[pkg] = true
        end
        function StaticFindObject(p)
            local pkg = p:match("^(.-)%.")
            if pkg and LOADED[pkg] then return U(p) end
            return nil
        end
    """)
    assert lua.eval("FamuGestureTest.preloadAbilities()") is True
    hook = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_PlayDrinkToBoard." \
           "GA_MainGameState_PlayDrinkToBoard_C:K2_ActivateAbility"
    assert lua.eval(f"HOOKS['{hook}'] ~= nil")
    skill = "/Game/Bacchus/Gameplay/MainGame/SkillItem/Skill/Ability/GA_SkillEffect_SelectGlassTwice." \
            "GA_SkillEffect_SelectGlassTwice_C:K2_OnEndAbility"
    assert lua.eval(f"HOOKS['{skill}'] ~= nil")
    lua.execute("SEL = makeBoard(false); setActive(nil); FamuGestureTest.setFrame(9000)")
    lua.execute(f"HOOKS['{hook}']()")  # the first phase of a match now reaches the mod
    st = state(lua)
    assert st["phase"] == "PlayDrinkToBoard" and st["match"] == 1


def test_card_command_with_index_jumps_to_that_card(lua):
    lua.execute("W = makeCards(4); setActive(W)")
    cmd(lua, "card 2")
    assert focused(lua) == "Card_3"
    cmd(lua, "card 9")  # clamped to the last card
    assert focused(lua) == "Card_4"
    cmd(lua, "focus card")  # already on a card: stays there
    assert focused(lua) == "Card_4"


def test_cards_in_an_unnamed_box_are_found_from_the_focused_card(lua):
    """The real V2 widget keeps the cards in HorizontalBox_6, which is not a widget variable."""
    lua.execute("W = makeCards(4, false, 'HorizontalBox_6'); W.CurrentComponent = W.cards[2]; setActive(W)")
    assert lua.eval("FamuGestureTest.matchState().cards") == 4
    cmd(lua, "card 3")
    assert focused(lua) == "Card_4"
    cmd(lua, "focus right")  # focus leaves the cards: the box is remembered
    cmd(lua, "card 0")
    assert focused(lua) == "Card_1"


def test_cancel_clicks_the_trick_cancel_button_only_when_available(lua):
    lua.execute("""SEL = makeBoard(true); PRESSED = 0; AVAILABLE = true
        LIVE.BCS_MainGameSubsystem[1].TrickCancelButton = U('TrickCancel', nil, {
            IsSkipAvailable = function() return AVAILABLE end,
            HandleButtonClicked = function(self) PRESSED = PRESSED + 1 end,
            RequestSkip = function(self, source) error("UFunction expected 1 parameters, received 0") end })""")
    cmd(lua, "cancel")
    assert lua.eval("PRESSED") == 1
    lua.execute("AVAILABLE = false")
    cmd(lua, "cancel")
    assert lua.eval("PRESSED") == 1


def test_cancel_falls_back_to_request_skip_with_a_source_name(lua):
    lua.execute("""SEL = makeBoard(true); SOURCE = nil
        FName = FName or function(s) return {name = s} end
        LIVE.BCS_MainGameSubsystem[1].TrickCancelButton = U('TrickCancel', nil, {
            IsSkipAvailable = function() return true end,
            HandleButtonClicked = function(self) error("not callable") end,
            RequestSkip = function(self, source)
                if source == nil then error("UFunction expected 1 parameters, received 0") end
                SOURCE = type(source) == "table" and source.name or tostring(source); return true end })""")
    cmd(lua, "cancel")
    assert lua.eval("SOURCE") == "TrickCancel"


SELECTING = """
    SELECTED = {}
    LIVE.UINavPCComponent[1].SimulateSelect = function(self)
        SELECTED[#SELECTED + 1] = W.CurrentComponent._name
    end
"""


def selected(lua):
    lua.execute("flushDelayed()")
    t = lua.eval("SELECTED")
    return [t[i] for i in range(1, len(t) + 1)]


def test_press_right_selects_the_right_hand_only_after_it_has_the_focus(lua):
    lua.execute("W = makeCards(4); setActive(W); W.CurrentComponent = W.cards[3]" + SELECTING)
    cmd(lua, "press right")
    assert selected(lua) == ["WB_ChoiseHandItem_Right"]


def test_press_right_presses_nothing_when_the_focus_does_not_move(lua):
    # the card the left hand picked keeps the focus: selecting now would play it, so nothing is pressed
    lua.execute("W = makeCards(4); setActive(W); W.CurrentComponent = W.cards[3]"
                "; W.WB_ChoiseHandItem_Right.SetFocus = function() end" + SELECTING)
    cmd(lua, "press right")
    assert selected(lua) == []


def test_press_card_selects_that_card(lua):
    lua.execute("W = makeCards(4); setActive(W)" + SELECTING)
    cmd(lua, "press card 2")
    assert selected(lua) == ["Card_3"]


def test_press_is_only_for_card_screens(lua):
    lua.execute("W = makeChoice(); setActive(W)" + SELECTING)
    cmd(lua, "press right")
    assert selected(lua) == []


def test_press_waits_for_the_focus_to_settle_before_selecting(lua):
    # the select must not run in the same frame as the focus change (the game ignores it there)
    lua.execute("W = makeCards(4); setActive(W); W.CurrentComponent = W.cards[3]" + SELECTING)
    cmd(lua, "press right")
    assert lua.eval("#SELECTED") == 0 and lua.eval("#DELAYED") == 1
    assert selected(lua) == ["WB_ChoiseHandItem_Right"]


def test_press_selects_at_once_when_the_focus_is_already_there(lua):
    lua.execute("W = makeCards(4); setActive(W); W.CurrentComponent = W.WB_ChoiseHandItem_Right" + SELECTING)
    cmd(lua, "press right")
    assert lua.eval("#SELECTED") == 1
