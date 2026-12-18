#!/usr/bin/env python3
# =============================================================================
# c54x-modem - THE PHONE OF THE PI GOES THROUGH THE NODE: a « modem » for GNOME
# Calls (the Téléphone app of Phosh), backed by the API of the node chosen in
# c54x-tel (c54x.org by default, or the user's own node). NO SIP.
#
# It speaks the part of oFono's D-Bus API that Calls' ofono plugin uses, on the
# system bus under the name org.ofono (oFono itself is not installed: the
# E3372h stick stays with ModemManager, for data and the operator's SMS):
#   /              org.ofono.Manager          GetModems, ModemAdded/Removed
#   /c54x_0        org.ofono.Modem            GetProperties (Name, Interfaces...), PropertyChanged
#                  org.ofono.VoiceCallManager Dial, GetCalls, HangupAll, SendTones, CallAdded/Removed
#   /c54x_0/voicecall01  org.ofono.VoiceCall  GetProperties, Answer, Hangup, PropertyChanged(State)
# A call is the call of the user's mobile on the bench:
#   Dial     -> POST <api>appel {"action": "appeler", "vers"}
#   Answer   -> POST <api>appel {"action": "decrocher"}     Hangup -> {"action": "raccrocher"}
#   State    <- GET  <api>sms   {"appel": call control state of the mobile} (polled, 3 s / 1 s in a call)
#   caller   <- GET  <api>mobile-vty (« Incoming call (from N) »), once per incoming call
#   sound    <-> <api>son-ws (WebSocket, s16le 8 kHz) <-> pacat, as a phone stream (c54x_noeud.CallAudio)
# The received SMS of the node are announced as notifications (they open
# c54x-tel, where they are read and answered).
# Interfaces holds org.ofono.VoiceCallManager only while the user is signed in
# on the node and his mobile runs: otherwise Calls shows no modem.
# Run by the session (/etc/xdg/autostart/org.c54x.Modem.desktop) as the user;
# owning org.ofono is allowed by /usr/share/dbus-1/system.d/org.c54x.Modem.conf.
# C54X_MODEM_BUS=session: on the session bus (tests).
# THE PI'S OWN NODE HAS A REAL MODEM. With c54x-noeud-pi, the bench's mobile is
# also a 27.007 modem for ModemManager (/dev/ttyp0, c54x-modem-pty): Phosh's
# 2G icon and GNOME Calls' mm plugin. While it is up (MM_BANC exists) and the
# chosen node is this Pi, this modem keeps no voice: one modem in Calls, the
# real one. c54x.org or a remote node: this modem, as before.
# =============================================================================
import os
import re
import sys
import threading
import time
import urllib.parse

from gi.repository import Gio, GLib  # noqa: E402

sys.path.insert(0, "/usr/share/c54x-tel")
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import c54x_noeud as nd  # noqa: E402

MODEM = "/c54x_0"
MM_BANC = os.environ.get("C54X_MODEM_MARQUE", "/run/c54x/modem-pty")
XML = """
<node>
 <interface name="org.ofono.Manager">
  <method name="GetModems"><arg name="modems" type="a(oa{sv})" direction="out"/></method>
  <signal name="ModemAdded"><arg name="path" type="o"/><arg name="properties" type="a{sv}"/></signal>
  <signal name="ModemRemoved"><arg name="path" type="o"/></signal>
 </interface>
 <interface name="org.ofono.Modem">
  <method name="GetProperties"><arg name="properties" type="a{sv}" direction="out"/></method>
  <method name="SetProperty"><arg name="property" type="s" direction="in"/><arg name="value" type="v" direction="in"/></method>
  <signal name="PropertyChanged"><arg name="name" type="s"/><arg name="value" type="v"/></signal>
 </interface>
 <interface name="org.ofono.VoiceCallManager">
  <method name="GetProperties"><arg name="properties" type="a{sv}" direction="out"/></method>
  <method name="Dial"><arg name="number" type="s" direction="in"/><arg name="hide_callerid" type="s" direction="in"/><arg name="path" type="o" direction="out"/></method>
  <method name="HangupAll"/>
  <method name="SendTones"><arg name="SendTones" type="s" direction="in"/></method>
  <method name="GetCalls"><arg name="calls_with_properties" type="a(oa{sv})" direction="out"/></method>
  <signal name="PropertyChanged"><arg name="name" type="s"/><arg name="value" type="v"/></signal>
  <signal name="CallAdded"><arg name="path" type="o"/><arg name="properties" type="a{sv}"/></signal>
  <signal name="CallRemoved"><arg name="path" type="o"/></signal>
 </interface>
 <interface name="org.ofono.VoiceCall">
  <method name="GetProperties"><arg name="properties" type="a{sv}" direction="out"/></method>
  <method name="Answer"/>
  <method name="Hangup"/>
  <method name="Deflect"><arg name="number" type="s" direction="in"/></method>
  <signal name="PropertyChanged"><arg name="name" type="s"/><arg name="value" type="v"/></signal>
  <signal name="DisconnectReason"><arg name="reason" type="s"/></signal>
 </interface>
</node>
"""
INFO = Gio.DBusNodeInfo.new_for_xml(XML)
IFACE = {i.name: i for i in INFO.interfaces}

# the call control state of the osmocom mobile -> oFono's
STATE = {"INITIATED": "dialing", "MO_CALL_PROC": "dialing", "CALL_DELIVERED": "alerting",
         "CALL_PRESENT": "incoming", "CALL_RECEIVED": "incoming", "MO_TERM_CALL_CONF": "incoming",
         "CONNECT_REQUEST": "active", "ACTIVE": "active",
         "DISCONNECT_REQ": "disconnected", "DISCONNECT_IND": "disconnected", "RELEASE_REQ": "disconnected"}


def log(*a):
    print("c54x-modem:", *a, file=sys.stderr, flush=True)


class Call:
    seq = 0

    def __init__(self, number, state):
        Call.seq += 1
        self.path = "%s/voicecall%02d" % (MODEM, Call.seq)
        self.number, self.state, self.reg = number, state, []
        self.t0 = time.strftime("%Y-%m-%dT%H:%M:%S%z")

    def props(self):
        return {"LineIdentification": GLib.Variant("s", self.number or ""),
                "IncomingLine": GLib.Variant("s", ""),
                "Name": GLib.Variant("s", ""),
                "State": GLib.Variant("s", self.state),
                "StartTime": GLib.Variant("s", self.t0),
                "Multiparty": GLib.Variant("b", False),
                "Emergency": GLib.Variant("b", False),
                "RemoteHeld": GLib.Variant("b", False),
                "RemoteMultiparty": GLib.Variant("b", False)}


class Modem:
    def __init__(self, bus):
        self.bus = bus
        self.noeud = nd.current()
        self.ms = {}
        self.voice = False
        self.call = None
        self.mo_until = 0.0            # a Dial in progress: the mobile's state may still say NULL
        self.audio = nd.CallAudio(lambda t: log(t) if t else None)
        self.recus = -1
        self.notif = {}
        self.reg = []
        for path, names in (("/", ["org.ofono.Manager"]),
                            (MODEM, ["org.ofono.Modem", "org.ofono.VoiceCallManager"])):
            for n in names:
                self.reg.append(bus.register_object(path, IFACE[n], self.method, None, None))

    # ── D-Bus ────────────────────────────────────────────────────────────────
    def emit(self, path, iface, name, args):
        try:
            self.bus.emit_signal(None, path, iface, name, args)
        except GLib.Error as e:
            log("signal %s : %s" % (name, e.message))

    def modem_props(self):
        num = self.ms.get("numero") or ""
        return {"Powered": GLib.Variant("b", True), "Online": GLib.Variant("b", True),
                "Lockdown": GLib.Variant("b", False), "Emergency": GLib.Variant("b", False),
                "Name": GLib.Variant("s", " · ".join(x for x in (self.noeud.get("nom") or "c54x.org", num) if x)),
                "Manufacturer": GLib.Variant("s", "c54x"),
                "Model": GLib.Variant("s", "mobile du banc (" + (self.noeud.get("nom") or "c54x.org") + ")"),
                "Revision": GLib.Variant("s", nd.VERSION),
                "Serial": GLib.Variant("s", num or "c54x"),
                "Type": GLib.Variant("s", "hardware"),
                "Features": GLib.Variant("as", []),
                "Interfaces": GLib.Variant("as", ["org.ofono.VoiceCallManager"] if self.voice else [])}

    def method(self, conn, sender, path, iface, name, params, inv):
        try:
            r = self.dispatch(path, iface, name, params, inv)
        except DBusError as e:
            return inv.return_dbus_error(e.name, e.msg)
        if r is not _LATER:
            inv.return_value(r)

    def dispatch(self, path, iface, name, params, inv):
        if iface == "org.ofono.Manager" and name == "GetModems":
            return GLib.Variant("(a(oa{sv}))", ([(MODEM, self.modem_props())],))
        if iface == "org.ofono.Modem":
            if name == "GetProperties":
                return GLib.Variant("(a{sv})", (self.modem_props(),))
            raise DBusError("org.ofono.Error.NotImplemented", "propriété en lecture seule")
        if iface == "org.ofono.VoiceCallManager":
            if name == "GetProperties":
                return GLib.Variant("(a{sv})", ({"EmergencyNumbers": GLib.Variant("as", ["112"])},))
            if name == "GetCalls":
                c = [(self.call.path, self.call.props())] if self.call else []
                return GLib.Variant("(a(oa{sv}))", (c,))
            if name == "Dial":
                return self.dial(params.unpack()[0], inv)
            if name == "HangupAll":
                return self.act("raccrocher", inv)
            if name == "SendTones":
                raise DBusError("org.ofono.Error.NotImplemented", "pas de DTMF par l'API du nœud")
        if iface == "org.ofono.VoiceCall":
            if not self.call or path != self.call.path:
                raise DBusError("org.ofono.Error.NotFound", "appel terminé")
            if name == "GetProperties":
                return GLib.Variant("(a{sv})", (self.call.props(),))
            if name == "Answer":
                return self.act("decrocher", inv)
            if name == "Hangup":
                return self.act("raccrocher", inv)
            raise DBusError("org.ofono.Error.NotImplemented", name)
        raise DBusError("org.ofono.Error.NotImplemented", name)

    def dial(self, number, inv):
        v = "".join(c for c in number if c in "0123456789+*#")
        if not v:
            raise DBusError("org.ofono.Error.InvalidFormat", "numéro vide")
        if not self.voice:
            raise DBusError("org.ofono.Error.NotAvailable", "mobile arrêté ou pas connecté au nœud (c54x-tel)")
        if self.call:
            raise DBusError("org.ofono.Error.InProgress", "un appel est déjà en cours")
        self.new_call(v, "dialing")
        self.mo_until = time.monotonic() + 15
        path = self.call.path

        def done(r):
            err = r.why(self.noeud.get("nom")) if not r.ok else (r.json or {}).get("erreur") if isinstance(r.json, dict) else None
            if err:
                log("Dial %s : %s" % (v, err))
                inv.return_dbus_error("org.ofono.Error.Failed", err)
                self.end_call("remote")
            else:
                inv.return_value(GLib.Variant("(o)", (path,)))
        self.bg(lambda: nd.api("appel", {"action": "appeler", "vers": v}, 20, self.noeud), done)
        return _LATER

    def act(self, action, inv):
        def done(r):
            err = r.why(self.noeud.get("nom")) if not r.ok else (r.json or {}).get("erreur") if isinstance(r.json, dict) else None
            if err:
                inv.return_dbus_error("org.ofono.Error.Failed", err)
            else:
                inv.return_value(None)
                if action == "raccrocher" and self.call:
                    self.set_state("disconnected")
        self.bg(lambda: nd.api("appel", {"action": action}, 20, self.noeud), done)
        return _LATER

    @staticmethod
    def bg(fn, done):
        def run():
            r = fn()
            GLib.idle_add(lambda: (done(r), False)[1])
        threading.Thread(target=run, daemon=True).start()

    # ── calls ────────────────────────────────────────────────────────────────
    def new_call(self, number, state):
        self.call = Call(number, state)
        c = self.call
        c.reg.append(self.bus.register_object(c.path, IFACE["org.ofono.VoiceCall"], self.method, None, None))
        self.emit(MODEM, "org.ofono.VoiceCallManager", "CallAdded", GLib.Variant("(oa{sv})", (c.path, c.props())))
        log("appel %s %s (%s)" % (c.path, number or "?", state))
        if state in ("dialing", "alerting", "active"):
            self.audio.start(self.noeud)

    def set_state(self, st):
        c = self.call
        if not c or c.state == st:
            return
        c.state = st
        self.emit(c.path, "org.ofono.VoiceCall", "PropertyChanged", GLib.Variant("(sv)", ("State", GLib.Variant("s", st))))
        log("appel %s : %s" % (c.path, st))
        if st in ("dialing", "alerting", "active"):
            self.audio.start(self.noeud)
        elif st == "disconnected":
            self.audio.stop()

    def end_call(self, reason="local"):
        c = self.call
        if not c:
            return
        self.audio.stop()
        if c.state != "disconnected":
            self.emit(c.path, "org.ofono.VoiceCall", "DisconnectReason", GLib.Variant("(s)", (reason,)))
            self.set_state("disconnected")
        self.emit(MODEM, "org.ofono.VoiceCallManager", "CallRemoved", GLib.Variant("(o)", (c.path,)))
        for r in c.reg:
            self.bus.unregister_object(r)
        self.call = None
        self.mo_until = 0.0

    def caller(self):
        """Who calls: what the mobile wrote in its VTY (« Incoming call (from N) »), best effort."""
        r = nd.api("mobile-vty?pos=0", None, 4, self.noeud)
        t = (r.json or {}).get("texte", "") if isinstance(r.json, dict) else ""
        m = re.findall(r"[Ii]ncoming call \(from ([^)]*)\)", t)
        return m[-1].strip() if m else ""

    def got_state(self, cc, who=None):
        st = STATE.get(cc, "" if cc in ("", "NULL", "IDLE") else "active")
        if not st:
            if self.call and time.monotonic() > self.mo_until:
                self.end_call("remote" if self.call.state != "disconnected" else "local")
            return
        self.mo_until = 0.0
        if not self.call:
            if st == "disconnected":
                return
            self.new_call(who or "", st)
        else:
            self.set_state(st)

    # ── the node, polled ─────────────────────────────────────────────────────
    def set_voice(self, v):
        if v == self.voice:
            return
        self.voice = v
        self.emit(MODEM, "org.ofono.Modem", "PropertyChanged", GLib.Variant(
            "(sv)", ("Interfaces", GLib.Variant("as", ["org.ofono.VoiceCallManager"] if v else []))))
        log("modem %s (%s)" % ("prêt" if v else "sans voix", self.noeud.get("nom")))
        if not v and self.call:
            self.end_call("remote")

    def node_changed(self):
        n = nd.current()
        if (n.get("url"), n.get("api")) != (self.noeud.get("url"), self.noeud.get("api")):
            if self.call:
                self.end_call("local")
            self.set_voice(False)
            self.noeud, self.ms, self.recus = n, {}, -1
            log("nœud : %s" % n.get("nom"))

    @staticmethod
    def mm_banc(n):
        """True when this Pi's own node is chosen AND its mobile is ModemManager's modem."""
        url = (n or {}).get("url") or ""
        local = urllib.parse.urlparse(url).hostname in ("127.0.0.1", "localhost") if url else False
        return local and os.path.exists(MM_BANC)

    def poll(self):
        ms_at = 0.0
        while True:
            GLib.idle_add(lambda: (self.node_changed(), False)[1])
            nd.store.reload_if_changed()
            n = self.noeud
            if not nd.store.signed_in(n):
                GLib.idle_add(lambda: (self.set_voice(False), False)[1])
                time.sleep(5)
                continue
            now = time.monotonic()
            if self.mm_banc(n):
                if self.voice and not self.call:
                    log("le modem du banc est dans ModemManager : on lui laisse GNOME Calls")
                if not self.call:
                    GLib.idle_add(lambda: (self.set_voice(False), False)[1])
                ms_at = 0.0             # re-checked as soon as it leaves
            elif now - ms_at > (10 if not self.voice else 30):
                ms_at = now
                r = nd.api("ms", None, 8, n)
                if r.ok and isinstance(r.json, dict):
                    self.ms = r.json
                    miens = [m for m in (r.json.get("miens") or []) if isinstance(m, dict)]
                    up = any(m.get("etat") == "en marche" for m in miens)
                    if not r.json.get("actif", True) and not miens:
                        up = True           # osmo-web alone, on the LAN: the bench's phone, nobody signed in
                    GLib.idle_add(lambda u=up: (self.set_voice(u), False)[1])
                elif r.sign_in or r.code == 403:
                    GLib.idle_add(lambda: (self.set_voice(False), False)[1])
            r = nd.api("sms", None, 8, n)
            if r.ok and isinstance(r.json, dict) and "messages" in r.json:
                cc = r.json.get("appel") or ""
                if not self.ms.get("numero") and r.json.get("moi"):
                    self.ms["numero"] = r.json["moi"]
                who = None
                if STATE.get(cc) == "incoming" and not self.call:
                    who = self.caller()
                GLib.idle_add(lambda c=cc, w=who: (self.got_state(c, w), False)[1])
                self.sms(r.json.get("messages") or [])
            time.sleep(1 if self.call else 3)

    # ── SMS: a notification that opens c54x-tel ─────────────────────────────
    def sms(self, m):
        recus = [o for o in m if isinstance(o, dict) and o.get("sens") == "recu"]
        if 0 <= self.recus < len(recus):
            for o in recus[self.recus:]:
                GLib.idle_add(lambda o=o: (self.notify("SMS de %s" % o.get("num", "?"), o.get("texte", ""),
                                                       o.get("num", "")), False)[1])
        self.recus = len(recus)

    def notify(self, title, body, num):
        try:
            s = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            hints = {"desktop-entry": GLib.Variant("s", "org.c54x.Tel"),
                     "category": GLib.Variant("s", "im.received")}
            r = s.call_sync("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                            "org.freedesktop.Notifications", "Notify",
                            GLib.Variant("(susssasa{sv}i)", ("Téléphone c54x", 0, "org.c54x.Tel", title, body,
                                                            ["default", "Ouvrir"], hints, -1)),
                            GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 5000, None)
            self.notif[r.unpack()[0]] = num
        except GLib.Error as e:
            log("notification : %s" % e.message)

    def watch_notifications(self):
        try:
            s = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            return

        def act(_c, _s, _p, _i, _n, params):
            nid, a = params.unpack()
            if nid in self.notif and a == "default":
                num = self.notif.pop(nid)
                uri = "sms:" + num if num else None
                try:
                    app = Gio.DesktopAppInfo.new("org.c54x.Tel.desktop")
                    if app:
                        app.launch_uris([uri] if uri else [], None)
                except GLib.Error as e:
                    log("c54x-tel : %s" % e.message)
        s.signal_subscribe("org.freedesktop.Notifications", "org.freedesktop.Notifications", "ActionInvoked",
                           "/org/freedesktop/Notifications", None, Gio.DBusSignalFlags.NONE, act)


class DBusError(Exception):
    def __init__(self, name, msg):
        super().__init__(msg)
        self.name, self.msg = name, msg


_LATER = object()


def main():
    bt = Gio.BusType.SESSION if os.environ.get("C54X_MODEM_BUS") == "session" else Gio.BusType.SYSTEM
    try:
        bus = Gio.bus_get_sync(bt, None)
    except GLib.Error as e:
        log("bus D-Bus : %s" % e.message)
        return 1
    loop = GLib.MainLoop()
    st = {}

    def acquired(conn, name):
        log("%s pris : GNOME Calls passe par %s" % (name, nd.current().get("nom")))
        m = Modem(conn)
        st["m"] = m
        m.watch_notifications()
        threading.Thread(target=m.poll, daemon=True).start()
        m.emit("/", "org.ofono.Manager", "ModemAdded", GLib.Variant("(oa{sv})", (MODEM, m.modem_props())))

    def lost(conn, name):
        log("%s refusé ou pris par un autre (oFono installé ? politique D-Bus ?)" % name)
        loop.quit()
    Gio.bus_own_name_on_connection(bus, "org.ofono", Gio.BusNameOwnerFlags.NONE, acquired, lost)
    try:
        loop.run()
    except KeyboardInterrupt:
        pass
    if "m" in st:
        st["m"].audio.stop()
    return 0 if "m" in st else 1


if __name__ == "__main__":
    sys.exit(main())
