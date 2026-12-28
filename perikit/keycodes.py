"""One key, many numbers: HID usage, Linux name and code, PC scan code, Mac key code."""
from __future__ import annotations

import sys

# HID usage: Linux name, Linux code, PC scan code (E0 keys have 0xE000), Mac virtual key.
_TABLE = """
4 a 30 1e 0|5 b 48 30 11|6 c 46 2e 8|7 d 32 20 2|8 e 18 12 14|9 f 33 21 3|10 g 34 22 5|11 h 35 23 4
12 i 23 17 34|13 j 36 24 38|14 k 37 25 40|15 l 38 26 37|16 m 50 32 46|17 n 49 31 45|18 o 24 18 31|19 p 25 19 35
20 q 16 10 12|21 r 19 13 15|22 s 31 1f 1|23 t 20 14 17|24 u 22 16 32|25 v 47 2f 9|26 w 17 11 13|27 x 45 2d 7
28 y 21 15 16|29 z 44 2c 6|30 1 2 2 18|31 2 3 3 19|32 3 4 4 20|33 4 5 5 21|34 5 6 6 23|35 6 7 7 22|36 7 8 8 26
37 8 9 9 28|38 9 10 a 25|39 0 11 b 29|40 enter 28 1c 36|41 esc 1 1 53|42 backspace 14 e 51|43 tab 15 f 48
44 space 57 39 49|45 minus 12 c 27|46 equal 13 d 24|47 leftbrace 26 1a 33|48 rightbrace 27 1b 30|49 backslash 43 2b 42
51 semicolon 39 27 41|52 apostrophe 40 28 39|53 grave 41 29 50|54 comma 51 33 43|55 dot 52 34 47|56 slash 53 35 44
57 capslock 58 3a 57|58 f1 59 3b 122|59 f2 60 3c 120|60 f3 61 3d 99|61 f4 62 3e 118|62 f5 63 3f 96|63 f6 64 40 97
64 f7 65 41 98|65 f8 66 42 100|66 f9 67 43 101|67 f10 68 44 109|68 f11 87 57 103|69 f12 88 58 111
70 sysrq 99 e037 105|71 scrolllock 70 46 107|72 pause 119 e11d 113|73 insert 110 e052 114|74 home 102 e047 115
75 pageup 104 e049 116|76 delete 111 e053 117|77 end 107 e04f 119|78 pagedown 109 e051 121|79 right 106 e04d 124
80 left 105 e04b 123|81 down 108 e050 125|82 up 103 e048 126|83 numlock 69 45 71|84 kpslash 98 e035 75
85 kpasterisk 55 37 67|86 kpminus 74 4a 78|87 kpplus 78 4e 69|88 kpenter 96 e01c 76|89 kp1 79 4f 83|90 kp2 80 50 84
91 kp3 81 51 85|92 kp4 75 4b 86|93 kp5 76 4c 87|94 kp6 77 4d 88|95 kp7 71 47 89|96 kp8 72 48 91|97 kp9 73 49 92
98 kp0 82 52 82|99 kpdot 83 53 65|100 102nd 86 56 10|101 compose 127 e05d 110|104 f13 183 64 -1|105 f14 184 65 -1
106 f15 185 66 -1|107 f16 186 67 106|108 f17 187 68 64|109 f18 188 69 79|110 f19 189 6a 80|111 f20 190 6b 90
112 f21 191 6c -1|113 f22 192 6d -1|114 f23 193 6e -1|115 f24 194 76 -1
224 leftctrl 29 1d 59|225 leftshift 42 2a 56|226 leftalt 56 38 58|227 leftmeta 125 e05b 55
228 rightctrl 97 e01d 62|229 rightshift 54 36 60|230 rightalt 100 e038 61|231 rightmeta 126 e05c 54
"""
LINUX_NAME: dict[int, str] = {}
LINUX_CODE: dict[int, int] = {}
PC_SCAN: dict[int, int] = {}
MAC_KEY: dict[int, int] = {}
for _item in _TABLE.replace("\n", "|").strip("|").split("|"):
    _usage, _name, _code, _scan, _mac = _item.split()
    LINUX_NAME[int(_usage)], LINUX_CODE[int(_usage)] = _name, int(_code)
    PC_SCAN[int(_usage)] = int(_scan, 16)
    if _mac != "-1":
        MAC_KEY[int(_usage)] = int(_mac)

# Consumer usage (media keys): Linux name, PC scan code or 0.
MEDIA = {
    0xCD: ("playpause", 0xE022), 0xB5: ("nextsong", 0xE019), 0xB6: ("previoussong", 0xE010), 0xB7: ("stopcd", 0xE024),
    0xE2: ("mute", 0xE020), 0xE9: ("volumeup", 0xE030), 0xEA: ("volumedown", 0xE02E),
    0x6F: ("brightnessup", 0), 0x70: ("brightnessdown", 0), 0x192: ("calc", 0xE021), 0x194: ("file", 0xE06B),
    0x18A: ("mail", 0xE06C), 0x183: ("media", 0xE06D), 0x223: ("homepage", 0xE032), 0x221: ("search", 0xE065),
    0x224: ("back", 0xE06A), 0x225: ("forward", 0xE069), 0x227: ("refresh", 0xE067),
}
_BY_LINUX = {code: usage for usage, code in LINUX_CODE.items()}
_BY_SCAN = {scan: usage for usage, scan in PC_SCAN.items()}
_BY_MAC = {code: usage for usage, code in MAC_KEY.items()}


def usage_of(scan: int, virtual: int = 0, platform: str = sys.platform) -> int | None:
    """The HID usage behind a key press reported by Qt."""
    if platform == "win32":        # Qt marks extended keys with bit 8
        return _BY_SCAN.get(0xE000 | scan & 0xFF if scan & 0x100 else scan)
    if platform == "darwin":
        return _BY_MAC.get(virtual)
    return _BY_LINUX.get(scan - 8)
