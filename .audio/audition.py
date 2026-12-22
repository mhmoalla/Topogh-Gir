"""Point cues on the rendered mono timeline (RIFF and Audition CSV)."""
import struct
import wave


def points(cuts, pauses, clicks, checks, source_rate, rate, frames):
    # Merge overlapping trims, retaining a retake label at a shared splice.
    spans = []
    for a, b, kind in sorted((round(a*source_rate), round(b*source_rate), kind)
                             for group, kind in [(cuts,'Retake'), (pauses,'Pause')]
                             for a,b in group):
        if b <= a:
            continue
        if spans and a <= spans[-1][1]:
            start,end,prev = spans.pop()
            a,b,kind = start,max(end,b),max(prev,kind)
        spans.append((a,b,kind))
    events = [(a,kind) for a,b,kind in spans]
    events.extend((round(t*source_rate),kind) for times,kind in
                  [(clicks,'Click'),(checks,'Check')] for t in times)
    removed = index = 0
    result = {}
    for sample,kind in sorted(events):
        while index < len(spans) and spans[index][1] <= sample:
            a,b,_ = spans[index]
            removed += b-a
            index += 1
        if kind in ('Click','Check') and index < len(spans) and sample >= spans[index][0]:
            continue
        pos = min(frames-1,max(0,round((sample-removed)*rate/source_rate)))
        result.setdefault(pos,kind)
    return [(pos,f'{kind} {i:03d}') for i,(pos,kind) in enumerate(result.items(),1)]


def chunk(name, data):
    return struct.pack('<4sI',name,len(data))+data+b'\0'*(len(data)%2)


def mark_wav(path, cuts, pauses, clicks, checks, source_rate):
    with wave.open(str(path),'rb') as wav:
        rate,frames = wav.getframerate(),wav.getnframes()
    markers = points(cuts,pauses,clicks,checks,source_rate,rate,frames)
    if not markers:
        return []
    cues = bytearray(struct.pack('<I',len(markers)))
    labels = bytearray(b'adtl')
    for i,(pos,name) in enumerate(markers,1):
        cues.extend(struct.pack('<II4sIII',i,pos,b'data',0,0,pos))
        labels.extend(chunk(b'labl',struct.pack('<I',i)+name.encode('ascii')+b'\0'))
    with path.open('r+b') as f:
        if f.read(4)!=b'RIFF':
            raise ValueError('Expected RIFF WAV')
        size = f.seek(0,2)
        data = b'\0'*(size%2)+chunk(b'cue ',cues)+chunk(b'LIST',labels)
        length = struct.pack('<I',size+len(data)-8)
        f.write(data)
        f.seek(4)
        f.write(length)
    return markers


def write_csv(path, markers, rate):
    with path.open('x',encoding='ascii',newline='') as f:
        f.write('Name\tStart\tDuration\tTime Format\tType\tDescription\r\n')
        for pos,name in markers:
            minutes,ms = divmod(round(pos*1000/rate),60000)
            f.write(f'{name}\t{minutes}:{ms/1000:06.3f}\t0:00.000\tdecimal\tCue\t\r\n')
