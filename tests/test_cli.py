"""Exercise the public CLI using synthetic inputs."""

import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "attestwright"
SCRIPT = SKILL / "scripts" / "attestwright.py"
DEMO = SKILL / "assets" / "demo"
OPENSSL = os.environ.get("ATTESTWRIGHT_TEST_OPENSSL")


class CliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve(strict=True) / "demo"
        shutil.copytree(DEMO, self.root)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), *args],
            cwd=self.root, input="unused stdin", capture_output=True,
            encoding="utf-8", timeout=30, check=False,
        )

    def verify(self, claims, *extra, skill=False, claim_id="demo-test", openssl="unused"):
        command = ("skill", "verify") if skill else ("verify",)
        return self.cli(
            *command, "--root", str(self.root), "--claims-file" if skill else "--claims",
            claims, "--claim-id", claim_id, "--artifact", "artifact.txt",
            "--pubkey", "public.pem", "--openssl", openssl, *extra,
        )

    def test_help_and_version(self):
        help_result = self.cli("--help")
        self.assertEqual(help_result.returncode, 0)
        for command in ("collect", "embed", "verify", "skill", "demo"):
            self.assertIn(command, help_result.stdout)
        version = self.cli("--version")
        self.assertEqual((version.returncode, version.stdout), (0, "attestwright 0.1.0\n"))

    def test_usage_error_has_no_result(self):
        result = self.cli("skill", "verify", "--claims", "release.md")
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("usage:", result.stderr)

    def test_unknown_option_diagnostic_is_bounded(self):
        unknown = "--bad\nINJECTED" + "a" * 600
        result = self.verify("release.md", unknown)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        diagnostics = result.stderr.splitlines(keepends=True)
        self.assertIn(r"--bad\nINJECTED", diagnostics[-1])
        self.assertNotIn("\nINJECTED", result.stderr)
        self.assertLessEqual(len(diagnostics[-1].encode("utf-8")), 512)

    def test_fixture_setup_resolves_a_linked_temp_root(self):
        alias = self.root / "linked-temp"
        actual = self.root / "actual-temp"
        actual.mkdir()
        try:
            alias.symlink_to(actual, target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"Symbolic links unavailable: {error}")
        fixture = CliTests("test_verify_missing_evidence_text")
        self.addCleanup(fixture.doCleanups)
        with mock.patch.object(tempfile, "tempdir", str(alias)):
            fixture.setUp()
        fixture.test_verify_missing_evidence_text()

    def test_verify_missing_evidence_text(self):
        result = self.verify("release.md")
        self.assertEqual((result.returncode, result.stderr), (1, ""))
        self.assertEqual(result.stdout, "MISSING EVIDENCE_MISSING (claim demo-test)\n")

    def test_skill_missing_claim_json(self):
        result = self.verify("release.md", skill=True, claim_id="absent")
        self.assertEqual((result.returncode, result.stderr), (1, ""))
        self.assertEqual(json.loads(result.stdout), {
            "schema_version": 1, "claim_id": "absent", "status": "MISSING",
            "reason": "CLAIM_MISSING", "evidence_summary": None,
            "checks": dict.fromkeys((
                "signature", "schema", "claim_id", "claim_digest", "artifact_digest", "policy",
            )),
        })

    def test_oversize_claims_report_byte_limit_and_exit_two(self):
        (self.root / "large.md").write_bytes(b"x" * 1048577)
        result = self.verify("large.md", "--format", "json")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["reason"], "INPUT_BYTE_LIMIT_EXCEEDED")
        result = self.cli("embed", "--root", str(self.root), "--claims", "large.md",
                          "--claim-id", "demo-test", "--bundle", "bundle.dsse", "--out", "out")
        self.assertEqual(result.returncode, 2)
        self.assertIn("byte limit", result.stderr)
        self.assertFalse((self.root / "out").exists())

    def test_traversal_error_keeps_structured_result(self):
        result = self.verify("../outside.md", "--format", "json")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr, "attestwright: INVALID_INPUT\n")
        self.assertEqual(json.loads(result.stdout)["status"], "ERROR")
        self.assertEqual(json.loads(result.stdout)["reason"], "INVALID_INPUT")

    def test_stdout_and_stderr_use_lf(self):
        result = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), "verify", "--root", str(self.root),
             "--claims", "../outside.md", "--claim-id", "demo-test",
             "--artifact", "artifact.txt", "--pubkey", "public.pem", "--openssl", "unused",
             "--format", "json"],
            cwd=self.root, capture_output=True, timeout=30, check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stdout.endswith(b"\n"))
        self.assertNotIn(b"\r", result.stdout)
        self.assertEqual(result.stderr, b"attestwright: INVALID_INPUT\n")

    @unittest.skipUnless(Path("/dev/full").exists(), "/dev/full unavailable")
    def test_failed_stdout_write_or_flush_has_controlled_exit(self):
        (self.root / "plain.md").write_bytes(b"plain text\n")
        for flags in ((), ("-u",)):
            with self.subTest(flags=flags), open("/dev/full", "wb") as stdout:
                result = subprocess.run(
                    [sys.executable, "-I", *flags, str(SCRIPT), "verify",
                     "--root", str(self.root), "--claims", "plain.md",
                     "--claim-id", "demo-test", "--artifact", "artifact.txt",
                     "--pubkey", "public.pem", "--openssl", "unused", "--format", "json"],
                    cwd=self.root, stdout=stdout, stderr=subprocess.PIPE, timeout=5,
                    check=False,
                )
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stderr, b"attestwright: RESULT_OUTPUT_ERROR\n")

    def test_invalid_claim_id_does_not_echo_controls(self):
        result = self.verify("release.md", skill=True, claim_id="bad\nclaim")
        self.assertEqual(result.returncode, 2)
        self.assertIsNone(json.loads(result.stdout)["claim_id"])
        self.assertNotIn("bad", result.stdout + result.stderr)

    def test_unavailable_verifier_returns_error(self):
        result = self.verify("release.attested.md", "--format", "json")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["reason"], "VERIFIER_ERROR")

    def test_collect_and_embed_match_signed_fixture(self):
        common = ("--root", str(self.root), "--claims", "release.md", "--claim-id", "demo-test")
        collected = self.cli(
            "collect", *common, "--input", "junit.xml", "--artifact", "artifact.txt",
            "--subject-name", "demo-artifact", "--out", "statement.json",
        )
        self.assertEqual((collected.returncode, collected.stdout, collected.stderr), (0, "", ""))
        bundle = json.loads((self.root / "bundle.dsse").read_bytes())
        self.assertEqual((self.root / "statement.json").read_bytes(), base64.b64decode(bundle["payload"]))
        embed_args = ("embed", *common, "--bundle", "bundle.dsse", "--out", "embedded.md")
        embedded = self.cli(*embed_args)
        self.assertEqual((embedded.returncode, embedded.stdout, embedded.stderr), (0, "", ""))
        expected = (self.root / "release.attested.md").read_bytes()
        self.assertEqual((self.root / "embedded.md").read_bytes(), expected)
        self.assertEqual(self.cli(*embed_args).returncode, 2)
        self.assertEqual((self.root / "embedded.md").read_bytes(), expected)

    @unittest.skipUnless(OPENSSL, "Set ATTESTWRIGHT_TEST_OPENSSL to a trusted absolute path")
    def test_demo_stages_formats_and_immutability(self):
        before = {path.name: path.read_bytes() for path in DEMO.iterdir()}
        expected_output = (ROOT / "docs" / "demo" / "attestwright-output.txt").read_text(
            encoding="utf-8",
        ).strip().split("\n\n")
        for stage, code, status, reason, documented in (
            ("intact", 0, "VERIFIED", "VERIFIED", expected_output[1]),
            ("tampered", 1, "TAMPERED", "CLAIM_DIGEST_MISMATCH", expected_output[2]),
        ):
            with self.subTest(stage=stage):
                args = ("demo", "--openssl", OPENSSL, "--stage", stage)
                rendered = self.cli(*args)
                self.assertEqual((rendered.returncode, rendered.stderr), (code, ""))
                self.assertEqual(rendered.stdout.splitlines(), documented.splitlines()[1:])
                structured = self.cli(*args, "--format", "json")
                self.assertEqual((structured.returncode, structured.stderr), (code, "Synthetic demo\n"))
                result = json.loads(structured.stdout)
                self.assertEqual((result["claim_id"], result["status"], result["reason"]),
                                 ("demo-test", status, reason))
                self.assertEqual(result["evidence_summary"], {
                    "total": 1, "passed": 1, "failed": 0, "errors": 0, "skipped": 0,
                })
                claims = "release.attested.md" if stage == "intact" else "release.tampered.md"
                skill = self.verify(claims, skill=True, openssl=OPENSSL)
                self.assertEqual((skill.returncode, skill.stderr), (code, ""))
                self.assertEqual(json.loads(skill.stdout), result)
        self.assertEqual({path.name: path.read_bytes() for path in DEMO.iterdir()}, before)
