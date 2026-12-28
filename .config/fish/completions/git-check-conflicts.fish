complete -c git-check-conflicts -f
complete -c git-check-conflicts -s v -l verbose -d 'Also show pull requests that are clean or mergeable on GitHub and locally'
complete -c git-check-conflicts -l no-fetch -d 'Do not refresh a matching Git remote before local merge-tree checks'
complete -c git-check-conflicts -a '(__fish_git_custom_github_owners)' -d 'GitHub owner'
