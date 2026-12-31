complete -c git-check-prs -f
complete -c git-check-prs -s v -l verbose -d 'Also show pull requests that are clean or mergeable on GitHub and locally'
complete -c git-check-prs -l no-fetch -d 'Do not refresh a matching Git remote before local merge-tree checks'
complete -c git-check-prs -a '(__fish_git_custom_github_owners)' -d 'GitHub owner'
