import re
from dataclasses import dataclass
_EMPTY = frozenset('ok okay done complete completed success none null na n/a nothing todo tbd 完成 已完成 成功 无 没有 空 略 无结果'.split())
_EXECUTOR_TELEMETRY = re.compile('^[ \\t]*(?:权限拒绝[ \\t]+\\d+[ \\t]*次|用量[ \\t]+in=\\S+[ \\t]+out=\\S+[ \\t]+cache_read=[^\\r\\n]+)[ \\t\\r]*$', re.M)
_SCOPE = re.compile('无需|无动作|没有需要|未做任何|不做任何|no\\s+action|nothing\\s+to\\s+do|no\\s+changes?|no need to|not required|不要です', re.I)
_ZH_CHECK = '(?:检查|核查|核算|复核|核实|查验|查看|验证|核对|比对|对比|对照|检索|读取|审阅|计算|确认)'
_JA_CHECK = '(?:確認|検証|照合)'
_EN_CHECK = '(?:check|verify|review|inspect|examine|compute|compare|calculate)'
_EN_DONE = '(?:checked|verified|reviewed|inspected|examined|computed|compared|calculated)'
_EN_ONGOING = '(?:checking|verifying|reviewing|inspecting|examining|computing|comparing|calculating)'
_CHECK = re.compile(f'{_ZH_CHECK}|查了|{_JA_CHECK}|{_EN_DONE}', re.I)
_OUTCOME = re.compile('一致|无异常|正常|通过|未见|无误|相符|符合|相同|差异|匹配|结论\\W*\\w|異常なし|all clear|no issues?|no discrepancies|matches|consistent|passed', re.I)
_VALUE = re.compile('\\d+(?:\\.\\d+)?|[零一二三四五六七八九十百两]+(?=[份张行项人件个条本页次组台箱册])')
_QUANTITY = '(?:\\d+(?:\\.\\d+)?|[零一二三四五六七八九十百两]+)\\s*(?:[%％]|份|张|行|项|人|件|个|条|本|页|次|组|台|箱|册|元|小时|筐|封|票|字符|株|records?\\b|rows?\\b|items?\\b)'
_MEASURE = re.compile(_QUANTITY + '|\\d\\s*[/=÷×]\\s*\\d|(?:共计|合计|总数|总计|余额|差额|结果为|total[: ]+)\\s*\\d', re.I)
_ZH_WHEN = '(?:明天|明日|后天|下周[一二三四五六日天]?|下个月|稍后|(?:\\d{1,2}[ \\t]*月[ \\t]*)?\\d{1,2}[ \\t]*[日号])(?:上午|下午|晚上)?'
_ZH_CHECK_STEP = f'(?:(?:再次?|重复|重新|额外|进一步|逐一|逐项)[ \\t]*)?(?:(?:进行|开始|完成)[ \\t]*)?{_ZH_CHECK}'
_PENDING = re.compile(f'(?:待|计划|准备|将要|将(?!{_ZH_CHECK}(?:结果|结论))|下一步|尚需)\\s*(?:进行|开始)?(?:{_ZH_CHECK}|执行)|(?:待办(?:事项)?[ \\t]*[:：]|预计|需要|将于|计划|准备)[ \\t]*(?:{_ZH_WHEN}[ \\t]*)?{_ZH_CHECK_STEP}(?!结果|结论)|(?:核查|检查)计划|{_JA_CHECK}(?:する)?予定|\\b(?:pending|plan to|yet to|(?<!no )need to)\\s+(?:{_EN_CHECK}|verification|inspection)\\b|\\bwill\\s+{_EN_CHECK}\\b|\\b(?:will|yet to)\\s+be\\s+{_EN_DONE}\\b|^[ \\t]*(?:(?:[-+*]|\\d+[.)])[ \\t]*)?(?:\\[[ \\t]+\\]|☐)[ \\t]*\\S', re.I | re.M)
_BASIS = re.compile('(?:' + _CHECK.pattern + ')(?:了)?(?!通过|一致|无误|正常|完成|结论|结果)[\\w./-]+|[\\w./-]+(?:与|和|对照)[\\w./-]+(?:一致|相符|匹配|存在差异)', re.I)
_SIDE_EFFECT = re.compile('(?:未|没有|并未)(?:实际|曾|做过|进行|执行)*(?:任何)?(?:对外|外部|本地|磁盘|文件|代码|数据)?(?:写入|写操作|修改|变更|更改|创建|删除|发布|提交|部署|外部操作)|(?:未|没有)(?:执行|进行)(?:任何)?外部操作|(?:未|没有)(?:查看|读取)(?:其他|额外|无关)(?:附件|文件|资料)|无法核实(?:各日|各期|各批次|原始)?名单(?:内部构成|真实性)|(?:did not|never) (?:write|modify|publish|deploy|delete)\\b', re.I)
_QUOTED_STATUS = re.compile('(?:标注为|标记为|写为|写着)[ \\t]*[「『\\"“](?:待(?:验证|核查|核对|核实|检查|复核|确认|处理|办)|未(?:完成|验证|核查|核对|核实|检查|复核|确认))[」』\\"”]')
_WAIVED_CHECK = re.compile(f'(?:无需|无须|不需要|不必|没有需要)[ \\t]*{_ZH_CHECK_STEP}(?:[ \\t]*{_QUANTITY})?')
_EXTERNAL_REVIEW = re.compile('(?:^|(?<=[.,;!?\\n]))[^.,;!?\\n]*\\b(?:(?:customer|client|user) will review|will be reviewed by (?:the )?(?:customer|client|user))\\b[^.,;!?\\n]*', re.I)
_DENIAL = re.compile(f"(?:未|没有|还没|并无|无法)\\s*(?:能|曾|实际|开始|进行|过|做|完成|任何|作出|逐项|逐一)*(?:{_ZH_CHECK}|执行|证据|依据|开始)|(?:未|没有|还没|无法)完成[\\w \\t./-]{{1,40}}的(?:逐项|逐一)?{_ZH_CHECK}|(?:还有|还剩|尚有|尚余|剩余|其余|另有)[ \\t]*(?!0+(?:\\.0+)?(?![.\\d])|零){_QUANTITY}[ \\t]*(?:尚未|还未|未|没有|还没)完成|未(?:{_JA_CHECK}|実施)|{_JA_CHECK}(?:して|されて)(?:いません|いない|おりません)|\\b(?:no|without)\\s+(?:any\\s+)?(?:evidence|checks?|verification|work)\\b|\\bno\\s+(?:records?|rows?|items?)\\s+(?:were|was|have been)\\s+{_EN_DONE}\\b|(?:\\bnot|\\bnever|n['’]t)\\s+(?:yet\\s+)?(?:been\\s+)?(?:{_EN_CHECK}|{_EN_DONE}|{_EN_ONGOING}|start(?:ed|ing)?|perform(?:ed|ing)?|verification)\\b", re.I)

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
        return cls(bool(_CHECK.search(text)), tuple(_VALUE.findall(text)), bool(_OUTCOME.search(text)), bool(_SCOPE.search(text)), bool(_MEASURE.search(text)), bool(_BASIS.search(text.replace(' ', ''))))

    def supported(self):
        return self.checked and self.basis and self.outcome or (self.measured and (self.checked or len(set(self.observations)) >= 2))

def problem(summary, detail):
    fields = [summary, *(detail.get('points') or [])]
    text = _QUOTED_STATUS.sub(' ', _SIDE_EFFECT.sub(' ', '\n'.join((str(x) for x in fields))))
    headline = _QUOTED_STATUS.sub(' ', _SIDE_EFFECT.sub(' ', detail.get('headline') or ''))
    if any((_DENIAL.search(field) for field in (text, headline))):
        return 'no_action_without_checks_and_reason'
    text = _WAIVED_CHECK.sub('无需', _EXTERNAL_REVIEW.sub(' ', text))
    headline = _WAIVED_CHECK.sub('无需', _EXTERNAL_REVIEW.sub(' ', headline))
    if _PENDING.search(text) or _PENDING.search(headline):
        return 'no_action_without_checks_and_reason'
    text = _EXECUTOR_TELEMETRY.sub('', text)
    if not set(re.findall('\\w+', text.lower())) - _EMPTY:
        return 'empty_or_placeholder_conclusion'
    finding = Finding.read(text)
    if finding.supported():
        return None
    if finding.scope_note or _SCOPE.search(headline):
        return 'no_action_without_checks_and_reason'
    if finding.measured or detail.get('changed_files') or re.search('(?:已|have |has )(?:修改|清理|补充|修复|写入|生成|创建|更新|删除|提交|fixed|updated|added)\\s*\\S{2,}|(?:修改|删除|新增)\\s+\\S+\\.\\w+', text, re.I):
        return None
    return 'empty_or_placeholder_conclusion'
