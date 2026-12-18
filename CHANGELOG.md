# Changelog

## [Unreleased]

- With an opensiddur-processor that gives Typst its own copy of a face it names differently
  (opensiddur-processor#456), a Typst book can use every installed family, Shlomo included,
  and the image check now requires that: each installed family must be selectable by Typst,
  directly or through its renamed copy. With an older processor it still only lists the
  families Typst knows by another name.

- PDF builds work again in development: since opensiddur-processor's glyph-fallback change
  (#371), a font chain naming a face the image lacks (the default Hebrew chain's SBL Hebrew)
  made luaotfload rebuild its font index mid-build. Under the worker's file-access policy the
  rebuild could not read the system font configuration and dropped every system font, so
  Frank Ruehl CLM was "not found". The image now turns off luaotfload's live rebuild
  (`tex/luaotfload.conf`), and the image check confirms that a missing face leaves the
  installed ones found.

- With an opensiddur-processor that has the Typst engine, the Builder can set a book's PDF
  with Typst instead of LuaLaTeX: `print.engine` on the Typography tab, with
  `print.typst.window`. LuaLaTeX stays the default. The worker image installs the Typst
  version the processor names (checked against the SHA-256 digest GitHub publishes for it) and
  poppler-utils; build progress counts Typst runs; Typst and the fonts it embeds are in the software notices. The
  image check confirms Typst finds the faces of the processor's default font chains, cannot
  read outside a build, and makes the preview book's PDF. Typst knows some installed families
  by another name (Shlomo, M+ 1p and Shuneet weights, long Noto names), so a Typst book that
  names one falls back to the next face in its chain; the image check lists them. The TeX output is the LuaLaTeX source whichever engine
  sets the PDF.

- A book build that fails, or is cancelled before any format finishes, no longer counts
  toward the daily limit of 5 books. It is still charged the compilation time it used.
- "Preview your settings" follows the scroll only beside the settings; it no longer
  floats over "Create your book".
- Development follows the `main` branches of infra, opensiddur-processor and
  opensiddur-projects, redeployed on every merge to `main` and daily when any has moved.
  Production runs the latest Builder release with the newest full releases of
  opensiddur-processor and opensiddur-projects, found when it deploys; a new daily job
  redeploys it when either publishes a newer release, unless production updates are paused.
  Nothing upstream is pinned in this repository any more; production no longer builds from a
  bootstrap snapshot.
  Production deployments no longer wait for reviewers: tagging a Builder release is the
  approval, including for the first public launch.
- With opensiddur-processor v0.8.0, the Builder offers links to the scans and the electronic
  book's scan viewer: `typography.markers.scan_links` (where the link symbol goes:
  none, inline or margin), `typography.styles.scan_link`, and `electronic.scan_viewer`
  (opening a scan inside the HTML book, full screen, beside the text or below it). They show
  in full builds only: the preview's synthetic works have no scanned pages, and a preview runs
  no scripts and loads nothing remote. Full builds of the Birnbaum siddur, Asher's Selichoth
  and the 1822 Heidenheim Haggadah have links now; JPS 1917's come with the next
  opensiddur-projects book release, which production takes automatically. v0.8.0 also
  brings other export fixes, among them parallel PDF column flow, heading direction,
  note placement and character highlights; see its changelog.
- The worker image is built on Ubuntu 26.04 instead of Debian trixie, so PDFs are typeset
  with TeX Live 2025, as in the processor's CI and development. Under trixie's TeX Live 2024,
  parallel Hebrew–English columns swapped sides and their line numbers were set over the text
  (opensiddur-processor#338). Python 3.12 now comes from uv, since Ubuntu's is 3.14.
- Checks run ruff, the Python linter and formatter, on every push and pull request.
- The Builder lists the processor's typography roles for highlights, readings, foreign text,
  references, poetry lines and list items with the other styles.
- Pin the preview fixtures whose text is the name of the style that sets it, so a preview
  shows which setting changes what.

## [0.1.0]

- Launch the Open Siddur Builder with account sign-in, saved settings, source priorities, typography, and synthetic HTML and PDF previews.
- Build downloadable prayerbooks with the pinned Open Siddur processor and source corpus.
