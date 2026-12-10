"""Realistic SFX track: recorded keys (Mechvibes, MIT), recorded/generated click + marker when given.
usage: python sfx2.py html|remotion out.wav [click.wav] [marker.wav] [swish.wav]"""
import sys, glob, numpy as np, soundfile as sf
import librosa
SR=48000; N=SR*30
mode=sys.argv[1]; out_path=sys.argv[2]
extra=sys.argv[3:]+[None]*3
CLICK,MARKER,SWISH=extra[:3]
rng=np.random.default_rng(5)
out=np.zeros((N,2))
def load(p):
    x,sr=sf.read(p,always_2d=True); x=x.mean(1)
    if sr!=SR: x=librosa.resample(x,orig_sr=sr,target_sr=SR)
    i=np.argmax(np.abs(x)>0.02*np.abs(x).max()); x=x[max(0,i-48):]  # trim lead
    return x/ (np.abs(x).max()+1e-9)
def add(x,t,g=1.0,pan=0.0,rate=1.0):
    if rate!=1.0: x=librosa.resample(x,orig_sr=SR,target_sr=int(SR/rate))
    i=int(t*SR); j=min(N,i+len(x)); s=x[:j-i]*g
    out[i:j,0]+=s*(1-max(0,pan)); out[i:j,1]+=s*(1+min(0,pan))
KD='/tmp/vid/audio/samples/mx-red'
keys=[load(f) for f in sorted(glob.glob(KD+'/key-*.wav'))]
space=load(KD+'/space.wav'); bsp=load(KD+'/backspace.wav')
def key(t,ch='a',g=0.26):
    s=space if ch==' ' else keys[rng.integers(len(keys))]
    add(s,t,g*rng.uniform(0.8,1.0),rng.uniform(-0.15,0.15),rng.uniform(0.97,1.03))
T1='깔끔하지만 밋밋하지 않게 만들어 주세요.'
# ---------------- event times per version
if mode=='remotion':
    FPS=30; t=0.35*FPS; seed=11; times=[]
    for ch in T1:
        times.append(t); seed=(seed*16807)%2147483647; t+=1.6+(seed/2147483647)*1.6+(1.2 if ch==' ' else 0)
    type_t=[round(x)/FPS if False else np.ceil(x)/FPS for x in times]
    shortcut=[2.68,2.75]; deletes=[3.1]
    clicks=[(207+18*k+8)/30 for k in range(6)]+[S for S in [10.5+40/30]]
    paste=[19.02,19.09]
else:
    type_t=[0.35+(k+1)/22*1.9 - 1/60 for k in range(22)]
    shortcut=[]; deletes=[3.0+i*0.045 for i in range(10)]
    clicks=[6.9+0.6*k+0.30 for k in range(6)]+[11.75]
    paste=[19.02,19.09]
for t,ch in zip(type_t,T1): key(t,ch)
for t in shortcut: key(t,'a',0.26)
for t in deletes: add(bsp,t,0.3)
for t in paste: key(t,'a',0.24)
# ---------------- click
def synth_click():
    n=int(0.05*SR); tt=np.arange(n)/SR
    x=rng.standard_normal(n)*np.exp(-tt/0.003)+0.6*np.sin(2*np.pi*2600*tt)*np.exp(-tt/0.004)
    return x/np.abs(x).max()
ck=load(CLICK) if CLICK else synth_click()
for t in clicks: add(ck,t-0.004,0.30)
# ---------------- marker strokes (stretch to 0.52 s)
def fit(x,d):
    r=len(x)/(d*SR)
    y=librosa.effects.time_stretch(x,rate=r) if abs(r-1)>0.05 else x
    n=int(d*SR); y=y[:n] if len(y)>=n else np.pad(y,(0,n-len(y)))
    e=np.ones(n); f=int(0.03*SR); e[-f:]=np.linspace(1,0,f); return y*e
if MARKER:
    mk=load(MARKER)
    for t in [15.4,27.05]: add(fit(mk,0.56),t-0.02,0.12)
    add(fit(mk,0.24),18.78,0.07)  # S6a strike-through (pen line)
# ---------------- soft swish for lids (optional)
if SWISH:
    sw=load(SWISH)
    for c in [12.45,26.45]: add(sw,c-0.18,0.16)
sf.write(out_path,out.astype(np.float32),SR)
print('ok',mode,len(type_t),'keys',len(clicks),'clicks')
