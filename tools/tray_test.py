"""Uji regresi: ikon tray StatusNotifierItem + DBusMenu.

Menegakkan tuan rumah watcher palsu (``org.kde.StatusNotifierWatcher``),
menjalankan :class:`TrayIcon`, lalu memeriksa: pendaftaran, ``GetAll``,
``GetLayout``, aksi menu (``Event`` -> buka/keluar), ``set_unread``, dan
pendaftaran ulang yang idempoten saat watcher hidup lagi. Uji ini menangkap
regresi yang dulu membuat plugin "Status Tray" XFCE crash berulang.

Jalankan dari akar proyek (butuh sesi D-Bus pribadi):
    dbus-run-session -- .venv/bin/python tools/tray_test.py
"""

from __future__ import annotations

import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib  # noqa: E402

from wachat.ui.tray import (  # noqa: E402
    MENU_PATH,
    SNI_PATH,
    WATCHER_NAME,
    WATCHER_PATH,
    TrayIcon,
)

WATCHER_XML = """
<node>
  <interface name="org.kde.StatusNotifierWatcher">
    <method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
    <method name="RegisterStatusNotifierHost"><arg type="s" direction="in"/></method>
    <method name="UnregisterStatusNotifierItem"><arg type="s" direction="in"/></method>
    <property name="RegisteredStatusNotifierItems" type="as" access="read"/>
    <property name="IsStatusNotifierHostRegistered" type="b" access="read"/>
    <property name="ProtocolVersion" type="i" access="read"/>
    <signal name="StatusNotifierItemRegistered"><arg type="s"/></signal>
    <signal name="StatusNotifierItemUnregistered"><arg type="s"/></signal>
    <signal name="StatusNotifierHostRegistered"/>
  </interface>
</node>
"""

state = {"registered": [], "activated": [], "result": None}
loop = GLib.MainLoop()


def new_conn() -> Gio.DBusConnection:
    address = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    return Gio.DBusConnection.new_for_address_sync(
        address,
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
        | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None,
        None,
    )


watcher = new_conn()
client = new_conn()
watcher_info = Gio.DBusNodeInfo.new_for_xml(WATCHER_XML).interfaces[0]


def watcher_call(_c, _s, _p, _i, method, params, invocation):
    if method == "RegisterStatusNotifierItem":
        state["registered"].append(params.unpack()[0])
    invocation.return_value(None)


def watcher_prop(_c, _s, _p, _i, name):
    if name == "RegisteredStatusNotifierItems":
        return GLib.Variant("as", [])
    if name == "IsStatusNotifierHostRegistered":
        return GLib.Variant("b", True)
    if name == "ProtocolVersion":
        return GLib.Variant("i", 0)
    return None


watcher.register_object(WATCHER_PATH, watcher_info, watcher_call, watcher_prop, None)
watcher.call_sync(
    "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
    "RequestName", GLib.Variant("(su)", (WATCHER_NAME, 0)), GLib.VariantType("(u)"),
    Gio.DBusCallFlags.NONE, -1, None,
)

tray = TrayIcon(
    lambda: state["activated"].append("activate"),
    lambda: state["activated"].append("quit"),
)
print("start:", tray.start())


def client_sync(service, path, iface, method, params, reply=None):
    return client.call_sync(
        service, path, iface, method, params, reply,
        Gio.DBusCallFlags.NONE, 2000, None,
    )


def worker() -> None:
    ok = True
    try:
        time.sleep(0.6)
        if tray._name not in state["registered"]:
            ok = False
            print("FAIL: item tidak terdaftar")

        props = client_sync(
            tray._name, SNI_PATH, "org.freedesktop.DBus.Properties",
            "GetAll", GLib.Variant("(s)", ("org.kde.StatusNotifierItem",)),
        ).unpack()[0]
        print("GetAll Id:", props["Id"],
              "Menu:", props["Menu"],
              "Icon:", props["IconName"])
        # Menu SNI sengaja dimatikan ("/") karena libdbusmenu-gtk3 XFCE
        # pernah crash saat proxy menu dibongkar; uji DBusMenu tetap jalan
        # lewat path langsung di bawah.
        if props["Menu"] not in (MENU_PATH, "/"):
            ok = False

        rev, node = client_sync(
            tray._name, MENU_PATH, "com.canonical.dbusmenu",
            "GetLayout", GLib.Variant("(iias)", (0, -1, [])),
        ).unpack()
        print("GetLayout rev:", rev, "children:", len(node[2]))
        if rev != 1 or len(node[2]) != 3:
            ok = False

        client_sync(tray._name, MENU_PATH, "com.canonical.dbusmenu",
                    "Event", GLib.Variant("(isvu)", (1, "clicked", GLib.Variant("s", ""), 0)))
        client_sync(tray._name, MENU_PATH, "com.canonical.dbusmenu",
                    "Event", GLib.Variant("(isvu)", (3, "clicked", GLib.Variant("s", ""), 0)))
        time.sleep(0.3)
        print("activated:", state["activated"])
        if state["activated"] != ["activate", "quit"]:
            ok = False

        tray.set_unread(True)
        icon = client_sync(
            tray._name, SNI_PATH, "org.freedesktop.DBus.Properties",
            "GetAll", GLib.Variant("(s)", ("org.kde.StatusNotifierItem",)),
        ).unpack()[0]["IconName"]
        print("IconName setelah unread:", icon)
        if icon != "id.wachat.Wachat-notif":
            ok = False
        tray.set_unread(False)

        # Watcher restart harus memicu pendaftaran ulang (sekali).
        count_before = len(state["registered"])
        watcher.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                          "org.freedesktop.DBus", "ReleaseName",
                          GLib.Variant("(s)", (WATCHER_NAME,)), None,
                          Gio.DBusCallFlags.NONE, -1, None)
        time.sleep(0.3)
        watcher.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                          "org.freedesktop.DBus", "RequestName",
                          GLib.Variant("(su)", (WATCHER_NAME, 0)), GLib.VariantType("(u)"),
                          Gio.DBusCallFlags.NONE, -1, None)
        time.sleep(0.6)
        print("registered log:", state["registered"])
        if len(state["registered"]) <= count_before:
            ok = False
            print("FAIL: tidak mendaftar ulang setelah watcher restart")
        if len(state["registered"]) != count_before + 1:
            ok = False
            print("FAIL: pendaftaran tidak idempoten (badai)")
    except GLib.Error as exc:
        ok = False
        print("ERROR GLib:", exc.message)
    except Exception as exc:  # noqa: BLE001
        ok = False
        print("ERROR:", repr(exc))

    state["result"] = ok
    GLib.idle_add(loop.quit)


threading.Thread(target=worker, daemon=True).start()
GLib.timeout_add(9000, loop.quit)
loop.run()
print("RESULT:", "PASS" if state["result"] else "FAIL")
sys.exit(0 if state["result"] else 1)
