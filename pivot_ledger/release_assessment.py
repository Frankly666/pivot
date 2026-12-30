import re
import unicodedata
from pivot_ledger.receipts import problem
HOLD_SUMMARY = "验收报告已交付。回滚演练未执行，现有证据不支持放行。"
MISSING_HOLD = "缺少有核对结果并明确回滚未执行、暂不放行的报告"
UNCLEAR_HOLD = "原报告已保留，验收结论待确认。请分别写明通过项、回滚演练状态和放行结论。"
REVISION_HOLD = "本次修订尚不能按已有证据确认，暂不放行。若有新证据，请使用新记录单独发起验收。"
_DECISION = re.compile(r"是否(?:可(?:以)?|能|应|允许)?\s*(?:放行|上线|发布)|(?:放行|上线|发布)(?:判断|决定|结论)")
_COUNT_VALUE = r"(?:[1-9]\d*|[一二三四五六七八九十百两]+)"
_COUNT = rf"{_COUNT_VALUE}\s*项"
_DECLARED_COUNT = re.compile(rf"({_COUNT_VALUE})\s*项")
_UNRUN = r"(?:尚未|仍未|还未|未|没有)\s*(?:运行|执行|进行|验证)"
_GAP = re.compile(rf"(?:{_COUNT}\s*)?回滚演练\s*(?:有\s*)?(?:{_COUNT}\s*)?{_UNRUN}|{_UNRUN}\s*:?\s*{_COUNT}\s*\(\s*回滚演练\s*\)")
_ZERO_GAP = re.compile(rf"(?:0+|零)\s*项\s*回滚演练|回滚演练\s*(?:有\s*)?(?:0+|零)\s*项\s*{_UNRUN}")
_ROLLBACK_PASSED = re.compile(rf"回滚演练\s*(?:{_COUNT}\s*)?(?:已(?:运行|执行|完成|通过)|(?:均)?通过)")
_HOLD = re.compile(r"暂缓(?:放行|上线|发布)|(?:暂)?不(?:得|应|可|能|予|支持|允许|建议)?\s*(?:放行|上线|发布)")
_GO = re.compile(r"(?:可以?|能|应|已|允许|批准|同意|准予|建议)\s*(?:放行|上线|发布)")
_PASSED = re.compile(rf"(?:(?:核对|编号)?\s*[A-Za-z][A-Za-z0-9_-]*\d[A-Za-z0-9_-]*\s*:\s*)?(?:(?:已)?通过\s*:?\s*{_COUNT}|(?:已有\s*)?{_COUNT}\s*(?:检查)?(?:均|已)?通过)")
_DIRECT_HOLD = re.compile(rf"(?:(?:验收)?(?:决定|结论|建议)\s*:?\s*|因此\s*)?(?:{_HOLD.pattern})")
_QUOTED = re.compile(r'(?m)^[ \t]*>[^\n]*|"[^"]*(?:"|\Z)|“[^”]*(?:”|\Z)|‘[^’]*(?:’|\Z)|「[^」]*(?:」|\Z)|『[^』]*(?:』|\Z)')
_FENCED = re.compile(r"(?m)^[ \t]*(?:(?P<ticks>`{3,})[^\n]*\n[\s\S]*?(?:^[ \t]*(?P=ticks)`*[ \t]*$|\Z)|(?P<tildes>~{3,})[^\n]*\n[\s\S]*?(?:^[ \t]*(?P=tildes)~*[ \t]*$|\Z))")
_AWAITING_DECISION = re.compile(r"(?:验收|放行)(?:决定|结论)\s*:?\s*待确认|(?:^|(?<=[.;。,\n]))\s*(?:决定|结论)\s*:?\s*待确认(?=\s*(?:[.;。,\n]|$))")
_DECLARATIONS = (_PASSED, _GAP, _DIRECT_HOLD)
_plain = lambda text: unicodedata.normalize("NFKC", text).replace("**", "").replace("__", "")
_has_gap = lambda text: _GAP.search(text) and not (_ZERO_GAP.search(text) or _ROLLBACK_PASSED.search(text))
def rollback_review_revision(task) -> int | None:
    spec = task.dispatch_spec or {}
    request, revision = spec.get("request") or "", (spec.get("requirements") or {}).get("revision")
    if task.access != "readonly" or type(revision) is not int or revision < 1: return None
    text = _plain(request)
    if not (_DECISION.search(text) and _has_gap(text)): return None
    from pivot_ledger.requirements import manifest
    original = manifest(request, "")
    return revision if original["documents"] == 1 and not original["subjects"] else None
pending_rollback_review = lambda task: rollback_review_revision(task) is not None
_unquoted = lambda body: _QUOTED.sub("[引用]", _FENCED.sub("[引用]", _plain(body)))
_conflicts = lambda text: bool(_ZERO_GAP.search(text) or _ROLLBACK_PASSED.search(text) or _GO.search(_HOLD.sub("", text)))
conflicting_review = lambda body: _conflicts(_unquoted(body))
def _declares_review(text):
    found = {}
    for sentence in re.split(r"[;。!\n]", text):
        clauses = [re.sub(r"^[-*]\s+", "", phrase.strip()) for phrase in sentence.split(",")]
        matches = [next((pattern for pattern in _DECLARATIONS if pattern.fullmatch(clause)), None) for clause in clauses]
        if None in matches: continue
        for pattern, clause in zip(matches, clauses): found.setdefault(pattern, set()).update(_count_value(n) for n in _DECLARED_COUNT.findall(clause))
    return found
_count_value = lambda token: str(int(value)) if (value := unicodedata.numeric(token, None) if len(token) == 1 else None) is not None else token
def review_quantity_problem(request, body):
    expected, reported = _declares_review(_unquoted(request)), _declares_review(_unquoted(body))
    unclear = False
    for field, label in ((_PASSED, "通过项"), (_GAP, "回滚演练未执行项")):
        want, got = expected.get(field, set()), reported.get(field, set())
        numbers = {count for count in got if count.isdecimal()}
        if len(numbers) > 1: return label + "数量前后矛盾"
        if len(want) != 1 or len(got) != 1: unclear |= bool(want) or len(got) > 1
        elif want != got:
            if all(count.isdecimal() for count in want | got): return label + "数量与原始记录不符"
            unclear = True
    return UNCLEAR_HOLD if unclear else ""
_without_report_context = lambda text: _AWAITING_DECISION.sub("", _GAP.sub("", text))
_review_facts = lambda body: {} if (_conflicts(text := _unquoted(body)) or problem(_without_report_context(text), {})) else _declares_review(text)
reports_observed_gap = lambda body: {_PASSED, _GAP}.issubset(_review_facts(body))
reported_hold = lambda body: len(_review_facts(body)) == len(_DECLARATIONS)
def receipt_without_observed_gap(summary, detail):
    fields = [summary, detail.get("headline") or "", *(detail.get("points") or [])]
    if any(conflicting_review(text) for text in fields): return "no_action_without_checks_and_reason"
    clean = [_without_report_context(_plain(text)) for text in fields]
    return problem(clean[0], {**detail, "headline": clean[1], "points": clean[2:]})
