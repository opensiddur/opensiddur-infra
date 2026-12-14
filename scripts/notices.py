#!/usr/bin/env python3
"""Publish license texts present in installed distributions and the system packages' copyright files."""

import importlib.metadata
import json
import os
from pathlib import Path

#: Where each distribution the image may be built on lists its packages and licenses.
DISTRIBUTIONS = {
    "debian": (
        "Debian",
        "https://packages.debian.org/",
        "https://www.debian.org/legal/licenses/",
    ),
    "ubuntu": (
        "Ubuntu",
        "https://packages.ubuntu.com/",
        "https://packages.ubuntu.com/base-files",
    ),
}


def system_distribution(os_release=Path("/etc/os-release")):
    """The image's distribution from os-release; Debian when it cannot be read."""
    try:
        lines = os_release.read_text().splitlines()
    except OSError:
        lines = []
    fields = dict(line.split("=", 1) for line in lines if "=" in line)
    return DISTRIBUTIONS.get(fields.get("ID", "").strip("\"'"), DISTRIBUTIONS["debian"])


#: Typst carries fallback fonts in its binary; a book may use one where no installed font has a
#: glyph. Their licences are not in Typst's own LICENSE or NOTICE.
TYPST_EMBEDDED_FONTS = """Fonts embedded in the Typst binary, used only as fallbacks:
* Libertinus Serif, SIL Open Font License 1.1, https://github.com/alerque/libertinus
* New Computer Modern and New Computer Modern Math, GUST Font License,
  https://ctan.org/pkg/newcomputermodern
* DejaVu Sans Mono, Bitstream Vera Fonts license and public domain changes,
  https://dejavu-fonts.github.io/License.html"""


def typst_components(documentation=Path("/usr/share/doc/opensiddur-typst")):
    """The Typst binary (scripts/install_typst.py): a release archive, not a system package."""
    if not (documentation / "manifest.json").exists():
        return []
    manifest = json.loads((documentation / "manifest.json").read_text())
    return [
        {
            "name": "Typst",
            "version": manifest["version"],
            "license": "Apache-2.0",
            "source": f"{manifest['source']}/tree/v{manifest['version']}",
            "text": "\n\n".join(
                [
                    (documentation / name).read_text(errors="replace")
                    for name in ("LICENSE", "NOTICE")
                    if (documentation / name).is_file()
                ]
                + [TYPST_EMBEDDED_FONTS]
            ),
        }
    ]


def generate(
    bundle,
    processor,
    os_release=Path("/etc/os-release"),
    package_docs=Path("/usr/share/doc"),
    common=Path("/usr/share/common-licenses"),
):
    system, packages, licenses = system_distribution(os_release)
    release = json.loads((bundle / "release.json").read_text())
    components = []
    for distribution in importlib.metadata.distributions():
        meta = distribution.metadata
        texts = []
        for item in distribution.files or []:
            if any(
                x in item.name.lower()
                for x in ("license", "licence", "copying", "notice")
            ) and ".dist-info" in str(item):
                path = Path(distribution.locate_file(item))
                if path.is_file():
                    texts.append(path.read_text(errors="replace"))
        components.append(
            {
                "name": meta["Name"],
                "version": meta["Version"],
                "license": meta.get("License-Expression")
                or meta.get("License")
                or "Review upstream license texts",
                "source": meta.get("Home-page")
                or f"https://pypi.org/project/{meta['Name']}/{meta['Version']}/",
                "text": "\n\n".join(texts),
            }
        )
    for path in package_docs.glob("*/copyright"):
        components.append(
            {
                "name": path.parent.name,
                "version": "container package",
                "license": f"See {system} copyright and license notices",
                "source": packages + path.parent.name,
                "text": path.read_text(errors="replace"),
            }
        )
    for path in common.iterdir() if common.exists() else []:
        if path.is_file():
            components.append(
                {
                    "name": path.name,
                    "version": "license text",
                    "license": path.name,
                    "source": licenses,
                    "text": path.read_text(errors="replace"),
                }
            )
    for name, root, sha in (
        ("opensiddur-infra", Path.cwd(), release.get("infra_commit", "development")),
        ("opensiddur-processor", processor, release["processor"]),
    ):
        components.append(
            {
                "name": name,
                "version": sha,
                "license": "LGPL-3.0-or-later",
                "source": f"https://github.com/opensiddur/{name}/tree/{sha}",
                "text": (root / "LICENSE").read_text(),
            }
        )
    components.append(
        {
            "name": "Open Siddur Project logo",
            "version": "2016 SVG, unchanged",
            "license": "CC-BY-SA-4.0",
            "source": "https://opensiddur.org/wp-content/uploads/2018/09/Open-Siddur-Project-Logo-2016.svg",
            "text": Path("web/public/brand-notice.txt").read_text(),
        }
    )
    font_docs = Path("/usr/share/doc/opensiddur-font-pack")
    if (font_docs / "manifest.json").exists():
        font_manifest = json.loads((font_docs / "manifest.json").read_text())
        texts = [
            str(path.relative_to(font_docs)) + "\n" + path.read_text(errors="replace")
            for path in sorted(font_docs.rglob("*"))
            if path.is_file() and path.name != "manifest.json"
        ]
        components.append(
            {
                "name": "Open Siddur font pack",
                "version": font_manifest["revision"],
                "license": "Multiple font licenses; see included per-font notices",
                "source": font_manifest["repository"].removesuffix(".git")
                + "/tree/"
                + font_manifest["revision"],
                "text": "\n\n".join(texts),
            }
        )
    components.extend(typst_components())
    frontend = Path(".bundle/frontend-notices.json")
    if frontend.exists():
        components.extend(json.loads(frontend.read_text()))
    return {"release": release["release"], "components": components}


if __name__ == "__main__":
    bundle = Path(os.environ.get("BUNDLE_DIR", "/opt/bundle"))
    (bundle / "notices.json").write_text(
        json.dumps(
            generate(bundle, Path(os.environ.get("PROCESSOR_DIR", "/opt/processor"))),
            ensure_ascii=False,
        )
    )
