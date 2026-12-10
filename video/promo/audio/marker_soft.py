"""형광펜 소리: Stable Audio 후보(sfx_marker_02)의 평균 스펙트럼만 가져와 잡음 없이 다시 만든다.
usage: python marker_soft.py sfx_marker_02.wav marker_soft.wav"""
import sys, soundfile as sf, numpy as np, librosa
from scipy.ndimage import uniform_filter1d
x,sr=sf.read(sys.argv[1]); x=(x.mean(1) if x.ndim>1 else x).astype(float)[:int(0.5*sr)]
shape=uniform_filter1d(np.median(np.abs(librosa.stft(x,n_fft=2048,hop_length=256)),axis=1),9)
f=librosa.fft_frequencies(sr=sr,n_fft=2048)
shape*=np.clip((f-300)/200,0,1)*np.clip((5000-f)/1500,0,1)/(1+(f/3500)**2)
d=0.56; n=int(d*sr); rng=np.random.default_rng(2); frames=1+n//256+2
tex=1+0.18*uniform_filter1d(rng.standard_normal(frames),3)
z=librosa.istft(shape[:,None]*np.exp(1j*rng.uniform(0,2*np.pi,(len(f),frames)))*tex[None,:],hop_length=256,length=n)
t=np.arange(n)/sr; z*=np.minimum(1,t/0.07)*np.clip((d-t)/0.2,0,1)**1.3
sf.write(sys.argv[2],(z/np.abs(z).max()*0.7).astype(np.float32),sr)
