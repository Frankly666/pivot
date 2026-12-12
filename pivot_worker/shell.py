"""Linux native console. Require filesystem isolation and block network and process control."""
import ctypes as C
import errno
import os
import sys
from pathlib import Path


def isolate(writable):
    lib = C.CDLL('libseccomp.so.2',use_errno=True)
    lib.seccomp_init.restype = C.c_void_p
    ctx = C.c_void_p(lib.seccomp_init(0x7fff0000))
    if not ctx:
        raise RuntimeError('seccomp unavailable')
    for name in ('socket','socketpair','connect','ptrace','process_vm_writev','process_vm_readv',
                 'kill','tkill','tgkill','pidfd_send_signal','pidfd_getfd','io_uring_setup','unshare','setns',
                 'setsid','setpgid','mount','bpf','keyctl','rt_sigqueueinfo','rt_tgsigqueueinfo'):
        nr = lib.seccomp_syscall_resolve_name(name.encode())
        if nr >= 0 and lib.seccomp_rule_add(ctx,0x50000|errno.EPERM,nr,0)!=0:
            raise RuntimeError('seccomp rule failed')
    if lib.seccomp_load(ctx)!=0:
        raise RuntimeError('seccomp refused')
    lib.seccomp_release(ctx)
    libc = C.CDLL(None,use_errno=True)
    def call(n,*args):
        rc = libc.syscall(n,*args)
        if rc<0:
            raise OSError(C.get_errno(),'Landlock unavailable')
        return rc
    # Landlock ABI 3 includes truncate. Never start a less restricted fallback.
    if os.uname().machine not in ('aarch64','x86_64') or call(444,0,0,1)<3:
        raise RuntimeError('Landlock ABI 3 required')
    rights = C.c_uint64((1<<15)-1)
    rules = call(444,C.byref(rights),C.sizeof(rights),0)
    class PathRule(C.Structure):
        _pack_ = 1
        _fields_ = [('allowed',C.c_uint64),('parent',C.c_int)]
    def allow(path,mask):
        fd = os.open(path,os.O_PATH|os.O_CLOEXEC)
        try:
            call(445,rules,1,C.byref(PathRule(mask,fd)),0)
        finally:
            os.close(fd)
    for folder in ('/usr/bin','/usr/lib','/usr/lib64','/usr/share/terminfo'):
        if Path(folder).exists():
            allow(folder,13)
    allow('/dev/null',6)
    allow('.',rights.value if writable else 12)
    call(446,rules,0)
    os.close(rules)


if __name__=='__main__':
    import fcntl, termios
    if os.isatty(0):
        fcntl.ioctl(0,termios.TIOCSCTTY,0)
    isolate(sys.argv[1]=='write')
    os.execv('/bin/bash',['bash','--noprofile','--norc','-i'])
