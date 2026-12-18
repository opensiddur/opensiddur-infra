"""Exercise the real unprivileged worker, including all four output types and ZIP publication."""

import json
import os
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import replace
from pathlib import Path

from lxml import etree
from opensiddur.exporter import typography
from opensiddur.exporter.derived_settings import STATIC_DEFAULTS
from opensiddur.exporter.settings import SettingsYaml, validate_settings
from opensiddur.exporter.typography import resolve_font

from opensiddur_infra.api import create_app
from opensiddur_infra.builds import Builds
from opensiddur_infra.config import Config
from opensiddur_infra.processor import Processor
from opensiddur_infra.store import MemoryStore
from opensiddur_infra.worker import (
    execute,
    prepare_tex_cache,
    preview_app,
    tex_environment,
)

processor = Path(os.environ.get("PROCESSOR_DIR", "/opt/processor"))
projects = processor / "opensiddur-projects/project"
bundle = Path(os.environ.get("BUNDLE_DIR", "/opt/bundle"))
catalog = json.loads((bundle / "catalog.json").read_text())
assert catalog["projects"], "Empty catalog"
assert catalog["declaration_defaults"] == STATIC_DEFAULTS, (
    "Customs defaults must match the pinned compiler"
)
font_catalog = catalog["font_catalog"]
assert font_catalog["hebrew"] and font_catalog["latin"][0]["fonts"]
for family in font_catalog["installed"]:
    assert resolve_font([family]) == family, family
font_manifest = json.loads(
    Path("/usr/share/doc/opensiddur-font-pack/manifest.json").read_text()
)
assert (
    font_manifest["revision"]
    == json.loads(Path("fonts.lock.json").read_text())["revision"]
)
for relative in font_manifest["installed"]:
    assert (Path("/usr/share/fonts/opensiddur-pack") / relative).is_file(), relative
for project in catalog["projects"]:
    for preset in project["presets"]:
        validate_settings(preset["settings"], project_directory=projects)

# The Builder's settings form is the processor's schema: the pinned processor must carry the
# links to the scans and the electronic book's scan viewer.
schema = SettingsYaml.model_json_schema()
assert "scan_links" in schema["$defs"]["MarkerConfig"]["properties"], (
    "No markers.scan_links"
)
assert "scan_viewer" in schema["$defs"]["ElectronicSettings"]["properties"], (
    "No electronic.scan_viewer"
)


class Outputs:
    def __init__(self):
        self.files = {}

    def put(self, name, data, content_type):
        self.files[name.rsplit("/", 1)[-1]] = data
        return {
            "name": name.rsplit("/", 1)[-1],
            "object": name,
            "size": len(data),
            "content_type": content_type,
        }

    def delete_prefix(self, prefix):
        self.files.clear()


settings = {
    "book": {"project": "preview-he", "file_name": "index.xml"},
    "priority": {"transclusion": ["preview-he", "preview-en"]},
    "parallel": {"projects": ["preview-he", "preview-en"]},
    # Links to the scans, and the electronic book's viewer for them. The preview works have
    # no scanned pages, so this proves the settings and what they add to every book (the
    # CSS, the TeX margin macros, the viewer's start), not a rendered link.
    "typography": {"markers": {"scan_links": {"placement": "margin"}}},
    "electronic": {"scan_viewer": "vertical"},
    # No distribution keys: exercise the default notice/logo under the same restricted TeX
    # policy as users.
}
store, outputs = MemoryStore(), Outputs()
owner = str(uuid.uuid4())
key = "account:" + owner
store.atomic(
    [key],
    lambda rows: rows.update(
        {
            key: {
                "kind": "account",
                "owner": owner,
                "enabled": True,
                "consent": {"version": "smoke"},
            }
        }
    ),
)
config = replace(Config(), release=catalog["release"])
adapter = Processor(config)
for project in catalog["projects"]:
    for preset in project["presets"]:
        canonical = adapter.validate(preset["settings"])
        validate_settings(canonical, project_directory=projects)
        assert canonical == adapter.validate(canonical), (
            "Settings canonicalization must round-trip"
        )
assert preview_app().routes
assert create_app(config=config, store=store, storage=outputs).routes
builds = Builds(store, config.release)
row = builds.submit(
    owner, settings, ["html", "pdf", "tex", "xml"], "full", "container-smoke"
)
os.environ["SAMPLE_DIAGNOSTICS"] = "true"
execute(row["id"], config, store, outputs)
finished = builds.get(owner, row["id"])
assert finished["state"] == "succeeded", finished["results"]
for name in (
    "book.pdf",
    "book.html",
    "book.tex",
    "compiled-print.xml",
    "compiled-electronic.xml",
    "artifacts.zip",
    "settings.yaml",
    "manifest.json",
    "software-notices.json",
    "worker.log",
    "pdf.log",
    "logo.png",
):
    assert len(outputs.files.get(name, b"")) > 0, name
assert outputs.files["book.pdf"].startswith(b"%PDF")
assert b"@font-face" in outputs.files["book.html"]
assert b'"scan_viewer":"vertical"' in outputs.files["book.html"], (
    "Scan viewer setting lost"
)
assert b".scan-link-margin" in outputs.files["book.html"], (
    "Scan link placement lost (HTML)"
)
preview_settings = settings | {
    "typography": {
        "fonts": {
            "latin": [{"name": "DejaVu Sans", "normal_size": 12}, "Liberation Serif"],
            "hebrew": [{"name": "FreeSerif", "normal_size": 16}],
            "display": [{"name": "DejaVu Sans Mono", "normal_size": 20}],
        },
        "styles": {"heading1": {"font": "display", "size": "large"}},
        "markers": {"scan_links": {"placement": "margin"}},
    },
}
preview_outputs = Outputs()
preview_row = builds.submit(owner, preview_settings, ["html"], "html", "font-smoke")
execute(preview_row["id"], config, store, preview_outputs)
preview_finished = builds.get(owner, preview_row["id"])
assert preview_finished["state"] == "succeeded", preview_finished["results"]
html_preview = preview_outputs.files["preview.html"]
assert b'--font-latin: "DejaVu Sans", "Liberation Serif", serif;' in html_preview
assert b"--normal-latin: 12pt;" in html_preview
assert b"--normal-hebrew: 16pt;" in html_preview
assert b"--normal-display: 20pt;" in html_preview
for family in (b"DejaVu Sans", b"Liberation Serif", b"FreeSerif", b"DejaVu Sans Mono"):
    assert (
        b'@font-face { font-family: "' + family + b'"; src: url("data:font/'
        in html_preview
    )
pdf_step = next(step for step in finished["steps"] if step["id"] == "pdf")
assert pdf_step["pass_number"] >= 1, pdf_step
assert all(step["state"] == "succeeded" for step in finished["steps"]), finished[
    "steps"
]
assert b"{logo.png}" in outputs.files["book.tex"], (
    "TeX logo must remain portable and sandbox-compatible"
)
tex = outputs.files["book.tex"].decode()
assert r"\OSScanLink@resolve" in tex, "Scan link placement lost (TeX margin macros)"
# The preview's text is the names of its styles. The English passage the Hebrew book shows
# when a minyan is selected (preview-he/index.xml) is the only one with 22 words of "body"
# in a row: the parallel column's English passages are shorter.
sample_text = " ".join(["body"] * 22)
assert tex.count(sample_text) == 1, "English minyan sample must appear exactly once"
sample_position = tex.index(sample_text)
assert r"\setdefaultlanguage{english}" in tex
prefix = tex[:sample_position]
assert prefix.count(r"\begin{hebrew}") == prefix.count(r"\end{hebrew}"), (
    "English sample text must be outside the RTL Hebrew stream"
)
xml = etree.fromstring(outputs.files["compiled-print.xml"])
assert xml.xpath("//*[local-name()='parallel']"), (
    "Preview must exercise parallel layout"
)
assert xml.xpath("//*[local-name()='titlePage']"), "Preview must exercise title pages"
assert xml.xpath("//*[local-name()='list']"), "Preview must exercise lists"


# Exercise the real Lua IO policy as the unprivileged image user. New TeX needs
# installed Unicode tables, but must not gain access to credentials or other runs.
with (
    tempfile.TemporaryDirectory(prefix="tex-policy-") as directory,
    tempfile.TemporaryDirectory(prefix="other-build-") as other,
):
    work = Path(directory)
    assert Path("/usr/share/opensiddur-tex-cache").is_dir(), (
        "Image must initialize fonts"
    )
    prepare_tex_cache(work)
    secret = Path(other) / "private.txt"
    secret.write_text("another build's private data")
    source = r"""\documentclass{article}
\begin{document}
\directlua{
assert(io.open('/etc/passwd', 'r') == nil)
assert(io.open('OTHER_FILE', 'r') == nil)
assert(io.open('/usr/share/opensiddur-write-probe', 'w') == nil)
local f = assert(io.open('private-output.txt', 'w')); f:write('ok'); f:close()
}
Policy check.
\end{document}
""".replace("OTHER_FILE", str(secret))
    (work / "policy.tex").write_text(source)
    result = subprocess.run(
        ["lualatex", "-interaction=nonstopmode", "-halt-on-error", "policy.tex"],
        cwd=work,
        env=os.environ | tex_environment(work),
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout.decode(errors="replace")[-4000:]
    assert (work / "private-output.txt").read_text() == "ok"

    # Asking for a face the image lacks (a font chain's fallback) must not rebuild the font
    # index: a rebuild under this policy loses every system font (tex/luaotfload.conf).
    source = r"""\documentclass{article}
\usepackage{fontspec}
\begin{document}
\IfFontExistsTF{Opensiddur Missing Probe}{\errmessage{Missing face found}}{}
\IfFontExistsTF{Frank Ruehl CLM}{}{\errmessage{Installed face lost after a missing one}}
\newfontfamily\probe{Frank Ruehl CLM}
{\probe Font check.}
\end{document}
"""
    (work / "fonts.tex").write_text(source)
    result = subprocess.run(
        ["lualatex", "-interaction=nonstopmode", "-halt-on-error", "fonts.tex"],
        cwd=work,
        env=os.environ | tex_environment(work),
        capture_output=True,
        check=False,
    )
    output = result.stdout.decode(errors="replace")
    assert result.returncode == 0, output[-4000:]
    assert "Reload initiated" not in output, output[-4000:]


# The processor's Typst engine (print.engine: typst), when the deployed processor has one.
typst_engine = "print" in schema["properties"]
if typst_engine:
    typst = shutil.which("typst")
    assert typst, "The processor has a Typst engine, but typst is not installed"
    assert shutil.which("pdftotext"), "The Typst engine needs pdftotext"
    wanted = (
        (processor / "opensiddur/exporter/typst/typst-version.txt").read_text().strip()
    )
    assert wanted in subprocess.check_output([typst, "--version"], text=True), (
        "Installed Typst is not the version the processor's engine is written for"
    )
    typst_manifest = json.loads(
        Path("/usr/share/doc/opensiddur-typst/manifest.json").read_text()
    )
    assert typst_manifest["version"] == wanted, typst_manifest
    notices = json.loads((bundle / "notices.json").read_text())
    assert any(c["name"] == "Typst" for c in notices["components"]), (
        "Typst missing from the software notices"
    )
    # Typst finds fonts itself, not through fontconfig, and names some families differently:
    # it drops style words ("Mplus 1p Bold" is "Mplus 1p"), prefers some fonts' short legacy
    # names ("Noto Sans CanAborig") and files Shlomo under its typographic family, "Ezra SIL
    # SR". The faces of the processor's default chains must all be found by name. A processor
    # with typst/fonts.py (opensiddur-processor#456) gives Typst a renamed copy of each face it
    # names otherwise, so every installed family must then be selectable; an older one only
    # has the renamed families listed.
    typst_families = set(
        subprocess.check_output([typst, "fonts"], text=True).splitlines()
    )
    installed = set(font_catalog["installed"])
    defaults = {
        name
        for chain in getattr(typography, "_DEFAULT_FONTS", {}).values()
        for name in chain
        if name in installed
    }
    assert defaults, "No installed face in the processor's default font chains"
    unknown = sorted(defaults - typst_families)
    assert not unknown, f"Typst does not find these default faces: {unknown}"
    try:
        from opensiddur.exporter.typst.fonts import plan_fonts, write_font_directory
    except ImportError:
        plan_fonts = None
    if plan_fonts is not None:
        with tempfile.TemporaryDirectory(prefix="typst-fonts-") as directory:
            plan = plan_fonts(sorted(installed), typst)
            problems = write_font_directory(plan, Path(directory))
            assert not problems, problems
            selectable = set(
                subprocess.check_output(
                    [typst, "fonts", "--font-path", directory], text=True
                ).splitlines()
            )
        unselectable = sorted(
            name for name in installed if plan.typst_name(name) not in selectable
        )
        assert not unselectable, (
            f"A Typst book cannot select these installed families: {unselectable}"
        )
        print(
            f"Typst selects all {len(installed)} installed families; "
            f"{len(plan.names)} through a renamed copy"
        )
    else:
        renamed = sorted(installed - typst_families)
        if renamed:
            print(
                f"Typst knows {len(renamed)} installed families by another name, "
                f"so a Typst book cannot select them: {renamed}"
            )

    # Typst reads only below --root, and has no shell: nothing outside the build.
    with (
        tempfile.TemporaryDirectory(prefix="typst-policy-") as directory,
        tempfile.TemporaryDirectory(prefix="other-build-") as other,
    ):
        work = Path(directory)
        secret = Path(other) / "private.txt"
        secret.write_text("another build's private data")
        relative = f"../{Path(other).name}/private.txt"
        for target in ("/etc/passwd", str(secret), relative):
            (work / "policy.typ").write_text(f'#read("{target}")\n')
            result = subprocess.run(
                [typst, "compile", "--root", str(work), "policy.typ"],
                cwd=work,
                capture_output=True,
                check=False,
            )
            assert result.returncode != 0, f"Typst read {target} outside its root"
            assert not (work / "policy.pdf").exists()

    typst_outputs = Outputs()
    typst_row = builds.submit(
        owner,
        settings | {"print": {"engine": "typst"}},
        ["pdf", "tex"],
        "full",
        "typst-smoke",
    )
    execute(typst_row["id"], config, store, typst_outputs)
    typst_finished = builds.get(owner, typst_row["id"])
    assert typst_finished["state"] == "succeeded", typst_finished["results"]
    assert all(step["state"] == "succeeded" for step in typst_finished["steps"]), (
        typst_finished["steps"]
    )
    typst_pdf = typst_outputs.files["book.pdf"]
    assert typst_pdf.startswith(b"%PDF")
    typst_step = next(s for s in typst_finished["steps"] if s["id"] == "pdf")
    assert typst_step.get("phase") == "typst" and typst_step["pass_number"] >= 1, (
        typst_step
    )
    with tempfile.NamedTemporaryFile(suffix=".pdf") as pdf_file:
        pdf_file.write(typst_pdf)
        pdf_file.flush()
        text = subprocess.check_output(["pdftotext", pdf_file.name, "-"], text=True)
    assert "body" in text, "Typst PDF lacks the preview's text"
    # The TeX output is still the LuaLaTeX source, whatever engine set the PDF.
    assert b"\\documentclass" in typst_outputs.files["book.tex"]

print(
    "Actual unprivileged worker: catalog/preset validation, private SQLite, PDF, HTML, TeX, XML, ZIP and publication all passed"
    + ("; Typst engine passed" if typst_engine else "")
)
