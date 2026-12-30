# fmt: off
from __future__ import annotations
import re
USER="/api/v1/user"
_ID=r"[A-Za-z0-9_-]{1,128}"
_SHA=r"[a-f0-9]{64}"
_BROWSER={"GET":("snapshot","messages","stream","tasks","workers","settings","navigation","coding-projects","preferences","plugins","capabilities","capabilities/drafts","workbench","daily","schedules","schedules/unread",f"daily/{_ID}",f"daily/{_ID}/stream",f"tasks/{_ID}",f"tasks/{_ID}/equipment",f"tasks/{_ID}/walkers",f"capabilities/drafts/{_ID}",f"tasks/{_ID}/git-snapshots",f"tasks/{_ID}/git-snapshots/{_ID}/files/{_ID}",f"attachments/{_ID}",f"artifacts/{_SHA}",f"schedules/{_ID}/runs","feedback",f"feedback/{_ID}/images/[0-5]"),"POST":("messages","turns/abort","attachments","schedules","schedules/preview","capabilities/drafts","capabilities/drafts/preview","capabilities/drafts/publish",f"tasks/{_ID}/(?:cancel|priority)",f"schedules/{_ID}/(?:pause|resume|run|skip|archive|read)","feedback"),"PUT":("navigation","preferences","settings",f"capabilities/[^/]+/{_ID}",f"schedules/{_ID}"),"PATCH":(f"capabilities/[^/]+/{_ID}",),"DELETE":(f"capabilities/[^/]+/{_ID}",)}
_WORKBENCH={"GET":("host/plugins","executor-profiles","executors/routing","join-codes","worker-bootstrap.sh","worker-package","marketplace","mcp/tools","worker-templates"),"POST":("join-codes","executors/auto-configure","marketplace/install","marketplace/sources","marketplace/publish",f"workers/{_ID}/(?:pause|resume)",f"host/extensions/{_ID}/(?:toggle|reload)",f"tasks/{_ID}/actions/[A-Za-z0-9_.:-]{{1,128}}",f"tasks/{_ID}/followup",f"gates/{_ID}/resolve",f"daily/{_ID}",f"daily/{_ID}/stop",f"daily/{_ID}/attachments",f"daily/{_ID}/proposals/{_ID}/(?:apply|dismiss|reconcile)",f"worker-templates/{_ID}/reset"),"PUT":(f"host/extensions/{_ID}/config","executors/routing",f"executor-profiles/{_ID}","marketplace/policy",f"marketplace/sources/{_ID}/token",f"daily/{_ID}",f"worker-templates/{_ID}"),"PATCH":(f"worker-templates/{_ID}",),"DELETE":(f"join-codes/{_ID}",f"marketplace/sources/{_ID}",f"marketplace/plugins/{_ID}",f"marketplace/published/{_ID}/(?:skill|mcp|plugin)/{_ID}",f"daily/{_ID}",f"worker-templates/{_ID}")}
_PRIVATE={"GET":(f"attachments/{_ID}",rf"artifacts/{_SHA}(?:\.blob)?",rf"plugins/{_ID}/{_SHA}\.tar"),"POST":("claim","events"),"PUT":(f"artifacts/{_SHA}",)}

def _compile(paths):
    return {method:re.compile("|".join(routes)) for method,routes in paths.items()}
_WEB_ROUTES,_WORKBENCH_ROUTES,_WORKER_ROUTES=map(_compile,(_BROWSER,_WORKBENCH,_PRIVATE))

def _match(rules,method,path,prefix):
    return method in rules and path.startswith(prefix) and rules[method].fullmatch(path[len(prefix):]) is not None

def browser_route(method,path):
    return _match(_WEB_ROUTES,method,path,USER+"/")

def workbench_route(method,path):
    return browser_route(method,path) or _match(_WORKBENCH_ROUTES,method,path,USER+"/")

def worker_route(method,path):
    return _match(_WORKER_ROUTES,method,path,"/api/v1/worker/")

def cloud_routes(extra):
    result=frozenset(extra)
    for method,path in result:
        if method not in {"GET","POST","PUT","DELETE"} or not re.fullmatch(r"/api/v1/user/cloud/[a-z][-a-z0-9]*(?:/[a-z][-a-z0-9]*)*",path): raise ValueError("invalid cloud business route")
    return result
