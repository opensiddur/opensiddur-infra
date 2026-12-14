"""Run upstream CLI with an execution-private SQLite index, without modifying upstream."""

import importlib
import json
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path


def portable_notice_renderer(original, output):
    """Place validated logos beside the TeX file and use a relative TeX path."""

    def render(notice, logo):
        if logo is None:
            return original(notice, logo)
        destination = Path(output).resolve().parent / "logo.png"
        destination.parent.mkdir(parents=True, exist_ok=True)
        if Path(logo).resolve() != destination:
            shutil.copyfile(logo, destination)
        return original(notice, destination).replace(
            destination.as_posix(), destination.name
        )

    return render


class PassCounter:
    """The PDF step's progress, from the typesetter commands the processor runs."""

    def __init__(self, typst="typst"):
        self.typst = Path(typst).name
        self.latex_passes = self.typst_runs = 0

    def event(self, command):
        """The progress event a command makes, or None for one that is no typesetting."""
        if not isinstance(command, (list, tuple)) or not command:
            return None
        executable = Path(str(command[0])).name
        if executable == "lualatex":
            self.latex_passes += 1
            return {"pass": self.latex_passes, "phase": "typesetting"}
        if executable == "bibtex":
            return {"pass": self.latex_passes, "phase": "bibliography"}
        if executable == self.typst and len(command) > 1 and command[1] == "compile":
            # The Typst engine compiles each window of a long book more than once.
            self.typst_runs += 1
            return {"pass": self.typst_runs, "phase": "typst"}
        return None


def main():
    from opensiddur.exporter.refdb import ReferenceDatabase

    # Upstream binds this path as a Python default at import time. Each runner is a
    # fresh subprocess; replacing that one default cannot affect another build.
    ReferenceDatabase.__init__.__defaults__ = (Path(os.environ["REFERENCE_DB"]),)
    progress_file = os.environ.get("BUILD_PROGRESS_FILE")
    original_run = subprocess.run
    counter = PassCounter(os.environ.get("OPENSIDDUR_TYPST") or "typst")

    def observed_run(command, *args, **kwargs):
        event = counter.event(command)
        if progress_file and event is not None:
            path = Path(progress_file)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(event))
            temporary.replace(path)
        return original_run(command, *args, **kwargs)

    subprocess.run = observed_run
    module = sys.argv.pop(1)
    sys.argv[0] = module
    output_flag = "--tex-output" if module == "opensiddur.exporter.pdf.pdf" else "-o"
    if (
        module in {"opensiddur.exporter.pdf.pdf", "opensiddur.exporter.tex.latex"}
        and output_flag in sys.argv
    ):
        latex = importlib.import_module("opensiddur.exporter.tex.latex")
        output = sys.argv[sys.argv.index(output_flag) + 1]
        latex.distribution_notice_to_tex = portable_notice_renderer(
            latex.distribution_notice_to_tex, output
        )
        importlib.import_module(module).main()
    else:
        runpy.run_module(module, run_name="__main__")


if __name__ == "__main__":
    main()
