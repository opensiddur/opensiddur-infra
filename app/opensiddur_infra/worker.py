import json
import mimetypes
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback
import zipfile
from pathlib import Path

import yaml

from .builds import Builds, Rejected
from .config import Config
from .fonts import embed_html_fonts
from .progress import Progress, build_steps, copy_log
from .settings_check import (
    SettingsCheckFailed,
    destinations,
    failure,
    read_catalog,
    with_check_step,
)
from .storage import Storage
from .store import FirestoreStore


class Stopped(Exception):
    pass


def tex_environment(work):
    """Allow private build files and image-owned TeX resources, with no shell escape."""
    return {
        "openin_any": "p",
        "openout_any": "p",
        "shell_escape": "0",
        # New luaotfload reads installed Unicode/font tables by absolute path.
        # /usr/share is image-owned and not writable by the builder user.
        "TEXMFOUTPUT": "/usr/share",
        "TEXMF_OUTPUT_DIRECTORY": str(work),
        "TEXMFVAR": str(work / "texmf-cache"),
        "TEXMFCACHE": str(work / "texmf-cache"),
        "TMPDIR": str(work),
    }


def pdf_engine(settings):
    """The typesetter a build's settings choose: ``latex`` (the default) or ``typst``."""
    section = settings.get("print")
    engine = section.get("engine") if isinstance(section, dict) else None
    return engine or "latex"


def prepare_tex_cache(work, source=Path("/usr/share/opensiddur-tex-cache")):
    """Seed a private font cache; discovery outside the build is restricted at runtime."""
    destination = work / "texmf-cache"
    if source.is_dir() and not destination.exists():
        shutil.copytree(source, destination)


def execute(identifier, config=None, store=None, storage=None):
    config = config or Config()
    store = store or FirestoreStore(config.project)
    storage = storage or Storage(config)
    builds = Builds(store, config.release)
    from .data_operations import AccountStorage

    execution = os.getenv("CLOUD_RUN_EXECUTION", "preview-" + identifier)
    row = builds.claim(identifier, execution)
    if row is None:
        return
    storage = AccountStorage(storage, store, row["owner"])
    results, artifacts = {}, []
    started = time.monotonic()

    def alive(ignore_time=False):
        current = store.get(f"build:{identifier}")
        account = store.get(f"account:{row['owner']}")
        if (
            not current
            or current.get("cancel")
            or current.get("deleted")
            or not account
            or not account.get("enabled")
            or not account.get("consent")
        ):
            raise Stopped("Cancelled")
        if not ignore_time and time.monotonic() - started >= row["seconds"] - min(
            30, row["seconds"] * 0.2
        ):
            raise Stopped("Runtime allowance reached")
        builds.update(identifier)

    with tempfile.TemporaryDirectory(prefix="siddur-") as temporary:
        work = Path(temporary)
        out = work / "artifacts"
        out.mkdir()
        steps = row.get("steps") or build_steps(row["type"], row["formats"])
        checked = row["type"] == "full"
        if checked and not any(step["id"] == "check" for step in steps):
            # Queued before builds were checked: its stored plan has no check step.
            steps = with_check_step(steps)
        progress = Progress(builds, identifier, steps)
        progress.set("prepare", "running")
        checkpoint_artifacts = []
        last_checkpoint = time.monotonic()
        progress_file = work / "progress.json"

        def collect_logs():
            names = []
            if copy_log(work / "worker.log", out / "worker.log"):
                names.append("worker.log")
            for source in sorted((work / "pdf-build").glob("*")):
                if source.suffix in {".log", ".blg"}:
                    name = "pdf" + source.suffix
                    if copy_log(source, out / name):
                        names.append(name)
            return names

        def checkpoint_logs():
            nonlocal checkpoint_artifacts, last_checkpoint
            alive(ignore_time=True)
            last_checkpoint = time.monotonic()
            try:
                checkpoint_artifacts = [
                    storage.put(
                        f"builds/{identifier}/{name}",
                        (out / name).read_bytes(),
                        "text/plain",
                    )
                    for name in collect_logs()
                ]
            except Exception:
                return  # A temporary log-upload problem must not stop the compiler.
            alive(ignore_time=True)
            builds.update(identifier, artifacts=checkpoint_artifacts)

        try:
            db = work / "reference.db"
            shutil.copyfile(Path(config.processor) / "database/reference.db", db)
            settings = json.loads(json.dumps(row["settings"]))
            (out / "settings.yaml").write_text(
                yaml.safe_dump(settings, allow_unicode=True, sort_keys=False)
            )
            if row.get("asset"):
                asset = store.get("asset:" + row["asset"])
                if asset and asset["owner"] == row["owner"]:
                    logo = out / "logo.png"
                    logo.write_bytes(storage.read(asset["object"]))
                    distribution = settings.setdefault("distribution", {})
                    if distribution.get("notice") == "none":
                        raise ValueError("Enable the distribution notice to use a logo")
                    distribution.setdefault("notice", {})["logo"] = str(logo)
                    portable = row["settings"].copy()
                    portable = json.loads(json.dumps(portable))
                    portable.setdefault("distribution", {}).setdefault("notice", {})[
                        "logo"
                    ] = "logo.png"
                    (out / "settings.yaml").write_text(
                        yaml.safe_dump(portable, allow_unicode=True, sort_keys=False)
                    )
            if row["type"] != "full":
                catalog = json.loads((Path(config.bundle) / "catalog.json").read_text())
                original = row["settings"]["book"]["project"]
                language = next(
                    (
                        p.get("language", "")
                        for p in catalog["projects"]
                        if p["id"] == original
                    ),
                    "he",
                )
                primary = (
                    "preview-he"
                    if language.split("-")[0] in {"he", "yi", "arc"}
                    and "Latn" not in language
                    else "preview-en"
                )
                sources = [
                    primary,
                    "preview-en" if primary == "preview-he" else "preview-he",
                ]
                settings["book"] = {
                    **settings["book"],
                    "project": primary,
                    "file_name": "index.xml",
                }
                for key in ("transclusion", "instructions"):
                    priority = settings.setdefault("priority", {})
                    priority[key] = list(dict.fromkeys(sources + priority.get(key, [])))
                settings.setdefault("parallel", {})["projects"] = sources
                settings["annotations"] = list(
                    dict.fromkeys(sources + settings.get("annotations", []))
                )
            settings_file = work / "settings.yaml"
            settings_file.write_text(
                yaml.safe_dump(settings, allow_unicode=True, sort_keys=False)
            )
            engine = pdf_engine(settings)
            if "pdf" in row["formats"] and engine == "latex":
                prepare_tex_cache(work)
            env = (
                os.environ
                | tex_environment(work)
                | {
                    "REFERENCE_DB": str(db),
                    "BUILD_PROGRESS_FILE": str(progress_file),
                }
            )

            progress.set("prepare", "succeeded")

            def run(module, args, stage):
                alive()
                step = (
                    "compile-" + str(args[args.index("--destination") + 1])
                    if module.endswith("compiler")
                    else {
                        "opensiddur.exporter.check_book": "check",
                        "opensiddur.exporter.html.html": "html",
                        "opensiddur.exporter.tex.latex": "tex",
                        "opensiddur.exporter.pdf.pdf": "pdf",
                    }[module]
                )
                progress.set(step, "running")
                # Logs stay in the temporary build directory; never emit rendered text to Cloud Logging.
                with (work / "worker.log").open("ab") as log:
                    log.write(("\n=== " + stage + " ===\n").encode())
                    log.flush()
                    process = subprocess.Popen(
                        [
                            sys.executable,
                            "-m",
                            "opensiddur_infra.runner",
                            module,
                            *map(str, args),
                        ],
                        cwd=work,
                        env=env,
                        stdout=log,
                        stderr=log,
                        start_new_session=True,
                    )
                    try:
                        while process.poll() is None:
                            time.sleep(1)
                            alive()
                            if step == "pdf" and progress_file.exists():
                                try:
                                    progress.pdf_pass(
                                        json.loads(progress_file.read_text())
                                    )
                                except (OSError, ValueError):
                                    pass
                            if time.monotonic() - last_checkpoint >= 20:
                                checkpoint_logs()
                            if (
                                sum(
                                    p.stat().st_size
                                    for p in out.iterdir()
                                    if p.is_file()
                                )
                                > 250 * 1024**2
                            ):
                                raise Stopped("Output exceeds 250 MiB")
                        if step == "pdf" and progress_file.exists():
                            try:
                                progress.pdf_pass(json.loads(progress_file.read_text()))
                            except (OSError, ValueError):
                                pass
                        if step == "check" and process.returncode == 2:
                            # Errors found: every one is in the log, the first few on the
                            # build, in words the builder's user can act on. An exit 2
                            # with no report is a usage error, the check itself broken.
                            found = failure(
                                work / "settings-check.json",
                                read_catalog(Path(config.bundle) / "catalog.json"),
                            )
                            if found is not None:
                                raise found
                        if process.returncode:
                            if os.getenv("SAMPLE_DIAGNOSTICS") == "true" and row[
                                "settings"
                            ].get("book", {}).get("project") in {
                                "preview-he",
                                "preview-en",
                            }:
                                print(
                                    (work / "worker.log").read_text(errors="replace")[
                                        -6000:
                                    ],
                                    file=sys.stderr,
                                )
                            raise RuntimeError(
                                f"{stage} failed. Download the build logs for details."
                            )
                        progress.set(step, "succeeded")
                    except Exception:
                        progress.set(step, "failed")
                        raise
                    finally:
                        if process.poll() is None:
                            os.killpg(process.pid, signal.SIGKILL)
                            process.wait()

            try:
                # A preview's sources are substituted, so its settings are not checked.
                if checked:
                    run(
                        "opensiddur.exporter.check_book",
                        [
                            settings_file,
                            "--json",
                            work / "settings-check.json",
                            *(
                                argument
                                for destination in destinations(
                                    row["type"], row["formats"]
                                )
                                for argument in ("--destination", destination)
                            ),
                        ],
                        "Checking settings",
                    )
            except RuntimeError:
                # The check itself broke. The compile is the final judge of the settings,
                # and a fault in the check must not stop a build that would succeed.
                with (work / "worker.log").open("a") as log:
                    log.write(
                        "The settings check could not run; compiling without it.\n"
                    )
                progress.set("check", "skipped")

            def compile_file(destination):
                compiled = work / f"compiled-{destination}.xml"
                if not compiled.exists():
                    run(
                        "opensiddur.exporter.compiler",
                        [
                            "-s",
                            settings_file,
                            "--destination",
                            destination,
                            "-o",
                            compiled,
                        ],
                        f"Compiling {destination} text",
                    )
                return compiled

            formats = (
                ["html"]
                if row["type"] == "html"
                else ["pdf"]
                if row["type"] == "pdf"
                else row["formats"]
            )
            for output in sorted(
                formats,
                key=lambda value: {"html": 0, "xml": 1, "tex": 2, "pdf": 3}[value],
            ):
                try:
                    if output == "html":
                        destination = "print" if row["type"] == "html" else "electronic"
                        compiled = compile_file(destination)
                        filename = (
                            "preview.html" if row["type"] == "html" else "book.html"
                        )
                        run(
                            "opensiddur.exporter.html.html",
                            [compiled, out / filename, "-s", settings_file],
                            "Rendering HTML",
                        )
                        embed_html_fonts(
                            out / filename,
                            settings_file,
                            json.loads(
                                (Path(config.bundle) / "catalog.json").read_text()
                            )["font_catalog"],
                            Path(config.bundle) / "notices.json",
                        )
                    else:
                        compiled = compile_file("print")
                        if output == "xml":
                            progress.set("xml", "running")
                            shutil.copyfile(compiled, out / "compiled-print.xml")
                            if "html" in formats:
                                shutil.copyfile(
                                    compile_file("electronic"),
                                    out / "compiled-electronic.xml",
                                )
                            progress.set("xml", "succeeded")
                        elif output == "tex":
                            run(
                                "opensiddur.exporter.tex.latex",
                                [compiled, "-s", settings_file, "-o", out / "book.tex"],
                                "Rendering TeX",
                            )
                        else:
                            run(
                                "opensiddur.exporter.pdf.pdf",
                                [
                                    compiled,
                                    out / "book.pdf",
                                    "-s",
                                    settings_file,
                                    "--build-dir",
                                    work / "pdf-build",
                                    # Typst writes no TeX, and refuses to be asked for it.
                                    *(
                                        ["--tex-output", work / "pdf-source.tex"]
                                        if engine == "latex"
                                        else []
                                    ),
                                ],
                                "Typesetting PDF",
                            )
                    results[output] = {"state": "succeeded"}
                except (RuntimeError, Stopped) as exc:
                    if isinstance(exc, Stopped) and str(exc) == "Cancelled":
                        raise
                    results[output] = {"state": "failed", "message": str(exc)}
                    if isinstance(exc, Stopped):
                        break
            if (out / "book.tex").exists() and (out / "logo.png").exists():
                tex = out / "book.tex"
                tex.write_text(
                    tex.read_text().replace(str(out / "logo.png"), "logo.png")
                )
            for requested in formats:
                results.setdefault(
                    requested,
                    {"state": "skipped", "message": "Runtime allowance reached"},
                )
            progress.set("package", "running")
            collect_logs()
            manifest = json.loads((Path(config.bundle) / "release.json").read_text())
            manifest.update(
                build_id=identifier,
                formats=results,
                sample=row["type"] != "full",
                image=os.getenv("IMAGE_DIGEST", "development"),
            )
            if row["type"] != "full":
                manifest["sample_notice"] = (
                    "Synthetic Hebrew/English preview works with paired and unpaired text. Preview source selections are substituted; full builds use your selected sources."
                )
            (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
            if row["type"] == "full":
                shutil.copyfile(
                    Path(config.bundle) / "notices.json", out / "software-notices.json"
                )
            with zipfile.ZipFile(
                out / "artifacts.zip", "w", zipfile.ZIP_DEFLATED
            ) as archive:
                for path in out.iterdir():
                    if path.name != "artifacts.zip":
                        archive.write(path, path.name)
            if sum(p.stat().st_size for p in out.iterdir()) > 250 * 1024**2:
                raise Stopped("Output exceeds 250 MiB")
            progress.set("package", "succeeded")
            progress.set("upload", "running")
            for path in out.iterdir():
                alive(ignore_time=True)
                artifacts.append(
                    storage.put(
                        f"builds/{identifier}/{path.name}",
                        path.read_bytes(),
                        mimetypes.guess_type(path.name)[0]
                        or "application/octet-stream",
                    )
                )
            alive(ignore_time=True)
            progress.set("upload", "succeeded")
            success = sum(r["state"] == "succeeded" for r in results.values())
            builds.finish(
                identifier,
                "succeeded"
                if success == len(formats)
                else "partial"
                if success
                else "failed",
                results,
                artifacts,
            )
            if (store.get(f"build:{identifier}") or {}).get("cancel", True):
                storage.delete_prefix(f"builds/{identifier}/")
        except Exception as exc:
            # Keep private diagnostics on failures, but never publish after cancellation,
            # deletion or withdrawal. Other incomplete uploads remain unreferenced.
            with (work / "worker.log").open("a") as log:
                traceback.print_exc(file=log)
            try:
                checkpoint_logs()
                alive(ignore_time=True)
            except Stopped:
                checkpoint_artifacts = []
                storage.delete_prefix(f"builds/{identifier}/")
            builds.finish(
                identifier,
                "failed",
                {
                    "build": {
                        "state": "failed",
                        "message": str(exc)
                        if isinstance(exc, (Stopped, SettingsCheckFailed))
                        else "Build failed. Download the build logs for details.",
                        **(
                            {"problems": exc.problems, "problem_count": exc.count}
                            if isinstance(exc, SettingsCheckFailed)
                            else {}
                        ),
                    }
                },
                checkpoint_artifacts,
            )
            if isinstance(exc, SettingsCheckFailed):
                return  # The user's settings, reported to the user: not a worker fault.
            raise RuntimeError(
                "Build failed; private diagnostics recorded when available"
            ) from None


def preview_app():
    from fastapi import FastAPI, HTTPException

    app = FastAPI()

    @app.post("/process")
    def process(data: dict):
        try:
            execute(data["id"])
        except Rejected as exc:
            raise HTTPException(exc.status, str(exc)) from None
        except Exception:
            # Terminal failure has been recorded. Acknowledging avoids expensive retries.
            return {"ok": False}
        return {"ok": True}

    return app


if __name__ == "__main__":
    execute(os.environ["BUILD_ID"])
