#!/bin/bash
# Usage: _kit/render_master.sh <reel-dir>   -> renders/<reel>_YYYY-MM-DD_raw.mp4 + _final.mp4 (-14.5 LUFS / -1 dBTP)
set -e
cd "$1"; N=$(basename "$PWD"); D=$(date +%F); mkdir -p renders
RAW="renders/${N}_${D}_raw.mp4"; FIN="renders/${N}_${D}_final.mp4"
HF_CLI="${HYPERFRAMES_CLI:-$HOME/.claude/skills/hyperframes/scripts/plugin-cli.mjs}"
if [ -f "$HF_CLI" ]; then
  node "$HF_CLI" render -o "$RAW" > renders/render.log 2>&1
else
  npx hyperframes render -o "$RAW" > renders/render.log 2>&1
fi
J=$(ffmpeg -hide_banner -i "$RAW" -af loudnorm=I=-14.5:TP=-1.0:LRA=11:print_format=json -f null - 2>&1 | sed -n '/^{/,/^}/p')
g(){ echo "$J" | grep "\"$1\"" | sed 's/.*: "\(.*\)".*/\1/'; }
ffmpeg -hide_banner -loglevel error -y -i "$RAW" -c:v copy -af "loudnorm=I=-14.5:TP=-1.0:LRA=11:measured_I=$(g input_i):measured_TP=$(g input_tp):measured_LRA=$(g input_lra):measured_thresh=$(g input_thresh):offset=$(g target_offset):linear=true,aresample=48000" -c:a aac -b:a 320k -aac_tns 0 -aac_pns 0 -movflags +faststart "$FIN"
M=$(ffmpeg -hide_banner -i "$FIN" -af ebur128=peak=true -f null - 2>&1 | grep -E "^\s+(I|Peak):" | tr -s ' ' | tr '\n' ' ')
P=$(ffprobe -v error -show_entries stream=width,height,r_frame_rate:format=duration -of csv=p=0 "$FIN" | tr '\n' ' ')
echo "$N | raw I=$(g input_i) TP=$(g input_tp) | final $M | $P" | tee renders/master.txt
