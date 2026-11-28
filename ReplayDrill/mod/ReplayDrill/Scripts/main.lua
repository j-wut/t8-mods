-- ReplayDrill: watches a TEKKEN 8 replay for defense you can drill, then
-- sends you to practice with those situations loaded on the dummy.
--
--   * during the replay: records breakable throws that landed, and string
--     hits that could have been ducked or sidestepped without guessing
--     (no 50/50 at that point of the string)
--   * when the replay ends: a menu on the game's screen lists them, with an
--     option to open practice against that character
--   * when practice starts: the attacker's inputs for each situation are
--     written into the dummy's recording slots, playback set to random
--
-- dlls/main.dll does the memory work (see src/native/main.cpp); this script
-- does the game-side work and the analysis (Scripts/rd/*.lua).

package.path = "Mods/ReplayDrill/Scripts/?.lua;Mods\\ReplayDrill\\Scripts\\?.lua;" .. package.path

local ini = require("rd.ini")
local config = require("rd.config")
local Detector = require("rd.detector")
local Knowledge = require("rd.knowledge")
local frames = require("rd.frames")

local MOD = "Mods/ReplayDrill/"
local INI_PATH = MOD .. "ReplayDrill.ini"
local CMD_FILE = "ReplayDrill_cmd.txt"
local STATUS_FILE = "ReplayDrill_status.txt"
local FRAMES_FILE = "ReplayDrill_frames.txt"
local DRILLS_FILE = "ReplayDrill_drills.txt"
local WIDGETS_LOG = "ReplayDrill_widgets.log"
local DISCOVER_LOG = "ReplayDrill_discover.log"

local raw, cfg
local function load_cfg()
    raw = ini.load(INI_PATH) or {}
    cfg = config.from_ini(raw)
end
load_cfg()
local kb = Knowledge.new(MOD .. "knowledge")

-- ---- helpers ----------------------------------------------------------------
local function safe(fn) local ok, v = pcall(fn); if ok then return v end end
local function valid(o) return o ~= nil and safe(function() return o:IsValid() end) == true end
local function visible(o) return valid(o) and safe(function() return o:IsVisible() end) == true end
local function text_of(w) return safe(function() return w:GetText():ToString() end) end
local function sec(name) return raw[name] or {} end

local function append_file(name, s)
    local f = io.open(name, "ab"); if not f then return end
    f:write(s); f:close()
end
local function write_file(name, s)
    local f = io.open(name, "wb"); if not f then return end
    f:write(s); f:close()
end
local function log(s) print("[ReplayDrill] " .. s .. "\n") end
local function cmd(line) append_file(CMD_FILE, line .. "\n") end
local function later(ms, fn)
    if not pcall(function() ExecuteWithDelay(ms, fn) end) then fn() end
end

local function status()
    local f = io.open(STATUS_FILE, "rb"); if not f then return {} end
    local s = f:read("a"); f:close()
    local t = {}
    for k, v in s:gmatch("(%w+) ([^\n]*)") do t[k] = v end
    return t
end

local function setup_hint()
    local st = status()
    if not st.mode then return "main.dll is not running (check UE4SS.log)" end
    if st.players ~= "ok" then return "player offsets not set or not resolving: see VERIFY.md" end
    if tonumber(st.fields or "0") == 0 then return "no [fields] offsets set: see VERIFY.md" end
    return nil
end

-- ---- on-screen text, inside the game's own widgets ----------------------------
-- A TextBlock is created and added to the root panel of a visible game widget.
-- If that fails, the text is put in front of a text field the widget already has.
local recent = {}        -- recently created game widgets, newest last
local ui = { tb = nil, borrowed = nil, borrowed_text = nil, token = 0 }

local function pick_host()
    for i = #recent, 1, -1 do
        if visible(recent[i]) then return recent[i] end
    end
end

local function clear_text()
    ui.token = ui.token + 1
    ExecuteInGameThread(function()
        if valid(ui.tb) then pcall(function() ui.tb:RemoveFromParent() end) end
        if valid(ui.borrowed) and ui.borrowed_text then pcall(function() ui.borrowed:SetText(FText(ui.borrowed_text)) end) end
        ui.tb, ui.borrowed, ui.borrowed_text = nil, nil, nil
    end)
end

local function borrow_text(host, text)
    local found
    pcall(function()
        local cls = host:GetClass()
        while valid(cls) and not found do
            cls:ForEachProperty(function(prop)
                if found then return end
                local name = safe(function() return prop:GetFName():ToString() end)
                local v = name and safe(function() return host[name] end)
                if type(v) == "userdata" and valid(v) and visible(v) and text_of(v) then found = v end
            end)
            if (safe(function() return cls:GetFName():ToString() end) or "") == "UserWidget" then break end
            cls = safe(function() return cls:GetSuperStruct() end)
        end
    end)
    if not found then return false end
    ui.borrowed, ui.borrowed_text = found, text_of(found)
    return pcall(function() found:SetText(FText(text .. "\n" .. (ui.borrowed_text or ""))) end)
end

local function show_text(text, hide_after_ms)
    ui.token = ui.token + 1
    local mine = ui.token
    ExecuteInGameThread(function()
        if valid(ui.tb) and pcall(function() ui.tb:SetText(FText(text)) end) then return end
        if valid(ui.borrowed) then
            if pcall(function() ui.borrowed:SetText(FText(text .. "\n" .. (ui.borrowed_text or ""))) end) then return end
        end
        local host = pick_host()
        if not host then log(text); return end
        local ok = pcall(function()
            local tb = StaticConstructObject(StaticFindObject("/Script/UMG.TextBlock"), host.WidgetTree)
            tb:SetText(FText(text))
            local slot = host.WidgetTree.RootWidget:AddChild(tb)
            pcall(function() slot:SetAutoSize(true) end)
            pcall(function() slot:SetPosition({ X = 96.0, Y = 140.0 }) end)
            pcall(function() slot:SetZOrder(1000) end)
            ui.tb = tb
        end)
        if not ok and not borrow_text(host, text) then log(text) end
    end)
    if hide_after_ms then
        later(hide_after_ms, function() if ui.token == mine then clear_text() end end)
    end
end

-- ---- scenes ---------------------------------------------------------------------
local function patterns(v) local t = {}; for _, p in ipairs(ini.list(v)) do t[#t + 1] = p end; return t end
local function matches(name, inc, exc)
    for _, p in ipairs(exc or {}) do if name:find(p, 1, true) then return false end end
    for _, p in ipairs(inc) do if name:find(p, 1, true) then return true end end
    return false
end
local SCENES = {}
local function build_scenes()
    SCENES.replay = { inc = patterns(sec("scenes").replay), exc = patterns(sec("scenes").replay_exclude) }
    SCENES.practice = { inc = patterns(sec("scenes").practice), exc = {} }
end
build_scenes()
local widgets = { replay = {}, practice = {} }
local active = { replay = false, practice = false }
local seen_classes = {}

pcall(function()
    NotifyOnNewObject("/Script/UMG.UserWidget", function(w)
        local cls = safe(function() return w:GetClass():GetFName():ToString() end) or ""
        if cls == "" or cls:find("ReplayDrill", 1, true) then return end
        if not seen_classes[cls] then
            seen_classes[cls] = true
            append_file(WIDGETS_LOG, os.date("%Y-%m-%d %H:%M:%S ") .. cls .. "\n")
        end
        recent[#recent + 1] = w
        if #recent > 40 then table.remove(recent, 1) end
        for name, s in pairs(SCENES) do
            if matches(cls, s.inc, s.exc) then table.insert(widgets[name], w) end
        end
    end)
end)

local function scene_visible(name)
    local list, any = widgets[name], false
    for i = #list, 1, -1 do
        if not valid(list[i]) then table.remove(list, i)
        elseif visible(list[i]) then any = true end
    end
    return any
end

-- ---- replay capture ------------------------------------------------------------
local cap = nil           -- current capture
local result = nil        -- findings of the last replay, by attacking side
local menu = nil          -- { side = 1|2 } while the end-of-replay menu is up
local pending = nil       -- drills waiting for practice to start
local manual = false

local function start_capture()
    if cap then return end
    clear_text()
    menu, result = nil, nil
    os.remove(FRAMES_FILE)
    cmd("mode replay")
    cap = { det = Detector.new(cfg, kb), tail = frames.tail(FRAMES_FILE), n = 0 }
    log("replay capture started")
end

local function pump()
    if not cap then return end
    local c = cap
    pcall(function() c.n = c.n + frames.read_new(c.tail, function(fr) c.det:on_frame(fr) end) end)
end

local function opponent_name(side)
    local list = result and result[side] or {}
    return config.char_name(cfg, list[1] and list[1].char)
end

local function slot_count()
    local n = ini.number(sec("recording").slot_count, 0)
    return n > 0 and n or 8
end

local function render_menu()
    local keys = sec("keys")
    local side = menu.side
    local list = result[side] or {}
    local name = opponent_name(side)
    local throws, strings = 0, 0
    for _, f in ipairs(list) do if f.kind == "throw" then throws = throws + 1 else strings = strings + 1 end end
    local lines = {}
    if #list == 0 then
        lines[1] = string.format("ReplayDrill: nothing to drill against P%d in this replay", side)
    else
        lines[1] = string.format("ReplayDrill: %d breakable throw%s, %d escapable string%s by %s (P%d)",
            throws, throws == 1 and "" or "s", strings, strings == 1 and "" or "s", name, side)
        for i = 1, math.min(#list, slot_count()) do
            lines[#lines + 1] = string.format("  %d. %s", i, Detector.describe(list[i], name))
        end
        if #list > slot_count() then lines[#lines + 1] = string.format("  (+%d more, the most frequent are kept)", #list - slot_count()) end
    end
    local opts = {}
    if #list > 0 then opts[#opts + 1] = string.format("[%s] Practice vs %s with these", keys.practice or "F6", name) end
    opts[#opts + 1] = string.format("[%s] Other player", keys.switch_side or "F7")
    opts[#opts + 1] = string.format("[%s] Close", keys.dismiss or "F8")
    lines[#lines + 1] = table.concat(opts, "    ")
    show_text(table.concat(lines, "\n"))
end

local function stop_capture()
    if not cap then return end
    pump()
    cmd("mode idle")
    local c = cap
    cap = nil
    result = c.det:finish()
    log(string.format("replay capture ended: %d frames, %d/%d findings", c.n, #result[1], #result[2]))
    if c.n == 0 then
        show_text("ReplayDrill: no frame data from this replay. " .. (setup_hint() or "Is main.dll loaded?"), 12000)
        result = nil
        return
    end
    menu = { side = (#result[1] > #result[2]) and 1 or 2 }
    render_menu()
end

LoopAsync(200, function() pump(); return false end)

-- ---- practice ---------------------------------------------------------------------
local function try_launch(char_id)
    local p = sec("practice")
    if not p.launch_object or p.launch_object == "" or not p.launch_function or p.launch_function == "" then return false end
    local ok = false
    ExecuteInGameThread(function()
        ok = pcall(function()
            local obj = FindFirstOf(p.launch_object)
            if not valid(obj) then error("no " .. p.launch_object) end
            if p.character_property and p.character_property ~= "" and char_id then obj[p.character_property] = char_id end
            obj[p.launch_function](obj)
        end)
        if not ok then log("practice launch failed; open practice by hand") end
    end)
    return true
end

local function go_practice()
    if not menu or not result then return end
    local list = result[menu.side] or {}
    if #list == 0 then return end
    local char_id = list[1].char
    local dummy_side = ini.number(sec("recording").dummy_side, 2)
    local swap = nil
    if menu.side ~= dummy_side then
        swap = { ini.number(sec("values")["input.left_bit"], 0), ini.number(sec("values")["input.right_bit"], 0) }
    end
    write_file(DRILLS_FILE, frames.drill_file(char_id, list, slot_count(), swap))
    pending = { char = char_id, count = math.min(#list, slot_count()), name = opponent_name(menu.side) }
    menu = nil
    if try_launch(char_id) then
        show_text(string.format("ReplayDrill: opening practice vs %s...", pending.name), 8000)
    else
        show_text(string.format("ReplayDrill: open Practice with %s as the opponent. %d drill%s load when it starts.",
            pending.name, pending.count, pending.count == 1 and "" or "s"), 15000)
    end
end

local function load_pending(force)
    if not pending then return end
    local p = pending
    cmd("mode practice")
    later(1500, function()
        -- Check the dummy is the right character before overwriting its recordings.
        local dummy = ini.number(sec("recording").dummy_side, 2)
        local t = frames.tail(FRAMES_FILE)
        local last
        pcall(function() frames.read_new(t, function(fr) last = fr end) end)
        local got = last and last.p[dummy] and last.p[dummy].char_id
        if not force and got and p.char and got ~= p.char then
            show_text(string.format("ReplayDrill: the dummy is %s, these drills are for %s. Pick %s, or press %s to load anyway.",
                config.char_name(cfg, got), p.name, p.name, sec("keys").practice or "F6"), 15000)
            cmd("mode idle")
            return
        end
        cmd("load")
        later(800, function()
            cmd("mode idle")
            local st = status()
            local msg = st.last or "no reply from main.dll"
            if msg:find("^load: %d+ slots written") then
                pending = nil
                show_text(string.format("ReplayDrill: %s. Set the dummy to playback (random) and defend.", msg:sub(7)), 10000)
            else
                show_text("ReplayDrill: " .. msg, 15000)
            end
        end)
    end)
end

-- ---- scene polling -----------------------------------------------------------------
LoopAsync(250, function()
    ExecuteInGameThread(function()
        for name in pairs(SCENES) do
            local now = scene_visible(name)
            if now ~= active[name] then
                active[name] = now
                if name == "replay" and not manual then
                    if now then start_capture() else stop_capture() end
                elseif name == "practice" and now then
                    load_pending(false)
                end
            end
        end
    end)
    return false
end)

-- ---- calibration ---------------------------------------------------------------------
local dump_n = 0
local function discover()
    cmd("find")
    ExecuteInGameThread(function()
        local pats = { "Replay", "Practice", "Training", "Recording", "Dummy", "Battle" }
        local out, classes = { os.date("%Y-%m-%d %H:%M:%S") .. " objects matching " .. table.concat(pats, ",") }, {}
        local n = 0
        pcall(function()
            ForEachUObject(function(obj)
                if n >= 4000 then return end
                local full = safe(function() return obj:GetFullName() end) or ""
                for _, p in ipairs(pats) do
                    if full:find(p, 1, true) then
                        n = n + 1
                        out[#out + 1] = full
                        if full:find("^Class ") and #classes < 200 then classes[#classes + 1] = obj end
                        break
                    end
                end
            end)
        end)
        for _, cls in ipairs(classes) do
            out[#out + 1] = "functions of " .. (safe(function() return cls:GetFullName() end) or "?")
            pcall(function()
                cls:ForEachFunction(function(fn)
                    out[#out + 1] = "  " .. (safe(function() return fn:GetFName():ToString() end) or "?")
                end)
            end)
        end
        append_file(DISCOVER_LOG, table.concat(out, "\n") .. "\n\n")
        show_text(string.format("ReplayDrill: logged %d objects to %s; moveset scan running -> ReplayDrill_found.txt", n, DISCOVER_LOG), 10000)
    end)
end

-- ---- keys ------------------------------------------------------------------------------
local function bind(name, default, fn)
    local k = sec("keys")[name] or default
    if not pcall(function() RegisterKeyBind(Key[k], function() pcall(fn) end) end) then
        log("could not bind " .. tostring(k) .. " for " .. name)
    end
end

bind("practice", "F6", function()
    if menu then go_practice() elseif pending then load_pending(true) end
end)
bind("switch_side", "F7", function()
    if menu then menu.side = 3 - menu.side; render_menu() end
end)
bind("dismiss", "F8", function()
    if menu or pending then menu = nil; clear_text() end
end)
bind("capture", "F9", function()
    if cap then manual = false; stop_capture()
    else manual = true; start_capture(); show_text("ReplayDrill: capturing (press again at the end of the replay)", 4000) end
end)
bind("dump", "F10", function()
    dump_n = dump_n + 1
    cmd("dump " .. dump_n)
    show_text(string.format("ReplayDrill: dump %d -> ReplayDrill_dump_%d_p1.bin / _p2.bin", dump_n, dump_n), 4000)
end)
bind("discover", "F11", discover)
bind("reload", "F5", function()
    load_cfg()
    build_scenes()
    cmd("reload")
    show_text("ReplayDrill: settings reloaded" .. (setup_hint() and (" (" .. setup_hint() .. ")") or ""), 5000)
end)

cmd("reload")
log("loaded")
