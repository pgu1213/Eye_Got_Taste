"""align_mix.py bgm.wav sfx.wav out.wav : shift bgm so a beat lands at 6.9 s, then mix with sfx_base + sfx, -14 LUFS."""
import sys, numpy as np, soundfile as sf, librosa, subprocess
bgm,sfx,out=sys.argv[1:4]
y,sr=librosa.load(bgm,sr=22050,mono=True)
tempo,beats=librosa.beat.beat_track(y=y,sr=sr,units='time')
period=60/float(np.atleast_1d(tempo)[0])
# beat nearest 6.9 within grid
cand=beats[(beats>4)&(beats<12)]
best=min(cand,key=lambda b: abs(((6.9-b)/period)-round((6.9-b)/period))) if len(cand) else 6.9
k=round((6.9-best)/period); target=best+k*period
shift=6.9-target  # >0: delay music, <0: advance
print('tempo',round(period and 60/period,1),'beat near',round(best,3),'shift',round(shift,3))
d=f"adelay={int(shift*1000)}|{int(shift*1000)}" if shift>0 else f"atrim=start={-shift},asetpts=PTS-STARTPTS"
cmd=['ffmpeg','-y','-loglevel','error','-i',bgm,'-i','/tmp/vid/audio/sfx_base.wav','-i',sfx,'-filter_complex',
 f"[0:a]aresample=48000,{d},atrim=0:30[m];[1:a]volume=0.9[b];[2:a]volume=1.0[s];[m][b][s]amix=inputs=3:normalize=0:duration=longest,atrim=0:30,afade=t=out:st=29.3:d=0.7,loudnorm=I=-14:TP=-1.5:LRA=11",'-ar','48000',out]
subprocess.run(cmd,check=True)
