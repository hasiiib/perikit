"""Build perikit/via.json.xz from a copy of github.com/the-via/keyboards (GPL-3.0).

Usage: python packaging/via_table.py <folder with the-via/keyboards>
"""
import json
import lzma
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from perikit import kle  # noqa: E402

KINDS = {"range", "dropdown", "toggle", "color"}


def number(value) -> int:
    return int(value, 0) if isinstance(value, str) else int(value)


def menu(items, conditions=(), heading=""):
    """Flatten a VIA menu into [id, label, kind, command, options, condition, heading]."""
    for item in items:
        if isinstance(item, str):
            yield item
            continue
        shown = conditions + ((item["showIf"],) if item.get("showIf") else ())
        content = item.get("content")
        if item.get("type") in KINDS and isinstance(content, list) and len(content) > 1 and isinstance(content[0], str):
            options = item.get("options", [])
            if item["type"] == "dropdown":
                options = [[o, i] if isinstance(o, str) else [str(o[0]), number(o[1])] for i, o in enumerate(options)]
            elif options:
                options = [number(o) for o in options if not isinstance(o, list)]
            yield [content[0], item.get("label", ""), item["type"], [number(c) for c in content[1:]], options,
                   " && ".join(f"({c})" for c in shown), heading]
        elif isinstance(content, list):
            yield from menu([c for c in content if isinstance(c, dict)], shown, item.get("label", heading))


def main(folder: Path) -> None:
    layouts, menus, boards = [], [], {}

    def index(table, value):
        if value not in table:
            table.append(value)
        return table.index(value)
    for version, part in ((3, "v3"), (2, "src")):
        for path in sorted((folder / part).rglob("*.json")):
            d = json.loads(path.read_text(encoding="utf-8"))
            keys = kle.keys(d["layouts"]["keymap"])
            if not keys:
                continue
            if version == 3:
                controls = list(menu(d.get("menus", [])))
            else:
                light = d.get("lighting", "none")
                controls = [light if isinstance(light, str) else light.get("extends", "none")]
            names = [k.get("name") or k.get("title", "") for k in d.get("customKeycodes", [])]
            matrix = d["matrix"]
            title = d["name"] if isinstance(d["name"], str) else " / ".join(d["name"]["options"])   # one id, two cases
            row = [version, title, number(matrix["rows"]), number(matrix["cols"]), index(layouts, [list(k) for k in keys]),
                   index(menus, controls), names]
            boards.setdefault(f"{int(d['vendorId'], 16):04x}:{int(d['productId'], 16):04x}", []).append(row)
    raw = json.dumps({"layouts": layouts, "menus": menus, "boards": boards}, separators=(",", ":")).encode()
    out = ROOT / "perikit" / "via.json.xz"
    out.write_bytes(lzma.compress(raw, preset=9))
    print(len(boards), "boards,", len(layouts), "layouts,", out.stat().st_size, "bytes")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
