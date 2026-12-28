import re
from pivot_ledger.receipts import problem
from pivot_ledger.release_assessment import ( MISSING_HOLD, UNCLEAR_HOLD, conflicting_review, pending_rollback_review,
    reported_hold, reports_observed_gap, review_quantity_problem, )
from pivot_ledger.types import fold_clip
_DOCUMENT = re.compile('报告|简报|周报|月报|报表|文档|书面|文件|report\\b|document\\b', re.I)
_ORAL = re.compile('仅口头|无需(?:提交|交付|生成)?(?:文件|报告)|no (?:file|report) required', re.I)
_MERGED = re.compile('(?:合并|统一|综合|同一份|合在|汇总为一|combined|single report)', re.I)
_EACH = re.compile('各(?:自)?(?:交付|交|提交|出具|写|做|给)?(?:一份|的)|分别(?:交付|提交|出具|写|做|给)')
_SINGLE = re.compile('一份[^。；，\\n]{0,28}?(?:报告|简报|周报|月报|报表|文档|文件)')
_NUM_DOCS = re.compile('([二两三四五六七八2-8])份(?:可回查|不同|独立|单独|书面)*(?:报告|简报|文档|文件)')
_COUNT = {'两': 2, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8}
_PRECISION = re.compile('(?:百分比|百分数|百分率)[^，。；\\n]{0,10}?保留([一二两三四五六七八1-8])位小数')
_TAG = re.compile('(?:代号|编号|标识码)(?:为|是)?[：:\\s]*([A-Za-z][A-Za-z0-9_-]*\\d[A-Za-z0-9_-]*)')
_NUMBER = re.compile('(?<![\\w.])\\d+(?:\\.\\d+)?(?![\\w.])', re.ASCII)
_RATE = re.compile('(?:率|比例|百分比|percentage\\b|rate\\b)', re.I)
_RESULT = re.compile('\\d(?:\\.\\d+)?\\s*[%％]|\\b0\\.\\d+|(?:率|比例)\\s*(?:为|是|[:：=])\\s*\\d+/\\d+')
_SCALAR_REPORT = re.compile( '(?:[-*][ \\t]+)?原始(?:输入|数据)[：:][ \\t]*' '(?P<label>[^\\W\\d_][\\w -]{0,39}?)[ \\t]*(?:[=＝]|为|是)[ \\t]*'
    '(?P<value>-?[0-9]+(?:\\.[0-9]+)?)[。.]?[ \\t]*\\r?\\n' '[ \\t]*(?:[-*][ \\t]+)?(?:一句)?(?:上游)?结论[：:][ \\t]*'
    '(?P=label)[ \\t]*(?:[=＝]|为|是)[ \\t]*(?P=value)[。.]?' )
def output_format(text):
    m = _PRECISION.search(text)
    fields = ({'places': int(m[1]) if m[1].isdigit() else {'一': 1, **_COUNT}[m[1]]} if m else {'places': 0} if '整数百分比' in text else {})
    if tag := _TAG.search(text):
        fields['tag'] = tag[1]
    if _RATE.search(text):
        fields['rate'] = True
    return fields
def missing_format(req, body):
    label = req.get('tag')
    if label and not re.search('(?<![A-Za-z0-9_-])' + re.escape(label) + '(?![A-Za-z0-9_-])', body):
        return '缺少指定代号 ' + label
    if 'places' in req:
        digits = req['places']
        fraction = f'\\.\\d{{{digits}}}' if digits else ''
        if not re.search('(?<![\\d.])\\d+' + fraction + '\\s*[%％]', body):
            return f'缺少指定精度的百分比（{digits} 位小数）'
    return '缺少比例核算结果' if req.get('rate') and req['inputs'] and not _RESULT.search(body) else None
def values(text):
    return set(_NUMBER.findall(_TAG.sub('', _PRECISION.sub('', text))))
def scope(text):
    part = _DOCUMENT.split(re.split('提交|交付|出具|提供|编写|生成|撰写|整理|核对|分析|[，。、：]', text)[-1], maxsplit=1)[0]
    return re.sub('(?:单独|独立|书面|新版|一份|的|复核|核查|核算|分析|仅)', '', part).strip()
def written_request(text):
    return any(_DOCUMENT.search(part) and not _ORAL.search(part) for part in re.split('[，。；\\n]', text))
def subjects(text):
    for part in re.split('[，。；：\\n]', text):
        if not _DOCUMENT.search(part):
            continue
        joint = re.search('(?:合并|统一|汇总为一|合在)', part)
        if joint and re.search('、|和|与|以及|及', part[:joint.start()]):
            part = part[:joint.start()]
        elif not (_EACH.search(part) or _NUM_DOCS.search(part) or part.count('报告') > 1):
            continue
        phrase = re.split('(?<!^)分别(?:交付|提交|出具|写|做|给)|各(?:自)?(?:交付|交|提交|出具|写|做|给)?(?:一份|的)|[二两三四五六七八2-8]份', part)[0]
        phrase = re.sub('^(?:请|把|为|给|分别|提交|交付|出具|提供|编写|撰写)+', '', phrase)
        labels = [scope(x) for x in re.split('、|和|与|以及|及', phrase)]
        if len(labels) >= 2 and all(1 <= len(x) <= 20 for x in labels):
            return labels
    return []
def manifest(request, goal):
    text = request or goal
    required, labels, number = written_request(text), [], _NUM_DOCS.search(text)
    if required:
        labels = subjects(text)
    merged = required and bool( _MERGED.search(re.sub('(?:禁止|不能|不要|不得|不许)合并', '', text))
        or (_SINGLE.search(text) and not labels and not number and not _EACH.search(text)) )
    count = int(required)
    if required and not merged:
        count = max(count, len(labels))
        if number:
            count = max(count, int(number[1]) if number[1].isdigit() else _COUNT[number[1]])
    return dict( revision=1, documents=count, merged=merged, subjects=labels, **output_format(text), inputs=sorted(values(text)) if required else [],
        retired=[], obsolete=[], )
def _amend_scope(req, original, text):
    from pivot_ledger.withdrawal import affirmative
    match = affirmative(text)
    if not match:
        return
    target = re.sub('(?:的)?(?:分析|任务|报告|作业|要求|复核|核查|结果)$', '', match['target'])
    parts = re.split('[，。；、\\n]|和|与|以及|及', original)
    removed, remaining = [p for p in parts if target and target in p], [p for p in parts if not (target and target in p)]
    keep = match['keep']
    if len(removed) != 1 or not keep or not any(s in keep and any(s in p for p in remaining) for s in re.findall('[\\u3400-\\u9fff]{2}', keep)):
        return
    obsolete = values(removed[0]) - values(' '.join(remaining))
    req['inputs'] = sorted(set(req['inputs']) - obsolete)
    req['obsolete'] = sorted(set(req['obsolete']) | obsolete)
    if target not in req['subjects'] and target not in req['retired']:
        req['retired'].append(target)
def revise_manifest(task, instructions, retired):
    spec = task.dispatch_spec
    req = spec.get('requirements') or manifest('', spec['goal'])
    if not instructions:
        return
    text = '\n'.join(m.text for m in instructions)
    if not retired and re.fullmatch('(?:请)?(?:查看|查询|回顾)?(?:目前|现在)?(?:进度|状态|结果)(?:如何|怎样|怎么样|是什么)?[?？]?', text):
        return
    req = {**req, 'revision': req['revision'] + 1, 'amendment': instructions[-1].id}
    if written_request(text):
        req['documents'] = max(1, req['documents'])
    _amend_scope(req, spec.get('request') or spec['goal'], text)
    req['inputs'] = sorted(set(req['inputs']) | values(text))
    if _MERGED.search(text) and not re.search('不要|不得|禁止|不能', text):
        req.update(merged=True, documents=1)
    req.update(output_format(text))
    amended = manifest(text, '')
    if amended['documents'] > 1:
        req.update(merged=False, documents=amended['documents'], subjects=amended['subjects'])
    req['reuse'] = [ r['job_id'] for r in task.working_state.get('commitments', []) if r.get('done') and r.get('job_id')
        and any(label in r['text'] and label not in text for label in req['subjects']) and any(label in text for label in req['subjects']) ]
    retire(req, retired)
    task.dispatch_spec = {**spec, 'requirements': req, 'amendment_text': text[:4000]}
def retire(req, retired):
    labels = [scope(c['text']) for c in retired if c.get('evidence') != 'receipt']
    removed = [s for s in req['subjects'] if any(s and s in label for label in labels)]
    req['subjects'] = [s for s in req['subjects'] if s not in removed]
    req['retired'].extend(removed)
    req['documents'] = max(len(req['subjects']), req['documents'] - len(removed))
def job_report(db, task, job, ref, *, hold_review=False, require_full=False, proof=None):
    from pivot_ledger.source_reports import expected
    proof = not hold_review and (proof or expected(db, task, job))
    if proof and (len(job.artifact_refs) != 1 or ref != job.artifact_refs[0]):
        return ''
    return read_report(db, ref, hold_review=hold_review, require_full=require_full, source=(proof, job.brief_result, {}) if proof else None)
def read_report(db, ref, *, hold_review=False, require_full=False, allow_scalar=True, scalar_summary=None, source=None):
    verify = db.info.get('verify_blob')
    data = verify and verify(ref['sha256'])
    if not isinstance(data, bytes) or ref.get('kind') != 'report' or (hold_review or require_full) and len(data) >= 65536:
        return ''
    try:
        decoded = data.decode('utf-8-sig')
    except UnicodeError:
        return ''
    body, full = decoded.strip(), len(data) < 65536
    if len(body) < 4:
        return ''
    if source and not hold_review:
        from pivot_ledger.source_reports import consistent
        if not full or not consistent(body, *source):
            return ''
        return decoded if require_full else body
    issue = problem(body, {})
    scalar = allow_scalar and not hold_review and full and issue == 'empty_or_placeholder_conclusion' and bool(_SCALAR_REPORT.fullmatch(body))
    if issue and not (scalar and (scalar_summary is None or fold_clip(body, len(body)) == scalar_summary)) and not (hold_review and reports_observed_gap(body)):
        return ''
    return decoded if require_full else body
def coverage(db, task, jobs, *, hold_review=None):
    from pivot_ledger.delivery import reports
    spec, req = task.dispatch_spec, None
    req = spec.get('requirements') or manifest('', spec['goal'])
    hold_review = pending_rollback_review(task) if hold_review is None else hold_review
    if not req['documents'] and not hold_review:
        return []
    docs = { a['sha256']: body for j in jobs.values() if not hold_review or j.envelope.get('revision') == req['revision'] for a in reports(db, j)
        if (body := job_report(db, task, j, a, hold_review=hold_review)) }
    if hold_review:
        if not docs or any(conflicting_review(b) for b in docs.values()):
            return [MISSING_HOLD]
        checked = {}
        for sha, body in docs.items():
            if reports_observed_gap(body):
                issue = review_quantity_problem(spec.get('request', ''), body)
                if issue and issue != UNCLEAR_HOLD:
                    return [issue]
                if not issue:
                    checked[sha] = body
        docs = {sha: body for sha, body in checked.items() if reported_hold(body)}
        if not docs:
            return (check_documents(req, checked) if checked else []) or [UNCLEAR_HOLD]
    missing = check_documents(req, docs)
    if not any(j.envelope.get('revision', 1) == req['revision'] for j in jobs.values()):
        missing.append('缺少本次修订的执行凭据')
    return missing
def check_documents(req, docs):
    def covers(label, body):
        sections = re.split('[。；\\n]', body)
        for i, section in enumerate(sections):
            if label not in section or re.search('未(?:提供|核查|包含|覆盖)|不(?:含|包括|涉及)|缺少|缺失|待补|未做|取消|撤销|剔除', section):
                continue
            if not problem(section, {}):
                return True
            if any(other != label and other in line for line in sections[i + 1:] for other in req['subjects']):
                break
            if any(not problem(line, {}) for line in sections[i + 1:]):
                return True
        return False
    missing = [f"需 {req['documents']} 份有效报告，已核实 {len(docs)} 份"] if len(docs) < req['documents'] else []
    used = set()
    for label in req['subjects']:
        digest = next((d for d, body in docs.items() if covers(label, body) and (req['merged'] or d not in used)), None)
        if digest:
            used.add(digest)
        else:
            missing.append(label)
    if req['merged'] and req['subjects']:
        docs = {d: b for d, b in docs.items() if all(covers(s, b) for s in req['subjects'])}
        if not docs:
            missing.append('缺少同一份覆盖各范围的报告')
    if req['merged']:
        docs = {k: b for k, b in docs.items() if not missing_format(req, b)}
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
