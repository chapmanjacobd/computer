local function quit(code)
    mp.commandv("quit", tostring(code))
end

-- Exit codes understood by ~/bin/explore.
-- Keep n/o for media (no search conflict) and also accept Delete/arrows everywhere.
mp.add_forced_key_binding("DEL", "explore-delete-del", function() quit(100) end)
mp.add_forced_key_binding("ctrl+DEL", "explore-delete-ctrl-del", function() quit(100) end)
mp.add_forced_key_binding("n", "explore-delete-n", function() quit(100) end)
mp.add_forced_key_binding("o", "explore-next-o", function() quit(107) end)
mp.add_forced_key_binding("RIGHT", "explore-next-right", function() quit(107) end)
mp.add_forced_key_binding("LEFT", "explore-prev-left", function() quit(112) end)
mp.add_forced_key_binding("ENTER", "explore-next-enter", function() quit(107) end)
mp.add_forced_key_binding("q", "explore-quit-q", function() quit(0) end)
mp.add_forced_key_binding("ESC", "explore-quit-esc", function() quit(0) end)
