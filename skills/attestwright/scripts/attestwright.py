"""AttestWright command-line runtime."""

import argparse
import base64
import binascii
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import threading
import time
from typing import NamedTuple, Optional
import xml.etree.ElementTree as ET

VERSION = "0.1.0"

ARTIFACT_LIMIT = 67_108_864
JUNIT_LIMIT = 2_097_152
MARKDOWN_LIMIT = 1_048_576
ENVELOPE_LIMIT = 65_536
STATEMENT_LIMIT = 16_384
PUBLIC_PEM_LIMIT = 4_096
VERIFIER_TIMEOUT = 5
VERIFIER_OUTPUT_LIMIT = 4_096
XML_DEPTH_LIMIT = 32
XML_ELEMENT_LIMIT = 50_000
TESTCASE_LIMIT = 10_000
JSON_DEPTH_LIMIT = 8

PAYLOAD_TYPE = "application/vnd.in-toto+json"
STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
PREDICATE_TYPE = "https://omni-mesh.invalid/attestwright/junit-summary/v1"
_ID_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}"
_ID = re.compile(_ID_PATTERN)
_SHA256 = re.compile(r"[0-9a-f]{64}")
_OUTCOME_FIELDS = {"passed", "failed", "errors", "skipped"}
_COUNT_FIELDS = _OUTCOME_FIELDS | {"total"}
_MARKER = re.compile(rf"<!-- (/?ATTEST(?:-EVIDENCE)?): ({_ID_PATTERN}) -->")
_MARKER_CANDIDATE = re.compile(r"<!--\s*(?:/\s*)?ATTEST\b", re.ASCII)
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
_XML_DECLARATION = re.compile(r"^<\?xml[ \t\r\n]+(.*?)\?>", re.DOTALL)
_XML_ENCODING = re.compile(r"""\bencoding\s*=\s*(['"])([^'"]+)\1""")
_XML_TOKENS = re.compile(r"<!--|<!\[CDATA\[|<\?|<!DOCTYPE|<!ENTITY")
_XML_END = {"<!--": "-->", "<![CDATA[": "]]>", "<?": "?>"}
_OUTCOMES = {"failure": "failed", "error": "errors", "skipped": "skipped"}

PATH_LIMIT = 1_024
PATH_COMPONENT_LIMIT = 255
PATH_DEPTH_LIMIT = 32
_DEVICES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    prefix + suffix for prefix in ("COM", "LPT") for suffix in "123456789¹²³"
}
_OPEN_FLAGS = (
    getattr(os, "O_BINARY", 0)
    | getattr(os, "O_NOFOLLOW", 0)
    | getattr(os, "O_NONBLOCK", 0)
)


class FileBoundaryError(ValueError):
    """A bounded diagnostic for a rejected file operation."""


class InputLimitError(FileBoundaryError):
    """A selected file exceeded its byte ceiling."""


class CollectionError(ValueError):
    """A bounded diagnostic for rejected collection input."""


class MarkdownError(CollectionError):
    """A bounded diagnostic for invalid Markdown."""


class EnvelopeError(ValueError):
    """A bounded diagnostic for invalid DSSE framing."""


class StatementError(ValueError):
    """A bounded diagnostic for a rejected statement."""


class EmbeddingError(ValueError):
    """A bounded diagnostic for an envelope that cannot be embedded."""


class Envelope(NamedTuple):
    """Decoded DSSE fields, with the original payload bytes intact."""

    payload_type: str
    payload: bytes
    keyid: str
    signature: bytes


class Claim(NamedTuple):
    """Normalized body, zero-based closing line, and optional envelope bytes."""

    body: bytes
    close_line: int
    envelope: Optional[bytes]


def _relative_parts(relative):
    try:
        if not isinstance(relative, str) or len(relative) > PATH_LIMIT:
            raise FileBoundaryError("Invalid relative path.")
        if len(relative.encode("utf-8")) > PATH_LIMIT:
            raise FileBoundaryError("Invalid relative path.")
        parts = relative.split("/")
        if len(parts) > PATH_DEPTH_LIMIT:
            raise FileBoundaryError("Invalid relative path.")
        for part in parts:
            if (
                not part
                or part.endswith((" ", "."))
                or len(part.encode("utf-8")) > PATH_COMPONENT_LIMIT
                or part.split(".", 1)[0].rstrip(" ").upper() in _DEVICES
                or any(
                    char in '\\:<>"|?*' or ord(char) < 32 or 127 <= ord(char) <= 159
                    for char in part
                )
            ):
                raise FileBoundaryError("Invalid relative path.")
    except UnicodeEncodeError:
        raise FileBoundaryError("Invalid relative path.") from None
    return parts


def _check_type(info, expected_type, *, opened=False):
    if (
        not expected_type(info.st_mode)
        or not info.st_ino
        or (os.name == "nt" and not opened and not hasattr(info, "st_file_attributes"))
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise FileBoundaryError("Unsafe file or directory.")


def _resolve_path(root, relative):
    parts = _relative_parts(relative)
    root = Path(root).absolute()
    if ".." in root.parts or root.drive.startswith(("\\", "/")):
        raise FileBoundaryError("Invalid data root.")
    target = root.joinpath(*parts)
    if root not in target.parents:
        raise FileBoundaryError("Path is outside the data root.")
    for directory in reversed(target.parents):
        _check_type(directory.lstat(), stat.S_ISDIR)
    return target


def _regular_identity(info, *, opened=False):
    _check_type(info, stat.S_ISREG, opened=opened)
    if info.st_nlink != 1:
        raise FileBoundaryError("File must have exactly one link.")
    return info.st_dev, info.st_ino


def _check_open_file(target, fd, expected):
    opened = os.fstat(fd)
    named = target.lstat()
    if (
        _regular_identity(opened, opened=True) != expected
        or _regular_identity(named) != expected
    ):
        raise FileBoundaryError("File identity changed.")
    return opened, named


def _revision(info):
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _ancestor_identities(target):
    identities = []
    for directory in reversed(target.parents):
        info = directory.lstat()
        _check_type(info, stat.S_ISDIR)
        identities.append((info.st_dev, info.st_ino))
    return identities


def read_bounded(root, relative, limit):
    """Read one regular file under root, returning at most limit bytes."""
    return _read_bounded(root, relative, limit, hash_only=False)


def _artifact_digest(root, relative):
    return _read_bounded(root, relative, ARTIFACT_LIMIT, hash_only=True)


def _read_bounded(root, relative, limit, *, hash_only):
    if limit < 0:
        raise FileBoundaryError("Invalid byte limit.")
    try:
        target = _resolve_path(root, relative)
        before_ancestors = _ancestor_identities(target)
        info = target.lstat()
        identity = _regular_identity(info)
        if info.st_size > limit:
            raise InputLimitError("Input exceeds byte limit.")
        fd = os.open(target, os.O_RDONLY | _OPEN_FLAGS)
        try:
            opened, named = _check_open_file(target, fd, identity)
            if _revision(named) != _revision(info) or opened.st_size != info.st_size:
                raise FileBoundaryError("Input changed while opening.")
            if _ancestor_identities(target) != before_ancestors:
                raise FileBoundaryError("Unsafe file or directory.")
            capacity = info.st_size
            digest = hashlib.sha256() if hash_only else None
            if not hash_only:
                data = bytearray(capacity)
                view = memoryview(data)
            offset = 0
            while offset <= limit:
                chunk = os.read(fd, min(65_536, limit + 1 - offset))
                if not chunk:
                    final, current = _check_open_file(target, fd, identity)
                    if (offset != capacity or _revision(final) != _revision(opened)
                            or _revision(current) != _revision(info)
                            or _ancestor_identities(target) != before_ancestors):
                        raise FileBoundaryError("Input changed while reading.")
                    if hash_only:
                        return digest.hexdigest()
                    view.release()
                    return data
                if offset + len(chunk) > limit:
                    raise InputLimitError("Input exceeds byte limit.")
                if offset + len(chunk) > capacity:
                    raise FileBoundaryError("Input changed while reading.")
                if hash_only:
                    digest.update(chunk)
                else:
                    view[offset:offset + len(chunk)] = chunk
                offset += len(chunk)
            raise FileBoundaryError("Input exceeds byte limit.")
        finally:
            os.close(fd)
    except MemoryError:
        raise FileBoundaryError("Could not read input file.") from None
    except OSError:
        raise FileBoundaryError("Could not read input file.") from None


_PIN_OUTPUT_PARENT = (
    hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW")
    and {os.open, os.stat, os.unlink, os.link} <= os.supports_dir_fd
)


def _remove_partial(path, identity, dir_options):
    if _regular_identity(os.stat(path, follow_symlinks=False, **dir_options)) != identity:
        raise FileBoundaryError("Partial output identity changed.")
    os.unlink(path, **dir_options)


def write_new(root, relative, data, limit):
    """Create one bounded file exclusively under root."""
    if not isinstance(data, (bytes, bytearray)):
        raise FileBoundaryError("Output must be bytes.")
    if len(data) > limit:
        raise FileBoundaryError("Output exceeds byte limit.")
    identity = None
    parent_fd = None
    dir_options = {}
    try:
        remaining = memoryview(data)
        target = _resolve_path(root, relative)
        before_ancestors = _ancestor_identities(target)
        staging = target.with_name(".attestwright-" + secrets.token_hex(16))
        destination = staging
        publish = target
        link_options = {}
        if _PIN_OUTPUT_PARENT:
            parent_fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            parent = os.fstat(parent_fd)
            _check_type(parent, stat.S_ISDIR, opened=True)
            if (parent.st_dev, parent.st_ino) != before_ancestors[-1]:
                raise FileBoundaryError("Unsafe file or directory.")
            destination = staging.name
            publish = target.name
            link_options = {"src_dir_fd": parent_fd, "dst_dir_fd": parent_fd}
            dir_options = {"dir_fd": parent_fd}
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _OPEN_FLAGS,
                     0o600, **dir_options)
        try:
            identity = _regular_identity(os.fstat(fd), opened=True)
            _check_open_file(staging, fd, identity)
            if _ancestor_identities(target) != before_ancestors:
                raise FileBoundaryError("Unsafe file or directory.")
            while remaining:
                written = os.write(fd, remaining)
                if written <= 0:
                    raise FileBoundaryError("Could not complete output write.")
                remaining = remaining[written:]
            _check_open_file(staging, fd, identity)
            if _ancestor_identities(target) != before_ancestors:
                raise FileBoundaryError("Unsafe file or directory.")
        finally:
            os.close(fd)
        if (_ancestor_identities(target) != before_ancestors
                or _regular_identity(staging.lstat()) != identity):
            raise FileBoundaryError("Unsafe output staging path.")
        # replace() would overwrite a competing creator. Link the complete
        # file exclusively, then drop its private name before returning.
        os.link(destination, publish, **link_options)
        identity = None
        os.unlink(destination, **dir_options)
    except (OSError, FileBoundaryError, MemoryError) as error:
        if identity is not None:
            try:
                _remove_partial(destination, identity, dir_options)
            except FileNotFoundError:
                pass
            except (OSError, FileBoundaryError, MemoryError):
                raise FileBoundaryError("Could not safely remove partial output.") from None
        if isinstance(error, FileBoundaryError):
            raise
        raise FileBoundaryError("Could not create output file.") from None
    finally:
        if parent_fd is not None:
            os.close(parent_fd)


def _decode_utf8(data, limit, error_type, label):
    if len(data) > limit:
        raise error_type(f"{label} exceeds byte limit.")
    try:
        decoded = data.decode("utf-8")
    except UnicodeDecodeError:
        raise error_type(f"{label} must be UTF-8.") from None
    if decoded.startswith("\ufeff"):
        raise error_type(f"{label} must not contain a BOM.")
    return decoded


def _require_id(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise CollectionError("Invalid identifier.")


def _decode_base64(value, limit, error_type, label):
    if not isinstance(value, str) or not value or len(value) > 4 * ((limit + 2) // 3):
        raise error_type(f"Invalid {label} base64 length or type.")
    try:
        encoded = value.encode("ascii")
        decoded = base64.b64decode(encoded, validate=True)
    except (UnicodeEncodeError, binascii.Error):
        raise error_type(f"Invalid {label} base64.") from None
    if len(decoded) > limit or base64.b64encode(decoded) != encoded:
        raise error_type(f"Invalid {label} base64.")
    return decoded


def parse_claims(data):
    """Read all claim blocks and their optional evidence framing."""
    markdown = _decode_utf8(data, MARKDOWN_LIMIT, MarkdownError, "Markdown")
    markdown = markdown.replace("\r\n", "\n")
    if "\r" in markdown:
        raise MarkdownError("Markdown contains a lone CR.")
    if any("\n" in match.group() for match in _MARKER_CANDIDATE.finditer(markdown)):
        raise MarkdownError("Malformed Markdown marker.")
    lines = markdown.split("\n")
    claims = {}
    active_id = None
    fence = None
    in_comment = False
    index = 0
    while index < len(lines):
        line = lines[index]
        marker = _MARKER.fullmatch(line)
        if marker:
            if fence:
                raise MarkdownError("Markdown marker appears in fenced code.")
            if in_comment:
                raise MarkdownError("Markdown marker appears in an HTML comment.")
            kind, claim_id = marker.groups()
            if kind == "ATTEST" and active_id is None and claim_id not in claims:
                active_id = claim_id
                body_start = index + 1
            elif kind == "/ATTEST" and claim_id == active_id:
                body = "\n".join(lines[body_start:index]) + "\n"
                if not body.strip():
                    raise MarkdownError("Claim body is empty.")
                close_line = index
                envelope = None
                evidence_open = f"<!-- ATTEST-EVIDENCE: {claim_id} -->"
                evidence_close = f"<!-- /ATTEST-EVIDENCE: {claim_id} -->"
                if index + 1 < len(lines) and lines[index + 1] == evidence_open:
                    if index + 3 >= len(lines) or lines[index + 3] != evidence_close:
                        raise MarkdownError("Invalid evidence block.")
                    envelope = _decode_base64(lines[index + 2], ENVELOPE_LIMIT, MarkdownError, "evidence")
                    index += 3
                claims[claim_id] = Claim(body.encode("utf-8"), close_line, envelope)
                active_id = None
            else:
                raise MarkdownError("Unexpected or duplicate Markdown marker.")
        elif _MARKER_CANDIDATE.search(line):
            raise MarkdownError("Malformed Markdown marker.")
        elif in_comment:
            in_comment = "-->" not in line
        elif not fence and re.match(r" {0,3}<!--", line):
            # A CommonMark comment block consumes its entire closing line.
            in_comment = "-->" not in line
        else:
            fence_line = _FENCE.fullmatch(line)
            if fence_line:
                run, rest = fence_line.groups()
                if fence:
                    if run[0] == fence[0] and len(run) >= len(fence) and not rest.strip(" \t"):
                        fence = None
                elif run[0] == "~" or "`" not in rest:
                    fence = run
        index += 1
    if active_id is not None:
        raise MarkdownError("Claim block is not closed.")
    return claims


class _JUnitSummary:
    """XML parser target that retains only ancestry and derived counts."""

    def __init__(self):
        self.stack = []
        self.elements = 0
        self.outcome = None
        self.counts = dict(total=0, passed=0, failed=0, errors=0, skipped=0)

    def start_ns(self, prefix, uri):
        raise CollectionError("JUnit namespaces are unsupported.")

    def start(self, tag, attributes):
        self.elements += 1
        if self.elements > XML_ELEMENT_LIMIT or len(self.stack) >= XML_DEPTH_LIMIT:
            raise CollectionError("JUnit element or depth limit exceeded.")
        if tag.startswith("{") or any(name.startswith("{") for name in attributes):
            raise CollectionError("JUnit namespaces are unsupported.")
        if not self.stack:
            valid = tag in ("testsuites", "testsuite")
        else:
            parent = self.stack[-1]
            valid = True
            if tag == "testsuites":
                valid = False
            elif tag == "testsuite":
                valid = parent in ("testsuites", "testsuite")
            elif tag == "testcase":
                valid = parent == "testsuite"
            elif tag in _OUTCOMES:
                valid = parent == "testcase" and self.outcome is None
                self.outcome = _OUTCOMES[tag]
        if not valid:
            raise CollectionError("Invalid JUnit structure or outcome.")
        if tag == "testcase":
            self.counts["total"] += 1
            if self.counts["total"] > TESTCASE_LIMIT:
                raise CollectionError("JUnit testcase limit exceeded.")
        self.stack.append(tag)

    def end(self, tag):
        self.stack.pop()
        if tag == "testcase":
            self.counts[self.outcome or "passed"] += 1
            self.outcome = None

    def close(self):
        if not self.counts["total"]:
            raise CollectionError("JUnit report contains no testcases.")
        return self.counts


def parse_junit(data):
    """Parse bounded UTF-8 JUnit and return the five outcome counts."""
    xml = _decode_utf8(data, JUNIT_LIMIT, CollectionError, "JUnit XML")
    if "\x00" in xml:
        raise CollectionError("JUnit XML contains a NUL.")
    declaration = _XML_DECLARATION.match(xml)
    if declaration:
        encoding = _XML_ENCODING.search(declaration.group(1))
        if encoding and encoding.group(2).lower() != "utf-8":
            raise CollectionError("JUnit XML must declare UTF-8.")
    offset = 0
    while token := _XML_TOKENS.search(xml, offset):
        terminator = _XML_END.get(token.group())
        if terminator is None:
            raise CollectionError("JUnit DTD and entity declarations are unsupported.")
        end = xml.find(terminator, token.end())
        if end < 0:
            raise CollectionError("Malformed JUnit XML.")
        offset = end + len(terminator)
    parser = ET.XMLParser(target=_JUnitSummary())
    try:
        parser.feed(xml)
        return parser.close()
    except ET.ParseError:
        raise CollectionError("Malformed JUnit XML.") from None


def collect(root, input_file, artifact, subject_name, claims_file, claim_id, out):
    """Collect one canonical statement into a fresh destination under root."""
    _require_id(subject_name)
    _require_id(claim_id)
    counts = parse_junit(read_bounded(root, input_file, JUNIT_LIMIT))
    claims = parse_claims(read_bounded(root, claims_file, MARKDOWN_LIMIT))
    if claim_id not in claims:
        raise CollectionError("Selected claim is missing.")
    artifact_digest = _artifact_digest(root, artifact)
    statement = {
        "_type": STATEMENT_TYPE,
        "subject": [{"name": subject_name, "digest": {"sha256": artifact_digest}}],
        "predicateType": PREDICATE_TYPE,
        "predicate": {
            "claim_id": claim_id,
            "claim_sha256": hashlib.sha256(claims[claim_id].body).hexdigest(),
            "counts": counts,
        },
    }
    serialized = json.dumps(statement, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    write_new(root, out, (serialized + "\n").encode("utf-8"), STATEMENT_LIMIT)


def _check_json_depth(source, error_type):
    depth = 0
    in_string = False
    escaped = False
    for char in source:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > JSON_DEPTH_LIMIT:
                raise error_type("JSON depth limit exceeded.")
        elif char in "]}":
            depth -= 1
            if depth < 0:
                raise error_type("Invalid JSON.")


def _strict_json(data, limit, error_type, label):
    source = _decode_utf8(data, limit, error_type, label)
    _check_json_depth(source, error_type)

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise error_type("Duplicate JSON key.")
            result[key] = value
        return result

    def reject_number(value):
        raise error_type("Invalid JSON number.")

    def bounded_integer(value):
        if len(value.lstrip("-")) > len(str(TESTCASE_LIMIT)):
            raise error_type("JSON integer exceeds count range.")
        return int(value)

    try:
        return json.loads(
            source,
            object_pairs_hook=unique_object,
            parse_constant=reject_number,
            parse_float=reject_number,
            parse_int=bounded_integer,
        )
    except json.JSONDecodeError:
        raise error_type(f"Invalid {label} JSON.") from None


def _has_fields(value, fields):
    return isinstance(value, dict) and value.keys() == fields


def _matches(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def parse_envelope(data):
    """Parse DSSE framing while retaining the exact statement bytes."""
    envelope = _strict_json(data, ENVELOPE_LIMIT, EnvelopeError, "DSSE envelope")
    if not _has_fields(envelope, {"payloadType", "payload", "signatures"}):
        raise EnvelopeError("Invalid DSSE envelope fields.")
    if envelope["payloadType"] != PAYLOAD_TYPE:
        raise EnvelopeError("Unsupported DSSE payload type.")
    signatures = envelope["signatures"]
    if not isinstance(signatures, list) or len(signatures) != 1:
        raise EnvelopeError("DSSE requires exactly one signature.")
    signature = signatures[0]
    if not _has_fields(signature, {"keyid", "sig"}):
        raise EnvelopeError("Invalid DSSE signature fields.")
    keyid = signature["keyid"]
    if keyid != "" and not _matches(keyid, _ID):
        raise EnvelopeError("Invalid DSSE key ID.")
    payload = _decode_base64(envelope["payload"], STATEMENT_LIMIT, EnvelopeError, "payload")
    signature_bytes = _decode_base64(signature["sig"], 64, EnvelopeError, "signature")
    if len(signature_bytes) != 64:
        raise EnvelopeError("Invalid Ed25519 signature length.")
    return Envelope(PAYLOAD_TYPE, payload, keyid, signature_bytes)


def parse_statement(data):
    """Validate the v1 schema and return the decoded statement."""
    statement = _strict_json(data, STATEMENT_LIMIT, StatementError, "Statement")
    if not _has_fields(statement, {"_type", "subject", "predicateType", "predicate"}):
        raise StatementError("Invalid statement fields.")
    if statement["_type"] != STATEMENT_TYPE or statement["predicateType"] != PREDICATE_TYPE:
        raise StatementError("Unsupported statement or predicate type.")
    subjects = statement["subject"]
    if not isinstance(subjects, list) or len(subjects) != 1:
        raise StatementError("Statement requires exactly one subject.")
    subject = subjects[0]
    if not _has_fields(subject, {"name", "digest"}) or not _matches(subject["name"], _ID):
        raise StatementError("Invalid statement subject.")
    digest = subject["digest"]
    if not _has_fields(digest, {"sha256"}) or not _matches(digest["sha256"], _SHA256):
        raise StatementError("Invalid subject digest.")
    predicate = statement["predicate"]
    if not _has_fields(predicate, {"claim_id", "claim_sha256", "counts"}):
        raise StatementError("Invalid predicate fields.")
    if not _matches(predicate["claim_id"], _ID) or not _matches(predicate["claim_sha256"], _SHA256):
        raise StatementError("Invalid predicate claim binding.")
    counts = predicate["counts"]
    if not _has_fields(counts, _COUNT_FIELDS) or any(
        type(count) is not int or not 0 <= count <= TESTCASE_LIMIT for count in counts.values()
    ):
        raise StatementError("Invalid statement counts.")
    if not counts["total"] or counts["total"] != sum(counts[field] for field in _OUTCOME_FIELDS):
        raise StatementError("Inconsistent statement counts.")
    return statement


def pae(payload_type, payload):
    """Build DSSE pre-authentication encoding over the original payload."""
    type_bytes = payload_type.encode("utf-8")
    return b" ".join((
        b"DSSEv1", str(len(type_bytes)).encode("ascii"), type_bytes,
        str(len(payload)).encode("ascii"), payload,
    ))


def embed(root, claims_file, claim_id, bundle, out):
    """Bind one envelope to a claim and exclusively write a new copy."""
    _require_id(claim_id)
    markdown = read_bounded(root, claims_file, MARKDOWN_LIMIT)
    claim = parse_claims(markdown).get(claim_id)
    if claim is None:
        raise EmbeddingError("Selected claim is missing.")
    raw_envelope = read_bounded(root, bundle, ENVELOPE_LIMIT)
    statement = parse_statement(parse_envelope(raw_envelope).payload)
    predicate = statement["predicate"]
    if predicate["claim_id"] != claim_id:
        raise EmbeddingError("Statement claim ID does not match.")
    if predicate["claim_sha256"] != hashlib.sha256(claim.body).hexdigest():
        raise EmbeddingError("Statement claim digest does not match.")
    if claim.envelope is not None:
        if claim.envelope != raw_envelope:
            raise EmbeddingError("Selected claim already has different evidence.")
        write_new(root, out, markdown, MARKDOWN_LIMIT)
        return

    lines = markdown.split(b"\n")
    insertion = claim.close_line + 1
    at_eof = insertion == len(lines)
    line_with_ending = claim.close_line - 1 if at_eof else claim.close_line
    ending = b"\r" if lines[line_with_ending].endswith(b"\r") else b""
    evidence_lines = [
        f"<!-- ATTEST-EVIDENCE: {claim_id} -->".encode("ascii"),
        base64.b64encode(raw_envelope),
        f"<!-- /ATTEST-EVIDENCE: {claim_id} -->".encode("ascii"),
    ]
    inserted = [line + ending for line in evidence_lines]
    if at_eof:
        lines[claim.close_line] += ending
        inserted[-1] = evidence_lines[-1]
    lines[insertion:insertion] = inserted
    write_new(root, out, b"\n".join(lines), MARKDOWN_LIMIT)


class PublicKeyError(ValueError):
    """A rejected public key."""


class VerifierError(ValueError):
    """The selected verifier could not give a supported answer."""


_ED25519_SPKI = bytes.fromhex("302a300506032b6570032100")
_PUBLIC_PEM = re.compile(
    rb"-----BEGIN PUBLIC KEY-----\r?\n"
    rb"([A-Za-z0-9+/=]+(?:\r?\n[A-Za-z0-9+/=]+)*)\r?\n"
    rb"-----END PUBLIC KEY-----(?:\r?\n)?"
)

# RFC 8032 section 7.1, TEST 2. The negative check changes the message byte.
_PROBE_PUBLIC = bytes.fromhex(
    "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c"
)
_PROBE_SIGNATURE = bytes.fromhex(
    "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
    "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"
)


def _public_pem(der):
    return b"-----BEGIN PUBLIC KEY-----\n" + base64.b64encode(der) + b"\n-----END PUBLIC KEY-----\n"


def parse_public_key(data):
    """Validate one Ed25519 SPKI and return normalized PEM."""
    match = _PUBLIC_PEM.fullmatch(data) if len(data) <= PUBLIC_PEM_LIMIT else None
    if match is None:
        raise PublicKeyError("Expected one Ed25519 public key.")
    encoded = b"".join(match[1].splitlines()).decode("ascii")
    der = _decode_base64(encoded, 44, PublicKeyError, "public key")
    if len(der) != 44 or not der.startswith(_ED25519_SPKI):
        raise PublicKeyError("Expected an Ed25519 public key.")
    return _public_pem(der)


def _verifier_path(openssl, root):
    executable = Path(openssl)
    if (
        not executable.is_absolute()
        or executable.anchor.startswith(("\\\\", "//"))
        or ".." in executable.parts
        or (os.name == "nt" and (
            executable.suffix.lower() != ".exe"
            or any(":" in part for part in executable.parts[1:])
        ))
    ):
        raise VerifierError("Expected an absolute local OpenSSL executable path.")
    resolved_root = Path(root).resolve(strict=True)
    resolved = executable.resolve(strict=True)
    if (
        executable == resolved_root or resolved_root in executable.parents
        or resolved == resolved_root or resolved_root in resolved.parents
        or resolved.anchor.startswith(("\\\\", "//"))
        or (os.name == "nt" and resolved.suffix.lower() != ".exe")
        or not resolved.is_file()
    ):
        raise VerifierError("OpenSSL must be a local executable outside the data root.")
    return resolved


def _normalize_verifier_output(output):
    """Mask the per-run thread id that OpenSSL 3.5 prefixes to error-queue lines."""
    return re.sub(rb"(?m)^[0-9A-Fa-f]{8,16}:error:", b"ERRORID:error:", output)


def _verifier_result(code, output):
    failure = any(
        line.strip().lower() in (
            b"signature verification failure", b"verification failure", b"signature mismatch",
        )
        for line in output.splitlines()
    )
    if code == 0 and not failure:
        return True
    if code == 1 and failure:
        return False
    return None


def _run_verifier(executable, directory, environment):
    command = [
        str(executable), "pkeyutl", "-verify", "-pubin", "-inkey", "key.pem",
        "-rawin", "-in", "message.bin", "-sigfile", "signature.bin",
    ]
    deadline = time.monotonic() + VERIFIER_TIMEOUT
    with subprocess.Popen(
        command, cwd=directory, env=environment, shell=False,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        bufsize=0,
    ) as process:
        output = bytearray()
        read_errors = []

        def drain():
            try:
                while len(output) <= VERIFIER_OUTPUT_LIMIT:
                    chunk = process.stdout.read(VERIFIER_OUTPUT_LIMIT + 1 - len(output))
                    if not chunk:
                        break
                    output.extend(chunk)
            except OSError as error:
                read_errors.append(error)

        reader = threading.Thread(target=drain, daemon=True)
        try:
            reader.start()
            reader.join(max(0, deadline - time.monotonic()))
            if reader.is_alive():
                raise VerifierError("OpenSSL timed out.")
            if read_errors or len(output) > VERIFIER_OUTPUT_LIMIT:
                raise VerifierError("Could not capture bounded OpenSSL output.")
            code = process.wait(timeout=max(0, deadline - time.monotonic()))
            return code, _normalize_verifier_output(bytes(output))
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def _verify_signature(openssl, root, public_pem, message, signature):
    try:
        executable = _verifier_path(openssl, root)
        with tempfile.TemporaryDirectory(prefix="attestwright-") as temporary:
            directory = Path(temporary)
            config = directory / "openssl.cnf"
            config.touch(mode=0o600, exist_ok=False)
            environment = {"OPENSSL_CONF": str(config)}
            if os.name == "nt":
                system_root = Path(os.environ.get("SystemRoot", ""))
                if not system_root.is_absolute() or system_root.drive.startswith(("\\", "/")):
                    raise VerifierError("Windows system directory is unavailable.")
                environment["SystemRoot"] = str(system_root)

            def run(key, data, sig):
                for name, content in (
                    ("key.pem", key), ("message.bin", data), ("signature.bin", sig),
                ):
                    fd = os.open(directory / name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC
                                 | getattr(os, "O_BINARY", 0), 0o600)
                    with os.fdopen(fd, "wb") as file:
                        file.write(content)
                return _run_verifier(executable, directory, environment)

            probe_key = _public_pem(_ED25519_SPKI + _PROBE_PUBLIC)
            positive = run(probe_key, b"\x72", _PROBE_SIGNATURE)
            negative = run(probe_key, b"\x73", _PROBE_SIGNATURE)
            if _verifier_result(*positive) is not True or _verifier_result(*negative) is not False:
                raise VerifierError("OpenSSL failed the Ed25519 reference checks.")
            actual = _verifier_result(*run(public_pem, message, signature))
            if actual is None:
                raise VerifierError("OpenSSL returned an unsupported verification result.")
            return actual
    except VerifierError:
        raise
    except (OSError, ValueError, TypeError, RuntimeError, subprocess.TimeoutExpired):
        raise VerifierError("Could not complete OpenSSL verification.") from None


def verify(root, claims_file, claim_id, artifact, pubkey, openssl):
    """Verify one claim and return a structured result for the CLI."""
    valid_id = _matches(claim_id, _ID)
    checks = dict.fromkeys(("signature", "schema", "claim_id", "claim_digest",
                            "artifact_digest", "policy"))
    result = {
        "schema_version": 1, "claim_id": claim_id if valid_id else None,
        "checks": checks, "evidence_summary": None,
    }

    def finish(status, reason):
        return dict(result, status=status, reason=reason)

    if not valid_id:
        return finish("ERROR", "INVALID_INPUT")
    try:
        claim = parse_claims(read_bounded(root, claims_file, MARKDOWN_LIMIT)).get(claim_id)
        if claim is None:
            return finish("MISSING", "CLAIM_MISSING")
        if claim.envelope is None:
            return finish("MISSING", "EVIDENCE_MISSING")
        envelope = parse_envelope(claim.envelope)
        public_pem = parse_public_key(read_bounded(root, pubkey, PUBLIC_PEM_LIMIT))
        checks["signature"] = _verify_signature(
            openssl, root, public_pem, pae(envelope.payload_type, envelope.payload),
            envelope.signature,
        )
        if not checks["signature"]:
            return finish("TAMPERED", "SIGNATURE_MISMATCH")
        checks["schema"] = False
        statement = parse_statement(envelope.payload)
        checks["schema"] = True
        predicate = statement["predicate"]
        counts = predicate["counts"]
        result["evidence_summary"] = counts

        checks["claim_id"] = predicate["claim_id"] == claim_id
        if not checks["claim_id"]:
            return finish("TAMPERED", "CLAIM_ID_MISMATCH")
        checks["claim_digest"] = predicate["claim_sha256"] == hashlib.sha256(claim.body).hexdigest()
        if not checks["claim_digest"]:
            return finish("TAMPERED", "CLAIM_DIGEST_MISMATCH")
        checks["artifact_digest"] = (
            statement["subject"][0]["digest"]["sha256"] == _artifact_digest(root, artifact)
        )
        if not checks["artifact_digest"]:
            return finish("TAMPERED", "ARTIFACT_DIGEST_MISMATCH")
        checks["policy"] = counts["passed"] > 0 and counts["failed"] == counts["errors"] == 0
        if not checks["policy"]:
            return finish("POLICY_DENIED", "SUMMARY_POLICY_FAILED")
        return finish("VERIFIED", "VERIFIED")
    except MemoryError:
        return finish("ERROR", "INVALID_INPUT")
    except (FileBoundaryError, MarkdownError, EnvelopeError, PublicKeyError,
            VerifierError, StatementError) as error:
        reasons = {
            FileBoundaryError: "INVALID_INPUT",
            InputLimitError: "INPUT_BYTE_LIMIT_EXCEEDED",
            MarkdownError: "INVALID_MARKDOWN",
            EnvelopeError: "INVALID_ENVELOPE",
            PublicKeyError: "INVALID_PUBLIC_KEY",
            VerifierError: "VERIFIER_ERROR",
            StatementError: "INVALID_STATEMENT",
        }
        return finish("ERROR", reasons[type(error)])


class _ArgumentParser(argparse.ArgumentParser):
    """Argument parser with a single bounded diagnostic line."""

    def error(self, message):
        self.print_usage(sys.stderr)
        prefix = f"{self.prog}: error: "
        escaped = message.encode("unicode_escape").decode("ascii", "backslashreplace")
        print(prefix + escaped[:511 - len(prefix)], file=sys.stderr)
        raise SystemExit(2)


def _add_claim_options(parser, claims_flag="--claims"):
    parser.add_argument("--root", required=True, metavar="DIR")
    parser.add_argument(claims_flag, dest="claims_file", required=True, metavar="REL")
    parser.add_argument("--claim-id", required=True, metavar="ID")


def _add_verify_options(parser, claims_flag):
    _add_claim_options(parser, claims_flag)
    parser.add_argument("--artifact", required=True, metavar="REL")
    parser.add_argument("--pubkey", required=True, metavar="REL")
    parser.add_argument("--openssl", required=True, metavar="EXE")


class ResultOutputError(Exception):
    """The CLI could not deliver its result to stdout."""


def _emit_result(result, output_format, *, synthetic=False):
    if output_format == "json":
        lines = [json.dumps(result, sort_keys=True, separators=(",", ":"))]
    else:
        label = "Synthetic demo | " if synthetic else ""
        lines = [f"{label}{result['status']} {result['reason']} (claim {result['claim_id'] or '-'})"]
        summary = result["evidence_summary"]
        if summary is not None:
            lines.append("JUnit summary: " + ", ".join(
                f"{field}={summary[field]}"
                for field in ("total", "passed", "failed", "errors", "skipped")
            ))
    try:
        print("\n".join(lines), flush=True)
    except OSError as error:
        raise ResultOutputError from error
    if result["status"] == "ERROR":
        print(f"attestwright: {result['reason']}", file=sys.stderr)
        return 2
    return 0 if result["status"] == "VERIFIED" else 1


def main(argv=None):
    parser = _ArgumentParser(prog="attestwright", allow_abbrev=False)
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_ArgumentParser)

    collection = commands.add_parser("collect", allow_abbrev=False)
    _add_claim_options(collection)
    collection.add_argument("--input", required=True, metavar="REL")
    collection.add_argument("--artifact", required=True, metavar="REL")
    collection.add_argument("--subject-name", required=True, metavar="ID")
    collection.add_argument("--out", required=True, metavar="REL")

    embedding = commands.add_parser("embed", allow_abbrev=False)
    _add_claim_options(embedding)
    embedding.add_argument("--bundle", required=True, metavar="REL")
    embedding.add_argument("--out", required=True, metavar="REL")

    verification = commands.add_parser("verify", allow_abbrev=False)
    _add_verify_options(verification, "--claims")
    verification.add_argument("--format", choices=("text", "json"), default="text")

    skill = commands.add_parser("skill", allow_abbrev=False)
    skill_commands = skill.add_subparsers(dest="skill_command", required=True, parser_class=_ArgumentParser)
    skill_verify = skill_commands.add_parser("verify", allow_abbrev=False)
    _add_verify_options(skill_verify, "--claims-file")
    skill_verify.set_defaults(format="json")

    demo = commands.add_parser("demo", allow_abbrev=False)
    demo.add_argument("--openssl", required=True, metavar="EXE")
    demo.add_argument("--stage", choices=("intact", "tampered"), default="intact")
    demo.add_argument("--format", choices=("text", "json"), default="text")

    args = parser.parse_args(argv)
    if args.command == "demo":
        root = Path(__file__).absolute().parent.parent / "assets" / "demo"
        claims = "release.attested.md" if args.stage == "intact" else "release.tampered.md"
        result = verify(root, claims, "demo-test", "artifact.txt", "public.pem", args.openssl)
        # Keep the JSON schema identical to verify. Label the demo on stderr.
        if args.format == "json":
            print("Synthetic demo", file=sys.stderr)
        return _emit_result(result, args.format, synthetic=True)
    if args.command in ("verify", "skill"):
        result = verify(
            args.root, args.claims_file, args.claim_id, args.artifact, args.pubkey, args.openssl,
        )
        return _emit_result(result, args.format)

    try:
        if args.command == "collect":
            collect(
                args.root, args.input, args.artifact, args.subject_name,
                args.claims_file, args.claim_id, args.out,
            )
        else:
            embed(args.root, args.claims_file, args.claim_id, args.bundle, args.out)
    except InputLimitError:
        print("attestwright: Input exceeds byte limit.", file=sys.stderr)
        return 2
    except (FileBoundaryError, CollectionError, EnvelopeError, StatementError,
            EmbeddingError, MemoryError):
        print(f"attestwright: {args.command} rejected the input or destination.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(newline='\n')
    sys.stderr.reconfigure(newline='\n')
    try:
        raise SystemExit(main())
    except ResultOutputError:
        # Discard any buffered bytes on shutdown so CPython keeps the exit code.
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        print("attestwright: RESULT_OUTPUT_ERROR", file=sys.stderr)
        raise SystemExit(2) from None
