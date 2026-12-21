#!/bin/bash
# _kit/final.sh <n>: full check, then snapshot --review, for one reel (run from episodes/shorts)
d=$(ls -d reel-$1-*); echo "## $d"; bash _kit/hfcheck.sh $d | sort | uniq -c | grep -v too_large | cut -c1-260
cd $d; rm -rf snapshots/review; npx --yes hyperframes snapshot --review -o snapshots/review 2>&1 | grep -iE "\.jpg|error|fail" | head -12
