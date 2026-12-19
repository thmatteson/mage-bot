-- MageBotState: encodes game state into a strip of solid-colour cells in the
-- top-left corner of the screen. The layout must match magebot/protocol.py.
--
-- Cell 0  magenta start marker
-- Cell 1  R player hp%   G player mana%   B flags1
-- Cell 2  R target hp%   G flags2         B player level
-- Cell 3  map x as 24-bit fraction
-- Cell 4  map y as 24-bit fraction
-- Cell 5  R,G facing as 16-bit fraction of 2*pi   B 1 if position valid
-- Cell 6  spell-ready bits, slot 0 = lowest bit of B
-- Cell 7  R player buff bits   G target debuff bits   B 0
-- Cell 8  experience as 24-bit fraction of the current level
-- Cell 9  money in copper, 24-bit, capped
-- Cell 10 R,G 16-bit sum of all bytes in cells 1..9   B 0x5A
-- Cell 11 cyan end marker

-- Edit these lists to match your character. Order matters: it must be the
-- same order as [spells], [buffs] and [debuffs] in config.toml.
MageBotState_Spells = { "Frostbolt", "Fire Blast", "Frost Nova", "Arcane Intellect", "Frost Armor" }
MageBotState_Buffs = { "Arcane Intellect", "Frost Armor", "Drink", "Food" }
MageBotState_Debuffs = { "Frostbolt", "Frost Nova" }
-- Spell used for the "target in range" bit.
MageBotState_RangeSpell = "Frostbolt"

local CELLS = 12
local CELL_SIZE = 8
local UPDATE_INTERVAL = 0.05

local frame = CreateFrame("Frame", "MageBotStateFrame", UIParent)
frame:SetFrameStrata("TOOLTIP")
frame:SetPoint("TOPLEFT", UIParent, "TOPLEFT", 0, 0)
frame:SetWidth(CELLS * CELL_SIZE)
frame:SetHeight(CELL_SIZE)

local function paint(tex, r, g, b)
    if tex.SetColorTexture then
        tex:SetColorTexture(r / 255, g / 255, b / 255, 1)
    else
        tex:SetTexture(r / 255, g / 255, b / 255, 1)
    end
end

local cells = {}
for i = 0, CELLS - 1 do
    local tex = frame:CreateTexture(nil, "OVERLAY")
    tex:SetWidth(CELL_SIZE)
    tex:SetHeight(CELL_SIZE)
    tex:SetPoint("TOPLEFT", frame, "TOPLEFT", i * CELL_SIZE, 0)
    paint(tex, 0, 0, 0)
    cells[i] = tex
end
paint(cells[0], 255, 0, 255)
paint(cells[CELLS - 1], 0, 255, 255)

local function pct(cur, max)
    if not max or max <= 0 then return 0 end
    local v = math.floor(cur / max * 100 + 0.5)
    if v < 0 then v = 0 elseif v > 100 then v = 100 end
    return v
end

local function hasAura(fn, unit, wanted)
    for i = 1, 40 do
        local name = fn(unit, i)
        if not name then return false end
        if name == wanted then return true end
    end
    return false
end

local function spellReady(name)
    if not GetSpellCooldown or not IsUsableSpell then return false end
    local usable, noMana = IsUsableSpell(name)
    if not usable or noMana then return false end
    local start, duration = GetSpellCooldown(name)
    if not start then return false end
    -- A cooldown of 1.5s or less is the global cooldown; treat as ready.
    if start > 0 and duration > 1.5 then return false end
    return true
end

local function bits(list, test)
    local v, mul = 0, 1
    for i = 1, #list do
        if i > 24 then break end
        if test(list[i]) then v = v + mul end
        mul = mul * 2
    end
    return v
end

local function split24(v)
    return math.floor(v / 65536) % 256, math.floor(v / 256) % 256, v % 256
end

local sum = 0
local function set(i, r, g, b)
    sum = sum + r + g + b
    paint(cells[i], r, g, b)
end

local function update()
    sum = 0

    local hasTarget = UnitExists("target")
    local casting = (UnitCastingInfo and UnitCastingInfo("player")) or (UnitChannelInfo and UnitChannelInfo("player"))
    local flags1 = 0
    if UnitAffectingCombat("player") then flags1 = flags1 + 1 end
    if casting then flags1 = flags1 + 2 end
    if UnitIsDeadOrGhost("player") then flags1 = flags1 + 4 end
    if hasTarget then flags1 = flags1 + 8 end
    if hasTarget and UnitCanAttack("player", "target") then flags1 = flags1 + 16 end
    if hasTarget and UnitIsDead("target") then flags1 = flags1 + 32 end
    if IsMounted and IsMounted() then flags1 = flags1 + 64 end
    if GetUnitSpeed and GetUnitSpeed("player") > 0 then flags1 = flags1 + 128 end
    set(1, pct(UnitHealth("player"), UnitHealthMax("player")), pct(UnitMana("player"), UnitManaMax("player")), flags1)

    local flags2 = 0
    if hasTarget and IsSpellInRange and IsSpellInRange(MageBotState_RangeSpell, "target") == 1 then flags2 = flags2 + 1 end
    if hasTarget and UnitCastingInfo and UnitCastingInfo("target") then flags2 = flags2 + 2 end
    if hasTarget and UnitIsUnit and UnitIsUnit("targettarget", "player") then flags2 = flags2 + 4 end
    local thp = 0
    if hasTarget then thp = pct(UnitHealth("target"), UnitHealthMax("target")) end
    local level = UnitLevel("player") or 0
    if level < 0 or level > 255 then level = 0 end
    set(2, thp, flags2, level)

    local x, y = 0, 0
    if GetPlayerMapPosition then
        if SetMapToCurrentZone and not (WorldMapFrame and WorldMapFrame:IsShown()) then
            SetMapToCurrentZone()
        end
        x, y = GetPlayerMapPosition("player")
        x, y = x or 0, y or 0
    end
    local valid = (x > 0 or y > 0) and 1 or 0
    set(3, split24(math.floor(x * 16777215 + 0.5)))
    set(4, split24(math.floor(y * 16777215 + 0.5)))
    local facing = (GetPlayerFacing and GetPlayerFacing()) or 0
    local f16 = math.floor((facing % (2 * math.pi)) / (2 * math.pi) * 65535 + 0.5)
    set(5, math.floor(f16 / 256), f16 % 256, valid)

    set(6, split24(bits(MageBotState_Spells, spellReady)))
    set(7,
        bits(MageBotState_Buffs, function(n) return hasAura(UnitBuff, "player", n) end) % 256,
        hasTarget and bits(MageBotState_Debuffs, function(n) return hasAura(UnitDebuff, "target", n) end) % 256 or 0,
        0)

    local xpMax = UnitXPMax and UnitXPMax("player") or 0
    local xp = 0
    if xpMax > 0 then xp = UnitXP("player") / xpMax end
    set(8, split24(math.floor(xp * 16777215 + 0.5)))
    local money = GetMoney and GetMoney() or 0
    if money > 16777215 then money = 16777215 end
    set(9, split24(money))

    local total = sum
    paint(cells[10], math.floor(total / 256) % 256, total % 256, 90)
end

local elapsed = 0
frame:SetScript("OnUpdate", function(_, dt)
    elapsed = elapsed + dt
    if elapsed >= UPDATE_INTERVAL then
        elapsed = 0
        update()
    end
end)
