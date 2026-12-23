"""Whistle-only markers for 32 kHz mono Auto input."""
from bisect import bisect_right
from difflib import SequenceMatcher
import re
import numpy as np
from match import features, compare

RATE = 32000


def whistles(x, ref):
    """Isolated pitched bursts. Analyse 20 ms frames with a 10 ms hop."""
    hop=RATE//100
    window=np.hanning(2*hop)
    rows=[]
    for offset in range(0,len(x)-hop,256*hop):
        part=x[offset:offset+257*hop]
        if len(part)<2*hop:
            break
        frames=np.lib.stride_tricks.sliding_window_view(part,2*hop)[::hop]
        power=abs(np.fft.rfft(frames*window))**2
        k=power.argmax(1)
        bins=np.clip(k[:,None]+np.arange(-2,3),0,power.shape[1]-1)
        narrow=np.take_along_axis(power,bins,axis=1).sum(1)/(power.sum(1)+1e-14)
        rows.append(np.column_stack((k*50,narrow,20*np.log10(frames.std(1)+1e-9))))
    if not rows:
        return
    freq,purity,db=np.vstack(rows).T
    active=np.flatnonzero((freq>=850)&(freq<=4200)&(purity>.67)&(db>ref-13))
    for group in np.split(active,np.flatnonzero(np.diff(active)>3)+1):
        if len(group)<4:
            continue
        a,b=int(group[0]),int(group[-1])
        if a<22 or b+25>=len(db) or b-a>80 or len(group)<.7*(b-a+1):
            continue
        pitch=freq[group]
        if purity[group].mean()<.82 or np.max(abs(np.diff(pitch)))>350:
            continue
        # Reject sustained music, whistles inside speech and weak tonal noise.
        level=db[group].max()
        sides=np.r_[db[a-22:a-4],db[b+8:b+25]]
        if level<ref-4 or np.percentile(sides,90)>min(ref-7,level-21):
            continue
        if np.ptp(pitch)<100 and (len(group)<8 or purity[group].mean()<.93):
            continue
        yield (a+b+2)/200, ((a-4)/100,(b+9)/100)


def markers(x, ref, spans=None):
    tones=dict(whistles(x,ref))
    if spans is not None:
        spans.update(tones)
    if not tones:
        return [],[]
    times=list(tones)
    first=times[0]
    # The zero anchor lets the first whistle reject an earlier take.
    if first>5 or x[:max(1,round((first-.18)*RATE))].std()>10**((ref-19)/20):
        times.insert(0,0.)
    return times,[]


def prefix_score(before, after):
    n = len(before)
    if n < 6:
        return 0
    return max(SequenceMatcher(None, before, after[:k], autojunk=False).ratio()
               for k in range(n-2, n+4))


def normalized(word):
    token = re.sub(r'[^آ-ی]', '', word).translate(str.maketrans('يكآ','یکا'))
    return 'یک' if token=='یه' else token


def retry_matches(x, read, options, a, resume, limit, tokens, index):
    # Decode each side independently. Continuous ASR can collapse repeated words.
    start=max(options[0][1]-.15,a-7,0)
    end=min(limit,resume+5)
    if end-resume<.45:
        return []
    def snippet(l,r):
        return [(l+u,l+v,normalized(w)) for u,v,w in read(x[round(l*RATE):round(r*RATE)]) if v>u]
    after=''.join(w for _,_,w in snippet(resume-.12,end))
    if len(after)<5:
        return []
    local=snippet(start,a+.10)
    matches=[]
    for left,b in options:
        if b<start or a-b>5:
            continue
        candidates=[''.join(tokens[index(b):index(a+.25)]),
                    ''.join(w for u,v,w in local if v>b+.03)]
        for before in candidates:
            if len(before)<6 or len(before)>len(after)+2:
                continue
            ratio=prefix_score(before,after)
            if ratio>=.76 and before[:2]==after[:2] or ratio>=.84:
                matches.append((ratio,left,b))
    return matches


def extended_retry(x, read, lower, a, resume, limit):
    # Use longer context and word boundaries even without a preceding pause.
    lo=max(lower,a-15)
    hi=min(limit,resume+12)
    if a-lo<.55 or hi-resume<.55:
        return []
    def decode(l,r):
        return [(l+float(u),normalized(w)) for u,v,w in
                read(x[round(l*RATE):round(r*RATE)]) if v>u and normalized(w)]
    first=decode(lo,a+.06)
    second=''.join(w for _,w in decode(resume,hi))
    for k,(time,_) in enumerate(first):
        phrase=''.join(w for _,w in first[k:])
        if len(phrase)<10 or not second.startswith(phrase[:4]) or time<lo+.1:
            continue
        score=prefix_score(phrase,second)
        if score<.86 or time>a-.4:
            continue
        points=round(time*RATE)+np.arange(-2560,2561,80)
        levels=[x[i-320:i+320].std() for i in points]
        if min(levels)<.25*x[round(time*RATE):round(a*RATE)].std():
            cut=float(points[np.argmin(levels)])/RATE
            return [(score,cut,cut)]
    return []


def earlier_fragment(x, z, words, following, lower, end, resume):
    """Match a partial restart before an unmarked pause against the final take."""
    # Persian ASR sometimes spells the same consonant in different ways.
    letters = str.maketrans('صثذضظط','سسزززت')
    target = following.translate(letters)
    if len(target)<3:
        return None
    for start,_,word in words:
        if start<lower+.18 or not .30<=end-start<=3:
            continue
        token=normalized(word).translate(letters)
        if len(token)<3 or not target.startswith(token[:3]):
            continue
        # Word boundaries can be tens of milliseconds early. Compare the
        # entire available opening before adjusting the cut to a quiet point.
        times=start+np.arange(-.04,.121,.02)
        score=max(compare(z,b,resume,min(.95,end-b)) for b in times)
        if score<.39:
            continue
        points=round(start*RATE)+np.arange(-960,1921,80)
        level=np.array([x[i-240:i+240].std() for i in points])
        # Prefer the predicted onset over a dip in the preceding syllable.
        ceiling=.55*x[round(start*RATE):round(end*RATE)].std()
        usable=np.flatnonzero(level<ceiling)
        if len(usable):
            return float(points[usable[0]])/RATE
    return None


def marked_cuts(x, words, gaps, hits, read=None, contexts=None, feature_cache=None):
    ends = [w[1] for w in words]
    tokens = [normalized(w[2]) for w in words]
    def index(time):
        return bisect_right(ends, time+.035)

    cuts, notes = [], []
    boundaries = [(float(a),float(b)) for a,b in gaps if b-a >= .1599]
    # All three context widths use the same cleaned recording.
    def spectrum():
        if feature_cache is None:
            return features(x)
        if not feature_cache:
            feature_cache.append(features(x))
        return feature_cache[0]
    z = None
    previous = None
    for number, t in enumerate(hits):
        if number == 0 and not t:
            boundaries.insert(0,(0.,0.))
            continue
        if contexts and t in contexts:
            words,radius=contexts[t]
            ends=[w[1] for w in words]
            tokens=[normalized(w[2]) for w in words]
        gap = next(((a,b) for a,b in boundaries if a <= t <= b), None)
        if gap is None:
            notes.append(f'بررسی مرز سکوت در {t:.3f}')
            previous = None
            continue
        a, resume = gap
        if number == 0:
            previous = gap
            continue
        if resume >= len(x)/RATE-.10 or previous == gap:
            notes.append(f'بررسی برداشت بعد از علامت در {t:.3f}')
            previous = gap
            continue
        # Ignore a short isolated rustle just before a marker when aligning speech.
        prior = next(((l,b) for l,b in reversed(boundaries) if b<=a),None)
        if prior and a-prior[1]<.20 and prior[1]-prior[0]>.50 and t-a<.40:
            a=prior[0]
        lower = max(previous[1] if previous else 0, a-(30 if contexts else 20))
        if contexts:
            lower=max(lower,t-radius)
        options = [(l,b) for l,b in boundaries if lower <= b <= a-.24]
        stop = index(t)
        following = ''.join(tokens[stop:index(hits[number+1]) if number+1<len(hits) else stop+65])
        matches = []
        for left, start in options:
            before = ''.join(tokens[index(start):stop])
            ratio = prefix_score(before, following)
            if z is None:
                z = spectrum()
            audio = float(compare(z,start,resume,a-start))
            short_echo=(contexts and .35<a-start<1 and t-a>1 and
                        len(before)>=6 and before[:2]==following[:2] and
                        ratio>=.66 and audio>=.22)
            # A correction may insert a word after a matching opening.
            # Compare that opening before falling back to an older pause.
            same_opening=(contexts and .7<a-start<4 and len(before)>=9 and
                          before[:2]==following[:2] and ratio>=.63 and
                          compare(z,start,resume,.4)>=.24)
            if same_opening or short_echo or ratio >= .76 or audio >= .36 or (ratio >= .57 and audio >= .24):
                matches.append((ratio+.5*audio, left, start))
        # A speaker can restart inside a sentence after only a short breath.
        # Only accept a short boundary with a strong acoustic match.
        if not matches and contexts:
            for left,start in gaps:
                if .0799<=start-left<.1599 and lower<=start and .5<a-start<6:
                    if z is None:
                        z=spectrum()
                    audio=float(compare(z,start,resume,a-start))
                    if audio>=.40:
                        matches.append((audio,float(left),float(start)))
        # A false start can be shorter than a word. Require either an
        # unfinished transcript or the same acoustic onset after the snap.
        if not matches and resume-a>.65:
            brief=[(l,b) for l,b in boundaries if lower<=b and .10<=a-b<.24]
            if brief:
                left,start=brief[-1]
                fragment=words[index(start):stop]
                broken=any(v.rstrip().endswith(('...', '…')) for _,_,v in fragment)
                if z is None:
                    z=spectrum()
                onset=float(compare(z,start,resume,a-start))
                # A truncated syllable is sometimes entirely absent from ASR.
                # Require voiced sound between two clear pauses, not just noise.
                omitted=False
                if contexts and not fragment and start-left>=.22 and t-a>.50:
                    part=x[round(start*RATE):round(a*RATE)]
                    frames=part[:len(part)//640*640].reshape(-1,640)
                    power=abs(np.fft.rfft(frames*np.hanning(640)))**2
                    voiced=power[:,2:12].sum(1)>.25*power.sum(1)
                    background=x[round(left*RATE):round(start*RATE)].std()
                    omitted=voiced.mean()>.45 and part.std()>4*background
                if (broken and start-left>=.20) or omitted or onset>=.42:
                    matches.append((1.,left,start))
                    notes.append(f'حذف شروع نیمه‌کاره پیش از علامت {t:.3f}')
        # A retry may start inside a sentence without a full pause.
        # Require a matching opening and a substantial repeated suffix.
        if not matches and options and following:
            if stop and words[stop-1][1]>a+.4 and words[stop-1][0]<a+.1:
                stop-=1
                following=tokens[stop]+following
            # A pause within the rejected sentence may follow its true start.
            for k in range(index(max(options[0][1],a-(radius if contexts else 9)))+1,stop-2):
                last=max((b for _,b in options if b<=words[k][0]),default=options[0][1])
                start = words[k][0]
                before = ''.join(tokens[k:stop])
                if start<last+.3 or len(before)<12 or not following.startswith(before[:4]):
                    continue
                score = max(SequenceMatcher(None,before,following[:j],autojunk=False).ratio()
                            for j in range(len(before)-2,len(before)+10))
                if score<.81:
                    continue
                samples = round(start*RATE)+np.arange(-1600,1601,80)
                energy = [x[i-320:i+320].std() for i in samples]
                if min(energy)<(.30 if score>=.86 else .22)*x[round(last*RATE):round(a*RATE)].std():
                    cut = float(samples[np.argmin(energy)])/RATE
                    matches.append((score,cut,cut))
                    break
        if not matches and read is not None:
            limit=hits[number+1]-.12 if number+1<len(hits) else len(x)/RATE
            try:
                if options:
                    matches=retry_matches(x,read,options,a,resume,limit,tokens,index)
                if not matches:
                    matches=extended_retry(x,read,lower,a,resume,limit)
            except RuntimeError as error:
                notes.append(f'خطای بازشناسی در {t:.3f} ـ {error}')
            if matches:
                notes.append(f'تکرار تأییدشده با بازشناسی مجدد در {t:.3f}')
        # A repeated word may have no pause before it. Snap the ASR
        # timestamp to a nearby low-energy point after acoustic validation.
        if not matches and contexts and stop and following:
            start=words[stop-1][0]
            token=tokens[stop-1]
            if lower<=start and .25<a-start<1 and len(token)>=3 and following.startswith(token[:2]):
                if z is None:
                    z=spectrum()
                if compare(z,start,resume,a-start)>=.36:
                    points=round(start*RATE)+np.arange(-3200,3201,80)
                    points=points[points>=max(320,lower*RATE)]
                    energy=[x[p-320:p+320].std() for p in points]
                    if min(energy)<.3*x[round(start*RATE):round(a*RATE)].std():
                        cut=float(points[np.argmin(energy)])/RATE
                        matches.append((1.,cut,cut))
        # An explicit marker can introduce a complete rewording. Prefer
        # matching evidence, then use the last clear pause in the take.
        if not matches and contexts and radius==30 and t-a>=.25 and resume-t>=.25:
            # Try clear sentence boundaries first, then shorter pauses.
            possible=[(l,b) for l,b in boundaries if lower<=b<=a-.1 and a-b<=30]
            clear=[(l,b) for l,b in possible if b-l>=.35 and a-b<=12]
            if possible:
                # The reference silence is not a sentence boundary when
                # speech has already paused since the opening marker.
                if number==1 and len(possible)>1 and clear and clear[-1]==previous:
                    clear=[]
                left,start=(clear or possible)[-1]
                matches.append((0.,left,start))
                notes.append(f'تعیین شروع برداشت بر اساس مکث در {t:.3f}')
        if matches:
            _, left, start = max(matches)
            begin = min(left+.32,(left+start)/2)
            # A speaker can retry once without a marker, then signal
            # the next retry. Remove both fragments, keeping the lead-in.
            lead=.16
            if contexts and following and z is not None and start>left:
                prior=next(((l,b) for l,b in reversed(boundaries) if lower<=b<left),None)
                # A short introductory word separated by a hesitation can
                # change in the retake. Keep neither connector twice.
                connectors={'یعنی','ولی','اما','پس','بنابراین','بلکه','البته'}
                if (prior and .18<=left-prior[1]<=.75 and start-left<.4
                        and prior[1]-prior[0]>=.25 and stop<len(tokens)
                        and tokens[stop] in connectors and a-start>1):
                    opening=[tokens[j] for j,(u,v,_) in enumerate(words)
                             if prior[0]<=u<left and prior[1]-.12<v<=start+.10]
                    if len(opening)==1 and opening[0] in connectors:
                        left,start=prior
                        begin=min(left+.32,(left+start)/2)
                        prior=None
                if prior and start-left<=3 and left-prior[1]>=.45:
                    anchor=earlier_fragment(x,z,words,following,prior[1],left,resume)
                    if anchor is not None:
                        begin=anchor
                        lead=.11
                        notes.append(f'حذف تکرار میانهٔ جمله از {anchor:.3f} تا علامت {t:.3f}')
            if previous and start == previous[1]:
                # A failed retry begins where the preceding marker resumes.
                begin = start-.16
                if cuts and abs(cuts[-1][1]-begin)<.06:
                    begin = cuts.pop()[0]
            cuts.append((begin, resume-lead))
        else:
            notes.append(f'بررسی دستی در {t:.3f} ثانیه، برداشت قبلی حفظ شد')
        previous = gap
    return [(round(a,3),round(b,3)) for a,b in cuts], notes


def soften_clicks(x, ref):
    """Suppress isolated millisecond treble spikes without cutting speech."""
    threshold = .25 * 10**(ref/20)
    times = []
    for offset in range(0,len(x),RATE*30):
        z = np.diff(x[offset:offset+RATE*30], n=3)
        peak = abs(z[:len(z)//16*16].reshape(-1,16)).max(axis=1)
        if len(peak)<45:
            continue
        windows = np.lib.stride_tricks.sliding_window_view(peak,45)
        local = np.maximum(windows[:,:18].mean(1), windows[:,27:].mean(1))
        for i in np.flatnonzero(windows[:,22] > np.maximum(threshold,10*local))+22:
            center = offset+int(i)*16+8
            if times and center/RATE-times[-1]<.002:
                continue
            times.append(center/RATE)
            part = x[center-96:center+96]
            kernel = np.hanning(31)
            filtered = np.convolve(part,kernel/kernel.sum(),mode='same')
            part += (filtered-part)*np.minimum(1,2*np.hanning(len(part)))
    return times




def auto_edit(x, words, analysis, analyze, read=None, audit=None, regions=None, override=None, selected_tones=None, partial=None):
    ref=analysis[0]
    tones={}
    if selected_tones is None:
        hits, doubtful = markers(x, ref, tones)
    else:
        tones=dict(selected_tones)
        hits,doubtful=list(tones),[]
        if hits and (hits[0]>5 or x[:max(1,round((tones[hits[0]][0]-.05)*RATE))].std()>10**((ref-19)/20)):
            hits.insert(0,0.)
    if audit is not None:
        audit[:]=[hits,doubtful]
    if not hits:
        return [], analysis, ['سوتی پیدا نشد. همهٔ برداشت‌ها حفظ شدند.']
    notes=[f'سوت‌های شناسایی‌شده {list(tones)}']
    for left,right in tones.values():
        x[round(left*RATE):round(right*RATE)]=0
    clicks = soften_clicks(x,ref)
    notes.append(f'کاهش صدای کلیک‌های کوتاه، تعداد {len(clicks)}')
    analysis = analyze(x)
    # Multiple whistles in one silence surround only one rejected take.
    # Keep the last whistle so the following speech window starts after it.
    grouped = [hits[0]]
    groups={t:[t] for t in hits}
    for t in hits[1:]:
        if len(grouped)>1 and any(a<=grouped[-1]<t<=b for a,b in analysis[1]):
            groups[t].extend(groups[grouped[-1]])
            grouped[-1]=t
        else:
            grouped.append(t)
    hits=grouped
    if override is not None:
        return list(override),analysis,notes
    if regions is None:
        cuts, review = marked_cuts(x,words,analysis[1],hits,read)
    else:
        from local_speech import windows
        feature_cache=[]
        contexts={}
        pending=hits[1:]
        cuts,review=[],[]
        if partial and pending:
            # Give the editor immediate acoustic candidates while ASR runs.
            quick,_=marked_cuts(x,[],analysis[1],hits,
                contexts={t:([],8) for t in pending},feature_cache=feature_cache)
            partial(quick,analysis[2],[],frozenset(tones))
        for radius in (8,15,30):
            if not pending:
                break
            spans=windows(hits,len(x)/RATE,pending,radius)
            notes.append(f'بررسی {len(pending)} علامت با پنجرهٔ {radius} ثانیه، مجموع {sum(b-a for a,b in spans):.2f} ثانیه')
            regions.phase=(radius,len(pending))
            local=regions.read(x,spans)
            for t in pending:
                contexts[t]=(local,radius)
            cuts,review=marked_cuts(x,[],analysis[1],hits,contexts=contexts,feature_cache=feature_cache)
            pending=[t for t in pending if not any(l<=t<=r for l,r in cuts)]
            if partial and pending and radius<30:
                remaining=frozenset(mark for t in pending for mark in groups[t])
                partial(cuts,analysis[2],review,remaining)
        notes.append(f'مدت صدای تازه پردازش‌شده با Whisper در این اجرا {regions.seconds:.2f} ثانیه')
    return cuts, analysis, notes+review







