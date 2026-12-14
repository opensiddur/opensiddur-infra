# Open Siddur hosted builder

A GCP-hosted distribution channel for [opensiddur-processor](https://github.com/opensiddur/opensiddur-processor) and [opensiddur-projects](https://github.com/opensiddur/opensiddur-projects).

Public project browsing and settings editing; verified accounts for compiler previews and full builds. Configure source and translation priorities, annotations, customs and typography. Preview your settings on a small synthetic Hebrew/English book whose text names the style that sets it, request a PDF sample, then generate PDF/HTML with advanced TeX/XML exports. Results are private, UUID-addressed, optionally shareable, and expire after 30 days. Explicitly saved presets persist until deleted.

## Development

Requires Python 3.12, uv, Node 24/npm and Terraform 1.13.5; deploying also needs the GitHub CLI (`gh`), which looks up upstream releases. Authentication and storage integration require GCP or test doubles; no fake production authentication is provided.

```bash
uv sync --frozen --python 3.12
uv run ruff check .
uv run ruff format --check .
uv run pytest
npm --prefix web ci
npm --prefix web test
npm --prefix web run build
npm --prefix web audit --audit-level=high
terraform -chdir=infrastructure init -backend=false
terraform -chdir=infrastructure validate
```

The Python suite uses synthetic project/settings data. Cloud Build additionally tests the actual pinned catalog, presets and demo PDF/HTML in the worker image before deployment.

## Deployment and operation

- [Deployment, rollback and teardown](docs/deployment.md)
- [Builder releases and public launch](RELEASE_PROCEDURE.md)
- [Deployment verification and launch prerequisites](docs/verification.md)
- [System architecture and C4 diagrams](docs/architecture.md)
- [Privacy and account responsibilities](docs/privacy.md)
- [Software licensing](docs/licensing.md)
- [Dependabot grouping, auto-merge policy and merge queue setup](docs/dependency-updates.md)

The default configuration keeps public submissions disabled. The development pilot permits configured operator emails; production requires App Check. Publishing the UI does not open registration for compute use.

Cloud infrastructure is managed with Terraform and deployment scripts. GitHub Actions uses Workload Identity Federation; local scripts use the existing authenticated gcloud account. No credentials are committed.

## Versioning and limitations

No upstream commits are pinned in this repository; each deployment finds them (`scripts/upstream.py`). Development ([opensiddur-builder-dev.web.app](https://opensiddur-builder-dev.web.app/)) runs the `main` branches of infra, opensiddur-processor and opensiddur-projects, redeployed on every merge here and daily. Production ([opensiddur-builder-prod.web.app](https://opensiddur-builder-prod.web.app/)) runs the latest Builder release with the newest full releases of opensiddur-processor and opensiddur-projects, redeployed daily when either publishes a new one. Every deployment must pass compatibility and PDF/HTML checks.

The preview substitutes the synthetic `preview-he`/`preview-en` works (pinned in `previews.lock.json`) for the selected work and sources. They exercise representative structures and conditions but cannot illustrate every project's annotations or source coverage. Full builds preserve the selected settings without demo overrides.

All processor settings are editable, including the PDF engine (`print.engine`: LuaLaTeX, the default, or Typst); this hosted service accepts installed fonts and managed PNG/JPEG logos, not arbitrary filesystem paths, uploaded XML, remote assets or custom TeX.

## License

Application code: LGPL-3.0-or-later; see [LICENSE](LICENSE) and [COPYING](COPYING). Third-party notices are published at `/licenses` for the deployed bundle. Liturgical documents retain their individual TEI-declared licenses and generated colophons.
