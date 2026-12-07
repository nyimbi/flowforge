"""Build the FlowForge documentation site from curated Markdown sources.

Deterministic: same sources and base path always produce the same bytes.
Only pages listed in scripts/site_pages.json are published. Planning, audit
and research documents stay in the repository and are not site pages.
"""

from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path
from typing import Any

from jinja2 import Environment, select_autoescape
from markdown_it import MarkdownIt
from markupsafe import Markup

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "scripts" / "site_pages.json"
ASSETS = ROOT / "scripts" / "site_assets"
REPO_URL = "https://github.com/nyimbi/flowforge"

_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="{{ description }}">
<meta name="color-scheme" content="light dark">
<title>{{ title }} - FlowForge</title>
<link rel="stylesheet" href="{{ base }}assets/style.css">
<script>
  try {
    const theme = localStorage.getItem("ff-theme");
    if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
  } catch (e) {}
</script>
</head>
<body data-page="{{ current }}">
<a class="skip-link" href="#main">Skip to content</a>
<header class="topbar">
  <a class="brand" href="{{ base }}"><span class="brand-mark">F</span><span>flowforge</span></a>
  <div class="topbar-actions">
    <div class="search-wrap">
      <input id="site-search-input" type="search" placeholder="Search docs" aria-label="Search documentation" autocomplete="off">
      <kbd>/</kbd>
      <div id="site-search-results" class="search-results" role="listbox" aria-label="Search results" hidden></div>
    </div>
    <button id="theme-toggle" class="icon-button" type="button" aria-label="Toggle dark mode">Theme</button>
    <a class="topbar-link" href="{{ repo_url }}">GitHub</a>
  </div>
</header>
<div class="layout">
  <nav class="sidebar" aria-label="Documentation">
    {% for group in groups %}
    <h2 class="nav-heading">{{ group.title }}</h2>
    <ul>
      {% for item in group.pages %}
      <li><a href="{{ item.url }}"{% if item.slug == current %} aria-current="page"{% endif %}>{{ item.title }}</a></li>
      {% endfor %}
    </ul>
    {% endfor %}
  </nav>
  <main id="main" class="content">
    <p class="breadcrumb">Docs / {% for group in groups %}{% for item in group.pages %}{% if item.slug == current %}{{ group.title }} / {{ item.title }}{% endif %}{% endfor %}{% endfor %}</p>
    <article>{{ content }}</article>
    <nav class="pager" aria-label="Page navigation">
      {% if previous %}<a class="pager-link" href="{{ previous.url }}">&larr; {{ previous.title }}</a>{% else %}<span></span>{% endif %}
      {% if next %}<a class="pager-link next" href="{{ next.url }}">{{ next.title }} &rarr;</a>{% endif %}
    </nav>
  </main>
  <aside class="toc" aria-label="On this page">
    <h2>On this page</h2>
    <ul>{% for heading in toc %}<li class="toc-{{ heading.level }}"><a href="#{{ heading.id }}">{{ heading.text }}</a></li>{% endfor %}</ul>
  </aside>
</div>
<footer class="footer">
  <span>FlowForge is Apache-2.0 licensed.</span>
  <a href="{{ repo_url }}">Source on GitHub</a>
</footer>
<script id="site-search-data" type="application/json">{{ search_data }}</script>
<script src="{{ base }}assets/site.js"></script>
</body>
</html>
"""


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "section"


def _flatten(pages: list[Any]) -> list[dict[str, Any]]:
    return [dict(page) for group in pages for page in group["pages"]]


def _rewrite_links(markdown: str, source: Path, path_to_slug: dict[str, str], base: str) -> str:
    def replace_image(match: re.Match[str]) -> str:
        alt, target = match.groups()
        if "screenshots/" not in target:
            return match.group(0)
        filename = Path(target.split("#")[0].split("?")[0]).name
        return f"![{alt}]({base}assets/screenshots/{filename})"

    markdown = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", replace_image, markdown)

    def replace(match: re.Match[str]) -> str:
        label, target, closing = match.groups()
        path_part, _, anchor = target.partition("#")
        if path_part.endswith(".md"):
            resolved = (source.parent / path_part).resolve()
            try:
                relative = resolved.relative_to(ROOT).as_posix()
            except ValueError:
                relative = path_part
            slug = path_to_slug.get(relative)
            if slug is not None:
                destination = f"{base}{slug}/"
            else:
                destination = f"{REPO_URL}/blob/main/{relative}"
            if anchor:
                destination += f"#{anchor}"
            return f"{label}{destination}{closing}"
        return match.group(0)

    return re.sub(r"(\[[^\]]+\]\()([^)]+)(\))", replace, markdown)


def _render(markdown: str) -> tuple[str, list[dict[str, str]]]:
    rendered = MarkdownIt("default").render(markdown)
    toc: list[dict[str, str]] = []
    seen: dict[str, int] = {}

    def add_id(match: re.Match[str]) -> str:
        level, inner = match.groups()
        text = html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()
        base_id = _slugify(text)
        count = seen.get(base_id, 0)
        seen[base_id] = count + 1
        heading_id = base_id if count == 0 else f"{base_id}-{count}"
        if level in {"2", "3"}:
            toc.append({"id": heading_id, "text": text, "level": level})
        return f'<h{level} id="{heading_id}">{inner}</h{level}>'

    rendered = re.sub(r"<h([1-6])>(.*?)</h\1>", add_id, rendered, flags=re.S)
    return rendered, toc


def build(*, out: Path, base: str, root: Path = ROOT) -> list[str]:
    registry = json.loads((root / "scripts" / "site_pages.json").read_text(encoding="utf-8"))
    groups = registry["groups"]
    if not base.endswith("/"):
        base += "/"
    for group in groups:
        for page in group["pages"]:
            page["url"] = base if page["slug"] == "index" else f"{base}{page['slug']}/"
    pages = _flatten(groups)
    path_to_slug = {page["source"]: page["slug"] for page in pages}

    env = Environment(
        autoescape=select_autoescape(default=True),
        keep_trailing_newline=True,
    )
    template = env.from_string(_TEMPLATE)
    out.mkdir(parents=True, exist_ok=True)

    (out / "assets").mkdir(exist_ok=True)
    for name in ("style.css", "site.js"):
        (out / "assets" / name).write_bytes((ASSETS / name).read_bytes())
    screenshot_dir = out / "assets" / "screenshots"
    screenshot_dir.mkdir(exist_ok=True)
    for image in sorted((root / "docs" / "screenshots").glob("*.png")):
        (screenshot_dir / image.name).write_bytes(image.read_bytes())

    search_entries = [
        {
            "title": page["title"],
            "description": page.get("description", ""),
            "url": page["url"],
        }
        for page in pages
    ]

    written: list[str] = []
    for index, page in enumerate(pages):
        source = root / page["source"]
        markdown = _rewrite_links(
            source.read_text(encoding="utf-8"), source, path_to_slug, base
        )
        content, toc = _render(markdown)
        search_entries[index]["headings"] = [item["text"] for item in toc]
        previous = pages[index - 1] if index > 0 else None
        following = pages[index + 1] if index < len(pages) - 1 else None
        if page["slug"] == "index":
            destination = out / "index.html"
        else:
            destination = out / page["slug"] / "index.html"
            destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            template.render(
                base=base,
                title=page["title"],
                description=page.get("description", ""),
                current=page["slug"],
                groups=groups,
                content=Markup(content),
                toc=toc,
                previous=previous,
                next=following,
                repo_url=REPO_URL,
                search_data=Markup(json.dumps(
                    search_entries, sort_keys=True, separators=(",", ":")
                ).replace("<", "\\u003c")),
            ),
            encoding="utf-8",
        )
        written.append(destination.relative_to(out).as_posix())

    (out / "robots.txt").write_text("User-agent: *\nAllow: /\n", encoding="utf-8")
    (out / "404.html").write_text(
        template.render(
            base=base, title="Not found", description="Page not found",
            current="", groups=groups,
            content=Markup("<h1>Page not found</h1><p>Use the sidebar or search to find a page.</p>"),
            toc=[], previous=None, next=None, repo_url=REPO_URL,
            search_data=Markup(json.dumps(search_entries, sort_keys=True, separators=(",", ":"))),
        ),
        encoding="utf-8",
    )
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "site")
    parser.add_argument("--base", default="/flowforge/")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    written = build(out=args.out, base=args.base, root=args.root)
    print(f"built {len(written)} pages into {args.out}")


if __name__ == "__main__":
    main()
