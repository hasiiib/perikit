"""Build perikit/devices.json.xz: which USB numbers are keyboards or mice, their names, and models to choose from.

Usage: python -I packaging/device_table.py <folder>

The folder holds copies of these projects (all free to use in GPL-3.0 software):
  openrgb    gitlab.com/CalcProgrammer1/OpenRGB (GPL-2.0-or-later)
  openrazer  github.com/openrazer/openrazer (GPL-2.0-or-later)
  ratbag     github.com/libratbag/libratbag (MIT)
  rivalcfg   github.com/flozz/rivalcfg (WTFPL)
  sino       github.com/carlossless/sinowealth-kb-tool (MIT)
  wdbm       github.com/krisgfx9/Wireless-Device-Battery-Monitor (GPL-3.0)
  openkey    github.com/BakulBd/OpenKey (MIT)
  mousedock  github.com/late-autumn-gif/mousedock (MIT), only docs/device-db/mouse-db.md
  lsusb.md   the README of github.com/linuxhw/LsUSB (CC-BY-4.0)
and usb.ids and the mouse list of systemd are read from this computer.

Result: {"ids": {"vvvvpppp": [kind, name or [names], receiver]}, "k": [names], "m": [names], "sizes": {name: size},
         "brands": {"vvvv": name}, "razer": {"pppp": [highest DPI, 1 if it reports up to 8000 times per second]}}
A kind is "k", "m" or "b" (both). The name is a list when several models share the number, or may do so: many brands
buy the same chip and leave its number as it is.
"""
import json
import lzma
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MOUSE = re.compile(r"\b(mouse|mice|trackball|deathadder|viper|basilisk|naga|mamba|orochi|lancehead|cobra|diamondback|abyssus|taipan|"
                   r"ouroboros|krait|jugan|atheris|rival|sensei|aerox|prime|kinzu|kana|pulsefire|harpoon|scimitar|sabre|glaive|"
                   r"nightsword|ironclaw|katar|dark ?core|m[56]5|m55|gladius|pugio|chakram|keris|spatha|harpe|kone|burst|nyth|tyon|kain|"
                   r"clutch|superlight|g[2-9]0[0-9]s?|g1[08][0-9]|g90[0-9]|model [oid]\b|lift|mx (master|anywhere|vertical|ergo)|"
                   r"pro click|deathstalker click)\b", re.I)
KEYBOARD = re.compile(r"\b(keyboards?|keypad|kbd|blackwidow|huntsman|ornata|cynosa|tartarus|orbweaver|deathstalker|nostromo|apex|alloy|strafe|"
                      r"k[1-9]\d?0?\d?|vulcan|vigor|azoth|falchion|scope|claymore|mx keys|tkl|g(213|413|51[0-9]|610|810|815|910|915))\b", re.I)
OTHER = re.compile(r"headset|headphone|mouse ?pad|bungee|mouse ?mat|mousemat|speaker|kraken|microphone|stand\b|dock|hub\b|case\b|laptop|notebook|monitor|"
                   r"motherboard|cooler\b(?! master)|fan|light(ing)? ?(node|strip)|gamepad|controller|webcam|blade|firefly|goliathus|chroma (arg|hdk)|"
                   r"barracuda|nari|leviathan|tiamat|thunderbolt|base station|charging|charger|qck|arctis|siberia|strider|receiver for|joystick|tablet|"
                   r"touchpad|touch ?screen|finger|bootloader|dfu|buds|soundbar|quantum|earphone|amplifier|dac\b", re.I)
COLOURS = re.compile(r"\s*\((wired|wireless|receiver|usb|dongle|bluetooth|cable|2\.4 ?ghz?|hp|white|black|pink|red)[^)]*\)|\s+\b(wired|wireless|receiver|dongle)$", re.I)

GENERIC = re.compile(r"^(\W*(usb|optical|wireless|wired|gaming|mouse|keyboard|device|mini|2\.4g?h?z?|receiver|dongle|laser|scroll|wheel|multimedia|"
                     r"\d+ ?keys?|bluetooth|composite|a4tech|dareu|hator|and|combo)\W*)+$", re.I)
# Numbers of chip makers, which keyboards and mice of any brand carry.
SHARED = {0x258A, 0x0C45, 0x3151, 0x05AC, 0x320F, 0x1A2C, 0x25A7, 0x1EA7, 0x1D57, 0x062A, 0x04D9, 0x1C4F, 0x248A, 0x36B0, 0xA8A4, 0xA8A5,
          0x3938, 0x30FA, 0x18F8, 0x093A, 0x1BCF, 0x276D, 0x32C2, 0x1915, 0x4E53, 0x1A81, 0x2EA8, 0x342D, 0x5566, 0x0483, 0x1D50, 0x16C0, 0x4C4A, 0x1209,
          0x10D6, 0x0461, 0x0D8C}
BRANDS = """8BitDo|A4Tech|ABKO|Acer|AJAZZ|Akko|Alienware|AngryMiao|Anne|AOC|Apple|Archon|ASRock|ASUS|ATK|Attack Shark|Aula|AUSDOM|Bajeal|
BenQ|BlitzWolf|Bloody|BOYI|Canyon|Cherry|Chilkey|CIDOO|Cooler Master|Corsair|Cougar|COX|Creative|Dareu|Dark Project|darkFlash|Darmoshark|
Das Keyboard|DeepCool|Dell|Delux|DrunkDeer|Ducky|Dukharo|Durgod|Dygma|Edifier|Elecom|Endgame Gear|Endorfy|Epomaker|EVGA|EWEADN|Fantech|Feker|
Finalmouse|FirstBlood|FL Esports|Fnatic|FuryCube|Fujitsu|G-Wolves|G.Skill|GameSir|Gamakay|Gamdias|GANSS|Geezer|GemRise|Genesis|Genius|
Gigabyte|Glorious|Golden Field|Google|HATOR|Havit|HECATE|Hexgears|Higround|Hoco|HP|HUAWEI|HyperX|HYTE|i-Rocks|iKBC|iMICE|Inphic|Incott|IQUNIX|IROK|
Jedel|Kensington|Keychron|Keydous|KiiBOOM|Kysona|Kzzi|Lamzu|LANGTU|Lemokey|Lenovo|LEOBOG|Leopold|LG|Lingbao|Lofree|Logitech|LUMINKEY|
Machenike|MADLIONS|MageGee|Marsback|Marvo|MCHOSE|Mechlands|Meetion|MelGeek|Micropack|Microsoft|MIONIX|Mofii|Monka|MonsGeek|MotoSpeed|Mountain|MSI|
Newmen|Ninjutso|NOPPOO|NuPhy|Nubwo|NZXT|Onikuma|Onten|Patriot|PC Power|Philips|Piifox|Prolink|Pulsar|QSENN|QPAD|Rampage|Rapoo|RAWM|Razer|Redragon|Red Square|
Rexus|Robeetle|ROCCAT|Royal Kludge|ROYALAXE|Sades|Samsung|Scyrox|Sharkoon|Skyloong|Speedlink|Sprime|SteelSeries|T-Wolf|Tecware|TeckNet|
Thermaltake|ThinkPad|Thunderobot|Titan|Trust|Turtle Beach|Ugreen|Valkyrie|Value-Top|Varmilo|VAXEE|VGN|ViewSonic|VTER|VXE|WAIZOWL|WiWU|WLMouse|WOBKEY|Womier|
Wooting|Xenics|XIBERIA|Xiaomi|XO|XPG|Xtreme|Xtrike Me|YUNZII|Zebronics|Zelotes|Zifriend|ZOWIE|Zuoya""".replace("\n", "").split("|")
CANON = {brand.lower(): brand for brand in BRANDS}
RENAME = {"royalkludge": "Royal Kludge", "rk": "Royal Kludge", "a4 tech": "A4Tech", "madcatz": "Mad Catz", "dragonfly": "VGN Dragonfly",
          "kye": "Genius", "thunderobot": "Thunderobot", "hewlett-packard": "HP", "asus rog": "ASUS ROG"}
JUNK = re.compile(r"[*]|\b(mouse|keyboard|bundle|laser|labs|systems|prime$|spacepilot|connexion|remote|adapter|ovu\d+|presenter|device)\b", re.I)
FIXES = {"046dc077": ["m", "", 0],                     # libratbag calls the M100 an MX Vertical
         "09da0025": ["", "", 1]}                      # one receiver for mice (FB35C) and keyboards (FBX51C)
TAIL = re.compile(r"\s+(gaming|optical|laser|mechanical|illuminated|wireless|wired|usb|rgb)?\s*(keyboard|mouse|mice)$", re.I)


def tidy(name: str) -> str:
    """The name with its brand in one spelling, or nothing when it does not start with a known brand."""
    for old, new in RENAME.items():
        if name.lower().startswith(old + " "):
            name = new + name[len(old):]
    for size in (3, 2, 1):
        words = name.split()
        if brand := CANON.get(" ".join(words[:size]).lower()):
            rest = words[size:]
            while rest and rest[0].lower() == brand.lower():
                rest = rest[1:]
            short = TAIL.sub("", " " + " ".join(rest)).strip()
            short = re.sub(r"(\d\S*(?: \w+)?) \d$", r"\1", re.sub(r"\s+(2\.4 ?G|\d-?in-?1)$", "", short, flags=re.I))     # "S137 4 in 1"
            short = re.sub(r"\b(Rgb|Tkl|Iso|Se|He|Bt|Usb|Rk(?=[A-Z]?\d)|Rkg(?=\d))", lambda m: m[0].upper(), short)
            if JUNK.search(short):
                return ""
            rest = short if re.search(r"\d|\w+ \w+", short) or short and not GENERIC.search(short) else ""
            return f"{brand} {rest}" if rest and not GENERIC.search(rest) else ""
    return ""


ids: dict[str, list[tuple[int, str, str, bool]]] = defaultdict(list)      # number -> (rank, kind, name, receiver)


def kind_of(text: str) -> str:
    if OTHER.search(text):
        return ""
    mouse, keyboard = MOUSE.search(text), KEYBOARD.search(text)
    if mouse and keyboard:                     # "Keyboard Mouse Combo", but not "K65 mouse"
        low = text.lower()
        return "b" if "keyboard" in low and "mouse" in low else "m" if "mouse" in low else "k" if "keyboard" in low else ""
    return "m" if mouse else "k" if keyboard else ""


def add(rank: int, vendor, product, kind: str, name: str = "", receiver: bool = False) -> None:
    vendor, product = (int(v, 16) if isinstance(v, str) else v for v in (vendor, product))
    name = re.sub(r"\s+", " ", re.sub(r"[™®]", "", name)).strip(" -–,;")
    receiver = receiver or bool(re.search(r"receiver|dongle|2\.4", name, re.I))
    short = COLOURS.sub("", COLOURS.sub("", name)).strip(" -–,;")
    short = tidy(short) if name.isascii() and len(short) <= 44 and "PID" not in name else ""
    if kind and vendor and product:
        ids[f"{vendor:04x}{product:04x}"].append((rank, kind, short, receiver))


def text_of(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def openrgb(folder: Path) -> None:
    files = [f for f in (folder / "Controllers").rglob("*") if f.suffix in (".h", ".cpp")]
    everywhere, by_folder = {}, defaultdict(dict)
    for file in files:
        for name, value in re.findall(r"#define\s+(\w+)\s+(0x[0-9A-Fa-f]{1,4})\b", text_of(file)):
            everywhere.setdefault(name, value)
            by_folder[file.parent][name] = value
    for file in files:
        text, own = text_of(file), by_folder[file.parent]
        for args in re.findall(r"REGISTER_HID_\w+\s*\((.*?)\);", text):
            parts = re.match(r'\s*"([^"]+)"\s*,\s*(\w+)\s*,\s*(\w+)\s*,\s*(\w+)', args)
            if not parts:
                continue
            name, detect, *numbers = parts.groups()
            vendor, product = (n if n.startswith("0x") else own.get(n) or everywhere.get(n) for n in numbers)
            if vendor and product:
                add(2, vendor, product, kind_of(f"{name} | {re.sub(r'([a-z])([A-Z])', r'\1 \2', detect)}")
                    or kind_of(re.sub(r"([a-z])([A-Z])", r"\1 \2", file.parent.name)), name)
    razer = text_of(folder / "Controllers/RazerController/RazerDevices.cpp")
    for name, pid, kind in re.findall(r'"(Razer [^"]+)",\s*(\w+),\s*DEVICE_TYPE_(MOUSE|KEYBOARD|KEYPAD)\b', razer):
        if number := everywhere.get(pid):
            add(1, 0x1532, number, "m" if kind == "MOUSE" else "k", name)


def openrazer(folder: Path) -> None:
    for file, kind in (("razermouse_driver.h", "m"), ("razerkbd_driver.h", "k")):
        for name, pid in re.findall(r"#define USB_DEVICE_ID_(RAZER_\w+)\s+(0x\w+)", text_of(folder / "driver" / file)):
            if "BLADE" in name or "BOOK" in name:
                continue
            words = [w if re.search(r"\d", w) or w in ("TE", "V", "HD", "XE", "TKL") else w.title() for w in name.split("_")]
            add(4, 0x1532, pid, kind, " ".join(words))


def ratbag(folder: Path) -> None:
    for file in (folder / "data/devices").glob("*.device"):
        text = text_of(file)
        name = re.search(r"^Name=(.+)$", text, re.M)
        kind = (re.search(r"^DeviceType=(\w+)", text, re.M) or [0, "mouse"])[1]
        for match in re.findall(r"usb:([0-9a-f]{4}):([0-9a-f]{4})", text):
            if name and kind in ("mouse", "keyboard"):
                add(1, *match, kind[0], name[1].partition("/")[0])


def rivalcfg(folder: Path) -> None:
    for file in (folder / "rivalcfg/devices").glob("*.py"):
        for name, vendor, product in re.findall(r'"name": "([^"]+)",\s*"vendor_id": (0x\w+),\s*"product_id": (0x\w+)', text_of(file)):
            add(1, vendor, product, "m", re.sub(r"\s*\(.*", "", name))


def sino(folder: Path) -> None:
    text = text_of(folder / "src/device_spec.rs")
    for name, vendor, product in re.findall(r"pub const DEVICE_(\w+): .*?vendor_id: (0x\w+),\s*product_id: (0x\w+)", text, re.S):
        if not name.startswith("BASE"):
            add(5, vendor, product, "m" if "MODEL_O" in name else "k", name.replace("_", " ").title())


def wdbm(folder: Path) -> None:
    boards = re.compile(r"keyboard|ikf|rongyuan|nuphy|keychron|royal_kludge|via_dongle|akko", re.I)
    for file in (folder / "src/drivers").iterdir():
        text = text_of(file)
        if file.name == "vgn_table.inc":
            for vendor, product, receiver, name in re.findall(r"\{ (0x\w+), (0x\w+),.*?(true|false)\s*\},\s*//\s*(.+)", text):
                mouse = re.search(r"\b(F1|F2|R1|S2|Dragonfly|Mad|MAD R|Siren|X\d|M\d)", name) and not re.search(r"\b[VNSA]\d\d", name)
                add(2, vendor, product, "m" if mouse else "k", name, receiver == "true")
            continue
        if re.search(r"headset|sony|jbl|gamesir|audio|airpods|unsupported|playstation|xiberia|steelseries|razer|barracuda", file.name):
            continue
        if vendor := {"rapoo.cpp": 0x24AE, "darmoshark.cpp": 0x248A}.get(file.name):      # here rows are {cable, receiver, name}
            for one, other, name in re.findall(r'\{\s*(0x[0-9A-Fa-f]{4}),\s*(0x[0-9A-Fa-f]{4}),\s*L"([^"]+)"', text):
                add(2, vendor, one, "m", name)
                add(2, vendor, other, "m", name)
            continue
        for vendor, product, rest in re.findall(r"\{\s*(0x[0-9A-Fa-f]{4}),\s*(0x[0-9A-Fa-f]{4}),([^{}]*)\}", text):
            name = re.search(r'L"([^"]+)"', rest)
            name = name[1] if name else ""
            if ":" in name:                                 # an internal key, not a name
                name = ""
            board = "KB" in rest.split(",") or re.search(r"\bKB\b", rest) or KEYBOARD.search(name) or boards.search(file.name)
            if OTHER.search(name) or re.search(r"Xiberia|Hecate", rest):
                continue
            add(3, vendor, product, "k" if board and "mouse" not in name.lower() else "m", name)


def openkey(folder: Path) -> None:
    text, brand = text_of(folder / "docs/RESEARCH_INVENTORY.md"), ""
    for line in text.splitlines():
        if line.startswith("## "):
            brand = line[3:].strip()
            continue
        cells = [c.strip() for c in line.split("|")]
        if len(cells) < 5 or not cells[1] or cells[1] in ("Model",) or cells[1].startswith("---"):
            continue
        models = [m.strip() for m in re.sub(r"\(.*?\)", "", cells[1]).split(" / ")]
        named = brand if brand[:1].isupper() and brand not in ("Other makers", "Vial", "ZMK", "EVision", "Windows Dynamic Lighting") else ""
        single = f"{named} {models[0]}".strip() if len(models) == 1 and "," not in models[0] else ""
        for part in cells[3].split(";"):
            for vendor, product in re.findall(r"\b([0-9A-F]{4}):([0-9A-F]{4})\b", part):
                add(3, vendor, product, "k", single, "2.4" in part or "receiver" in part)
        if named and "Searched" not in named and "scope" not in named:
            for model in models:
                for one in model.split(", "):
                    if 2 < len(one) < 26 and re.search(r"\d", one):
                        extra["k"].add(f"{named} {one}")
    for file in ("ajazz-web.json", "maker-app.json"):
        for row in json.loads(text_of(folder / "packages/devices/src" / file)):
            for model in row["models"]:
                add(3, row["vendorId"], row["productId"], "k", model, row.get("receiver", False))


def mousedock(folder: Path) -> None:
    text = text_of(folder / "docs/device-db/mouse-db.md")
    for line in text.splitlines():
        cells = [c.strip() for c in line.split("|")]
        for number in re.findall(r"\b0x([0-9A-Fa-f]{4}):0x([0-9A-Fa-f]{4})\b", line):
            name = cells[2] if len(cells) > 3 and re.search(r"[A-Za-z]{2}", cells[2]) else ""
            if not re.search(r"键盘|keyboard", line, re.I):
                add(4, *number, kind_of(name) or "m", name)


def lsusb(file: Path) -> None:
    kind = ""
    for line in text_of(file).splitlines():
        if line.startswith("### "):
            kind = {"### Input/keyboard (USB)": "k", "### Input/mouse (USB)": "m"}.get(line.strip(), "")
        row = re.match(r"\| (\w{4}):(\w{4}) \| ([^|]*)\| ([^|]*)\|", line)
        if kind and row and row[1] not in ("046d", "0000", "28de", "1050", "048d") and "(R)" not in row[4] and "..." not in row[4]:
            combo = re.search(r"keyboard.*mouse|transceiver|combo", row[4], re.I)
            add(6, row[1], row[2], "" if combo else kind)


def usb_ids(file: Path) -> None:
    vendor = brand = ""
    for line in text_of(file).splitlines():
        if line.startswith("C 00"):
            break
        if row := re.match(r"([0-9a-f]{4})  (.+)", line):
            vendor, brand = row[1], re.split(r",| Inc| Corp| Co\b| Ltd| Technolog| Electronics| GmbH|\[", row[2])[0].strip()
        elif row := re.match(r"\t([0-9a-f]{4})  (.+)", line):
            kind = kind_of(row[2])
            if vendor and kind and not (vendor == "046d" and "eceiver" in row[2]):
                name = re.sub(r"\[.*?\]|\(.*?\)", "", row[2]).strip()
                add(7, vendor, row[1], kind, name if name.lower().startswith(brand.lower()) else f"{brand} {name}")


def systemd(file: Path) -> None:
    for vendor, product, name in re.findall(r"^mouse:usb:v(\w{4})p(\w{4}):name:([^*:]+):", text_of(file), re.M):
        if not re.search(r"touch|receiver|keyboard", name, re.I) and int(product, 16) >= 0xC000 or vendor != "046d":
            add(5, vendor, product, "m", name)


extra: dict[str, set[str]] = {"k": set(), "m": set()}
sizes: dict[str, str] = {}


def shops(file: Path) -> None:
    for line in text_of(file).splitlines():
        if line.startswith(("k|", "m|")):
            kind, name, size = (line + "||").split("|")[:3]
            extra[kind].add(name)
            if size:
                sizes[tidy(name)] = size


def best(number: str, found: list[tuple[int, str, str, bool]]) -> list:
    """One entry for a number: the kind most agree on, and the name if there is one model behind it."""
    kinds = Counter(kind for _, kind, _, _ in found)
    if number in FIXES:
        return FIXES[number]
    if number.startswith("046dc5"):
        return ["", "", False]                         # receivers of Logitech carry anything
    if kinds["b"] and not (kinds["k"] or kinds["m"]):
        kind = "b"
    elif kinds["k"] and kinds["m"]:
        ranks = {k: min(rank for rank, other, *_ in found if other == k) for k in "km"}
        if ranks["k"] == ranks["m"] or int(number[:4], 16) in SHARED:
            return ["", "", False]                     # sources disagree: the app finds out itself
        kind = min(ranks, key=ranks.get)
    else:
        kind = "k" if kinds["k"] else "m"
    receiver = any(r for *_, r in found)
    named = [(rank, name) for rank, other, name, _ in sorted(found) if other == kind and name]
    if not named:
        return [kind, "", receiver]
    if int(number[:4], 16) in SHARED:
        many = list({re.sub(r"[^a-z0-9]", "", name.lower()): name for _, name in reversed(named)}.values())
        return [kind, sorted(many, key=str.lower)[:16], receiver]
    first = [name for rank, name in named if rank == named[0][0]]
    short = min(first, key=len)
    if all(set(short.lower().split()) <= set(name.lower().split()) for name in first):
        return [kind, short, receiver]
    return [kind, sorted(set(first), key=str.lower)[:16], receiver]


def razer_limits(folder: Path) -> dict[str, list[int]]:
    """Each class describes one mouse, and takes from its parent what it does not say itself."""
    known, out = {}, {}
    for name, parent, body in re.findall(r"^class (\w+)\((\w+)\):(.*?)(?=^class |\Z)",
                                         text_of(folder / "daemon/openrazer_daemon/hardware/mouse.py"), re.S | re.M):
        top, rates, pid = (re.search(rf"\b{word} = (.+)", body) for word in ("DPI_MAX", "POLL_RATES", "USB_PID"))
        before = known.get(parent, [0, 0])
        known[name] = [int(top[1]) if top else before[0], int("8000" in rates[1]) if rates else before[1]]
        if pid and known[name][0]:
            out[f"{int(pid[1], 16):04x}"] = known[name]
    return out


def main(folder: Path) -> None:
    openrgb(folder / "openrgb")
    openrazer(folder / "openrazer")
    ratbag(folder / "ratbag")
    rivalcfg(folder / "rivalcfg")
    sino(folder / "sino")
    wdbm(folder / "wdbm")
    openkey(folder / "openkey")
    mousedock(folder / "mousedock")
    lsusb(folder / "lsusb.md")
    usb_ids(Path("/usr/share/misc/usb.ids"))
    systemd(Path("/usr/lib/udev/hwdb.d/70-mouse.hwdb"))
    shops(ROOT / "packaging/shop_names.txt")
    table = {}
    for number, found in sorted(ids.items()):
        kind, name, receiver = best(number, found)
        if kind or number in FIXES:
            table[number] = [kind, name, int(receiver)]
            for one in [name] if isinstance(name, str) else name:
                for k in ("k", "m") if kind == "b" else kind:
                    extra[k].add(one)
    names = {}
    for kind, all_names in extra.items():
        seen = {}
        for name in sorted({tidy(n) for n in all_names}, key=lambda n: (n.isupper(), n)):
            if len(name.split()) > 1 and len(name) > 4 and not re.search(r"receiver|dongle|\bKB?/?M\b", name, re.I):
                seen.setdefault(re.sub(r"[^a-z0-9+]", "", name.lower()), name)
        names[kind] = sorted(seen.values(), key=str.lower)
    by_vendor = defaultdict(Counter)
    for number, (_, name, _) in table.items():
        if isinstance(name, str) and name and int(number[:4], 16) not in SHARED:
            by_vendor[number[:4]][next(b for b in sorted(BRANDS, key=len, reverse=True) if name.startswith(b))] += 1
    brands = {vendor: found.most_common(1)[0][0] for vendor, found in by_vendor.items()
              if found.most_common(1)[0][1] >= max(2, .8 * found.total())}
    raw = json.dumps({"ids": table, **names, "sizes": sizes, "brands": brands, "razer": razer_limits(folder / "openrazer")},
                     separators=(",", ":"), ensure_ascii=False).encode()
    out = ROOT / "perikit" / "devices.json.xz"
    out.write_bytes(lzma.compress(raw, preset=9))
    print(len(table), "numbers", dict(Counter(v[0] for v in table.values())), sum(isinstance(v[1], str) and v[1] != "" for v in table.values()),
          "with a name,", sum(isinstance(v[1], list) for v in table.values()), "with several;",
          len(names["k"]), "keyboards,", len(names["m"]), "mice;", out.stat().st_size, "bytes")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
