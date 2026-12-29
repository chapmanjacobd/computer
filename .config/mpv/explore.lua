local function quit(code)
    mp.commandv("quit", tostring(code))
end

local event_log = os.getenv("EXPLORE_EVENT_LOG")
local batch_kind = os.getenv("EXPLORE_BATCH_KIND")

local function current_path()
    return mp.get_property("path") or ""
end

local function log_event(action, path)
    if not event_log or event_log == "" then
        return
    end
    local handle = io.open(event_log, "ab")
    if handle then
        handle:write(action, string.char(0), path, string.char(0))
        handle:close()
    end
end

if event_log and event_log ~= "" then
    -- Playlist mode: keep one mpv process alive for a batch of files and
    -- stream navigation/delete events to explore, which owns state updates.
    local finished = false

    mp.register_event("file-loaded", function()
        log_event("show", current_path())
    end)

    local function advance(action)
        local path = current_path()
        log_event(action, path)
        local pos = mp.get_property_number("playlist-pos", -1)
        local count = mp.get_property_number("playlist-count", 0)
        if count > 1 and pos >= 0 and pos + 1 < count then
            mp.commandv("playlist-next", "force")
        else
            finished = true
            log_event("finish", path)
            quit(0)
        end
    end

    local function delete_current()
        local path = current_path()
        log_event("delete", path)
        local pos = mp.get_property_number("playlist-pos", -1)
        local count = mp.get_property_number("playlist-count", 0)
        if count > 1 and pos >= 0 then
            mp.commandv("playlist-remove", "current")
        else
            finished = true
            log_event("finish", path)
            quit(0)
        end
    end

    local function previous()
        local pos = mp.get_property_number("playlist-pos", -1)
        if pos > 0 then
            mp.commandv("playlist-prev", "force")
        else
            local path = current_path()
            log_event("prev-exit", path)
            quit(112)
        end
    end

    local function leave()
        finished = true
        log_event("quit", current_path())
        quit(0)
    end

    mp.register_event("shutdown", function()
        if not finished then
            local path = current_path()
            if path ~= "" then
                log_event("quit", path)
            end
        end
    end)

    local repeatable = { repeatable = true }
    mp.add_forced_key_binding("DEL", "explore-delete-del", delete_current)
    mp.add_forced_key_binding("ctrl+DEL", "explore-delete-ctrl-del", delete_current)
    mp.add_forced_key_binding("n", "explore-delete-n", delete_current)
    mp.add_forced_key_binding("o", "explore-next-o", function() advance("next") end, repeatable)
    mp.add_forced_key_binding("RIGHT", "explore-next-right", function() advance("next") end, repeatable)
    mp.add_forced_key_binding("LEFT", "explore-prev-left", previous, repeatable)
    mp.add_forced_key_binding("ENTER", "explore-next-enter", function() advance("next") end, repeatable)
    mp.add_forced_key_binding("q", "explore-quit-q", leave)
    mp.add_forced_key_binding("ESC", "explore-quit-esc", leave)
    if batch_kind == "image" then
        mp.add_forced_key_binding("SPACE", "explore-next-space", function() advance("next") end, repeatable)
        mp.add_forced_key_binding("BS", "explore-prev-bs", previous, repeatable)
    end
else
    -- Single-file mode: exit with an action code for explore to interpret.
    mp.add_forced_key_binding("DEL", "explore-delete-del", function() quit(100) end)
    mp.add_forced_key_binding("ctrl+DEL", "explore-delete-ctrl-del", function() quit(100) end)
    mp.add_forced_key_binding("n", "explore-delete-n", function() quit(100) end)
    mp.add_forced_key_binding("o", "explore-next-o", function() quit(107) end)
    mp.add_forced_key_binding("RIGHT", "explore-next-right", function() quit(107) end)
    mp.add_forced_key_binding("LEFT", "explore-prev-left", function() quit(112) end)
    mp.add_forced_key_binding("ENTER", "explore-next-enter", function() quit(107) end)
    mp.add_forced_key_binding("q", "explore-quit-q", function() quit(0) end)
    mp.add_forced_key_binding("ESC", "explore-quit-esc", function() quit(0) end)
end
