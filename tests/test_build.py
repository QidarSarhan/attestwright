"""Exercise package generation from an isolated copy of the source tree."""

import base64
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile


ROOT = Path(__file__).resolve().parents[1]
SKILL = Path("skills/attestwright")
BUNDLE = "attestwright-skill.zip"
DEMO_FILES = {
    "artifact.txt", "bundle.dsse", "junit.xml", "public.pem",
    "release.attested.md", "release.md", "release.tampered.md",
}


class BuildTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name).resolve(strict=True)
        self.root = self.workspace / "source"
        self.root.mkdir()
        shutil.copytree(ROOT / SKILL, self.root / SKILL, ignore=shutil.ignore_patterns(
            "__pycache__", "*.pyc",
        ))
        (self.root / "tools").mkdir()
        (self.root / "docs").mkdir()
        for file in ("product.json", "CHANGELOG.md", "tools/build.py", "docs/README.ar.md.in"):
            shutil.copyfile(ROOT / file, self.root / file)
        self.dist = self.root / "dist"

    def builder(self):
        spec = importlib.util.spec_from_file_location("builder", self.root / "tools/build.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_publish_failure_restores_previous_pair(self):
        original = self.build()
        checksum = (self.dist / "SHA256SUMS").read_bytes()
        builder = self.builder()
        replace = os.replace

        def fail_install(source, target):
            if Path(source).name == "next":
                self.assertFalse(self.dist.exists())
                self.assertEqual((Path(source) / BUNDLE).read_bytes(), b"new")
                self.assertEqual((Path(source) / "SHA256SUMS").read_bytes(), b"new sum")
                raise OSError("interrupted publication")
            return replace(source, target)

        with mock.patch.object(builder.os, "replace", side_effect=fail_install):
            with self.assertRaisesRegex(OSError, "interrupted publication"):
                builder.publish_dist({BUNDLE: b"new", "SHA256SUMS": b"new sum"})
        self.assertEqual((self.dist / BUNDLE).read_bytes(), original)
        self.assertEqual((self.dist / "SHA256SUMS").read_bytes(), checksum)
        self.assertFalse((self.root / ".attestwright-build").exists())

    def test_directory_swap_never_cleans_an_outside_target(self):
        self.dist.mkdir()
        outside = self.workspace / "outside"
        outside.mkdir()
        (outside / BUNDLE).write_bytes(b"keep")
        link = self.root / "replacement"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (NotImplementedError, OSError) as error:
            self.skipTest(f"directory links unavailable ({type(error).__name__})")
        builder = self.builder()
        replace = os.replace

        def swap(source, target):
            if source == self.dist:
                self.dist.rename(self.root / "original")
                link.rename(self.dist)
            return replace(source, target)

        with mock.patch.object(builder.os, "replace", side_effect=swap):
            with self.assertRaises(builder.BuildError):
                builder.publish_dist({BUNDLE: b"new", "SHA256SUMS": b"new sum"})
        self.assertEqual((outside / BUNDLE).read_bytes(), b"keep")
        self.assertFalse((outside / "SHA256SUMS").exists())

    def test_publish_refuses_competing_writer_and_unrelated_data(self):
        lock = self.root / ".attestwright-build"
        lock.mkdir()
        self.assertEqual(self.run_build("--dist").returncode, 1)
        self.assertFalse(self.dist.exists())
        lock.rmdir()
        self.dist.mkdir()
        sentinel = self.dist / "other"
        sentinel.write_bytes(b"keep")
        self.assertEqual(self.run_build("--dist").returncode, 1)
        self.assertEqual(sentinel.read_bytes(), b"keep")

    def test_oversize_source_reports_limit(self):
        (self.root / "product.json").write_bytes(b"x" * 2097153)
        result = self.run_build("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("exceeds 2097152 bytes", result.stderr)

    def test_source_change_at_eof_is_rejected(self):
        builder = self.builder()
        source = self.root / "product.json"
        original = os.fstat
        calls = []

        def change_on_second_stat(fd):
            calls.append(fd)
            if len(calls) == 2:
                os.utime(source, (1000000000, 1000000000))
            return original(fd)

        with mock.patch.object(builder.os, "fstat", side_effect=change_on_second_stat):
            with self.assertRaisesRegex(builder.BuildError, "changed while reading"):
                builder.read_source(Path("product.json"))

    def test_default_build_generates_arabic_readme_and_check_is_read_only(self):
        target = self.root / "README.ar.md"
        self.assertEqual(self.run_build("--check").returncode, 0)
        self.assertFalse(target.exists())
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_bytes(), (self.root / "docs/README.ar.md.in").read_bytes())

    def run_build(self, *args):
        return subprocess.run(
            [sys.executable, "-I", str(self.root / "tools/build.py"), *args],
            cwd=self.workspace, capture_output=True, encoding="utf-8", timeout=30,
            check=False,
        )

    def build(self):
        result = self.run_build("--dist")
        self.assertEqual(result.returncode, 0, result.stderr)
        return (self.dist / BUNDLE).read_bytes()

    def test_check_is_read_only_and_rejects_metadata_drift(self):
        result = self.run_build("--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.dist.exists())

        agent = self.root / SKILL / "agents/openai.yaml"
        agent.write_bytes(agent.read_bytes().replace(b"invocation: false", b"invocation: true"))
        for args in (("--check",), ("--dist",)):
            with self.subTest(args=args):
                result = self.run_build(*args)
                self.assertEqual(result.returncode, 1)
                self.assertIn("agents/openai.yaml metadata drift", result.stderr)
                self.assertFalse(self.dist.exists())

    def test_package_modes_compile_runtime_without_executing_it(self):
        script = self.root / SKILL / "scripts/attestwright.py"
        original = script.read_bytes()
        for mode in ("--check", "--dist"):
            with self.subTest(mode=mode):
                marker = self.workspace / (mode[2:] + ".txt")
                script.write_bytes(original + (
                    f"\nfrom pathlib import Path\nPath({str(marker)!r}).write_bytes(b'ran')\n"
                ).encode("utf-8"))
                result = self.run_build(mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(marker.exists())

        script.write_bytes(original + b"\ndef broken(\n")
        result = self.run_build("--check")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "build: runtime script could not be validated\n")

    def test_rejects_duplicate_top_level_skill_keys(self):
        skill = self.root / SKILL / "SKILL.md"
        original = skill.read_bytes()
        for first, duplicate in (
            (b"name: attestwright", b"name: other"),
            (b"license: Apache-2.0", b"license : MIT"),
            (b"metadata:", b"description: repeated"),
        ):
            for mode in ("--check", "--dist"):
                with self.subTest(duplicate=duplicate, mode=mode):
                    skill.write_bytes(original.replace(first, duplicate + b"\n" + first, 1))
                    result = self.run_build(mode)
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stderr, "build: SKILL.md metadata drift\n")
                    self.assertFalse(self.dist.exists())

    def test_rejects_invalid_yaml_front_matter(self):
        skill = self.root / SKILL / "SKILL.md"
        original = skill.read_bytes()
        for prefix, invalid in (
            (b"description:", b"description: [unterminated"),
            (b"  author:", b'  author: "unterminated'),
        ):
            line = next(line for line in original.splitlines(keepends=True) if line.startswith(prefix))
            for mode in ("--check", "--dist"):
                with self.subTest(prefix=prefix, mode=mode):
                    skill.write_bytes(original.replace(line, invalid + b"\n", 1))
                    result = self.run_build(mode)
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stderr, "build: SKILL.md metadata drift\n")
                    self.assertFalse(self.dist.exists())

    def test_repeatable_zip_and_sha256sums(self):
        original = self.build()
        expected = f"{hashlib.sha256(original).hexdigest()}  {BUNDLE}\n".encode("ascii")
        self.assertEqual((self.dist / "SHA256SUMS").read_bytes(), expected)
        os.utime(self.root / SKILL / "SKILL.md", (1_000_000_000, 1_000_000_000))
        self.assertEqual(self.build(), original)
        self.assertEqual((self.dist / "SHA256SUMS").read_bytes(), expected)

    def test_exact_layout_fixture_bytes_and_zip_metadata(self):
        expected = {
            "SKILL.md", "agents/openai.yaml", "references/input-format.md",
            "references/limits.md", "scripts/attestwright.py",
        } | {f"assets/demo/{name}" for name in DEMO_FILES}
        with zipfile.ZipFile(io.BytesIO(self.build())) as archive:
            self.assertEqual(archive.namelist(), sorted(f"attestwright/{name}" for name in expected))
            self.assertIsNone(archive.testzip())
            for name in expected:
                entry = archive.getinfo(f"attestwright/{name}")
                self.assertEqual(archive.read(entry), (self.root / SKILL / name).read_bytes())
                self.assertEqual(entry.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(entry.create_system, 3)
                mode = 0o755 if name.startswith("scripts/") else 0o644
                self.assertEqual(entry.external_attr >> 16, 0o100000 | mode)

    def test_unlisted_workspace_and_skill_files_are_excluded(self):
        for relative in (Path(".env"), Path("tools/notes.txt"), SKILL / "assets/demo/local.key"):
            (self.root / relative).write_bytes(b"synthetic exclusion sentinel")
        with zipfile.ZipFile(io.BytesIO(self.build())) as archive:
            for name in archive.namelist():
                self.assertNotIn(b"synthetic exclusion sentinel", archive.read(name))

    def test_private_key_marker_in_allowlisted_input_blocks_package(self):
        fixture = self.root / SKILL / "assets/demo/public.pem"
        fixture.write_bytes(b"-----BEGIN PRIVATE KEY-----\nSynthetic sentinel only\n")
        result = self.run_build("--dist")
        self.assertEqual(result.returncode, 1)
        self.assertIn("private key marker", result.stderr)
        self.assertFalse(self.dist.exists())

    def test_deeply_nested_manifest_is_rejected_without_traceback(self):
        deep = "[" * 4000 + "]" * 4000
        (self.root / "product.json").write_text(
            '{"name":"attestwright","nested":' + deep + "}", encoding="utf-8",
        )
        for args in (("--check",), ("--dist",)):
            with self.subTest(args=args):
                result = self.run_build(*args)
                self.assertEqual(result.returncode, 1)
                self.assertIn("product manifest", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertFalse(self.dist.exists())

    def test_demo_public_key_format_is_validated(self):
        (self.root / SKILL / "assets/demo/public.pem").write_bytes(b"synthetic not a key\n")
        for args in (("--check",), ("--dist",)):
            with self.subTest(args=args):
                result = self.run_build(*args)
                self.assertEqual(result.returncode, 1)
                self.assertIn("invalid demo", result.stderr)
                self.assertFalse(self.dist.exists())

    def test_demo_relationships_are_validated(self):
        (self.root / SKILL / "assets/demo/artifact.txt").write_bytes(b"different artifact\n")
        result = self.run_build("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("invalid demo", result.stderr)

    def test_demo_rejects_a_different_well_formed_public_key(self):
        pem = self.root / SKILL / "assets/demo/public.pem"
        lines = pem.read_bytes().splitlines()
        der = base64.b64decode(lines[1], validate=True)
        # Use the RFC 8032 probe's public key with the same Ed25519 wrapper.
        alternate = bytes.fromhex(
            "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c"
        )
        lines[1] = base64.b64encode(der[:-32] + alternate)
        pem.write_bytes(b"\n".join(lines) + b"\n")
        for mode in ("--check", "--dist"):
            with self.subTest(mode=mode):
                result = self.run_build(mode)
                self.assertEqual(result.returncode, 1)
                self.assertIn("invalid demo fixture public.pem", result.stderr)
                self.assertFalse(self.dist.exists())

    def test_version_line_outside_metadata_mapping_is_rejected(self):
        skill = self.root / SKILL / "SKILL.md"
        original = skill.read_text(encoding="utf-8")
        moved = original.replace(
            'metadata:\n  version: "0.1.0"\n',
            'unrelated:\n  version: "0.1.0"\nmetadata:\n',
        )
        self.assertNotEqual(moved, original)
        skill.write_text(moved, encoding="utf-8")
        result = self.run_build("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("SKILL.md metadata drift", result.stderr)

    def test_required_fixture_cannot_be_omitted(self):
        (self.root / SKILL / "assets/demo/bundle.dsse").unlink()
        result = self.run_build("--check")
        self.assertEqual(result.returncode, 1)
        self.assertFalse(self.dist.exists())

    def test_linked_output_is_rejected_without_changing_its_target(self):
        self.dist.mkdir()
        target = self.workspace / "existing.txt"
        target.write_bytes(b"keep")
        try:
            os.link(target, self.dist / "SHA256SUMS")
        except (NotImplementedError, OSError) as error:
            self.skipTest(f"hard links unavailable ({type(error).__name__})")
        result = self.run_build("--dist")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(target.read_bytes(), b"keep")
        self.assertFalse((self.dist / BUNDLE).exists())

    @unittest.skipUnless(os.environ.get("ATTESTWRIGHT_TEST_OPENSSL"), "trusted OpenSSL not selected")
    def test_extracted_demo_runs_both_stages(self):
        installed = self.workspace / "installed"
        with zipfile.ZipFile(io.BytesIO(self.build())) as archive:
            archive.extractall(installed)
        script = installed / "attestwright/scripts/attestwright.py"
        openssl = os.environ["ATTESTWRIGHT_TEST_OPENSSL"]
        for stage, code, status, reason in (
            ("intact", 0, "VERIFIED", None),
            ("tampered", 1, "TAMPERED", "CLAIM_DIGEST_MISMATCH"),
        ):
            with self.subTest(stage=stage):
                result = subprocess.run(
                    [sys.executable, "-I", str(script), "demo", "--openssl", openssl,
                     "--stage", stage, "--format", "json"],
                    cwd=self.workspace, capture_output=True, encoding="utf-8", timeout=30,
                    check=False,
                )
                self.assertEqual(result.returncode, code, result.stderr)
                payload = json.loads(result.stdout)
                self.assertEqual(payload["status"], status)
                if reason is not None:
                    self.assertEqual(payload["reason"], reason)
