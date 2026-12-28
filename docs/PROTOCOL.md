# AK680 MAX HE protocol notes

Board ID 2255, USB `3151:502D`, checked on firmware 3.06.

The facts here come from reading this keyboard, from the vendor's web driver, and from
the protocol notes of the [Sharkfin](https://github.com/dniminenn/sharkfin) project.

## Transport

Interface 2 takes 64-byte HID feature reports. Interface 1 sends live key travel.
Byte 0 is the command. Byte 7 is `0xFF - sum(bytes 0-6)`. The lighting command instead
puts `0xFF - sum(bytes 0-7)` in byte 8. Data starts at byte 8. The app leaves 12 ms
between commands.

| Set | Get | Purpose | Header after the command byte |
| --- | --- | --- | --- |
| | `8F` | Board ID and firmware | |
| `03` | `83` | Polling rate | 0, rate code (0 = 8K, 1 = 4K … 6 = 125) |
| `04` | `84` | Active profile, 0-3 | profile |
| `07` | `87` | Lighting | mode, speed (0 = fast), brightness, option and flag, R, G, B |
| `09` | `89` | Options | system, Fn profile, touch filter, Rapid Trigger stability |
| `0A` | `8A` | Keys | set: profile, slot, 0, 0, commit, sub-layer. get: profile, `FF`, page, sub-layer |
| `0B` | `8B` | Macros | slot, page, length, last page |
| `0C` | `8C` | Per-key colours | picture, `FF`, page, length, last page |
| `10` | `90` | Fn layer | set: system, profile, slot. get: system, profile, `FF`, page |
| `65` | `E5` | Switch settings | set: column, 0, slot, commit. get: column, 1, page |
| `1B` | | Live travel | 1 = on, 0 = off |

A key slot is `column * 6 + row`. There are 128 slots; a key assignment is four bytes.

## Switch columns

Distances are in 0.01 mm.

| Column | Meaning | Factory |
| --- | --- | --- |
| 0 | Actuation point | 200 |
| 1 | Release point | 280 |
| 2, 3 | Rapid Trigger press and release | 50 |
| 4 | DKS first point | 50 |
| 5 | Mod-Tap time, 10 ms steps | 0 |
| 6 | Bottom dead zone | 30 |
| 7 | Behaviour: 0 normal, 2 DKS, 3 Mod-Tap, 4 toggle, 5 repeating toggle, 7 Snap Tap. Bit 7 = Rapid Trigger | 0 |
| 8 | DKS actions, four bytes | |
| 9 | Snap Tap partner slot, 255 = none | 255 |

## Macros

A macro is a 16-bit repeat count followed by events: key code, then a byte whose bit 7
means press and whose low 7 bits are the wait in ms. If those bits are 0, a 16-bit wait follows.

Two firmware quirks matter:

- Slots are written 256 bytes apart, but reading slot N starts at N × 512. The app
  therefore reads everything through slot 0 with a running page number.
- Writes to slots 8 and above land in the wrong place, and many quick macro writes
  made the firmware hang until it was unplugged. The app uses slots 0-7 only and waits
  1.5 s after each macro.

## Left out on purpose

Firmware updates, calibration and the firmware's own factory reset (`01`) cannot be
undone or backed up from here, so the app does not send them.

## Pictures and Fn sets

Five per-key pictures (0–4) are stored for the whole keyboard. Lighting mode 13 shows the one named
in the option nibble. `8C` returns six pages of 64 bytes holding 126 RGB triples.

Options byte 2 chooses one of two Fn sets. This firmware ignores 2 and 3.

## Other keyboards of the family

The same USB ids stand for many models, so the model comes from the board number that Identify
returns. `perikit/models.json` lists the known boards, gen2 and yc500; `perikit/models.py` names its
fields. The numbers come from the device tables in [sharkfin](https://github.com/dniminenn/sharkfin).

- The control interface is the one whose report descriptor starts with vendor page `FFFF`, usage 2.
- Older boards (yc500) repeat their previous reply to an unknown command. The app sends `84` and
  `83` and goes on only when both repeat their own command.
- Travel is stored in 1/200 mm from firmware 5.00, 1/100 mm from 3.00 and 1/10 mm before that.
- On “swapped” boards the light flag is 7 for rainbow and 8 for the fixed colour.

### Drawings

`perikit/shapes.json.xz` holds the drawings of 1270 boards, made with `packaging/shape_table.py` from sharkfin. Many do not
name the matrix slot of a key, so the app finds it in the key table of the board: by what the key does, or, if that was
changed, by the slots of its neighbours. A board without a drawing gets the one with nearly the same keys. Boards report
the two extra keys of the tall-Enter version even when they do not have them, so the user chooses that version.

## Light from the computer

- Light mode 21 waits for `0E r g b`, with the checksum in byte 7. The keyboard shows the colour at once.
- Modes 20 and 22 wait for `0D` with 16 bars: one byte each (0 to 6) from byte 8 on the cable, checksum in byte 7. Over
  the receiver two bars share a byte from byte 1, only 0 to 5 is allowed, and there is no checksum.
- Nothing of this is stored. Setting the mode itself (`07`) is, so the app does it once and puts the old light back.
- Tried on the AK680 MAX HE, firmware 3.06, on the cable, at 30 reports a second.

## Laptop light

- **ASUS TUF, Linux**: `/sys/class/leds/asus::kbd_backlight/kbd_rgb_mode` takes `store mode r g b speed`. Live light
  uses `store` 0, so the laptop's memory is not worn.
- **ASUS TUF, Windows**: the same through `\\.\ATKACPI`, device `00100056` or `0010005A`; first byte `B3` now, `B4` to stay.
- **ASUS ROG**: feature report `5D`. `B3` sets an effect, `B5` and `B4` keep it, `BC 01 01` shows a colour for now.

## Mice

AJAZZ mice on the YJX platform use USB `A8A4`/`A8A7` on the cable and `A8A5`/`A8A9` on the receiver.
Interface 2 has a vendor collection (page `FF01`, usage `10`) with 64-byte reports number `F0`, both ways.
Byte 1 is the command, byte 2 is 1, and an answer repeats the command. The interface also carries key
presses and unasked reports, so answers are matched by command. The layout is the one of the official
page at `ajazz.yjx2012.com`.

| Read | Write | |
| --- | --- | --- |
| `52` (byte 4 = `1A`) | | Firmware name from byte 9, such as `20260317180000-AJ39-S203` = AJ039 V2 |
| `30` | | Byte 8 battery percent, byte 9 charging |
| `0E` (byte 4 = `2E`) | `0F 01 0A 2F` | Settings, below |
| `08` (byte 4 = `28`) | `09 01 22 28` | Four bytes per button from byte 8 |

| Settings byte | |
| --- | --- |
| 9 | Light effect |
| 10 | Rate: 1–4 = 125, 250, 500, 1000 Hz |
| 11, 12 | Number of DPI levels (the AJ039 V2 always keeps 6), active level from 1 |
| 13–24 | Six DPI values, 16 bit, low byte first |
| 48 | Wheel reversed |
| 49, 50, 51 | Lift-off, sensor flags, debounce: carried unchanged |
| 52 | Sleep in minutes, 0 = never |
| 53, 54 | High speed flag; wake by moving in the high half, light while moving in the low half |

A write replaces the whole block. All zeros in a reply means a wireless mouse is asleep.

Over Bluetooth the AJ039 V2 calls itself `AJAZZ BT-2` and offers no battery service, so its level is only known on
the cable or the receiver.

The wheel up and down entries follow the last button of the AJ039 V2; a write carries them unchanged.

Button types: `20` mouse (bit mask, 0 = disabled), `10` keyboard (modifier bits, usage), `30` media
(usage, low byte first), `21` special (`55` next DPI level, `38 01`/`38 FF` wheel), `F0` DPI up `01 01`
and down `01 02`, `70` macro.

## Which device is it?

`perikit/devices.json.xz` lists USB numbers with their kind and name. `packaging/device_table.py` makes it and names its
sources. A number that several models share has a list of names instead, and the user chooses.

Some receivers have the same number and name whether a mouse or a keyboard is behind them, for example A4Tech `09da:0025`.
They are told apart by what they send. Linux counts the USB transfers of each device in `/sys/bus/usb/devices/*/urbnum`:

- A mouse that moves sends 25 or more reports in 0.3 seconds. Twice is enough.
- A keyboard sends a report for each press and release. Six that arrive together with key events of the window are enough,
  if no known keyboard sent anything at that moment.
- At rest, receivers send one report now and then. It counts for neither.

Windows names the sender of each key and movement (raw input), so there the kind of the reports is enough.

Until then, or if it is wrong, the user chooses on the card. These receivers have no serial number, so the choice is kept by
number and USB port. What the user chose is not overruled as long as the receiver stays connected.

## Receivers that tell only a battery level

Both questions change nothing. They come from [BatteryHub](https://github.com/krisgfx9/Wireless-Device-Battery-Monitor).

| Family | Interface | Question | Answer |
| --- | --- | --- | --- |
| CompX | usage page `ff02`, usage `02` | 17 bytes: `08 03` (connected?), `08 04` (level). The last byte is `55` minus the sum of the others | `08 03`: byte 6 is not 0 if connected. `08 04`: byte 6 percent, byte 7 charging |
| Small office receivers | usage page `ffb5`, usage `01` | 8 bytes: `b5 05` | `b5 05 94 04`: byte 6 percent. `b5 67`: byte 7 percent |
