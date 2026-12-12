"""One outbound I/O loop per worker. No terminal command is handled by the lease thread."""
import os
import signal
import threading
import time
from pathlib import Path
from contextlib import suppress


def snapshot(root):
    out = {}
    for folder,children,files in os.walk(root,followlinks=False):
        children[:] = [d for d in children if d!='.git']
        for name in files:
            path = Path(folder)/name
            with suppress(OSError):
                stat = path.lstat()
                out[str(path.relative_to(root))] = (stat.st_mtime_ns,stat.st_size)
            if len(out)>=2000:
                return out
    return out


class TerminalIO:
    def __init__(self,host):
        self.host = host
        self.running = {}
        self.holds = {}
        self.receipts = {}
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.loop,daemon=True,name='pivot-terminal-io')
        self.lock = threading.RLock()

    def start(self):
        with self.lock:
            if not self.thread.ident:
                self.thread.start()

    def resume(self,tid):
        held = self.holds.pop(tid,None)
        if held:
            proc,watch = held
            if proc.poll() is None:
                with suppress(ProcessLookupError):
                    os.killpg(proc.pid,signal.SIGCONT)
            watch.paused = False
            watch.last_output_at = time.monotonic()

    def handle(self,command):
        payload = command.get('payload',{})
        tid,jid = payload.get('terminal_id'),payload.get('job_id')
        manager = self.host.terminals
        kind = command['kind']
        if kind=='open_terminal':
            if tid in manager.terminals:
                return
            if self.host.cfg.readonly_only:
                payload['readonly_only'] = True
            if payload.get('mode')=='pause' and payload.get('leased'):
                with self.lock:
                    running = self.running.get(jid)
                    if not running or running[0].poll() is not None or running[2]!=payload['fencing_token']:
                        self.receipts[tid] = {'type':'error','terminal_id':tid,'message':'作业已切换，请刷新'}
                        return
                    proc,watch,_ = running
                    os.killpg(proc.pid,signal.SIGSTOP)
                    watch.paused = True
                    self.holds[tid] = (proc,watch)
            manager.handle(command)
            term = manager.terminals.get(tid)
            if not getattr(term,'workspace',None):
                self.resume(tid)
                return
            term.before = snapshot(term.workspace)
        elif kind in ('return_terminal','close_terminal'):
            term = manager.terminals.get(tid)
            manager.handle({'kind':'close_terminal','payload':payload})
            if kind=='return_terminal' and getattr(term,'workspace',None):
                after = snapshot(term.workspace)
                paths = sorted(k for k in after.keys()|term.before.keys() if after.get(k)!=term.before.get(k))
                self.receipts[tid] = {'type':'returned','terminal_id':tid,'paths':paths[:32]}
            self.resume(tid)

    def loop(self):
        manager = self.host.terminals
        last = time.monotonic()
        frames = []
        try:
            while not self.stop.is_set():
                try:
                    if not frames:
                        frames = manager.frames()+list(self.receipts.values())
                    reply = self.host.client.sync_terminals(frames,manager.acks())
                    if reply is not None:
                        last = time.monotonic()
                        frames = []
                        self.receipts.clear()
                        for command in reply.get('commands',[]):
                            self.handle(command)
                        manager.accept(reply.get('frames_in',[]))
                        manager.accept(reply.get('frames_out',[]))
                        allowed = set(reply.get('live',manager.terminals))
                        for tid in list(manager.terminals):
                            if tid not in allowed:
                                manager._close(tid)
                except Exception as exc:
                    if time.monotonic()-last>5:
                        print('terminal sync delayed',type(exc).__name__,flush=True)
                    self.stop.wait(0.25)
                if time.monotonic()-last>15:
                    manager.close_all()
                    frames = []
                for tid in list(self.holds):
                    if tid not in manager.terminals:
                        self.resume(tid)
                self.stop.wait(0.04 if manager.terminals or self.receipts else 0.65)
        finally:
            manager.close_all()
            for tid in list(self.holds):
                self.resume(tid)
