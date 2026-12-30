"""Private GitHub Issues transport."""
import asyncio
import inspect
import json
import logging
import random
import re
from datetime import timedelta, timezone
from time import time
from .contracts import Analysis
from pivot_ledger.redact import has_credential
log = logging.getLogger(__name__)
REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}/[A-Za-z0-9_.-]{1,100}")
MAX_RETRY_AFTER, GH_TIMEOUT, PAUSE_DELAY = 86400, 25, 3600
AUTH_MARKERS = ("authentication", "not logged", "logged in", "bad credentials", "gh auth login", "unauthorized", "http 401", "requires authentication")
KNOWN_CODES = {"github_auth", "github_repo", "github_rate_limit", "github_timeout", "github_unknown"}
retry_delay = lambda failures: min(3600, (base := min(3600, 15 * 2 ** min(8, max(0, failures)))) + random.randint(0, max(1, base // 4)))
build_failure_result = lambda job, error: _failure_result(job, error)
def _failure_result(job, error):
    code = ( error.code if isinstance(error, GitHubError) and error.code in KNOWN_CODES | {"reconcile_pending"}
        else "github_timeout" if isinstance(error, TimeoutError) else "github_unknown" )
    retry_after = getattr(error, "retry_after", None)
    delay = ( 300 if code == "reconcile_pending" else PAUSE_DELAY if code in {"github_auth", "github_repo"} else min(int(retry_after), MAX_RETRY_AFTER)
        if code == "github_rate_limit" and isinstance(retry_after, (int, float)) and not isinstance(retry_after, bool) and retry_after > 0
        else retry_delay(job["failures"]) )
    log.warning("feedback %s publish retry (%s)", job["id"], type(error).__name__)
    return { "failed": code != "reconcile_pending", "delay": delay, "reason_code": code, **({"post_uncertain": True} if code == "reconcile_pending" else {}), }
def fallback_analysis(job):
    description = (job.get("description") or "").strip()
    excerpt = description[:300] + ("…" if len(description) > 300 else "")
    summary = ( "模型整理未完成，以下仅据原文与图数待人工核实：" + (f"原文：{excerpt}；" if excerpt else "原文：（无）；") + f"截图 {len(job.get('media') or [])} 张。" )[:800]
    return dict(Analysis( title="非模型整理（待核实）", category="其他", summary=summary, actual="未说明", expected="未说明", investigation="请人工查看本地原文与原图。",
    ).model_dump(), analysis_source="fallback")
_CleanupPending = type("_CleanupPending", (Exception,), {})
class _TrackedStream:
    def __init__(self, iterator):
        self.iterator, self.end_proven = iterator, False
        return None
    def __aiter__(self):
        return self
    async def __anext__(self):
        item = await self.iterator.__anext__()
        return item
    async def aclose(self):
        close = getattr(self.iterator, "aclose", None)
        if close is None:
            return
        cancelled = await _drain(asyncio.create_task(close()))
        self.end_proven = True
        if cancelled:
            raise asyncio.CancelledError
class _JobLease:
    def __init__(self, feedback, job):
        self.feedback, self.job, self.id, self.lease = feedback, dict(job), job["id"], job["lease"]
        self.tasks, self.tracked = set(), set()
        self.release_requested = self.settled = self.finish_handled = self.end_unproven = False
        self.release_task, self.first_release = None, asyncio.Event()
    mark_end_unproven = lambda self: setattr(self, "end_unproven", True)
    credential = property(lambda self: {"id": self.id, "lease": self.lease})
    has_active = lambda self: any(not task.done() for task in self.tasks)
    def track(self, task):
        if task in self.tracked:
            return
        self.tracked.add(task)
        if task.done():
            self.feedback._consume(task)
            return
        self.tasks.add(task)
        self.feedback._pending_tasks.add(task)
        def done(completed):
            self.tasks.discard(completed)
            self.feedback._pending_tasks.discard(completed)
            self.feedback._consume(completed)
            self.feedback._maybe_release(self)
        task.add_done_callback(done)
async def close_tracked_streams(active, lease, result_error):
    close_error = None
    for wrapper in active:
        try:
            await wrapper.aclose()
        except BaseException as error:
            close_error = close_error or error
        if not wrapper.end_proven:
            lease.mark_end_unproven()
    if close_error is not None and result_error is None:
        if lease.end_unproven and isinstance(close_error, asyncio.CancelledError):
            raise RuntimeError("stream close cancelled") from close_error
        raise close_error
class GitHubError(ValueError):
    def __init__(self, code, retry_after=None):
        super().__init__(code)
        self.code, self.retry_after = code, retry_after
LeaseLost = type("LeaseLost", (Exception,), {})
valid_repository = lambda repo: type(repo) is str and REPO.fullmatch(repo) is not None and repo.split("/", 1)[1] not in {".", ".."}
def _split_response(output):
    if not output.startswith(b"HTTP/"):
        return None, {}, output
    head, sep, body = output.partition(b"\r\n\r\n")
    if not sep:
        head, sep, body = output.partition(b"\n\n")
    lines = head.replace(b"\r\n", b"\n").split(b"\n")
    parts = lines[0].split() if lines else []
    status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
    headers = {key.strip().lower().decode("latin1"): value.strip().decode("latin1") for line in lines[1:] for key, sep, value in [line.partition(b":")] if sep}
    return status, headers, body
def _trusted_retry_after(headers):
    delay = _retry_seconds(headers.get("retry-after")) or ( _retry_seconds(headers.get("x-ratelimit-reset"), True)
        if headers.get("x-ratelimit-remaining") == "0" else None )
    return delay
def _retry_seconds(value, reset=False):
    try:
        seconds = int(float(value.strip())) if value else 0
    except ValueError:
        return 0
    return max(0, min(seconds - int(time()) if reset else seconds, MAX_RETRY_AFTER))
def _classify(status, headers, error):
    reason = error.decode("utf-8", "replace").lower()
    status = status if status is not None else int(re.search(r"http (\d{3})", reason)[1]) if re.search(r"http (\d{3})", reason) else None
    limited = status == 429 or status == 403 and ("retry-after" in headers or headers.get("x-ratelimit-remaining") == "0" or "rate limit" in reason)
    return ( GitHubError("github_rate_limit", _trusted_retry_after(headers)) if limited else GitHubError("github_auth")
        if status == 401 or any(marker in reason for marker in AUTH_MARKERS) else GitHubError("github_repo") if status in (403, 404, 422)
        else GitHubError("github_unknown") )
async def _reap(proc):
    _kill(proc)
    await _drain(asyncio.create_task(proc.wait()))
def _kill(proc):
    if proc.returncode is None:
        try:
            proc.kill()
        except OSError:
            pass
    return None
async def _drain(task):
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    if task.cancelled():
        raise asyncio.CancelledError
    task.result()
    return cancelled
async def gh(path, payload=None):
    args = ["gh", "api", "--hostname", "github.com", "--include", path] + (["--method", "POST", "--input", "-"] if payload else [])
    try:
        proc = await asyncio.create_subprocess_exec(*args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except OSError:
        raise GitHubError("github_unknown") from None
    try:
        try:
            async with asyncio.timeout(GH_TIMEOUT):
                output, error = await proc.communicate(json.dumps(payload).encode() if payload else b"")
        except TimeoutError:
            raise GitHubError("github_timeout") from None
    finally:
        await _reap(proc)
    status, headers, body = _split_response(output)
    if proc.returncode or status is not None and status >= 400:
        raise _classify(status, headers, error or b"")
    try:
        return json.loads(body)
    except ValueError:
        raise GitHubError("github_unknown") from None
marker = lambda job: f"<!-- pivot-feedback:{job['id']} -->"
literal = lambda value: "\n".join("    " + line for line in value.split("\n"))
def render(job):
    data, description = job.get("analysis"), job["description"] or ""
    _guard_content(description, data)
    original = ["## 原始描述", literal(description or "（仅截图）"), f"本地反馈编号 `{job['id']}` · 原图 {len(job['media'])} 张，保留在 Pivot2 本地。"]
    if not data:
        return {"title": "[Pivot2] 用户反馈", "body": "\n\n".join([marker(job), *original])}
    heading = "## 非模型整理（待核实）" if data.get("analysis_source") == "fallback" else "## 混元整理（待核实）"
    body = [marker(job), heading] + [ f"### {label}\n\n{literal(data[field])}" for field, label in ( ("category", "分类"), ("summary", "摘要"), ("actual", "实际表现"),
            ("expected", "期望表现"), ("investigation", "建议排查方向"), ) ] + original
    title = " ".join(data["title"].split()).replace("@", "＠")
    if not title:
        raise ValueError("unsafe feedback")
    return {"title": f"[Pivot2] {title}", "body": "\n\n".join(body)}
def _guard_content(description, data):
    if has_credential(description) or data and any(isinstance(value, str) and has_credential(value) for value in data.values()):
        raise ValueError("unsafe feedback")
    return None
async def private_repo(repo, request):
    if not valid_repository(repo):
        raise GitHubError("github_repo")
    info = await request("repos/" + repo)
    if ( not isinstance(info, dict) or info.get("private") is not True or info.get("visibility") != "private" or not info.get("has_issues")
        or info.get("archived") or info.get("full_name", "").lower() != repo.lower() ):
        raise GitHubError("github_repo")
async def _scan(job, request):
    base = f"repos/{job['destination']}/issues"
    since = (job["created_at"].astimezone(timezone.utc) - timedelta(days=1)).strftime( "%Y-%m-%dT%H:%M:%SZ" )
    matches, page = [], 1
    while True:
        batch = await request(f"{base}?state=all&per_page=100&since={since}&page={page}")
        if not isinstance(batch, list):
            raise GitHubError("github_unknown")
        matches += [ issue for issue in batch if isinstance(issue, dict) and not issue.get("pull_request") and isinstance(issue.get("body"), str)
            and issue["body"].startswith(marker(job) )]
        if len(matches) > 1 or len(batch) < 100:
            return matches
        page += 1
def _result(issue):
    number = issue.get("number")
    if type(number) is not int or issue.get("pull_request"):
        raise GitHubError("github_unknown")
    labels = {label["name"] for label in issue.get("labels") or []}
    status = ( "resolved" if issue.get("state") == "closed" and issue.get("state_reason") != "not_planned"
        else "verifying" if labels & {"待验证", "needs-verification"} else "processing" )
    return number, status
async def _resolve_issue(job, request, guard):
    repo, base = job["destination"], f"repos/{job['destination']}/issues"
    await private_repo(repo, request)
    if job.get("issue"):
        issue = await request(f"{base}/{job['issue']}")
        if not isinstance(issue, dict) or issue.get("number") != job["issue"] or issue.get("pull_request"):
            raise GitHubError("github_repo")
        if job.get("post_uncertain") and (not isinstance(issue.get("body"), str) or not issue["body"].startswith(marker(job))):
            raise GitHubError("reconcile_pending")
        return issue
    matches = await _scan(job, request)
    if len(matches) > 1 or job.get("post_uncertain") and not matches:
        raise GitHubError("reconcile_pending")
    if matches:
        return matches[0]
    payload = render(job)
    if guard is None:
        raise LeaseLost()
    allowed = guard()
    if inspect.isawaitable(allowed):
        allowed = await allowed
    if not allowed:
        raise LeaseLost()
    issue = await request(base, payload)
    if not isinstance(issue, dict) or issue.get("pull_request") or type(issue.get("number")) is not int:
        raise GitHubError("reconcile_pending")
    if "body" in issue and (not isinstance(issue.get("body"), str) or not issue["body"].startswith(marker(job))):
        raise GitHubError("reconcile_pending")
    return issue
async def find_or_create(job, request):
    issue = await _resolve_issue(job, request, job.get("_before_post"))
    return issue
async def sync(job, request=gh):
    issue = await _resolve_issue(job, request, job.get("_before_post"))
    return _result(issue)
