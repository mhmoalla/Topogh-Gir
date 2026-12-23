from pathlib import Path
import sys,os,subprocess as sp,json,tempfile
home=Path(os.environ.get('PODCAST_ASSETS',Path(__file__).resolve().parent))
import prerequisites
os.environ['HF_HUB_OFFLINE']='1'
import numpy as np
ff=prerequisites.ffmpeg()
def speech_model():
 from faster_whisper import WhisperModel
 path=prerequisites.model_folder()
 if path is None:raise FileNotFoundError('مدل Whisper Small پیدا نشد. راهنمای پیش‌نیازها را ببینید.')
 return WhisperModel(str(path),device='cpu',compute_type='int8',cpu_threads=4)

def retry_reader():
 model=None
 def read(clip):
  nonlocal model
  if model is None:model=speech_model()
  # Low-pass before converting the temporary mono stream to 16 kHz.
  taps=np.arange(-24,25)
  kernel=np.sinc(.46*taps)*np.hanning(49)
  samples=np.convolve(clip,kernel/kernel.sum(),'same')[::2].astype('f')
  segments,_=model.transcribe(samples,language='fa',beam_size=2,word_timestamps=True,condition_on_previous_text=False,temperature=0)
  return [(w.start,w.end,w.word.strip()) for seg in segments for w in seg.words]
 return read

def transcribe(src,batch=False):
 model=speech_model()
 if batch:
  from faster_whisper import BatchedInferencePipeline
  model=BatchedInferencePipeline(model)
 seg,_=model.transcribe(np.frombuffer(sp.check_output([ff,"-v","error","-i",str(src),"-ac","1","-ar","16000","-f","f32le","-"],creationflags=sp.CREATE_NO_WINDOW),dtype="<f").copy(),language='fa',beam_size=1 if batch else 2,word_timestamps=True,condition_on_previous_text=False,temperature=0,**({'batch_size':4} if batch else {}))
 return [(round(w.start,2),round(w.end,2),w.word.strip()) for s in seg for w in s.words]
import re,difflib,winsound
R=32000
OUT=44100  # delivery sample rate for WAV/MP3; editing still runs at R
def runs(mask):
 return np.flatnonzero(np.diff(np.r_[False,mask,False].astype(int))).reshape(-1,2)/50
def analyze(x):
 levels=[]; ratios=[]
 window=np.hanning(640)
 for i in range(0,len(x),640*256):
  a=x[i:i+640*256]
  a=a[:len(a)//640*640].reshape(-1,640)
  levels.append(20*np.log10(a.std(1)+1e-9))
  p=abs(np.fft.rfft(a*window))**2
  ratios.append(p[:,2:7].sum(1)/(p[:,2:].sum(1)+1e-12))
 db=np.concatenate(levels)
 ratios=np.concatenate(ratios)
 ref=np.percentile(db,90)
 quiet=db<ref-16
 gaps=runs(np.convolve(quiet.astype(float),np.ones(7)/7,'same')>.55)
 pauses=[(a+.35,b-.35) for a,b in gaps if b-a>1.45 and a>0]
 if len(gaps) and gaps[0,0]==0 and gaps[0,1]>.55: pauses.append((0,gaps[0,1]-.23))
 breaths=[]
 for a,b in gaps:
  if .22<b-a<1.4:
   sl=slice(round(a*50),round(b*50))
   if np.percentile(ratios[sl],30)<.42 and db[sl].max()>ref-33:
    breaths.append((a+.075,b-.06))
 return ref,gaps,pauses,breaths
def edit(x,cuts,file,rate=R):
 end=0
 with open(file,'wb') as out:
  for a,b in sorted(cuts)+[(len(x)/rate,len(x)/rate)]:
   i,j=round(a*rate),round(b*rate)
   if i>end:
    z=x[end:i]
    n=min(round(.02*rate),len(z)//2)
    if n:
     ramp=np.linspace(0,1,n)
     (z[:n]*ramp).astype('f').tofile(out)
     z[n:-n].tofile(out)
     (z[-n:]*ramp[::-1]).astype('f').tofile(out)
   end=max(end,j)
def track_ffmpeg(cmd,seconds,progress):
 # Keep stderr separate from the progress pipe, including loudnorm JSON.
 with tempfile.TemporaryFile() as log:
  with sp.Popen([cmd[0],'-nostats','-progress','pipe:1']+cmd[1:],stdout=sp.PIPE,stderr=log,creationflags=sp.CREATE_NO_WINDOW) as proc:
   try:
    for line in proc.stdout:
     if line.startswith(b'out_time_us='):
      value=line.split(b'=')[1].strip()
      if value.isdigit():progress(min(.999,int(value)/1e6/seconds))
   except BaseException:
    proc.kill()
    raise
   code=proc.wait()
  log.seek(0)
  text=log.read().decode(errors='replace')
  if code:raise RuntimeError(text[-700:])
  return text

def shaping_chain(chain):
 return f'aresample={OUT},aformat=sample_fmts=fltp,'+chain+',allpass=f=550:t=q:w=0.707'

def master(raw,folder,ref,variant=0,mp3=True,tick=lambda n:None,prepared=False,bitrate=128):
 base=[ff,'-hide_banner','-y','-f','f32le','-ar',str(R),'-ac','1','-i',str(raw),'-af']
 gain=np.clip(-15-ref,-25,45)
 af=f'highpass=f=65,volume={gain:.2f}dB,afftdn=nr=6:nf=-53:tn=1,bass=g=1.9:f=145:w=0.75:t=q,equalizer=f=320:t=q:w=1:g=-1.4,equalizer=f=3200:t=q:w=0.85:g=2.6,equalizer=f=10000:t=q:w=0.8:g=1.3,acompressor=threshold=0.105:ratio=2.6:attack=9:release=145:knee=4,loudnorm=I=-18:TP=-2.2:LRA=9'
 if variant:
  from narration import filters
  af=filters(ref,variant)
 # Preserve float peaks through EQ and measure before applying gain.
 chain,_,norm=af.rpartition(',loudnorm=')
 opts=dict(p.split('=') for p in norm.split(':'))
 target,limit=float(opts['I']),float(opts['TP'])
 chain=shaping_chain(chain)
 pre=folder/'pre.f32'
 shaped=folder/'shaped.f32'
 if prepared:pre=raw
 else:track_ffmpeg(base+[chain,'-v','error','-f','f32le',str(pre)],raw.stat().st_size/4/R,lambda f:tick(.22*f))
 duration=pre.stat().st_size/4/OUT
 def source(path):
  return [ff,'-hide_banner','-y','-f','f32le','-ar',str(OUT),'-ac','1','-i',str(path),'-af']
 def measure(path,lo,hi):
  s=track_ffmpeg(source(path)+['loudnorm='+norm+':print_format=json','-f','null','-'],duration,lambda f:tick(lo+f*(hi-lo)))
  m=json.loads(s[s.rfind('{'):s.rfind('}')+1])
  return float(m['input_i']),float(m['input_tp'])
 from narration import shape_peaks
 tick(.22)
 level,_=measure(pre,.22,.48)
 tick(.48)
 gain=target-level if np.isfinite(level) else 0
 for attempt in range(4):
  shape_peaks(pre,shaped,OUT,gain,limit-.55)
  lo,hi=[(.56,.79),(.81,.85),(.86,.89),(.90,.92)][attempt]
  tick(lo)
  level,peak=measure(shaped,lo,hi)
  correction=target-level if np.isfinite(level) else 0
  if correction<.18:break
  gain+=correction
 # Only constant gain after smoothing. Prioritize true peak over loudness.
 if np.isfinite(peak):correction=min(correction,limit-.1-peak)
 tick(.92)
 wav=str(folder/'Podcast.wav')
 track_ffmpeg(source(shaped)+[f'volume={correction:.4f}dB','-v','error','-c:a','pcm_s24le',wav],duration,lambda f:tick(.92+f*(.025 if mp3 else .08)))
 if mp3:track_ffmpeg([ff,'-v','error','-i',wav,'-b:a',f'{bitrate}k',str(folder/'Podcast.mp3')],duration,lambda f:tick(.945+f*.055))
 return 'smooth peaks'
def suggest(words,gaps):
 candidates=[]
 clean=[re.sub(r'\W','',v) for _,_,v in words]
 for i,(start,_,_) in enumerate(words):
  for j in range(i+2,len(words)):
   second=words[j][0]
   if second-start>14:break
   if clean[i]!=clean[j] or second-start<1:continue
   n=min(j-i,7)
   u=''.join(clean[i:i+n])
   v=''.join(clean[j:j+n])
   score=difflib.SequenceMatcher(None,u,v).ratio()
   if len(u)>=6 and (score>.68 or u[:8]==v[:8]):
    candidates.append((start,second,'تکرار احتمالی'))
 for (a,b),(c,d) in zip(gaps,gaps[1:]):
  if d-c>1.5 and .8<c-b<8 and not any(b<q<c for q,_,_ in words):
   candidates.append((b,d,'گفتار جاافتاده در متن'))
 result=[]
 for start,second,label in sorted(candidates):
  bounds=[]
  for t in (start,second):
   valid=[(a,b) for a,b in gaps if b-a>.21 and t-.32<=b<=t+.95]
   if valid:bounds.append(min(valid,key=lambda z:abs(z[1]-t-.16)))
  if len(bounds)!=2:continue
  (a,b),(c,d)=bounds
  left=min(a+.38,(a+b)/2)
  right=d-min(.16,(d-c)/2)
  if d-c<.85 or right-left<.85 or result and left<result[-1][1]:continue
  result.append((float(left),float(right),label))
 return result

import tkinter as tk
from tkinter import ttk,messagebox
def review(x,items,folder,ref):
 root=tk.Tk()
 root.title('Podcast | بازبینی '+folder.name)
 root.geometry('620x340')
 root.configure(padx=22,pady=20)
 selected=[]
 index=0
 title=ttk.Label(root,font=('Tahoma',14),anchor='center')
 title.pack(fill='x',pady=12)
 info=ttk.Label(root,font=('Tahoma',11),anchor='center')
 info.pack(fill='x',pady=8)
 def show():
  a,b,label=items[index]
  title.config(text=f'{label}   •   {index+1} / {len(items)}')
  info.config(text=f'{a:.2f}  –  {b:.2f} s')
 def play(after):
  a,b,_=items[index]
  i,j=round(a*R),round(b*R)
  first=max(0,i-2*R)
  z=np.r_[x[first:i],x[j:j+3*R]] if after else x[first:j+3*R]
  import wave,io
  buf=io.BytesIO()
  with wave.open(buf,'wb') as out:
   out.setparams((1,2,R,0,'NONE','NONE'))
   out.writeframes(np.clip(z*10**((-16-ref)/20)*32767,-32767,32767).astype('<i2').tobytes())
  winsound.PlaySound(buf.getvalue(),winsound.SND_MEMORY)
 def decide(yes):
  nonlocal index
  if yes:selected.append(items[index][:2])
  index+=1
  if index==len(items):root.destroy()
  else:show()
 for text,cmd in [('شنیدن قبل از برش',lambda:play(False)),('شنیدن بعد از برش',lambda:play(True)),('حذف این بخش و ادامه',lambda:decide(True)),('نگه داشتن و ادامه',lambda:decide(False))]:
  ttk.Button(root,text=text,command=cmd).pack(fill='x',pady=5,ipady=4)
 show()
 root.mainloop()
 return selected

import hashlib,time,traceback
def smooth(x,ref,breaths):
 for a,b in breaths:
  z=x[round(a*R):round(b*R)]
  n=min(len(z)//2,1200)
  z*=np.interp(np.arange(len(z)),[0,n,len(z)-n,len(z)-1],[1,.32,.32,1])
 count=0
 for i in range(0,len(x),640*1500):
  z=x[i:i+640*1500]
  a=z[:len(z)//640*640].reshape(-1,640)
  if not len(a):continue
  p=abs(np.fft.rfft(a*np.hanning(640)))**2
  ratio=p[:,100:210].sum(1)/(p.sum(1)+1e-12)
  level=20*np.log10(a.std(1)+1e-9)
  reduction=np.clip((ratio-.42)*8,0,3.5)*np.clip((level-ref+16)/9,0,1)
  count+=int((reduction>1).sum())
  z*=10**(-np.interp(np.arange(len(z)),np.arange(len(a))*640+320,reduction)/20)
 return count*.02
EXTENSIONS='.aac .wav .mp3 .m4a .flac .ogg .opus .wma .mp4 .webm'.split()

def save_beside(src,tmp,suffix,markers=(),output_stem=None):
 stem=output_stem or (src.stem+' - edited')
 # On Windows rename fails if the destination exists, even during concurrent exports.
 primary='wav' if suffix=='both' else suffix
 rendered=tmp/('Podcast.'+primary)
 number=1
 while True:
  tag='' if number==1 else f' ({number})'
  dest=src.with_name(f'{stem}{tag}.{primary}')
  mp3=dest.with_suffix('.mp3')
  if suffix=='both' and mp3.exists():
   number+=1
   continue
  try:
   rendered.rename(dest)
  except FileExistsError:
   number+=1
   continue
  second=tmp/'Podcast.mp3'
  if suffix=='both':
   try:second.rename(mp3)
   except Exception:
    dest.rename(rendered)
    raise
  return dest

def process(src,mode,output,*,suffix='mp3',directory=None,bitrate=128,output_stem=None,progress=lambda step:None,summary=None,details=None,override=None,tick=lambda n:None,checkpoint=lambda:None,speech_progress=lambda *args:None):
 single=output is None
 if single and suffix not in ('mp3','wav','both'):raise ValueError(suffix)
 progress('read')
 start=time.monotonic()
 print('Processing:',src.name,flush=True)
 directory=directory or src.parent
 with tempfile.TemporaryDirectory(dir=directory if single else home) as tmp:
  manual=mode=='manual'
  rate=OUT if manual else R
  plan=override if isinstance(override,dict) else None
  if plan is not None:override=plan['cuts']
  raw=Path(tmp)/'source.raw'
  sp.check_call([ff,'-v','error','-i',str(src),'-vn','-ar',str(rate),'-ac','1','-f','f32le',str(raw)],creationflags=sp.CREATE_NO_WINDOW)
  x=np.memmap(raw,dtype='f',mode='r+')
  try:
   if len(x)<rate:raise ValueError('Recording shorter than one second')
   progress('analyze')
   ref,gaps,pauses,breaths=(0,[],[],[]) if manual else analyze(x)
   if ref<-80:raise ValueError('No usable speech level')
   if details is not None:
    details.update(duration=len(x)/rate,level=float(ref),warnings=[])
    if ref<-44:details['warnings'].append('سطح صدای ورودی پایین است.')
    # Count full-scale samples in small blocks without copying the track.
    peaks=sum(np.count_nonzero(np.abs(x[j:j+R*20])>=.9999) for j in range(0,len(x),R*20))
    if peaks>=max(32,len(x)*.00001):
     details['warnings'].append('احتمال اعوجاج در قله‌های صدای ورودی وجود دارد.')
   cuts=[]
   clicks=[]
   notes=[]
   if mode not in ('fast','manual'):
    progress('speech')
    with src.open('rb') as data:key=hashlib.file_digest(data,'sha256').hexdigest()
    cache_dir=Path(tmp) if (home/'model').is_dir() else home
    if mode=="auto":
     from snaps import auto_edit
     from local_speech import LocalSpeech
     audit=[]
     regions=LocalSpeech(cache_dir/(key+'.regions.json'),speech_model)
     regions.checkpoint=checkpoint
     regions.progress=speech_progress
     cuts,(ref,gaps,pauses,breaths),notes=auto_edit(x,[],(ref,gaps,pauses,breaths),analyze,audit=audit,regions=regions,override=override,selected_tones=plan.get("tones") if plan else None)
     print("Automatic cuts:",cuts,flush=True)
     if len(gaps) and gaps[-1,1]>=len(x)/R-.03 and gaps[-1,1]-gaps[-1,0]>.8:
      pauses.append((gaps[-1,0]+.31,len(x)/R))
    else:
     cache=cache_dir/(key+'.json')
     if not cache.exists():
      print('Whisper | Persian speech analysis...',flush=True)
      cache.write_text(json.dumps(transcribe(src)))
     items=suggest(json.loads(cache.read_text()),gaps)
     if items:cuts=review(x,items,src,ref)
   if plan is not None:
    cuts=list(plan['cuts'])
    pauses=list(plan['pauses'])
   progress('edit')
   if mode in ('auto','fast'):
    from narration import dynamics,quiet_clicks
    clicks=quiet_clicks(x,ref)
    notes.append(f'ضربه‌های کوتاه بین جمله‌ها در ثانیه‌های {clicks}')
    stats={}
    seconds=dynamics(x,ref,gaps,stats)
    softened=stats["softened"]
    target='-16 LUFS mono / -2 dBTP'
   elif not manual:
    seconds=smooth(x,ref,breaths)
    softened=len(breaths)
    target='-18 LUFS mono / -2.2 dBTP'
   edited=Path(tmp)/'edit.raw'
   checkpoint()
   edit(x,pauses+cuts,edited,rate)
   print('EQ / compression / two-pass loudness...',flush=True)
   progress('master')
   if manual:
    wav=str(Path(tmp)/'Podcast.wav')
    duration=edited.stat().st_size/4/rate
    track_ffmpeg([ff,'-v','error','-f','f32le','-ar',str(rate),'-ac','1','-i',str(edited),'-c:a','pcm_s24le',wav],duration,lambda f:tick(f if suffix=='wav' else .3*f))
    if suffix!='wav':
     track_ffmpeg([ff,'-v','error','-i',wav,'-b:a',f'{bitrate}k',str(Path(tmp)/'Podcast.mp3')],duration,lambda f:tick(.3+.7*f))
   else:
    loudness=master(edited,Path(tmp),ref,2 if mode in ('auto','fast') else 0,mp3=not single or suffix!='wav',tick=tick,bitrate=bitrate)
   progress('save')
   from audition import mark_wav
   checks=audit[0][1:]+audit[1] if mode=='auto' else []
   markers=mark_wav(Path(tmp)/'Podcast.wav',cuts,pauses,clicks,checks,rate)
   if single:
    if mode=='auto' and summary is not None:
     from review_times import output_time
     hits,doubtful=audit
     summary.append(f'تعداد بخش‌های جایگزین‌شده با برداشت بعدی‌  {len(cuts)}')
     if not hits and not cuts:summary.append('سوتی پیدا نشد. همهٔ برداشت‌ها حفظ شدند.')
     unresolved=sorted(t for t in hits[1:]+doubtful if not any(l<=t<=r for l,r in cuts))
     if unresolved:
      times=[round(output_time(t,cuts+pauses)) for t in unresolved]
      summary.append('زمان‌های نیازمند بازشنوی در خروجی (مرز تپق یا علامت نامطمئن است)\n'+
                     '  •  '.join(f'{v//60:02}:{v%60:02}' for v in times[:15]))
      if len(times)>15:summary.append(f'و {len(times)-15} مورد دیگر')
    if details is not None:
     inferred=[float(n.split()[-1]) for n in notes if n.startswith('تعیین شروع برداشت بر اساس مکث در ')]
     details.update(cuts=cuts,pauses=pauses,hits=checks,inferred=inferred,
                    elapsed=time.monotonic()-start)
    checkpoint()
    dest=save_beside(directory/src.name,Path(tmp),suffix,markers,output_stem)
    if summary is not None and markers and suffix!='mp3':
     summary.append(f'{len(markers)} مارکر در فایل WAV')
    return dest
   folder=output/(src.stem+' '+time.strftime('%Y%m%d-%H%M%S')+'-'+mode)
   folder.mkdir(parents=True)
   for suffix in ['mp3','wav']:
    (Path(tmp)/('Podcast.'+suffix)).rename(folder/('Podcast.'+suffix))
   (folder/'Report.txt').write_text(f'{src.name}\nCuts (source seconds): {cuts}\nShortened pauses: {len(pauses)}\nSoftened gaps: {softened}\nSibilance control: {seconds:.2f} s\nTarget: {target} ({loudness}, {OUT} Hz)\nTime: {time.monotonic()-start:.1f} s',encoding='utf-8-sig')
   if mode=='auto':
    from review_times import review_text
    report_text,count=review_text(audit,cuts,pauses,len(x)/R)
    (folder/'Review.txt').write_text(report_text,encoding='utf-8-sig')
    notes.append(f'تعداد موارد بازبینی در Review.txt برابر {count}')
    print('Review.txt | items:',count,flush=True)
   if notes:
    with (folder/'Report.txt').open('a',encoding='utf-8') as report:
     report.write('\n'+'\n'.join(notes)+'\n')
   print(folder,flush=True)
  finally:del x
if __name__=='__main__':
 files=[p for p in (home.parent/'Input').iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS]
 if not files:print('Put your recordings in Input first.')
 failed=0
 for file in files:
  try:process(file,sys.argv[1],home.parent/'Output')
  except Exception:
   traceback.print_exc()
   failed+=1
 sys.exit(1 if failed or not files else 0)





