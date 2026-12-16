# AttestWright v1 input and output format

Use `python3 -I skills/attestwright/scripts/attestwright.py` or `py -3 -I` on Windows. The bundled demo uses a fixed signed envelope. For external interoperability, embed and verify a synthetic claim signed by your own signer.

~~~text
--version
demo --openssl EXE [--stage intact|tampered] [--format text|json]
collect --root DIR --input REL --artifact REL --subject-name ID --claims REL --claim-id ID --out REL
embed --root DIR --claims REL --claim-id ID --bundle REL --out REL
verify --root DIR --claims REL --claim-id ID --artifact REL --pubkey REL --openssl EXE [--format text|json]
skill verify --root DIR --claims-file REL --claim-id ID --artifact REL --pubkey REL --openssl EXE
~~~

## Identifiers and Markdown

All IDs match the full ASCII pattern `[A-Za-z0-9][A-Za-z0-9_-]{0,63}`. Decode Markdown as UTF-8 without BOM and normalize CRLF to LF. Reject lone CR. Match delimiters as entire lines at column one, with the spaces shown and no trailing whitespace. The last line may end at EOF. A claim has a unique ID and contains at least one non-whitespace character. Its digest covers all UTF-8 bytes between the marker lines, including the body's final LF. Preserve all body whitespace after newline normalization.

~~~markdown
<!-- ATTEST: demo-test -->
The synthetic test report shows no failures.
<!-- /ATTEST: demo-test -->
<!-- ATTEST-EVIDENCE: demo-test -->
BASE64
<!-- /ATTEST-EVIDENCE: demo-test -->
~~~

Evidence is optional. When present, it immediately follows the matching claim close with one canonical RFC 4648 standard base64 line carrying the raw envelope bytes. Reject orphaned, moved, malformed, nested, duplicate, or mismatched markers, including markers in fenced code. Reject ambiguous marker candidates, including indented or quoted delimiters. Recognize backtick and tilde fences with runs of at least three and up to three leading spaces, with a matching closing character and run at least as long. Closing fences allow only spaces or tabs after the run. A backtick opener cannot have a backtick in its info string. Ignore fence lines inside HTML comment blocks that begin with up to three spaces followed by `<!--` and run through the line containing `-->`. Reject claim or evidence markers inside an open comment block. Treat other Markdown as inert text. Embed creates a new copy exclusively. When the input already contains identical envelope bytes, write the input byte-for-byte to the fresh destination. Reject a conflicting existing envelope.

## JUnit and statement

Accept UTF-8 XML without BOM or namespaces, with a `testsuite` or `testsuites` root. A `testsuites` container holds suites. A `testsuite` can hold nested suites and direct testcases. Count only direct `testcase` children of recognized suites. Reject misplaced structural elements. A testcase with no direct `failure`, `error`, or `skipped` child is passed. One such child sets the corresponding outcome. Reject repeated or conflicting outcome children and empty reports. Ignore declared counts and discard all input details other than the derived counts.

The statement has exactly these keys and nesting. The example uses placeholders for digests.

~~~json
{
  "_type": "https://in-toto.io/Statement/v1",
  "subject": [{"name": "demo-artifact", "digest": {"sha256": "<artifact-sha256>"}}],
  "predicateType": "https://omni-mesh.invalid/attestwright/junit-summary/v1",
  "predicate": {
    "claim_id": "demo-test",
    "claim_sha256": "<claim-sha256>",
    "counts": {"total": 1, "passed": 1, "failed": 0, "errors": 0, "skipped": 0}
  }
}
~~~

The predicate URI is an inert identifier. The subject name is an ID. Digests are 64 lowercase hexadecimal characters. The artifact digest covers its raw bytes. Counts are JSON integers, excluding booleans, from zero through 10,000. Total is positive and equals the sum of the four outcomes. Serialize collected statements as sorted keys, compact separators, UTF-8 without BOM, and exactly one final LF.

## DSSE

The envelope is UTF-8 JSON without BOM containing exactly `payloadType`, `payload`, and `signatures`. The pinned payload type is `application/vnd.in-toto+json`. The payload is canonical RFC 4648 standard base64 of the exact statement bytes. The signatures array contains exactly one object with string fields `keyid` and `sig`. Key ID is empty or an ID and is informational. The signature is canonical standard base64 of 64 Ed25519 signature bytes. Reject duplicate JSON keys at any level, nonfinite numbers, extra fields, and unsupported versions.

The external signer uses DSSE PAE, formed by concatenating ASCII `DSSEv1 `, the decimal byte count of the UTF-8 payload type, one space, the payload type bytes, one space, the decimal byte count of the decoded payload, one space, and the original decoded payload bytes. Use decimal counts without leading zeroes. Sign the PAE bytes with pure Ed25519. Verification uses those same bytes directly. The `embed` command checks DSSE framing, statement schema, and claim ID and digest binding. It does not verify the signature. The `verify` command checks the signature using the supplied public key.

## Verification results

A JSON result is one UTF-8 object with exactly `schema_version` (integer 1), `claim_id` (selected valid ID or null), `status`, `reason`, `checks`, and `evidence_summary`. Checks has exactly `signature`, `schema`, `claim_id`, `claim_digest`, `artifact_digest`, and `policy` with boolean or null values. Null means unevaluated. Evidence summary is null until signature and schema checks succeed, then contains exactly the five signed count fields.

| Status | Exit | Reason codes |
| --- | --- | --- |
| VERIFIED | 0 | VERIFIED |
| TAMPERED | 1 | SIGNATURE_MISMATCH, CLAIM_ID_MISMATCH, CLAIM_DIGEST_MISMATCH, ARTIFACT_DIGEST_MISMATCH |
| MISSING | 1 | CLAIM_MISSING, EVIDENCE_MISSING |
| POLICY_DENIED | 1 | SUMMARY_POLICY_FAILED |
| ERROR | 2 | INVALID_INPUT, INPUT_BYTE_LIMIT_EXCEEDED, INVALID_MARKDOWN, INVALID_ENVELOPE, INVALID_STATEMENT, INVALID_PUBLIC_KEY, VERIFIER_ERROR |

Check signature and statement schema before disclosing the summary. Then check claim ID, claim digest, artifact digest, and policy in that order. Policy requires at least one passed case and zero failures and errors. Skips remain visible. The default for verify and demo is text with the same status and reason. Skill verification always uses JSON. Post-parse verification errors retain the structured result, with any bounded diagnostic on stderr. Usage errors may precede result generation. Successful collect and embed exit 0 with a new output file and keep stdout free of logs.

Demo text labels the result synthetic. With `demo --format json`, stdout carries the same JSON schema as verify and stderr carries the synthetic label.
