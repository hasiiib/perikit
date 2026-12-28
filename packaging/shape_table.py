"""Build perikit/shapes.json.xz from a copy of github.com/dniminenn/sharkfin (GPL-3.0-or-later).

Usage: python packaging/shape_table.py <folder with sharkfin>

A key is [assignment, x, y, width, height, slot]: a HID usage or four bytes as hex, then the drawing in
46 pixels per key unit, then the matrix slot or -1 where only the keyboard's own table tells it.
"""
import json
import lzma
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(folder: Path) -> None:
    data, lib = folder / "app/src-tauri/data", folder / "app/src/lib/layouts"
    names: dict[int, str] = {}
    for file in ("devices.legacy.json", "devices.json", "devices.extra.json"):
        for d in json.loads((data / file).read_text(encoding="utf-8")):
            if d.get("keyLayout", "Unknown") != "Unknown":
                names[d["id"]] = d["keyLayout"]
    known = json.loads((ROOT / "perikit/models.json").read_text(encoding="utf-8"))["boards"]
    shapes, places, boards = [], {}, {}
    for board, name in sorted(names.items()):
        file = lib / "x86.json" if name == "Common80_k72x86" else lib / "vendor" / f"{name}.json"
        if str(board) not in known or not file.exists():
            continue
        if name not in places:
            keys = []
            for k in json.loads(file.read_text(encoding="utf-8"))["keys"]:
                entry = k.get("matrixEntry")
                if entry and any(entry):
                    plain = not (entry[0] or entry[1] or entry[3])
                    slot = k.get("matrixIndex")
                    keys.append([entry[2] if plain else bytes(entry).hex(), *(round(k[c]) for c in "xywh"),
                                 -1 if slot is None else slot])
            if keys not in shapes:
                shapes.append(keys)
            places[name] = shapes.index(keys)
        boards[board] = places[name]
    raw = json.dumps({"shapes": shapes, "boards": boards}, separators=(",", ":")).encode()
    out = ROOT / "perikit" / "shapes.json.xz"
    out.write_bytes(lzma.compress(raw, preset=9))
    print(len(boards), "of", len(known), "boards,", len(shapes), "shapes,", out.stat().st_size, "bytes")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
