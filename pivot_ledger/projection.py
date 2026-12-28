from __future__ import annotations

PROTECTED_RECENT_MESSAGES=3
CLARIFY_LINE_PREFIX='上一轮 clarify 问句: '
ACTIVE_SECTION='## 活跃任务'
DONE_SECTION='## 最近已结束任务'
FOCUS_SECTION='## 焦点事件'
RECENT_SECTION='## 最近对话'
FOCUS_LINE_PREFIX='focus_event('

def _assemble(active, done, msg, focus=None):
    out=[ACTIVE_SECTION,*(active or ['(无)']),DONE_SECTION,*(done or ['(无)'])]
    if focus: out += [FOCUS_SECTION,*focus]
    return '\n'.join([*out,RECENT_SECTION,*(msg or ['(无)'])])

def protected_recent_lines(lines):
    clarify=next((x for x in reversed(lines) if x.startswith(CLARIFY_LINE_PREFIX)),None)
    recent=[x for x in lines if not x.startswith((CLARIFY_LINE_PREFIX,FOCUS_LINE_PREFIX))][-PROTECTED_RECENT_MESSAGES:]
    return [x for x in lines if x.startswith('历史摘要 ')]+recent+([clarify] if clarify else [])

def _sections(text):
    out=[]
    for line in text.split('\n'):
        if line.startswith('## ') or not out: out.append((line,[]))
        else: out[-1][1].append(line)
    return out

def _join_sections(sections):
    return '\n'.join(x for header,lines in sections for x in [header,*lines])

def protected_projection_floor(text):
    sections=_sections(text)
    keep={id(x) for h,lines in sections if h==RECENT_SECTION for x in protected_recent_lines(lines)}
    for _h,lines in sections: lines[:]=[x for x in lines if id(x) in keep]
    return _join_sections(sections)

def _priority(line):
    m=line.find('/P')
    if m < 0 or m + 2 >= len(line):
        return -1
    digit=ord(line[m+2])-48
    return digit if 0 <= digit <= 9 else -1

def _trim_candidates(text, lines):
    section=''
    groups=[[],[],[],[]]
    for i,line in enumerate(lines):
        if line.startswith('## '):
            section=line
            continue
        if section==ACTIVE_SECTION: groups[3].append(i)
        elif section==DONE_SECTION: groups[1].append(i)
        elif section==FOCUS_SECTION: groups[2].append(i)
        elif section==RECENT_SECTION and not line.startswith(('历史摘要 ',CLARIFY_LINE_PREFIX)):
            (groups[0] if not line.startswith(FOCUS_LINE_PREFIX) else groups[1]).append(i)
    groups[3].sort(key=lambda i:(_priority(lines[i]),i),reverse=True)
    return [groups[0][:-PROTECTED_RECENT_MESSAGES],groups[1][::-1],groups[2],groups[3]],[]

def _trim_active_plain(active: str, length: int, budget: int) -> tuple[str, int]:
    lines=active.split('\n')
    buckets=([],[],[],[],[])
    for i,line in enumerate(lines[1:],1):
        pos = line.find('/P')
        priority = ord(line[pos + 2]) - 48 if 0 <= pos < len(line) - 2 else -1
        buckets[min(priority + 1, 4)].append(i)
    removed=0
    for bucket in buckets[::-1]:
        for i in reversed(bucket):
            if length<=budget:
                return '\n'.join(x for x in lines if x is not None),removed
            length-=len(lines[i])+1
            lines[i]=None
            removed+=1
    return '\n'.join(x for x in lines if x is not None),removed

def _trim_plain(text: str, budget: int) -> tuple[str, int] | None:
    done_mark='\n'+DONE_SECTION+'\n'
    recent_mark='\n'+RECENT_SECTION+'\n'
    done_at=text.find(done_mark)
    recent_at=text.find(recent_mark,done_at+len(done_mark))
    if done_at<0 or recent_at<0:
        return None
    active=text[:done_at]
    done=text[done_at+1:recent_at]
    recent=text[recent_at+1:]
    body_at=recent.find('\n')+1
    body=recent[body_at:]
    cursor = len(body)
    cut = cursor
    for _ in range(PROTECTED_RECENT_MESSAGES):
        pos = body.rfind('\n', 0, cursor)
        if pos<0:
            cut=0
            break
        cut = pos + 1
        cursor = pos
    recent=recent[:body_at]+body[cut:]
    removed=body[:cut].count('\n')
    length=len(active)+len(done)+len(recent)+2
    if length<=budget:
        return '\n'.join((active,done,recent)),removed
    done_body=len(done)-len(DONE_SECTION)
    if done_body>0 and length-done_body>budget:
        removed+=done.count('\n')
        length-=done_body
        done=DONE_SECTION
    while length>budget and done!=DONE_SECTION:
        pos=done.rfind('\n')
        if pos<=len(DONE_SECTION):
            break
        length-=len(done)-pos
        done=done[:pos]
        removed+=1
    if length<=budget:
        return '\n'.join((active,done,recent)),removed
    active,evicted=_trim_active_plain(active,length,budget)
    removed+=evicted
    result='\n'.join((active,done,recent))
    return (result,removed) if len(result)<=budget else (protected_projection_floor(text),removed)

def trim_projection(text,budget):
    if len(text)<=budget: return text,0
    if (CLARIFY_LINE_PREFIX not in text and '历史摘要 ' not in text
            and FOCUS_LINE_PREFIX not in text):
        fast=_trim_plain(text,budget)
        if fast is not None: return fast
    lines=text.split('\n')
    order,_=_trim_candidates(text,lines)
    removed=set()
    length=len(text)
    for group in order:
        for i in group:
            if length<=budget: break
            removed.add(i)
            length-=len(lines[i])+1
        if length<=budget: break
    if not removed: return protected_projection_floor(text),0
    out='\n'.join(x for i,x in enumerate(lines) if i not in removed)
    return (out if len(out)<=budget else protected_projection_floor(text),len(removed))
