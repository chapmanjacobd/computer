# Defined via `source`
function lines.nonblank --wraps='rg'
    command rg -N --max-columns=0 "\S" $argv
end
