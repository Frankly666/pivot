import hashlib
import re
from pathlib import Path
from typing import Any


def describe_template(job: dict[str, Any]) -> str:
    tpl = job.get('template')
    if not isinstance(tpl, dict) or not tpl.get('instructions'):
        return ''
    instructions = tpl['instructions']
    if not isinstance(instructions, str) or hashlib.sha256(instructions.encode('utf-8')).hexdigest() != tpl.get('sha256'):
        raise ValueError('template digest changed')
    return f"\n\n本作业套用角色模板「{tpl['name']}」（{tpl['slug']}），请在目标与权限范围内遵循：\n{instructions}"


def compose_goal_context(job: dict[str, Any], config_dir: Path | None) -> str:
    return describe_template(job) + (describe(config_dir, job.get('equipment', [])) if config_dir else '')


def describe(config_dir, equipment):
    notes = []
    remaining = 1800
    for ref in equipment:
        slug = ref.get('slug','')
        if ref.get('kind')!='skill' or not re.fullmatch('[a-z][a-z0-9-]{1,39}',slug):
            continue
        path = config_dir/'skills'/slug/'SKILL.md'
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=ref['sha256']:
            raise ValueError('skill digest changed')
        content = raw.decode('utf-8')
        if len(content)<=min(600,remaining) and ref.get('source')!='auto':
            remaining -= len(content)
            notes.append(f'{slug} 的完整已校验说明如下，直接遵循即可，不要另行查找、安装、运行同名工具或搜索文件：{content}')
        else:
            notes.append(f'{slug} 的说明文件：{path}')
    if not notes:
        return ''
    return '\n\n本作业已装配以下技能，仅在目标与权限范围内使用：\n'+'\n'.join(notes)
