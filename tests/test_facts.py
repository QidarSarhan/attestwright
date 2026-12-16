"""Check product, skill, and demo documentation parity."""

import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "attestwright"


class ScaffoldMetadataTests(unittest.TestCase):
    def test_skill_documents_verifier_protocol(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for token in ("pkeyutl -verify -rawin", "positive probe requires exit 0",
                      "negative probe requires exit 1", "Signature Verification Failure",
                      "Verification Failure", "Signature Mismatch"):
            self.assertIn(token, text)

    def test_demo_commands_resolve_openssl_in_both_languages_and_skill(self):
        arabic = (ROOT / "docs/README.ar.md.in").read_text(encoding="utf-8")
        english = (ROOT / "README.md").read_text(encoding="utf-8")
        skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for text in (english, arabic, skill):
            self.assertIn('OPENSSL_PATH="$(command -v openssl)"', text)
            self.assertEqual(text.count('demo --openssl "$OPENSSL_PATH"'), 2)
            self.assertIn("--stage tampered", text)
            self.assertNotIn("--openssl EXE", text)
        for line in english.splitlines():
            if line.startswith("python3 -I "):
                self.assertIn(line, arabic.splitlines())
        for token in ("VERIFIED", "TAMPERED", "CLAIM_DIGEST_MISMATCH", "خروج 0", "خروج 1",
                      "السبعة", "tools/build.py --check", "tools/build.py --dist",
                      "dist/attestwright-skill.zip", "dist/SHA256SUMS"):
            self.assertIn(token, arabic)

    def test_version_and_explicit_invocation_agree(self):
        manifest = json.loads((ROOT / "product.json").read_text(encoding="utf-8"))
        skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        agent = (SKILL / "agents" / "openai.yaml").read_text(encoding="utf-8")
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")

        self.assertEqual(manifest["version"], "0.1.0")
        _, frontmatter, _ = skill.split("---", 2)
        _, _, metadata = frontmatter.partition("\nmetadata:\n")
        mapping = []
        for line in metadata.splitlines():
            if line and not line.startswith(" "):
                break
            mapping.append(line)
        self.assertEqual(
            [line for line in mapping if line.startswith("  version:")],
            [f'  version: "{manifest["version"]}"'],
        )
        self.assertTrue(any(f'## {manifest["version"]} ({s})' in changelog.splitlines() for s in ("unreleased", "initial release")))
        self.assertIs(manifest["allow_implicit_invocation"], False)
        expected = ["interface:"]
        for field in ("display_name", "short_description", "default_prompt"):
            value = json.dumps(manifest[field], ensure_ascii=False)
            expected.append(f"  {field}: {value}")
        expected.extend(("policy:", "  allow_implicit_invocation: false"))
        self.assertEqual(agent.splitlines(), expected)

    def test_embedding_documentation_distinguishes_signature_verification(self):
        for source in (ROOT / "README.md", SKILL / "references/input-format.md"):
            with self.subTest(source=source):
                text = source.read_text(encoding="utf-8")
                self.assertIn("`embed` command checks DSSE framing, statement schema", text)
                self.assertIn("It does not verify the signature.", text)
                self.assertIn("`verify` command checks the signature using the supplied public key.", text)

    def test_demo_documentation_labels_expected_results(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        output = (ROOT / "docs" / "demo" / "attestwright-output.txt").read_text(encoding="utf-8")
        for record in (readme, output):
            for token in ("Expected", "VERIFIED", "TAMPERED", "CLAIM_DIGEST_MISMATCH",
                          "exit 0", "exit 1"):
                self.assertIn(token, record)
        self.assertEqual(output.count("Synthetic demo | "), 2)
        self.assertIn("--stage tampered", readme)
