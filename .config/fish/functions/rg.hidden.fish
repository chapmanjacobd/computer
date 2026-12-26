# Defined interactively
function rg.hidden --wraps='rg'
    command rg -i --no-heading --no-line-number --hidden --glob '!.git' -uu --max-columns=0 $argv | command rg --max-columns=0 '(/\.|^\.)'
end
