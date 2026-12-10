#!/bin/bash
# mix.sh sfx2.wav out.wav
ffmpeg -y -loglevel error -i /tmp/bgm/bgm_01.wav -i /tmp/vid/audio/sfx_base.wav -i "$1" -filter_complex "[0:a]atrim=0:30,aresample=48000[m];[1:a]volume=0.9[b];[2:a]volume=1.0[s];[m][b][s]amix=inputs=3:normalize=0:duration=first,afade=t=out:st=29.3:d=0.7,loudnorm=I=-14:TP=-1.5:LRA=11" -ar 48000 "$2"
