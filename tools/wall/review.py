"""wall review: local/review.html, a grid of previews grouped by source."""

import html
import os
from pathlib import Path

from . import rejected, store

STYLE = """
body{margin:0;padding:24px;background:#14161a;color:#d8dbe0;font:14px/1.4 system-ui,sans-serif}
h1{font-size:20px;margin:0 0 4px}h2{font-size:16px;margin:32px 0 12px;border-bottom:1px solid #2a2e35;padding-bottom:6px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:16px}
.card{background:#1d2026;border-radius:8px;overflow:hidden}.card img{display:block;width:100%;height:auto;aspect-ratio:16/9;object-fit:cover}
.body{padding:10px 12px}.title{font-weight:600;word-break:break-word}.meta{color:#9aa1ab;font-size:12px;margin-top:4px}
.bad{color:#e0a458}a{color:#7ab7ff}
"""


def _rel(path, base):
    return html.escape(os.path.relpath(path, base).replace(os.sep, "/"), quote=True)


def build(root):
    base = store.local_dir(root)
    entries = store.list_entries(root)
    by_sha, orphans = {}, []
    for entry in entries:
        if not entry.get("sha256"):
            orphans.append(entry)
            continue
        by_sha.setdefault(entry["sha256"], []).append(entry)
    groups = {}
    for sha, same in by_sha.items():
        groups.setdefault(same[0]["source"], []).append(same)
    parts = [f"<!doctype html><meta charset=utf-8><title>wall review</title><style>{STYLE}</style>"]
    parts.append(f"<h1>Inbox review</h1><div class=meta>{len(by_sha)} images from {len(groups)} sources. {len(rejected.load_records(root))} rejected. Local only; nothing here is licensed for the set until `wall add`.</div>")
    for source in sorted(groups):
        parts.append(f"<h2>{html.escape(source)} ({len(groups[source])})</h2><div class=grid>")
        for same in groups[source]:
            parts.append(_card(root, base, same))
        parts.append("</div>")
    if orphans:
        parts.append("<h2>entries without an image</h2><ul>")
        parts.extend(f"<li>{html.escape(entry['source'])}/{html.escape(entry['name'])}</li>" for entry in orphans)
        parts.append("</ul>")
    target = base / "review.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(parts), encoding="utf-8")
    return target, len(by_sha)


def _card(root, base, same):
    entry = same[0]
    files = store.entry_files(root, entry)
    licence = entry.get("licence", "unknown")
    licence_class = " bad" if licence == "unknown" else ""
    names = ", ".join(f"{item['source']}/{item['name']}" for item in same)
    page = entry.get("page_url", "")
    lines = [
        f"<div class=title>{html.escape(entry['name'])}</div>",
        f"<div class=meta>{html.escape(entry.get('title') or '')}</div>",
        f"<div class=meta>{html.escape(names)}</div>",
        f"<div class=meta>author: {html.escape(entry.get('author') or 'unknown')}"
        f" · <span class='{licence_class.strip()}'>licence: {html.escape(licence)}</span></div>",
        f"<div class=meta>{entry.get('width', '?')}x{entry.get('height', '?')} · "
        f"{round(entry.get('bytes', 0) / 1048576, 1)} MB</div>",
        f"<div class=meta><a href=\"{html.escape(page, quote=True)}\">page</a> · "
        f"<a href=\"{_rel(files['screen'], base)}\">screen</a> · <a href=\"{_rel(files['original'], base)}\">original</a></div>",
    ]
    return (
        f'<div class=card><a href="{_rel(files["screen"], base)}"><img loading=lazy src="{_rel(files["thumb"], base)}"></a>'
        f'<div class=body>{"".join(lines)}</div></div>'
    )
