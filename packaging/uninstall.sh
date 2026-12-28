#!/bin/sh
# Removes Perikit from this folder. Your saved profiles stay in ~/.local/share/perikit.
set -eu
HERE=$(dirname "$(readlink -f "$0")")
[ -x "$HERE/perikit" ] || { echo "This is not a Perikit folder." >&2; exit 1; }
timeout 15 "$HERE/perikit" --quit >/dev/null 2>&1 || true
rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/perikit.desktop"
rm -rf "${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/perikit@hasiiib.github.io"
if [ ! -w "$(dirname "$HERE")" ]; then exec sudo /bin/sh "$0"; fi      # as root, $HOME is no longer the user's
for link in /usr/local/bin/perikit "$HOME/.local/bin/perikit"; do
  if [ "$(readlink "$link" 2>/dev/null)" = "$HERE/perikit" ]; then rm -f "$link" 2>/dev/null || true; fi
done
for entry in /usr/share/applications/perikit.desktop "${XDG_DATA_HOME:-$HOME/.local/share}/applications/perikit.desktop"; do
  if grep -qsF "Exec=\"$HERE/perikit\"" "$entry"; then rm -f "$entry" 2>/dev/null || true; fi
done
cd /
rm -rf "$HERE"
echo "Perikit was removed. Your saved profiles are still in ~/.local/share/perikit."
for file in /etc/udev/rules.d/70-perikit.rules /etc/udev/rules.d/71-perikit-devices.rules /etc/udev/hwdb.d/90-perikit.hwdb; do
  if [ -e "$file" ]; then echo "To undo this system file as well: sudo rm $file"; fi
done
