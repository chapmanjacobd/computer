function file.eval
    set -l unit (basename "$argv").service
    # Units with Restart=on-abnormal sit in activating (auto-restart) between
    # runs; is-active treats those as inactive and would relaunch them.
    set -l state (systemctl --user show -p ActiveState --value $unit 2>/dev/null)
    if contains -- "$state" active activating deactivating reloading
        return 0
    end
    systemd-run --user --unit $unit -p RuntimeMaxSec=200h -p MemoryMax=10G -p MemorySwapMax=20G -p RestartSec=15m -p Restart=on-abnormal -p RestartForceExitStatus=0 --same-dir --collect --service-type=exec --quiet -- fish --private "$argv"
end
