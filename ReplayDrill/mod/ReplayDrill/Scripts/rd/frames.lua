-- Reads the frame stream the DLL appends to ReplayDrill_frames.txt and writes
-- the drill file the DLL loads into practice recording slots.
--
-- Frame line:  F <p1 fields> | <p2 fields>
-- Fields are in config.FIELDS order, decimal, "-" when that field's offset
-- is not set in ReplayDrill.ini.

local config = require("rd.config")

local M = {}

local function parse_side(text)
    local p, i = {}, 0
    for tok in text:gmatch("%S+") do
        i = i + 1
        local name = config.FIELDS[i]
        if not name then break end
        if tok ~= "-" then p[name] = tonumber(tok) end
    end
    return p
end

function M.parse_line(line)
    local a, b = line:match("^F%s+(.-)%s*|%s*(.-)%s*$")
    if not a then return nil end
    local p1, p2 = parse_side(a), parse_side(b)
    return { frame = p1.frame or p2.frame, p = { p1, p2 } }
end

-- Incremental reader: remembers where it stopped so each poll only reads
-- what the DLL appended since.
function M.tail(path)
    return { path = path, pos = 0, partial = "" }
end

function M.read_new(t, on_frame)
    local f = io.open(t.path, "rb")
    if not f then return 0 end
    local size = f:seek("end")
    if size < t.pos then t.pos, t.partial = 0, "" end   -- DLL started a new file
    f:seek("set", t.pos)
    local chunk = f:read("a") or ""
    t.pos = f:seek()
    f:close()
    local data = t.partial .. chunk
    local n = 0
    local last = 1
    for line, stop in data:gmatch("([^\n]*)\n()") do
        local fr = M.parse_line(line)
        if fr then on_frame(fr); n = n + 1 end
        last = stop
    end
    t.partial = data:sub(last)
    return n
end

-- Swaps the left and right input bits, for a drill played from the other side.
function M.mirror(v, left, right)
    if not left or not right or left == 0 or right == 0 then return v end
    local l, r = v & left ~= 0, v & right ~= 0
    v = v & ~(left | right)
    if l then v = v | right end
    if r then v = v | left end
    return v
end

-- Drill file for the DLL: one recording slot per finding. `swap` is
-- {left_bit, right_bit} when the inputs must be mirrored.
function M.drill_file(char_id, findings, slots, swap)
    local out = { "RDD1", "char " .. tostring(char_id or -1) }
    for i = 1, math.min(#findings, slots) do
        local hex = {}
        for j, v in ipairs(findings[i].inputs) do
            if swap then v = M.mirror(v, swap[1], swap[2]) end
            hex[j] = string.format("%x", v)
        end
        out[#out + 1] = string.format("slot %d %d %s", i, #hex, table.concat(hex, ","))
    end
    out[#out + 1] = "end"
    return table.concat(out, "\n") .. "\n"
end

return M
