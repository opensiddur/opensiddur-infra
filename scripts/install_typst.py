"""Install the Typst command-line tool for the processor's Typst PDF engine.

The processor names the Typst version its engine is written for
(``opensiddur/exporter/typst/typst-version.txt``), and that is the version installed: nothing
about Typst is pinned here. The archive is checked against the SHA-256 digest GitHub publishes
for the release asset. A processor without the engine installs nothing.

The binary goes to /usr/local/bin, image-owned; the release's LICENSE, NOTICE and README go to
/usr/share/doc/opensiddur-typst for the software notices.
"""

import hashlib
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

VERSION_FILE = Path("opensiddur/exporter/typst/typst-version.txt")
SOURCE = "https://github.com/typst/typst"
RELEASE_API = "https://api.github.com/repos/typst/typst/releases/tags/v{version}"
DOCUMENTS = ("LICENSE", "NOTICE", "README.md")


def wanted_version(processor):
    """The Typst version the processor's engine is written for; None without the engine."""
    path = Path(processor) / VERSION_FILE
    return path.read_text(encoding="utf-8").strip() if path.is_file() else None


def archive_name(machine=None):
    machine = machine or platform.machine()
    arch = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64"}.get(
        machine.lower()
    )
    if arch is None:
        raise RuntimeError(f"No Typst build for {machine}")
    return arch, f"typst-{arch}-unknown-linux-musl"


def published_digest(release, asset):
    """The SHA-256 GitHub publishes for a release asset (its ``digest``, ``sha256:<hex>``)."""
    for item in release.get("assets", []):
        if item.get("name") == asset:
            digest = item.get("digest") or ""
            algorithm, _, value = digest.partition(":")
            if algorithm != "sha256" or len(value) != 64:
                raise RuntimeError(f"GitHub publishes no SHA-256 digest for {asset}")
            return value.lower()
    raise RuntimeError(f"Typst release {release.get('tag_name')} has no asset {asset}")


def fetch(url, accept=None):
    request = urllib.request.Request(url)
    if accept:
        request.add_header("Accept", accept)
    # Optional: an authenticated request is not held to the anonymous API rate limit.
    if url.startswith("https://api.github.com/") and os.environ.get("GITHUB_TOKEN"):
        request.add_header("Authorization", "Bearer " + os.environ["GITHUB_TOKEN"])
    with urllib.request.urlopen(request, timeout=300) as response:
        return response.read()


def install(data, digest, name, binary_dir, documentation, version):
    """Verify the archive, then install its binary and licence documents."""
    actual = hashlib.sha256(data).hexdigest()
    if actual != digest:
        raise RuntimeError(f"Typst archive checksum mismatch: {actual}")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:xz") as archive:
        members = {member.name: member for member in archive.getmembers()}

        def read(filename):
            member = members.get(f"{name}/{filename}")
            if member is None or not member.isfile():
                raise RuntimeError(f"Typst archive has no {filename}")
            return archive.extractfile(member).read()

        binary_dir.mkdir(parents=True, exist_ok=True)
        target = binary_dir / "typst"
        target.write_bytes(read("typst"))
        target.chmod(0o755)
        documentation.mkdir(parents=True, exist_ok=True)
        for filename in DOCUMENTS:
            (documentation / filename).write_bytes(read(filename))
            (documentation / filename).chmod(0o644)
    (documentation / "manifest.json").write_text(
        json.dumps(
            {
                "version": version,
                "source": SOURCE,
                "archive": name + ".tar.xz",
                "sha256": digest,
            },
            indent=2,
        )
    )
    return target


def main(processor):
    version = wanted_version(processor)
    if version is None:
        print("The processor has no Typst engine; Typst not installed", flush=True)
        return
    _, name = archive_name()
    release = json.loads(
        fetch(RELEASE_API.format(version=version), accept="application/vnd.github+json")
    )
    digest = published_digest(release, name + ".tar.xz")
    data = fetch(f"{SOURCE}/releases/download/v{version}/{name}.tar.xz")
    binary = install(
        data,
        digest,
        name,
        Path("/usr/local/bin"),
        Path("/usr/share/doc/opensiddur-typst"),
        version,
    )
    reported = subprocess.check_output([str(binary), "--version"], text=True)
    if version not in reported:
        raise RuntimeError(f"Installed Typst reports {reported.strip()}")
    if shutil.which("pdftotext") is None:
        raise RuntimeError("The Typst engine needs pdftotext (poppler-utils)")
    print(reported.strip(), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
