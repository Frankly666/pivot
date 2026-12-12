"""SA-86 P0-fix: trim order, focus events, target summary budget."""
from __future__ import annotations

from pathlib import Path

from pivot_ledger import Projection
from pivot_ledger.views import CLARIFY_LINE_PREFIX, trim_projection
from pivot_app.prompt import MIN_PROJECTION, TAIL_OVERHEAD, build_router_prompt

ROOT = Path(__file__).resolve().parents[1]
CLARIFY = f"{CLARIFY_LINE_PREFIX}请确认目标?"
RECENT = ["user: 倒数第三", "assistant: 回复", "user: 最新一条", CLARIFY]


def _active(pid: int, marker: str, size: int = 1) -> str:
    return f"[tsk_{marker}](queued/research/P{pid}) {marker}{'目标' * 40 * size}"


def _body(active: list[str], done: list[str], focus: list[str], recent: list[str]) -> str:
    """As project() assembles it: 最近对话 and 焦点事件 oldest-first, 已结束任务 newest-first."""
    parts = ["## 活跃任务", *(active or ["(无)"]), "## 最近已结束任务", *(done or ["(无)"])]
    if focus:
        parts += ["## 焦点事件", *focus]
    parts += ["## 最近对话", *recent]
    return "\n".join(parts)


def _kept(text: str, group: list[str]) -> int:
    return sum(1 for line in group if line[:44] in text)


def _lengths(*groups: list[str]) -> int:
    return sum(len(line) + 1 for group in groups for line in group)


OLD = [f"user: 旧对话{i} " + "很长的一句话" * 20 for i in range(6)]
DONE = [f"[tsk_d{i}](done/research/P2) 七天前已结束任务{i} " + "很长" * 40 for i in range(5)]
FOCUS = [f"focus_event(tsk_f{i}): task_done 焦点事件{i} " + "很长" * 40 for i in range(3)]
ACTIVE = ["[tsk_p0](queued/research/P0) P0关键任务 " + "很长" * 80, *[_active(3, f"low{i}") for i in range(4)]]
BODY = _body(ACTIVE, DONE, FOCUS, [*OLD, *RECENT])


def test_eviction_order_old_chat_done_tasks_focus_then_low_priority_active():
    """Over budget, the order is: old chat -> finished tasks -> focus events -> active P3 -> P0.

    Sweeping the budget down one line's worth at a time, each step may only take from the next
    group in that order; the protected tail and the P0 task are the last things to go.
    """
    # The sweep stops where the protected tail plus the P0 line alone would not fit any more
    # (below that the fallback tail-cut applies, which is not the eviction order).
    floor = len(RECENT[0]) + len(RECENT[1]) + len(RECENT[2]) + len(RECENT[3]) + len(ACTIVE[0]) + 20
    seen_states: list[tuple[int, int, int, int]] = []
    for budget in range(len(BODY), floor, -20):
        out, _evicted = trim_projection(BODY, budget)
        assert len(out) <= budget
        state = (6 - _kept(out, OLD), 5 - _kept(out, DONE), 3 - _kept(out, FOCUS), 5 - _kept(out, ACTIVE))
        seen_states.append(state)
    # First group touched is old chat; while old chat is still there nothing else was touched.
    assert seen_states[1][0] > 0 and seen_states[1][1:] == (0, 0, 0)
    # Finished tasks are gone before any focus event or active task is touched.
    full_done_gone = next(st for st in seen_states if st[1] == 5)
    assert full_done_gone[2] == 0 and full_done_gone[3] == 0
    # Focus events are gone before any active task is touched.
    full_focus_gone = next(st for st in seen_states if st[2] == 3)
    assert full_focus_gone[3] == 0
    # The last active task standing is the P0 one, next to the protected tail.
    last = seen_states[-1]
    assert last[:3] == (6, 5, 3), last
    assert "P0关键任务" in out and CLARIFY in out and "user: 最新一条" in out
    for prev, cur in zip(seen_states, seen_states[1:]):
        assert all(c >= p for c, p in zip(cur, prev))



def test_active_tasks_are_evicted_from_lowest_priority_up_and_p0_last():
    p0 = "[tsk_p0](queued/research/P0) 零号任务" + "目标" * 60
    p1 = "[tsk_p1](queued/research/P1) 一号任务" + "目标" * 60
    p3 = "[tsk_p3](queued/research/P3) 三号任务" + "目标" * 60
    body = "\n".join(["## 活跃任务", p0, p1, p3, "## 最近已结束任务", "(无)", "## 最近对话", "user: 最新一条"])
    gone: list[str] = []
    previous = {"零号", "一号", "三号"}
    for budget in range(len(body), 100, -10):
        out, _ = trim_projection(body, budget)
        assert len(out) <= budget and "user: 最新一条" in out
        left = {m for m in ("零号", "一号", "三号") if m in out}
        assert len(left) <= len(previous)  # once evicted, never back
        for marker in previous - left:
            gone.append(marker)
        previous = left
    assert gone == ["三号", "一号", "零号"], gone  # lowest priority first, P0 last



def test_active_p0_survives_where_a_p3_sibling_goes_first():
    """The old trimmer popped index 0 of 活跃任务 first, i.e. the P0 task."""
    p0 = "[tsk_p0](queued/research/P0) 零号任务" + "目标" * 60
    p3 = "[tsk_p3](queued/research/P3) 三号任务" + "目标" * 60
    body = "\n".join(["## 活跃任务", p0, p3, "## 最近已结束任务", "(无)", "## 最近对话", "user: 最新一条"])
    out, _ = trim_projection(body, len(p0) + 120)
    assert "零号任务" in out and "三号任务" not in out


def test_focus_line_never_takes_a_protected_recent_slot():
    """Old-shape text, a focus line at the tail of 最近对话: it is the one evicted, not a real message."""
    focus = "focus_event(tsk_f): task_done 很长的事件摘要" * 6
    body = "\n".join(["## 活跃任务", "(无)", "## 最近已结束任务", "(无)", "## 最近对话", "user: 倒数第三", "assistant: 回复", "user: 最新一条", focus])
    out, evicted = trim_projection(body, 200)
    assert evicted == 1 and focus not in out
    for line in ("user: 倒数第三", "assistant: 回复", "user: 最新一条"):
        assert line in out


def _prompt(budget: int, projection_text: str, **kw) -> str:
    projection = Projection(session_id="user:primary", text=projection_text, active_count=1, done_count=1, message_count=4)
    return build_router_prompt(agent_dir=ROOT / "agent", catalog_lines=[], preferences={}, projection=projection,
                               current_text="现在呢", budget=budget, **kw)[1]


def test_prompt_trims_old_chat_done_tasks_and_focus_before_active_p0():
    """The prompt budgeter (system prompt ~4000 chars) evicts in the same order as the trimmer."""
    active = "[tsk_p0](queued/research/P0) 关键任务 " + "目标" * 60
    done = "[tsk_d](done/research/P2) 已结束任务 " + "结果" * 60
    focus = "focus_event(tsk_f): task_done 焦点 " + "很长" * 90  # long enough to matter at the floor
    old = ["user: 旧对话 " + "很长" * 20] * 4  # not in the protected last 3
    recent = ["user: 倒数第二", "assistant: 回复", "user: 最新一条"]
    text = _body([active], [done], [focus], [*old, *recent])
    system_len = len(build_router_prompt(agent_dir=ROOT / "agent", catalog_lines=[], preferences={},
                                         projection=Projection(session_id="u", text="", active_count=0, done_count=0, message_count=0),
                                         current_text="现在呢", budget=10 ** 6)[0])
    def prompt(avail: int) -> str:
        projection = Projection(session_id="user:primary", text=text, active_count=1, done_count=1, message_count=7)
        return build_router_prompt(agent_dir=ROOT / "agent", catalog_lines=[], preferences={}, projection=projection,
                                   current_text="现在呢", budget=system_len + 64 + len("现在呢") + avail)[1]

    def state(user: str) -> tuple[bool, bool, bool]:
        return ("user: 旧对话" in user, "[tsk_d]" in user, "focus_event(tsk_f)" in user)

    # Step down from a budget that fits everything until even the focus line has gone; each step
    # may only drop the next group of (old chat, finished task, focus event).
    first_dropped: list[str] = []
    names = ("old", "done", "focus")
    for avail in range(len(text), 400, -20):
        user = prompt(avail)
        assert "关键任务" in user, avail  # the active P0 line is never evicted before those three
        for line in (*recent, "## 当前用户消息"):
            assert line in user
        for name, still_there in zip(names, state(user)):
            if not still_there and name not in first_dropped:
                first_dropped.append(name)
    assert first_dropped == ["old", "done", "focus"], first_dropped





def test_target_summary_counts_against_the_projection_budget():
    """## 本回合明确引用任务 is paid for out of the same budget: the projection shrinks to fit it."""
    active = "[tsk_p0](queued/research/P0) 关键任务 " + "目标" * 40
    old = ["user: 旧对话 " + "很长" * 60] * 4
    recent = ["user: 倒数第二", "assistant: 回复", "user: 最新一条"]
    text = _body([active], [], [], [*old, *recent])
    target = "\n\n## 本回合明确引用任务\nID: tsk_x\n状态: done\n目标: " + "很长" * 30 + "\n仅当用户明确要求续作时设置 continue_task=tsk_x；仅询问结果不得重跑。"
    system_len = len(build_router_prompt(agent_dir=ROOT / "agent", catalog_lines=[], preferences={},
                                         projection=Projection(session_id="u", text="", active_count=0, done_count=0, message_count=0),
                                         current_text="现在呢", budget=10 ** 6)[0])
    # A budget that fits the projection with one old chat line to spare.
    avail = len(text) + len(old[0]) - 1
    budget = system_len + 64 + len("现在呢") + avail
    projection = Projection(session_id="user:primary", text=text, active_count=1, done_count=0, message_count=7)
    plain = build_router_prompt(agent_dir=ROOT / "agent", catalog_lines=[], preferences={}, projection=projection,
                                current_text="现在呢", budget=budget)[1]
    with_target = build_router_prompt(agent_dir=ROOT / "agent", catalog_lines=[], preferences={}, projection=projection,
                                       current_text="现在呢", budget=budget, target_summary=target)[1]
    assert plain.count("user: 旧对话") == 4 and "## 本回合明确引用任务" not in plain
    assert "## 本回合明确引用任务" in with_target and "tsk_x" in with_target
    assert with_target.index("## 本回合明确引用任务") < with_target.index("## 当前用户消息")
    # Not riding free: old chat gave way to make room, while the newest context and P0 stay.
    assert with_target.count("user: 旧对话") < 4, with_target.count("user: 旧对话")
    assert "关键任务" in with_target
    for line in (*recent, "## 当前用户消息"):
        assert line in with_target


def test_long_current_message_keeps_newest_three_clarify_and_all_section_headers():
    """D3: a 3900-char current message + 8 rounds of 300-char history.

    The current message squeezes the projection's raw budget well below the 400-char
    MIN_PROJECTION floor, and the protected tail alone is ~925 chars. Neither the
    floor nor a character tail-cut may slice the newest context or the `## ` titles.
    """
    current = "长" * 3900
    history = [f"user: 第{i}轮历史问题 " + "x" * 285 for i in range(8)]  # 300 chars each
    clarify = f"{CLARIFY_LINE_PREFIX}上一轮的澄清问句?"
    text = _body(["[tsk_p0](queued/research/P0) 关键任务 " + "目标" * 60],
                 ["[tsk_d](done/research/P2) 已结束任务 " + "结果" * 60],
                 ["focus_event(tsk_f): task_done 焦点事件 " + "很长" * 40],
                 [*history, clarify])
    projection = Projection(session_id="user:primary", text=text, active_count=1, done_count=1, message_count=9)
    system, user = build_router_prompt(agent_dir=ROOT / "agent", catalog_lines=[], preferences={},
                                       projection=projection, current_text=current, budget=8000)
    proj = user.split("\n\n## 当前用户消息\n", 1)[0]

    # This really is the D3 shape, not a budget parked comfortably above the floor.
    raw_avail = 8000 - len(system) - len(current) - TAIL_OVERHEAD
    assert raw_avail < MIN_PROJECTION
    tail = "\n".join(["## 活跃任务", "## 最近已结束任务", "## 焦点事件", "## 最近对话", *history[-3:], clarify])
    assert len(tail) > MIN_PROJECTION
    assert len(proj) > MIN_PROJECTION  # the projection is allowed to overrun the floor

    for header in ("## 活跃任务", "## 最近已结束任务", "## 最近对话"):
        assert header in proj
    for line in (*history[-3:], clarify):
        assert line in proj
    # No character tail-cut: the first line is a whole section header, every line of
    # the projection is a real assembled line, and the current message is untouched.
    assert proj.split("\n")[0] == "## 活跃任务"
    assert all(not line.startswith("x") or line in history for line in proj.split("\n"))
    assert user.endswith(current)
    assert f"## 当前用户消息\n{current}" in user
    # The ledger trimmer cannot character-tail-cut its way back to a bad projection.
    for floor in (MIN_PROJECTION, 300, 50):
        trimmed, _evicted = trim_projection(text, floor)
        assert trimmed.split("\n")[0] == "## 活跃任务"
        for line in (*history[-3:], clarify):
            assert line in trimmed, floor
