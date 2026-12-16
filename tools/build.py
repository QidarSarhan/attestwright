"""Validate AttestWright's package sources and build its release bundle."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
SKILL = Path("skills/attestwright")
BUNDLE = "attestwright-skill.zip"
FIXED_TIME = (1980, 1, 1, 0, 0, 0)
MAX_SOURCE_BYTES = 2 * 1024 * 1024
JSON_DEPTH_LIMIT = 8
SKILL_FILES = (
    "SKILL.md",
    "agents/openai.yaml",
    "assets/demo/artifact.txt",
    "assets/demo/bundle.dsse",
    "assets/demo/junit.xml",
    "assets/demo/public.pem",
    "assets/demo/release.attested.md",
    "assets/demo/release.md",
    "assets/demo/release.tampered.md",
    "references/input-format.md",
    "references/limits.md",
    "scripts/attestwright.py",
)
# Pin the shipped synthetic set without running package code.
DEMO_SHA256 = {
    "artifact.txt": "1ff89cdf6155d04b59c3a67d87795c27d969b35467b2a5f4cf262ee27cdcef92",
    "bundle.dsse": "0e62a1066dec0e722709e8387ac41edace18a037d05ca29680dd72739bfd102e",
    "junit.xml": "4a56e69606656dfcc5faa81963b9f1c4c1e598fc89d8d879a931bc2b63bdc5f5",
    "public.pem": "a5674841e117d9623898658702dd01cf5756fb5b5f9e425f21f5d158be9f032f",
    "release.attested.md": "59c0b647a8083e40518231ca80d858a34437a0d89550bb77811f9f2c6081a17b",
    "release.md": "e805b10ad5ba228277dbdb67b120af351d0b7c12fd83d4261f9ef5d7284eb19f",
    "release.tampered.md": "c88761fe63ca5628696e04252efb9b5a6c49a52b926bf58bdec007641a8026b3",
}


class BuildError(Exception):
    """A package input or output failed validation."""


def require_type(path, info, expected):
    reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    if reparse or stat.S_IFMT(info.st_mode) != expected:
        raise BuildError(f"unexpected file type for {path.name}")
    if expected == stat.S_IFREG and (info.st_nlink != 1 or not info.st_ino):
        raise BuildError(f"unusable file identity for {path.name}")


def revision(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def read_source(relative):
    # All path components come from the build's fixed file list.
    path = ROOT
    for part in relative.parts[:-1]:
        path /= part
        require_type(path, path.lstat(), stat.S_IFDIR)
    path /= relative.name
    before = path.lstat()
    require_type(path, before, stat.S_IFREG)
    if before.st_size > MAX_SOURCE_BYTES:
        raise BuildError(f"{relative.as_posix()} exceeds {MAX_SOURCE_BYTES} bytes")
    with path.open("rb") as source:
        opened = os.fstat(source.fileno())
        require_type(path, opened, stat.S_IFREG)
        if (before.st_dev, before.st_ino) != (
            opened.st_dev, opened.st_ino
        ):
            raise BuildError(f"file changed while opening {relative.as_posix()}")
        data = source.read(MAX_SOURCE_BYTES + 1)
        final = os.fstat(source.fileno())
        current = path.lstat()
        require_type(path, final, stat.S_IFREG)
        require_type(path, current, stat.S_IFREG)
        if (len(data) != before.st_size or revision(opened) != revision(final)
                or revision(before) != revision(current)):
            raise BuildError(f"file changed while reading {relative.as_posix()}")
    if not data or len(data) > MAX_SOURCE_BYTES:
        raise BuildError(f"invalid size for {relative.as_posix()}")
    if re.search(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----", data):
        raise BuildError(f"private key marker in {relative.as_posix()}")
    return data


def _check_json_depth(source):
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
                raise BuildError("invalid product manifest JSON depth")
        elif char in "]}":
            depth -= 1
            if depth < 0:
                raise BuildError("invalid product manifest JSON")


def _load_manifest():
    source = read_source(Path("product.json")).decode("utf-8")
    _check_json_depth(source)
    try:
        return json.loads(source)
    except RecursionError as error:
        raise BuildError("invalid product manifest JSON depth") from error


def _validate_demo(files):
    prefix = "assets/demo/"
    demo = {name[len(prefix):]: source for name, source in files.items()
            if name.startswith(prefix)}
    if demo.keys() != DEMO_SHA256.keys():
        raise BuildError("invalid demo fixture set")
    for name, expected in DEMO_SHA256.items():
        if hashlib.sha256(demo[name]).hexdigest() != expected:
            raise BuildError(f"invalid demo fixture {name}")


def validate_metadata(files):
    manifest = _load_manifest()
    if not isinstance(manifest, dict):
        raise BuildError("invalid product manifest")
    version = manifest.get("version")
    if (manifest.get("name") != SKILL.name or not isinstance(version, str)
            or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
            or manifest.get("license") != "Apache-2.0"
            or manifest.get("allow_implicit_invocation") is not False):
        raise BuildError("invalid product identity, version, license, or invocation policy")

    opening, separator, remainder = files["SKILL.md"].decode("utf-8").replace(
        "\r\n", "\n"
    ).partition("\n")
    frontmatter, closing, _ = remainder.partition("\n---\n")
    frontmatter_lines = frontmatter.split("\n")
    if re.search(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\ufffe\uffff]", frontmatter):
        raise BuildError("SKILL.md metadata drift")
    if opening != "---" or not separator or not closing:
        raise BuildError("SKILL.md metadata drift")
    # Validate the package's YAML subset: known keys and single-line scalars.
    quoted = r'"[^"\\\x00-\x1f\x7f-\x9f]+"'
    plain = r"[A-Za-z][^:#\x00-\x1f\x7f-\x9f]*"
    fields = {
        "name": " " + re.escape(SKILL.name),
        "license": " " + re.escape(manifest["license"]),
        "description": rf" (?:{plain}|{quoted})",
        "compatibility": f" {quoted}",
        "metadata": "",
    }
    metadata_fields = {"version": f' "{re.escape(version)}"', "author": f" {quoted}"}
    in_metadata = False
    for line in frontmatter_lines:
        if not line.strip(" ") or line.lstrip(" ").startswith("#"):
            continue
        if line.startswith("  ") and in_metadata:
            key, separator, value = line[2:].partition(":")
            pattern = metadata_fields.pop(key, None)
        else:
            key, separator, value = line.partition(":")
            pattern = fields.pop(key, None)
            in_metadata = key == "metadata"
        if not separator or pattern is None or not re.fullmatch(pattern, value):
            raise BuildError("SKILL.md metadata drift")
    if fields or metadata_fields:
        raise BuildError("SKILL.md metadata drift")

    agent_lines = ["interface:"]
    for field in ("display_name", "short_description", "default_prompt"):
        value = manifest.get(field)
        if not isinstance(value, str) or not value:
            raise BuildError(f"invalid product manifest field {field}")
        agent_lines.append(f"  {field}: {json.dumps(value, ensure_ascii=False)}")
    agent_lines.extend(("policy:", "  allow_implicit_invocation: false"))
    if files["agents/openai.yaml"].decode("utf-8").splitlines() != agent_lines:
        raise BuildError("agents/openai.yaml metadata drift")

    changelog = read_source(Path("CHANGELOG.md")).decode("utf-8").splitlines()
    headings = [line for line in changelog if line.startswith("## ")]
    if not headings or headings[0] not in (f"## {version} (unreleased)", f"## {version} (initial release)"):
        raise BuildError("CHANGELOG.md version drift")
    script = files["scripts/attestwright.py"].decode("utf-8").splitlines()
    if [line for line in script if line.startswith("VERSION =")] != [f'VERSION = "{version}"']:
        raise BuildError("runtime version drift")
    try:
        compile(files["scripts/attestwright.py"], "scripts/attestwright.py", "exec")
    except (SyntaxError, ValueError, RecursionError) as error:
        raise BuildError("runtime script could not be validated") from error
    _validate_demo(files)


def generate_arabic_readme():
    data = read_source(Path("docs/README.ar.md.in"))
    target = ROOT / "README.ar.md"
    try:
        existing = target.lstat()
    except FileNotFoundError:
        pass
    else:
        require_type(target, existing, stat.S_IFREG)
        if read_source(Path(target.name)) == data:
            return
    with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
        staged = Path(temporary) / target.name
        staged.write_bytes(data)
        os.replace(staged, target)


def build_dist(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in sorted(files.items()):
            entry = zipfile.ZipInfo(f"{SKILL.name}/{name}", FIXED_TIME)
            entry.create_system = 3  # Unix mode encoding, independent of the build host.
            mode = 0o755 if name.startswith("scripts/") else 0o644
            entry.external_attr = (stat.S_IFREG | mode) << 16
            archive.writestr(entry, data, compress_type=zipfile.ZIP_STORED)
    payload = buffer.getvalue()
    sums = f"{hashlib.sha256(payload).hexdigest()}  {BUNDLE}\n".encode("ascii")

    publish_dist({BUNDLE: payload, "SHA256SUMS": sums})


def publish_dist(outputs):
    # One writer owns both renames. Never recursively delete a user's dist.
    dist = ROOT / "dist"
    lock = ROOT / ".attestwright-build"
    try:
        lock.mkdir(mode=0o700)
    except FileExistsError:
        raise BuildError("publication busy or interrupted, inspect .attestwright-build")
    previous = lock / "previous"
    staging = lock / "next"
    try:
        try:
            existing = dist.lstat()
        except FileNotFoundError:
            existing = None
        if existing is not None:
            require_type(dist, existing, stat.S_IFDIR)
            with os.scandir(dist) as entries:
                for entry in entries:
                    if entry.name not in outputs:
                        raise BuildError("dist contains unrelated files")
                    target = Path(entry.path)
                    require_type(target, target.lstat(), stat.S_IFREG)
        staging.mkdir()
        for name, data in outputs.items():
            (staging / name).write_bytes(data)
        if existing is not None:
            os.replace(dist, previous)
        try:
            if existing is not None:
                moved = previous.lstat()
                require_type(previous, moved, stat.S_IFDIR)
                if not os.path.samestat(existing, moved):
                    raise BuildError("dist changed during publication")
            os.replace(staging, dist)
        except BaseException:
            if existing is not None:
                os.replace(previous, dist)
            raise
        if existing is not None:
            for name in outputs:
                (previous / name).unlink(missing_ok=True)
            previous.rmdir()
    finally:
        if staging.exists():
            for name in outputs:
                (staging / name).unlink(missing_ok=True)
            staging.rmdir()
        # Keep the backup and lock for manual recovery if rollback failed.
        if not os.path.lexists(previous):
            lock.rmdir()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--check", action="store_true", help="check package sources without writing")
    parser.add_argument("--dist", action="store_true", help="validate and write the release bundle")
    args = parser.parse_args(argv)
    try:
        files = {name: read_source(SKILL / name) for name in SKILL_FILES}
        validate_metadata(files)
        if args.dist or not args.check:
            generate_arabic_readme()
        if args.dist:
            build_dist(files)
    except BuildError as error:
        print(f"build: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        # Omit absolute paths and exception text from the diagnostic.
        print(f"build: filesystem error ({error.__class__.__name__})", file=sys.stderr)
        return 1
    except ValueError:
        print("build: invalid UTF-8 or manifest JSON", file=sys.stderr)
        return 1
    if args.dist:
        print(f"build: dist/{BUNDLE} and dist/SHA256SUMS")
    else:
        print("build: package sources are consistent")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(newline="\n")
    sys.stderr.reconfigure(newline="\n")
    raise SystemExit(main())
