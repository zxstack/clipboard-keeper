from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Keybinder", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
from gi.repository import AyatanaAppIndicator3 as AppIndicator
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Keybinder

from clipboard_keeper.storage import Store, load_settings, save_settings
from clipboard_keeper.ui import HistoryWindow, SettingsDialog

ROOT = Path(__file__).resolve().parent.parent
ICON_SVG = ROOT / "data" / "icon.svg"
ICON_PNG = ROOT / "data" / "icon.png"
AUTOSTART_PATH = Path.home() / ".config/autostart/clipboard-keeper.desktop"
SENSITIVE_TITLES = (
    "password",
    "passwd",
    "sudo",
    "authentication",
    "كلمة السر",
    "كلمة المرور",
    "رمز",
    "pin",
)


class ClipboardKeeper(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id="dev.radi.clipboardkeeper",
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )
        self.store = Store()
        self.settings = load_settings()
        self.suppress = 0
        self.last_window = None
        self.clip = None
        self.win = None
        self.indicator = None
        self.pause_item = None
        self._hotkey = None
        self._pixbuf_cache: dict[int, GdkPixbuf.Pixbuf] = {}
        self._last_sig = None
        self._start_hidden = "--hidden" in sys.argv

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.hold()

    def do_activate(self):
        if self.win is None:
            self._start()
            if not self._start_hidden:
                self._remember_window()
                GLib.idle_add(self.win.show_popup)
        else:
            self._remember_window()
            self.win.toggle()

    def _start(self) -> None:
        self.clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        self.clip.connect("owner-change", self._on_clipboard)
        self.win = HistoryWindow(
            application=self,
            on_paste=self.paste_item,
            on_copy=self.copy_item,
            on_pin=self.store.toggle_pin,
            on_delete=self._delete_item,
            on_clear=self.store.clear_unpinned,
            on_settings=self.open_settings,
            get_items=self.store.list_items,
            get_image=self._pixbuf_for,
        )
        icon_file = ICON_PNG if ICON_PNG.exists() else ICON_SVG
        if icon_file.exists():
            self.win.set_icon_from_file(str(icon_file))
        Keybinder.init()
        self._bind_hotkey()
        self._build_tray()
        self._sync_autostart()
        GLib.timeout_add(1200, self._poll_clipboard)
        self._capture_current()

    def _delete_item(self, item_id: int) -> None:
        self._pixbuf_cache.pop(item_id, None)
        self.store.delete(item_id)

    def _build_tray(self) -> None:
        icon_name = "icon" if ICON_PNG.exists() else "edit-paste"
        self.indicator = AppIndicator.Indicator.new(
            "clipboard-keeper",
            icon_name,
            AppIndicator.IndicatorCategory.APPLICATION_STATUS,
        )
        if ICON_PNG.exists():
            self.indicator.set_icon_theme_path(str(ROOT / "data"))
            self.indicator.set_icon("icon")
        self.indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
        self.indicator.set_title("حافظة النصوص")

        menu = Gtk.Menu()
        show = Gtk.MenuItem(label="إظهار الحافظة")
        show.connect("activate", lambda *_: self._show_from_tray())
        self.pause_item = Gtk.CheckMenuItem(label="إيقاف التسجيل")
        self.pause_item.set_active(bool(self.settings.get("paused")))
        self.pause_item.connect("toggled", self._on_pause_toggle)
        settings = Gtk.MenuItem(label="الإعدادات")
        settings.connect("activate", lambda *_: self.open_settings())
        clear = Gtk.MenuItem(label="مسح غير المثبت")
        clear.connect("activate", lambda *_: (self.store.clear_unpinned(), self._refresh_if_visible()))
        quit_item = Gtk.MenuItem(label="خروج")
        quit_item.connect("activate", lambda *_: self.quit())
        for w in (show, self.pause_item, settings, clear, Gtk.SeparatorMenuItem(), quit_item):
            menu.append(w)
        menu.show_all()
        self.indicator.set_menu(menu)

    def _on_pause_toggle(self, item):
        self.settings["paused"] = item.get_active()
        save_settings(self.settings)

    def _show_from_tray(self):
        self._remember_window()
        self.win.show_popup()

    def _bind_hotkey(self) -> None:
        if self._hotkey:
            try:
                Keybinder.unbind(self._hotkey)
            except Exception:
                pass
            self._hotkey = None
        preferred = self.settings.get("hotkey") or "<Ctrl><Alt>space"
        candidates = [preferred]
        for extra in (
            "<Ctrl><Alt>space",
            "<Control><Alt>space",
            "<Ctrl><Shift>space",
            "<Super>period",
            "<Alt>grave",
        ):
            if extra not in candidates:
                candidates.append(extra)
        for key in candidates:
            if Keybinder.bind(key, self._on_hotkey, None):
                self._hotkey = key
                if key != preferred:
                    self.settings["hotkey"] = key
                    save_settings(self.settings)
                if self.win is not None:
                    self.win.set_hotkey_hint(key)
                return
        print("تعذر ربط أي اختصار لوحة مفاتيح", file=sys.stderr)

    def _on_hotkey(self, _key, _data):
        self._remember_window()
        GLib.idle_add(self.win.toggle)
        return True

    def _remember_window(self) -> None:
        try:
            self.last_window = subprocess.check_output(
                ["xdotool", "getactivewindow"], text=True
            ).strip()
        except Exception:
            self.last_window = None

    def _active_title(self) -> str:
        try:
            wid = subprocess.check_output(
                ["xdotool", "getactivewindow"], text=True
            ).strip()
            return subprocess.check_output(
                ["xdotool", "getwindowname", wid], text=True
            ).strip()
        except Exception:
            return ""

    def _looks_sensitive(self) -> bool:
        title = self._active_title().lower()
        return any(s in title for s in SENSITIVE_TITLES)

    def _poll_clipboard(self):
        # Catch copies that don't emit owner-change on some apps.
        self._capture_current()
        return True

    def _on_clipboard(self, *_args):
        GLib.timeout_add(40, self._capture_current)
        return True

    def _capture_current(self):
        if self.suppress or self.settings.get("paused"):
            return False
        if self.win is not None and self.win.get_visible() and self.win.is_active():
            return False
        if self._looks_sensitive():
            return False
        targets = self.clip.wait_for_targets()
        names = set()
        if targets:
            for t in targets:
                try:
                    names.add(t.name())
                except Exception:
                    pass
        has_text = bool(names & {"UTF8_STRING", "text/plain", "TEXT", "STRING"})
        has_image = bool(
            names
            & {
                "image/png",
                "image/jpeg",
                "image/bmp",
                "PIXMAP",
                "image/x-bmp",
            }
        )
        if has_image and not has_text:
            pixbuf = self.clip.wait_for_image()
            if pixbuf:
                self._save_image(pixbuf)
            return False
        text = self.clip.wait_for_text()
        if text:
            if self.settings.get("ignore_whitespace") and not text.strip():
                return False
            limit = int(self.settings.get("max_text_chars", 200_000))
            if len(text) > limit:
                text = text[:limit]
            sig = ("t", hashlib.sha1(text.encode("utf-8", "ignore")).hexdigest())
            if sig == self._last_sig:
                return False
            self._last_sig = sig
            self.store.add_text(text, int(self.settings["max_items"]))
            self._refresh_if_visible()
            return False
        if has_image:
            pixbuf = self.clip.wait_for_image()
            if pixbuf:
                self._save_image(pixbuf)
        return False

    def _save_image(self, pixbuf: GdkPixbuf.Pixbuf) -> None:
        try:
            ok, data = pixbuf.save_to_bufferv("png", [], [])
            if not ok or not data:
                return
            blob = bytes(data)
            sig = ("i", hashlib.sha1(blob).hexdigest())
            if sig == self._last_sig:
                return
            self._last_sig = sig
            item_id = self.store.add_image(
                blob,
                pixbuf.get_width(),
                pixbuf.get_height(),
                int(self.settings["max_items"]),
            )
            if item_id:
                self._pixbuf_cache[item_id] = pixbuf
            self._refresh_if_visible()
        except Exception as exc:
            print("image save failed:", exc, file=sys.stderr)

    def _pixbuf_for(self, item_id: int):
        if item_id in self._pixbuf_cache:
            return self._pixbuf_cache[item_id]
        row = self.store.get(item_id)
        if not row or row["kind"] != "image" or not row["image"]:
            return None
        loader = GdkPixbuf.PixbufLoader.new_with_type("png")
        try:
            loader.write(row["image"])
            loader.close()
            pix = loader.get_pixbuf()
            if pix:
                self._pixbuf_cache[item_id] = pix
            return pix
        except Exception:
            try:
                loader.close()
            except Exception:
                pass
            return None

    def _refresh_if_visible(self) -> None:
        if self.win is not None and self.win.get_visible():
            self.win.refresh()

    def copy_item(self, item_id: int, store_touch: bool = True) -> bool:
        item = self.store.get(item_id)
        if item is None:
            return False
        self.suppress += 1
        try:
            if item["kind"] == "image":
                pix = self._pixbuf_for(item_id)
                if pix is None:
                    return False
                self.clip.set_image(pix)
            else:
                text = item["text"] or ""
                self.clip.set_text(text, -1)
            self.clip.store()
            if item["kind"] == "text":
                payload = (item["text"] or "").encode("utf-8", "ignore")
                self._last_sig = ("t", hashlib.sha1(payload).hexdigest())
            elif item["image"]:
                self._last_sig = ("i", hashlib.sha1(bytes(item["image"])).hexdigest())
            if store_touch:
                self.store.touch(item_id)
        finally:
            GLib.timeout_add(250, self._release_suppress)
        return True

    def _release_suppress(self):
        self.suppress = max(0, self.suppress - 1)
        return False

    def paste_item(self, item_id: int) -> None:
        if not self.copy_item(item_id):
            return
        self.win.hide_popup()
        delay = int(self.settings.get("paste_delay_ms", 70))
        GLib.timeout_add(delay, self._do_paste)

    def _do_paste(self):
        try:
            if self.last_window:
                subprocess.run(
                    ["xdotool", "windowactivate", "--sync", self.last_window],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            subprocess.run(
                ["xdotool", "key", "--clearmodifiers", "ctrl+v"],
                check=False,
            )
        except Exception as exc:
            print("paste failed:", exc, file=sys.stderr)
        return False

    def open_settings(self) -> None:
        dialog = SettingsDialog(self.win, self.settings)
        if dialog.run() == Gtk.ResponseType.OK:
            values = dialog.values()
            self.settings.update(values)
            save_settings(self.settings)
            self._bind_hotkey()
            if self.win is not None:
                self.win.set_hotkey_hint(self.settings.get("hotkey", ""))
            self._sync_autostart()
        dialog.destroy()

    def _sync_autostart(self) -> None:
        AUTOSTART_PATH.parent.mkdir(parents=True, exist_ok=True)
        run = ROOT / "run.py"
        if self.settings.get("autostart"):
            AUTOSTART_PATH.write_text(
                _desktop_entry(run, hidden=True), encoding="utf-8"
            )
            AUTOSTART_PATH.chmod(0o644)
        elif AUTOSTART_PATH.exists():
            AUTOSTART_PATH.unlink()


def _desktop_entry(run: Path, hidden: bool) -> str:
    exec_line = f"{sys.executable} {run} --hidden" if hidden else f"{sys.executable} {run}"
    icon = ICON_PNG if ICON_PNG.exists() else ICON_SVG if ICON_SVG.exists() else "edit-paste"
    return f"""[Desktop Entry]
Type=Application
Name=Clipboard Keeper
Name[ar]=حافظة النصوص
Comment=Clipboard history with instant paste
Comment[ar]=سجل الحافظة مع لصق فوري
Exec={exec_line}
Icon={icon}
Terminal=false
Categories=Utility;
StartupNotify=false
X-GNOME-Autostart-enabled=true
"""


def main() -> None:
    os.chdir(ROOT)
    Gtk.Widget.set_default_direction(Gtk.TextDirection.RTL)
    argv = [a for a in sys.argv if a != "--hidden"]
    app = ClipboardKeeper()
    sys.exit(app.run(argv))
