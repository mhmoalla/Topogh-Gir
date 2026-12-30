"""Exercise the visible timeline and Windows audio queue using digital silence."""
import time
import tkinter as tk
import traceback
from pathlib import Path

def run():
    import timeline, transport
    import numpy as np
    root=tk.Tk()
    root.withdraw()
    root.attributes('-alpha',0)
    errors=[]
    root.report_callback_exception=lambda *e: errors.append(e)
    editor=timeline.Editor(root)
    assert editor.can_auto and not editor.missing
    editor.welcome.pack_forget()
    editor.body.pack(fill='both',expand=True)
    root.deiconify()
    root.update()
    editor.duration=7.
    editor.samples=np.zeros(7*editor.rate,'f')
    editor.peaks=editor.samples[::256]
    editor.gain=1.
    editor.player=transport.Player(editor.samples,editor.rate)
    editor.cuts=[(2.1,3.8,1)]
    editor.refresh()
    editor.view(0,2.)
    editor.play('cursor')
    editor.zoom(.5)
    width=editor.canvas.winfo_width()
    assert width>300,width
    pages=[0.]
    start=time.monotonic()
    try:
        while editor.playing:
            root.update()
            assert not errors,errors
            assert time.monotonic()-start<13
            if editor.left!=pages[-1]:pages.append(editor.left)
            x=editor.canvas.coords('head')[0]
            assert 0<=x<width,(width,x,editor.cursor)
            assert abs(editor.span-1)<1e-6
            time.sleep(.012)
        assert not editor.player.error,editor.player.error
        assert len(pages)>=5 and pages[-1]==6.,pages
        assert any(b-a>1.5 for a,b in zip(pages,pages[1:])),pages
        assert editor.cursor==7.
        # A second pass starts off-screen. Let it enter a future page, then
        # pan back to the beginning while playback continues to the end.
        editor.cursor=0.
        editor.view(1.,1.)
        editor.play('cursor')
        entered=turned=False
        start=time.monotonic()
        while editor.playing:
            root.update()
            assert not errors,errors
            assert time.monotonic()-start<13
            if turned:
                assert editor.left==0.
                assert not editor.canvas.find_withtag('head')
            elif editor.cursor<1.:
                assert editor.left==1. and not editor.canvas.find_withtag('head')
            elif editor.cursor<2.:
                assert editor.left==1. and editor.canvas.find_withtag('head')
                entered=True
            else:
                assert entered and editor.left>1.
                editor.scrollview('moveto',0.)
                turned=True
            time.sleep(.012)
        assert turned and editor.cursor==7. and editor.left==0.
        editor.locate()
        assert editor.left==6. and editor.canvas.find_withtag('head')
        return str((width,pages,editor.cursor,'manual pan and return passed'))
    finally:
        editor.close()

if __name__=='__main__':
    result=Path(__file__).with_suffix('.log')
    try:result.write_text('PASS '+run(),encoding='utf8')
    except Exception:
        result.write_text(traceback.format_exc(),encoding='utf8')
        raise
