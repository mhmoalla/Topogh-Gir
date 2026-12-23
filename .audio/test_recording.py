"""Exercise the recorder and timeline without opening the microphone."""
import queue
import threading
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path
from unittest.mock import patch
import tkinter as tk
import recorder
import shortcuts
import timeline


def exercise(source):
    audio=subprocess.check_output([timeline.studio.ff,'-v','error','-i',str(source),
        '-t','5','-ar','48000','-ac','1','-f','s16le','-'],creationflags=subprocess.CREATE_NO_WINDOW)
    def playback(device,stop):
        while not stop.is_set():
            for i in range(0,len(audio),3840):
                if stop.wait(.015):return
                yield audio[i:i+3840]
    with tempfile.TemporaryDirectory() as folder,patch.object(recorder,'blocks',playback):
        root=tk.Tk()
        root.withdraw()
        editor=timeline.Editor(root,{'model'})
        editor.mode='manual'
        editor.record_folder=Path(folder)
        errors=[]
        def report(*args,**kwargs):errors.append(args)
        root.report_callback_exception=report
        root.attributes('-alpha',0)
        root.deiconify()
        root.update()
        def set_shortcut():
            win=next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
            widgets=[b for f in win.winfo_children() for b in f.winfo_children()]
            tree=next(w for w in widgets if isinstance(w,tk.ttk.Treeview))
            buttons=[b for b in widgets if isinstance(b,tk.Button)]
            tree.selection_set('mark')
            buttons[1].invoke()
            tree.event_generate('<KeyPress-F8>')
            buttons[0].invoke()
        with patch.object(shortcuts,'FILE',Path(folder)/'keys.json'):
            root.after(240,set_shortcut)
            root.after(1600,lambda:[w.destroy() for w in root.winfo_children() if isinstance(w,tk.Toplevel)])
            editor.configure_keys()
            assert shortcuts.load()['mark']=='F8',(errors,editor.keys)
            editor.keys=shortcuts.DEFAULT.copy()
        saved=[]
        def press(i):
            panel=editor.panel
            if i==4:
                assert panel.new.winfo_ismapped() and panel.new['state']=='normal'
                if panel.session.take:saved.append(panel.session.take.path)
                panel.new.invoke()
            elif i==3:
                assert len(panel.canvas.find_all())>5
                panel.select(1.2)
            elif i==1:
                from types import SimpleNamespace
                editor.transport_key(SimpleNamespace(keycode=40,state=0))
                editor.held.clear()
            else:(panel.main,panel.mark,panel.finish)[i].invoke()
        with patch.object(timeline.messagebox,'showwarning',report),patch.object(timeline.messagebox,'showerror',report):
            for delay,i in [(250,4),(510,1),(920,4),(1200,1),(1550,0),(1800,4),(2060,1),(2520,1),(2770,3),(3050,0),(3660,2)]:
                root.after(delay,press,i)
            root.after(4500,lambda:editor.panel.end() if editor.recording else None)
            editor.record()
            deadline=time.monotonic()+4
            while time.monotonic()<deadline and not editor.ready:
                root.update()
                time.sleep(.02)
            assert not errors,errors
            assert editor.ready and len(editor.data['hits'])==1,editor.data
            with wave.open(str(editor.src)) as w:
                seconds=w.getnframes()/w.getframerate()
                assert 1.8<seconds<3.2,seconds
            assert len(set(saved))==2 and editor.src not in saved
            for previous in saved:
                with wave.open(str(previous)) as f:
                    assert recorder.RATE<f.getnframes()<recorder.RATE*2.5
                    assert len(recorder.read_marks(previous))==1
            old,=[f for f in Path(folder).glob('*.wav') if f!=editor.src and f not in saved]
            with wave.open(str(old)) as a,wave.open(str(editor.src)) as b:
                assert a.readframes(57600)==b.readframes(57600)
                assert a.readframes(12000)!=b.readframes(12000)
            assert len(recorder.read_marks(old))==2
            print('Timeline OK',seconds,editor.data)
            source_path=editor.src
            hit=editor.data['hits'][0]
            editor.close()
            if '--auto' in sys.argv:
                events=queue.Queue()
                raw=Path(folder)/'test.raw'
                with patch.object(timeline.studio,'home',Path(folder)):
                    timeline.worker(events,1,threading.Event(),source_path,raw,True,None,'auto',threading.Lock())
                messages=list(events.queue)
                assert messages[-1][1]=='proposal' and messages[-1][-1],messages[-1]
                assert any(m[1]=='markers' and hit in m[2] for m in messages)
                print('Auto OK',messages[-1][2])


if __name__=='__main__':exercise(Path(sys.argv[1]))
