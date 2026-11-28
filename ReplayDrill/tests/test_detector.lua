-- Run with: python3 tests/run_tests.py
local config = require("rd.config")
local ini = require("rd.ini")
local Detector = require("rd.detector")
local Knowledge = require("rd.knowledge")
local frames = require("rd.frames")

local INI = [[
[values]
level.high = 1
level.mid = 2
level.low = 3
outcome.hit = 1
outcome.block = 2
outcome.thrown = 3
outcome.broke = 4
outcome.counter = 5
break.1 = 1
break.2 = 2
break.1+2 = 3
[detect]
neutral_move_ids = 32769, 32770
pre_frames = 4
tail_frames = 10
min_gap_frames = 3
[characters]
8 = Kazuya
]]

local cfg = config.from_ini(ini.parse(INI))

local passed, failed = 0, 0
local function check(name, cond, msg)
    if cond then passed = passed + 1 else failed = failed + 1; print("FAIL " .. name .. (msg and (": " .. msg) or "")) end
end

-- A replay script: list of segments { n, a = attacker fields, d = defender fields }.
-- The attacker is player 2, the defender player 1.
local function run(segments, kb)
    local det = Detector.new(cfg, kb or Knowledge.new(nil))
    local f = 0
    for _, seg in ipairs(segments) do
        for i = 1, seg.n do
            f = f + 1
            local a = { frame = f, char_id = 8, move_id = 32769, input = 0 }
            for k, v in pairs(seg.a or {}) do a[k] = v end
            if seg.press and i == 1 then a.input = seg.press end
            local d = { frame = f, char_id = 3, move_id = 32769, stun = 0 }
            for k, v in pairs(seg.d or {}) do d[k] = v end
            det:on_frame({ frame = f, p = { d, a } })
        end
    end
    return det:finish()
end

local idle = { n = 20 }
local function mv(id, level, n, d, extra)
    local a = { move_id = id, hit_level = level }
    for k, v in pairs(extra or {}) do a[k] = v end
    return { n = n or 10, a = a, d = d, press = id }
end
local BLOCK = { outcome = 2, stun = 5 }
local HITD = { outcome = 1, stun = 9 }
local FREE = { stun = 0 }

-- 1. Breakable throw
do
    local r = run({ idle, mv(500, 0, 30, { outcome = 3, stun = 30 }, { is_throw = 1, throw_break = 1 }), idle })
    check("throw found", #r[2] == 1 and r[2][1].kind == "throw" and r[2][1]["break"] == "1")
    check("throw inputs carry pre-roll", r[2][1] and #r[2][1].inputs > 30 and r[2][1].inputs[5] == 500, r[2][1] and tostring(r[2][1].inputs[5]))
    check("nothing against attacker side 1", #r[1] == 0)
    local b = run({ idle, mv(500, 0, 30, { outcome = 4, stun = 10 }, { is_throw = 1, throw_break = 1 }), idle })
    check("broken throw ignored", #b[2] == 0)
    local u = run({ idle, mv(501, 0, 30, { outcome = 3, stun = 30 }, { is_throw = 1, throw_break = 9 }), idle })
    check("unbreakable throw ignored", #u[2] == 0)
    local q = run({ idle, mv(502, 0, 30, { outcome = 3, stun = 30 }, { is_throw = 1 }), idle })
    check("throw with unknown break kept as ?", #q[2] == 1 and q[2][1]["break"] == "?")
end

-- 2. Duckable high after a blocked mid
local duck_string = { idle, mv(100, 2, 12, BLOCK), mv(101, 1, 15, HITD), idle }
do
    local r = run(duck_string)
    check("duck found", #r[2] == 1 and r[2][1].kind == "duck" and r[2][1].hit == 2, #r[2] .. "")
    check("duck levels", r[2][1] and r[2][1].levels == "m,h")
    local inp = r[2][1] and r[2][1].inputs or {}
    local saw100, saw101 = false, false
    for _, v in ipairs(inp) do if v == 100 then saw100 = true end; if v == 101 then saw101 = true end end
    check("duck drill holds both inputs", saw100 and saw101)
    check("describe", Detector.describe(r[2][1], "Kazuya") == "Duck hit 2 vs Kazuya (m,h)", Detector.describe(r[2][1], "Kazuya"))
end

-- 3. Same parent also has a mid follow-up in this replay: ducking is a guess, no flag
do
    local r = run({ idle, mv(100, 2, 12, BLOCK), mv(101, 1, 15, HITD), idle,
                         mv(100, 2, 12, BLOCK), mv(102, 2, 15, BLOCK), idle })
    local ducks = 0
    for _, f in ipairs(r[2]) do if f.kind == "duck" then ducks = ducks + 1 end end
    check("mid alternative cancels duck", ducks == 0)
end

-- 4. Natural combo: first hit lands, high follows with no gap: not duckable
do
    local r = run({ idle, mv(100, 2, 12, HITD), mv(101, 1, 15, HITD), idle })
    check("NC high not flagged", #r[2] == 0, #r[2] .. "")
end

-- 5. Sidestep a delayed mid after a gap
local function step_string(extra, between)
    return { idle, mv(200, 2, 10, BLOCK), { n = 6, a = { move_id = 200, hit_level = 2 }, d = FREE },
             mv(201, 2, 15, HITD, extra), idle }
end
do
    local r = run(step_string())
    check("step found", #r[2] == 1 and r[2][1].kind == "step" and r[2][1].gap >= 3, #r[2] .. "")
    local h = run(step_string({ homing = 1 }))
    check("homing not flagged", #h[2] == 0)
    -- Parent 200 shown with a low and a mid follow-up: a real 50/50, no step flag.
    local kb = Knowledge.new(nil)
    kb:add(8, 200, 202, "low")
    local mix = run(step_string(), kb)
    check("mid/low mixup not flagged", #mix[2] == 0)
    -- Low-only alternative is not a 50/50 for a step.
    local kb2 = Knowledge.new(nil)
    kb2:add(8, 200, 203, "mid")
    local ok = run(step_string(), kb2)
    check("mid-only alternatives still steppable", #ok[2] == 1)
end

-- 5b. Outcome field stays "block" across two hits; the stun counter restarts.
do
    local det = Detector.new(cfg, Knowledge.new(nil))
    local f = 0
    local function fr(move, level, outcome, stun)
        f = f + 1
        det:on_frame({ frame = f, p = { { char_id = 3, move_id = 32769, outcome = outcome, stun = stun },
                                        { char_id = 8, move_id = move, hit_level = level, input = 0 } } })
    end
    for _ = 1, 10 do fr(32769, nil, nil, 0) end
    for i = 1, 10 do fr(300, 2, 2, 11 - i) end        -- blocked, stun counts down 10..1
    for i = 1, 4 do fr(300, 2, 2, 0) end              -- defender free 4 frames
    for i = 1, 10 do fr(301, 2, 2, i == 1 and 0 or 12 - i) end
    for i = 1, 10 do fr(302, 2, 1, 15 - i) end        -- third hit lands after no gap
    for _ = 1, 20 do fr(32769, nil, nil, 0) end
    local r = det:finish()
    local s = det.side[2].strings[1]
    check("restun gives hit 2 an outcome", s and s.moves[2].outcome == "block", s and tostring(s.moves[2].outcome))
    check("restun gap measured", s and s.moves[2].gap == 5, s and tostring(s.moves[2].gap))
    check("no-gap hit not steppable", #r[2] == 0, tostring(#r[2]))
end

-- 6. Repeats are counted
do
    local r = run({ idle, mv(100, 2, 12, BLOCK), mv(101, 1, 15, HITD), idle,
                         mv(100, 2, 12, BLOCK), mv(101, 1, 15, HITD), idle })
    check("repeat counted", #r[2] == 1 and r[2][1].count == 2)
end

-- 7. Knowledge persists per character
do
    local dir = os.getenv("RD_TMP")
    local kb = Knowledge.new(dir)
    kb:add(8, 1, 2, "mid")
    kb:save()
    local kb2 = Knowledge.new(dir)
    check("knowledge saved", kb2:levels_after(8, 1).mid == true)
end

-- 8. Frame lines and drill file
do
    local fr = frames.parse_line("F 10 8 100 2 0 - 1 5 16 - | 10 3 32769 - 0 - - 0 0 -")
    check("parse frame", fr and fr.frame == 10 and fr.p[1].move_id == 100 and fr.p[1].throw_break == nil and fr.p[2].stun == 0)
    check("bad line", frames.parse_line("garbage") == nil)
    local txt = frames.drill_file(8, { { inputs = { 1, 255 } }, { inputs = { 16 } } }, 1)
    check("drill file", txt == "RDD1\nchar 8\nslot 1 2 1,ff\nend\n", txt)
    check("mirror", frames.mirror(0x14, 0x4, 0x8) == 0x18 and frames.mirror(0x1, 0x4, 0x8) == 0x1 and frames.mirror(0xC, 0x4, 0x8) == 0xC)
    check("mirrored drill", frames.drill_file(8, { { inputs = { 4 } } }, 1, { 4, 8 }) == "RDD1\nchar 8\nslot 1 1 8\nend\n")
    check("char name", config.char_name(cfg, 8) == "Kazuya" and config.char_name(cfg, 99) == "character 99")
end

print(string.format("%d passed, %d failed", passed, failed))
return failed
