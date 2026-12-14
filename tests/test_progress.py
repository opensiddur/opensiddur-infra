import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from opensiddur_infra.builds import Builds
from opensiddur_infra.config import Config
from opensiddur_infra.progress import build_steps, copy_log
from opensiddur_infra.store import MemoryStore
from opensiddur_infra.worker import execute


class Outputs:
    def __init__(self):
        self.files = {}

    def put(self, name, data, content_type):
        self.files[name] = data
        return {
            "name": name.rsplit("/", 1)[-1],
            "object": name,
            "size": len(data),
            "content_type": content_type,
        }

    def delete_prefix(self, prefix):
        self.files = {
            key: value
            for key, value in self.files.items()
            if not key.startswith(prefix)
        }


SYNTHETIC_PROBLEMS = [
    {
        "severity": "error",
        "code": "unresolved-transclusion",
        "message": "The book includes urn:x-opensiddur:test:front, which none of ...",
        "fix": "Add synthetic-en to priority.transclusion, after synthetic.",
        "urn": "urn:x-opensiddur:test:front",
        "suggested_projects": ["synthetic-en"],
        "add_after": "synthetic",
        "leave_out": [],
    },
    {
        "severity": "error",
        "code": "target-not-found",
        "message": "No project carries urn:x-opensiddur:test:gone.",
        "fix": None,
        "urn": "urn:x-opensiddur:test:gone",
    },
    {
        "severity": "warning",
        "code": "coarsened",
        "message": "A synthetic warning.",
        "fix": None,
    },
]


class ProgressTests(unittest.TestCase):
    def test_plan_deduplicates_compilation_and_preserves_execution_order(self):
        self.assertEqual(
            [step["id"] for step in build_steps("full", ["pdf", "html", "xml", "tex"])],
            [
                "prepare",
                "check",
                "compile-electronic",
                "html",
                "compile-print",
                "xml",
                "tex",
                "pdf",
                "package",
                "upload",
            ],
        )
        self.assertEqual(
            [step["id"] for step in build_steps("html", ["html"])],
            ["prepare", "compile-print", "html", "package", "upload"],
        )

    def test_logs_are_bounded_and_keep_the_beginning_and_error_tail(self):
        with tempfile.TemporaryDirectory() as directory:
            source, target = Path(directory) / "source", Path(directory) / "target"
            source.write_bytes(b"BEGIN" + b"x" * 5000 + b"ERROR END")
            self.assertTrue(copy_log(source, target, limit=1024))
            data = target.read_bytes()
            self.assertLessEqual(len(data), 1024)
            self.assertTrue(data.startswith(b"BEGIN"))
            self.assertTrue(data.endswith(b"ERROR END"))
            self.assertIn(b"Log truncated", data)

    def run_worker(
        self,
        cancel=False,
        check="clean",
        catalog=None,
        old_steps=False,
        kind="full",
        formats=("pdf",),
        settings=None,
    ):
        """Run a full PDF build against fake subprocesses.

        ``check`` is what the settings check does: "clean" (exit 0), "errors" (exit 2,
        writing SYNTHETIC_PROBLEMS), "usage" (exit 2, no report) or "broken" (exit 1).
        ``old_steps`` stores the step plan of a build queued before the check existed.
        """
        modules, commands = [], []
        store, outputs = MemoryStore(), Outputs()
        self.store = store
        store.atomic(
            ["account:owner"],
            lambda rows: rows.update(
                {
                    "account:owner": {
                        "kind": "account",
                        "owner": "owner",
                        "enabled": True,
                        "consent": {"version": "test"},
                    }
                }
            ),
        )
        builds = Builds(store, "test")
        row = builds.submit(
            "owner",
            settings or {"book": {"project": "synthetic"}},
            list(formats),
            kind,
            "test",
        )
        if old_steps:
            builds.update(
                row["id"],
                steps=[step for step in row["steps"] if step["id"] != "check"],
            )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "database").mkdir()
            (root / "database/reference.db").write_bytes(b"synthetic DB")
            (root / "release.json").write_text(json.dumps({"release": "test"}))
            (root / "notices.json").write_text("{}")
            if catalog is not None:
                (root / "catalog.json").write_text(json.dumps(catalog))
            config = replace(
                Config(), release="test", processor=str(root), bundle=str(root)
            )

            class Process:
                pid = 123

                def __init__(self, command, **kwargs):
                    module = command[3]
                    modules.append(module)
                    commands.append([str(part) for part in command])
                    self.first = True
                    if module == "opensiddur.exporter.check_book":
                        self.returncode = {
                            "clean": 0,
                            "errors": 2,
                            "usage": 2,
                            "broken": 1,
                        }[check]
                        kwargs["stdout"].write(b"SYNTHETIC CHECK REPORT\n")
                        kwargs["stdout"].flush()
                        if check == "errors":
                            Path(command[command.index("--json") + 1]).write_text(
                                json.dumps({"problems": SYNTHETIC_PROBLEMS})
                            )
                        return
                    self.returncode = 1 if module.endswith("pdf.pdf") else 0
                    if self.returncode:
                        kwargs["stdout"].write(b"SYNTHETIC PDF ERROR\n")
                        kwargs["stdout"].flush()
                        build_dir = Path(command[command.index("--build-dir") + 1])
                        build_dir.mkdir()
                        (build_dir / "output.log").write_text("Synthetic TeX failure")
                        Path(kwargs["env"]["BUILD_PROGRESS_FILE"]).write_text(
                            json.dumps({"pass": 2, "phase": "typesetting"})
                        )
                        if cancel:
                            builds.cancel("owner", row["id"])
                    else:
                        Path(command[command.index("-o") + 1]).write_text(
                            "<synthetic/>"
                        )

                def poll(self):
                    if self.first:
                        self.first = False
                        return None
                    return self.returncode

                def wait(self):
                    return self.returncode

            with (
                patch("opensiddur_infra.worker.subprocess.Popen", Process),
                patch("opensiddur_infra.worker.time.sleep"),
                patch("opensiddur_infra.worker.prepare_tex_cache") as tex_cache,
            ):
                if cancel:
                    with self.assertRaises(RuntimeError):
                        execute(row["id"], config, store, outputs)
                else:
                    execute(row["id"], config, store, outputs)
        self.modules = modules
        self.commands = commands
        self.tex_cache_prepared = tex_cache.called
        return builds.get("owner", row["id"]), outputs

    def pdf_command(self):
        return next(c for c in self.commands if c[3] == "opensiddur.exporter.pdf.pdf")

    def test_latex_pdf_keeps_its_tex_source_and_font_cache(self):
        self.run_worker()
        self.assertIn("--tex-output", self.pdf_command())
        self.assertTrue(self.tex_cache_prepared)

    def test_typst_pdf_asks_for_no_tex_and_needs_no_tex_font_cache(self):
        self.run_worker(
            settings={
                "book": {"project": "synthetic"},
                "print": {"engine": "typst"},
            },
            formats=("tex", "pdf"),
        )
        self.assertNotIn("--tex-output", self.pdf_command())
        self.assertIn("--build-dir", self.pdf_command())
        self.assertFalse(self.tex_cache_prepared)
        # The TeX output is still made: it is the LuaLaTeX source of the book.
        self.assertIn("opensiddur.exporter.tex.latex", self.modules)

    def test_explicit_latex_engine_is_the_default(self):
        self.run_worker(
            settings={"book": {"project": "synthetic"}, "print": {"engine": "latex"}}
        )
        self.assertIn("--tex-output", self.pdf_command())

    def test_pdf_failure_preserves_private_logs_and_actual_pass(self):
        row, outputs = self.run_worker()
        self.assertEqual(row["state"], "failed")
        steps = {step["id"]: step for step in row["steps"]}
        self.assertEqual(steps["compile-print"]["state"], "succeeded")
        self.assertEqual(steps["pdf"]["state"], "failed")
        self.assertEqual(steps["pdf"]["pass_number"], 2)
        self.assertEqual(steps["upload"]["state"], "succeeded")
        logs = {
            item["name"]: outputs.files[item["object"]]
            for item in row["artifacts"]
            if item["name"].endswith(".log")
        }
        self.assertIn(b"SYNTHETIC PDF ERROR", logs["worker.log"])
        self.assertEqual(logs["pdf.log"], b"Synthetic TeX failure")
        self.assertNotIn("SYNTHETIC", json.dumps(row["results"]))

    def test_settings_check_runs_first_for_the_destinations_built(self):
        row, _ = self.run_worker()
        self.assertEqual(self.modules[0], "opensiddur.exporter.check_book")
        steps = {step["id"]: step for step in row["steps"]}
        self.assertEqual(steps["check"]["state"], "succeeded")

    def test_settings_check_errors_fail_the_build_before_compiling(self):
        catalog = {
            "projects": [
                {"id": "synthetic-en", "title": "Synthetic Book", "language": "en"}
            ]
        }
        row, outputs = self.run_worker(check="errors", catalog=catalog)
        self.assertEqual(row["state"], "failed")
        self.assertEqual(self.modules, ["opensiddur.exporter.check_book"])
        steps = {step["id"]: step["state"] for step in row["steps"]}
        self.assertEqual(steps["check"], "failed")
        self.assertEqual(steps["compile-print"], "skipped")
        self.assertEqual(steps["pdf"], "skipped")
        build = row["results"]["build"]
        self.assertIn(
            "Fix: Add “Synthetic Book” (en) to Text priorities on the Sources tab.",
            build["message"],
        )
        self.assertIn("…and 1 more.", build["message"])
        self.assertIn("2 problems; all are listed in worker.log", build["message"])
        self.assertEqual(len(build["problems"]), 2)
        self.assertEqual(
            build["problems"][1],
            {"message": "No project carries urn:x-opensiddur:test:gone.", "fix": None},
        )
        logs = {
            item["name"]: outputs.files[item["object"]]
            for item in row["artifacts"]
            if item["name"].endswith(".log")
        }
        self.assertIn(b"=== Checking settings ===", logs["worker.log"])
        # No book was produced: the daily count is given back (#59).
        self.assertEqual(self.store.get(row["user_quota"])["counts"]["full"], 0)
        self.assertIn(b"SYNTHETIC CHECK REPORT", logs["worker.log"])

    def test_a_broken_settings_check_does_not_stop_the_build(self):
        row, outputs = self.run_worker(check="broken")
        steps = {step["id"]: step["state"] for step in row["steps"]}
        self.assertEqual(steps["check"], "skipped")
        self.assertEqual(steps["compile-print"], "succeeded")
        log = next(
            outputs.files[item["object"]]
            for item in row["artifacts"]
            if item["name"] == "worker.log"
        )
        self.assertIn(b"The settings check could not run", log)

    def test_a_build_queued_before_the_check_existed_is_checked(self):
        row, _ = self.run_worker(old_steps=True)
        ids = [step["id"] for step in row["steps"]]
        self.assertEqual(ids[:3], ["prepare", "check", "compile-print"])
        self.assertEqual(row["steps"][1]["state"], "succeeded")

    def test_an_exit_2_without_a_report_is_the_check_broken_not_the_settings(self):
        row, _ = self.run_worker(check="usage")
        steps = {step["id"]: step["state"] for step in row["steps"]}
        self.assertEqual(steps["check"], "skipped")
        self.assertEqual(steps["compile-print"], "succeeded")

    def test_previews_are_not_checked(self):
        catalog = {"projects": [{"id": "synthetic", "language": "he"}]}
        row, _ = self.run_worker(kind="pdf", check="errors", catalog=catalog)
        self.assertNotIn("check", [step["id"] for step in row["steps"]])
        self.assertNotIn("opensiddur.exporter.check_book", self.modules)

    def test_cancellation_does_not_publish_logs_or_artifacts(self):
        row, outputs = self.run_worker(cancel=True)
        self.assertEqual(row["state"], "cancelled")
        self.assertEqual(row["artifacts"], [])
        self.assertEqual(outputs.files, {})

    def test_cancellation_before_any_format_finishes_refunds_the_book(self):
        row, _ = self.run_worker(cancel=True)
        self.assertNotIn("SYNTHETIC", json.dumps(row["results"]))
        self.assertEqual(self.store.get(row["user_quota"])["counts"]["full"], 0)

    def test_cancellation_after_a_format_finishes_counts_the_book(self):
        row, outputs = self.run_worker(cancel=True, formats=("tex", "pdf"))
        self.assertEqual(row["state"], "cancelled")
        steps = {step["id"]: step["state"] for step in row["steps"]}
        self.assertEqual(steps["tex"], "succeeded")
        self.assertEqual(row["artifacts"], [])
        self.assertEqual(outputs.files, {})
        self.assertEqual(self.store.get(row["user_quota"])["counts"]["full"], 1)

    def test_crash_finalization_keeps_only_checkpointed_private_logs(self):
        store = MemoryStore()
        store.atomic(
            ["account:owner"],
            lambda rows: rows.update(
                {"account:owner": {"enabled": True, "consent": {"version": "test"}}}
            ),
        )
        builds = Builds(store, "test")
        row = builds.submit("owner", {}, ["pdf"], "full", "crash")
        builds.claim(row["id"], "synthetic")
        artifacts = [
            {"name": "worker.log", "object": "private/worker.log"},
            {"name": "book.pdf", "object": "private/book.pdf"},
        ]
        builds.update(row["id"], artifacts=artifacts)
        builds.finish(row["id"], "failed")
        self.assertEqual(builds.get("owner", row["id"])["artifacts"], artifacts[:1])


class RunnerTests(unittest.TestCase):
    def test_font_cache_writes_are_private_to_each_execution(self):
        from opensiddur_infra.worker import prepare_tex_cache

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "image-cache"
            source.mkdir()
            (source / "font-index").write_text("installed fonts")
            first, second = root / "first", root / "second"
            first.mkdir()
            second.mkdir()
            prepare_tex_cache(first, source)
            prepare_tex_cache(second, source)
            (first / "texmf-cache/font-index").write_text("private updated index")
            prepare_tex_cache(first, source)
            self.assertEqual(
                (first / "texmf-cache/font-index").read_text(), "private updated index"
            )
            self.assertEqual(
                (second / "texmf-cache/font-index").read_text(), "installed fonts"
            )
            self.assertEqual((source / "font-index").read_text(), "installed fonts")

    def test_logo_is_copied_and_only_its_generated_path_becomes_relative(self):
        from opensiddur_infra.runner import portable_notice_renderer

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.png"
            source.write_bytes(b"synthetic-logo")
            output = root / "render" / "book.tex"

            def original(notice, logo):
                return (
                    "notice " + notice + " \\includegraphics{" + logo.as_posix() + "}"
                )

            renderer = portable_notice_renderer(original, output)
            self.assertEqual(
                renderer("credit", source), "notice credit \\includegraphics{logo.png}"
            )
            self.assertEqual(
                (output.parent / "logo.png").read_bytes(), b"synthetic-logo"
            )
            self.assertEqual(
                renderer("credit", output.parent / "logo.png"),
                "notice credit \\includegraphics{logo.png}",
            )

    def test_pdf_pass_reporting_tracks_actual_subprocess_launches(self):
        import sys
        import types

        from opensiddur_infra import runner

        fake = types.ModuleType("opensiddur.exporter.refdb")

        class ReferenceDatabase:
            def __init__(self, path=None):
                pass

        fake.ReferenceDatabase = ReferenceDatabase
        with tempfile.TemporaryDirectory() as directory:
            event = Path(directory) / "progress.json"

            def program(*args, **kwargs):
                import subprocess

                subprocess.run(["lualatex", "synthetic.tex"])
                self.assertEqual(
                    json.loads(event.read_text()), {"pass": 1, "phase": "typesetting"}
                )
                subprocess.run(["bibtex", "synthetic"])
                self.assertEqual(
                    json.loads(event.read_text()), {"pass": 1, "phase": "bibliography"}
                )
                subprocess.run(["lualatex", "synthetic.tex"])

            with (
                patch.dict(sys.modules, {"opensiddur.exporter.refdb": fake}),
                patch.dict(
                    "os.environ",
                    {"REFERENCE_DB": "synthetic.db", "BUILD_PROGRESS_FILE": str(event)},
                ),
                patch.object(sys, "argv", ["runner", "synthetic.module"]),
                patch("subprocess.run") as invoke,
                patch("runpy.run_module", side_effect=program),
            ):
                runner.main()
                self.assertEqual(invoke.call_count, 3)
            self.assertEqual(
                json.loads(event.read_text()), {"pass": 2, "phase": "typesetting"}
            )


class TypstProgressTests(unittest.TestCase):
    def test_typst_compiles_count_as_runs_and_its_queries_do_not(self):
        from opensiddur_infra.runner import PassCounter

        counter = PassCounter("/opt/bin/typst")
        self.assertEqual(
            counter.event(["/opt/bin/typst", "compile", "w0.typ"]),
            {"pass": 1, "phase": "typst"},
        )
        self.assertIsNone(counter.event(["typst", "query", "w0.typ", "<mark>"]))
        self.assertIsNone(counter.event(["typst", "--version"]))
        self.assertIsNone(counter.event(["pdftotext", "w0.pdf", "-"]))
        self.assertEqual(
            counter.event(["typst", "compile", "w1.typ"]),
            {"pass": 2, "phase": "typst"},
        )

    def test_typst_runs_show_on_the_pdf_step_beyond_latex_pass_limit(self):
        from opensiddur_infra.progress import Progress

        store = MemoryStore()
        store.atomic(
            ["account:owner"],
            lambda rows: rows.update(
                {
                    "account:owner": {
                        "kind": "account",
                        "owner": "owner",
                        "enabled": True,
                        "consent": {"version": "test"},
                    }
                }
            ),
        )
        builds = Builds(store, "test")
        row = builds.submit(
            "owner", {"book": {"project": "synthetic"}}, ["pdf"], "full", "test"
        )
        progress = Progress(builds, row["id"], row["steps"])
        progress.pdf_pass({"pass": 250, "phase": "typst"})
        stored = store.get("build:" + row["id"])
        pdf = next(step for step in stored["steps"] if step["id"] == "pdf")
        self.assertEqual((pdf["pass_number"], pdf["phase"]), (250, "typst"))
        self.assertEqual(stored["stage"], "Typeset PDF · Typst run 250")
        # LuaLaTeX passes stay bounded as before.
        progress.pdf_pass({"pass": 250, "phase": "typesetting"})
        self.assertEqual(store.get("build:" + row["id"])["stage"], stored["stage"])
