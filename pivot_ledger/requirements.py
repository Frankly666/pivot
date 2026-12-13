"""User-owned document obligations. Coordinator patches cannot weaken them."""
import re

from pivot_ledger.receipts import problem

_DOCUMENT = re.compile(r'报告|简报|周报|月报|报表|文档|书面|文件|report\b|document\b', re.I)
_ORAL = re.compile(r'仅口头|无需(?:提交|交付|生成)?(?:文件|报告)|no (?:file|report) required', re.I)
_MERGED = re.compile(r'(?:合并|统一|综合|同一份|合在|汇总为一|combined|single report)', re.I)
_EACH = re.compile(r'各(?:自)?(?:交付|交|提交|出具|写|做|给)?(?:一份|的)|分别(?:交付|提交|出具|写|做|给)')
_SINGLE = re.compile(r'一份[^。；，\n]{0,28}?(?:报告|简报|周报|月报|报表|文档|文件)')
_NUM_DOCS = re.compile(r'([二两三四五六七八2-8])份(?:可回查|不同|独立|单独|书面)*(?:报告|简报|文档|文件)')
_NUMBER = re.compile(r'(?<![\w.])\d+(?:\.\d+)?(?![\w.])', re.ASCII)
_COUNT = {'两': 2, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8}


_PRECISION = re.compile(r'(?:百分比|百分数|百分率)[^，。；\n]{0,10}?保留([一二两三四五六七八1-8])位小数')
_TAG = re.compile(r'(?:代号|编号|标识码)(?:为|是)?[：:\s]*([A-Za-z][A-Za-z0-9_-]*\d[A-Za-z0-9_-]*)')
_RATE = re.compile(r'(?:率|比例|百分比|percentage\b|rate\b)', re.I)
_RESULT = re.compile(r'\d(?:\.\d+)?\s*[%％]|\b0\.\d+|(?:率|比例)\s*(?:为|是|[:：=])\s*\d+/\d+')


def output_format(text):
    fields = {}
    if m := _PRECISION.search(text):
        fields['places'] = int(m[1]) if m[1].isdigit() else {'一':1,**_COUNT}[m[1]]
    elif '整数百分比' in text:
        fields['places'] = 0
    if m := _TAG.search(text):
        fields['tag'] = m[1]
    if _RATE.search(text):
        fields['rate'] = True
    return fields


def missing_format(req, body):
    label = req.get('tag')
    if label and not re.search(r'(?<![A-Za-z0-9_-])'+re.escape(label)+r'(?![A-Za-z0-9_-])',body):
        return '缺少指定代号 ' + label
    if 'places' in req:
        digits = req['places']
        fraction = rf'\.\d{{{digits}}}' if digits else ''
        if not re.search(r'(?<![\d.])\d+' + fraction + r'\s*[%％]',body):
            return f'缺少指定精度的百分比（{digits} 位小数）'
    if req.get('rate') and req['inputs'] and not _RESULT.search(body):
        return '缺少比例核算结果'
    return None


def values(text):
    return set(_NUMBER.findall(_TAG.sub('', _PRECISION.sub('', text))))


def scope(text):
    """Short named scope between an instruction and the document noun."""
    part = re.split(r'提交|交付|出具|提供|编写|生成|撰写|整理|核对|分析|[，。、：]', text)[-1]
    part = _DOCUMENT.split(part, maxsplit=1)[0]
    return re.sub(r'(?:单独|独立|书面|新版|一份|的|复核|核查|核算|分析|仅)', '', part).strip()


def written_request(text):
    # A separate oral deliverable cannot waive a written one.
    return any(_DOCUMENT.search(part) and not _ORAL.search(part)
               for part in re.split(r'[，。；\n]', text))


def subjects(text):
    """Recognise an explicit enumeration, leaving implicit scope unresolved."""
    for part in re.split(r'[，。；：\n]', text):
        if not _DOCUMENT.search(part):
            continue
        joint = re.search(r'(?:合并|统一|汇总为一|合在)', part)
        if joint and re.search(r'、|和|与|以及|及', part[:joint.start()]):
            part = part[:joint.start()]
        elif not (_EACH.search(part) or _NUM_DOCS.search(part) or part.count('报告') > 1):
            continue
        phrase = re.split(r'(?<!^)分别(?:交付|提交|出具|写|做|给)|各(?:自)?(?:交付|交|提交|出具|写|做|给)?(?:一份|的)|[二两三四五六七八2-8]份', part)[0]
        phrase = re.sub(r'^(?:请|把|为|给|分别|提交|交付|出具|提供|编写|撰写)+', '', phrase)
        labels = [scope(x) for x in re.split('、|和|与|以及|及', phrase)]
        if len(labels) >= 2 and all(1 <= len(x) <= 20 for x in labels):
            return labels
    return []


def manifest(request, goal):
    text = request or goal
    required = written_request(text)
    labels = subjects(text) if required else []
    number = _NUM_DOCS.search(text)
    merged = required and bool(_MERGED.search(re.sub(r'(?:禁止|不能|不要|不得|不许)合并', '', text)) or
                               (_SINGLE.search(text) and not labels and not number and not _EACH.search(text)))
    count = int(required)
    if required and not merged:
        if number:
            count = int(number[1]) if number[1].isdigit() else _COUNT[number[1]]
        count = max(count, len(labels))
    return dict(revision=1, documents=count, merged=merged, subjects=labels, **output_format(text),
                inputs=sorted(values(text)) if required else [], retired=[], obsolete=[])


def _amend_scope(req, original, text):
    from pivot_ledger.withdrawal import affirmative
    match = affirmative(text)
    if not match:
        return
    target = re.sub(r'(?:的)?(?:分析|任务|报告|作业|要求|复核|核查|结果)$', '', match['target'])
    parts = re.split(r'[，。；、\n]|和|与|以及|及', original)
    removed = [part for part in parts if target and target in part]
    remaining = [part for part in parts if part not in removed]
    if len(removed) != 1 or not match['keep'] or not any(
            s in match['keep'] and any(s in part for part in remaining)
            for s in re.findall(r'[\u3400-\u9fff]{2}', match['keep'])):
        return
    obsolete = values(removed[0]) - values(' '.join(remaining))
    req['inputs'] = sorted(set(req['inputs']) - obsolete)
    req['obsolete'] = sorted(set(req['obsolete']) | obsolete)
    if target not in req['subjects'] and target not in req['retired']:
        req['retired'] = [*req['retired'],target]


def revise_manifest(task, instructions, retired):
    spec = task.dispatch_spec
    req = spec.get('requirements') or manifest('', spec['goal'])
    if not instructions:
        return
    text = '\n'.join(m.text for m in instructions)
    # Read-only questions do not create a new execution requirement.
    if not retired and re.fullmatch(r'(?:请)?(?:查看|查询|回顾)?(?:目前|现在)?(?:进度|状态|结果)(?:如何|怎样|怎么样|是什么)?[?？]?', text):
        return
    req = {**req, 'revision':req['revision'] + 1, 'amendment':instructions[-1].id}
    if written_request(text):
        req['documents'] = max(1, req['documents'])
    _amend_scope(req, spec.get('request') or spec['goal'], text)
    req['inputs'] = sorted(set(req['inputs']) | values(text))
    if _MERGED.search(text) and not re.search(r'不要|不得|禁止|不能', text):
        req.update(merged=True, documents=1)
    req.update(output_format(text))
    amended = manifest(text, '')
    if amended['documents'] > 1:
        req.update(merged=False, documents=amended['documents'], subjects=amended['subjects'])
    req['reuse'] = [row['job_id'] for row in task.working_state.get('commitments', [])
                    if row.get('done') and row.get('job_id') and
                    any(label in row['text'] and label not in text for label in req['subjects']) and
                    any(label in text for label in req['subjects'])]
    retire(req, retired)
    task.dispatch_spec = {**spec, 'requirements':req, 'amendment_text':text[:4000]}


def retire(req, retired):
    labels = [scope(c['text']) for c in retired if c.get('evidence') != 'receipt']
    removed = [s for s in req['subjects'] if any(s and s in label for label in labels)]
    req['subjects'] = [s for s in req['subjects'] if s not in removed]
    req['retired'] = [*req['retired'], *removed]
    req['documents'] = max(len(req['subjects']), req['documents'] - len(removed))


def read_report(db, ref):
    verify = db.info.get('verify_blob')
    data = verify and verify(ref['sha256'])
    if not isinstance(data, bytes) or ref.get('kind') != 'report':
        return ''
    try:
        body = data.decode('utf-8-sig').strip()
    except UnicodeError:
        return ''
    if len(body) < 4 or problem(body, {}):
        return ''
    return body


def coverage(db, task, jobs):
    from pivot_ledger.delivery import reports
    spec = task.dispatch_spec
    req = spec.get('requirements') or manifest('', spec['goal'])
    if not req['documents']:
        return []
    docs = {a['sha256']:body for j in jobs.values() for a in reports(db, j)
            if (body := read_report(db, a))}
    missing = check_documents(req, docs)
    if not any(j.envelope.get('revision', 1) == req['revision'] for j in jobs.values()):
        missing.append('缺少本次修订的执行凭据')
    return missing


def check_documents(req, docs):
    # A reference to an absent subject is not evidence for it.
    def covers(label, body):
        sections = re.split(r'[。；\n]', body)
        for i, section in enumerate(sections):
            if label not in section or re.search(
                r'未(?:提供|核查|包含|覆盖)|不(?:含|包括|涉及)|缺少|缺失|待补|未做|取消|撤销|剔除', section
            ):
                continue
            if not problem(section, {}):
                return True
            # A section title needs evidence before the next named scope.
            for line in sections[i+1:]:
                if any(other != label and other in line for other in req['subjects']):
                    break
                if not problem(line, {}):
                    return True
        return False

    missing = []
    if len(docs) < req['documents']:
        missing.append(f"需 {req['documents']} 份有效报告，已核实 {len(docs)} 份")
    used = set()
    for label in req['subjects']:
        digest = next((d for d, body in docs.items() if covers(label, body) and
                       (req['merged'] or d not in used)), None)
        if digest:
            used.add(digest)
        else:
            missing.append(label)
    if req['merged'] and req['subjects']:
        docs = {d:body for d,body in docs.items() if all(covers(s,body) for s in req['subjects'])}
        if not docs:
            missing.append('缺少同一份覆盖各范围的报告')
    if req['merged']:
        docs = {k:b for k,b in docs.items() if not missing_format(req,b)}
    if issue := missing_format(req, '\n'.join(docs.values())):
        missing.append(issue)
    if req['inputs']:
        sets = [values(body) for body in docs.values()] if req['merged'] else [values('\n'.join(docs.values()))]
        absent = min((set(req['inputs']) - v for v in sets), key=len, default=set(req['inputs']))
        if absent:
            missing.append('原始数据未覆盖 ' + '、'.join(sorted(absent)[:16]))
    for label in req['retired']:
        if any(covers(label, body) for body in docs.values()):
            missing.append('需剔除已撤销范围 ' + label)
    return missing
