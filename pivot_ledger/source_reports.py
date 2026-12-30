import re
from sqlalchemy import select
from pivot_ledger import schema as S
from pivot_ledger.types import fold_clip

_LITERAL = re.compile(
    r"(?:请)?(?:派(?:发)?一个只读任务[，,：:]\s*)?(?:只|仅)(?:原样|逐字)?(?:回复|返回|输出|照录)"
    r"(?:以下|如下|这)?(?:内容|原文|(?P<count>[一二三四五六七八九十\d]+)句)?"
    r"(?:[，,]不要(?:标题|列表|引号|代码|链接|、|或)+)?[：:]\s*(?P<text>.+)"
)
_ROW = re.compile(
    r"((?:检查|核查|测试|验收)项\s*[A-Za-z0-9一二三四五六七八九十]+)\s*(?:[:：]\s*)?(已?通过|未执行)"
    r"\s*[,，、；;|]\s*证据\s*(?:[：:]\s*)?"
    r"(无|(?:合成)?(?:日志|记录)\s*[A-Za-z0-9_-]+)(?=[，。、；;,|\s]|$)"
)
_ACTION = re.compile(r"执行|补跑|补验|实测|实际|上线|发布|放行|写入|修改|部署")
_ONLY = re.compile(r"(?:只|仅)(?:据|根据|依据|基于)(?:所给|给定|已有|以下|如下)?材料")
_FRAME = re.compile(
    r"请派(?:发)?[一两二\d]个只读任务|上游|下游|引用|读取|报告|汇报|逐项|各项|状态|证据|给出|写出|"
    r"与|和|及|整体|验收|结论|材料|"
    r"不(?:要求|需要)实际执行检查|[\s，。；：,;:]"
)
_VERDICT = re.compile(r"整体(?:验收)?(?:结论)?(?:为)?未通过(?:报告(?:任务)?(?:完成|交付)不等于所有检查通过)?")
_TELEMETRY = re.compile(
    r"权限拒绝 \d+ 次|用量 in=\d+ out=\d+ cache_read=\d+(?: turns=\d+)?"
    r"(?: cost_usd=[0-9.e+-]+)? model=[\w/.,:-]+"
)


def _rows(text):
    rows = [(re.sub(r"\s", "", k), status.removeprefix("已"), evidence) for k, status, evidence in _ROW.findall(text)]
    good = len({k for k, _, _ in rows}) == len(rows) and {s for _, s, _ in rows} == {"通过", "未执行"}
    return sorted(rows) if good and all((s == "未执行") == (e == "无") for _, s, e in rows) else None


def _context_ok(task, job, spec, env):
    return (getattr(task, "created_by_turn", None) and task.access == "readonly" and task.plugin == "research"
            and task.id == job.task_id and task.iteration == job.iteration == 1 and not task.after_task_id
            and env.get("revision") == spec.get("requirements", {}).get("revision") == 1
            and not (spec.get("review_pending") or spec.get("intent_pending") or spec.get("attachments")
                     or env.get("attachments") or env.get("references")))


def expected(db, task, job):
    spec, turn, env = task.dispatch_spec or {}, getattr(task, "created_by_turn", None), job.envelope or {}
    if not _context_ok(task, job, spec, env):
        return
    request, goal = spec.get("request"), spec.get("goal", "")
    if not (_LITERAL.fullmatch(request or "") or _ROW.search(request or goal)):
        return
    messages = list(db.scalars(select(S.Message).where(
        S.Message.session_id == task.session_id, S.Message.role == "user",
        (S.Message.turn_id == turn) | (S.Message.consumed_by_turn_id == turn)).limit(2)))
    if len(messages) != 1 or messages[0].turn_id != turn or messages[0].task_id:
        return
    original = messages[0].text
    if request and request != original:
        return
    goals = (goal, env.get("goal", ""))
    if match := _LITERAL.fullmatch(original):
        literal = match["text"]
        if count := match["count"]:
            amount = sum(bool(s.strip()) for s in re.split(r"[。！？]+", literal))
            if count not in {str(amount), dict(enumerate("一二三四五六七八九十", 1)).get(amount)}:
                return
        if re.search(r"(?:^|[。；，！？])\s*(?:请|再|另|同时|然后|接着|还需|还要|并请)", literal):
            return
        clean = all(literal in g and not _ACTION.search(g.replace(literal, "")) for g in goals)
        if request and not _ACTION.search(literal) and clean:
            return literal
    rows = _rows(original)
    frame = _FRAME.sub("", _ONLY.sub("", _ROW.sub("", original)))
    if rows and _ONLY.search(original) and re.search(r"报告|汇报", original) and not frame:
        clean = lambda g: _rows(g) == rows and re.search(r"报告|汇报", g) and not _ACTION.search(
            re.sub(r"不(?:要求|需要)实际执行检查", "", _ROW.sub("", g)))
        if all(clean(g) for g in goals):
            return rows


def consistent(text, expected, summary, detail):
    if len(text) > 4000 or detail.get("changed_files") or detail.get("risks"):
        return False
    folded = fold_clip(text, 180)
    if not folded or folded != summary or detail.get("headline", folded[:80]) != folded[:80]:
        return False
    points = detail.get("points") or []
    if any(not isinstance(p, str) or (p not in text.splitlines() and not _TELEMETRY.fullmatch(p)) for p in points):
        return False
    if isinstance(expected, str):
        return text == expected
    verdict = re.sub(r"[\s，。；：,;:|、]", "", _ROW.sub("", text))
    return _rows(text) == expected and bool(_VERDICT.fullmatch(verdict))
