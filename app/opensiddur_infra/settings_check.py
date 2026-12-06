"""Readable results of the processor's settings check (opensiddur.exporter.check_book).

The check runs as a build's first step and writes every problem it finds to worker.log, and to a
JSON file that this module turns into what the builder shows: the first problem, its remedy in
the builder's own words (catalog titles, the Sources and Customs tabs), and where the full list
is.
"""

import json
from pathlib import Path

from .progress import CHECK_STEP

#: Problems kept on the build record; the log has them all.
MAX_PROBLEMS = 20


class SettingsCheckFailed(Exception):
    """The settings check found errors; the build stops before compiling."""

    def __init__(self, message, problems, count):
        super().__init__(message)
        self.problems = problems
        self.count = count


def with_check_step(steps):
    """A stored step plan from before builds were checked, with the check after prepare."""
    position = next(
        (i + 1 for i, step in enumerate(steps) if step["id"] == "prepare"), 0
    )
    return [*steps[:position], dict(CHECK_STEP), *steps[position:]]


def read_catalog(path):
    """The bundle's catalog, or nothing: titles only make the message friendlier."""
    try:
        catalog = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return catalog if isinstance(catalog, dict) else {}


def destinations(kind, formats):
    """The compiles a build makes, as build_steps orders them."""
    outputs = [kind] if kind in {"html", "pdf"} else formats
    return list(
        dict.fromkeys(
            "electronic" if output == "html" and kind == "full" else "print"
            for output in outputs
        )
    )


def _title(projects, identifier):
    project = projects.get(identifier)
    if not project:
        return identifier
    title, language = project.get("title") or identifier, project.get("language")
    return f"“{title}” ({language})" if language else f"“{title}”"


def _feature_label(catalog, feature):
    group, _, name = feature.partition("/")
    label = (
        (catalog.get("feature_labels") or {})
        .get("features", {})
        .get(group, {})
        .get(name, {})
        .get("label")
    ) or name
    return f"“{label}” in the {group.removeprefix('opensiddur:')} group"


def describe(problem, catalog):
    """One problem as {message, fix}, in the builder's terms where the check gave them."""
    if problem.get("code") != "unresolved-transclusion":
        return {"message": problem["message"], "fix": problem.get("fix")}
    projects = {p["id"]: p for p in catalog.get("projects", [])}
    carriers = [_title(projects, p) for p in problem.get("suggested_projects", [])]
    message = (
        f"The book includes {problem['urn']}, which none of your text priorities "
        f"provide. It is in {', '.join(carriers)}."
    )
    fix = (
        f"Add {carriers[0]}"
        if len(carriers) == 1
        else f"Add one of {', '.join(carriers)}"
    ) + " to Text priorities on the Sources tab."
    leave_out = problem.get("leave_out") or []
    if leave_out:
        fix += (
            " Or, to leave it out, set "
            + " or ".join(_feature_label(catalog, f) for f in leave_out)
            + " to false on the Customs tab."
        )
    return {"message": message, "fix": fix}


def _describe_safely(problem, catalog):
    try:
        return describe(problem, catalog)
    except (KeyError, TypeError, AttributeError, IndexError):
        message = problem.get("message") if isinstance(problem, dict) else None
        return {"message": str(message or "A problem with the settings."), "fix": None}


def failure(report, catalog):
    """The SettingsCheckFailed for a check that found errors, from its JSON report.

    None if there is no readable report of errors: then it was not the settings that the
    check failed on.
    """
    try:
        problems = json.loads(Path(report).read_text())["problems"]
        errors = [p for p in problems if p.get("severity") == "error"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if not errors:
        return None
    described = [_describe_safely(p, catalog) for p in errors]
    count = len(errors)
    first = described[0]
    parts = [first["message"]]
    if first.get("fix"):
        parts.append("Fix: " + first["fix"])
    if count > 1:
        parts.append(f"…and {count - 1} more.")
    parts.append(
        f"The settings check found {count} problem{'s' if count != 1 else ''}; "
        f"{'all are' if count != 1 else 'it is'} listed in worker.log."
    )
    return SettingsCheckFailed(" ".join(parts), described[:MAX_PROBLEMS], count)
