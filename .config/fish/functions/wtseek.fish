# Defined interactively
function wtseek
    kwin.focus.under.mouse
    b repeat.delay 0.7 _dotool_key i
    set key_pid (jobs -lp)

    wt $argv

    kill $key_pid
    kwin.focus.follows.mouse
end
