-- dbvol.lua: adjust mpv's volume in decibels.
--
-- mpv's `volume` property is not linear. The applied gain is
-- (volume / 100)^3, so dB = 60 * log10(volume / 100). This script steps that
-- normal `volume` property in dB, keeping the OSC slider, mute, and
-- watch-later working. It is the fixed version of the old dbvol script.
--
-- Bind it from input.conf, e.g.:
--   VOLUME_UP   script-binding dbvol/increase
--   VOLUME_DOWN script-binding dbvol/decrease

local mp = require 'mp'
local options = require 'mp.options'

local opts = {
    step = 1.0,       -- dB per key press
    min = -60.0,      -- dB floor used when volume is 0 (-inf)
    osd_duration = 1, -- seconds
}
options.read_options(opts, "dbvol")

local function volume_to_db(volume)
    if volume <= 0 then
        return -math.huge
    end
    return 60 * math.log(volume / 100) / math.log(10)
end

local function db_to_volume(db)
    return 100 * 10 ^ (db / 60)
end

local function max_volume()
    return mp.get_property_number("volume-max", 130)
end

local function adjust(delta)
    local volume = mp.get_property_number("volume", 100)

    -- volume == 0 is -inf dB; step up from the floor instead.
    local db = volume > 0 and volume_to_db(volume) or opts.min
    db = db + delta

    local new_volume = db_to_volume(db)
    local max = max_volume()
    if new_volume > max then
        new_volume = max
        db = volume_to_db(max)
    elseif new_volume < 0 then
        new_volume = 0
        db = -math.huge
    end

    mp.set_property_number("volume", new_volume)
    mp.msg.verbose(("volume %.2f -> %+.2f dB (%.2f%%)"):format(volume, db, new_volume))

    if db == -math.huge then
        mp.osd_message("-inf dB", opts.osd_duration)
    else
        mp.osd_message(("%+.1f dB  (%.0f%%)"):format(db, new_volume), opts.osd_duration)
    end
end

mp.add_key_binding(nil, "increase", function() adjust(opts.step) end, { repeatable = true })
mp.add_key_binding(nil, "decrease", function() adjust(-opts.step) end, { repeatable = true })
