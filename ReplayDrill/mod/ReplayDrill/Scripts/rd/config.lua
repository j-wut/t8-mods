-- Turns ReplayDrill.ini into the tables the detector and the game glue use.

local ini = require("rd.ini")

local M = {}

-- Per-player fields the DLL streams, in this exact order on every frame line.
-- main.cpp has the same list (FIELD_NAMES); keep them in sync.
M.FIELDS = { "frame", "char_id", "move_id", "hit_level", "is_throw", "throw_break", "outcome", "stun", "input", "homing" }

local function value_map(section, prefix)
    -- "level.high = 0x0A" -> map[10] = "high"
    local map = {}
    for k, v in pairs(section or {}) do
        local name = k:match("^" .. prefix .. "%.(.+)$")
        if name then
            for _, item in ipairs(ini.list(v)) do
                local n = ini.number(item)
                if n then map[n] = name end
            end
        end
    end
    return map
end

function M.from_ini(t)
    t = t or {}
    local values = t.values or {}
    local detect = t.detect or {}
    local c = {
        level = value_map(values, "level"),        -- raw -> high|mid|low
        outcome = value_map(values, "outcome"),    -- raw -> hit|counter|block|thrown|broke
        throw_break = value_map(values, "break"),  -- raw -> 1|2|1+2
        neutral = {},
        detect = {
            pre_frames = ini.number(detect.pre_frames, 10),
            tail_frames = ini.number(detect.tail_frames, 30),
            min_gap_frames = ini.number(detect.min_gap_frames, 3),
            include_blocked = ini.bool(detect.include_blocked, false),
            max_drill_frames = ini.number(detect.max_drill_frames, 300),
        },
        characters = {},
        raw = t,
    }
    for _, item in ipairs(ini.list(detect.neutral_move_ids)) do
        local n = ini.number(item)
        if n then c.neutral[n] = true end
    end
    for k, v in pairs(t.characters or {}) do
        local id = ini.number(k)
        if id then c.characters[id] = v end
    end
    return c
end

function M.load(path)
    return M.from_ini(ini.load(path))
end

function M.char_name(c, id)
    if id == nil then return "opponent" end
    return c.characters[id] or ("character " .. tostring(id))
end

return M
