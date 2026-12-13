"""Fail closed when the user's complete instruction cannot name a unique target."""
import re

# Small affirmative grammar. Narrative, conditional and conflicting instructions
# stay pending for a new user decision, even if the model quotes a valid substring.
_DIRECT = re.compile(
    r'(?:撤回上一条|目标变了|改口)?[，,。\s]*(?:请|请帮我)?(?:取消|撤销|撤回|停止|cancel |withdraw )'
    r'(?P<target>[\w .-]{1,72}?)(?:[，,。；;]\s*(?:(?:最终)?只(?:保留|要)|保留|改为)(?P<keep>[^，,。？！?]+))?'
    r'(?:[，,。]\s*标题注明[\w -]+)?[。.!！]?', re.I)
_ALIASES = {'east':'东', 'west':'西', 'north':'北', 'south':'南'}


def _names(target, objects, context=""):
    matches = set()
    name = re.sub(r'(?:的)?(?:分析|任务|报告|作业|要求|复核|核查|结果)$', '', target).strip().lower()
    if not name:
        return matches
    for key, (step, description) in objects.items():
        if name == key or name == step or (len(name) >= 2 and name in description.lower()):
            matches.add(key)
        elif step in _ALIASES and len(name) == 2 and name.startswith(_ALIASES[step]):
            # Only resolve a translated step when the original objective also
            # establishes the noun, including contracted pairs (e.g. 南北两站).
            pair = r'[东西南北]{2}两' + re.escape(name[1])
            if description.endswith(step) and (name in context or any(
                    name[0] in m[:2] for m in re.findall(pair, context))):
                matches.add(key)
    return matches


def affirmative(text):
    match = _DIRECT.fullmatch(text.strip())
    if not match or not match['target'].strip():
        return None
    if re.search(r'不|没|别|否|暂缓|据说|或|还是|但|都要|以后|如果|可能|吗|的话|\b(?:not|or|if)\b', text, re.I):
        return None
    return match


def authorized(text, quote, jobs, cancel, promises, retire, context=""):
    match = affirmative(text)
    if not match or not quote or quote not in text:
        return False
    target = match['target'].strip()
    for selected, items in ((cancel, jobs), (retire, promises)):
        if not selected:
            continue
        if ((target == '所有作业' and items is promises)
                or (target == '全部未完成承诺' and items is jobs)):
            return False
        if target in ('旧范围', '全部', '所有作业', '全部未完成承诺'):
            if selected != set(items):
                return False
        elif len(selected) != 1 or _names(target, items, context) != selected:
            return False
        if match['keep'] and selected & _names(match['keep'], items, context):
            return False
    return True
