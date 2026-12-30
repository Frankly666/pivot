"""Deterministic Agent orchestration: semantic model tiers, auto-configure, and Orca-style routing."""
from __future__ import annotations

import logging
import re
import shutil
from collections.abc import Callable, Sequence
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import select

from pivot_app import onboarding
from pivot_app.executor_catalog import ALL_EXECUTOR_IDS, ALL_EXECUTOR_SPECS, cli_login_ready, find_cli_binary
from pivot_app.model_catalog import CLOUD_CONTRACT, is_gateway_model_id, selected_model
from pivot_ledger import Ledger, schema as S
from pivot_ledger.placement import executor_available
from pivot_ledger.types import utcnow

AUTO_AGENT_PRIORITY: tuple[str, ...] = (
    "claude-code",
    "codex",
    "gemini",
    "cursor",
    "pi",
    "opencode",
    "goose",
)
ROUTING_NS, ROUTING_KEY = "orchestration", "routing"
_GATEWAY_PREFIXES = ("magpie", "workbuddy")
_SPEC_BY_ID = {spec.id: spec for spec in ALL_EXECUTOR_SPECS}
_DEBUG_RE = re.compile(r"^(echo($|[-_])|auto$)", re.I)
_FLASH_RE = re.compile(r"(flash|fast|haiku|(?:^|[-_/])mini(?:$|[-_0-9])|lite|highspeed|turbo|nano|(?:^|[-_/])air(?:$|[-_0-9]))", re.I)
_ACCESS_LABELS = {"readonly": "只读", "worktree": "工作区改代码", "external": "外部操作"}


def _strip_gateway(raw: str) -> str:
    rest = (raw or "").strip()
    while "/" in rest:
        head, tail = rest.split("/", 1)
        if head.lower() not in _GATEWAY_PREFIXES:
            return tail or rest
        rest = tail
    return rest or (raw or "").strip()


def is_debug_model(raw: str | None) -> bool:
    if not raw or not isinstance(raw, str):
        return True
    return bool(_DEBUG_RE.search(_strip_gateway(raw)))


def is_flash_model(raw: str | None) -> bool:
    if not raw or is_debug_model(raw):
        return False
    return bool(_FLASH_RE.search(_strip_gateway(raw)))


def _version_bonus(part: str) -> int:
    m = re.search(r"(\d+)(?:\.(\d+))?", part)
    if not m:
        return 0
    major = int(m.group(1))
    minor = int(m.group(2)) if m.group(2) else 0
    return min(20, major * 2 + minor)


def smart_model_score(raw: str, executor_id: str = "") -> int:
    if is_debug_model(raw):
        return -1000
    part = _strip_gateway(raw).lower()
    score = 20
    if is_flash_model(raw):
        score -= 40
    for kw, pts in (
        ("opus", 100), ("gpt-5", 95), ("codex", 90), ("o3", 88), ("o4", 88),
        ("pro", 78), ("r1", 75), ("glm-5.4", 72), ("kimi-k3.1", 70), ("hy4std", 62),
        ("sonnet", 68), ("deepseek", 50), ("minimax-m4", 58), ("glm-5.3", 55),
        ("kimi-k3", 52), ("gemini", 56), ("claude", 60),
    ):
        if kw in part:
            score += pts
            break
    if "aicc" in part:
        score += 4
    if executor_id == "claude-code" and "claude" in part:
        score += 50
    elif executor_id == "codex" and ("codex" in part or "gpt" in part):
        score += 50
    elif executor_id == "gemini" and "gemini" in part:
        score += 50
    return score + _version_bonus(part)


def _flash_score(raw: str) -> int:
    if is_debug_model(raw):
        return -1000
    part = _strip_gateway(raw).lower()
    if not is_flash_model(raw):
        return -100
    score = 40
    for kw, pts in (
        ("hy4.1-flash", 90), ("hy4-flash", 80), ("hy4flash", 78),
        ("claude-haiku", 76), ("gemini", 74), ("glm-5.3-flash", 70),
        ("deepseek", 68), ("highspeed", 62), ("mini", 55), ("flash", 60),
    ):
        if kw in part:
            score += pts
            break
    if "ioa" in part or "aicc" in part:
        score += 2
    return score + _version_bonus(part)


def pick_flash_model(models: Sequence[str]) -> str | None:
    usable = [m for m in dict.fromkeys(models) if not is_debug_model(m)]
    if not usable:
        return None
    flashes = [m for m in usable if is_flash_model(m)]
    pool = flashes or usable
    return max(pool, key=_flash_score)


def pick_smart_model(models: Sequence[str], executor_id: str = "") -> str | None:
    usable = [m for m in dict.fromkeys(models) if not is_debug_model(m)]
    if not usable:
        return None
    return max(usable, key=lambda m: smart_model_score(m, executor_id))


def resolve_live_model(
    configured: str | None,
    verified_models: Sequence[str],
    *,
    role: Literal["flash", "smart"],
    executor_id: str = "",
) -> str | None:
    live_set = set(verified_models)
    if live_set:
        if configured and configured in live_set and not is_debug_model(configured):
            return configured
        return pick_flash_model(verified_models) if role == "flash" else pick_smart_model(verified_models, executor_id)
    return is_gateway_model_id(configured)


def online_executor_inventory(ledger: Ledger) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    cutoff = utcnow() - timedelta(seconds=90)
    with ledger.readonly() as db:
        workers = list(
            db.scalars(
                select(S.Worker).where(
                    ~S.Worker.paused,
                    ~S.Worker.revoked,
                    S.Worker.last_seen_at.is_not(None),
                    S.Worker.last_seen_at >= cutoff,
                )
            )
        )
    by_exec: dict[str, dict[str, Any]] = {}
    hosts: list[dict[str, Any]] = []
    for w in workers:
        labels = w.labels or {}
        readonly_only = bool(labels.get("readonly_only"))
        w_execs: list[str] = []
        for cid in ALL_EXECUTOR_IDS:
            val = labels.get(f"executor:{cid}")
            if not executor_available(val):
                continue
            w_execs.append(cid)
            entry = by_exec.setdefault(cid, {"version": str(val), "hosts": [], "supports_worktree": False})
            if w.name not in entry["hosts"]:
                entry["hosts"].append(w.name)
            if not readonly_only:
                entry["supports_worktree"] = True
        hosts.append({"id": w.id, "name": w.name, "readonly_only": readonly_only, "executors": w_execs})
    return by_exec, hosts


def _normalize_priority(raw: Any) -> list[str]:
    ordered: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item in ALL_EXECUTOR_IDS and item not in ordered:
                ordered.append(item)
    for cid in AUTO_AGENT_PRIORITY:
        if cid not in ordered:
            ordered.append(cid)
    return ordered


def read_routing_policy(ledger: Ledger) -> dict[str, Any]:
    with ledger.readonly() as db:
        row = db.get(S.Setting, (ROUTING_NS, ROUTING_KEY))
        raw = row.value if row else {}
    default_exec = raw.get("default_executor")
    if not isinstance(default_exec, str) or default_exec not in ALL_EXECUTOR_IDS:
        default_exec = None
    return {"default_executor": default_exec, "priority": _normalize_priority(raw.get("priority"))}


def save_routing_policy(
    ledger: Ledger,
    *,
    default_executor: str | None,
    priority: list[str] | None = None,
) -> dict[str, Any]:
    if default_executor is not None and default_executor not in ALL_EXECUTOR_IDS:
        raise ValueError(f"未知的执行 Agent：{default_executor}")
    current = read_routing_policy(ledger)
    policy = {
        "default_executor": default_executor,
        "priority": _normalize_priority(priority if priority is not None else current["priority"]),
        "updated_at": utcnow().isoformat(),
    }
    ledger.upsert_setting(ROUTING_NS, ROUTING_KEY, policy)
    return {"default_executor": policy["default_executor"], "priority": policy["priority"]}


def _load_profiles(ledger: Ledger) -> dict[str, dict[str, Any]]:
    with ledger.readonly() as db:
        return {
            r.key: dict(r.value or {})
            for r in db.scalars(select(S.Setting).where(S.Setting.namespace == "executor"))
        }


def resolve_dispatch_executor(
    ledger: Ledger | None,
    *,
    requested_executor: str | None,
    decision_executor: str | None,
    plugin_executor: str,
    access: str,
    catalog: Any = None,
) -> tuple[str, str | None, str | None]:
    if ledger is None:
        return requested_executor or decision_executor or plugin_executor, None, None
    profiles = _load_profiles(ledger)
    online_map, online_hosts = online_executor_inventory(ledger)
    routing = read_routing_policy(ledger)
    default_prof = onboarding.default_profile()

    def prof_for(cid: str) -> dict[str, Any]:
        return profiles.get(cid) or default_prof

    def eligible(cid: str | None) -> bool:
        if not cid or cid not in ALL_EXECUTOR_IDS:
            return False
        prof = prof_for(cid)
        if not prof.get("enabled", True) or access not in prof.get("allowed_access", ["readonly"]):
            return False
        if not online_hosts:
            return True
        info = online_map.get(cid)
        return bool(info and (access == "readonly" or info.get("supports_worktree")))

    chosen: str | None = None
    if requested_executor:
        if requested_executor not in ALL_EXECUTOR_IDS:
            raise ValueError(f"未知的执行 Agent：{requested_executor}")
        label = _SPEC_BY_ID[requested_executor].label
        prof = prof_for(requested_executor)
        if not prof.get("enabled", True):
            raise ValueError(f"所指派的 Agent「{label}」当前已停用，请在设置中启用后重试。")
        if online_hosts and requested_executor not in online_map:
            raise ValueError(f"所指派的 Agent「{label}」当前没有在线执行机，请先在执行机安装或启动后再试。")
        if access not in prof.get("allowed_access", ["readonly"]):
            raise ValueError(f"所指派的 Agent「{label}」未开启「{_ACCESS_LABELS.get(access, access)}」权限，请在设置中开启或一键自动配齐后重试。")
        chosen = requested_executor
    elif eligible(decision_executor):
        chosen = decision_executor
    elif eligible(routing.get("default_executor")):
        chosen = routing["default_executor"]
    elif online_hosts:
        chosen = next((cid for cid in routing["priority"] if eligible(cid)), None)
    chosen = chosen or plugin_executor

    prof = profiles.get(chosen)
    if prof is None:
        return chosen, None, None
    cur_cat = getattr(catalog, "current", None)
    verified = [m.id for m in cur_cat.models] if cur_cat is not None and getattr(cur_cat, "state", None) == "verified" else []
    model = resolve_live_model(prof.get("model"), verified, role="smart", executor_id=chosen)
    effort = prof.get("effort") if prof.get("effort") in ("low", "medium", "high") else None
    return chosen, model, effort


def _save_main_brain(ledger: Ledger, catalog: Any, model: str) -> None:
    if catalog is not None and getattr(catalog, "cloud_instance", ""):
        ts = utcnow().isoformat()
        sig = catalog.cloud_signature(model, ts)
        if sig:
            proof = {"instance": catalog.cloud_instance, "contract": CLOUD_CONTRACT, "verified_at": ts, "signature": sig}
            ledger.upsert_setting("model", "router", {"id": model, "cloud": proof})
            return
    ledger.upsert_setting("model", "router", {"id": model})


def _pick_auto_main_model(
    ledger: Ledger, settings: Any, catalog: Any, verified_models: list[str], prefer_flash_main: bool
) -> tuple[str | None, int]:
    main_model = selected_model(ledger, settings)
    best_flash = pick_flash_model(verified_models)
    cloud_inst = bool(catalog is not None and getattr(catalog, "cloud_instance", ""))
    cloud_valid = bool(cloud_inst and catalog.cloud_selection(ledger)[1])
    if best_flash and (
        not main_model
        or main_model not in verified_models
        or (prefer_flash_main and not is_flash_model(main_model))
        or (cloud_inst and not cloud_valid)
    ):
        _save_main_brain(ledger, catalog, best_flash)
        return best_flash, 1
    return main_model, 0


def _build_agent_profile(
    spec: Any, cur: dict[str, Any], verified_models: list[str], online_info: dict[str, Any] | None, *,
    include_worktree: bool, now_iso: str, which: Callable[[str], str | None] = shutil.which,
    login_check: Callable[[str, str | None], bool] = cli_login_ready,
) -> tuple[bool, bool, dict[str, Any], bool]:
    try: local_bin = find_cli_binary(spec.cli_binary, which=which)
    except OSError: local_bin = None
    if online_info is not None: detected, needs_auth = True, False
    elif local_bin is not None:
        needs_auth = spec.id == "cursor" and not login_check("cursor", local_bin)
        detected = not needs_auth
    else: detected, needs_auth = False, False
    old_model = str(cur.get("model") or "")
    smart_pick = pick_smart_model(verified_models, spec.id)
    if verified_models and old_model in {"", "workbuddy/hy4std", "workbuddy/hy4flash"} and smart_pick: next_model = smart_pick
    else: next_model = resolve_live_model(old_model, verified_models, role="smart", executor_id=spec.id) or onboarding.DEFAULT_MODEL
    old_fallback = str(cur.get("fallback_model") or "")
    next_fallback = resolve_live_model(old_fallback, verified_models, role="flash", executor_id=spec.id) or next_model
    prev_access = list(cur.get("allowed_access") or ["readonly"])
    if detected:
        next_access = ["readonly", "worktree"] if include_worktree else ["readonly"]
        if "external" in prev_access: next_access.append("external")
        effort = str(cur.get("effort") or "medium")
        next_effort, next_concurrent = (effort if effort in ("medium", "high") else "medium"), max(int(cur.get("max_concurrent") or 1), 2)
    else:
        next_access = prev_access if "readonly" in prev_access else ["readonly", *prev_access]
        effort = str(cur.get("effort") or "low")
        next_effort, next_concurrent = (effort if effort in ("low", "medium", "high") else "low"), max(1, int(cur.get("max_concurrent") or 1))
    updated = {
        "model": next_model, "fallback_model": next_fallback, "allowed_access": next_access,
        "max_concurrent": next_concurrent, "timeout_s": int(cur.get("timeout_s") or 900),
        "effort": next_effort, "heartbeat_interval_s": int(cur.get("heartbeat_interval_s") or 5),
        "enabled": detected, "updated_at": now_iso,
    }
    changed = (old_model != next_model or old_fallback != next_fallback or bool(cur.get("enabled")) != detected or prev_access != next_access)
    return detected, needs_auth, updated, changed


def _finalize_auto_configure(
    ledger: Ledger, main_model: str | None, verified_models: list[str], healed_count: int,
    ready_agents: list[dict[str, Any]], unavailable_agents: list[dict[str, Any]], online_hosts: list[dict[str, Any]],
    needs_auth_agents: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    needs_auth = list(needs_auth_agents or [])
    routing = read_routing_policy(ledger)
    if not ledger.get_setting(ROUTING_NS, ROUTING_KEY):
        routing = save_routing_policy(ledger, default_executor=routing["default_executor"], priority=routing["priority"])
    ready_names = " / ".join(item["label"] for item in ready_agents) or "无"
    auth_note = f"；{' / '.join(i['label'] for i in needs_auth)} 已安装但尚未登录（完成登录后自动上线）" if needs_auth else ""
    summary = f"已完成一键自动配齐：主脑 {main_model or '未变更'}，共 {len(ready_agents)} 个 Agent 就绪（{ready_names}），{len(online_hosts)} 台主机在线，已优化 {healed_count} 项配置{auth_note}。"
    return {
        "ok": True, "main_model": main_model, "verified_model_count": len(verified_models), "healed_count": healed_count,
        "ready_agents": ready_agents, "needs_auth_agents": needs_auth, "unavailable_agents": unavailable_agents,
        "online_hosts": [h["name"] for h in online_hosts], "routing": routing, "summary": summary,
    }


def auto_configure_environment(
    ledger: Ledger, settings: Any, catalog: Any, *,
    include_worktree: bool = True, prefer_flash_main: bool = True, which: Callable[[str], str | None] = shutil.which,
    login_check: Callable[[str, str | None], bool] = cli_login_ready, bus: Any = None,
) -> dict[str, Any]:
    if catalog is not None:
        try: catalog.refresh()
        except Exception as exc: logging.getLogger(__name__).warning("catalog refresh failed during auto-configure: %s", exc)
    verified_models = [m.id for m in catalog.current.models] if catalog is not None and catalog.current.state == "verified" else []
    online_map, online_hosts = online_executor_inventory(ledger)
    profiles = _load_profiles(ledger)
    main_model, healed_count = _pick_auto_main_model(ledger, settings, catalog, verified_models, prefer_flash_main)
    ready_agents, needs_auth_agents, unavailable_agents, now_iso = [], [], [], utcnow().isoformat()
    for spec in ALL_EXECUTOR_SPECS:
        cur, online_info = profiles.get(spec.id) or onboarding.default_profile(), online_map.get(spec.id)
        detected, needs_auth, updated, changed = _build_agent_profile(
            spec, cur, verified_models, online_info, include_worktree=include_worktree, now_iso=now_iso, which=which, login_check=login_check,
        )
        healed_count += int(changed)
        ledger.upsert_setting("executor", spec.id, updated)
        if detected:
            ready_agents.append({"id": spec.id, "label": spec.label, "model": updated["model"], "fallback_model": updated["fallback_model"],
                                 "allowed_access": updated["allowed_access"], "online_version": online_info["version"] if online_info else None, "hosts": online_info["hosts"] if online_info else []})
        else:
            row = {"id": spec.id, "label": spec.label, "reason": "login_required" if needs_auth else "not_installed"}
            unavailable_agents.append(row)
            if needs_auth: needs_auth_agents.append(row)
    result = _finalize_auto_configure(ledger, main_model, verified_models, healed_count, ready_agents, unavailable_agents, online_hosts, needs_auth_agents)
    if bus is not None: bus.publish("runtime", {"workers_refresh": True}, session_id="user:primary", channel="web")
    return result


def build_runtime_context_block(ledger: Ledger, settings: Any) -> str:
    """Live host, official executor, model, and routing snapshot injected into Super Agent."""
    main_model = selected_model(ledger, settings) or "未配置"
    online_map, hosts = online_executor_inventory(ledger)
    profiles, routing = _load_profiles(ledger), read_routing_policy(ledger)
    host_lines = [f"{h['name']}（{'仅只读' if h['readonly_only'] else '可读写 worktree'}）" for h in hosts] or ["暂无在线执行机"]
    ready_lines, offline_names = [], []
    for spec in ALL_EXECUTOR_SPECS:
        info = online_map.get(spec.id)
        if not info: offline_names.append(spec.label); continue
        prof = profiles.get(spec.id) or onboarding.default_profile()
        enabled_txt = "已启用" if prof.get("enabled", True) else "已停用"
        access_txt = "可读写" if "worktree" in prof.get("allowed_access", ["readonly"]) else "只读"
        ready_lines.append(f"- {spec.label} ({spec.id}) · 版本 {info['version']} · 模型 {prof.get('model') or '默认'} · 权限 {access_txt} · {enabled_txt}")
    default_exec = routing.get("default_executor")
    prio = " > ".join(_SPEC_BY_ID[cid].label for cid in routing["priority"] if cid in online_map) or "暂无在线"
    routing_txt = (f"优先使用 {_SPEC_BY_ID[default_exec].label} ({default_exec})" if default_exec in _SPEC_BY_ID else default_exec) if default_exec else f"自动按优先级选优（{prio}）"
    return "\n".join([
        "## 当前运行环境（实况）", f"- 主脑模型：{main_model}",
        f"- 在线执行机（Worker 主机）：{'、'.join(host_lines)}",
        "- 已就绪官方执行 Agent（Executor）：", *(ready_lines or ["- 暂无在线官方 Agent"]),
        f"- 未安装/离线 Agent：{'、'.join(offline_names) or '无'}",
        f"- 默认调度策略：{routing_txt}",
        "注意：「能力目录」列的是任务插件模板，而真正可执行的 Worker 主机与官方 Agent 以上方实况为准。被问到「有哪些 worker / agent / 模型 / 环境」时必须严格基于本节实况回答，切勿把插件模板说成 Agent。",
        "派单时 `dispatch.executor` 为可选字段：用户点名或任务明显匹配时填入对应 id，否则留空由系统自动调度。",
    ])
