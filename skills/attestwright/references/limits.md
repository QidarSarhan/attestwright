# AttestWright v1 limits

The unit suite includes parser, filesystem and verifier policy cases. Run `python -I -W error -m unittest discover -s tests` on the target filesystem. Sizes below are in bytes unless specified.

| Item | Inclusive maximum |
| --- | ---: |
| Artifact | 67,108,864 |
| JUnit XML | 2,097,152 |
| Markdown input or output | 1,048,576 |
| DSSE envelope | 65,536 |
| Decoded statement or collected output | 16,384 |
| Public PEM | 4,096 |
| JSON result or text result | 4,096 |
| Diagnostic after escaping | 512 |
| XML element depth (root is 1) | 32 |
| XML elements | 50,000 |
| JUnit testcases | 10,000 |
| JSON container depth (root is 1) | 8 |
| Relative path UTF-8 bytes | 1,024 |
| Relative path components | 32 |
| Path component UTF-8 bytes | 255 |
| OpenSSL wall time per call | 5 seconds |
| OpenSSL stdout and stderr capture | 4,096 combined |

Bound all input and output, including base64 before decoding and the full Markdown after embedding. Reject DTD and entity declarations before XML parsing. Treat XML, Markdown, JSON, and any tool output as inert. Use fixed, bounded diagnostics and escape control characters. Keep raw documents and child diagnostics out of results.

## File boundary

Use a user-controlled local data root with no concurrent untrusted writers. Use one resolver for caller-selected paths. Accept slash-separated relative components. Reject empty components, dot and parent segments, backslashes, colons, control characters, Windows-forbidden characters, trailing spaces or dots, and Windows reserved device names including extension forms. Reject absolute, drive, UNC, device and alternate-stream paths, symlinks, junctions and all reparse points along the walk. Check containment, regular-file type, opened identity, and a link count of exactly one before using a file. Fail closed when required checks are unavailable. Create destinations exclusively and clean up a partial destination only when it still belongs to the current operation. Portable filesystem checks leave residual races under concurrent directory or file replacement.

Artifact hashing reads bounded chunks. At EOF the reader checks the byte count, file and ancestor identities, size and timestamps. These checks cannot detect every edit on filesystems with coarse timestamps. CI configures no 128 MiB process limit. To measure peak usage, run `collect` and `verify` against a synthetic 64 MiB artifact under that limit.

Output creation requires hard links. The writer stages a private file beside the destination, links the completed file to the unused destination name, then removes the staging name. If linking is unavailable, creation fails with exit 2.

Where directory-relative opens are available, exclusive creation uses a checked parent directory descriptor. With pathname-based creation, including on Windows, a concurrent parent swap can create an outside file and prevent cleanup if the leaf becomes unreachable. Use a workspace without concurrent untrusted writers.

## Verifier boundary

Require an explicitly supplied absolute path to a trusted local OpenSSL executable with Ed25519 and the required pkeyutl raw input behavior. The executable comes from the operator, outside the data root. Require one PEM PUBLIC KEY block containing an Ed25519 SubjectPublicKeyInfo with absent algorithm parameters and a 32-byte key. Reject private keys, certificates, trailing PEM objects, and other key types.

Invoke the executable directly without a shell. Use a private working directory and private temporary files for the public key, signature and PAE. Use fixed argument lists, including `pkeyutl -verify -pubin -inkey KEY -rawin -in PAE -sigfile SIG`. Validate the installation's positive and negative Ed25519 verification behavior with fixed public reference material before relying on it. Recognize signature mismatch only for a verifier result consistent with the supported negative check. Treat missing executables, unsupported behavior, ambiguous failures, timeouts, and output overflows as verifier errors. Sanitize the environment using only required trusted platform values and a controlled empty OpenSSL configuration. Exclude inherited provider and configuration overrides and executable search settings. Terminate and reap on failure and clean up temporary files.

## Interpretation

VERIFIED covers the signature under the supplied public key, the claim body and ID, the selected artifact digest, and the summary policy. The reviewer judges signer trust, report provenance, execution, coverage, and whether the evidence supports the wording.

CI selects a real OpenSSL verifier on Linux. Check a different verifier or native filesystem with both Quick Start stages and the unit suite. For egress, run both stages with network access denied to Python and OpenSSL. For host handling and timing, invoke both stages on synthetic data in the installed host and record the result and elapsed time.
