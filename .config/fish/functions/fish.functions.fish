# Defined interactively
function fish.functions --wraps='rg'
    if count $argv >/dev/null
        command rg -i --no-heading --no-line-number --hidden --glob '!.git' --max-columns=0 "$argv" ~/.config/fish/functions/
    else
        code ~/.config/fish/
    end
end
