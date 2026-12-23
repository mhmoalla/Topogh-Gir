"""Local-only capability checks. Installation is always a user action."""
import os
import sys
import subprocess
from pathlib import Path

assets=Path(os.environ.get('PODCAST_ASSETS',Path(__file__).resolve().parent))
packages=Path(os.environ.get('LOCALAPPDATA',Path.home()))/'PodcastEditor'/'packages'
for folder in (assets/'asr',packages):
    if folder.is_dir() and str(folder) not in sys.path:sys.path.insert(0,str(folder))
os.environ['HF_HUB_OFFLINE']='1'

TOOLS={
    'numpy':('NumPy','خواندن و ویرایش صوت','https://pypi.org/project/numpy/','numpy'),
    'ffmpeg':('FFmpeg','باز کردن و ذخیرهٔ فایل','https://pypi.org/project/imageio-ffmpeg/','imageio-ffmpeg'),
    'av':('PyAV','تغییر سرعت پخش','https://pypi.org/project/av/','av'),
    'whisper':('Faster Whisper','تشخیص تپق و مقایسهٔ برداشت‌ها','https://pypi.org/project/faster-whisper/','faster-whisper'),
    'model':('Whisper Small','مدل گفتار برای تشخیص تپق','https://huggingface.co/Systran/faster-whisper-small','huggingface-hub'),
}
PYTHON_URL='https://www.python.org/downloads/windows/'


def model_folder():
    cache=Path(os.environ.get('HF_HOME',Path.home()/'.cache/huggingface'))
    hub=Path(os.environ.get('HF_HUB_CACHE',cache/'hub'))
    snapshots=hub/'models--Systran--faster-whisper-small'/'snapshots'
    for folder in (assets/'model',packages/'model',*snapshots.glob('*')):
        try:
            if all((folder/n).stat().st_size>0 for n in ('model.bin','config.json','tokenizer.json')) and any(
                (folder/n).is_file() for n in ('vocabulary.txt','vocabulary.json')):
                return folder
        except OSError:pass
    return None


def ffmpeg():
    for parent in (assets,packages):
        exe=next((parent/'imageio_ffmpeg').rglob('ffmpeg*.exe'),None)
        if exe:return str(exe)
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
        return get_ffmpeg_exe()
    except Exception:return ''


def inspect(deep=False):
    missing=set()
    try:
        import numpy as np
        np.lib.stride_tricks.sliding_window_view
    except Exception:missing.add('numpy')
    try:
        subprocess.run([ffmpeg(),'-version'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                       check=True,timeout=5,creationflags=subprocess.CREATE_NO_WINDOW)
    except Exception:missing.add('ffmpeg')
    # Keep native inference and decoding libraries out of idle/record-only sessions.
    from importlib.util import find_spec
    try:
        if find_spec('av') is None:missing.add('av')
        elif deep:
            import av
            av.filter.Filter('atempo')
    except Exception:missing.add('av')
    try:
        if 'av' in missing or any(find_spec(pkg) is None for pkg in
                ('faster_whisper','ctranslate2','tokenizers','huggingface_hub','onnxruntime')):
            missing.add('whisper')
        elif deep:
            from faster_whisper import WhisperModel, BatchedInferencePipeline
    except Exception:missing.add('whisper')
    if not model_folder():missing.add('model')
    return missing


def command(missing):
    # The embedded Python runtime has no pip. In that case use the regular installation.
    exe=Path(sys.executable).with_name('python.exe')
    python="& '"+str(exe).replace("'","''")+"'" if exe.exists() else 'py -3.14'
    target="'"+str(packages).replace("'","''")+"'"
    names=' '.join(TOOLS[key][3] for key in TOOLS if key in missing)
    cmd=f'{python} -m pip install --upgrade --target {target} {names}'
    if 'model' in missing:
        cmd+='\r\n'+python+''' -c "import os,sys; from pathlib import Path; p=Path(os.environ['LOCALAPPDATA'])/'PodcastEditor'/'packages'; sys.path.insert(0,str(p)); from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-small',local_dir=str(p/'model'),allow_patterns=['config.json','model.bin','tokenizer.json','vocabulary.txt','vocabulary.json'])"'''
    return cmd


def guide(parent,missing,blocking=False):
    import tkinter as tk
    from appearance import BG, INK, SURFACE, TEAL, MUTED, GOLD, button
    win=parent if blocking else tk.Toplevel(parent)
    win.title('پیش‌نیازهای تدوین پادکست')
    win.configure(bg=BG,padx=20,pady=16)
    win.resizable(False,False)
    def label(text,color=INK,size=10):
        tk.Label(win,text=text,fg=color,bg=BG,font=('Tahoma',size),anchor='e',justify='right').pack(fill='x',pady=4)
    label('پیش‌نیازهای برنامه',TEAL,14)
    if missing:
        label('ابزارهای زیر پیدا نشدند یا قابل اجرا نیستند. قابلیت‌های وابسته غیرفعال‌اند.',GOLD)
        if missing & {'model','whisper'} and not missing & {'numpy','ffmpeg'}:
            label('برش دستی و تنظیم صدا بدون تشخیص خودکار تپق در دسترس‌اند.')
    else:label('همهٔ ابزارهای لازم در دسترس‌اند.')
    for key,(title,description,url,_) in TOOLS.items():
        if missing and key not in missing:continue
        row=tk.Frame(win,bg=SURFACE,padx=8,pady=6)
        row.pack(fill='x',pady=2)
        tk.Label(row,text=description,bg=SURFACE,fg=INK,font=('Tahoma',10)).pack(side='right')
        tk.Button(row,text='↗  '+title,command=lambda u=url:os.startfile(u),bg=SURFACE,
            fg=TEAL,font=('Segoe UI',10,'bold'),relief='flat',bd=0,cursor='hand2').pack(side='left')
    label('برای رفتن به صفحهٔ دریافت، روی نام هر ابزار کلیک کنید.',MUTED)
    if missing:
        label('برای نصب با Python 3.14 دستور زیر را در PowerShell اجرا کنید و برنامه را دوباره باز کنید.',MUTED)
        value=command(missing)
        box=tk.Text(win,height=4,width=68,wrap='char',bg=SURFACE,fg=INK,font=('Consolas',9),relief='flat',padx=7,pady=5)
        box.insert('1.0',value)
        box.config(state='disabled')
        box.pack(fill='x',pady=4)
    actions=tk.Frame(win,bg=BG)
    actions.pack(fill='x',pady=(10,0))
    button(actions,'بستن' if blocking or not missing else 'ادامه',win.destroy,True)
    if missing:
        def copy():
            win.clipboard_clear()
            win.clipboard_append(value)
            copy_btn.config(text='کپی شد')
        copy_btn=button(actions,'کپی دستور نصب',copy)
        button(actions,'Python 3.14',lambda:os.startfile(PYTHON_URL),side='left')
    if not blocking:
        win.transient(parent)
        win.grab_set()
    win.update_idletasks()
    win.geometry('+%d+%d'%(max(0,(win.winfo_screenwidth()-win.winfo_reqwidth())//2),
                            max(0,(win.winfo_screenheight()-win.winfo_reqheight())//2)))


def main():
    try:
        import tkinter as tk
        root=tk.Tk()
    except Exception:
        import ctypes
        if ctypes.windll.user32.MessageBoxW(None,'برای اجرای برنامه Python 3.14 همراه با Tcl/Tk لازم است. صفحهٔ دریافت باز شود؟','Podcast Light',0x24|0x80000)==6:
            os.startfile(PYTHON_URL)
        return
    root.withdraw()
    missing=inspect()
    if 'numpy' in missing:
        from appearance import install
        install(root)
        guide(root,missing,True)
    else:
        from timeline import Editor
        editor=Editor(root,missing)
        if missing:root.after(180,lambda:guide(root,missing))
    root.deiconify()
    root.mainloop()


if __name__=='__main__':main()
