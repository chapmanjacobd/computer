function kde.wait.plasmashell --argument-names timeout
    test -n "$timeout"; or set timeout 10
    for i in (seq (math "ceil($timeout * 10)"))
        if qdbus org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell.evaluateScript 'print("ready")' >/dev/null 2>&1
            return 0
        end
        sleep 0.1
    end
    return 1
end
