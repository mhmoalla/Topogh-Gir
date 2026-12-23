"""One uncut, processed track per marker selection, shared by preview and export."""
import tempfile
from pathlib import Path
import numpy as np
import studio
from narration import dynamics, filters, quiet_clicks
from audition import mark_wav


def monitor_gain(level):
    # Avoid raising hiss during silence or attenuating already loud recordings.
    return float(10**(np.clip(-15-level,0,34)/20)) if level>-80 else 1.


def prepare(raw,path,tones,progress,analysis=None):
    rate=studio.R
    x=np.memmap(raw,dtype='<f',mode='c')
    seconds=len(x)/rate
    if analysis is None:analysis=studio.analyze(x)
    ref,gaps,_,_=analysis
    warnings=[]
    if ref<-80:raise ValueError('No usable speech level')
    if ref<-44:warnings.append('سطح صدای ورودی پایین است.')
    peaks=sum(np.count_nonzero(np.abs(x[j:j+rate*20])>=.9999) for j in range(0,len(x),rate*20))
    if peaks>=max(32,len(x)*.00001):
        warnings.append('احتمال اعوجاج در قله‌های صدای ورودی وجود دارد.')
    progress(.06)
    checks=[]
    if tones:
        from snaps import auto_edit
        audit=[]
        _,(_,gaps,_,_),_=auto_edit(x,[],analysis,studio.analyze,
                                  audit=audit,override=[],selected_tones=tones)
        checks=audit[0][1:]+audit[1]
    progress(.14)
    clicks=quiet_clicks(x,ref)
    progress(.2)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        source=Path(tmp)/'balanced.raw'
        with source.open('wb') as output:
            dynamics(x,ref,gaps,output=output,progress=progress)
        progress(.39)
        del x
        chain=studio.shaping_chain(filters(ref,2).rpartition(',loudnorm=')[0])
        studio.track_ffmpeg([studio.ff,'-v','error','-f','f32le','-ar',str(rate),'-ac','1',
            '-i',str(source),'-af',chain,'-f','f32le',str(path)],seconds,lambda f:progress(.4+.56*f))
    length=path.stat().st_size//4
    if abs(length-seconds*studio.OUT)>3:raise ValueError('Unexpected processing delay')
    levels=np.empty(length//882,dtype='f')
    with path.open('rb') as f:
        for i in range(0,len(levels),256):
            data=np.fromfile(f,dtype='<f',count=min(256,len(levels)-i)*882)
            levels[i:i+256]=data.reshape(-1,882).std(axis=1)
    gain=monitor_gain(20*np.log10(np.percentile(levels,90)+1e-10))
    progress(1.)
    return path,ref,checks,clicks,warnings,gain


def render(src,suffix,plan,prepared,stage,tick,*,directory=None,bitrate=128,output_stem=None):
    path,ref,checks,clicks,warnings,_=prepared
    cuts,pauses=plan['cuts'],plan['pauses']
    directory=directory or src.parent
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        folder=Path(tmp)
        stage('edit')
        edited=folder/'edit.raw'
        studio.edit(np.memmap(path,dtype='<f',mode='r'),cuts+pauses,edited,studio.OUT)
        stage('master')
        studio.master(edited,folder,ref,2,mp3=suffix!='wav',prepared=True,tick=tick,bitrate=bitrate)
        stage('save')
        markers=mark_wav(folder/'Podcast.wav',cuts,pauses,clicks,checks,studio.OUT)
        return studio.save_beside(directory/src.name,folder,suffix,markers,output_stem),warnings
