"""Explicitly enabled private GitHub Issues transport. No token handling or git writes."""
import asyncio
import inspect
import json
import re
from datetime import timedelta, timezone
from time import time

from pivot_ledger.redact import has_credential

REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}/[A-Za-z0-9_.-]{1,100}")
MAX_RETRY_AFTER = 86400
GH_TIMEOUT = 25
AUTH_MARKERS = (
    "authentication", "not logged", "logged in", "bad credentials",
    "gh auth login", "unauthorized", "http 401", "requires authentication",
)


class GitHubError(ValueError):
    def __init__(self, code, retry_after=None):
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


class LeaseLost(Exception):
    pass


def valid_repository(repo):
    return (type(repo) is str and REPO.fullmatch(repo) is not None
            and repo.split("/", 1)[1] not in {".", ".."})


def _split_response(output):
    # Parse gh --include output privately; headers and stderr are never stored or returned.
    if not output.startswith(b"HTTP/"):
        return None, {}, output
    head, sep, rest = output.partition(b"\r\n\r\n")
    if not sep:
        head, sep, rest = output.partition(b"\n\n")
    lines = head.replace(b"\r\n", b"\n").split(b"\n")
    status = None
    parts = lines[0].split() if lines else []
    if len(parts) >= 2 and parts[1].isdigit():
        status = int(parts[1])
    headers = {}
    for line in lines[1:]:
        key, sep, value = line.partition(b":")
        if sep:
            headers[key.strip().lower().decode("latin1")] = value.strip().decode("latin1")
    return status, headers, rest


def _trusted_retry_after(headers):
    value = headers.get("retry-after")
    if value:
        try:
            seconds = int(float(value.strip()))
        except ValueError:
            seconds = 0
        if seconds > 0:
            return min(seconds, MAX_RETRY_AFTER)
    if headers.get("x-ratelimit-remaining") == "0":
        try:
            reset = int(float(headers.get("x-ratelimit-reset", "").strip()))
        except ValueError:
            reset = 0
        if reset:
            seconds = reset - int(time())
            if seconds > 0:
                return min(seconds, MAX_RETRY_AFTER)
    return None


def _classify(status, headers, error):
    reason = error.decode("utf-8", "replace").lower()
    if status is None:
        match = re.search(r"http (\d{3})", reason)
        status = int(match[1]) if match else None
    if status == 429 or (status == 403 and (
            headers.get("retry-after") is not None or headers.get("x-ratelimit-remaining") == "0"
            or "rate limit" in reason)):
        return GitHubError("github_rate_limit", _trusted_retry_after(headers))
    if status == 401 or any(marker in reason for marker in AUTH_MARKERS):
        return GitHubError("github_auth")
    if status in (403, 404, 422):
        return GitHubError("github_repo")
    return GitHubError("github_unknown")


async def gh(path, payload=None):
    args = ["gh", "api", "--hostname", "github.com", "--include", path]
    if payload:
        args.extend(["--method", "POST", "--input", "-"])
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError:
        raise GitHubError("github_unknown") from None
    try:
        try:
            async with asyncio.timeout(GH_TIMEOUT):
                output, error = await proc.communicate(json.dumps(payload).encode() if payload else b"")
        except TimeoutError:
            raise GitHubError("github_timeout") from None
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except OSError:
                pass
        reaped = asyncio.create_task(proc.wait())
        cancelled = False
        while not reaped.done():
            try:
                await asyncio.shield(reaped)
            except asyncio.CancelledError:
                cancelled = True
        if reaped.cancelled():
            raise asyncio.CancelledError
        reaped.result()
        if cancelled:
            raise asyncio.CancelledError
    status, headers, body = _split_response(output)
    if proc.returncode or (status is not None and status >= 400):
        raise _classify(status, headers, error or b"")
    try:
        return json.loads(body)
    except ValueError:
        raise GitHubError("github_unknown") from None


def marker(job):
    return f"<!-- pivot-feedback:{job['id']} -->"


def render(job):
    data = job.get("analysis")
    description = job["description"] or ""
    if (has_credential(description) or
            (data and any(isinstance(value, str) and has_credential(value) for value in data.values()))):
        raise ValueError("unsafe feedback")
    original = ["## 原始描述", literal(description or "（仅截图）"),
                f"本地反馈编号 `{job['id']}` · 原图 {len(job['media'])} 张，保留在 Pivot2 本地。"]
    if not data:
        return {"title": "[Pivot2] 用户反馈", "body": "\n\n".join([marker(job), *original])}
    heading = ("## 非模型整理（待核实）" if data.get("analysis_source") == "fallback"
               else "## 混元整理（待核实）")
    body = [marker(job), heading]
    for field, label in (("category", "分类"), ("summary", "摘要"), ("actual", "实际表现"),
                         ("expected", "期望表现"), ("investigation", "建议排查方向")):
        body.append(f"### {label}\n\n" + literal(data[field]))
    body.extend(original)
    title = " ".join(data["title"].split()).replace("@", "＠")
    if not title:
        raise ValueError("unsafe feedback")
    return {"title": f"[Pivot2] {title}", "body": "\n\n".join(body)}


def literal(value):
    # Indented code blocks cannot introduce live image links, mentions or task commands.
    return "\n".join("    " + line for line in value.split("\n"))


async def private_repo(repo, request):
    if not valid_repository(repo):
        raise GitHubError("github_repo")
    info = await request("repos/" + repo)
    if (not isinstance(info, dict)
            or info.get("private") is not True or info.get("visibility") != "private"
            or not info.get("has_issues") or info.get("archived")
            or info.get("full_name", "").lower() != repo.lower()):
        raise GitHubError("github_repo")


async def _scan(job, request):
    repo = job["destination"]
    base = f"repos/{repo}/issues"
    since = (job["created_at"].astimezone(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    matches = []
    page = 1
    while True:
        batch = await request(f"{base}?state=all&per_page=100&since={since}&page={page}")
        if not isinstance(batch, list):
            raise GitHubError("github_unknown")
        for issue in batch:
            if (isinstance(issue, dict) and not issue.get("pull_request")
                    and isinstance(issue.get("body"), str)
                    and issue["body"].startswith(marker(job))):
                matches.append(issue)
                if len(matches) > 1:
                    return matches
        if len(batch) < 100:
            break
        page += 1
    return matches


def _result(issue):
    number = issue.get("number")
    if type(number) is not int or issue.get("pull_request"):
        raise GitHubError("github_unknown")
    labels = {label["name"] for label in issue.get("labels") or []}
    status = "processing"
    if issue.get("state") == "closed" and issue.get("state_reason") != "not_planned":
        status = "resolved"
    elif labels & {"待验证", "needs-verification"}:
        status = "verifying"
    return number, status


async def _resolve_issue(job, request, guard):
    repo = job["destination"]
    base = f"repos/{repo}/issues"
    await private_repo(repo, request)
    if job.get("issue"):
        issue = await request(f"{base}/{job['issue']}")
        if (not isinstance(issue, dict) or issue.get("number") != job["issue"]
                or issue.get("pull_request")):
            raise GitHubError("github_repo")
        if job.get("post_uncertain"):
            body = issue.get("body")
            if not isinstance(body, str) or not body.startswith(marker(job)):
                raise GitHubError("reconcile_pending")
        return issue
    # Reconcile even after a lost POST response or process crash. Include closed issues.
    matches = await _scan(job, request)
    if len(matches) > 1:
        raise GitHubError("reconcile_pending")
    if len(matches) == 1:
        return matches[0]
    if job.get("post_uncertain"):
        raise GitHubError("reconcile_pending")
    payload = render(job)
    await private_repo(repo, request)
    if guard is None:
        raise LeaseLost()
    allowed = guard()
    if inspect.isawaitable(allowed):
        allowed = await allowed
    if not allowed:
        raise LeaseLost()
    issue = await request(base, payload)
    if (not isinstance(issue, dict) or issue.get("pull_request")
            or type(issue.get("number")) is not int):
        raise GitHubError("reconcile_pending")
    if "body" in issue:
        body = issue.get("body")
        if not isinstance(body, str) or not body.startswith(marker(job)):
            raise GitHubError("reconcile_pending")
    return issue


async def find_or_create(job, request):
    return await _resolve_issue(job, request, job.get("_before_post"))


async def sync(job, request=gh):
    issue = await _resolve_issue(job, request, job.get("_before_post"))
    return _result(issue)
