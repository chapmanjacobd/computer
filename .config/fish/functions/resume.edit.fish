# Defined interactively
function resume.edit
    cd ~/github/o/resume/
    zed .

    open outputs/jchapman_resume.pdf
    while inotifywait -e modify inputs/resume.yaml templates/*/*
        python generate.py
        gs -sDEVICE=pdfwrite -dCompatibilityLevel=1.4 -dPDFSETTINGS=/prepress -dNOPAUSE -dQUIET -dBATCH -sOutputFile="$HOME/sync/self/credentials/Jacob_Chapman.pdf" ~/github/o/resume/outputs/jchapman_resume.pdf
        with.unli cp ~/sync/self/credentials/Jacob_Chapman.pdf /net/web/var/lib/unli/sites/unli.xyz/resume.pdf
    end
end
