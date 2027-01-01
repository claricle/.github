#!/usr/bin/env python3
"""Generate a deterministic CycloneDX 1.5 SBOM for a release staging directory.

Usage:
  python3 generate_sbom.py --staging DIR --output FILE
      [--repository OWNER/REPO] [--version VERSION] [--tool-version VERSION]

Context defaults (matching the GitHub Actions environment):
  --repository    GITHUB_REPOSITORY
  --version       GITHUB_REF_NAME, falling back to GITHUB_SHA
  --tool-version  GITHUB_ACTION_REF, falling back to "unknown"

Every regular, non-hidden file in the staging directory except the SBOM output
itself becomes a component of type "file" with its SHA-256 hash and
properties for its size in bytes and its staged path. Package group/version
are derived from the filename for .gem, .whl, .tgz and .tar.gz artifacts when
the name follows the conventional name-version form.

The output is byte-for-byte deterministic for the same staged files and
metadata inputs: there are no timestamps and no random values, components are
sorted by filename, and serialNumber is a UUID (RFC 4122 variant, version 8)
derived from SHA-256 over the sorted (filename, SHA-256 digest) records of
the staged artifacts. Only the Python standard library is used; no network
access is performed.
"""

import argparse
import hashlib
import json
import os
import posixpath
import re
import sys
import tempfile

TOOL_NAME = "release-provenance"
GEM_NAME_VERSION = re.compile(
    r"^(?P<name>.+)-(?P<version>\d+(?:\.[0-9A-Za-z]+)*)$"
)
ARCHIVE_NAME_VERSION = re.compile(
    r"^(?P<name>.+?)-v?(?P<version>\d+(?:\.[0-9A-Za-z]+)*(?:-[0-9A-Za-z]+)*)$"
)
READ_CHUNK = 1024 * 1024


class SbomError(Exception):
    pass


def sha256_and_size(path):
    """Return (hex SHA-256, byte size) for the file at path."""
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(READ_CHUNK)
            if not chunk:
                break
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def package_identity(filename):
    """Return (group, version) derived from a release artifact filename.

    Returns (None, None) when the filename is not a recognized package
    archive or does not follow the conventional name-version form.
    """
    if filename.endswith(".whl"):
        parts = filename[:-4].split("-")
        if len(parts) in (5, 6) and parts[1][:1].isdigit():
            return parts[0], parts[1]
        return None, None
    if filename.endswith(".gem"):
        match = GEM_NAME_VERSION.match(filename[:-4])
        if match:
            return match.group("name"), match.group("version")
        return None, None
    if filename.endswith(".tar.gz"):
        stem = filename[: -len(".tar.gz")]
    elif filename.endswith(".tgz"):
        stem = filename[:-4]
    else:
        return None, None
    match = ARCHIVE_NAME_VERSION.match(stem)
    if match:
        return match.group("name"), match.group("version")
    return None, None


def deterministic_serial(records):
    """Return a deterministic urn:uuid from sorted (name, sha256) records."""
    payload = "".join(
        f"{name}\0{digest}\n" for name, digest in sorted(records)
    )
    raw = bytearray(hashlib.sha256(payload.encode("utf-8")).digest()[:16])
    raw[6] = (raw[6] & 0x0F) | 0x80  # UUID version 8 (custom, RFC 9562)
    raw[8] = (raw[8] & 0x3F) | 0x80  # RFC 4122 variant
    digits = raw.hex()
    return (
        f"urn:uuid:{digits[0:8]}-{digits[8:12]}-{digits[12:16]}-"
        f"{digits[16:20]}-{digits[20:32]}"
    )


def collect_artifacts(staging, output):
    """Hash the staged artifacts, sorted by filename.

    Files whose name starts with "." are skipped, matching the manifest
    step's shell glob. The SBOM output itself is excluded so regenerating in
    place is idempotent.
    """
    if not os.path.isdir(staging):
        raise SbomError(f"staging directory not found: {staging}")
    output_real = os.path.realpath(output)
    candidates = []
    for entry in os.scandir(staging):
        if entry.name.startswith("."):
            continue
        if not entry.is_file(follow_symlinks=False):
            continue
        if os.path.realpath(entry.path) == output_real:
            continue
        candidates.append((entry.name, entry.path))
    candidates.sort(key=lambda item: item[0])

    artifacts = []
    for name, path in candidates:
        digest, size = sha256_and_size(path)
        artifacts.append((name, digest, size))
    return artifacts


def build_components(artifacts, staging_label):
    components = []
    for name, digest, size in artifacts:
        component = {"type": "file", "name": name}
        group, version = package_identity(name)
        if group is not None:
            component["group"] = group
            component["version"] = version
        component["hashes"] = [{"alg": "SHA-256", "content": digest}]
        staged_path = posixpath.normpath(posixpath.join(staging_label, name))
        component["properties"] = [
            {"name": "release-provenance:size", "value": str(size)},
            {"name": "release-provenance:path", "value": staged_path},
        ]
        components.append(component)
    return components


def build_sbom(staging, output, repository, version, tool_version):
    staging_label = posixpath.normpath(staging.replace(os.sep, "/"))
    artifacts = collect_artifacts(staging, output)
    records = [(name, digest) for name, digest, _size in artifacts]
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": deterministic_serial(records),
        "version": 1,
        "metadata": {
            "tools": {
                "components": [
                    {
                        "type": "application",
                        "name": TOOL_NAME,
                        "version": tool_version,
                    }
                ]
            },
            "component": {
                "type": "application",
                "name": repository,
                "version": version,
            },
        },
        "components": build_components(artifacts, staging_label),
    }


def write_atomic(path, document):
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    data = text.encode("utf-8")
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".sbom-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def resolve_inputs(args):
    repository = (
        args.repository or os.environ.get("GITHUB_REPOSITORY", "")
    ).strip()
    if not repository:
        raise SbomError(
            "repository is required: pass --repository or set "
            "GITHUB_REPOSITORY"
        )
    version = args.version
    if not version:
        version = (
            os.environ.get("GITHUB_REF_NAME", "").strip()
            or os.environ.get("GITHUB_SHA", "").strip()
        )
    if not version:
        raise SbomError(
            "version is required: pass --version or set "
            "GITHUB_REF_NAME/GITHUB_SHA"
        )
    tool_version = (
        args.tool_version
        or os.environ.get("GITHUB_ACTION_REF", "").strip()
        or "unknown"
    )
    return repository, version.strip(), tool_version


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Generate a deterministic CycloneDX 1.5 JSON SBOM for a "
        "release staging directory."
    )
    parser.add_argument(
        "--staging", required=True, help="release staging directory"
    )
    parser.add_argument("--output", required=True, help="SBOM file to write")
    parser.add_argument(
        "--repository",
        default=None,
        help="workspace repository (default: GITHUB_REPOSITORY)",
    )
    parser.add_argument(
        "--version",
        default=None,
        help="workspace version (default: GITHUB_REF_NAME or GITHUB_SHA)",
    )
    parser.add_argument(
        "--tool-version",
        default=None,
        help="release-provenance tool version "
        "(default: GITHUB_ACTION_REF or unknown)",
    )
    return parser.parse_args(argv)


def main(argv):
    args = parse_args(argv)
    repository, version, tool_version = resolve_inputs(args)
    document = build_sbom(
        args.staging, args.output, repository, version, tool_version
    )
    write_atomic(args.output, document)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except SbomError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(1)
