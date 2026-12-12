"""Claim marker and embedding tests using synthetic inputs."""

import base64
import importlib.util
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "skills/attestwright/scripts/attestwright.py"
SPEC = importlib.util.spec_from_file_location("attestwright", SCRIPT)
aw = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(aw)

OPEN = b"<!-- ATTEST: demo -->\n"
CLOSE = b"<!-- /ATTEST: demo -->"
CLAIM = OPEN + b"Synthetic claim.\n" + CLOSE
EVIDENCE = b"<!-- ATTEST-EVIDENCE: demo -->\ne30=\n<!-- /ATTEST-EVIDENCE: demo -->"


class ClaimTests(unittest.TestCase):
    def test_no_markers(self):
        self.assertEqual(aw.parse_claims(b"Synthetic release notes."), {})

    def test_whitespace_only_comments_scale_linearly(self):
        def elapsed(size):
            document = b"<!--" + b" " * size + b"-->\n" + CLAIM
            start = time.process_time()
            claims = aw.parse_claims(document)
            duration = time.process_time() - start
            self.assertEqual(claims["demo"].body, b"Synthetic claim.\n")
            return duration

        short = elapsed(1024)
        long = elapsed(8192)
        # Allow fixed overhead and coarse CPU timers while rejecting quadratic growth.
        self.assertLess(long, 16 * short + 0.025)

    def test_multiple_claims_and_eof_marker(self):
        other = CLAIM.replace(b": demo ", b": second_2-3 ")
        claims = aw.parse_claims(CLAIM + b"\n\n" + other)
        self.assertEqual(set(claims), {"demo", "second_2-3"})
        self.assertEqual(claims["demo"].body, b"Synthetic claim.\n")
        self.assertEqual(claims["demo"].close_line, 2)
        self.assertIsNone(claims["demo"].envelope)

    def test_newline_normalization_preserves_other_whitespace(self):
        body = "  Synthetic café. \t\n\n".encode("utf-8")
        document = OPEN + body + CLOSE
        for data in (document, document.replace(b"\n", b"\r\n")):
            self.assertEqual(aw.parse_claims(data)["demo"].body, body)
        self.assertNotEqual(aw.parse_claims(document)["demo"].body, aw.parse_claims(CLAIM)["demo"].body)

    def test_rejects_invalid_encoding_line_endings_and_empty_body(self):
        for data in (
            b"\xef\xbb\xbf" + CLAIM,
            b"\xff" + CLAIM,
            CLAIM.replace(b"\n", b"\r"),
            OPEN + CLOSE,
            OPEN + b" \t\n" + CLOSE,
        ):
            with self.subTest(data=data), self.assertRaises(aw.MarkdownError):
                aw.parse_claims(data)

    def test_rejects_duplicate_unbalanced_and_mismatched_markers(self):
        for data in (CLAIM + b"\n" + CLAIM, CLOSE, OPEN, OPEN + CLAIM, CLAIM.replace(CLOSE, b"<!-- /ATTEST: other -->")):
            with self.subTest(data=data), self.assertRaises(aw.MarkdownError):
                aw.parse_claims(data)

    def test_rejects_ambiguous_markers(self):
        for data in (
            b" " + CLAIM, b"> " + CLAIM, b"text " + CLAIM, CLAIM + b" ",
            CLAIM.replace(b": demo ", b": demo.bad "),
            CLAIM.replace(b": demo ", b": " + b"a" * 65 + b" "),
            CLAIM.replace(b"<!-- ATTEST", b"<!--\nATTEST"),
        ):
            with self.subTest(data=data), self.assertRaises(aw.MarkdownError):
                aw.parse_claims(data)

    def test_fences_honor_character_and_length(self):
        for prefix in (b"```markdown\n", b"   ~~~~\n~~~\n", b"~~~\n```\n", b"````\n```\n"):
            with self.subTest(prefix=prefix), self.assertRaises(aw.MarkdownError):
                aw.parse_claims(prefix + CLAIM)
        self.assertIn("demo", aw.parse_claims(b"   ~~~lang\ntext\n  ~~~~ \t\n" + CLAIM))
        claim_with_code = OPEN + b"```\nexample\n```\n" + CLOSE
        self.assertEqual(aw.parse_claims(claim_with_code)["demo"].body, b"```\nexample\n```\n")

    def test_fence_tracking_ignores_lines_in_html_comment_blocks(self):
        comment = b"   <!-- example\n~~~\n-->\n\n"
        self.assertIn("demo", aw.parse_claims(comment + CLAIM))
        with self.assertRaisesRegex(aw.MarkdownError, "fenced code"):
            aw.parse_claims(comment + b"```markdown\n~~~\n" + CLAIM + b"\n```\n")
        self.assertIn("demo", aw.parse_claims(b"~~~\n<!-- literal\n~~~\n" + CLAIM))
        with self.assertRaisesRegex(aw.MarkdownError, "HTML comment"):
            aw.parse_claims(b"<!-- example\n" + CLAIM)

    def test_reads_adjacent_evidence_as_raw_bytes(self):
        self.assertEqual(aw.parse_claims(CLAIM + b"\n" + EVIDENCE)["demo"].envelope, b"{}")

    def test_rejects_orphaned_moved_mismatched_and_duplicate_evidence(self):
        for data in (
            EVIDENCE,
            CLAIM + b"\n\n" + EVIDENCE,
            CLAIM + b"\n" + EVIDENCE.replace(b": demo ", b": other ", 1),
            CLAIM + b"\n" + EVIDENCE.replace(b"/ATTEST-EVIDENCE: demo", b"/ATTEST-EVIDENCE: other"),
            CLAIM + b"\n" + EVIDENCE + b"\n" + EVIDENCE,
        ):
            with self.subTest(data=data), self.assertRaises(aw.MarkdownError):
                aw.parse_claims(data)

    def test_rejects_invalid_base64_and_excess_decoded_bytes(self):
        for encoded in (b"", b"e30", b"e30= ", b"e31=", b"e3-=", b"ez1=", b"e30=\nAA=="):
            with self.subTest(encoded=encoded), self.assertRaises(aw.MarkdownError):
                aw.parse_claims(CLAIM + b"\n" + EVIDENCE.replace(b"e30=", encoded))
        with mock.patch.object(aw, "ENVELOPE_LIMIT", 1):
            with self.assertRaises(aw.MarkdownError):
                aw.parse_claims(CLAIM + b"\n" + EVIDENCE)

    def test_markdown_byte_limit_is_inclusive(self):
        with mock.patch.object(aw, "MARKDOWN_LIMIT", len(CLAIM)):
            self.assertIn("demo", aw.parse_claims(CLAIM))
            with self.assertRaisesRegex(aw.MarkdownError, "byte limit"):
                aw.parse_claims(CLAIM + b"\n")


class EmbedTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve(strict=True)
        (self.root / "claim.md").write_bytes(CLAIM)
        (self.root / "tests.xml").write_bytes(b"<testsuite><testcase/></testsuite>")
        (self.root / "toy.txt").write_bytes(b"Synthetic artifact.")
        aw.collect(self.root, "tests.xml", "toy.txt", "toy", "claim.md", "demo", "statement.json")
        self.statement = (self.root / "statement.json").read_bytes()
        self.bundle = self.write_bundle(self.statement)

    def write_bundle(self, payload):
        envelope = {
            "payloadType": "application/vnd.in-toto+json",
            "payload": base64.b64encode(payload).decode("ascii"),
            "signatures": [{"keyid": "toy", "sig": base64.b64encode(bytes(64)).decode("ascii")}],
        }
        raw = json.dumps(envelope, indent=2).encode("utf-8") + b"\n"
        (self.root / "bundle.dsse").write_bytes(raw)
        return raw

    def embed(self, source="claim.md", output="out.md"):
        aw.embed(self.root, source, "demo", "bundle.dsse", output)

    def test_inserts_exact_envelope_and_reembeds_byte_for_byte(self):
        for index, (ending, suffix) in enumerate((
            (b"\n", b""), (b"\r\n", b""), (b"\n", b"\n"),
            (b"\r\n", b"\r\n\r\nAfter.\n"),
        )):
            with self.subTest(ending=ending, suffix=suffix):
                original = CLAIM.replace(b"\n", ending) + suffix
                (self.root / "claim.md").write_bytes(original)
                first, second, third = (f"{index}-{name}.md" for name in ("first", "second", "third"))
                self.embed(output=first)
                self.embed(first, second)
                self.embed(output=third)
                block = EVIDENCE.replace(b"e30=", base64.b64encode(self.bundle)).replace(b"\n", ending)
                result = (self.root / first).read_bytes()
                self.assertEqual(result, CLAIM.replace(b"\n", ending) + ending + block + suffix)
                self.assertEqual(aw.parse_claims(result)["demo"].envelope, self.bundle)
                self.assertEqual((self.root / second).read_bytes(), result)
                self.assertEqual((self.root / third).read_bytes(), result)
                self.assertEqual((self.root / "claim.md").read_bytes(), original)
                self.assertEqual((self.root / "bundle.dsse").read_bytes(), self.bundle)

    def test_rejects_conflicting_existing_envelope(self):
        self.embed()
        (self.root / "bundle.dsse").write_bytes(self.bundle + b" ")
        with self.assertRaisesRegex(aw.EmbeddingError, "different evidence"):
            self.embed("out.md", "conflict.md")
        self.assertFalse((self.root / "conflict.md").exists())

    def test_rejects_missing_claim_and_mismatched_binding(self):
        for document, diagnostic in (
            (CLAIM.replace(b": demo ", b": other "), "missing"),
            (CLAIM.replace(b"Synthetic claim.", b"Edited claim."), "digest"),
        ):
            (self.root / "claim.md").write_bytes(document)
            with self.subTest(diagnostic=diagnostic), self.assertRaisesRegex(aw.EmbeddingError, diagnostic):
                self.embed()
            self.assertFalse((self.root / "out.md").exists())
        (self.root / "claim.md").write_bytes(CLAIM)
        self.write_bundle(self.statement.replace(b'"claim_id":"demo"', b'"claim_id":"other"'))
        with self.assertRaisesRegex(aw.EmbeddingError, "claim ID"):
            self.embed()
        self.assertFalse((self.root / "out.md").exists())

    def test_rejects_invalid_envelope_and_statement_before_writing(self):
        self.write_bundle(b"{}")
        with self.assertRaises(aw.StatementError):
            self.embed()
        (self.root / "bundle.dsse").write_bytes(b"{}")
        with self.assertRaises(aw.EnvelopeError):
            self.embed()
        self.assertFalse((self.root / "out.md").exists())

    def test_respects_output_limit_and_exclusive_creation(self):
        with mock.patch.object(aw, "MARKDOWN_LIMIT", len(CLAIM)):
            with self.assertRaisesRegex(aw.FileBoundaryError, "Output exceeds"):
                self.embed()
        self.assertFalse((self.root / "out.md").exists())
        with self.assertRaises(aw.FileBoundaryError):
            self.embed(output="../outside.md")
        with self.assertRaises(aw.FileBoundaryError):
            self.embed(output="claim.md")
        self.assertEqual((self.root / "claim.md").read_bytes(), CLAIM)
