// Adds the missing tooltip to Perikit's tray icons. It touches no other icon.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const ITEM = 'org.kde.StatusNotifierItem';

export default class PerikitNames extends Extension {
    enable() {
        this._icons = new Map();
        this._tip = new St.Label({style_class: 'dash-label', visible: false});
        Main.layoutManager.addTopChrome(this._tip);
        const boxes = [Main.panel._leftBox, Main.panel._centerBox, Main.panel._rightBox];
        this._boxes = boxes.map(box => [box, box.connect('child-added', () => this._soon())]);
        this._soon();
    }

    disable() {
        for (const [box, id] of this._boxes)
            box.disconnect(id);
        for (const [icon, ids] of this._icons)
            ids.forEach(id => icon.disconnect(id));
        if (this._later)
            GLib.source_remove(this._later);
        this._tip.destroy();
        this._boxes = this._icons = this._tip = this._later = null;
    }

    // An icon knows its application a moment after it appears.
    _soon() {
        if (this._later)
            return;
        this._later = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1000, () => {
            this._later = null;
            this._scan();
            return GLib.SOURCE_REMOVE;
        });
    }

    _scan() {
        for (const icon of Object.values(Main.panel.statusArea)) {
            const item = icon?._indicator;
            if (this._icons.has(icon) || !item?.busName || `${item.id}`.toLowerCase() !== 'perikit')
                continue;
            this._icons.set(icon, [
                icon.connect('notify::hover', () => this._hover(icon, item.busName)),
                icon.connect('button-press-event', () => this._tip.hide()),
                icon.connect('destroy', () => {
                    this._icons?.delete(icon);
                    this._tip?.hide();
                }),
            ]);
        }
    }

    _hover(icon, busName) {
        if (!icon.hover) {
            this._tip.hide();
            return;
        }
        Gio.DBus.session.call(busName, '/StatusNotifierItem', 'org.freedesktop.DBus.Properties', 'Get',
            new GLib.Variant('(ss)', [ITEM, 'ToolTip']), new GLib.VariantType('(v)'),
            Gio.DBusCallFlags.NONE, 1000, null, (connection, result) => {
                let text = '';
                try {
                    text = connection.call_finish(result).recursiveUnpack()[0][2];
                } catch {
                    return;
                }
                if (this._tip && text && icon.hover)
                    this._show(icon, text);
            });
    }

    _show(icon, text) {
        this._tip.text = text;
        this._tip.show();
        const [x, y] = icon.get_transformed_position();
        const [width, height] = icon.get_transformed_size();
        const monitor = Main.layoutManager.findMonitorForActor(icon) ?? Main.layoutManager.primaryMonitor;
        const left = x + (width - this._tip.width) / 2;
        this._tip.set_position(
            Math.round(Math.max(monitor.x + 4, Math.min(left, monitor.x + monitor.width - this._tip.width - 4))),
            Math.round(y + height + 4));
        this._tip.opacity = 0;
        this._tip.ease({opacity: 255, duration: 120, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
    }
}
