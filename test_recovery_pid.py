"""恢复文件和临时目录共用的进程检测，无需启动窗口。"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from editor import EditorMixin


def running(owner):
    return EditorMixin.recovery_owner_running(None, Path(f"{owner}-check.json"))


class RecoveryOwnerTests(unittest.TestCase):
    def test_current_process(self):
        self.assertTrue(running(os.getpid()))

    def test_invalid_owner_is_protected(self):
        for owner in ("", "0", "-1", "01", "abc", "4294967296", "9" * 5000):
            with self.subTest(owner=owner[:12]):
                self.assertTrue(running(owner))

    def test_unsigned_pid_cannot_be_local(self):
        if os.name != "nt":
            self.assertFalse(running(4294967295))
            return
        # Windows CI 只模拟 POSIX 的系统调用，仍执行真实的异常处理逻辑。
        with patch("editor.os") as posix:
            posix.name = "posix"
            posix.kill.side_effect = OverflowError
            self.assertFalse(running(4294967295))
            posix.kill.assert_called_once_with(4294967295, 0)

    def test_failed_probe(self):
        for error, keep in ((ProcessLookupError, False), (PermissionError, True), (OSError, True)):
            with self.subTest(error=error), patch("editor.os") as posix:
                posix.name = "posix"
                posix.kill.side_effect = error
                self.assertEqual(running(123), keep)
                posix.kill.assert_called_once_with(123, 0)

    def test_cleanup_preserves_live_and_unknown_owners(self):
        from frontend.server import clean_orphan_temp

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for owner in (os.getpid(), "0", "4294967296", "001"):
                (root / f"subfx-v07-proxy-{owner}-test").mkdir()
            before = set(root.iterdir())
            clean_orphan_temp(root)
            self.assertEqual(set(root.iterdir()), before)

    def test_windows_open_process_errors(self):
        kernel = Mock()
        kernel.OpenProcess.return_value = 0
        with patch("editor.os") as platform, patch("ctypes.windll", create=True) as dll:
            platform.name = "nt"
            dll.kernel32 = kernel
            for code, keep in ((87, False), (5, True), (8, True)):
                kernel.GetLastError.return_value = code
                self.assertEqual(running(4294967295), keep)
                kernel.OpenProcess.assert_called_with(0x1000, False, 4294967295)
