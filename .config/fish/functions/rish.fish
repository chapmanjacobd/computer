function rish
    if test (count $argv) -gt 0
        printf '%s\n' (string join ' ' -- (string escape -- $argv)) | ssh phone rish
    else
        ssh -t phone rish
    end
end
