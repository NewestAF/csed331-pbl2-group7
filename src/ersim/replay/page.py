from __future__ import annotations

import json
from html import escape
from pathlib import Path

TEMPLATE = Path(__file__).with_name("template.html")


def write_page(replay: dict, out: str | Path) -> Path:
    data = json.dumps(replay, separators=(",", ":")).replace("</", "<\\/")
    html = TEMPLATE.read_text(encoding="utf-8")
    html = html.replace("__TITLE__", escape(replay["title"])).replace("__DATA__", data)
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path
