# Defined interactively
function xsql --wraps='parallel'
    parallel lb fs ls --db {} -pf -s "$argv" ::: ~/disks/*.fs.duckdb
    parallel lb fs ls --db {} -pf -s "$argv" ::: ~/disks/*/*.fs.duckdb
end
