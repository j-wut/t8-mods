-- What ReplayDrill has learned about each character's strings: for a move,
-- which follow-ups have been seen and at what hit level. This is how a
-- branch point is recognised as a 50/50: one follow-up hits mid and another
-- hits low (or, for a duck, any follow-up hits mid).
--
-- Knowledge grows with every replay and is saved per character, so a mixup
-- seen once in an old replay still counts.

local M = {}
M.__index = M

function M.new(dir)
    return setmetatable({ dir = dir, chars = {}, dirty = {} }, M)
end

function M:path(char_id)
    return (self.dir or ".") .. "/char_" .. tostring(char_id) .. ".txt"
end

function M:char(char_id)
    local t = self.chars[char_id]
    if t then return t end
    t = {}
    self.chars[char_id] = t
    if self.dir and char_id ~= nil then
        local f = io.open(self:path(char_id), "rb")
        if f then
            for line in f:lines() do
                local p, ch, lvl = line:match("^(%d+)%s+(%d+)%s+(%a+)")
                if p then
                    p, ch = tonumber(p), tonumber(ch)
                    t[p] = t[p] or {}
                    t[p][ch] = lvl
                end
            end
            f:close()
        end
    end
    return t
end

function M:add(char_id, parent, child, level)
    if char_id == nil or parent == nil or child == nil or level == nil then return end
    local t = self:char(char_id)
    t[parent] = t[parent] or {}
    if t[parent][child] ~= level then
        t[parent][child] = level
        self.dirty[char_id] = true
    end
end

-- Set of hit levels seen after `parent`: { high = true, mid = true, ... }
function M:levels_after(char_id, parent)
    local out = {}
    local kids = self:char(char_id)[parent]
    if kids then for _, lvl in pairs(kids) do out[lvl] = true end end
    return out
end

function M:save()
    if not self.dir then return end
    for char_id in pairs(self.dirty) do
        local f = io.open(self:path(char_id), "wb")
        if f then
            local rows = {}
            for p, kids in pairs(self.chars[char_id]) do
                for ch, lvl in pairs(kids) do rows[#rows + 1] = string.format("%d %d %s", p, ch, lvl) end
            end
            table.sort(rows)
            f:write(table.concat(rows, "\n"), "\n")
            f:close()
        end
    end
    self.dirty = {}
end

return M
