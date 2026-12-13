"""Positive evidence for completion. Scope notes and headings prove nothing alone."""
import re
from dataclasses import dataclass

_EMPTY = frozenset("ok okay done complete completed success none null na n/a nothing todo tbd 完成 已完成 成功 无 没有 空 略 无结果".split())
_SCOPE = re.compile(r"无需|无动作|没有需要|未做任何|不做任何|no\s+action|nothing\s+to\s+do|no\s+changes?|not required|不要です", re.I)
_CHECK = re.compile(r"检查|核查|核算|复核|查了|查看|验证|核对|比对|检索|读取|审阅|计算|确认|確認|検証|checked|verified|reviewed|inspected|examined|computed|compared", re.I)
_OUTCOME = re.compile(r"一致|无异常|正常|通过|未见|无误|相符|符合|相同|差异|匹配|结论\W*\w|異常なし|all clear|no issues?|matches|consistent|passed", re.I)
_VALUE = re.compile(r"\d+(?:\.\d+)?|[零一二三四五六七八九十百两]+(?=[份张行项人件个条本页次组台箱册])")
_MEASURE = re.compile(
    r"(?:\d+(?:\.\d+)?|[零一二三四五六七八九十百两]+)\s*(?:[%％]|份|张|行|项|人|件|个|条|本|页|次|组|台|箱|册|元|小时|筐|封|票|字符|株|records?\b|rows?\b|items?\b)"
    r"|\d\s*[/=÷×]\s*\d|(?:共计|合计|总数|总计|余额|差额|结果为|total[: ]+)\s*\d", re.I)
_PENDING = re.compile(r"(?:待|计划|准备|尚待|将要|将|下一步|尚需)(?:进行|开始)?(?:检查|核查|核对|验证|复核|执行)|(?:核查|检查)计划|(?:pending|plan to|will) (?:check|verify)", re.I)
_BASIS = re.compile(
    r"(?:" + _CHECK.pattern + r")(?:了)?(?!通过|一致|无误|正常|完成|结论|结果)[\w./-]+"
    r"|[\w./-]+(?:与|和|对照)[\w./-]+(?:一致|相符|匹配|存在差异)", re.I)
# A scope limitation can deny a side effect without denying the work itself.
# It is never positive evidence. Remove just the bounded predicate and its object
# before looking for contradictory assertions, including later ones in the same line.
_SIDE_EFFECT = re.compile(
    r'(?:未|没有|并未)(?:实际|曾|做过|进行|执行)*(?:任何)?(?:对外|外部|本地|磁盘|文件|代码|数据)?'
    r'(?:写入|写操作|修改|变更|更改|创建|删除|发布|提交|部署|外部操作)'
    r'|(?:未|没有)(?:执行|进行)(?:任何)?外部操作'
    r'|(?:did not|never) (?:write|modify|publish|deploy|delete)\b', re.I)
# A negative assertion about execution or evidence contradicts even a numerical claim.
_DENIAL = re.compile(r"(?:未|没有|并无|无法|尚未)(?:能|曾|实际|开始|进行|过|做|完成|任何|作出)*"
                     r"(?:核查|核对|检查|验证|复核|核算|查验|执行|证据|依据|开始)"
                     r"|(?:尚未|还没)开始|(?:no|without) (?:any )?(?:evidence|checks?|verification|work)\b"
                     r"|(?:not|never|n't) (?:yet )?(?:been )?(?:check|verif|start|review|perform)|未確認|未実施", re.I)


@dataclass(frozen=True)
class Finding:
    checked: bool
    observations: tuple[str, ...]
    outcome: bool
    scope_note: bool
    measured: bool
    basis: bool

    @classmethod
    def read(cls, text):
        return cls(bool(_CHECK.search(text)), tuple(_VALUE.findall(text)),
                   bool(_OUTCOME.search(text)), bool(_SCOPE.search(text)), bool(_MEASURE.search(text)),
                   bool(_BASIS.search(text.replace(" ", ""))))

    def supported(self):
        return (self.checked and self.basis and self.outcome) or (self.measured and (self.checked or len(set(self.observations)) >= 2))


def problem(summary, detail):
    fields = [summary, *(detail.get("points") or [])]
    text = " ".join(str(x) for x in fields)
    headline = detail.get("headline") or ""
    if not set(re.findall(r"\w+", text.lower())) - _EMPTY:
        return "empty_or_placeholder_conclusion"
    text = _SIDE_EFFECT.sub(" ", text)
    headline = _SIDE_EFFECT.sub(" ", headline)
    finding = Finding.read(text)
    if _DENIAL.search(text + " " + headline) or _PENDING.search(text):
        return "no_action_without_checks_and_reason"
    if finding.supported():
        return None
    if finding.scope_note or _SCOPE.search(headline):
        return "no_action_without_checks_and_reason"
    # Legacy receipts may express an observed count or a concrete change instead
    # of a calculation. Never infer completion just from an arbitrary sentence.
    if finding.measured or detail.get("changed_files") or re.search(
        r"(?:已|have |has )(?:修改|清理|补充|修复|写入|生成|创建|更新|删除|提交|fixed|updated|added)\s*\S{2,}"
        r"|(?:修改|删除|新增)\s+\S+\.\w+", text, re.I):
        return None
    return "empty_or_placeholder_conclusion"
