"""Map source markers through the union of retakes and pause trims."""
def output_time(t, edits, rate=32000):
    stop=round(t*rate)
    kept=cursor=0
    for a,b in sorted(edits):
        i,j=round(a*rate),round(b*rate)
        if i>=stop:
            break
        kept+=max(0,i-cursor)
        cursor=max(cursor,j)
    return (kept+max(0,stop-cursor))/rate


def stamp(t):
    minutes,ms=divmod(round(t*1000),60000)
    return f'{minutes:02d}:{ms/1000:06.3f} ({t:.3f} s)'


def review_text(audit,cuts,pauses,duration):
    hits,uncertain=audit
    issues=[]
    for t in sorted(hits[1:]+uncertain):
        if any(a<=t<=b for a,b in cuts):
            continue
        issues.append((t,'ضربهٔ مشکوک' if t in uncertain else 'شروع برداشت ناموفق مشخص نشد'))
    edits=cuts+pauses
    total=output_time(duration,edits)
    lines=['راهنمای بازبینی در فایل خروجی MP3 یا WAV', f'تعداد موارد نیازمند بررسی {len(issues)}']
    if not hits:
        lines.append('سوتی پیدا نشد. همهٔ برداشت‌ها حفظ شدند.')
    elif not issues:
        lines.append('برای علامت‌های شناسایی‌شده مورد حل‌نشده‌ای باقی نماند.')
    else:
        lines.append('از زمان شروع پیشنهادی گوش بده. بازهٔ شنیدن را یکجا حذف نکن.')
    for n,(t,why) in enumerate(issues,1):
        pos=output_time(t,edits)
        lines.extend(['',f'{n} ـ {why}',f'شروع شنیدن در خروجی  {stamp(max(0,pos-8))}',
                      f'محل تقریبی علامت در خروجی  {stamp(pos)}',
                      f'تا اینجا گوش بده  {stamp(min(total,pos+4))}',
                      f'زمان علامت در فایل خام  {stamp(t)}'])
    return '\n'.join(lines)+'\n',len(issues)
