"""Read a keyboard-layout-editor drawing the way VIA and Vial definitions use it."""
from __future__ import annotations

import math
import re


def keys(rows: list) -> list[tuple[int, int, float, float, float, float]]:
    """(matrix row, matrix column, x, y, width, height) of the default layout, in key units."""
    out, x, y, rx, ry, angle = [], 0.0, 0.0, 0.0, 0.0, 0.0
    choices: dict[int, dict[int, list]] = {}
    for row in rows:
        if not isinstance(row, list):
            continue
        w, h, decal = 1.0, 1.0, False
        for item in row:
            if isinstance(item, dict):
                if "r" in item:
                    angle = float(item["r"])
                if "rx" in item:
                    rx = x = float(item["rx"])
                    y = ry
                if "ry" in item:
                    ry = y = float(item["ry"])
                    x = rx
                x, y = x + float(item.get("x", 0)), y + float(item.get("y", 0))
                w, h, decal = float(item.get("w", w)), float(item.get("h", h)), bool(item.get("d", decal))
                continue
            legends = str(item).split("\n")
            place = re.fullmatch(r"\s*(\d+)\s*[,，]\s*(\d+)\s*", legends[0])
            option = re.fullmatch(r"\s*(\d+)\s*,\s*(\d+)\s*", legends[3]) if len(legends) > 3 else None
            if place and not decal:
                turn, cx, cy = math.radians(angle), x + w / 2 - rx, y + h / 2 - ry
                left = rx + cx * math.cos(turn) - cy * math.sin(turn) - w / 2
                top = ry + cx * math.sin(turn) + cy * math.cos(turn) - h / 2
                key = (int(place[1]), int(place[2]), round(left, 3), round(top, 3), w, h)
                if option:
                    choices.setdefault(int(option[1]), {}).setdefault(int(option[2]), []).append(key)
                else:
                    out.append(key)
            x += w
            w, h, decal = 1.0, 1.0, False
        x, y = rx, y + 1
    for options in choices.values():       # the first option of every choice is the default
        out += options.get(0, [])
    seen, unique = set(), []
    for key in out:
        if key[:2] not in seen:
            seen.add(key[:2])
            unique.append(key)
    if not unique:
        return []
    left, top = min(k[2] for k in unique), min(k[3] for k in unique)
    return [(r, c, round(a - left, 3), round(b - top, 3), w, h) for r, c, a, b, w, h in unique]
