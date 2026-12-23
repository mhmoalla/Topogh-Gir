import os, subprocess, sys, zipfile
from pathlib import Path
src=Path(__file__).resolve().parent
runtime=Path(sys.base_prefix)
win=Path(os.environ['WINDIR'])
full='--full' in sys.argv
voice='--voice' in sys.argv
if full and voice: raise SystemExit('Voice is a Light build')
out=src.parent/('Podcast-Light-Voice.exe' if voice else 'Podcast-full.exe' if full else 'Podcast-Light-v10.10.exe')
compiler=win/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
if full: model=next((Path.home()/'.cache/huggingface/hub/models--Systran--faster-whisper-small/snapshots').glob('*/model.bin')).parent
subprocess.run([compiler,'/codepage:65001','/nologo','/target:winexe','/platform:x64','/optimize+',
    *(['/define:VOICE_ONLY'] if voice else []),
    '/r:System.IO.Compression.dll','/r:System.IO.Compression.FileSystem.dll',
    '/out:'+str(out),src/'Portable.cs'],check=True)
with zipfile.ZipFile(out,'a',compression=zipfile.ZIP_DEFLATED,compresslevel=1) as z:
    def tree(folder, prefix, exclude=()):
        for p in folder.rglob('*'):
            rel=p.relative_to(folder)
            if set(rel.parts).intersection(('__pycache__',*exclude)) or p.suffix=='.pyc' or not p.is_file():
                continue
            z.write(p,Path(prefix)/rel)
    for name in ['interface','studio','match','snaps','local_speech','review_times','narration','check_runtime','audition','listening','timeline','recognition','transport','monitor_audio','recorder','shortcuts','appearance','prerequisites']:
        if voice and name in ('match','snaps','local_speech','review_times'): continue
        z.write(src/(name+'.py'),name+'.py')
    if full:
        for name in ['pythonw.exe','python3.dll','python314.dll','vcruntime140.dll','vcruntime140_1.dll','LICENSE.txt']:
            z.write(runtime/name,name)
        for name in ['msvcp140.dll','msvcp140_1.dll','msvcp140_2.dll','msvcp140_atomic_wait.dll','msvcp140_codecvt_ids.dll','concrt140.dll']:
            z.write(win/'System32'/name,name)
        z.writestr('python314._pth','.\nLib\nDLLs\nasr\n')
        tree(runtime/'Lib','Lib',('site-packages','test','idlelib','ensurepip','turtledemo'))
        tree(runtime/'DLLs','DLLs')
        tree(runtime/'tcl','tcl')
        tree(src/'asr','asr',('bin',))
        tree(src/'imageio_ffmpeg','imageio_ffmpeg')
        tree(src/'imageio_ffmpeg-0.8.2.dist-info','imageio_ffmpeg-0.8.2.dist-info')
        for name in ['config.json','model.bin','tokenizer.json','vocabulary.txt']:
            z.write(model/name,'model/'+name,compress_type=zipfile.ZIP_STORED)
print(out.name, out.stat().st_size)
