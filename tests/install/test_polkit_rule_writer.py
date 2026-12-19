"""Tests of the dedicated updater Polkit rule writer and guarded rollback removal."""
import contextlib
import errno
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
BOOT = ROOT / "install/pivot.py"
SPEC = importlib.util.spec_from_file_location("pivot_polkit_rule_installer", BOOT)
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)

RULE_RELATIVE = Path("etc/polkit-1/rules.d/50-pivot2-v1-updater.rules")
RULE_NAME = RULE_RELATIVE.name
DATA = (b'polkit.addRule(function(action, subject) {\n'
        b'    return polkit.Result.NOT_HANDLED;\n'
        b'});\n')
EXPECTED = hashlib.sha256(DATA).hexdigest()


class PolkitRuleWriter(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()
        self.root = self.tmp / "root"
        self.rules = self.make_tree(self.root)
        self.target = self.root / RULE_RELATIVE
        self.uid = os.getuid()
        self.gid = os.getgid()
        self.open_calls = []
        self.publish_calls = []
        self.anonymous_fds = []
        self.pending_links = {}
        self.receipt = None
        self.real_selinux_verify = installer.verify_updater_polkit_rule_selinux
        self.patch_open = patch.object(installer, "open_updater_polkit_rule_tmpfile",
                                       new=self.fake_open_tmpfile)
        self.patch_publish = patch.object(installer, "publish_updater_polkit_rule",
                                          new=self.fake_publish)
        self.patch_selinux = patch.object(installer,
                                          "verify_updater_polkit_rule_selinux",
                                          new=lambda target, anonymous_fd: None)
        for patcher in (self.patch_open, self.patch_publish, self.patch_selinux):
            patcher.start()
            self.addCleanup(self.stop_patch, patcher)

    @staticmethod
    def stop_patch(patcher):
        try:
            patcher.stop()
        except RuntimeError:
            pass

    def fake_open_tmpfile(self, directory_fd):
        """Portable inode-preserving stand-in outside the rule directory."""
        self.open_calls.append(directory_fd)
        fd, path = tempfile.mkstemp(prefix="standin-", dir=str(self.tmp))
        self.pending_links[fd] = path
        self.anonymous_fds.append(fd)
        return fd

    def fake_publish(self, anonymous_fd, directory_fd, target_name):
        info = os.fstat(anonymous_fd)
        self.publish_calls.append((anonymous_fd, directory_fd, target_name, info.st_nlink))
        path = self.pending_links.pop(anonymous_fd)
        try:
            os.link(path, target_name, dst_dir_fd=directory_fd)
        finally:
            os.unlink(path)

    def assert_fd_closed(self, fd):
        with self.assertRaises(OSError) as caught:
            os.fstat(fd)
        self.assertEqual(caught.exception.errno, errno.EBADF)

    def make_tree(self, root):
        root.mkdir()
        root.chmod(0o755)
        current = root
        for name in ("etc", "polkit-1", "rules.d"):
            current = current / name
            current.mkdir()
            current.chmod(0o755)
        return current

    def new_base(self, name):
        base = self.tmp / name
        base.mkdir()
        base.chmod(0o755)
        return base

    def write_rule(self, root=None, **options):
        params = {"root_dir": self.root if root is None else root, "root_uid": self.uid}
        params.update(options)
        self.receipt = installer.write_updater_polkit_rule(DATA, EXPECTED, **params)
        self.addCleanup(self.receipt.pin.close)
        return self.receipt

    def remove_rule(self, root=None, **options):
        params = {"root_dir": self.root if root is None else root, "root_uid": self.uid}
        params.update(options)
        return installer.remove_updater_polkit_rule(self.receipt, **params)

    def change_gid(self, path):
        for gid in os.getgroups():
            if gid == self.gid:
                continue
            try:
                os.chown(str(path), -1, gid)
            except OSError:
                continue
            return gid
        return None

    def make_polkitd_directory(self, rules):
        rules.chmod(0o700)
        polkit_uid = self.uid if self.uid != 0 else 12345
        if polkit_uid != self.uid:
            os.chown(str(rules), polkit_uid, -1)
        return SimpleNamespace(pw_uid=polkit_uid)

    def test_0755_root_owned_directory_accepts_rule(self):
        self.write_rule()
        self.assertTrue(self.open_calls)
        self.assertEqual(len(self.publish_calls), 1)
        anonymous_fd, directory_fd, target_name, nlink = self.publish_calls[0]
        self.assertEqual((target_name, nlink), (RULE_NAME, 1))
        self.assert_fd_closed(anonymous_fd)
        self.assert_fd_closed(directory_fd)
        self.assertEqual(self.target.read_bytes(), DATA)
        info = self.target.lstat()
        self.assertTrue(stat.S_ISREG(info.st_mode))
        self.assertEqual((info.st_uid, info.st_gid), (self.uid, self.gid))
        self.assertEqual(stat.S_IMODE(info.st_mode), 0o644)
        self.assertEqual(info.st_nlink, 1)
        directory = self.rules.lstat()
        self.assertEqual(stat.S_IMODE(directory.st_mode), 0o755)
        self.assertEqual((directory.st_uid, directory.st_gid), (self.uid, self.gid))
        self.assertEqual(sorted(entry.name for entry in self.rules.iterdir()), [RULE_NAME])

    def test_root_owned_polkit_group_readable_directory(self):
        self.rules.chmod(0o750)
        account = SimpleNamespace(pw_uid=self.uid + 1, pw_gid=self.gid)
        with patch.object(installer.pwd, "getpwnam", return_value=account):
            self.write_rule()
        self.assertEqual(self.target.read_bytes(), DATA)
        self.assertEqual(stat.S_IMODE(self.rules.stat().st_mode), 0o750)
        with patch.object(installer.pwd, "getpwnam", return_value=account):
            self.assertTrue(self.remove_rule())
        self.assertFalse(self.target.exists())

    def test_rejects_wrong_or_writable_polkit_group(self):
        for mode, gid in [(0o750, self.gid + 1), (0o770, self.gid)]:
            self.rules.chmod(mode)
            account = SimpleNamespace(pw_uid=self.uid + 1, pw_gid=gid)
            with patch.object(installer.pwd, "getpwnam", return_value=account):
                with self.assertRaises(installer.Blocked):
                    self.write_rule()
        self.assertFalse(self.target.exists())

    def test_0700_injected_polkitd_directory_accepts_rule(self):
        account = self.make_polkitd_directory(self.rules)
        with patch.object(installer.pwd, "getpwnam", return_value=account):
            self.write_rule()
        self.assertEqual(self.target.read_bytes(), DATA)
        directory = self.rules.lstat()
        self.assertEqual(stat.S_IMODE(directory.st_mode), 0o700)
        self.assertEqual(directory.st_uid, account.pw_uid)
        self.assertEqual(sorted(entry.name for entry in self.rules.iterdir()), [RULE_NAME])

    def test_0700_directory_rejected_without_polkitd_or_with_zero_uid(self):
        self.rules.chmod(0o700)
        with patch.object(installer.pwd, "getpwnam", side_effect=KeyError("polkitd")):
            with self.assertRaises(installer.Blocked):
                self.write_rule()
        with patch.object(installer.pwd, "getpwnam",
                          return_value=SimpleNamespace(pw_uid=0)):
            with self.assertRaises(installer.Blocked):
                self.write_rule()
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.rules.iterdir()), [])
        self.assertEqual(self.open_calls, [])

    def test_rejects_wrong_uid_or_gid(self):
        self.rules.chmod(0o700)
        with patch.object(installer.pwd, "getpwnam",
                          return_value=SimpleNamespace(pw_uid=self.uid + 1)):
            with self.assertRaises(installer.Blocked):
                self.write_rule()
        self.assertFalse(self.target.exists())
        self.rules.chmod(0o755)
        with self.assertRaises(installer.Blocked):
            self.write_rule(root_uid=self.uid + 1)
        self.assertFalse(self.target.exists())
        other_gid = self.change_gid(self.rules)
        if other_gid is not None:
            with self.assertRaises(installer.Blocked):
                self.write_rule()
        else:
            with patch.object(installer, "_polkit_root_gid", return_value=self.gid + 1):
                with self.assertRaises(installer.Blocked):
                    self.write_rule()
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.rules.iterdir()), [])
        self.assertEqual(self.open_calls, [])

    def test_rejects_group_writable_ancestor(self):
        for path in (self.root, self.root / "etc", self.root / "etc/polkit-1"):
            with self.subTest(path=str(path)):
                original = stat.S_IMODE(path.lstat().st_mode)
                path.chmod(original | 0o020)
                try:
                    with self.assertRaises(installer.Blocked):
                        self.write_rule()
                finally:
                    path.chmod(original)
                self.assertFalse(self.target.exists())
                self.assertEqual(list(self.rules.iterdir()), [])
        self.assertEqual(self.open_calls, [])

    def test_rejects_symlink_at_any_level(self):
        for level in ("root", "etc", "polkit-1", "rules.d"):
            with self.subTest(level=level):
                base = self.new_base("symlink-" + level.replace("-", "_"))
                real_root = base / "real"
                real_rules = self.make_tree(real_root)
                link_root = base / "link-root"
                if level == "root":
                    link_root.symlink_to(real_root, target_is_directory=True)
                    candidate = link_root
                else:
                    link_root.mkdir()
                    link_root.chmod(0o755)
                    if level == "etc":
                        (link_root / "etc").symlink_to(real_root / "etc",
                                                       target_is_directory=True)
                    elif level == "polkit-1":
                        (link_root / "etc").mkdir()
                        (link_root / "etc").chmod(0o755)
                        (link_root / "etc" / "polkit-1").symlink_to(
                            real_root / "etc" / "polkit-1", target_is_directory=True)
                    else:
                        (link_root / "etc").mkdir()
                        (link_root / "etc").chmod(0o755)
                        (link_root / "etc" / "polkit-1").mkdir()
                        (link_root / "etc" / "polkit-1").chmod(0o755)
                        (link_root / "etc" / "polkit-1" / "rules.d").symlink_to(
                            real_rules, target_is_directory=True)
                    candidate = link_root
                with self.assertRaises(installer.Blocked):
                    self.write_rule(root=candidate)
                self.assertEqual(list(real_rules.iterdir()), [])
        self.assertEqual(self.open_calls, [])

    def test_rejects_existing_target_without_overwriting(self):
        for kind in ("file", "directory", "symlink"):
            with self.subTest(kind=kind):
                base = self.new_base("existing-" + kind)
                root = base / "root"
                rules = self.make_tree(root)
                target = rules / RULE_NAME
                if kind == "file":
                    target.write_bytes(b"keep")
                elif kind == "directory":
                    target.mkdir()
                else:
                    other = rules / "elsewhere"
                    other.write_bytes(b"keep")
                    target.symlink_to(other)
                with self.assertRaises(installer.Blocked) as caught:
                    self.write_rule(root=root)
                self.assertIn("规则已存在，拒绝覆盖", str(caught.exception))
                self.assert_fd_closed(self.anonymous_fds[-1])
                if kind == "file":
                    self.assertEqual(target.read_bytes(), b"keep")
                elif kind == "directory":
                    self.assertTrue(target.is_dir())
                else:
                    self.assertTrue(target.is_symlink())
                    self.assertEqual((rules / "elsewhere").read_bytes(), b"keep")
                self.assertFalse(any(entry.name.startswith(".")
                                     for entry in rules.iterdir()))

    def test_linkat_eexist_keeps_existing_file_and_reports_conflict(self):
        self.target.write_bytes(b"keep")
        before = self.target.lstat()
        with self.assertRaises(installer.Blocked) as caught:
            self.write_rule()
        self.assertIn("规则已存在，拒绝覆盖", str(caught.exception))
        after = self.target.lstat()
        self.assertEqual((after.st_dev, after.st_ino, after.st_nlink),
                         (before.st_dev, before.st_ino, before.st_nlink))
        self.assertEqual(self.target.read_bytes(), b"keep")
        self.assertEqual(sorted(entry.name for entry in self.rules.iterdir()), [RULE_NAME])
        self.assert_fd_closed(self.anonymous_fds[-1])

    def test_publish_failure_closes_anonymous_fd_without_named_file(self):
        seen = {}

        def fail(anonymous_fd, directory_fd, target_name):
            info = os.fstat(anonymous_fd)
            seen["fd"] = anonymous_fd
            seen["nlink"] = info.st_nlink
            seen["entries"] = sorted(entry.name for entry in self.rules.iterdir())
            raise OSError(errno.EIO, "injected publish failure")

        with patch.object(installer, "publish_updater_polkit_rule", new=fail):
            with self.assertRaises(installer.Blocked) as caught:
                self.write_rule()
        self.assertIn("无法原子发布", str(caught.exception))
        self.assertEqual(seen["nlink"], 1)
        self.assertEqual(seen["entries"], [])
        self.assert_fd_closed(seen["fd"])
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.rules.iterdir()), [])

    def test_directory_fsync_failure_reports_published_but_unconfirmed(self):
        with patch.object(installer, "fsync_updater_polkit_directory",
                          side_effect=OSError(errno.EIO, "injected directory fsync failure")):
            with self.assertRaises(installer.Blocked) as caught:
                self.write_rule()
        self.assertIn("规则已发布但目录同步未确认", str(caught.exception))
        self.assertEqual(self.target.read_bytes(), DATA)
        self.assertEqual(sorted(entry.name for entry in self.rules.iterdir()), [RULE_NAME])
        self.assertEqual(len(self.publish_calls), 1)
        self.assert_fd_closed(self.publish_calls[0][0])

    def test_selinux_verification_failure_prevents_publish(self):
        def reject(target, anonymous_fd):
            raise installer.Blocked("SELinux 上下文核验失败，拒绝发布")

        with patch.object(installer, "verify_updater_polkit_rule_selinux", new=reject):
            with self.assertRaises(installer.Blocked) as caught:
                self.write_rule()
        self.assertIn("SELinux", str(caught.exception))
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.rules.iterdir()), [])
        self.assertEqual(self.publish_calls, [])
        self.assert_fd_closed(self.anonymous_fds[-1])

    def test_non_selinux_does_not_load_libselinux(self):
        with patch.object(installer, "_selinux_is_enforcing", return_value=False):
            with patch.object(installer, "_load_selinux_library",
                              side_effect=AssertionError("libselinux must not be loaded")):
                self.real_selinux_verify(self.target, -1)

    def test_selinux_library_failure_blocks_before_publish(self):
        def fail_load():
            raise installer.Blocked("libselinux 不可用")

        with patch.object(installer, "verify_updater_polkit_rule_selinux",
                          new=self.real_selinux_verify):
            with patch.object(installer, "_selinux_is_enforcing", return_value=True):
                with patch.object(installer, "_load_selinux_library",
                                  side_effect=fail_load):
                    with self.assertRaises(installer.Blocked) as caught:
                        self.write_rule()
        self.assertIn("libselinux", str(caught.exception))
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.rules.iterdir()), [])
        self.assertEqual(self.publish_calls, [])
        self.assert_fd_closed(self.anonymous_fds[-1])

    def fake_selinux_library(self, expected_context, current_context,
                             match_rc=0, current_rc=None):
        import ctypes
        calls = {"match": [], "current": [], "freed": 0}

        def fake_matchpathcon(path, mode, out):
            calls["match"].append((path, mode))
            if match_rc == 0 and expected_context is not None:
                out._obj.value = expected_context
            return match_rc

        def fake_fgetfilecon(fd, out):
            calls["current"].append(fd)
            if current_rc is not None:
                return current_rc
            if current_context is None:
                return -1
            out._obj.value = current_context
            return len(current_context)

        def fake_freecon(pointer):
            calls["freed"] += 1

        library = (ctypes, fake_matchpathcon, fake_fgetfilecon, fake_freecon)
        return calls, library

    def test_selinux_matching_context_allows_rule_publish(self):
        calls, library = self.fake_selinux_library(
            b"system_u:object_r:etc_t:s0", b"system_u:object_r:etc_t:s0")
        with patch.object(installer, "verify_updater_polkit_rule_selinux",
                          new=self.real_selinux_verify):
            with patch.object(installer, "_selinux_is_enforcing", return_value=True):
                with patch.object(installer, "_load_selinux_library", return_value=library):
                    self.write_rule()
        self.assertEqual(calls["match"],
                         [(os.fsencode(str(self.target)), stat.S_IFREG | 0o644)])
        self.assertEqual(len(calls["current"]), 1)
        self.assertEqual(calls["freed"], 2)
        self.assertEqual(self.target.read_bytes(), DATA)

    def test_selinux_mismatched_context_fails_closed_without_publish(self):
        calls, library = self.fake_selinux_library(
            b"system_u:object_r:etc_t:s0", b"system_u:object_r:unconfined_t:s0")
        with patch.object(installer, "verify_updater_polkit_rule_selinux",
                          new=self.real_selinux_verify):
            with patch.object(installer, "_selinux_is_enforcing", return_value=True):
                with patch.object(installer, "_load_selinux_library", return_value=library):
                    with self.assertRaises(installer.Blocked) as caught:
                        self.write_rule()
        self.assertIn("不一致", str(caught.exception))
        self.assertEqual(calls["freed"], 2)
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.rules.iterdir()), [])
        self.assertEqual(self.publish_calls, [])
        self.assert_fd_closed(self.anonymous_fds[-1])

    def test_selinux_unverifiable_context_fails_closed(self):
        cases = (
            ({"expected_context": None, "current_context": b"ctx",
              "match_rc": -1, "current_rc": None}, 0),
            ({"expected_context": b"ctx", "current_context": None,
              "match_rc": 0, "current_rc": -1}, 1),
        )
        for kwargs, freed in cases:
            with self.subTest(kwargs=kwargs):
                calls, library = self.fake_selinux_library(**kwargs)
                with patch.object(installer, "_selinux_is_enforcing", return_value=True):
                    with patch.object(installer, "_load_selinux_library",
                                      return_value=library):
                        with self.assertRaises(installer.Blocked):
                            self.real_selinux_verify(self.target, 7)
                self.assertEqual(calls["freed"], freed)

    def test_status_requires_consistent_kernel_and_library_evidence(self):
        for lsms, enabled, enforcing, kernel, expected in (
            ([b"capability", b"apparmor"], 0, None, None, False),
            ([b"selinux"], 1, 0, 0, False),
            ([b"selinux"], 1, 1, 1, True),
            ([b"selinux"], 1, 0, 1, None),
            ([b"selinux"], 1, 1, 0, None),
            ([b"selinux"], 0, None, None, None),
            ([b"apparmor"], 1, None, None, None),
            ([b"apparmor"], -1, None, None, None),
            ([b"selinux"], 1, -1, None, None),
        ):
            def getenforce():
                self.assertIsNotNone(enforcing)
                return enforcing

            with self.subTest(lsms=lsms, enabled=enabled, enforcing=enforcing, kernel=kernel), \
                    patch.object(installer, "_active_lsms", return_value=lsms), \
                    patch.object(installer, "_kernel_selinux_mode", return_value=kernel) as read_mode, \
                    patch.object(installer, "_selinux_status_queries",
                                 return_value=(lambda: enabled, getenforce)):
                if expected is None:
                    with self.assertRaises(installer.Blocked):
                        installer._selinux_is_enforcing()
                else:
                    self.assertIs(installer._selinux_is_enforcing(), expected)
                if kernel is None:
                    read_mode.assert_not_called()
                else:
                    read_mode.assert_called_once_with()

    def test_enforce_reads_the_fd_with_matching_root_mount_evidence(self):
        path = self.tmp / "enforce"
        path.write_bytes(b"0")
        info = path.stat()
        device = b"%d:%d" % (os.major(info.st_dev), os.minor(info.st_dev))
        valid = b"17 2 " + device + b" / /sys/fs/selinux rw - selinuxfs selinuxfs rw\n"
        for mountinfo, data, expected in (
                (valid, b"0", 0), (valid, b"1\n", 1),
                (valid, b"", None), (valid, b"0\n1", None), (valid, b"2", None),
                (valid.replace(b" - selinuxfs ", b" - tmpfs "), b"0", None),
                (valid.replace(b" / /sys", b" /enforce /sys"), b"0", None),
                (valid.replace(b"/selinux rw", b"/selinux/enforce rw"), b"0", None),
                (valid.replace(b"17 2 ", b"18 2 "), b"0", None),
                (valid + valid, b"0", None)):
            def proc(name, mode):
                self.assertEqual(mode, "rb")
                if name == "/proc/self/mountinfo":
                    return io.BytesIO(mountinfo)
                prefix = "/proc/self/fdinfo/"
                self.assertTrue(name.startswith(prefix))
                opened = os.fstat(int(name[len(prefix):]))
                self.assertEqual((opened.st_dev, opened.st_ino), (info.st_dev, info.st_ino))
                return io.BytesIO(b"mnt_id:\t17\n")

            with self.subTest(mountinfo=mountinfo, data=data), \
                    patch.object(installer, "_SELINUX_ENFORCE", path), \
                    patch.object(installer, "open", create=True, side_effect=proc):
                path.write_bytes(data)
                if expected is None:
                    with self.assertRaises(installer.Blocked):
                        installer._kernel_selinux_mode()
                else:
                    self.assertEqual(installer._kernel_selinux_mode(), expected)

    def test_permissive_requires_more_than_an_ordinary_enforce_file_or_missing_path(self):
        path = self.tmp / "enforce"
        with patch.object(installer, "_SELINUX_ENFORCE", path), \
                patch.object(installer, "_active_lsms", return_value=[b"selinux"]), \
                patch.object(installer, "_selinux_status_queries", return_value=(lambda: 1, lambda: 0)), \
                patch.object(installer, "verify_updater_polkit_rule_selinux", new=self.real_selinux_verify):
            for present in (False, True):
                with self.subTest(present=present):
                    if present:
                        path.write_bytes(b"0")
                    with self.assertRaises(installer.Blocked):
                        self.write_rule()
                    self.assertFalse(self.target.exists())
                    self.assertEqual(self.publish_calls, [])

    def test_missing_status_evidence_blocks_publish(self):
        for missing in ("_active_lsms", "_selinux_status_queries"):
            with self.subTest(missing=missing), \
                    patch.object(installer, "verify_updater_polkit_rule_selinux",
                                 new=self.real_selinux_verify), \
                    patch.object(installer, "_active_lsms", return_value=[b"apparmor"]), \
                    patch.object(installer, missing, side_effect=FileNotFoundError("unavailable")):
                with self.assertRaises(installer.Blocked):
                    self.write_rule()
                self.assertFalse(self.target.exists())
                self.assertEqual(self.publish_calls, [])

    def test_rollback_preserves_same_bytes_different_inode(self):
        self.write_rule()
        _, identity, pin = self.receipt
        self.assertEqual((self.target.stat().st_dev, self.target.stat().st_ino), identity)
        replacement = self.rules / "replacement"
        replacement.write_bytes(DATA)
        replacement.chmod(0o644)
        replacement.replace(self.target)
        self.assertNotEqual(os.fstat(pin.fileno()).st_ino, self.target.stat().st_ino)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertFalse(self.remove_rule())
        self.assertIn("回滚警告", err.getvalue())
        self.assertEqual(self.target.read_bytes(), DATA)

    def test_rollback_revalidates_captured_entry(self):
        self.write_rule()
        replacement = self.rules / "replacement"
        replacement.write_bytes(DATA)
        replacement.chmod(0o644)
        inode = replacement.stat().st_ino
        rename = os.rename

        def change_before_claim(*args, **kwargs):
            os.replace(str(replacement), str(self.target))
            return rename(*args, **kwargs)

        with patch.object(installer.os, "rename", new=change_before_claim), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertFalse(self.remove_rule())
        self.assertIn("回滚警告", err.getvalue())
        self.assertEqual(self.target.stat().st_ino, inode)
        self.assertEqual(list(self.rules.iterdir()), [self.target])

    def test_unrestorable_entry_preservation_requires_two_directory_syncs(self):
        for fault in (None, "private", "parent"):
            with self.subTest(fault=fault):
                root = self.new_base(str(fault)) / "root"
                rules = self.make_tree(root)
                self.write_rule(root=root)
                events = []

                def sync(fd):
                    parent = rules.stat()
                    opened = os.fstat(fd)
                    kind = "parent" if os.path.samestat(parent, opened) else "private"
                    if kind == "private":
                        [stage] = rules.glob(".pivot-rollback-*")
                        self.assertTrue(os.path.samestat(stage.stat(), opened))
                    events.append(kind)
                    if kind == fault:
                        raise OSError(errno.EIO, "fixture sync failure")
                    os.fsync(fd)

                with patch.object(installer, "_matches_polkit_receipt", side_effect=(True, False)), \
                        patch.object(installer.os, "link", side_effect=FileExistsError(errno.EEXIST, "fixture")), \
                        patch.object(installer, "fsync_updater_polkit_directory", side_effect=sync), \
                        contextlib.redirect_stderr(io.StringIO()) as err:
                    self.assertFalse(self.remove_rule(root=root))
                self.assertEqual(events, ["private", "parent"])
                [saved] = rules.glob(".pivot-rollback-*/rule")
                self.assertEqual(saved.read_bytes(), DATA)
                if fault:
                    self.assertIn("保全尚未持久确认", err.getvalue())
                    self.assertNotIn("请核查保留的", err.getvalue())
                else:
                    self.assertIn("请核查保留的 " + str(saved), err.getvalue())
                    self.assertNotIn("保全尚未持久确认", err.getvalue())

    def test_rollback_directory_sync_failure_never_reports_success(self):
        self.write_rule()
        original = self.rules.stat()
        seen = []

        def fail_parent(fd):
            info = os.fstat(fd)
            if (info.st_dev, info.st_ino) == (original.st_dev, original.st_ino):
                seen.append(self.target.exists())
                raise OSError(errno.EIO, "directory sync failed")
            os.fsync(fd)

        with patch.object(installer, "fsync_updater_polkit_directory", side_effect=fail_parent), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertFalse(self.remove_rule())
        self.assertEqual(seen, [False])
        self.assertIn("回滚警告", err.getvalue())

    def test_hardlink_is_not_deleted(self):
        self.write_rule()
        extra = self.rules / "extra-hardlink"
        os.link(str(self.target), str(extra))
        with contextlib.redirect_stderr(io.StringIO()) as err:
            removed = self.remove_rule()
        self.assertFalse(removed)
        self.assertTrue(self.target.exists())
        self.assertTrue(extra.exists())
        self.assertEqual(self.target.read_bytes(), DATA)
        self.assertEqual(self.target.lstat().st_nlink, 2)
        self.assertIn("回滚警告", err.getvalue())

    def test_different_content_is_not_deleted(self):
        self.write_rule()
        self.target.write_bytes(b"different content\n")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            removed = self.remove_rule()
        self.assertFalse(removed)
        self.assertEqual(self.target.read_bytes(), b"different content\n")
        self.assertIn("回滚警告", err.getvalue())

    def test_matching_file_is_deleted(self):
        self.write_rule()
        with contextlib.redirect_stderr(io.StringIO()) as err:
            removed = self.remove_rule()
        self.assertTrue(removed)
        self.assertFalse(self.target.exists())
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(list(self.rules.iterdir()), [])

    def test_symlink_or_wrong_mode_is_not_deleted(self):
        base = self.new_base("rollback-symlink")
        root = base / "root"
        rules = self.make_tree(root)
        self.write_rule(root=root)
        other = rules / "elsewhere"
        (rules / RULE_NAME).rename(other)
        (rules / RULE_NAME).symlink_to(other)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            removed = self.remove_rule(root=root)
        self.assertFalse(removed)
        self.assertTrue((rules / RULE_NAME).is_symlink())
        self.assertEqual(other.read_bytes(), DATA)
        self.assertIn("回滚警告", err.getvalue())

        base = self.new_base("rollback-mode")
        root = base / "root"
        rules = self.make_tree(root)
        target = rules / RULE_NAME
        self.write_rule(root=root)
        target.chmod(0o664)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            removed = self.remove_rule(root=root)
        self.assertFalse(removed)
        self.assertEqual(target.read_bytes(), DATA)
        self.assertIn("回滚警告", err.getvalue())

    def test_polkitd_0700_directory_rule_is_preserved_on_rollback(self):
        account = self.make_polkitd_directory(self.rules)
        with patch.object(installer.pwd, "getpwnam", return_value=account):
            self.write_rule()
            self.assertEqual(self.target.read_bytes(), DATA)
            with contextlib.redirect_stderr(io.StringIO()) as err:
                removed = self.remove_rule()
        self.assertFalse(removed)
        self.assertEqual(self.target.read_bytes(), DATA)
        self.assertEqual(sorted(entry.name for entry in self.rules.iterdir()), [RULE_NAME])
        self.assertIn("回滚警告", err.getvalue())
        self.assertIn("授权规则可能仍在", err.getvalue())
        self.assertIn("可变目录", err.getvalue())

    def test_rollback_rechecks_directory_chain_and_last_type(self):
        self.write_rule()
        for path in (self.root, self.rules):
            original = stat.S_IMODE(path.lstat().st_mode)
            path.chmod(original | 0o020)
            try:
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    removed = self.remove_rule()
            finally:
                path.chmod(original)
            self.assertFalse(removed)
            self.assertTrue(self.target.exists())
            self.assertEqual(self.target.read_bytes(), DATA)
            self.assertIn("回滚警告", err.getvalue())

    @unittest.skipUnless(sys.platform == "linux" or os.environ.get("PIVOT_REQUIRE_ATOMIC_POLKIT") == "1", "真实 O_TMPFILE/linkat 集成测试仅在 Linux 执行")
    def test_real_anonymous_inode_publish_on_linux(self):
        if os.environ.get("PIVOT_REQUIRE_ATOMIC_POLKIT") != "1":
            self.probe_linux_anonymous_publish()
        self.patch_open.stop()
        self.patch_publish.stop()
        try:
            self.write_rule()
            self.assertEqual(self.target.read_bytes(), DATA)
            info = self.target.lstat()
            self.assertTrue(stat.S_ISREG(info.st_mode))
            self.assertEqual((info.st_uid, info.st_gid), (self.uid, self.gid))
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o644)
            self.assertEqual(info.st_nlink, 1)
            self.assertEqual(sorted(entry.name for entry in self.rules.iterdir()), [RULE_NAME])
            original = self.target.lstat()
            self.assertEqual(self.receipt.identity, (original.st_dev, original.st_ino))
            with self.assertRaises(installer.Blocked) as caught:
                self.write_rule()
            self.assertIn("规则已存在，拒绝覆盖", str(caught.exception))
            after = self.target.lstat()
            self.assertEqual((after.st_dev, after.st_ino, after.st_nlink),
                             (original.st_dev, original.st_ino, original.st_nlink))
            self.assertEqual(self.target.read_bytes(), DATA)
            self.assertEqual(sorted(entry.name for entry in self.rules.iterdir()), [RULE_NAME])
            self.assertTrue(self.remove_rule())
            self.assertFalse(self.target.exists())
        finally:
            self.patch_open.start()
            self.patch_publish.start()

    def probe_linux_anonymous_publish(self):
        import ctypes
        probe_dir_fd = os.open(str(self.rules),
                               os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        probe_fd = None
        try:
            try:
                probe_fd = os.open(".", os.O_RDWR | installer.O_TMPFILE | os.O_CLOEXEC,
                                   0o600, dir_fd=probe_dir_fd)
            except OSError as exc:
                self.skipTest(
                    "当前 Linux 环境或文件系统不支持 O_TMPFILE（{}：{}），"
                    "跳过真实匿名 inode 发布集成测试。".format(exc.errno, exc.strerror))
            try:
                libc = ctypes.CDLL(None, use_errno=True)
                linkat = libc.linkat
                linkat.restype = ctypes.c_int
                linkat.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                                   ctypes.c_char_p, ctypes.c_int]
            except (OSError, AttributeError) as exc:
                self.skipTest(
                    "当前 Linux 环境缺少 libc linkat（{}），"
                    "跳过真实匿名 inode 发布集成测试。".format(exc))
            probe_name = ".pivot-probe-{}".format(os.urandom(6).hex())
            ctypes.set_errno(0)
            result = linkat(probe_fd, b"", probe_dir_fd, os.fsencode(probe_name),
                            installer.AT_EMPTY_PATH)
            if result != 0:
                error = ctypes.get_errno()
                if error in (errno.EPERM, errno.EOPNOTSUPP, errno.ENOSYS,
                             errno.EINVAL, errno.ENOENT):
                    self.skipTest(
                        "当前 Linux 环境不支持 linkat(AT_EMPTY_PATH)（{}：{}），"
                        "跳过真实匿名 inode 发布集成测试。".format(
                            error, os.strerror(error)))
                self.fail("linkat(AT_EMPTY_PATH) 探测失败：{}".format(os.strerror(error)))
            try:
                os.unlink(probe_name, dir_fd=probe_dir_fd)
            except OSError:
                pass
        finally:
            if probe_fd is not None:
                try:
                    os.close(probe_fd)
                except OSError:
                    pass
            try:
                os.close(probe_dir_fd)
            except OSError:
                pass


if __name__ == "__main__":
    unittest.main()
