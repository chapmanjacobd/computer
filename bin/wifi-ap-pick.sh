# Shared selector for wifi-ap / ssh-reach / wifi-uplink.
# Reads newline-separated candidates on stdin, prints exactly one.
# Uses fzf when interactive; otherwise a numbered prompt, then first item.
# Set WIFI_PICK=0 to always take the first candidate without prompting.

pick_one() {
    local prompt="${1:-pick}"
    local -a items=()
    local line
    while IFS= read -r line; do
        items+=("$line")
    done

    if [ ${#items[@]} -eq 0 ]; then
        return 1
    fi

    if [ "${WIFI_PICK:-1}" != "0" ] && command -v fzf >/dev/null 2>&1 && [ -t 1 ]; then
        printf '%s\n' "${items[@]}" \
            | fzf --reverse --height=40% --no-multi --prompt="$prompt "
        return $?
    fi

    if [ ${#items[@]} -eq 1 ]; then
        printf '%s\n' "${items[0]}"
        return 0
    fi

    if [ -r /dev/tty ] && [ -t 1 ]; then
        local i choice
        for i in "${!items[@]}"; do
            printf '%3d) %s\n' "$((i + 1))" "${items[$i]}" >&2
        done
        printf 'Choose 1-%d: ' "${#items[@]}" >&2
        read -r choice < /dev/tty || return 1
        if [ "$choice" -ge 1 ] 2>/dev/null && [ "$choice" -le ${#items[@]} ]; then
            printf '%s\n' "${items[$((choice - 1))]}"
            return 0
        fi
        return 1
    fi

    printf '%s\n' "${items[0]}"
}
