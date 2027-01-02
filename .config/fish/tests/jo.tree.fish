# Tests for jo.tree. Run with: fishtape ~/.config/fish/tests/jo.tree.fish

function jo_tree_missing_or_empty_case
    set -l root .jo-tree-test-$fish_pid
    set -l old_pwd $PWD
    mkdir -p $root
    cd $root

    set -l missing_output (jo.tree)
    set -l missing_status $status
    mkdir .local/jobs
    set -l empty_output (jo.tree)
    set -l empty_status $status
    set -l missing_empty 0
    set -l empty_empty 0
    test (count $missing_output) -eq 0; and set missing_empty 1
    test (count $empty_output) -eq 0; and set empty_empty 1

    cd $old_pwd
    trash -- $root

    if test -e $root
        echo cleanup-failed
    else
        echo (string join '|' -- $missing_status $missing_empty $empty_status $empty_empty)
    end
end

function jo_tree_unusual_names_case
    set -l root .jo-tree-test-$fish_pid
    set -l old_pwd $PWD
    mkdir -p $root/.local/jobs $root/bin
    touch "$root/.local/jobs/alpha beta.service" "$root/.local/jobs/gamma[delta].service"
    printf '%s\n' \
        '#!/bin/sh' \
        '{' \
        '    printf "systemctl"' \
        '    for arg in "$@"; do printf "<%s>" "$arg"; done' \
        '    printf "\n"' \
        '} >> "$JO_TREE_LOG"' \
        'printf "%s\n" 123 0 invalid 456' > $root/bin/systemctl
    printf '%s\n' \
        '#!/bin/sh' \
        'printf "pstree"' \
        'for arg in "$@"; do printf "<%s>" "$arg"; done' \
        'printf "\n"' > $root/bin/pstree
    chmod +x $root/bin/systemctl $root/bin/pstree
    cd $root

    set -lx JO_TREE_LOG calls
    set -lx PATH $PWD/bin $PATH
    set -l output (jo.tree | string join '|')
    set -l calls (string join '|' <calls)

    cd $old_pwd
    trash -- $root

    if test -e $root
        echo cleanup-failed
    else
        echo (string join '|' -- $output $calls)
    end
end

@test "missing and empty jobs directories are no-ops" (jo_tree_missing_or_empty_case) = '0|1|0|1'
@test "keeps unusual unit names intact and skips invalid PIDs" \
    (jo_tree_unusual_names_case) = 'pstree<-altp><123>|pstree<-altp><456>|systemctl<--user><show><--value><-p><MainPID><alpha beta.service><gamma[delta].service>'
