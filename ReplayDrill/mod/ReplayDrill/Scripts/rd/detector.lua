-- Watches a replay frame by frame and collects the moments worth drilling:
--
--   throw  the defender was thrown by a throw that could have been broken
--   duck   a high in a string that the defender could have ducked, where the
--          attacker has no mid follow-up from that point (so ducking is not
--          a guess)
--   step   a string hit that came after a gap the defender was free during,
--          that does not track, and where the attacker has no mid/low 50/50
--          from that point (so a sidestep is not a guess)
--
-- Pure logic, no game calls: main.lua feeds it the frames the DLL reads and
-- the tests feed it synthetic frames. Every finding carries the attacker's
-- inputs for that sequence so it can be loaded into a practice recording slot.

local M = {}
M.__index = M

local HIT = { hit = true, counter = true }

function M.new(cfg, knowledge)
    local self = setmetatable({ cfg = cfg, kb = knowledge, side = {} }, M)
    for a = 1, 2 do
        self.side[a] = { ring = {}, str = nil, strings = {}, free = 0, last_move = nil, last_attack = false, last_outcome = nil }
    end
    return self
end

function M:is_attack(p)
    if p.move_id == nil or self.cfg.neutral[p.move_id] then return false end
    if p.is_throw ~= nil and p.is_throw ~= 0 then return true end
    return self.cfg.level[p.hit_level] ~= nil
end

function M:finalize(a)
    local st = self.side[a]
    local s = st.str
    st.str = nil
    if not s or #s.moves == 0 then return end
    st.strings[#st.strings + 1] = s
    for i = 2, #s.moves do
        self.kb:add(s.char, s.moves[i - 1].id, s.moves[i].id, s.moves[i].level)
    end
end

function M:on_frame(fr)
    local d = self.cfg.detect
    for a = 1, 2 do
        local A, D, st = fr.p[a], fr.p[3 - a], self.side[a]
        if A and D then
            -- How long the defender has been free to act (not in hit or block stun).
            local free_before = st.free
            if D.stun ~= nil then
                if D.stun == 0 then st.free = st.free + 1 else st.free = 0 end
            end

            local attack = self:is_attack(A)
            if attack and A.move_id ~= st.last_move then
                if not (st.str and st.last_attack) then
                    -- Not cancelled out of another attack: a new sequence starts.
                    self:finalize(a)
                    local pre = {}
                    for i, v in ipairs(st.ring) do pre[i] = v end
                    st.str = { char = A.char_id, moves = {}, inputs = pre, start_frame = fr.frame, idle = 0 }
                end
                local s = st.str
                s.moves[#s.moves + 1] = {
                    id = A.move_id,
                    level = self.cfg.level[A.hit_level],
                    throw = A.is_throw ~= nil and A.is_throw ~= 0,
                    break_raw = A.throw_break,
                    homing = A.homing ~= nil and A.homing ~= 0,
                    idx = #s.inputs + 1,   -- first input frame of this move
                }
            end

            local s = st.str
            if s then
                if #s.inputs < d.max_drill_frames * 2 then s.inputs[#s.inputs + 1] = A.input or 0 end
                -- The first new defender outcome while a move is out is that move's
                -- result. The outcome field can keep its value across hits (block,
                -- block), so stun starting or jumping back up also counts as contact.
                local o = self.cfg.outcome[D.outcome]
                local restun = D.stun ~= nil and st.last_stun ~= nil and D.stun > st.last_stun
                if o and (o ~= st.last_outcome or restun) then
                    local m = s.moves[#s.moves]
                    if m and not m.outcome then
                        m.outcome = o
                        if D.stun ~= nil then m.gap = free_before end
                    end
                end
                if attack then s.idle = 0 else s.idle = s.idle + 1 end
                if s.idle > d.tail_frames then self:finalize(a) end
            end
            st.last_outcome = self.cfg.outcome[D.outcome]
            st.last_stun = D.stun
            st.last_attack = attack
            st.last_move = A.move_id

            st.ring[#st.ring + 1] = A.input or 0
            while #st.ring > d.pre_frames do table.remove(st.ring, 1) end
        end
    end
end

local LEVEL_LETTER = { high = "h", mid = "m", low = "l" }

local function level_string(moves, upto)
    local t = {}
    for i = 1, upto do t[i] = moves[i].throw and "t" or (LEVEL_LETTER[moves[i].level] or "?") end
    return table.concat(t, ",")
end

function M:breakable(m)
    if m.break_raw == nil then return "?" end
    return self.cfg.throw_break[m.break_raw]   -- nil = unbreakable
end

function M:evaluate(a, s, out)
    local d = self.cfg.detect
    local function add(kind, k, extra)
        local ids = {}
        for i = 1, k do ids[i] = s.moves[i].id end
        local key = kind .. ":" .. table.concat(ids, ",")
        local existing = out.by_key[key]
        if existing then existing.count = existing.count + 1; return end
        local last = (k < #s.moves) and (s.moves[k + 1].idx - 1) or #s.inputs
        last = math.min(last, d.max_drill_frames)
        local inputs = {}
        for i = 1, last do inputs[i] = s.inputs[i] end
        local f = { side = a, char = s.char, kind = kind, moves = ids, hit = k,
                    levels = level_string(s.moves, k), inputs = inputs, count = 1, frame = s.start_frame }
        for kk, vv in pairs(extra or {}) do f[kk] = vv end
        out.by_key[key] = f
        out.list[#out.list + 1] = f
    end

    for k, m in ipairs(s.moves) do
        if m.throw then
            if m.outcome == "thrown" then
                local b = self:breakable(m)
                if b then add("throw", k, { ["break"] = b }) end
            end
        elseif k >= 2 and (HIT[m.outcome] or (d.include_blocked and m.outcome == "block")) then
            local parent = s.moves[k - 1]
            local alts = self.kb:levels_after(s.char, parent.id)
            local parent_free = not HIT[parent.outcome] or (m.gap ~= nil and m.gap > 0)
            if m.level == "high" and not alts.mid and parent_free then
                add("duck", k)
            elseif m.gap ~= nil and m.gap >= d.min_gap_frames and not m.homing and not (alts.mid and alts.low) then
                add("step", k, { gap = m.gap })
            end
        end
    end
end

-- Call when the replay ends. Returns findings grouped by attacking side.
function M:finish()
    for a = 1, 2 do self:finalize(a) end
    local result = {}
    for a = 1, 2 do
        local out = { list = {}, by_key = {} }
        for _, s in ipairs(self.side[a].strings) do self:evaluate(a, s, out) end
        table.sort(out.list, function(x, y)
            if x.count ~= y.count then return x.count > y.count end
            return x.frame < y.frame
        end)
        result[a] = out.list
    end
    self.kb:save()
    return result
end

function M.describe(f, char_name)
    local what = ({ throw = "Break throw", duck = "Duck hit " .. f.hit, step = "Sidestep hit " .. f.hit })[f.kind]
    local detail = f.kind == "throw" and ("break " .. f["break"]) or f.levels
    local times = f.count > 1 and string.format(" x%d", f.count) or ""
    return string.format("%s vs %s (%s)%s", what, char_name or "opponent", detail, times)
end

return M
