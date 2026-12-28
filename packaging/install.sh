#!/bin/sh
# Perikit @VERSION@ for Linux. Run it to install or update; the program itself follows the script.
#   --system          for all users, in /opt/perikit
#   --dir FOLDER      in a folder of your choice, for this user
#   --update FOLDER   replace the copy in this folder without questions
#   --after PID       wait for this program to close first, and open Perikit afterwards
#   --no-access       do not ask for the password that lets Perikit open USB devices
set -eu
export PATH="$PATH:/usr/sbin:/sbin"
unset LD_LIBRARY_PATH

SELF=$(readlink -f "$0")
TITLE="Perikit @VERSION@"
OWN="$HOME/.local/opt/perikit"
WHERE="" SYSTEM="" UPDATE="" AFTER="" ACCESS=yes
RULE=/etc/udev/rules.d/70-perikit.rules

terminal() { [ -t 0 ] && [ -t 1 ]; }
window() { [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && command -v zenity >/dev/null 2>&1; }
say() { printf '%s\n' "$*"; }
fail() {
  say "Error: $*" >&2
  if ! terminal && window; then zenity --error --title "$TITLE" --text "$*" 2>/dev/null || true; fi
  exit 1
}
as_root() {   # the terminal asks with sudo, the desktop with its own dialog
  if [ "$(id -u)" -eq 0 ]; then "$@"
  elif terminal && command -v sudo >/dev/null 2>&1; then sudo "$@"
  elif command -v pkexec >/dev/null 2>&1; then pkexec "$@"
  else return 1; fi
}

while [ $# -gt 0 ]; do
  case $1 in
    --system) SYSTEM=yes WHERE=/opt/perikit ;;
    --dir) WHERE=${2:?a folder is missing}; shift ;;
    --update) WHERE=${2:?a folder is missing} UPDATE=yes ACCESS=; shift ;;
    --after) AFTER=${2:?a process number is missing}; shift ;;
    --no-access) ACCESS= ;;
    -h|--help) sed -n '2,7s/^# \{0,1\}//p' "$SELF"; exit 0 ;;
    *) fail "Unknown option $1" ;;
  esac
  shift
done

# ----- where to install -----
if [ -z "$WHERE" ]; then
  if terminal; then
    say "$TITLE"
    say ""
    say "Where should it be installed?"
    say "  1) Only for me          $OWN"
    say "  2) Standard folder      /opt/perikit   (all users, needs your password)"
    say "  3) Another folder"
    printf 'Choose 1, 2 or 3 [1]: '
    read -r answer
    case ${answer:-1} in
      1) WHERE=$OWN ;;
      2) WHERE=/opt/perikit SYSTEM=yes ;;
      3) printf 'Folder: '; read -r WHERE ;;
      *) fail "Please choose 1, 2 or 3." ;;
    esac
  elif window; then
    answer=$(zenity --list --radiolist --title "$TITLE" --text "Where should Perikit be installed?" --width 520 --height 280 \
      --column "" --column "Place" --column "Folder" --print-column 2 \
      TRUE "Only for me" "$OWN" FALSE "Standard folder, all users" "/opt/perikit" FALSE "Another folder" "Choose…" \
      2>/dev/null) || exit 0
    case $answer in
      Only*) WHERE=$OWN ;;
      Standard*) WHERE=/opt/perikit SYSTEM=yes ;;
      *) WHERE=$(zenity --file-selection --directory --title "Folder for Perikit" 2>/dev/null) || exit 0 ;;
    esac
  else
    WHERE=$OWN
  fi
fi
case $WHERE in
  "~"/*) WHERE=$HOME/${WHERE#"~"/} ;;
  /*) ;;
  *) WHERE=$PWD/$WHERE ;;
esac
WHERE=${WHERE%/}
[ -n "$WHERE" ] || fail "That is not a folder."
if [ -e "$WHERE" ] && [ ! -f "$WHERE/uninstall.sh" ]; then   # never replace a folder that is not ours
  if [ -n "$(ls -A "$WHERE" 2>/dev/null)" ]; then WHERE=$WHERE/perikit; fi
  if [ -e "$WHERE" ] && [ ! -f "$WHERE/uninstall.sh" ] && [ -n "$(ls -A "$WHERE" 2>/dev/null)" ]; then
    fail "$WHERE already holds other files."
  fi
fi
if [ -n "$AFTER" ]; then
  while kill -0 "$AFTER" 2>/dev/null; do sleep 0.2; done
fi

if [ -z "$AFTER" ] && [ -x "$WHERE/perikit" ]; then   # it may run in the tray
  timeout 15 "$WHERE/perikit" --quit >/dev/null 2>&1 || true
fi

# ----- unpack beside the old copy, try it, then swap -----
PARENT=$(dirname "$WHERE")
unpack() {
  mkdir -p "$PARENT"
  rm -rf "$WHERE.new" "$WHERE.old"
  mkdir "$WHERE.new"
  tail -n +@LINES@ "$SELF" | tar -xJ -C "$WHERE.new" --strip-components=1 --no-same-owner
  QT_QPA_PLATFORM=offscreen "$WHERE.new/perikit" --version >/dev/null || { rm -rf "$WHERE.new"; return 1; }
  if [ -e "$WHERE" ]; then mv "$WHERE" "$WHERE.old"; fi
  mv "$WHERE.new" "$WHERE"
  rm -rf "$WHERE.old"
}
near=$PARENT
while [ ! -d "$near" ]; do near=$(dirname "$near"); done
if [ -w "$near" ] && { [ ! -e "$WHERE" ] || [ -w "$WHERE" ]; }; then
  say "Installing in $WHERE"
  unpack || fail "The new version did not start here, so nothing was changed."
elif [ "$(id -u)" -ne 0 ]; then
  say "Installing in $WHERE. This needs your password."
  as_root /bin/sh "$SELF" ${UPDATE:+--update "$WHERE"} ${SYSTEM:+--system} --dir "$WHERE" --no-access ||
    fail "Nothing was installed."
  if [ -z "$SYSTEM" ] && [ -z "$UPDATE" ]; then say "Note: this folder belongs to the administrator."; fi
else
  fail "Cannot write to $WHERE."
fi

# ----- menu entry and command -----
if [ -z "$UPDATE" ] && { [ -z "$SYSTEM" ] || [ "$(id -u)" -eq 0 ]; }; then
  if [ -n "$SYSTEM" ]; then BIN=/usr/local/bin APPS=/usr/share/applications
  else BIN=$HOME/.local/bin APPS=${XDG_DATA_HOME:-$HOME/.local/share}/applications; fi
  mkdir -p "$BIN" "$APPS"
  ln -sf "$WHERE/perikit" "$BIN/perikit"
  cat > "$APPS/perikit.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Perikit
Comment=Set up keyboards and mice
Exec="$WHERE/perikit"
Icon=$WHERE/perikit.svg
Terminal=false
Categories=Settings;HardwareSettings;
Keywords=keyboard;mouse;macro;remap;RGB;DPI;
StartupWMClass=perikit
EOF
fi

# ----- the version that was called AK680 controller -----
OLD="$HOME/.local/opt/ak680-controller"
if [ "$(id -u)" -ne 0 ] && [ -z "$UPDATE" ] && [ -f "$OLD/studio_app.py" ]; then
  rm -rf "$OLD"
  rm -f "$HOME/.local/bin/ak680-controller" "${XDG_DATA_HOME:-$HOME/.local/share}/applications/ak680-controller.desktop"
  say "Removed the earlier version. Your saved profiles and settings are kept."
fi

# ----- permission to open USB devices -----
if [ -n "$ACCESS" ] && ! cmp -s "$WHERE/_internal/perikit/devices.rules" "$RULE"; then
  say "Perikit needs your password once, to be allowed to open keyboards and mice."
  as_root /bin/sh -c 'install -m 644 "$1" "$2" && rm -f /etc/udev/rules.d/70-ak680-controller.rules &&
    udevadm control --reload && udevadm trigger --subsystem-match=hidraw --subsystem-match=leds --settle' sh \
    "$WHERE/_internal/perikit/devices.rules" "$RULE" ||
    say "Skipped. Perikit can ask for this later, with “Allow access”."
fi

if [ "$(id -u)" -eq 0 ] && [ -z "$SYSTEM$AFTER" ]; then exit 0; fi
if [ -n "$AFTER" ]; then
  if [ "$(id -u)" -ne 0 ]; then "$WHERE/perikit" >/dev/null 2>&1 & fi
elif terminal; then
  say "Done. Open Perikit from the app menu, or run: $WHERE/perikit"
elif window && [ "$(id -u)" -ne 0 ]; then
  if zenity --question --title "$TITLE" --text "Perikit is installed." --ok-label "Open Perikit" --cancel-label "Close" 2>/dev/null; then
    "$WHERE/perikit" >/dev/null 2>&1 &
  fi
fi
exit 0
