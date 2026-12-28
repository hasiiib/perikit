"""Which keyboard a board number stands for, and what that model can do.

models.json comes from the device tables of sharkfin (GPL-3.0-or-later).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

AK680 = 2255  # the board this app was built and tested with


@dataclass(frozen=True)
class Model:
    id: int = AK680
    name: str = "AJAZZ AK680 MAX HE"
    profiles: int = 4
    magnetic: bool = True
    swapped_light: bool = False  # rainbow and fixed colour use each other's code
    classic: bool = False        # the older command set of this keyboard platform ("yc500")
    effects: tuple[int, ...] = ()  # built-in light effects; empty when not known
    brightness: int = 4
    edge_light: bool = False
    debounce: bool = False
    sleep: bool = False          # wireless models switch off after a while
    bulk_keys: bool = False      # takes whole key tables only

    @property
    def tested(self) -> bool:
        return self.id == AK680

    @property
    def switches(self) -> bool:
        """Switch settings can be changed. Older magnetic boards use another format."""
        return self.magnetic and not self.classic

    @property
    def pictures(self) -> int:
        return 1 if self.classic else 5


@lru_cache(maxsize=1)
def _table() -> dict[str, dict]:
    return json.loads((Path(__file__).parent / "models.json").read_text(encoding="utf-8"))


def count() -> int:
    return len(_table()["boards"])


def lookup(board: int) -> Model | None:
    row = _table()["boards"].get(str(board))
    if row is None:
        return None
    name, profiles, magnetic, swapped, classic, light, extras = row
    brightness, effects = _table()["lights"].get(light, (4, ()))
    return Model(board, name, profiles, bool(magnetic), bool(swapped), bool(classic), tuple(effects), brightness,
                 bool(extras & 1), bool(extras & 2), bool(extras & 12), bool(extras & 16))
