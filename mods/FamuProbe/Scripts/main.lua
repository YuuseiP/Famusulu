-- FamuProbe: discovery mod for PUKEY GODDESS SHOT TRICK.
-- Logs game-specific objects, ability activations and dumps reflection data.
local TAG = "[FamuProbe] "
local function log(fmt, ...)
    print(TAG .. string.format(fmt, ...) .. "\n")
end

log("loaded")

local function safe(fn, ...)
    local ok, err = pcall(fn, ...)
    if not ok then log("error: %s", tostring(err)) end
end

local function isGame(path)
    return path:find("/Game/Bacchus", 1, true) ~= nil or path:find("/Script/Bacchus", 1, true) ~= nil
end

-- Abilities: log each new class once and hook its activate / end events.
local hookedClasses = {}
local function hookAbilityClass(classPath)
    if hookedClasses[classPath] then return end
    hookedClasses[classPath] = true
    for _, fnName in ipairs({ "K2_ActivateAbility", "K2_OnEndAbility" }) do
        local full = classPath .. ":" .. fnName
        local ok = pcall(RegisterHook, full, function(Context)
            log("ability %s %s", fnName == "K2_ActivateAbility" and "ACTIVATE" or "END", classPath)
        end)
        if ok then log("hooked %s", full) end
    end
end

NotifyOnNewObject("/Script/GameplayAbilities.GameplayAbility", function(obj)
    safe(function()
        local cls = obj:GetClass():GetFullName()
        local path = cls:match("^%S+%s+(.+)$") or cls
        if isGame(path) and not hookedClasses[path] then
            log("new ability class %s", path)
            ExecuteWithDelay(100, function()
                ExecuteInGameThread(function() safe(hookAbilityClass, path) end)
            end)
        end
    end)
end)

RegisterBeginPlayPostHook(function(Actor)
    safe(function()
        local a = Actor:get()
        local cls = a:GetClass():GetFullName()
        if isGame(cls) then log("beginplay %s", cls) end
    end)
end)

local function dumpAll()
    log("dumping objects + usmap ...")
    safe(DumpAllObjects)
    safe(DumpUSMAP)
    log("dump done")
end

-- Ctrl+F9: dump again later (e.g. mid-match, when more classes are loaded).
RegisterKeyBind(Key.F9, { ModifierKey.CONTROL }, function()
    ExecuteInGameThread(dumpAll)
end)

-- Dev-only eval channel (FamuProbe is never shipped): runs %TEMP%\famuprobe_eval.lua in the game thread,
-- writes what out() collected to %TEMP%\famuprobe_out.txt and ends it with "--done <id>".
local TEMP = os.getenv("TEMP") or "."
local EVAL, OUT = TEMP .. "\\famuprobe_eval.lua", TEMP .. "\\famuprobe_out.txt"

local function name(o)
    if o == nil then return "nil" end
    local ok, n = pcall(function() return o:GetFullName() end)
    return ok and n or tostring(o)
end

local SAFE_TYPES = { BoolProperty = true, IntProperty = true, Int64Property = true, FloatProperty = true,
    DoubleProperty = true, ByteProperty = true, EnumProperty = true, NameProperty = true, ObjectProperty = true,
    ClassProperty = true }

local function props(o, filter)
    local lines = {}
    local cls = o:GetClass()
    while cls and cls:IsValid() do
        local cname = cls:GetFName():ToString()
        cls:ForEachProperty(function(p)
            local n = p:GetFName():ToString()
            if not filter or n:lower():find(filter:lower(), 1, true) then
                local ptype = p:GetClass():GetFName():ToString()
                local sv = "-"
                -- Only read value types UE4SS converts safely; reading some others crashed the game.
                if SAFE_TYPES[ptype] then
                    local ok, v = pcall(function() return o[n] end)
                    sv = ok and tostring(v) or "?"
                    if ok and type(v) == "userdata" then
                        local ok2, fn = pcall(function() return v:GetFullName() end)
                        if ok2 then sv = fn end
                        if ptype == "NameProperty" then
                            local ok3, s3 = pcall(function() return v:ToString() end)
                            if ok3 then sv = s3 end
                        end
                    end
                end
                lines[#lines + 1] = string.format("%s.%s [%s] = %s", cname, n, ptype, sv)
            end
        end)
        cls = cls:GetSuperStruct()
        local sn = cls and cls:GetFName():ToString() or ""
        if sn == "UserWidget" or sn == "Actor" or sn == "GameplayAbility" or sn == "Object" then break end
    end
    return lines
end

local function funcs(o, filter)
    local lines = {}
    local cls = o:IsClass() and o or o:GetClass()
    while cls and cls:IsValid() do
        local cname = cls:GetFName():ToString()
        if cname == "UserWidget" or cname == "Actor" or cname == "Object" then break end
        cls:ForEachFunction(function(f)
            local n = f:GetFName():ToString()
            if not filter or n:lower():find(filter:lower(), 1, true) then lines[#lines + 1] = cname .. ":" .. n end
        end)
        cls = cls:GetSuperStruct()
    end
    return lines
end

local function all(className)
    local r = {}
    for _, o in ipairs(FindAllOf(className) or {}) do
        if o:IsValid() and not o:GetFullName():find("Default__", 1, true) then r[#r + 1] = o end
    end
    return r
end

local lastEval = ""
LoopInGameThreadAfterFrames(15, function()
    local f = io.open(EVAL, "r")
    if not f then return false end
    local code = f:read("a"); f:close()
    if code == "" or code == lastEval then return false end
    lastEval = code
    local id = code:match("^%-%-id (%S+)") or "?"
    local buf = {}
    local function out(...)
        local parts = {}
        for i = 1, select("#", ...) do
            local v = select(i, ...)
            if type(v) == "table" then v = table.concat(v, "\n") end
            parts[#parts + 1] = tostring(v)
        end
        buf[#buf + 1] = table.concat(parts, " ")
    end
    local env = setmetatable({ out = out, name = name, props = props, funcs = funcs, all = all, dumpAll = dumpAll },
        { __index = _G })
    local chunk, err = load(code, "eval", "t", env)
    if chunk then
        local ok, e = pcall(chunk)
        if not ok then out("ERROR: " .. tostring(e)) end
    else
        out("COMPILE ERROR: " .. tostring(err))
    end
    local o = io.open(OUT, "w")
    o:write(table.concat(buf, "\n") .. "\n--done " .. id .. "\n"); o:close()
    return false
end)
