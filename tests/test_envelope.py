"""Synthetic DSSE framing and statement tests."""

import base64
import importlib.util
import json
from pathlib import Path
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "skills/attestwright/scripts/attestwright.py"
SPEC = importlib.util.spec_from_file_location("attestwright", SCRIPT)
aw = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(aw)


def encode(data):
    return base64.b64encode(data).decode("ascii")


def envelope(statement_bytes=b"{}", **overrides):
    return {
        "payloadType": "application/vnd.in-toto+json",
        "payload": encode(statement_bytes),
        "signatures": [{"keyid": "", "sig": encode(bytes(64))}],
        **overrides,
    }


def statement():
    return {
        "_type": "https://in-toto.io/Statement/v1",
        "subject": [{"name": "toy", "digest": {"sha256": "a" * 64}}],
        "predicateType": "https://omni-mesh.invalid/attestwright/junit-summary/v1",
        "predicate": {
            "claim_id": "demo",
            "claim_sha256": "b" * 64,
            "counts": dict(total=2, passed=1, failed=0, errors=0, skipped=1),
        },
    }


class EnvelopeTests(unittest.TestCase):
    def test_pae_reference_vectors(self):
        # Expected bytes are hand-derived from references/input-format.md § DSSE.
        for payload_type, payload, expected in (
            ("text/plain", b"hello", b"DSSEv1 10 text/plain 5 hello"),
            ("\u03c0", b"\xc3\xa9\x00", b"DSSEv1 2 \xcf\x80 3 \xc3\xa9\x00"),
            ("", b"", b"DSSEv1 0  0 "),
        ):
            with self.subTest(payload_type=payload_type):
                self.assertEqual(aw.pae(payload_type, payload), expected)

    def test_preserves_exact_payload_and_accepts_informational_id(self):
        payload = json.dumps(statement(), indent=2).encode() + b"\r\n"
        signature = bytes(range(64))
        data = envelope(payload, signatures=[{"keyid": "toy-1", "sig": encode(signature)}])
        self.assertEqual(
            aw.parse_envelope(json.dumps(data).encode()),
            (aw.PAYLOAD_TYPE, payload, "toy-1", signature),
        )
        self.assertEqual(aw.parse_statement(payload), statement())

    def test_rejects_bad_json_and_caps_before_decoding(self):
        for data in (
            b"\xef\xbb\xbf{}", b"\xff", b"{} {}", b"[]", b" " * (aw.ENVELOPE_LIMIT + 1),
            b'{"payload":1,"payl\\u006fad":2}',
            b'{"signatures":[{"keyid":"","keyid":"duplicate"}]}',
            b'{"payload":NaN}', b'{"payload":1e999}',
            b'{"x":' + b"[" * 1500 + b"0" + b"]" * 1500 + b"}",
        ):
            with self.subTest(prefix=data[:40]), self.assertRaises(aw.EnvelopeError):
                aw.parse_envelope(data)

    def test_duplicate_keys_are_rejected_in_otherwise_valid_envelopes(self):
        base = json.dumps(envelope())
        duplicated = base.replace(
            '"payloadType"', '"payloadType":"application/vnd.in-toto+json","payloadType"', 1,
        )
        self.assertNotEqual(base, duplicated)
        with self.assertRaisesRegex(aw.EnvelopeError, "Duplicate"):
            aw.parse_envelope(duplicated.encode())
        nested = base.replace('"keyid": ""', '"keyid": "first", "keyid": ""', 1)
        self.assertNotEqual(base, nested)
        with self.assertRaisesRegex(aw.EnvelopeError, "Duplicate"):
            aw.parse_envelope(nested.encode())

    def test_json_depth_ignores_strings_and_is_inclusive(self):
        nested = "[" * 7 + json.dumps(r'"[{}]\\') + "]" * 7
        aw._check_json_depth('{"x":' + nested + "}", aw.EnvelopeError)
        with self.assertRaisesRegex(aw.EnvelopeError, "depth"):
            aw._check_json_depth('{"x":[' + nested + "]}", aw.EnvelopeError)

    def test_rejects_wrong_envelope_fields_and_types(self):
        sig = encode(bytes(64))
        for overrides in (
            {"extra": "x"}, {"payloadType": "application/json"}, {"payloadType": True},
            {"payload": []}, {"signatures": []}, {"signatures": {}},
            {"signatures": [{"keyid": "", "sig": sig}] * 2},
            {"signatures": [{"keyid": 0, "sig": sig}]},
            {"signatures": [{"keyid": "../toy", "sig": sig}]},
            {"signatures": [{"keyid": "", "sig": sig, "extra": ""}]},
            {"signatures": [{"sig": sig}]},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(aw.EnvelopeError):
                aw.parse_envelope(json.dumps(envelope(**overrides)).encode())

    def test_rejects_noncanonical_base64_and_wrong_signature_sizes(self):
        for payload in ("", "e30", "e31=", "e30=\n", "-w==", "\u00e9", encode(bytes(aw.STATEMENT_LIMIT + 1))):
            with self.subTest(length=len(payload)), self.assertRaises(aw.EnvelopeError):
                aw.parse_envelope(json.dumps(envelope(payload=payload)).encode())
        for sig in (None, encode(bytes(63)), encode(bytes(65)), encode(bytes(64))[:-3] + "B=="):
            data = envelope(signatures=[{"keyid": "", "sig": sig}])
            with self.subTest(sig=sig), self.assertRaises(aw.EnvelopeError):
                aw.parse_envelope(json.dumps(data).encode())

    def test_accepts_payload_and_envelope_at_byte_limits(self):
        payload = bytes(aw.STATEMENT_LIMIT)
        raw = json.dumps(envelope(payload)).encode().ljust(aw.ENVELOPE_LIMIT, b" ")
        self.assertEqual(aw.parse_envelope(raw).payload, payload)

    def test_rejects_wrong_schema_and_counts(self):
        for field, value in (
            ("_type", "https://in-toto.io/Statement/v2"), ("predicateType", "unknown"),
            ("subject", []), ("subject", [{"name": "toy", "digest": {"sha256": "A" * 64}}]),
            ("predicate", {}), ("extra", None),
        ):
            with self.subTest(field=field), self.assertRaises(aw.StatementError):
                aw.parse_statement(json.dumps({**statement(), field: value}).encode())
        for field, value in (
            ("total", 0), ("total", 1), ("passed", True), ("passed", 1.0),
            ("failed", -1), ("skipped", 10001), ("errors", "0"), ("extra", 0),
        ):
            data = statement()
            data["predicate"]["counts"][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(aw.StatementError):
                aw.parse_statement(json.dumps(data).encode())

    def test_rejects_duplicate_statement_keys_and_oversized_statement(self):
        raw = json.dumps(statement()).encode().replace(b'"total": 2', b'"total": 2, "total": 2')
        for data in (raw, b" " * (aw.STATEMENT_LIMIT + 1)):
            with self.subTest(length=len(data)), self.assertRaises(aw.StatementError):
                aw.parse_statement(data)
