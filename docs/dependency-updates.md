# Dependency updates

## Temporary web audit exception

CI runs `python3 scripts/check_npm_audit.py`. Production dependencies retain
`npm audit --omit=dev --audit-level=high` without exceptions. The full audit
temporarily permits only
[GHSA-fc5q-39xc-vjpf](https://github.com/advisories/GHSA-fc5q-39xc-vjpf)
for locked, development-only `picomatch` **4.0.7**, including findings npm
propagates through Vite, Vitest, tinyglobby, fdir and the React plugin. Other
high/critical advisories, production exposure, changed picomatch versions,
invalid reports and audit execution errors still fail.

The advisory was reviewed on November 17, 2026 and blocked Ruff PR #32 despite
passing builds and tests. At review time npm's latest picomatch was 4.0.7,
GitHub listed no patched version, and the production audit was clean. The risk
is regular expression denial of service from attacker-controlled glob patterns;
this project uses picomatch through development tooling, not its browser runtime.
This exception accepts that tooling risk temporarily; it does not fix picomatch.

The exception expires at **2026-12-01 00:00 UTC**, when CI fails until it is
removed or explicitly reviewed. Once a patched release is available, update the
lockfile, restore `npm --prefix web audit --audit-level=high` in CI and remove
the wrapper and its exception-specific tests. Do not use `npm audit fix --force`
to downgrade Vite/Vitest as a substitute for a patched picomatch release.

## Dependabot policy

Dependabot checks all four ecosystems weekly. Minor and patch version updates
are grouped per ecosystem, with separate patch groups for the auto-merge
allowlist. The allowlist groups come first so matching patches stay eligible for
auto-merge; allowlisted minor updates join the routine review group. Major
version updates remain separate PRs. Security updates have separate groups per
ecosystem, including separate allowlisted patch groups, and retain Dependabot's
immediate handling.

The auto-merge workflow accepts only verified Dependabot commits targeting `main`
from a branch in this repository. Every dependency in the PR must be a development
dependency, a patch update, and on this explicit allowlist:

| Ecosystem | Directory | Dependencies |
| --- | --- | --- |
| uv | `/` | `httpx`, `pytest`, `ruff` |
| npm | `/web` | `@testing-library/react`, `@types/react`, `@types/react-dom` |

The allowlisted packages have their own groups so unrelated updates do not block
them. Runtime dependencies, other development tools, Terraform providers, GitHub
Actions, minor/major updates, and PRs with maintainer changes require manual
review. A security PR is eligible only if it independently meets the same policy.
Missing or unknown metadata is ineligible. Keep the allowlists in
`.github/dependabot.yml` and `.github/workflows/dependabot-automerge.yml` aligned.

The privileged `pull_request_target` workflow reads metadata only: it never checks
out PR code, runs dependency installation, bypasses protections, or approves PRs.
It pins the metadata action to a commit and leaves commit verification enabled.
The merge request must match the event's head commit, so a later push needs a new
policy evaluation.

## Activate after merging the configuration

These GitHub settings are separate from versioned configuration. At preparation
time, repository auto-merge was disabled and `main` required `python`, `web`, and
`terraform`, with up-to-date branches and zero required approvals.

1. Under **Settings → General → Pull Requests**, enable **Allow auto-merge**.
2. Preserve the existing required checks on `main`. Also require
   `production-pins` if all Checks jobs should gate merging. Do not grant the
   workflow a branch-protection bypass.
3. Enable squash merging. The current workflow uses `GITHUB_TOKEN`, which cannot
   add PRs to a merge queue. To use a queue, first configure a GitHub App token
   or suitable personal access token for the merge step. The Checks workflow
   handles `merge_group` so queue checks can test the latest base plus preceding
   queued changes.
4. Existing eligible PRs need a new Dependabot push/rebase or reopen event to run
   the new workflow. New PRs are handled automatically. If required approvals are
   introduced later, they still need to be supplied before merging.

Until repository auto-merge is enabled, eligible PRs get a workflow summary
explaining the missing setting. With auto-merge enabled but no queue, automatic
merging still waits for branch freshness and required checks; the queue removes
the repeated manual update cycle. Conflicts and failed checks need intervention.

To pause automatic merging, disable this workflow and cancel auto-merge on any
already opted-in PRs (remove them from the merge queue too, if queued). Disabling
the workflow alone does not cancel existing requests.
