import os, subprocess, sys, zipfile
from pathlib import Path
src=Path(__file__).resolve().parent
runtime=Path(sys.base_prefix)
win=Path(os.environ['WINDIR'])
voice='--voice' in sys.argv
full='--full' in sys.argv
if full and voice: raise SystemExit('Voice is a Light build')
out=src.parent/('Podcast-Light-Voice.exe' if voice else
                'Podcast-Full-v11.1.exe' if full else 'Podcast-Light-v11.1.exe')
compiler=win/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
model=src/'model'
if full:
    from prepare_assets import verify_models
    verify_models(model)
    if not (src/'tiny-build/tinyasr.dll').is_file():raise FileNotFoundError('tinyasr.dll')
target=out
out=src/(out.stem+'-building.exe')
subprocess.run([compiler,'/codepage:65001','/nologo','/target:winexe','/platform:x64','/optimize+',
    '/win32icon:'+str(src/'podcast.ico'),
    *(['/define:VOICE_ONLY'] if voice else ['/define:STANDALONE'] if full else []),
    '/r:System.IO.Compression.dll','/r:System.IO.Compression.FileSystem.dll',
    '/out:'+str(out),src/'Portable.cs'],check=True)
with zipfile.ZipFile(out,'a',compression=zipfile.ZIP_DEFLATED,compresslevel=5) as z:
    for size in (16,32,48,64):
        z.write(src/f'icon{size}.png',f'icon{size}.png')
    def tree(folder, prefix, exclude=()):
        for p in folder.rglob('*'):
            rel=p.relative_to(folder)
            if set(rel.parts).intersection(('__pycache__',*exclude)) or p.suffix=='.pyc' or not p.is_file():
                continue
            z.write(p,Path(prefix)/rel)
    for name in ['interface','studio','match','snaps','local_speech','review_times','narration','check_runtime','audition','listening','timeline','recognition','transport','monitor_audio','recorder','shortcuts','appearance','prerequisites']:
        if voice and name in ('match','snaps','local_speech','review_times'): continue
        z.write(src/(name+'.py'),name+'.py')
    if not voice:
        z.write(src/'tiny_speech.py','tiny_speech.py')
    if full:
        for name in ['pythonw.exe','python3.dll','python314.dll','vcruntime140.dll','vcruntime140_1.dll','LICENSE.txt']:
            z.write(runtime/name,name)
        for name in ['msvcp140.dll','msvcp140_1.dll','msvcp140_2.dll','msvcp140_atomic_wait.dll','msvcp140_codecvt_ids.dll','concrt140.dll']:
            z.write(win/'System32'/name,name)
        z.writestr('python314._pth','.\nLib\nDLLs\nasr\n')
        tree(runtime/'Lib','Lib',('site-packages','test','idlelib','ensurepip','turtledemo'))
        tree(runtime/'DLLs','DLLs')
        tree(runtime/'tcl','tcl')
        for name in ['numpy','numpy.libs','av','av.libs']:
            folder=src/'asr'/name
            if not folder.is_dir():raise FileNotFoundError(folder)
            tree(folder,'asr/'+name,('tests','__pycache__'))
        for base in ('av','numpy'):
            info=next((src/'asr').glob(base+'-*.dist-info'))
            tree(info,'asr/'+info.name)
        tree(src/'imageio_ffmpeg','imageio_ffmpeg')
        tree(src/'imageio_ffmpeg-0.8.2.dist-info','imageio_ffmpeg-0.8.2.dist-info')
        z.write(src/'tiny-build/tinyasr.dll','tinyasr.dll')
        z.write(src.parent/'vendor/tinyasr/LICENSE','licenses/TinyASR.txt')
        z.write(src/'Silero-MIT.txt','licenses/Silero-MIT.txt')
        z.writestr('licenses/Components.txt','TinyASR c2e03f26442ab2e4b9e14c3919a85eede2f86d84\nhttps://github.com/dkaraush/tinyasr\nhttps://huggingface.co/TelegramMessenger/TinyASR\nhttps://github.com/snakers4/silero-vad\nhttps://ffmpeg.org/\nhttps://github.com/PyAV-Org/PyAV\n')
        for name in ['fa.tzf.gz','silero_vad.onnx.gz']:
            z.write(model/name,'model/'+name,compress_type=zipfile.ZIP_STORED)
with zipfile.ZipFile(out) as z:
    bad=z.testzip()
    if bad:raise ValueError(bad)
out.replace(target)
print(target.name,target.stat().st_size)
