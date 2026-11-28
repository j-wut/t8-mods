-- Tiny INI reader shared by the Lua side. The native DLL reads the same file
-- with its own parser, so keep the format plain: [section], key = value,
-- ';' starts a comment.

local M = {}

local function trim(s) return (s:gsub("^%s+", ""):gsub("%s+$", "")) end

function M.parse(text)
    local out, section = {}, "root"
    out[section] = {}
    for raw in (text .. "\n"):gmatch("([^\r\n]*)\r?\n") do
        local line = trim((raw:gsub(";.*$", "")))
        if line ~= "" then
            local sec = line:match("^%[(.-)%]$")
            if sec then
                section = trim(sec)
                out[section] = out[section] or {}
            else
                local k, v = line:match("^([^=]+)=(.*)$")
                if k then out[section][trim(k)] = trim(v) end
            end
        end
    end
    return out
end

function M.load(path)
    local f = io.open(path, "rb")
    if not f then return nil end
    local s = f:read("a")
    f:close()
    return M.parse(s)
end

function M.number(v, default)
    if v == nil or v == "" then return default end
    local n = tonumber(v)
    if n == nil and v:match("^%-?0[xX]%x+$") then n = tonumber(v:sub(v:sub(1, 1) == "-" and 4 or 3), 16) end
    if n == nil then return default end
    return n
end

function M.list(v)
    local out = {}
    if not v or v == "" then return out end
    for item in v:gmatch("[^,]+") do out[#out + 1] = trim(item) end
    return out
end

function M.bool(v, default)
    if v == nil or v == "" then return default end
    v = v:lower()
    return v == "1" or v == "true" or v == "yes" or v == "on"
end

return M
