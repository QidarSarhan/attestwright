# AttestWright v1 limits

Enforcement and platform coverage are **UNPROVEN**. All sizes below are byte counts unless specified.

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

Collection and verification hash artifacts in bounded chunks. Execution under a 128 MiB process limit remains **UNPROVEN**.

Where directory-relative opens are available, exclusive creation uses a checked parent directory descriptor. On Windows and other platforms without that support, pathname-based creation can briefly create an outside file during a concurrent parent swap, and cleanup depends on the leaf identity remaining reachable. Containment under concurrent replacement remains **UNPROVEN**. The requirement to exclude concurrent untrusted writers applies on all platforms.

## Verifier boundary

Require an explicitly supplied absolute path to a trusted local OpenSSL executable with Ed25519 and the required pkeyutl raw input behavior. The executable comes from the operator, outside the data root. Require one PEM PUBLIC KEY block containing an Ed25519 SubjectPublicKeyInfo with absent algorithm parameters and a 32-byte key. Reject private keys, certificates, trailing PEM objects, and other key types.

Invoke the executable directly without a shell. Use a private working directory and private temporary files for the public key, signature and PAE. Use fixed argument lists, including `pkeyutl -verify -pubin -inkey KEY -rawin -in PAE -sigfile SIG`. Validate the installation's positive and negative Ed25519 verification behavior with fixed public reference material before relying on it. Recognize signature mismatch only for a verifier result consistent with the supported negative check. Treat missing executables, unsupported behavior, ambiguous failures, timeouts, and output overflows as verifier errors. Sanitize the environment using only required trusted platform values and a controlled empty OpenSSL configuration. Exclude inherited provider and configuration overrides and executable search settings. Terminate and reap on failure and clean up temporary files.

## Interpretation

VERIFIED covers the signature under the supplied public key, the claim body and ID, the selected artifact digest, and the summary policy. The reviewer judges signer trust, report provenance, execution, coverage, and whether the evidence supports the wording.

**UNPROVEN:** verifier interoperability and external signing, platform and host execution, host handling of untrusted content, filesystem and parser controls including native Windows junction behavior, verifier timeout behavior, denied-network behavior including the verifier process, packaging, demo output and timing, and name clearance. Public distribution is subject to the owner gates in the portfolio state.
