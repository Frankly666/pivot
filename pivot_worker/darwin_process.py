"""Darwin process snapshots via system utilities. Only inspect this user's jobs."""
import calendar
import os
import subprocess
import time
from contextlib import suppress


def _read(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, errors='replace',
                              timeout=2, env={'LC_ALL':'C','TZ':'UTC'}).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ''


def starttime(pid):
    # Unlike elapsed time, lstart remains stable across an observer restart.
    fields = _read('/bin/ps', '-p', str(pid), '-o', 'stat=,lstart=').split()
    if fields and not fields[0].startswith('Z'):
        with suppress(ValueError):
            stamp = time.strptime(' '.join(fields[1:]), '%a %b %d %H:%M:%S %Y')
            return calendar.timegm(stamp) * 1_000_000
    return None


def members(group):
    result = []
    rows = _read('/bin/ps', '-U', str(os.getuid()), '-o', 'pid=,pgid=,stat=')
    for line in rows.splitlines():
        cols = line.split()
        if len(cols) == 3 and cols[1] == str(group) and not cols[2].startswith('Z'):
            result.append(int(cols[0]))
    return result


def evidence(group):
    commands, cwds = [], set()
    for pid in members(group):
        with suppress(OSError):
            stamp = starttime(pid)
            command = _read('/bin/ps', '-ww', '-p', str(pid), '-o', 'command=')
            paths = _read('/usr/sbin/lsof', '-nP', '-a', '-p', str(pid), '-d', 'cwd', '-Fn')
            if stamp and starttime(pid) == stamp and os.getpgid(pid) == group:
                commands.append(command)
                cwds.update(os.path.realpath(s[1:]) for s in paths.splitlines() if s.startswith('n/'))
    return ' '.join(commands), cwds
