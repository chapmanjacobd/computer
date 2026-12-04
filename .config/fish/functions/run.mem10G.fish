# Defined interactively
function run.mem10G --wraps='systemd-run'
    systemd-run --user -p MemoryMax=10G -p MemorySwapMax=1G -p CPUWeight=50 -p IOWeight=50 --pty --pipe --same-dir --wait --collect --service-type=exec --quiet ionice -c 2 -n 7 nice -n 10 $argv
end
