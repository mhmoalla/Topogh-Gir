"""Verify that appending captured samples never moves finished waveform pixels."""
from array import array
from types import SimpleNamespace
import numpy as np
from recorder import Panel,overview_span,pixel_peaks


def test_stable_columns():
    peaks=array('H',((n*7919)%32768 for n in range(8000)))
    frames=0
    for w in (360,820,1148,1920):
        for left,span in ((0,20),(4.237,12.9),(14.937,.5),(14.999,1.2),(0,40)):
            prev=None
            for n in range(1500,1551,2):
                current=pixel_peaks(peaks[:n],100,left,span,w,n/100)
                if prev is not None:
                    completed=max(0,len(prev)-1)
                    np.testing.assert_array_equal(prev[:completed],current[:completed])
                    frames+=1
                prev=current
    assert overview_span(15.4)==20 and overview_span(20.04)==40
    panel=SimpleNamespace(over_span=20.)
    event=SimpleNamespace(x=287,widget=SimpleNamespace(winfo_width=lambda:1148))
    points=[]
    panel.select=points.append
    Panel.seek(panel,event,True)
    assert points==[5.]
    print(frames,'stable frame transitions; overview seek OK')


if __name__=='__main__':test_stable_columns()
