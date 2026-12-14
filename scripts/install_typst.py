"""Install the Typst command-line tool for the processor's Typst PDF engine.

The processor names the Typst version its engine is written for
(``opensiddur/exporter/typst/typst-version.txt``); ``typst.lock.json`` here holds the checksum
of that release's archive. A processor without the engine installs nothing. A processor that
asks for a version the lock does not list fails the image build: update ``typst.lock.json``.

The binary goes to /usr/local/bin, image-owned; the release's LICENSE, NOTICE and README go to
/usr/share/doc/opensiddur-typst for the software notices.
"""

import hashlib
import io
import json
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

VERSION_FILE = Path("opensiddur/exporter/typst/typst-version.txt")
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


def checked_digest(lock, version, arch):
    """The archive's pinned SHA-256, refusing a version or architecture the lock lacks."""
    if lock["version"] != version:
        raise RuntimeError(
            f"The processor's Typst engine wants Typst {version}; typst.lock.json pins "
            f"{lock['version']}. Update typst.lock.json (version and sha256)."
        )
    digest = lock["sha256"].get(arch)
    if not digest:
        raise RuntimeError(f"typst.lock.json has no checksum for {arch}")
    return digest


def install(data, digest, name, binary_dir, documentation, lock):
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
                "version": lock["version"],
                "source": lock["source"],
                "archive": name + ".tar.xz",
                "sha256": digest,
            },
            indent=2,
        )
    )
    return target


def main(processor, lock_path=Path("typst.lock.json")):
    version = wanted_version(processor)
    if version is None:
        print("The processor has no Typst engine; Typst not installed", flush=True)
        return
    lock = json.loads(Path(lock_path).read_text())
    arch, name = archive_name()
    digest = checked_digest(lock, version, arch)
    url = f"{lock['source']}/releases/download/v{version}/{name}.tar.xz"
    with urllib.request.urlopen(url, timeout=300) as response:
        data = response.read()
    binary = install(
        data,
        digest,
        name,
        Path("/usr/local/bin"),
        Path("/usr/share/doc/opensiddur-typst"),
        lock,
    )
    reported = subprocess.check_output([str(binary), "--version"], text=True)
    if version not in reported:
        raise RuntimeError(f"Installed Typst reports {reported.strip()}")
    if shutil.which("pdftotext") is None:
        raise RuntimeError("The Typst engine needs pdftotext (poppler-utils)")
    print(reported.strip(), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
