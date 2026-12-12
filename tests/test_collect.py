"""JUnit collection and canonical statement tests using synthetic inputs."""

import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "skills/attestwright/scripts/attestwright.py"
SPEC = importlib.util.spec_from_file_location("attestwright", SCRIPT)
aw = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(aw)


class JUnitTests(unittest.TestCase):
    def test_suite_root(self):
        self.assertEqual(
            aw.parse_junit(b'<testsuite tests="999"><testcase/></testsuite>'),
            dict(total=1, passed=1, failed=0, errors=0, skipped=0),
        )

    def test_container_and_nested_suite(self):
        report = (
            b"<testsuites><testsuite><testcase><failure/></testcase>"
            b"<testsuite><testcase><error/></testcase><testcase><skipped/></testcase>"
            b"</testsuite><testcase/></testsuite></testsuites>"
        )
        self.assertEqual(
            aw.parse_junit(report), dict(total=4, passed=1, failed=1, errors=1, skipped=1)
        )

    def test_metadata_comments_and_cdata_are_ignored(self):
        report = (
            b'<?xml version="1.0" encoding="UTF-8"?><testsuite name="synthetic">'
            b'<!-- <!DOCTYPE ignored> --><properties><property name="synthetic"/></properties>'
            b'<testcase><system-out><![CDATA[<!ENTITY text> <failure/>]]></system-out>'
            b'</testcase></testsuite>'
        )
        self.assertEqual(aw.parse_junit(report)["passed"], 1)

    def test_rejects_empty_malformed_and_misplaced_elements(self):
        for report in (
            b"",
            b"<testsuite/>",
            b"<wrong><testcase/></wrong>",
            b"<testsuite><testcase/></testsuites>",
            b"<testsuites><testcase/></testsuites>",
            b"<testsuite><wrapper><testcase/></wrapper></testsuite>",
            b"<testsuite><testcase/><wrapper><testsuite/></wrapper></testsuite>",
            b"<testsuite><testcase><wrapper><failure/></wrapper></testcase></testsuite>",
        ):
            with self.subTest(report=report), self.assertRaises(aw.CollectionError):
                aw.parse_junit(report)

    def test_rejects_repeated_and_conflicting_outcomes(self):
        for outcomes in (b"<failure/><failure/>", b"<error/><skipped/>"):
            with self.subTest(outcomes=outcomes), self.assertRaises(aw.CollectionError):
                aw.parse_junit(b"<testsuite><testcase>" + outcomes + b"</testcase></testsuite>")

    def test_rejects_encoding_namespaces_and_declarations(self):
        suite = b"<testsuite><testcase/></testsuite>"
        for report in (
            b"\xef\xbb\xbf" + suite,
            b'<?xml version="1.0" encoding="ISO-8859-1"?>' + suite,
            b"<!DOCTYPE testsuite>" + suite,
            b"<!ENTITY synthetic 'test'>" + suite,
            b'<testsuite xmlns="urn:synthetic"><testcase/></testsuite>',
            b'<testsuite xmlns:x="urn:synthetic"><testcase/></testsuite>',
            b'<testsuite xml:lang="en"><testcase/></testsuite>',
            "<!DOCTYPE testsuite><testsuite><testcase/></testsuite>".encode("utf-16-le"),
            b"<testsuite><testcase>\xff</testcase></testsuite>",
        ):
            with self.subTest(report=report), self.assertRaises(aw.CollectionError):
                aw.parse_junit(report)

    def test_limits_are_inclusive(self):
        report = b"<testsuite><testcase/></testsuite>"
        for limit, boundary in (
            ("JUNIT_LIMIT", len(report)),
            ("XML_DEPTH_LIMIT", 2),
            ("XML_ELEMENT_LIMIT", 2),
            ("TESTCASE_LIMIT", 1),
        ):
            with self.subTest(limit=limit):
                with mock.patch.object(aw, limit, boundary):
                    self.assertEqual(aw.parse_junit(report)["total"], 1)
                with mock.patch.object(aw, limit, boundary - 1):
                    with self.assertRaisesRegex(aw.CollectionError, "limit"):
                        aw.parse_junit(report)


class CollectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve(strict=True)
        self.artifact = b"synthetic\r\n\xff"
        self.claim = b" Synthetic claim with space. \n"
        (self.root / "artifact").write_bytes(self.artifact)
        (self.root / "junit.xml").write_bytes(
            b'<testsuite tests="3"><testcase name="discard"><system-out>discard</system-out>'
            b'</testcase></testsuite>'
        )
        (self.root / "release.md").write_bytes(
            b"<!-- ATTEST: demo -->\n" + self.claim + b"<!-- /ATTEST: demo -->"
        )

    def collect(self, out="statement.json", claim_id="demo", subject_name="synthetic"):
        aw.collect(self.root, "junit.xml", "artifact", subject_name, "release.md", claim_id, out)

    def test_canonical_statement_and_stable_bytes(self):
        claim_digest = hashlib.sha256(self.claim).hexdigest()
        artifact_digest = hashlib.sha256(self.artifact).hexdigest()
        expected = (
            '{"_type":"https://in-toto.io/Statement/v1","predicate":{"claim_id":"demo",'
            f'"claim_sha256":"{claim_digest}","counts":'
            '{"errors":0,"failed":0,"passed":1,"skipped":0,"total":1}},'
            '"predicateType":"https://omni-mesh.invalid/attestwright/junit-summary/v1",'
            f'"subject":[{{"digest":{{"sha256":"{artifact_digest}"}},"name":"synthetic"}}]}}\n'
        ).encode("utf-8")
        for out in ("statement.json", "repeat.json"):
            self.collect(out)
            self.assertEqual((self.root / out).read_bytes(), expected)

    def test_missing_claim_or_invalid_id_creates_no_output(self):
        for claim_id, subject_name in (("other", "synthetic"), ("demo", "../outside"), ("démø", "synthetic")):
            with self.subTest(claim_id=claim_id, subject_name=subject_name):
                with self.assertRaises(aw.CollectionError):
                    self.collect(claim_id=claim_id, subject_name=subject_name)
                self.assertFalse((self.root / "statement.json").exists())

    def test_write_is_exclusive_and_rejects_traversal(self):
        with self.assertRaises(aw.FileBoundaryError):
            self.collect(out="artifact")
        self.assertEqual((self.root / "artifact").read_bytes(), self.artifact)
        with self.assertRaises(aw.FileBoundaryError):
            self.collect(out="../statement.json")
