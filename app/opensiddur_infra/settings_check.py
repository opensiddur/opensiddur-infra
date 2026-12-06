"""Readable results of the processor's settings check (opensiddur.exporter.check_book).

The check runs as a build's first step and writes every problem it finds to worker.log, and to a
JSON file that this module turns into what the builder shows: the first problem, its remedy in
the builder's own words (catalog titles, the Sources and Customs tabs), and where the full list
is.
"""

import json
from pathlib import Path

#: Problems kept on the build record; the log has them all.
MAX_PROBLEMS = 20


class SettingsCheckFailed(Exception):
    """The settings check found errors; the build stops before compiling."""

    def __init__(self, message, problems):
        super().__init__(message)
        self.problems = problems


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


def failure(report, catalog):
    """The SettingsCheckFailed for a check that found errors, from its JSON report."""
    try:
        problems = json.loads(Path(report).read_text())["problems"]
    except (OSError, ValueError, KeyError, TypeError):
        problems = []
    errors = [p for p in problems if p.get("severity") == "error"]
    described = [describe(p, catalog) for p in errors]
    count = len(errors)
    if not described:
        return SettingsCheckFailed(
            "The settings check found a problem. Download worker.log for details.", []
        )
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
    return SettingsCheckFailed(" ".join(parts), described[:MAX_PROBLEMS])
