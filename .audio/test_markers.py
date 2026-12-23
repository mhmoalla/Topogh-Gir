"""Run on Windows with a local recording as argv[1]."""
import sys
import time
from tkinter import Tk
from timeline import Editor
from listening import WAITING, RESOLVED, GOLD

def check(path):
    root=Tk()
    root.withdraw()
    root.attributes('-alpha',0)
    editor=Editor(root,[])
    editor.mode='manual'
    root.deiconify()
    root.update()
    editor.accept([path])
    deadline=time.monotonic()+7
    while not editor.ready and time.monotonic()<deadline:
        root.update()
        time.sleep(.02)
    assert editor.ready
    editor.data['hits']=[1.,3.,5.,7.]
    cuts=[(.4,1.2),(2.,3.2)]
    pauses=[(4.5,5.5)]
    editor.proposal(cuts,pauses,[],False,{3.,5.,7.})
    root.update_idletasks()
    c=editor.canvas
    assert len(c.find_withtag('pause'))==1 and len(c.find_withtag('cut'))==2
    assert editor.marker_colors=={1.:RESOLVED,3.:WAITING,5.:WAITING,7.:WAITING}
    assert not any(row[-1] for row in editor.items)
    ids=c.find_withtag('hatch')
    before=[c.coords(i) for i in ids]
    time.sleep(.12)
    editor.animate_hatches()
    assert ids and before!=[c.coords(i) for i in ids]
    for l,r,h,items in editor.hatches:
        for item in items:
            coords=c.coords(item)
            if any(coords):
                assert min(coords[::2])>=l-.01 and max(coords[::2])<=r+.01
                assert min(coords[1::2])>=25.99 and max(coords[1::2])<=h+.01
    editor.proposal(cuts,pauses,['تعیین شروع برداشت بر اساس مکث در 3.000'],True)
    assert not c.find_withtag('hatch')
    assert editor.marker_colors=={1.:RESOLVED,3.:GOLD,5.:GOLD,7.:GOLD}
    editor.check.set(True)
    editor.refresh()
    assert len(editor.tree.get_children())==3
    editor.cursor=5.
    editor.approve()
    assert editor.marker_colors[5.]==RESOLVED and len(editor.tree.get_children())==2
    editor.close()
    print('PASS: motion, clipping, pause/cut, review and approval')

if __name__=='__main__':check(sys.argv[1])
