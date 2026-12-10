import numpy as np, wave
SR=48000; DUR=30.0; N=int(SR*DUR)
out=np.zeros((N,2))
rng=np.random.default_rng(3)
def add(sig,t,gain=1.0,pan=0.0):
    i=int(t*SR); j=min(N,i+len(sig)); s=sig[:j-i]*gain
    out[i:j,0]+=s*np.sqrt((1-pan)/2)*1.4142/1.4142*(1-pan*0.5)
    out[i:j,1]+=s*(1+pan*0.5)
def env(n,a=0.005,d=0.4):
    t=np.arange(n)/SR; e=np.exp(-t/d); att=np.clip(t/a,0,1); return e*att
def tone(f,dur,d=0.5,h=(1,0.35,0.12),a=0.004):
    n=int(dur*SR); t=np.arange(n)/SR
    s=sum(amp*np.sin(2*np.pi*f*(k+1)*t) for k,amp in enumerate(h))
    return s*env(n,a,d)
def noise(dur,lp=4000,hp=200,d=0.05,a=0.001):
    n=int(dur*SR); x=rng.standard_normal(n)
    X=np.fft.rfft(x); fr=np.fft.rfftfreq(n,1/SR); X[(fr>lp)|(fr<hp)]=0; x=np.fft.irfft(X,n)
    x/=np.max(np.abs(x))+1e-9; return x*env(n,a,d)
def pad(freqs,dur,fade=1.2):
    n=int(dur*SR); t=np.arange(n)/SR
    s=sum(np.sin(2*np.pi*f*t+0.3*np.sin(2*np.pi*0.2*t))*0.5+0.18*np.sin(2*np.pi*2*f*t) for f in freqs)/len(freqs)
    e=np.minimum(np.clip(t/fade,0,1),np.clip((dur-t)/fade,0,1)); return s*e
NOTE=lambda m:440*2**((m-69)/12)

add(tone(NOTE(84),0.5,0.12,(1,0.2)),4.58,0.10)
def thump():
    n=int(0.6*SR); t=np.arange(n)/SR; f=55*np.exp(-t*3)+40; ph=2*np.pi*np.cumsum(f)/SR; return np.sin(ph)*env(n,0.002,0.18)
add(thump(),12.43,0.55)
add(noise(0.45,2500,300,0.5,0.4)[::-1]*0.6,13.1,0.05)
add(noise(0.25,3000,400,0.15,0.12),19.15,0.05)
add(thump(),26.43,0.5)
out/=np.max(np.abs(out))*1.05
import soundfile as sf
sf.write('/tmp/vid/audio/sfx_base.wav',(out*0.6).astype(np.float32),SR)
print('ok')
