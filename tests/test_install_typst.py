import hashlib
import importlib.util
import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

scripts = Path(__file__).resolve().parents[1] / "scripts"
spec = importlib.util.spec_from_file_location(
    "install_typst", scripts / "install_typst.py"
)
install_typst = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install_typst)

NAME = "typst-x86_64-unknown-linux-musl"
LOCK = {
    "version": "0.15.1",
    "source": "https://github.com/typst/typst",
    "sha256": {"x86_64": "0" * 64},
}


def archive(files):
    """A synthetic release archive holding ``files`` under the release's directory."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:xz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(f"{NAME}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class InstallTypstTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_the_processor_names_the_version(self):
        processor = self.root / "processor"
        self.assertIsNone(install_typst.wanted_version(processor))
        version = processor / install_typst.VERSION_FILE
        version.parent.mkdir(parents=True)
        version.write_text("0.15.1\n")
        self.assertEqual(install_typst.wanted_version(processor), "0.15.1")

    def test_a_version_the_lock_does_not_pin_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "Update typst.lock.json"):
            install_typst.checked_digest(LOCK, "0.16.0", "x86_64")
        with self.assertRaisesRegex(RuntimeError, "no checksum for aarch64"):
            install_typst.checked_digest(LOCK, "0.15.1", "aarch64")
        self.assertEqual(
            install_typst.checked_digest(LOCK, "0.15.1", "x86_64"), "0" * 64
        )

    def test_architectures(self):
        self.assertEqual(install_typst.archive_name("x86_64"), ("x86_64", NAME))
        self.assertEqual(install_typst.archive_name("aarch64")[0], "aarch64")
        with self.assertRaises(RuntimeError):
            install_typst.archive_name("riscv64")

    def test_a_verified_archive_installs_the_binary_and_its_licences(self):
        data = archive(
            {
                "typst": b"#!binary",
                "LICENSE": b"Apache",
                "NOTICE": b"Notices",
                "README.md": b"Readme",
            }
        )
        digest = hashlib.sha256(data).hexdigest()
        binary = install_typst.install(
            data, digest, NAME, self.root / "bin", self.root / "doc", LOCK
        )
        self.assertEqual(binary.read_bytes(), b"#!binary")
        self.assertEqual(binary.stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.root / "doc/LICENSE").read_text(), "Apache")
        manifest = json.loads((self.root / "doc/manifest.json").read_text())
        self.assertEqual(manifest["version"], "0.15.1")
        self.assertEqual(manifest["sha256"], digest)

    def test_a_changed_archive_installs_nothing(self):
        data = archive({"typst": b"#!binary"})
        with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
            install_typst.install(
                data, "0" * 64, NAME, self.root / "bin", self.root / "doc", LOCK
            )
        self.assertFalse((self.root / "bin/typst").exists())

    def test_the_lock_is_well_formed(self):
        lock = json.loads((scripts.parent / "typst.lock.json").read_text())
        self.assertRegex(lock["version"], r"^\d+\.\d+\.\d+$")
        self.assertRegex(lock["sha256"]["x86_64"], r"^[0-9a-f]{64}$")


if __name__ == "__main__":
    sys.exit(unittest.main())
