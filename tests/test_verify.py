"""Synthetic verification and external signing handoff cases."""

import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "skills/attestwright/scripts/attestwright.py"
SPEC = importlib.util.spec_from_file_location("attestwright", SCRIPT)
aw = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(aw)


class VerificationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve(strict=True)
        self.body = b"Synthetic report shows no failures.\n"
        self.artifact = b"synthetic artifact\x00\r\n"
        (self.root / "artifact").write_bytes(self.artifact)
        self.pem = aw._public_pem(aw._ED25519_SPKI + aw._PROBE_PUBLIC)
        (self.root / "public.pem").write_bytes(self.pem)
        self.counts = dict(total=2, passed=1, failed=0, errors=0, skipped=1)
        self.statement = {
            "_type": "https://in-toto.io/Statement/v1",
            "predicateType": "https://omni-mesh.invalid/attestwright/junit-summary/v1",
            "subject": [{"name": "toy", "digest": {
                "sha256": hashlib.sha256(self.artifact).hexdigest(),
            }}],
            "predicate": {
                "claim_id": "demo",
                "claim_sha256": hashlib.sha256(self.body).hexdigest(),
                "counts": self.counts,
            },
        }

    def payload(self):
        # Preserve these noncanonical bytes through signing and verification.
        return (json.dumps(self.statement, indent=2) + "\n").encode()

    def write_claim(self, payload=None, signature=bytes(64), keyid="", body=None):
        markdown = b"<!-- ATTEST: demo -->\n" + (body or self.body) + b"<!-- /ATTEST: demo -->\n"
        if payload is not None:
            envelope = json.dumps({
                "payloadType": "application/vnd.in-toto+json",
                "payload": base64.b64encode(payload).decode(),
                "signatures": [{"sig": base64.b64encode(signature).decode(), "keyid": keyid}],
            }).encode()
            markdown += (
                b"<!-- ATTEST-EVIDENCE: demo -->\n" + base64.b64encode(envelope)
                + b"\n<!-- /ATTEST-EVIDENCE: demo -->\n"
            )
        (self.root / "claim.md").write_bytes(markdown)

    def verify(self, *, selected="demo", pubkey="public.pem", executable="openssl"):
        return aw.verify(self.root, "claim.md", selected, "artifact", pubkey, executable)

    def assert_result(self, result, status, reason):
        self.assertEqual((result["status"], result["reason"]), (status, reason))

    def test_changed_artifact_cannot_verify_even_when_read_bytes_match(self):
        self.write_claim(self.payload())
        read = os.read

        def touch_after_read(fd, size):
            chunk = read(fd, size)
            if chunk == self.artifact:
                os.utime(self.root / "artifact", (1000000000, 1000000000))
            return chunk

        with patch.object(aw, "_verify_signature", return_value=True), patch.object(
                aw.os, "read", side_effect=touch_after_read):
            self.assert_result(self.verify(), "ERROR", "INVALID_INPUT")

    def test_verified_preserves_skips_and_ignores_key_id(self):
        payload = self.payload()
        self.write_claim(payload, keyid="arbitrary")
        with patch.object(aw, "_verify_signature", return_value=True) as verifier:
            result = self.verify()
        verifier.assert_called_once_with(
            "openssl", self.root, self.pem, aw.pae(aw.PAYLOAD_TYPE, payload), bytes(64),
        )
        self.assert_result(result, "VERIFIED", "VERIFIED")
        self.assertEqual(result["evidence_summary"], self.counts)
        self.assertEqual(set(result), {
            "schema_version", "claim_id", "checks", "evidence_summary", "status", "reason",
        })
        self.assertEqual(result["checks"], dict.fromkeys((
            "signature", "schema", "claim_id", "claim_digest", "artifact_digest", "policy",
        ), True))

    def test_signature_mismatch_precedes_statement_parsing(self):
        self.write_claim(b"invalid statement")
        with patch.object(aw, "_verify_signature", return_value=False):
            result = self.verify()
        self.assert_result(result, "TAMPERED", "SIGNATURE_MISMATCH")
        self.assertIs(result["checks"]["signature"], False)
        self.assertIsNone(result["checks"]["schema"])
        self.assertIsNone(result["evidence_summary"])

    def test_valid_signature_with_contradictory_counts(self):
        self.counts["total"] = 3
        self.write_claim(self.payload())
        with patch.object(aw, "_verify_signature", return_value=True):
            result = self.verify()
        self.assert_result(result, "ERROR", "INVALID_STATEMENT")
        self.assertIs(result["checks"]["schema"], False)
        self.assertIsNone(result["evidence_summary"])

    def test_missing_claim_and_evidence(self):
        self.write_claim()
        self.assert_result(self.verify(selected="other"), "MISSING", "CLAIM_MISSING")
        self.assert_result(self.verify(), "MISSING", "EVIDENCE_MISSING")

    def test_invalid_input_and_malformed_markdown(self):
        self.write_claim(self.payload())
        self.assert_result(self.verify(selected="../demo"), "ERROR", "INVALID_INPUT")
        self.assert_result(self.verify(pubkey="../public.pem"), "ERROR", "INVALID_INPUT")
        (self.root / "claim.md").write_bytes(b"<!-- ATTEST: demo -->\n")
        self.assert_result(self.verify(), "ERROR", "INVALID_MARKDOWN")

    def test_malformed_envelope(self):
        self.write_claim(self.payload(), signature=b"short")
        self.assert_result(self.verify(), "ERROR", "INVALID_ENVELOPE")

    def test_substituted_claim_id(self):
        self.statement["predicate"]["claim_id"] = "other"
        self.write_claim(self.payload(), body=b"Also modified.\n")
        with patch.object(aw, "_verify_signature", return_value=True):
            result = self.verify()
        self.assert_result(result, "TAMPERED", "CLAIM_ID_MISMATCH")
        self.assertIsNone(result["checks"]["claim_digest"])

    def test_edited_claim(self):
        self.write_claim(self.payload(), body=b"Edited claim.\n")
        with patch.object(aw, "_verify_signature", return_value=True):
            result = self.verify()
        self.assert_result(result, "TAMPERED", "CLAIM_DIGEST_MISMATCH")
        self.assertIsNone(result["checks"]["artifact_digest"])

    def test_changed_artifact(self):
        self.write_claim(self.payload())
        (self.root / "artifact").write_bytes(b"changed toy")
        with patch.object(aw, "_verify_signature", return_value=True):
            result = self.verify()
        self.assert_result(result, "TAMPERED", "ARTIFACT_DIGEST_MISMATCH")
        self.assertIsNone(result["checks"]["policy"])

    def test_policy_requires_pass_and_no_failures_or_errors(self):
        for outcomes in ((0, 0, 0, 2), (1, 1, 0, 0), (1, 0, 1, 0)):
            with self.subTest(outcomes=outcomes):
                self.counts.update(zip(("passed", "failed", "errors", "skipped"), outcomes))
                self.write_claim(self.payload())
                with patch.object(aw, "_verify_signature", return_value=True):
                    result = self.verify()
                self.assert_result(result, "POLICY_DENIED", "SUMMARY_POLICY_FAILED")
                self.assertEqual(result["evidence_summary"], self.counts)

    def test_invalid_public_keys_fail_before_launch(self):
        wrong_oid = bytes.fromhex("302a300506032b656e032100")
        with patch.object(aw, "_verify_signature") as verifier:
            for invalid in (
                self.pem.replace(b"PUBLIC KEY", b"PRIVATE KEY"),
                self.pem.replace(b"PUBLIC KEY", b"CERTIFICATE"),
                self.pem + self.pem,
                aw._public_pem(wrong_oid + aw._PROBE_PUBLIC),
                aw._public_pem(aw._ED25519_SPKI + aw._PROBE_PUBLIC[:-1]),
                aw._public_pem(bytes.fromhex("302c300706032b65700500032100") + aw._PROBE_PUBLIC),
            ):
                with self.subTest(invalid=invalid):
                    (self.root / "public.pem").write_bytes(invalid)
                    self.write_claim(self.payload())
                    self.assert_result(self.verify(), "ERROR", "INVALID_PUBLIC_KEY")
        verifier.assert_not_called()

    def test_public_key_crlf(self):
        self.assertEqual(aw.parse_public_key(self.pem.replace(b"\n", b"\r\n")), self.pem)

    def test_unavailable_verifier(self):
        self.write_claim(self.payload())
        result = self.verify(executable=str(self.root.parent / self.root.name / "missing.exe"))
        self.assert_result(result, "ERROR", "VERIFIER_ERROR")
        self.assertIsNone(result["checks"]["signature"])
        self.assertIsNone(result["evidence_summary"])

    def test_reference_probe_and_ambiguous_failure(self):
        self.write_claim(self.payload())
        positive = (0, b"Signature Verified Successfully")
        negative = (1, b"probe diagnostic\nSignature Verification Failure\n")
        with patch.object(aw, "_verifier_path", return_value=Path("unused")):
            for responses, expected, reason in (
                ([(1, b"bad"), (1, b"bad")], "ERROR", "VERIFIER_ERROR"),
                ([positive, positive], "ERROR", "VERIFIER_ERROR"),
                ([positive, (1, b"provider initialization failed")], "ERROR", "VERIFIER_ERROR"),
                ([positive, negative, (1, b"other")], "ERROR", "VERIFIER_ERROR"),
                ([positive, negative, (2, negative[1])], "ERROR", "VERIFIER_ERROR"),
                ([positive, negative, (0, negative[1])], "ERROR", "VERIFIER_ERROR"),
                ([positive, negative, (1, b"other diagnostic\r\nSignature Verification Failure\r\n")],
                 "TAMPERED", "SIGNATURE_MISMATCH"),
                ([positive, negative, (1, b"Verification Failure\n")], "TAMPERED", "SIGNATURE_MISMATCH"),
                ([positive, negative, (1, b"Signature Mismatch\n")], "TAMPERED", "SIGNATURE_MISMATCH"),
                ([positive, negative, (0, b"alternate success output")], "VERIFIED", "VERIFIED"),
            ):
                with self.subTest(responses=responses), patch.object(
                    aw, "_run_verifier", side_effect=responses,
                ) as runner:
                    self.assert_result(self.verify(), expected, reason)
                    self.assertEqual(runner.call_count, len(responses))

    def test_verifier_output_normalizes_error_queue_ids(self):
        first = b"4057C7A48B750000:error:030000EA:digital envelope routines:x\nSignature Verification Failure\n"
        second = b"00A1B2C3D4E5F600:error:030000EA:digital envelope routines:x\nSignature Verification Failure\n"
        self.assertEqual(aw._normalize_verifier_output(first), aw._normalize_verifier_output(second))
        self.assertIn(b"Signature Verification Failure", aw._normalize_verifier_output(first))

    def test_external_signing_handoff(self):
        selected = os.environ.get("ATTESTWRIGHT_TEST_OPENSSL")
        if not selected:
            self.skipTest("Set ATTESTWRIGHT_TEST_OPENSSL to a trusted absolute OpenSSL path.")
        openssl = aw._verifier_path(selected, self.root)
        payload = self.payload()
        payload_type = b"application/vnd.in-toto+json"
        message = b"DSSEv1 %d %s %d %s" % (len(payload_type), payload_type, len(payload), payload)
        with tempfile.TemporaryDirectory() as temporary:
            signer = Path(temporary)
            (signer / "message").write_bytes(message)
            (signer / "openssl.cnf").touch()
            env = {"OPENSSL_CONF": str(signer / "openssl.cnf")}
            if os.name == "nt":
                env["SystemRoot"] = os.environ["SystemRoot"]
            # OpenSSL plays the external signer with a disposable synthetic key.
            for args in (
                ["genpkey", "-algorithm", "ED25519", "-out", "fixture-key"],
                ["pkey", "-in", "fixture-key", "-pubout", "-out", "public.pem"],
                ["pkeyutl", "-sign", "-inkey", "fixture-key", "-rawin",
                 "-in", "message", "-out", "signature"],
            ):
                subprocess.run([str(openssl), *args], cwd=signer, env=env, check=True,
                               timeout=10, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            signature = (signer / "signature").read_bytes()
            public_pem = (signer / "public.pem").read_bytes()

        self.write_claim(payload, signature, keyid="informational")
        (self.root / "public.pem").write_bytes(public_pem)
        self.assert_result(self.verify(executable=openssl), "VERIFIED", "VERIFIED")
        # Flip a bit in the S half while preserving the encoded R point.
        changed_signature = signature[:40] + bytes([signature[40] ^ 1]) + signature[41:]
        self.write_claim(payload, changed_signature)
        self.assert_result(self.verify(executable=openssl), "TAMPERED", "SIGNATURE_MISMATCH")
        self.write_claim(payload, signature)
        (self.root / "public.pem").write_bytes(self.pem)
        self.assert_result(self.verify(executable=openssl), "TAMPERED", "SIGNATURE_MISMATCH")
