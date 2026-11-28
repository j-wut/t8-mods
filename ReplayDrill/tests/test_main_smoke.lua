-- Runs main.lua against a stand-in for the UE4SS Lua API, in a temp folder
-- laid out like the game's Win64 folder. The test plays the DLL's part by
-- writing the frame stream itself.
local failed = 0
local say = print
local function check(name, cond, msg) if not cond then failed = failed + 1; say("FAIL " .. name .. (msg and (": " .. msg) or "")) end end

local loops, keys, notify, shown = {}, {}, nil, {}
local function obj(t) t.IsValid = function() return true end; return t end
local replay_widget = obj({ vis = false })
replay_widget.IsVisible = function(self) return self.vis end
replay_widget.GetClass = function() return { GetFName = function() return { ToString = function() return "WBP_UI_ReplayHUD_C" end } end } end
local root = { AddChild = function(self, tb) return { SetAutoSize = function() end, SetPosition = function() end, SetZOrder = function() end } end }
replay_widget.WidgetTree = { RootWidget = root }

NotifyOnNewObject = function(_, fn) notify = fn end
LoopAsync = function(_, fn) loops[#loops + 1] = fn end
ExecuteInGameThread = function(fn) fn() end
ExecuteWithDelay = function(_, fn) end      -- timers never fire in this test
RegisterKeyBind = function(k, fn) keys[k] = fn end
Key = setmetatable({}, { __index = function(_, k) return k end })
FText = function(s) return s end
StaticFindObject = function() return {} end
StaticConstructObject = function()
    local tb = obj({})
    tb.SetText = function(self, s) shown[#shown + 1] = s end
    tb.RemoveFromParent = function() end
    return tb
end
print = function() end

local function tick() for _, fn in ipairs(loops) do fn() end end

dofile("Mods/ReplayDrill/Scripts/main.lua")
check("keys bound", keys.F6 and keys.F7 and keys.F8 and keys.F9)
notify(replay_widget)
replay_widget.vis = true
tick()

-- Act as the DLL: a mid that is blocked, then a high that hits, from player 2.
local f = io.open("ReplayDrill_frames.txt", "wb")
local n = 0
local function frame(p2move, p2level, p1outcome, p1stun)
    n = n + 1
    f:write(string.format("F %d 3 32769 - 0 - %s %d 0 - | %d 8 %d %s 0 - - 0 %d -\n",
        n, p1outcome or "-", p1stun or 0, n, p2move, p2level or "-", p2move))
end
for _ = 1, 20 do frame(32769) end
for _ = 1, 12 do frame(100, 2, 2, 5) end
for _ = 1, 15 do frame(101, 1, 1, 9) end
for _ = 1, 40 do frame(32769) end
f:close()
tick()
replay_widget.vis = false
-- The screen shown after the replay hosts the menu.
local after = obj({ WidgetTree = { RootWidget = root } })
after.IsVisible = function() return true end
after.GetClass = function() return { GetFName = function() return { ToString = function() return "WBP_UI_ReplayEndMenu_C" end } end } end
notify(after)
tick()
local menu = shown[#shown] or ""
check("menu shown", menu:find("ReplayDrill: 0 breakable throws, 1 escapable string by Kazuya %(P2%)") ~= nil, menu)
check("menu lists duck", menu:find("Duck hit 2 vs Kazuya %(m,h%)") ~= nil, menu)
check("menu option", menu:find("%[F6%] Practice vs Kazuya") ~= nil, menu)

keys.F6()
local d = io.open("ReplayDrill_drills.txt", "rb")
local drills = d and d:read("a") or ""
if d then d:close() end
check("drill file written", drills:find("^RDD1\nchar 8\nslot 1 %d+ ") ~= nil, drills)
check("practice prompt", (shown[#shown] or ""):find("open Practice with Kazuya") ~= nil, shown[#shown])
local c = io.open("ReplayDrill_cmd.txt", "rb")
local cmds = c and c:read("a") or ""
if c then c:close() end
check("commands sent", cmds:find("mode replay") and cmds:find("mode idle"), cmds)
return failed
