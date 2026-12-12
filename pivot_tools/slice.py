from pydantic import BaseModel, Field
from pivot_ledger import schema as S
from pivot_loop import Tool, ToolResult


class Slice(BaseModel):
    sha256: str = Field(pattern='^[0-9a-f]{64}$')
    offset: int = Field(default=0,ge=0,le=20971520)
    length: int = Field(default=1200,ge=1,le=2048)


def artifact_tool(ledger, settings, session, tid):
    def read(ctx, inp):
        with ledger.readonly() as db:
            task = db.get(S.Task,tid)
            if not task or task.session_id != session or not any(a.get('sha256')==inp.sha256
                    for a in [*task.artifacts,*task.dispatch_spec.get('references',[])]):
                return ToolResult('产物不可用',is_error=True)
        root = settings.artifacts_dir or settings.root_dir / '.artifacts' / 'blobs'
        path = root / inp.sha256
        if path.is_symlink() or not path.is_file():
            return ToolResult('产物不可用',is_error=True)
        with path.open('rb') as f:
            f.seek(inp.offset)
            return ToolResult(f.read(inp.length).decode('utf-8','replace'))
    return Tool('read_artifact_slice','按字节读取本任务或已授权的只读产物片段',Slice,read)
