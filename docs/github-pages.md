# Documentation site

The public site is published with GitHub Pages at
`https://nyimbi.github.io/flowforge/`. It is built from a curated set of
Markdown files, not from the whole `docs/` tree: planning documents, audit
evidence, and research notes stay in the repository and are not published.

## What is published

The published set is `scripts/site_pages.json`. It contains four groups:

- **Get started**: project description, quickstart, and core concepts.
- **Build**: JTBD guide, generator reference, workflow DSL reference,
  visual editor, mobile and BPMN support.
- **Run**: scheduler, human tasks, sub-workflows, AI execution and design
  assist, definition deployments, process intelligence, integrations.
- **Deploy**: self-hosting and the operations console.

To add or remove a page, edit that file. A page needs a `slug`, a `title`,
an optional `description`, and a `source` path relative to the repository
root. Links between published Markdown files are rewritten to site URLs;
links to unpublished docs point to the source on GitHub.

## Build locally

```bash
uv sync
uv run python scripts/build_site.py --out site --base /flowforge/
python3 -m http.server 8000 --directory site
```

Then open `http://localhost:8000/flowforge/`. The base path can be changed
with `--base /` for a user site or local preview without the project prefix.

The build is deterministic: the same sources and base path always produce
identical bytes. `tests/audit_2026/test_site_build.py` checks the curated
set, link rewriting, page assets, and determinism.

## Product screenshots

Real UI captures live in `docs/screenshots/`. They are produced by mounting
the actual React components in Chromium with Playwright:

```bash
cd tests/visual_regression
node capture_docs_screenshots.mjs
```

The harness at `tests/visual_regression/docs-harness/` mounts the designer,
JTBD editor, job map, operations console, and mobile inbox. The builder
copies the PNGs into `site/assets/screenshots/` and rewrites Markdown image
links to match the configured base path. Do not hand-edit these images;
regenerate them when the UI changes.

## Deployment

`.github/workflows/pages.yml` runs on changes to the site sources and on
manual dispatch. It installs the workspace, builds into `site/`, uploads the
Pages artifact, and deploys with `actions/deploy-pages`. Repository settings
must use **Settings → Pages → Source: GitHub Actions**.

No custom domain is configured. If one is added later, put a `CNAME` file in
the published site root and point DNS at `nyimbi.github.io`.
