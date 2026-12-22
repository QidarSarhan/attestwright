# AttestWright

<p align="center"><img src="docs/banner.svg" alt="AttestWright places a release claim beside signed test evidence."></p>

**Status** · v0.1.0, first public release.

**Does the release note match what was tested?** AttestWright checks one marked claim against a signed JUnit summary and the exact artifact you select, then returns a result such as `VERIFIED` or `TAMPERED`. Whether to trust the signer is still your call.

## Quick install

```bash
npx skills add QidarSarhan/attestwright
```

[![skills.sh](https://skills.sh/b/QidarSarhan/attestwright)](https://skills.sh/QidarSarhan/attestwright)

AttestWright v0.1.0 is a tool that checks a marked release claim against a signed JUnit summary and a reviewer-selected artifact. The CLI targets Python 3.11+ and uses a separately supplied local OpenSSL executable for Ed25519 verification.

## Quick Start

Run from the repository root in a POSIX shell with Python 3.11+ and a trusted OpenSSL on `PATH`. On Windows, use `py -3 -I` and pass the absolute path to your OpenSSL executable instead of `"$OPENSSL_PATH"`. The executable must be outside the demo data directory.

```sh
OPENSSL_PATH="$(command -v openssl)"
python3 -I skills/attestwright/scripts/attestwright.py demo --openssl "$OPENSSL_PATH"
python3 -I skills/attestwright/scripts/attestwright.py demo --openssl "$OPENSSL_PATH" --stage tampered
```

Expected results are `VERIFIED` with exit 0 for the original synthetic claim and `TAMPERED` / `CLAIM_DIGEST_MISMATCH` with exit 1 for the edited claim. Add `--format json` for the structured result. [Expected synthetic output](docs/demo/attestwright-output.txt)

`VERIFIED` covers the signature under the supplied key, the claim body, the selected artifact bytes, and the summary policy. The reviewer judges signer trust, report provenance, and whether the evidence supports the claim wording. [CLI and input format](skills/attestwright/references/input-format.md) · [Limits](skills/attestwright/references/limits.md)

The `embed` command checks DSSE framing, statement schema, and claim ID and digest binding. It does not verify the signature. The `verify` command checks the signature using the supplied public key.

<p align="center"><img src="docs/flow.svg" alt="Check the signature and digests for the supplied claim, summary, and artifact, then review whether the evidence supports the wording."></p>

Apache-2.0 licensed.

## Package

Run `python3 -I tools/build.py --check` to check package inputs and metadata. Run `python3 -I tools/build.py --dist` to write `dist/attestwright-skill.zip` and `dist/SHA256SUMS`. On Windows, use `py -3 -I` in place of `python3 -I`.

The package builder checks the shipped `SKILL.md` field layout with single-line values. Keep `description` as plain text beginning with an ASCII letter and containing no colon or hash, or use a double-quoted value. Use double quotes for compatibility, author, and version. Quoted values use no escapes.

The builder compiles the runtime for syntax and compares the seven bundled demo files against pinned SHA-256 digests. Run both Quick Start commands to exercise end-to-end OpenSSL verification.

## Install

Build `dist/attestwright-skill.zip` with `python3 -I tools/build.py --dist`. The archive contains the standalone `attestwright/` skill folder.

Copy the full `skills/attestwright/` directory from the checkout to the matching project location. Each path below ends at the installed skill directory.

| Host | Project location |
| --- | --- |
| [Claude Code](https://code.claude.com/docs/en/skills) | `.claude/skills/attestwright/` |
| [Codex](https://learn.chatgpt.com/docs/build-skills) | `.agents/skills/attestwright/` |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/) | `.gemini/skills/attestwright/` |
| [GitHub Copilot](https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/add-skills) | `.github/skills/attestwright/` |
| [Cursor](https://cursor.com/docs/context/skills) | `.cursor/skills/attestwright/` |
| [OpenCode](https://opencode.ai/docs/skills/) | `.opencode/skills/attestwright/` |
| [Claude](https://support.claude.com/en/articles/12512198-how-to-create-custom-skills) | In Customize > Skills, upload a ZIP with `attestwright/` at the archive root and `attestwright/SKILL.md` inside it. |

Ask the host to use attestwright explicitly. Check discovery with a synthetic example before supplying your own inputs. CI covers the terminal workflow and package checks.

The execution environment needs a trusted OpenSSL executable with Ed25519 support.

## Verified

These checks are configured in CI. See the workflow runs for results by commit.

| Check | CI command and scope | Runner and Python |
| --- | --- | --- |
| Unit tests | `python -I -W error -m unittest discover -s tests`. Claim and report bindings, filesystem cases and verifier policy. CI selects a real OpenSSL executable on Linux. | Ubuntu and Windows on 3.11, macOS on 3.14 |
| Package check | `python -I tools/build.py --check` | Ubuntu and Windows on 3.11, macOS on 3.14 |
| Build archive | `python -I tools/build.py --dist` | Ubuntu and Windows on 3.11, macOS on 3.14 |

[CI workflow runs](https://github.com/QidarSarhan/attestwright/actions/workflows/ci.yml)
