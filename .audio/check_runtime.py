import traceback,sys,os
from pathlib import Path
try:
    import studio, interface
    if not interface.VOICE_ONLY:
        import snaps
        assert Path(snaps.__file__).parent.resolve()==Path.cwd()
    r=interface.tk.Tk()
    r.withdraw()
    if interface.VOICE_ONLY:
        ui=interface.App(r)
    else:
        import timeline, transport, numpy as np
        ui=timeline.Editor(r)
        t=transport.Tempo(32000,1.5)
        signal=np.sin(np.arange(32000)*2*np.pi*440/32000).astype('f')
        y=np.concatenate(list(t.feed(signal))+list(t.feed(None)))
        assert abs(len(y)-32000/1.5)<500 and abs(np.argmax(abs(np.fft.rfft(y)))*32000/len(y)-440)<2
    mode='fast' if interface.VOICE_ONLY else 'auto'
    if interface.VOICE_ONLY:
        assert mode=='fast' and 'speech' not in ui.steps and len(ui.controls)==3
    r.update_idletasks()
    if interface.VOICE_ONLY:r.destroy()
    else:ui.close()
    import numpy as np
    import tempfile, wave
    with tempfile.TemporaryDirectory() as tmp:
        src=Path(tmp)/'نمونه صدا.wav'
        rate=32000
        rng=np.random.default_rng(42)
        samples=np.zeros(rate*10,'f')
        phrase=rng.normal(0,.026,rate)
        for t in (2,5,8):
            samples[t*rate:(t+1)*rate]=phrase
        for t,f in ((1,6500),(4,1300),(7,6500)):
            phase=np.arange(640)/rate
            samples[t*rate:t*rate+640]=.88*np.cos(2*np.pi*f*phase)*np.exp(-phase*180)
        if not interface.VOICE_ONLY:
            # Two whistles between three readings. Ignore the opening click.
            phase=np.arange(rate//8)/rate
            assert not snaps.markers(samples,studio.analyze(samples)[0])[0]
            for t in (4,7):
                samples[t*rate:t*rate+len(phase)]=.27*np.sin(2*np.pi*(1200*phase+1900*phase**2))*np.hanning(len(phase))
            assert len(snaps.markers(samples,studio.analyze(samples)[0])[0])==3
        with wave.open(str(src),'wb') as wav:
            wav.setparams((1,2,rate,0,'NONE','NONE'))
            wav.writeframes((samples*32767).astype('<i2').tobytes())
        summary=[]
        details={}
        notifications=[]
        out=studio.process(src,mode,None,summary=summary,details=details,suffix='both',
                           speech_progress=lambda *entry:notifications.append(entry))
        if not interface.VOICE_ONLY:
            assert notifications[0][:2]==(8,2) and notifications[-1][2]==notifications[-1][3]
            assert all(0<=done<=total for _,_,done,total,_ in notifications)
        import listening
        assert listening.rows(details)
        assert out.with_suffix('.mp3').is_file() and out.suffix=='.wav'
        assert not list(src.parent.glob('*.csv'))
        wav_data=out.read_bytes()
        if interface.VOICE_ONLY:
            assert b'Pause' in wav_data and b'Retake' not in wav_data
            assert 'snaps' not in sys.modules and 'faster_whisper' not in sys.modules
        else:
            assert out.stat().st_size>100 and summary[0].endswith(' 1'),summary
            assert b'Retake' in wav_data
        plan={'cuts':[(1.25,2.25),(6.,7.)],'pauses':[(2.,2.5)]}
        direct=studio.process(src,'manual',None,suffix='wav',override=plan)
        with wave.open(str(direct),'rb') as edited:
            assert edited.getnframes()==round(7.75*studio.OUT)
        if not interface.VOICE_ONLY:
            changed={}
            studio.process(src,'auto',None,suffix='wav',override=plan,details=changed)
            assert all(changed[k]==plan[k] for k in plan)
        marked=studio.process(src,'fast',None,suffix='wav')
        data=marked.read_bytes()
        assert b'cue ' in data and b'adtllabl' in data and b'Pause ' in data
        assert int.from_bytes(data[4:8],'little')+8==len(data)
        import subprocess
        raw=subprocess.check_output([studio.ff,'-v','error','-i',str(out.with_suffix('.mp3')),'-ar','8000','-ac','1','-f','s16le','-'],creationflags=subprocess.CREATE_NO_WINDOW)
        if interface.VOICE_ONLY:
            y=np.frombuffer(raw,'<i2').astype(float)
            # All three one-second phrases survive, separated by pauses.
            active=y[:len(y)//160*160].reshape(-1,160).std(1)>500
            runs=studio.runs(active)
            assert len([1 for a,b in runs if b-a>.65])==3,runs
        else:
            assert 1<len(raw)/16000<4,len(raw)/16000
except Exception:
    Path(__file__).with_name('check-error.txt').write_text(traceback.format_exc(),encoding='utf8')
    sys.exit(1)
