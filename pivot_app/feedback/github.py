"""Explicitly enabled private GitHub Issues transport. No token handling or git writes."""
import asyncio
import json
import re
from datetime import timedelta, timezone

from pivot_ledger.redact import has_credential

REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+")


async def gh(path, payload=None):
    args = ["gh", "api", "--hostname", "github.com", path]
    if payload:
        args.extend(["--method", "POST", "--input", "-"])
    proc = await asyncio.create_subprocess_exec(
        *args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(25):
            output, _ = await proc.communicate(json.dumps(payload).encode() if payload else b"")
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode:
        raise RuntimeError("GitHub unavailable")
    return json.loads(output)


def marker(job):
    return f"<!-- pivot-feedback:{job['id']} -->"


def render(job):
    data = job["analysis"]
    body = [marker(job), "## 混元整理（待核实）"]
    for field, label in (("category", "分类"), ("summary", "摘要"), ("actual", "实际表现"),
                         ("expected", "期望表现"), ("investigation", "建议排查方向")):
        body.append(f"### {label}\n\n" + literal(data[field]))
    body.extend(["## 原始描述", literal(job["description"] or "（仅截图）"),
                 f"本地反馈编号 `{job['id']}` · 原图 {len(job['media'])} 张，保留在 Pivot2 本地。"])
    title = " ".join(data["title"].split()).replace("@", "＠")
    if not title or has_credential(job["description"]) or any(map(has_credential, data.values())):
        raise ValueError("unsafe feedback")
    return {"title": f"[Pivot2] {title}", "body": "\n\n".join(body)}


def literal(value):
    # Indented code blocks cannot introduce live image links, mentions or task commands.
    return "\n".join("    " + line for line in value.split("\n"))


async def private_repo(repo, request):
    if not REPO.fullmatch(repo) or repo.split("/")[1] in {".", ".."}:
        raise ValueError("bad destination")
    info = await request("repos/" + repo)
    if (info.get("private") is not True or info.get("visibility") != "private"
            or not info.get("has_issues") or info.get("archived")
            or info.get("full_name", "").lower() != repo.lower()):
        raise ValueError("private repository required")


async def find_or_create(job, request):
    repo = job["destination"]
    base = f"repos/{repo}/issues"
    await private_repo(repo, request)
    if job["issue"]:
        issue = await request(f"{base}/{job['issue']}")
        if issue["number"] != job["issue"] or issue.get("pull_request"):
            raise ValueError("unexpected issue")
        return issue
    # Reconcile even after a lost POST response or process crash. Include closed issues.
    since = (job["created_at"].astimezone(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    page = 1
    while True:
        batch = await request(f"{base}?state=all&per_page=100&since={since}&page={page}")
        if not isinstance(batch, list):
            raise ValueError("incomplete issue list")
        for issue in batch:
            if not issue.get("pull_request") and (issue.get("body") or "").startswith(marker(job)):
                return issue
        if len(batch) < 100:
            break
        page += 1
    await private_repo(repo, request)
    return await request(base, render(job))


async def sync(job, request=gh):
    issue = await find_or_create(job, request)
    labels = {label["name"] for label in issue["labels"]}
    status = "processing"
    if issue["state"] == "closed" and issue.get("state_reason") != "not_planned":
        status = "resolved"
    elif labels & {"待验证", "needs-verification"}:
        status = "verifying"
    return issue["number"], status
