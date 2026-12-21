#!/bin/bash
# _kit/verify.sh <n> <times> <outdir>: check + chosen stills in parallel (run from episodes/shorts)
d=$(ls -d reel-$1-*); rm -f "$3/s$1/"frame-*
(cd $d; npx --yes hyperframes snapshot --no-end --at "$2" -o "$3/s$1" 2>&1 | grep -iE "error|fail|Uncaught" | head -5) &
(bash _kit/hfcheck.sh $d | sort | uniq -c | grep -v too_large | cut -c1-330) & wait; (cd "$3"; python sheet.py $1)
