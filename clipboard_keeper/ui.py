from __future__ import annotations

import time
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

CSS = b"""
window.ck-window {
  background: #16161a;
}
.ck-root {
  background: #16161a;
  border-radius: 14px;
  border: 1px solid #2e2e36;
}
.ck-header {
  padding: 12px 14px 8px 14px;
}
.ck-title {
  font-weight: 700;
  font-size: 15px;
  color: #f4f4f5;
}
.ck-sub {
  font-size: 11px;
  color: #8b8b96;
}
entry.ck-search {
  background: #232329;
  color: #f4f4f5;
  border-radius: 10px;
  min-height: 38px;
  padding: 6px 12px;
  border: 1px solid #32323a;
  caret-color: #6ea8fe;
}
entry.ck-search:focus {
  border-color: #3b82f6;
}
list.ck-list {
  background: transparent;
}
row.ck-row {
  margin: 3px 8px;
  border-radius: 10px;
  padding: 2px;
}
row.ck-row:hover {
  background: rgba(255,255,255,0.05);
}
row.ck-row:selected {
  background: rgba(59,130,246,0.28);
}
.ck-preview {
  color: #ececf1;
  font-size: 13px;
}
.ck-meta {
  color: #8b8b96;
  font-size: 11px;
}
.ck-pin {
  color: #fbbf24;
}
.ck-empty {
  color: #8b8b96;
  font-size: 13px;
  padding: 36px 16px;
}
.ck-footer {
  padding: 8px 14px 12px 14px;
  color: #6f6f7a;
  font-size: 11px;
}
button.ck-icon {
  padding: 2px 6px;
  min-width: 28px;
  background: transparent;
  border: none;
  color: #a1a1aa;
}
button.ck-icon:hover {
  color: #f4f4f5;
  background: rgba(255,255,255,0.06);
  border-radius: 8px;
}
"""


def relative_ar(ts: float) -> str:
    delta = max(0, int(time.time() - ts))
    if delta < 15:
        return "الآن"
    if delta < 60:
        return f"منذ {delta} ث"
    minutes = delta // 60
    if minutes < 60:
        return f"منذ {minutes} د"
    hours = minutes // 60
    if hours < 24:
        return f"منذ {hours} س"
    days = hours // 24
    if days == 1:
        return "أمس"
    if days < 30:
        return f"منذ {days} يوم"
    return time.strftime("%Y-%m-%d", time.localtime(ts))


class HistoryWindow(Gtk.ApplicationWindow):
    def __init__(
        self,
        application: Gtk.Application,
        on_paste: Callable[[int], None],
        on_copy: Callable[[int], None],
        on_pin: Callable[[int], None],
        on_delete: Callable[[int], None],
        on_clear: Callable[[], None],
        on_settings: Callable[[], None],
        get_items: Callable[[str], list],
        get_image: Callable[[int], Optional[GdkPixbuf.Pixbuf]],
    ) -> None:
        super().__init__(application=application, title="الحافظة")
        self.on_paste = on_paste
        self.on_copy = on_copy
        self.on_pin = on_pin
        self.on_delete = on_delete
        self.on_clear = on_clear
        self.on_settings = on_settings
        self.get_items = get_items
        self.get_image = get_image
        self._rows: dict[Gtk.ListBoxRow, int] = {}

        self.set_default_size(440, 560)
        self.set_resizable(True)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_type_hint(Gdk.WindowTypeHint.DIALOG)
        self.set_position(Gtk.WindowPosition.MOUSE)
        self.get_style_context().add_class("ck-window")
        self.set_name("ck-window")

        screen = Gdk.Screen.get_default()
        css = Gtk.CssProvider()
        css.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            screen, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        root.get_style_context().add_class("ck-root")
        self.add(root)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.get_style_context().add_class("ck-header")
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = Gtk.Label(label="حافظة النصوص", xalign=1)
        title.get_style_context().add_class("ck-title")
        self.count_label = Gtk.Label(label="", xalign=1)
        self.count_label.get_style_context().add_class("ck-sub")
        titles.pack_start(title, False, False, 0)
        titles.pack_start(self.count_label, False, False, 0)
        header.pack_start(titles, True, True, 0)

        settings_btn = Gtk.Button.new_from_icon_name(
            "preferences-system-symbolic", Gtk.IconSize.BUTTON
        )
        settings_btn.get_style_context().add_class("ck-icon")
        settings_btn.set_tooltip_text("الإعدادات")
        settings_btn.connect("clicked", lambda *_: self.on_settings())
        clear_btn = Gtk.Button.new_from_icon_name(
            "edit-clear-all-symbolic", Gtk.IconSize.BUTTON
        )
        clear_btn.get_style_context().add_class("ck-icon")
        clear_btn.set_tooltip_text("مسح غير المثبت")
        clear_btn.connect("clicked", self._confirm_clear)
        close_btn = Gtk.Button.new_from_icon_name(
            "window-close-symbolic", Gtk.IconSize.BUTTON
        )
        close_btn.get_style_context().add_class("ck-icon")
        close_btn.connect("clicked", lambda *_: self.hide_popup())
        header.pack_end(close_btn, False, False, 0)
        header.pack_end(clear_btn, False, False, 0)
        header.pack_end(settings_btn, False, False, 0)
        root.pack_start(header, False, False, 0)

        search_wrap = Gtk.Box()
        search_wrap.set_margin_start(12)
        search_wrap.set_margin_end(12)
        search_wrap.set_margin_bottom(8)
        self.search = Gtk.SearchEntry()
        self.search.get_style_context().add_class("ck-search")
        self.search.set_placeholder_text("بحث في الحافظة…")
        self.search.connect("search-changed", lambda *_: self.refresh())
        search_wrap.pack_start(self.search, True, True, 0)
        root.pack_start(search_wrap, False, False, 0)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_vexpand(True)
        self.listbox = Gtk.ListBox()
        self.listbox.get_style_context().add_class("ck-list")
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.set_activate_on_single_click(True)
        self.listbox.connect("row-activated", self._on_row_activated)
        scrolled.add(self.listbox)
        root.pack_start(scrolled, True, True, 0)

        self.footer = Gtk.Label(xalign=0.5)
        self.footer.get_style_context().add_class("ck-footer")
        self.footer.set_line_wrap(True)
        self.set_hotkey_hint("<Ctrl><Alt>space")
        root.pack_start(self.footer, False, False, 0)

        self.set_direction(Gtk.TextDirection.RTL)
        self.connect("key-press-event", self._on_key)
        self.connect("button-press-event", self._on_button)
        self.connect("delete-event", self._on_delete_event)

        accel = Gtk.AccelGroup()
        self.add_accel_group(accel)

    def _on_delete_event(self, *_args):
        self.hide_popup()
        return True

    def _on_button(self, _widget, event):
        if event.button == 2:
            row = self.listbox.get_selected_row()
            if row and row in self._rows:
                self.on_copy(self._rows[row])
                return True
        return False

    def _on_key(self, _widget, event):
        key = event.keyval
        if key == Gdk.KEY_Escape:
            self.hide_popup()
            return True
        if key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            row = self.listbox.get_selected_row()
            if row and row in self._rows:
                self.on_paste(self._rows[row])
            return True
        if key == Gdk.KEY_Delete:
            row = self.listbox.get_selected_row()
            if row and row in self._rows:
                self.on_delete(self._rows[row])
                self.refresh()
            return True
        if event.state & Gdk.ModifierType.CONTROL_MASK and key in (
            Gdk.KEY_p,
            Gdk.KEY_P,
        ):
            row = self.listbox.get_selected_row()
            if row and row in self._rows:
                self.on_pin(self._rows[row])
                self.refresh()
            return True
        if key in (Gdk.KEY_Down, Gdk.KEY_Up) and self.search.has_focus():
            rows = self.listbox.get_children()
            if rows:
                self.listbox.select_row(rows[0])
                rows[0].grab_focus()
            return True
        return False

    def _on_row_activated(self, _box, row):
        item_id = self._rows.get(row)
        if item_id is not None:
            self.on_paste(item_id)

    def _confirm_clear(self, *_args):
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            text="مسح كل العناصر غير المثبتة؟",
        )
        if dialog.run() == Gtk.ResponseType.OK:
            self.on_clear()
            self.refresh()
        dialog.destroy()

    def show_popup(self) -> None:
        self.search.set_text("")
        self.refresh()
        self.present()
        self.show_all()
        self.deiconify()
        self.stick()
        GLib.idle_add(self.search.grab_focus)

    def set_hotkey_hint(self, accel: str) -> None:
        pretty = (
            accel.replace("<", "")
            .replace(">", "+")
            .replace("Control", "Ctrl")
            .replace("Primary", "Ctrl")
        )
        self.footer.set_text(
            f"انقر للصق فوراً  ·  النقر الأوسط للنسخ فقط  ·  {pretty}"
        )

    def hide_popup(self) -> None:
        self.hide()

    def toggle(self) -> None:
        if self.get_visible():
            self.hide_popup()
        else:
            self.show_popup()

    def refresh(self) -> None:
        query = self.search.get_text()
        items = self.get_items(query)
        for child in self.listbox.get_children():
            self.listbox.remove(child)
        self._rows.clear()

        if not items:
            empty = Gtk.Label(
                label="لا يوجد شيء بعد — انسخ أي نص ليظهر هنا",
                xalign=0.5,
            )
            empty.get_style_context().add_class("ck-empty")
            empty.set_line_wrap(True)
            placeholder = Gtk.ListBoxRow()
            placeholder.set_sensitive(False)
            placeholder.add(empty)
            self.listbox.add(placeholder)
        else:
            for item in items:
                row = self._make_row(item)
                self.listbox.add(row)
                self._rows[row] = int(item["id"])
            first = self.listbox.get_row_at_index(0)
            if first:
                self.listbox.select_row(first)

        pinned = sum(1 for i in items if i["pinned"])
        self.count_label.set_text(f"{len(items)} عنصر  ·  {pinned} مثبت")
        self.listbox.show_all()

    def _make_row(self, item) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.get_style_context().add_class("ck-row")
        row.set_activatable(True)

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_margin_start(8)
        box.set_margin_end(6)
        box.set_margin_top(6)
        box.set_margin_bottom(6)

        if item["kind"] == "image":
            pix = self.get_image(int(item["id"]))
            if pix is not None:
                thumb = _scale(pix, 52)
                img = Gtk.Image.new_from_pixbuf(thumb)
                box.pack_start(img, False, False, 0)

        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        preview = Gtk.Label(label=item["preview"] or "", xalign=0)
        preview.get_style_context().add_class("ck-preview")
        preview.set_ellipsize(Pango.EllipsizeMode.END)
        preview.set_lines(2)
        preview.set_line_wrap(True)
        preview.set_max_width_chars(42)
        meta_bits = [relative_ar(item["used_at"])]
        if item["kind"] == "text" and item["text"]:
            meta_bits.append(f"{len(item['text'])} حرف")
        if item["pinned"]:
            meta_bits.append("مثبت")
        meta = Gtk.Label(label="  ·  ".join(meta_bits), xalign=0)
        meta.get_style_context().add_class("ck-meta")
        texts.pack_start(preview, True, True, 0)
        texts.pack_start(meta, False, False, 0)
        box.pack_start(texts, True, True, 0)

        pin = Gtk.Button.new_from_icon_name(
            "starred-symbolic" if item["pinned"] else "non-starred-symbolic",
            Gtk.IconSize.BUTTON,
        )
        pin.get_style_context().add_class("ck-icon")
        if item["pinned"]:
            pin.get_style_context().add_class("ck-pin")
        pin.set_tooltip_text("تثبيت")
        pin.connect("clicked", self._btn(item["id"], self.on_pin))
        delete = Gtk.Button.new_from_icon_name(
            "edit-delete-symbolic", Gtk.IconSize.BUTTON
        )
        delete.get_style_context().add_class("ck-icon")
        delete.set_tooltip_text("حذف")
        delete.connect("clicked", self._btn(item["id"], self.on_delete))
        box.pack_end(delete, False, False, 0)
        box.pack_end(pin, False, False, 0)
        row.add(box)

        def on_press(_w, event, item_id=int(item["id"])):
            if event.button == 2:
                self.on_copy(item_id)
                return True
            if event.button == 3:
                self._popup_menu(event, item_id)
                return True
            return False

        row.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        row.connect("button-press-event", on_press)
        return row

    def _btn(self, item_id: int, fn: Callable[[int], None]):
        def handler(button):
            fn(int(item_id))
            self.refresh()
            return True

        return handler

    def _popup_menu(self, event, item_id: int) -> None:
        menu = Gtk.Menu()
        items = [
            ("لصق فوراً", lambda *_: self.on_paste(item_id)),
            ("نسخ فقط", lambda *_: self.on_copy(item_id)),
            ("تثبيت / إلغاء", lambda *_: (self.on_pin(item_id), self.refresh())),
            ("حذف", lambda *_: (self.on_delete(item_id), self.refresh())),
        ]
        for label, cb in items:
            mi = Gtk.MenuItem(label=label)
            mi.connect("activate", cb)
            menu.append(mi)
        menu.show_all()
        menu.popup_at_pointer(event)


def _scale(pixbuf: GdkPixbuf.Pixbuf, size: int) -> GdkPixbuf.Pixbuf:
    w, h = pixbuf.get_width(), pixbuf.get_height()
    if w <= 0 or h <= 0:
        return pixbuf
    scale = min(size / w, size / h, 1.0)
    return pixbuf.scale_simple(
        max(1, int(w * scale)),
        max(1, int(h * scale)),
        GdkPixbuf.InterpType.BILINEAR,
    )


class SettingsDialog(Gtk.Dialog):
    def __init__(self, parent: Gtk.Window, settings: dict) -> None:
        super().__init__(title="إعدادات الحافظة", transient_for=parent, flags=0)
        self.add_buttons(
            "إلغاء", Gtk.ResponseType.CANCEL, "حفظ", Gtk.ResponseType.OK
        )
        self.set_default_size(380, 240)
        box = self.get_content_area()
        box.set_spacing(10)
        box.set_margin_top(14)
        box.set_margin_bottom(10)
        box.set_margin_start(16)
        box.set_margin_end(16)

        self.hotkey = Gtk.Entry()
        self.hotkey.set_text(settings.get("hotkey", "<Ctrl><Alt>space"))
        self.max_items = Gtk.SpinButton.new_with_range(20, 2000, 10)
        self.max_items.set_value(settings.get("max_items", 250))
        self.delay = Gtk.SpinButton.new_with_range(20, 500, 10)
        self.delay.set_value(settings.get("paste_delay_ms", 70))
        self.autostart = Gtk.Switch()
        self.autostart.set_active(bool(settings.get("autostart", True)))
        self.autostart.set_halign(Gtk.Align.START)

        grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        labels = [
            ("اختصار الإظهار", self.hotkey),
            ("أقصى عدد للعناصر", self.max_items),
            ("تأخير اللصق (ms)", self.delay),
            ("تشغيل مع النظام", self.autostart),
        ]
        for i, (text, widget) in enumerate(labels):
            lab = Gtk.Label(label=text, xalign=1)
            grid.attach(lab, 0, i, 1, 1)
            grid.attach(widget, 1, i, 1, 1)
        box.add(grid)
        hint = Gtk.Label(
            label="صيغة الاختصار مثل ‎<Ctrl><Alt>space أو ‎<Super>period",
            xalign=0,
        )
        hint.get_style_context().add_class("ck-meta")
        box.add(hint)
        self.show_all()

    def values(self) -> dict:
        return {
            "hotkey": self.hotkey.get_text().strip() or "<Ctrl><Alt>space",
            "max_items": int(self.max_items.get_value()),
            "paste_delay_ms": int(self.delay.get_value()),
            "autostart": self.autostart.get_active(),
        }
