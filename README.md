# AttestWright

AttestWright v0.1.0 is a tool that checks a marked release claim against a signed JUnit summary and a reviewer-selected artifact. The CLI targets Python 3.11+ and uses a separately supplied local OpenSSL executable for Ed25519 verification.

## Synthetic demo

From the product root, replace `EXE` with the absolute path to a trusted local OpenSSL executable outside the demo data directory. On Windows, use `py -3 -I` in place of `python3 -I`.

```sh
python3 -I skills/attestwright/scripts/attestwright.py demo --openssl "EXE"
python3 -I skills/attestwright/scripts/attestwright.py demo --openssl "EXE" --stage tampered
```

Expected results are `VERIFIED` with exit 0 for the original synthetic claim and `TAMPERED` / `CLAIM_DIGEST_MISMATCH` with exit 1 after editing the claim. Add `--format json` for the structured result. CLI output, demo timing, packaging, and skill host compatibility are **UNPROVEN**. [Expected synthetic output](docs/demo/attestwright-output.txt)

`VERIFIED` covers the signature under the supplied key, the claim body, the selected artifact bytes, and the summary policy. The reviewer judges signer trust, report provenance, and whether the evidence supports the claim wording. [CLI and input format](skills/attestwright/references/input-format.md) · [Limits](skills/attestwright/references/limits.md)

The `embed` command checks DSSE framing, statement schema, and claim ID and digest binding. It does not verify the signature. The `verify` command checks the signature using the supplied public key.

Repository: https://github.com/QidarSarhan/attestwright. Apache-2.0 licensed. Name clearance is **UNPROVEN**; this is not a trademark search.

## Package

Run `python3 -I tools/build.py --check` to validate the package inputs and check metadata drift. Run `python3 -I tools/build.py --dist` to validate the inputs and write `dist/attestwright-skill.zip` and `dist/SHA256SUMS`. On Windows, use `py -3 -I` in place of `python3 -I`. Packaging remains **UNPROVEN**.

The package builder checks the shipped `SKILL.md` field layout with single-line values. Keep `description` as plain text beginning with an ASCII letter and containing no colon or hash, or use a double-quoted value. Use double quotes for compatibility, author, and version. Quoted values use no escapes.

Package checks compile the runtime for syntax without executing it and compare the seven bundled demo files against pinned SHA-256 digests. The demo command exercises OpenSSL verification. End-to-end verification remains **UNPROVEN**.
