function porn.mv.random
    lb database copy play-counts ~/lb/tax.db /home/xk/lb/fs/tax.db --source-prefix ~/sync/porn/video/keep/mnt/ --target-prefix /mnt/

    ~/sync/porn/video/
    folders.empty.delete

    lb mv ~/sync/porn/video/keep/ (d library/porn/video/)
    mkdir -p ~/sync/porn/video/keep/

    lb mv ~/sync/porn/video/mnt/ /mnt/

    lb relmv (
        lb play video --db ~/lb/fs/tax.db /check/ --portrait -L 40 -u play_count,time_created -p f -E 69_Taxes_Keep -E /keep/ -E /sync/ -E /net/ --local --exists | string match -r '^/mnt/d[0-9]+/check/.*'
    ) ~/sync/porn/video/

    lb relmv (
        lb play video --db ~/lb/fs/tax.db /check/ -E 69_Taxes_Keep -E /keep/ -E /sync/ -E /net/ --local -FC=+4 -FC=-16 -p bf --exists | string match -r '^/mnt/d[0-9]+/check/.*' | shuf | head -n 10
    ) ~/sync/porn/video/

    lb db add fs --video ~/lb/tax.db ~/sync/porn/video/
end
