#!/usr/bin/env python3
"""Fail if either wheel directory contains a wheel that cannot run on glibc 2.28 x86_64."""
import os
import re
import stat
import sys

# CPython 3.12 release build, x86_64; do not import host-derived sys_tags.
# Use the same ordered PEP 600 platform set for downloading and checking.
def target_platforms():
    legacy = {17: "manylinux2014", 12: "manylinux2010", 5: "manylinux1"}
    for minor in range(28, 4, -1):
        yield "manylinux_2_{}_x86_64".format(minor)
        if minor in legacy:
            yield legacy[minor] + "_x86_64"


def target_tags():
    platforms = tuple(target_platforms())
    for platform in platforms:
        yield "cp312", "cp312", platform
        yield "cp312", "none", platform
        # PEP 384: the stable ABI starts at CPython 3.2.
        for minor in range(2, 13):
            yield "cp3{}".format(minor), "abi3", platform
    for platform in platforms + ("any",):
        yield "py3", "none", platform
        for minor in range(13):
            yield "py3{}".format(minor), "none", platform
    yield "cp312", "none", "any"


TARGET_TAGS = frozenset(target_tags())


class WheelError(Exception):
    pass


def parse_wheel(name):
    if not name.endswith(".whl"):
        raise WheelError("not a wheel filename")
    parts = name[:-4].split("-")
    if len(parts) not in (5, 6):
        raise WheelError("wheel filename must have 5 or 6 dash-separated parts")
    if len(parts) == 6 and not re.fullmatch(r"[0-9][0-9A-Za-z_.]*", parts[2]):
        raise WheelError("invalid build tag")
    # Only canonical ASCII distributions and versions needed by this gate.
    if not re.fullmatch(r"[A-Za-z0-9]+(?:[_.][A-Za-z0-9]+)*", parts[0]):
        raise WheelError("invalid distribution")
    if not re.fullmatch(r"(?:[0-9]+!)?[0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?"
                        r"(?:\.post[0-9]+)?(?:\.dev[0-9]+)?(?:\+[a-z0-9]+(?:\.[a-z0-9]+)*)?",
                        parts[1]):
        raise WheelError("unsupported version")
    groups = [field.split(".") for field in parts[-3:]]
    if any(not re.fullmatch(r"[a-z0-9_]+", tag) for group in groups for tag in group):
        raise WheelError("invalid compatibility tag")
    return groups


def is_compatible(python_tags, abi_tags, platform_tags):
    return any((python, abi, platform) in TARGET_TAGS for python in python_tags
               for abi in abi_tags for platform in platform_tags)


def check_directory(path):
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise WheelError("cannot inspect directory {}: {}".format(path, exc))
    if not stat.S_ISDIR(info.st_mode):
        raise WheelError("{} is not a real directory".format(path))
    try:
        names = sorted(os.listdir(path))
    except OSError as exc:
        raise WheelError("cannot list directory {}: {}".format(path, exc))
    wheels = 0
    for name in names:
        full = os.path.join(path, name)
        try:
            entry = os.lstat(full)
        except OSError as exc:
            raise WheelError("cannot inspect {}: {}".format(full, exc))
        if not stat.S_ISREG(entry.st_mode):
            raise WheelError("{} is not a regular file".format(full))
        if not name.endswith(".whl"):
            raise WheelError("{} is not a .whl file".format(full))
        try:
            tags = parse_wheel(name)
        except WheelError as exc:
            raise WheelError("{} is not a parseable wheel filename: {}".format(name, exc))
        if not is_compatible(*tags):
            raise WheelError(
                "{} requires an unsupported interpreter, ABI or platform (need CPython 3.12 "
                "compatible tags and x86_64 glibc <= 2.28, or py3-none-any)".format(name))
        wheels += 1
    if wheels == 0:
        raise WheelError("{} contains no .whl files".format(path))


def main(argv):
    if argv == ["--platforms"]:
        print("\n".join(target_platforms()))
        return 0
    if not argv:
        sys.stderr.write("glibc wheel check failed: no wheel directories were given\n")
        return 1
    try:
        for path in argv:
            check_directory(path)
    except WheelError as exc:
        sys.stderr.write("glibc wheel check failed: {}\n".format(exc))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
