"""Ikon tray lewat StatusNotifierItem (DBus), tanpa GTK3.

AyatanaAppIndicator3 membutuhkan Gtk.Menu dari GTK3, yang tidak bisa hidup
di proses GTK4. Karena itu antarmuka StatusNotifierItem dan DBusMenu
diekspor langsung lewat Gio.DBusConnection.

Catatan kestabilan panel (sempat bikin plugin tray XFCE crash berulang):

* Semua panggilan D-Bus di sini asinkron. Dulu dipakai ``call_sync`` dengan
  timeout tak terbatas ke watcher; itu memblokir main loop GTK sehingga
  aplikasi berhenti membalas ``GetLayout`` dari panel, dan proxy menu di
  pihak panel dibongkar saat balasan masih di jalan (use-after-free di
  libdbusmenu-gtk3).
* Di XFCE, satu-satunya tuan rumah SNI adalah plugin "Status Tray"
  (``libsystray``) lewat ``org.kde.StatusNotifierWatcher``. Watcher XApp
  (``org.x.StatusNotifierWatcher`` bawaan Mint) tidak aktif di XFCE, jadi
  tidak dipakai.
* Pendaftaran idempoten: hanya dijalankan saat watcher benar-benar muncul,
  dan satu pendaftaran berjalan sekali pada satu waktu, supaya panel tidak
  membongkar-pasang item terus-menerus.
"""

from __future__ import annotations

import os
import sys

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import Gio, GLib

from ..assets import ICON_NAME, NOTIF_ICON_NAME

SNI_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"

# Di XFCE host SNI adalah plugin Status Tray, lewat watcher standar KDE.
WATCHER_NAME = "org.kde.StatusNotifierWatcher"
WATCHER_IFACE = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"

CALL_TIMEOUT_MS = 2000

SNI_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconPixmap" type="a(iiay)" access="read"/>
    <property name="OverlayIconName" type="s" access="read"/>
    <property name="AttentionIconName" type="s" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <method name="ContextMenu">
      <arg type="i" direction="in"/><arg type="i" direction="in"/>
    </method>
    <method name="Activate">
      <arg type="i" direction="in"/><arg type="i" direction="in"/>
    </method>
    <method name="SecondaryActivate">
      <arg type="i" direction="in"/><arg type="i" direction="in"/>
    </method>
    <method name="Scroll">
      <arg type="i" direction="in"/><arg type="s" direction="in"/>
    </method>
    <signal name="NewIcon"/>
    <signal name="NewAttentionIcon"/>
    <signal name="NewOverlayIcon"/>
    <signal name="NewToolTip"/>
    <signal name="NewStatus"><arg type="s"/></signal>
  </interface>
</node>
"""

MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <method name="GetLayout">
      <arg type="i" direction="in"/><arg type="i" direction="in"/>
      <arg type="as" direction="in"/>
      <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg type="ai" direction="in"/><arg type="as" direction="in"/>
      <arg type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg type="i" direction="in"/><arg type="s" direction="in"/>
      <arg type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg type="i" direction="in"/><arg type="s" direction="in"/>
      <arg type="v" direction="in"/><arg type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg type="i" direction="in"/><arg type="b" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg type="ai" direction="in"/>
      <arg type="ai" direction="out"/><arg type="ai" direction="out"/>
    </method>
    <signal name="ItemsPropertiesUpdated">
      <arg type="a(ia{sv})"/><arg type="a(ias)"/>
    </signal>
    <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
  </interface>
</node>
"""


def _props(**values) -> dict:
    return {
        key.replace("_", "-"): GLib.Variant(value[0], value[1])
        for key, value in values.items()
    }


def _menu_item(item_id: int, props: dict, children: list | None = None) -> GLib.Variant:
    return GLib.Variant("(ia{sv}av)", (item_id, props, list(children or [])))


class TrayIcon:
    """Ikon tray StatusNotifierItem untuk satu jendela Wachat."""

    def __init__(self, on_activate, on_quit, app_name: str = "Wachat") -> None:
        self._on_activate = on_activate
        self._on_quit = on_quit
        self._app_name = app_name
        self._bus = None
        self._sni_info = None
        self._menu_info = None
        self._name = ""
        self._icon_name = ICON_NAME
        self._notif_icon = NOTIF_ICON_NAME
        self._unread = False
        self._revision = 1
        self._registered = False
        self._owner_sub = 0
        self._inflight = False
        self._pending = False

    @property
    def available(self) -> bool:
        return self._registered

    # -- D-Bus: StatusNotifierItem -----------------------------------------

    def _on_sni_property(self, _connection, _sender, _path, _interface, name):
        if name == "Category":
            return GLib.Variant("s", "ApplicationStatus")
        if name == "Id":
            return GLib.Variant("s", "id.wachat.Wachat")
        if name == "Title":
            return GLib.Variant("s", self._app_name)
        if name == "Status":
            return GLib.Variant("s", "Active")
        if name == "WindowId":
            return GLib.Variant("i", 0)
        if name == "IconName":
            return GLib.Variant("s", self._icon_name)
        if name == "IconPixmap":
            return GLib.Variant("a(iiay)", [])
        if name == "OverlayIconName":
            return GLib.Variant("s", "")
        if name == "AttentionIconName":
            return GLib.Variant("s", self._notif_icon)
        if name == "ItemIsMenu":
            return GLib.Variant("b", False)
        if name == "Menu":
            # Menu DBus kami bikin libdbusmenu-gtk3 crash; nonaktifkan dulu.
            return GLib.Variant("o", "/")
        if name == "ToolTip":
            subtitle = "Ada pesan belum dibaca" if self._unread else "Tidak ada pesan baru"
            return GLib.Variant("(sa(iiay)ss)", (self._icon_name, [], self._app_name, subtitle))
        return None

    def _on_sni_call(self, _connection, _sender, _path, _interface, method, _parameters, invocation) -> None:
        if method in {"Activate", "SecondaryActivate", "ContextMenu"}:
            GLib.idle_add(self._activate)
        invocation.return_value(None)

    # -- D-Bus: DBusMenu ----------------------------------------------------

    def _layout(self, parent_id: int) -> GLib.Variant:
        if parent_id not in (0, -1):
            return _menu_item(parent_id, {})
        open_item = _menu_item(1, _props(label=("s", "Buka Wachat"), enabled=("b", True), visible=("b", True)))
        separator = _menu_item(2, _props(type=("s", "separator")))
        quit_item = _menu_item(3, _props(label=("s", "Keluar"), enabled=("b", True), visible=("b", True)))
        return _menu_item(0, _props(**{"children_display": ("s", "submenu")}),
                          [open_item, separator, quit_item])

    @staticmethod
    def _item_props(item_id: int) -> dict:
        if item_id == 0:
            return {"children-display": GLib.Variant("s", "submenu")}
        if item_id == 1:
            return {"label": GLib.Variant("s", "Buka Wachat"),
                    "enabled": GLib.Variant("b", True), "visible": GLib.Variant("b", True)}
        if item_id == 2:
            return {"type": GLib.Variant("s", "separator")}
        if item_id == 3:
            return {"label": GLib.Variant("s", "Keluar"),
                    "enabled": GLib.Variant("b", True), "visible": GLib.Variant("b", True)}
        return {}

    def _on_menu_call(self, _connection, _sender, _path, _interface, method, parameters, invocation) -> None:
        if method == "GetLayout":
            parent_id = parameters.unpack()[0]
            invocation.return_value(GLib.Variant.new_tuple(
                GLib.Variant("u", self._revision), self._layout(parent_id)))
            return
        if method == "GetGroupProperties":
            ids = parameters.unpack()[0]
            result = []
            for item_id in ids:
                result.append((item_id, self._item_props(item_id)))
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (result,)))
            return
        if method == "GetProperty":
            item_id, key = parameters.unpack()
            value = self._item_props(item_id).get(key, GLib.Variant("s", ""))
            invocation.return_value(GLib.Variant("(v)", (value,)))
            return
        if method == "Event":
            item_id, event_id, _data, _timestamp = parameters.unpack()
            if event_id == "clicked":
                if item_id == 1:
                    GLib.idle_add(self._activate)
                elif item_id == 3:
                    GLib.idle_add(self._quit)
            invocation.return_value(None)
            return
        if method == "EventGroup":
            events = parameters.unpack()[0]
            for item_id, event_id, _data, _timestamp in events:
                if event_id != "clicked":
                    continue
                if item_id == 1:
                    GLib.idle_add(self._activate)
                elif item_id == 3:
                    GLib.idle_add(self._quit)
            invocation.return_value(GLib.Variant("(ai)", ([],)))
            return
        if method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
            return
        if method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
            return
        invocation.return_value(None)

    def _on_menu_property(self, _connection, _sender, _path, _interface, name):
        if name == "Version":
            return GLib.Variant("u", 3)
        if name == "TextDirection":
            return GLib.Variant("s", "ltr")
        if name == "Status":
            return GLib.Variant("s", "normal")
        if name == "IconThemePath":
            return GLib.Variant("as", [])
        return None

    # -- aksi ---------------------------------------------------------------

    def _activate(self) -> bool:
        try:
            self._on_activate()
        except Exception:
            pass
        return False

    def _quit(self) -> bool:
        try:
            self._on_quit()
        except Exception:
            pass
        return False

    def set_unread(self, unread: bool) -> None:
        if unread == self._unread:
            return
        self._unread = unread
        self._icon_name = self._notif_icon if unread else ICON_NAME
        if self._bus is None or not self._registered:
            return
        try:
            self._bus.emit_signal(None, SNI_PATH, "org.kde.StatusNotifierItem", "NewIcon", None)
        except Exception:
            return

    # -- pendaftaran watcher ------------------------------------------------

    @staticmethod
    def _discard_result(connection, result, _user_data) -> None:
        try:
            connection.call_finish(result)
        except GLib.Error:
            pass

    def _request_name(self) -> None:
        self._bus.call(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "RequestName",
            GLib.Variant("(su)", (self._name, 0)),
            GLib.VariantType("(u)"),
            Gio.DBusCallFlags.NONE, CALL_TIMEOUT_MS, None,
            self._discard_result, None,
        )

    def _schedule_register(self) -> None:
        if self._bus is None or not self._name:
            return
        if self._inflight:
            self._pending = True
            return
        self._inflight = True
        self._bus.call(
            WATCHER_NAME, WATCHER_PATH, WATCHER_IFACE,
            "RegisterStatusNotifierItem",
            GLib.Variant("(s)", (self._name,)),
            GLib.VariantType("()"),
            Gio.DBusCallFlags.NONE, CALL_TIMEOUT_MS, None,
            self._on_register_reply, None,
        )

    def _on_register_reply(self, connection, result, _user_data) -> None:
        self._inflight = False
        try:
            connection.call_finish(result)
        except GLib.Error as exc:
            self._registered = False
            print(f"wachat: tray: gagal mendaftar ke watcher: {exc.message}",
                  file=sys.stderr)
        else:
            self._registered = True
        if self._pending:
            self._pending = False
            self._schedule_register()

    def _on_watcher_owner_changed(self, _connection, _sender, _path, _interface, _signal, parameters) -> None:
        _name, _old, new_owner = parameters.unpack()
        if new_owner:
            self._schedule_register()
        else:
            self._registered = False

    # -- siklus hidup -------------------------------------------------------

    def start(self) -> bool:
        try:
            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self._sni_info = Gio.DBusNodeInfo.new_for_xml(SNI_XML).interfaces[0]
            self._menu_info = Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0]
            self._bus.register_object(
                SNI_PATH, self._sni_info, self._on_sni_call, self._on_sni_property, None)
            self._bus.register_object(
                MENU_PATH, self._menu_info, self._on_menu_call, self._on_menu_property, None)
            self._name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
            self._request_name()
            self._owner_sub = self._bus.signal_subscribe(
                "org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                "/org/freedesktop/DBus", WATCHER_NAME, Gio.DBusSignalFlags.NONE,
                self._on_watcher_owner_changed,
            )
            self._schedule_register()
        except Exception as exc:
            print(f"wachat: tray tidak tersedia: {exc}", file=sys.stderr)
            self._registered = False
            return False
        return True

    def stop(self) -> None:
        if self._bus is None:
            return
        try:
            self._bus.call(
                WATCHER_NAME, WATCHER_PATH, WATCHER_IFACE,
                "UnregisterStatusNotifierItem",
                GLib.Variant("(s)", (SNI_PATH,)),
                GLib.VariantType("()"),
                Gio.DBusCallFlags.NONE, CALL_TIMEOUT_MS, None,
                self._discard_result, None,
            )
        except Exception:
            pass
        try:
            if self._owner_sub:
                self._bus.signal_unsubscribe(self._owner_sub)
        except Exception:
            pass
        try:
            self._bus.unregister_object(SNI_PATH)
        except Exception:
            pass
        try:
            self._bus.unregister_object(MENU_PATH)
        except Exception:
            pass
        try:
            self._bus.call(
                "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                "ReleaseName",
                GLib.Variant("(s)", (self._name,)),
                GLib.VariantType("(u)"),
                Gio.DBusCallFlags.NONE, CALL_TIMEOUT_MS, None,
                self._discard_result, None,
            )
        except Exception:
            pass
        self._owner_sub = 0
        self._bus = None
        self._registered = False
        self._inflight = False
        self._pending = False
