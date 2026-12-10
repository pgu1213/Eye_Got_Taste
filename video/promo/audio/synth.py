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
# typing ticks
T1=20
for k in range(T1): add(noise(0.04,6000,1500,0.012),0.35+k*1.9/T1,0.10,rng.uniform(-.3,.3))
for k in range(10): add(noise(0.03,5000,1500,0.008),3.0+k*0.045,0.07)
# S1 pad, quiet, unresolved
add(pad([NOTE(57),NOTE(64),NOTE(71)],4.6,1.0),0.0,0.05)
# eye opens: soft pop
add(tone(NOTE(84),0.5,0.12,(1,0.2)),4.58,0.16)
# S2/S3 pad
add(pad([NOTE(48),NOTE(55),NOTE(64),NOTE(71)],8.2,1.0),4.5,0.07)
# beat plucks from 6.9 every 0.6s (image swaps)
mel=[72,76,79,74,76,72,79,81]
for k in range(6): add(tone(NOTE(mel[k]),0.9,0.35),6.9+k*0.6,0.16,[-.3,.3][k%2])
for k in range(6): add(tone(NOTE(48 if k%2==0 else 43),1.0,0.5,(1,0.2)),6.9+k*0.6,0.10)
# selection clicks (pill on) at 0.30 after each swap
for k in range(6): add(noise(0.03,7000,2500,0.006),6.9+k*0.6+0.30,0.05)
# compare: two images in, hover, pick
add(tone(NOTE(76),0.6,0.3),10.5,0.12,-.4); add(tone(NOTE(79),0.6,0.3),10.56,0.12,.4)
add(noise(0.03,7000,2500,0.006),11.75,0.08)
# blink cut 12.45: low thump + chord change
def thump(): 
    n=int(0.6*SR); t=np.arange(n)/SR; f=55*np.exp(-t*3)+40; ph=2*np.pi*np.cumsum(f)/SR; return np.sin(ph)*env(n,0.002,0.18)
add(thump(),12.43,0.55)
add(pad([NOTE(53),NOTE(60),NOTE(64),NOTE(69)],6.3,0.6),12.45,0.08)
# thumbnails sorting: soft rising swell then plucks per group
add(noise(0.45,2500,300,0.5,0.4)[::-1]*0.6,13.1,0.06)
for g in range(3):
    for k in range(3): add(tone(NOTE([77,74,72][g]+[0,4,7][k]),0.7,0.3),13.5+(g*3+k)*0.045,0.06,[-.5,0,.5][g])
for g in range(3): add(tone(NOTE([65,67,69][g]),0.8,0.4),14.4+g*0.12,0.10,[-.5,0,.5][g])
# marker stroke 15.4 (brushed band)
def stroke(d=0.52):
    n=int(d*SR); x=noise(d,5000,900,10,0.02); t=np.arange(n)/SR
    e=np.sin(np.pi*np.clip(t/d,0,1))**0.7; return x*e
add(stroke(),15.4,0.13,-.3)
add(tone(NOTE(84),1.2,0.6),15.92,0.10)
# S6a: box expands + rows paste
add(pad([NOTE(48),NOTE(55),NOTE(62),NOTE(67)],4.6,0.8),18.45,0.08)
add(noise(0.12,5000,1200,0.06,0.01),18.85,0.06)
add(noise(0.25,3000,400,0.15,0.12),19.15,0.06)
for i in range(5): add(noise(0.03,6000,2000,0.008),19.45+i*0.1,0.07)
for i in range(5): add(tone(NOTE([72,74,76,79,84][i]),0.5,0.25),19.45+i*0.1,0.05)
# S6b cards
add(pad([NOTE(50),NOTE(57),NOTE(65),NOTE(72)],3.6,0.6),23.0,0.08)
for i in range(4): add(tone(NOTE([67,71,74,79][i]),0.9,0.4),23.15+i*0.14,0.12,[-.6,-.2,.2,.6][i])
# final blink cut, marker, chord
add(thump(),26.43,0.5)
add(pad([NOTE(48),NOTE(55),NOTE(64),NOTE(67),NOTE(72)],3.6,0.4),26.45,0.12)
add(stroke(),27.05,0.14,0)
add(tone(NOTE(72),2.6,1.2),27.57,0.10); add(tone(NOTE(79),2.6,1.2),27.6,0.07)
add(noise(0.03,7000,2500,0.006),29.05,0.06)
# fade tail
t=np.arange(N)/SR; out*=np.clip((30-t)/0.5,0,1)[:,None]
out/=np.max(np.abs(out))*1.05
pcm=(out*32767).astype('<i2')
w=wave.open('/tmp/vid/audio/score_synth.wav','wb'); w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes()); w.close()
print('ok')
