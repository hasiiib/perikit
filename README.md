<div align="center">

<img src="perikit/ui/icons/app.svg" width="88" alt="">

# Perikit

**Set up your keyboard, mouse and laptop in one small app.**<br>
Many brands. Cable or wireless. Linux, Windows and macOS.

[**Download**](https://github.com/hasiiib/perikit/releases/latest) ·
[What works](#supported-devices) ·
[Ask for a model](#your-model-is-missing)

<img src="docs/images/home.png" width="760" alt="The home screen lists every keyboard, mouse and touchpad with its battery level">

</div>

## What it does

- **Finds your devices by itself** and shows only what each one can do: keys, lighting, macros, switches, DPI, polling
  rate, sleep time and more.
- **Draws your keyboard as it is**: 60 %, 65 %, 75 %, TKL, 96 %, full size or laptop, with the short or the tall Enter.
- **Live light.** Your keyboard and the light of your laptop follow the screen, the music, the temperature or the time
  of day, or play one of 14 animated effects.
- **Battery always in sight**, in the tray and in a desktop widget that you can make your own.
- **Works for laptops too**: keys, key repeat, light and touchpad.
- **Keeps your settings.** Most keyboards and mice store them inside, so they also work on other computers.
- **No account and no tracking.** The app goes online only to look for a new version, and you can turn that off.

| | |
| :---: | :---: |
| <img src="docs/images/keyboard.png" alt="Changing keys"><br>Give any key a new job | <img src="docs/images/live.png" alt="Live light effects"><br>Light that follows the screen, the music and more |
| <img src="docs/images/mouse.png" alt="Mouse settings"><br>DPI levels, buttons, sleep time | <img src="docs/images/lighting.png" alt="Lighting effects"><br>The effects of the keyboard, a colour for each key |
| <img src="docs/images/laptop.png" alt="The keys of a laptop"><br>The keys of your laptop | <img src="docs/images/model.png" alt="Searching a model"><br>Search your model and see its layout |

<div align="center">
<img src="docs/images/battery.png" width="760" alt="Battery levels in the tray, and the widget in different layouts and colours"><br>
Battery in the tray, and a widget in the look you like
</div>

## Install

Get the file for your computer. The installer asks where to put the app: the standard folder or one you choose.

| | File | How to start it |
| --- | --- | --- |
| **Linux** | [Perikit-Linux.run](https://github.com/hasiiib/perikit/releases/latest/download/Perikit-Linux.run) | Open a terminal in the download folder and type `sh Perikit-Linux.run` |
| **Windows** 10, 11 | [Perikit-Windows.exe](https://github.com/hasiiib/perikit/releases/latest/download/Perikit-Windows.exe) | Double-click it |
| **macOS**, Apple chip | [Perikit-macOS.dmg](https://github.com/hasiiib/perikit/releases/latest/download/Perikit-macOS.dmg) | Open it and drag Perikit to Applications, or to another folder |

- **Linux** needs a 64-bit Intel or AMD system from 2022 or later, such as Ubuntu 22.04. The installer asks for your
  password once, so that Perikit may open your devices.
- **Windows** may say “Windows protected your PC”, because the app has no paid certificate. Choose **More info**, then
  **Run anyway**.
- **macOS** may refuse the first start for the same reason. Open **System Settings → Privacy & Security** and choose
  **Open Anyway**.

## Supported devices

| Device | What you can change |
| --- | --- |
| **Magnetic and mechanical keyboards on the ROYUAN platform**, 1329 models: AJAZZ, Akko, MonsGeek, Epomaker, Attack Shark, Yunzii, Keydous, Gamakay, Hator, Skyloong, Womier, Feker and more | Keys, lighting, macros, polling rate, profiles. On magnetic models also actuation point, Rapid Trigger, DKS, Mod-Tap and Snap Tap |
| **VIA keyboards**, 2064 models: Keychron, GMMK, Drop, MelGeek, DOIO, Idobao, KPrepublic, YMDK, Mode and more. **Every Vial keyboard** | Keys on all layers, macros, lighting |
| **AJAZZ AK820 and AK820 Pro** | Keys, lighting, key response, locks. On the Pro also macros, sleep time and the clock |
| **AJAZZ mice**: AJ039 V2, AJ039 V3, AJ139 AI SE, AJ159 V2 SE, T1 | DPI levels, buttons, light, polling rate, wheel, sleep time |
| **Logitech** mice and keyboards with HID++ 2.0, which is most models since about 2012 | DPI, polling rate, wheel, F-keys |
| **Razer** mice and keyboards | DPI, polling rate, lighting, sleep time |
| **Wireless mice of many brands**: VGN, VXE, ATK, Attack Shark, Dareu, Pulsar, Hator, Endorfy, and office mice of A4Tech, Fantech, Ugreen and others | Their battery level, if their receiver tells it, and everything in the next row |
| **Every other keyboard, mouse and touchpad**, also those built into a laptop | Keys, key repeat, pointer speed, scrolling and touchpad, through your operating system |

**Names of models.** Perikit knows about 3000 USB numbers of keyboards, mice and receivers, and the names of 4700 keyboards
and 1490 mice to choose from, also those sold under the brands of single countries.

What you see depends on the model: a setting that your device does not have is not shown. The battery level appears for wireless devices that report it.

**Cable or wireless?** A cable always works best. The 2.4 GHz receiver works for AJAZZ mice, the AK820 Pro, Logitech,
Razer and ROYUAN keyboards that allow it. Over Bluetooth, Logitech devices keep their own settings; other devices get
the settings of the operating system.

> [!NOTE]
> **How well is it tested?** The AJAZZ AK680 MAX HE, the AJAZZ AJ039 V2 on its cable and an ASUS TUF laptop, all on
> Linux, were tested for real. Everything else follows the known protocol of its platform but has not been tried on the
> device itself. Please [write](#your-model-is-missing) if something does not work.

## Live light

Open a keyboard, choose **Lighting**, then **Live from this computer**.

| | |
| --- | --- |
| **Follows your computer** | Screen colours, sound pulse, sound colours, colour on the beat, sound bars, temperature, processor load, battery level, time of day |
| **Animated** | Steady, breathing, two colours, rainbow, aurora, ocean, sunset, fire, candle, heartbeat, police, thunderstorm, neon city, disco |

Set colours, speed, sensitivity and strength, let the light go off when nobody is here, or give the laptop and the
keyboard the same light. The effect plays while Perikit runs, also in the tray. Your own light comes back afterwards.

| Works with | Linux | Windows | macOS |
| --- | :---: | :---: | :---: |
| ROYUAN keyboards with the newer command set, such as the AK680 MAX HE | ✓ | ✓ | ✓ |
| ASUS TUF and ROG laptops | ✓ | ✓ | – |
| Other laptops whose keyboard light Linux can control, also with one colour | ✓ | – | – |
| Sound effects | ✓ | ✓ | – |
| Temperature | ✓ | ASUS | – |

The picture of the screen and the sound are turned into a colour at once. Nothing is recorded or sent anywhere. Most
Linux desktops ask which screen may be seen; this needs the GStreamer tools (`gstreamer1.0-tools` on Ubuntu).

## Battery in the tray and on the desktop

Click **⚙** on the home screen to set these up:

- **Tray**: one icon for each wireless device or only the lowest one, as a percentage or a battery picture. Hold the
  mouse over an icon to see the name of the device. On GNOME, turn on **Show the device name when the mouse is over an
  icon** and log in again once.
- **Widget**: a card with all battery levels, as a list, one row or rings. Choose its size, colours, corners and what it
  shows, put it in a corner of the screen or drag it anywhere, and lock it there.
- **Messages** when a battery is low or full, at the level you choose.
- **Start with the computer**, in the tray. Closing the window keeps Perikit there; **Quit** in the tray menu ends it.
- **Names**: give each device your own name, and choose which ones appear in the tray and the widget.

A device must report its battery level for this. Some, such as AJAZZ mice, do so with their receiver or cable but not
over Bluetooth.

## Good to know

- **No model name, or the wrong layout?** Perikit finds both by itself where the device tells its model. Otherwise click
  **Choose model…** or **⋯** next to it, search more than 6000 models and check the picture. Not in the list? Type the
  name and choose the size.
- **A receiver that does not say what it is?** Some makers use the same receiver for keyboards and mice. Perikit then shows
  it at the top and asks: **Keyboard**, **Mouse** or **Both**. With several receivers, each one has its own buttons.
  The answer is kept for this USB port, and you can change it on the card at any time. If you only use the device while
  Perikit is open, it mostly finds the answer itself (on Linux and Windows).
- **Profiles and backups.** Perikit saves a copy of a ROYUAN keyboard's settings when it first sees it, and again before
  every import and reset. You can export a profile and load it later.
- **Test page.** Press every key to find one that is dead or that fires twice. It is the **Test** tab
  of every keyboard and mouse.
- **All mice on this computer**, **All keyboards on this computer**: settings under these headings, such as pointer speed
  and key repeat, belong to the computer and not to one device. On Linux they need the GNOME desktop.
- **Keys of a laptop** or another device without its own memory are changed on this computer only. Linux asks for your
  password for this.
- **Not included**: firmware updates and switch calibration. Use the app of the maker for these.

## Updates

Perikit tells you when a new version is out. Click **Update** and it replaces itself; your settings stay.
To turn this off, click **ⓘ** at the top right and clear **Look for new versions automatically**.

## Your model is missing?

Click **Ask for a model** on the home screen. It prepares a mail with the details of your device, which you can read
before you send it. You can also write to [hasiibur.rahmaan@gmail.com](mailto:hasiibur.rahmaan@gmail.com).

## If something goes wrong

| Problem | Try this |
| --- | --- |
| There is no tray icon (GNOME) | Install the extension [AppIndicator Support](https://extensions.gnome.org/extension/615/appindicator-support/). Ubuntu already has it |
| A device asks for permission (Linux) | Click **Allow access** and type your password. Then unplug the device and plug it in again |
| macOS shows the device but it does not open | Allow Perikit in **System Settings → Privacy & Security → Input Monitoring** |
| A wireless mouse does not answer | Move it. It was asleep |
| The keyboard stops answering | Unplug it, wait five seconds and plug it in again |
| The live light does not follow the screen | Choose **Try again** and allow the screen in the question of your desktop. On macOS allow **Screen Recording** in the privacy settings |
| Settings jump back or are not saved | Close the app of the maker. Two apps cannot set up a device at the same time |

## Remove Perikit

- **Linux**: run `sh ~/.local/opt/perikit/uninstall.sh`. If you chose another folder, the file is in that folder.
- **Windows**: **Settings → Apps → Perikit → Uninstall**.
- **macOS**: turn off **Start with the computer** if you use it, then move Perikit to the Trash.

## License and thanks

Perikit is free software under the [GNU General Public License 3.0](LICENSE). It is not made or approved by any of the
brands named here; their names belong to their owners.

It builds on what these projects found out and shared:
[Sharkfin](https://github.com/dniminenn/sharkfin), [VIA](https://github.com/the-via/keyboards),
[QMK](https://github.com/qmk/qmk_firmware), [Vial](https://github.com/vial-kb), [Solaar](https://github.com/pwr-Solaar/Solaar),
[OpenRazer](https://github.com/openrazer/openrazer), [G-Helper](https://github.com/seerge/g-helper),
[monsgeek-akko-linux](https://github.com/echtzeit-solutions/monsgeek-akko-linux), ak820-rs and Keymotion.

The list of devices comes from [OpenRGB](https://gitlab.com/CalcProgrammer1/OpenRGB), OpenRazer,
[libratbag](https://github.com/libratbag/libratbag), [rivalcfg](https://github.com/flozz/rivalcfg),
[sinowealth-kb-tool](https://github.com/carlossless/sinowealth-kb-tool),
[BatteryHub](https://github.com/krisgfx9/Wireless-Device-Battery-Monitor), [OpenKey](https://github.com/BakulBd/OpenKey),
[MouseDock](https://github.com/late-autumn-gif/mousedock), [usb.ids](http://www.linux-usb.org/usb-ids.html), systemd and
[linux-hardware.org](https://linux-hardware.org) (CC BY 4.0).
