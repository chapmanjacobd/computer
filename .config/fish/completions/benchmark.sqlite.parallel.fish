complete -c benchmark.sqlite.parallel -f
complete -c benchmark.sqlite.parallel -l executor -x -a 'thread process' -d 'Executor type'
complete -c benchmark.sqlite.parallel -l rows -x -d 'Rows to read from each database'
complete -c benchmark.sqlite.parallel -l dbs -x -d 'Number of SQLite databases to use'
