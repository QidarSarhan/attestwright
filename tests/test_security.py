"""File boundary tests using synthetic inputs."""

import hashlib
import importlib.util
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "skills/attestwright/scripts/attestwright.py"
SPEC = importlib.util.spec_from_file_location("attestwright", SCRIPT)
aw = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(aw)


class FileBoundaryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.sandbox = Path(temp.name).resolve(strict=True)
        self.root = self.sandbox / "root"
        self.root.mkdir()
        self.source = self.root / "input"
        self.source.write_bytes(b"a\r\n\xff")

    def test_read_preserves_raw_bytes_at_limit(self):
        self.assertEqual(aw.read_bounded(self.root, "input", 4), b"a\r\n\xff")

    def test_empty_file_at_zero_limit(self):
        aw.write_new(self.root, "empty", b"", 0)
        self.assertEqual(aw.read_bounded(self.root, "empty", 0), b"")

    def test_read_rejects_oversize_and_caps_reads_if_file_grows(self):
        with self.assertRaisesRegex(aw.FileBoundaryError, "byte limit"):
            aw.read_bounded(self.root, "input", 3)
        with mock.patch.object(aw.os, "read", return_value=b"abcde") as read:
            with self.assertRaisesRegex(aw.FileBoundaryError, "byte limit"):
                aw.read_bounded(self.root, "input", 4)
        self.assertEqual(read.call_args.args[1], 5)

    def test_missing_and_directory_inputs(self):
        (self.root / "folder").mkdir()
        for name in ("missing", "folder", "input/child"):
            with self.subTest(name=name), self.assertRaises(aw.FileBoundaryError):
                aw.read_bounded(self.root, name, 16)

    def test_invalid_paths_are_rejected_before_lookup(self):
        paths = (
            "", ".", "..", "../outside", "a/../outside", "a/./b", "/input",
            "a//b", "a/", "C:/input", "C:input", "//server/share",
            r"\\?\C:\input", r"a\input", "input:stream", "a\x00b", "a\x85b",
            'a<b', 'a>b', 'a"b', "a|b", "a?b", "a*b", "a ", "a.",
            "CON", "nul.txt", "CoM¹.log", "LPT2 .txt", "CONOUT$", "\ud800",
        )
        with mock.patch.object(aw.Path, "lstat") as lookup:
            for name in paths:
                with self.subTest(name=name):
                    with self.assertRaisesRegex(aw.FileBoundaryError, "relative path"):
                        aw.read_bounded(self.root, name, 16)
                    with self.assertRaisesRegex(aw.FileBoundaryError, "relative path"):
                        aw.write_new(self.root, name, b"", 16)
        lookup.assert_not_called()

    def test_relative_path_caps_use_utf8_bytes_and_component_count(self):
        component = "é" * 127 + "a"
        at_limit = "/".join([component] * 3 + [component[:-1], "a"])
        self.assertEqual(len(at_limit.encode("utf-8")), 1024)
        self.assertEqual(aw._relative_parts(component), [component])
        self.assertEqual(len(aw._relative_parts("/".join(["a"] * 32))), 32)
        self.assertEqual(len(aw._relative_parts(at_limit)), 5)
        for name in ("é" * 128, "/".join(["a"] * 33), at_limit + "a"):
            with self.subTest(name=name), self.assertRaises(aw.FileBoundaryError):
                aw._relative_parts(name)

    def test_creates_nested_destination_and_rejects_collision(self):
        (self.root / "folder").mkdir()
        target = self.root / "folder" / "new"
        aw.write_new(self.root, "folder/new", b"raw", 3)
        self.assertEqual(target.read_bytes(), b"raw")
        with self.assertRaises(aw.FileBoundaryError):
            aw.write_new(self.root, "folder/new", b"replacement", 16)
        self.assertEqual(target.read_bytes(), b"raw")

    def test_rejects_over_limit_output_without_creating_file(self):
        with self.assertRaisesRegex(aw.FileBoundaryError, "byte limit"):
            aw.write_new(self.root, "new", b"123", 2)
        self.assertFalse((self.root / "new").exists())

    def test_short_writes_complete(self):
        real_write = os.write
        with mock.patch.object(aw.os, "write", side_effect=lambda fd, data: real_write(fd, data[:1])):
            aw.write_new(self.root, "new", b"123", 3)
        self.assertEqual((self.root / "new").read_bytes(), b"123")

    def test_partial_write_failure_removes_only_new_output(self):
        real_write = os.write

        def fail_after_first_byte(fd, data):
            if len(data) == 3:
                return real_write(fd, data[:1])
            raise OSError("synthetic write failure")

        with mock.patch.object(aw.os, "write", side_effect=fail_after_first_byte):
            with self.assertRaises(aw.FileBoundaryError):
                aw.write_new(self.root, "new", b"123", 3)
        self.assertFalse((self.root / "new").exists())
        self.assertEqual(self.source.read_bytes(), b"a\r\n\xff")

    def test_cleanup_preserves_replacement_at_staging_path(self):
        target = self.root / ".attestwright-fixed"
        real_close = os.close

        def replace_after_close(fd):
            real_close(fd)
            if not (self.root / "original").exists():
                target.rename(self.root / "original")
                target.write_bytes(b"replacement")

        with mock.patch.object(aw.secrets, "token_hex", return_value="fixed"), mock.patch.object(
                aw.os, "write", return_value=0):
            with mock.patch.object(aw.os, "close", side_effect=replace_after_close):
                with self.assertRaisesRegex(aw.FileBoundaryError, "safely remove"):
                    aw.write_new(self.root, "new", b"x", 1)
        self.assertEqual(target.read_bytes(), b"replacement")

    def test_partial_bytes_are_private_and_competing_output_wins(self):
        target = self.root / "new"
        write = os.write

        def compete(fd, data):
            written = write(fd, data[:1])
            if len(data) == 3:
                self.assertFalse(target.exists())
                target.write_bytes(b"other writer")
            return written

        with mock.patch.object(aw.os, "write", side_effect=compete):
            with self.assertRaises(aw.FileBoundaryError):
                aw.write_new(self.root, "new", b"abc", 3)
        self.assertEqual(target.read_bytes(), b"other writer")
        self.assertEqual(list(self.root.glob(".attestwright-*")), [])

    def test_read_rejects_different_opened_file_before_reading(self):
        alternate = self.root / "alternate"
        alternate.write_bytes(b"other")
        real_open = os.open
        with mock.patch.object(aw.os, "open", side_effect=lambda path, flags: real_open(alternate, flags)):
            with mock.patch.object(aw.os, "read") as read:
                with self.assertRaisesRegex(aw.FileBoundaryError, "identity changed"):
                    aw.read_bounded(self.root, "input", 16)
        read.assert_not_called()

    def test_hard_links_are_rejected(self):
        try:
            os.link(self.source, self.root / "alias")
        except (NotImplementedError, OSError) as error:
            self.skipTest(f"Hard links unavailable: {error}")
        for name in ("input", "alias"):
            with self.subTest(name=name):
                with self.assertRaises(aw.FileBoundaryError):
                    aw.read_bounded(self.root, name, 16)
                with self.assertRaises(aw.FileBoundaryError):
                    aw.write_new(self.root, name, b"x", 1)
        self.assertEqual(self.source.read_bytes(), b"a\r\n\xff")

    def test_symlink_leaf_directory_and_root_are_rejected(self):
        link = self.root / "link"
        outside = self.sandbox / "outside"
        outside.mkdir()
        directory_link = self.root / "directory-link"
        try:
            link.symlink_to(self.source)
            directory_link.symlink_to(outside, target_is_directory=True)
        except (NotImplementedError, OSError) as error:
            self.skipTest(f"Symbolic links unavailable: {error}")
        for root, name in ((self.root, "link"), (self.root, "directory-link/new"), (directory_link, "new")):
            with self.subTest(root=root, name=name):
                with self.assertRaises(aw.FileBoundaryError):
                    aw.read_bounded(root, name, 16)
                with self.assertRaises(aw.FileBoundaryError):
                    aw.write_new(root, name, b"x", 1)
        self.assertFalse((outside / "new").exists())

    def test_directory_link_read_is_rejected_even_with_existing_leaf(self):
        outside = self.sandbox / "outside"
        outside.mkdir()
        (outside / "present").write_bytes(b"outside content")
        directory_link = self.root / "directory-link"
        try:
            directory_link.symlink_to(outside, target_is_directory=True)
        except (NotImplementedError, OSError) as error:
            self.skipTest(f"Symbolic links unavailable: {error}")
        for root, name in ((self.root, "directory-link/present"), (directory_link, "present")):
            with self.subTest(root=root, name=name):
                with self.assertRaises(aw.FileBoundaryError):
                    aw.read_bounded(root, name, 16)
        self.assertEqual((outside / "present").read_bytes(), b"outside content")

    def test_read_uses_a_single_buffer_and_reports_allocation_failure(self):
        with mock.patch.object(aw, "bytes", create=True) as no_bytes:
            data = aw.read_bounded(self.root, "input", 4)
        no_bytes.assert_not_called()
        self.assertEqual(data, b"a\r\n\xff")
        with mock.patch.object(aw.os, "read", side_effect=MemoryError):
            with self.assertRaises(aw.FileBoundaryError):
                aw.read_bounded(self.root, "input", 4)
        with mock.patch.object(aw.os, "read", return_value=b""):
            with self.assertRaisesRegex(aw.FileBoundaryError, "changed"):
                aw.read_bounded(self.root, "input", 4)
        with mock.patch.object(aw, "bytearray", side_effect=MemoryError, create=True):
            with self.assertRaises(aw.FileBoundaryError):
                aw.read_bounded(self.root, "input", 4)

    def test_digest_rejects_short_read_even_if_metadata_is_unchanged(self):
        with mock.patch.object(aw.os, "read", side_effect=[b"a", b""]):
            with self.assertRaisesRegex(aw.FileBoundaryError, "changed"):
                aw._artifact_digest(self.root, "input")

    def test_same_size_edit_before_eof_invalidates_digest(self):
        read = os.read

        def edit(fd, size):
            chunk = read(fd, size)
            if chunk:
                self.source.write_bytes(b"edit")
                os.utime(self.source, (1000000000, 1000000000))
            return chunk

        with mock.patch.object(aw.os, "read", side_effect=edit):
            with self.assertRaisesRegex(aw.FileBoundaryError, "changed"):
                aw._artifact_digest(self.root, "input")

    def test_digest_rechecks_ancestors_at_eof(self):
        with mock.patch.object(aw, "_ancestor_identities", side_effect=[[1], [1], [2]]):
            with self.assertRaisesRegex(aw.FileBoundaryError, "changed"):
                aw._artifact_digest(self.root, "input")

    def test_artifact_digest_streams_without_a_payload_buffer(self):
        data = b"x" * 65_536 + b"tail"
        self.source.write_bytes(data)
        with mock.patch.object(aw, "ARTIFACT_LIMIT", len(data)):
            with mock.patch.object(aw, "bytearray", side_effect=MemoryError, create=True):
                self.assertEqual(aw._artifact_digest(self.root, "input"), hashlib.sha256(data).hexdigest())
        with mock.patch.object(aw, "ARTIFACT_LIMIT", len(data) - 1):
            with self.assertRaisesRegex(aw.FileBoundaryError, "byte limit"):
                aw._artifact_digest(self.root, "input")

    def test_write_reports_allocation_failure_and_removes_partial_output(self):
        with mock.patch.object(aw.os, "write", side_effect=MemoryError):
            with self.assertRaises(aw.FileBoundaryError):
                aw.write_new(self.root, "new", b"data", 4)
        self.assertFalse((self.root / "new").exists())

    def test_parent_replacement_is_detected_and_cleaned_up(self):
        folder = self.root / "folder"
        folder.mkdir()
        outside = self.sandbox / "outside"
        outside.mkdir()
        real_open = os.open

        replacement = self.root / "replacement"
        try:
            replacement.symlink_to(outside, target_is_directory=True)
        except (NotImplementedError, OSError) as error:
            self.skipTest(f"Symbolic links unavailable: {error}")

        def swap_parent(path, flags, *args, **kwargs):
            if not flags & os.O_CREAT:
                return real_open(path, flags, *args, **kwargs)
            folder.rename(self.root / "original")
            replacement.rename(folder)
            fd = real_open(path, flags, *args, **kwargs)
            if aw._PIN_OUTPUT_PARENT:
                self.assertFalse((outside / "new").exists())
            return fd

        with mock.patch.object(aw.os, "open", side_effect=swap_parent):
            with self.assertRaises(aw.FileBoundaryError):
                aw.write_new(self.root, "folder/new", b"x", 1)
        self.assertFalse((outside / "new").exists())
        self.assertTrue((self.root / "original").is_dir())
        self.assertFalse((self.root / "original/new").exists())

    def test_reparse_point_rejected_even_if_reported_as_directory(self):
        info = SimpleNamespace(
            st_mode=stat.S_IFDIR, st_ino=1,
            st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT,
        )
        with self.assertRaises(aw.FileBoundaryError):
            aw._check_type(info, stat.S_ISDIR)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO creation unavailable")
    def test_fifo_is_rejected_before_open(self):
        os.mkfifo(self.root / "pipe")
        with mock.patch.object(aw.os, "open") as open_file:
            with self.assertRaises(aw.FileBoundaryError):
                aw.read_bounded(self.root, "pipe", 16)
        open_file.assert_not_called()
