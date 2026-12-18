#!/usr/bin/env python3
# =============================================================================
# c54x-tel - THE TELEPHONE OF c54x.org, ON postmarketOS (GTK4 / libadwaita).
#
# The first screen of the Android app (0.21+, Tel.kt / C54x.kt / Session.kt /
# LoginActivity.kt in network_monitoring/android), for Phosh: a phone and SMS
# for the emulated GSM mobile of the signed-in user (his own instance, MSISDN
# 19xxxx; the administrator's is the bench's phone), driven through the API of
# the web console (osmo-web) with the session of the app:
#   GET  https://m.c54x.org/web/api/ms     {"admin", "miens": [{n, etat, banc?}], "peut", "pourquoi", "nom", "numero"}
#   POST .../api/ms     {"action": "lancer"} | {"action": "arreter"|"relancer", n}
#   GET  .../api/sms    {"messages": [{"sens": "recu"|"envoye", "num", "texte", "t"}], "moi", "appel"}
#   POST .../api/sms    {"vers", "texte"} | {"vider": true}
#   POST .../api/appel  {"action": "appeler", "vers"} | {"action": "decrocher"} | {"action": "raccrocher"}
#   GET  .../api/son    the sound the mobile hears: raw s16le mono 8 kHz, never-ending (409: no mobile)
#   POST .../api/son    {"pcm": base64 s16le mono 8 kHz, 200 ms} (409 « pas de micro ici »: listening only)
# Cookie: g_s2=<session>; g_vis=1. The session (« address|expiry ms|signature »,
# 12 h) comes from the Worker in front of c54x.org/web (c54x-auth):
#   POST https://c54x.org/web/_auth/api/login    {user, password} -> {ok, session}
#   POST .../_auth/api/signup   {email}  (the password is mailed; also « forgotten password »)
#   POST .../_auth/api/jeton    {jeton}  (the « rejoindre depuis l'appli » link of the console, 2 min)
#   GET  .../_auth/app?provider=google|github&challenge=C   in the browser, back to
#        c54x://auth?code=K (this app is the x-scheme-handler/c54x), then
#   POST .../_auth/api/exchange {code, verifier}   (PKCE: C = base64url(sha256(verifier)))
# NO SECRET IN THE PACKAGE: the user signs in on first launch. The session is
# kept in ~/.config/c54x-tel/session.json (mode 0600; no Keystore on Linux).
# [0.2] THE NODE IS A CHOICE (c54x_noeud.py): c54x.org, or the user's own node
# (asked on first launch, menu « Nœud… », preset by rpi-install.sh --noeud),
# for the whole phone: the calls go through GNOME Calls and c54x-modem (which
# also plays the sound of every call and announces the SMS); this window is
# the sign-in, the SMS (x-scheme-handler/sms) and the mobile of the bench.
# =============================================================================
import base64
import hashlib
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

sys.path.insert(0, "/usr/share/c54x-tel")
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import c54x_noeud as nd  # noqa: E402
from c54x_noeud import Reply, store, api, auth, SITE, VERSION, OPENER, UA  # noqa: E402,F401

APP_ID = "org.c54x.Tel"
INCOMING = ("CALL_RECEIVED", "CALL_PRESENT")
CALL_TEXT = {
    "MO_CALL_PROC": "Appel en cours…", "CALL_DELIVERED": "Ça sonne…",
    "ACTIVE": "En communication", "DISCONNECT_IND": "Fin de l'appel", "RELEASE_REQ": "Fin de l'appel",
}


def nom():
    return nd.current().get("nom") or "c54x.org"


def in_thread(fn, done=None):
    """fn() off the main thread, done(result) back on it."""
    def run():
        try:
            r = fn()
        except Exception as e:  # noqa: BLE001
            r = e
        if done:
            GLib.idle_add(lambda: (done(r), False)[1])
    threading.Thread(target=run, daemon=True).start()


# ── the window ───────────────────────────────────────────────────────────────
CSS = b"""
.c54x-up { background: #2e7d32; color: white; }
.c54x-err { background: #c62828; color: white; }
.c54x-key { font-size: 22px; min-height: 52px; }
.c54x-number { font-size: 26px; }
.c54x-bubble-in { background: alpha(@view_fg_color, 0.08); border-radius: 14px; padding: 8px 12px; }
.c54x-bubble-out { background: #ff8c1a; color: #111; border-radius: 14px; padding: 8px 12px; }
.c54x-call { background: alpha(#ff8c1a, 0.18); border-radius: 14px; padding: 10px; }
"""


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Téléphone c54x", default_width=420, default_height=760)
        self.app = app
        self.ms = None
        self.ms_err = ""
        self.read_err = ""
        self.busy = ""
        self.messages = []
        self.moi = ""
        self.appel = ""
        self.appel_vers = ""
        self.appel_debut = 0.0
        self.first = True
        self.recus_vus = -1
        self.avec = ""
        self.running = False
        self.sound = ""

        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(self.get_display(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.toast = Adw.ToastOverlay()
        self.set_content(self.toast)
        self.outer = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.toast.set_child(self.outer)
        self.outer.add_named(self.build_noeud(), "noeud")
        self.outer.add_named(self.build_login(), "login")
        self.outer.add_named(self.build_phone(), "phone")
        self.connect("close-request", self.on_close)
        self.show_page()

    # ── the node: c54x.org or the user's own, for the whole phone ────────────
    def build_noeud(self):
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar(title_widget=Adw.WindowTitle(title="Téléphone", subtitle="Nœud")))
        sc = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        clamp = Adw.Clamp(maximum_size=480, margin_top=18, margin_bottom=18, margin_start=12, margin_end=12)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        clamp.set_child(box)
        sc.set_child(clamp)
        tv.set_content(sc)
        box.append(Gtk.Label(label="Par où passe le téléphone ?", css_classes=["title-1"], wrap=True))
        box.append(Gtk.Label(label="Appels (application Téléphone) et SMS de ce Pi passent par un nœud c54x : "
                             "c54x.org, ou votre propre nœud. Modifiable ensuite dans le menu.",
                             wrap=True, css_classes=["dim-label"]))
        b = Gtk.Button(label="c54x.org", css_classes=["suggested-action", "pill"])
        b.connect("clicked", lambda *_: self.use_node(""))
        box.append(b)
        if nd.local_node():
            # [0.3] the node of this Pi (c54x-noeud-pi): osmo-web on 127.0.0.1
            bl = Gtk.Button(label="Le nœud de ce Pi (127.0.0.1)", css_classes=["pill"])
            bl.connect("clicked", lambda *_: self.use_node(nd.local_node()))
            box.append(bl)
        g = Adw.PreferencesGroup(title="Mon nœud", description="Adresse IP ou nom, port facultatif, http ou https "
                                 "(ex. 192.168.1.20:8080, http://10.99.0.1:8089, https://noeud.example/web/)")
        self.e_node = Adw.EntryRow(title="Adresse de mon nœud")
        self.e_node.connect("entry-activated", lambda *_: self.use_node(self.e_node.get_text()))
        g.add(self.e_node)
        box.append(g)
        b2 = Gtk.Button(label="Utiliser mon nœud", css_classes=["pill"])
        b2.connect("clicked", lambda *_: self.use_node(self.e_node.get_text()))
        box.append(b2)
        self.l_node = Gtk.Label(wrap=True, selectable=True, css_classes=["dim-label"])
        box.append(self.l_node)
        return tv

    def ask_node(self):
        n = nd.current()
        self.e_node.set_text("" if nd.is_c54x(n) else n.get("url", ""))
        self.l_node.set_label("Actuellement : " + nom() if n.get("choisi") else "")
        self.outer.set_visible_child_name("noeud")

    def use_node(self, url):
        url = (url or "").strip()
        if url == "" and self.e_node.get_text().strip() and False:
            return
        try:
            nd.normalise(url)
        except ValueError as e:
            return self.l_node.set_label(str(e))
        self.l_node.set_label("Recherche du nœud…" if url else "")

        def done(r):
            if isinstance(r, Exception):
                return self.l_node.set_label(str(r))
            if url and not r.get("joint"):
                self.l_node.set_label("%s : %s. Vérifiez l'adresse (et le réseau : LAN, WireGuard)." % (r["nom"], r["info"]))
                return
            nd.choose(r)
            if not nd.is_c54x(r) and not r.get("auth"):
                # osmo-web alone (LAN): does it answer without sign-in?
                ms = nd.api("ms", None, 8, nd.current())
                store.set(ouvert=bool(ms.ok))
            self.reset_phone()
            self.refresh_login()
            self.toast.add_toast(Adw.Toast(title="Le téléphone passe par " + nom()))
            self.show_page()
        in_thread(lambda: nd.probe(url), done)

    def reset_phone(self):
        self.ms, self.messages, self.moi, self.appel, self.avec = None, [], "", "", ""
        self.first, self.recus_vus, self.read_err, self.ms_err = True, -1, "", ""
        self.l_journal.set_label(store.get("journal", "") or "")

    # ── sign-in ──────────────────────────────────────────────────────────────
    def build_login(self):
        tv = Adw.ToolbarView()
        self.login_title = Adw.WindowTitle(title="c54x.org", subtitle="Connexion")
        hb = Adw.HeaderBar(title_widget=self.login_title)
        bn = Gtk.Button(icon_name="network-server-symbolic", tooltip_text="Changer de nœud")
        bn.connect("clicked", lambda *_: self.ask_node())
        hb.pack_start(bn)
        tv.add_top_bar(hb)
        sc = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        clamp = Adw.Clamp(maximum_size=480, margin_top=18, margin_bottom=18, margin_start=12, margin_end=12)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        clamp.set_child(box)
        sc.set_child(clamp)
        tv.set_content(sc)

        self.l_ltitle = Gtk.Label(label="Le téléphone de c54x.org", css_classes=["title-1"], wrap=True)
        box.append(self.l_ltitle)
        self.l_lsub = Gtk.Label(wrap=True, css_classes=["dim-label"])
        box.append(self.l_lsub)

        grp = Adw.PreferencesGroup(title="Se connecter")
        self.e_user = Adw.EntryRow(title="Identifiant ou e-mail")
        self.e_user.set_text(store.get("login", ""))
        self.e_pass = Adw.PasswordEntryRow(title="Mot de passe (reçu par mail)")
        self.e_pass.connect("entry-activated", lambda *_: self.login())
        grp.add(self.e_user)
        grp.add(self.e_pass)
        box.append(grp)
        self.b_login = Gtk.Button(label="Se connecter", css_classes=["suggested-action", "pill"])
        self.b_login.connect("clicked", lambda *_: self.login())
        box.append(self.b_login)

        row = Gtk.Box(spacing=8, homogeneous=True)
        self.b_google = Gtk.Button(label="Google", css_classes=["pill"])
        self.b_google.connect("clicked", lambda *_: self.oauth("google"))
        self.b_github = Gtk.Button(label="GitHub", css_classes=["pill"])
        self.b_github.connect("clicked", lambda *_: self.oauth("github"))
        row.append(self.b_google)
        row.append(self.b_github)
        box.append(row)

        self.g_oauth = row
        g2 = Adw.PreferencesGroup(title="Créer un compte / mot de passe oublié",
                                  description="Un identifiant et un mot de passe vous sont envoyés par mail.")
        self.e_mail = Adw.EntryRow(title="Adresse e-mail")
        self.e_mail.connect("entry-activated", lambda *_: self.signup())
        g2.add(self.e_mail)
        box.append(g2)
        b = Gtk.Button(label="Recevoir mon mot de passe", css_classes=["pill"])
        b.connect("clicked", lambda *_: self.signup())
        box.append(b)
        self.g_signup = (g2, b)

        self.g_link = g3 = Adw.PreferencesGroup(
            title="Lien de la console",
            description="Connecté à la console web ? Menu « 📱 QR appli » : collez ici le lien "
                        "du QR code (c54x://login?jeton=… ou https://…/app/login?…).")
        self.e_link = Adw.EntryRow(title="Lien c54x://… ou https://…/app/login…")
        self.e_link.connect("entry-activated", lambda *_: self.handle_uri(self.e_link.get_text().strip()))
        g3.add(self.e_link)
        box.append(g3)

        self.l_note = Gtk.Label(wrap=True, selectable=True, css_classes=["dim-label"])
        box.append(self.l_note)
        return tv

    def refresh_login(self):
        """The sign-in of THIS node: c54x.org's (Worker), the same on a node made like it, or a
        login / password for the reverse proxy of a node (HTTP Basic), or nothing."""
        n = nd.current()
        self.login_title.set_title(nom())
        self.l_ltitle.set_label("Le téléphone de " + nom())
        has_auth = bool(n.get("auth"))
        self.l_lsub.set_label("Votre mobile sur le banc GSM : appels et SMS. " +
                              ("Connectez-vous avec votre compte %s." % nom() if has_auth else
                               "Ce nœud n'a pas de page de connexion : identifiant et mot de passe de son accès "
                               "(proxy), ou laissez vide s'il est ouvert sur votre réseau."))
        self.e_pass.set_title("Mot de passe (reçu par mail)" if nd.is_c54x(n) else "Mot de passe")
        self.e_user.set_text(store.get("login", "") or "")
        self.g_link.set_visible(has_auth)
        for w in (self.g_oauth,) + self.g_signup:
            w.set_visible(has_auth)
        if has_auth:
            in_thread(lambda: auth("api/config"), self.got_config)

    def got_config(self, r):
        if isinstance(r, Reply) and r.ok and isinstance(r.json, dict):
            gh, go = r.json.get("github", True), r.json.get("google", True)
            self.b_github.set_sensitive(bool(gh))
            self.b_github.set_label("GitHub" if gh else "GitHub (bientôt)")
            self.b_google.set_visible(bool(go))
            self.b_github.set_visible(bool(gh) or nd.is_c54x(nd.current()))
            for w in self.g_signup:
                w.set_visible(bool(r.json.get("mail", True)))

    def note(self, t):
        self.l_note.set_label(t)

    def saved(self, d):
        v = (d or {}).get("session", "")
        if len(v.split("|")) != 3:
            return False
        store.set(g_s2=v, login=v.split("|")[0])
        self.e_pass.set_text("")
        self.note("")
        self.show_page()
        self.toast.add_toast(Adw.Toast(title="Connecté à " + nom()))
        return True

    def login(self):
        u, p = self.e_user.get_text().strip(), self.e_pass.get_text()
        n = nd.current()
        if not n.get("auth"):
            return self.login_basic(u, p)
        if not u or not p:
            return self.note("Il faut l'identifiant et le mot de passe (reçus par mail).")
        self.note("Connexion…")

        def done(r):
            if isinstance(r, Reply) and r.code == 200 and isinstance(r.json, dict) and r.json.get("ok") and self.saved(r.json):
                return
            code = r.code if isinstance(r, Reply) else -1
            self.note({401: "Identifiant ou mot de passe incorrect.", 429: "Trop d'essais : attendez un quart d'heure.",
                       -1: "%s ne répond pas : vérifiez la connexion." % nom()}
                      .get(code, "La connexion a échoué (%s)." % code))
        in_thread(lambda: auth("api/login", {"user": u, "password": p}), done)

    def login_basic(self, u, p):
        """A node without the sign-in of c54x.org: its reverse proxy's login (HTTP Basic), or none."""
        n = nd.current()
        b = nd.basic(u, p) if u else None
        self.note("Connexion à %s…" % nom())

        def done(r):
            if isinstance(r, Reply) and r.ok:
                store.set(basic=b, login=u or None, ouvert=not b)
                self.e_pass.set_text("")
                self.note("")
                self.toast.add_toast(Adw.Toast(title="Connecté à " + nom()))
                return self.show_page()
            code = r.code if isinstance(r, Reply) else -1
            self.note({401: "Identifiant ou mot de passe refusé par le nœud.",
                       -1: "%s ne répond pas : vérifiez l'adresse et le réseau." % nom()}
                      .get(code, "Le nœud répond %s sur %sms." % (code, n["api"])))

        def ask():
            saved = store.get("basic")
            store.of()["basic"] = b
            try:
                return api("ms", None, 8)
            finally:
                store.of()["basic"] = saved
        in_thread(ask, done)

    def signup(self):
        e = self.e_mail.get_text().strip().lower()
        if "@" not in e or "." not in e.split("@")[-1]:
            return self.note("Cette adresse e-mail ne semble pas valide.")
        self.note("Envoi…")

        def done(r):
            code = r.code if isinstance(r, Reply) else -1
            if code == 200 and isinstance(r.json, dict) and r.json.get("ok"):
                self.e_user.set_text(e)
                store.set(login=e)
                return self.note("✉  Identifiant et mot de passe envoyés à %s (regardez aussi dans les spams). "
                                 "Saisissez le mot de passe ci-dessus." % e)
            self.note({400: "Cette adresse n'est pas acceptée.", 429: "Trop de mails demandés : réessayez dans un quart d'heure.",
                       502: "Le mail n'a pas pu partir. Réessayez plus tard, ou utilisez Google.",
                       503: "L'inscription par mail ouvre très bientôt : en attendant, Google ou GitHub.",
                       -1: nom() + " ne répond pas : vérifiez la connexion Internet."}
                      .get(code, "L'inscription a échoué (%s)." % code))
        in_thread(lambda: auth("api/signup", {"email": e}), done)

    def oauth(self, provider):
        v = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
        ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        store.set(verifier=v, verifier_at=time.time())
        Gtk.UriLauncher.new("%sapp?provider=%s&challenge=%s" % (nd.current()["auth"], provider, ch)).launch(self, None, None)
        self.note("Connexion %s dans le navigateur… elle revient ici d'elle-même (lien c54x://)."
                  % ("Google" if provider == "google" else "GitHub"))

    def handle_uri(self, uri):
        """c54x://auth?code=K, c54x://login?jeton=J|u=LOGIN, https://c54x.org/app/login?..."""
        if not uri:
            return
        u = urllib.parse.urlparse(uri)
        q = urllib.parse.parse_qs(u.query)
        if u.scheme in ("sms", "smsto"):                  # sms:NUMBER[?body=TEXT]: the SMS of the node
            num = urllib.parse.unquote(u.path or u.netloc).split(",")[0]
            self.stack.set_visible_child_name("msgs")
            self.open_conv(num)
            if q.get("body"):
                self.e_text.set_text(q["body"][0])
            return
        if u.scheme == "tel":                             # tel:NUMBER: the keypad
            self.stack.set_visible_child_name("calls")
            self.e_number.set_text("".join(c for c in urllib.parse.unquote(u.path) if c in "0123456789+*#"))
            return
        n = nd.current()
        node_host = urllib.parse.urlparse(n.get("url") or "").netloc
        is_login = (u.scheme == "c54x" and u.netloc == "login") or \
                   (u.scheme in ("http", "https") and u.netloc in ("c54x.org", node_host)
                    and "/app/login" in u.path)
        if is_login and q.get("jeton"):
            j = q["jeton"][0].strip()
            self.note("Connexion à c54x.org…")

            def done(r):
                if isinstance(r, Reply) and r.code == 200 and isinstance(r.json, dict) and r.json.get("ok") and self.saved(r.json):
                    return
                code = r.code if isinstance(r, Reply) else -1
                self.note({400: "Ce lien a expiré ou a déjà servi : affichez-en un nouveau dans la console (il vaut 2 minutes).",
                           -1: "%s ne répond pas." % nom()}.get(code, "La connexion a échoué (%s)." % code))
            in_thread(lambda: auth("api/jeton", {"jeton": j}), done)
        elif u.scheme == "c54x" and u.netloc == "auth" and q.get("code"):
            v = store.get("verifier")
            fresh = time.time() - float(store.get("verifier_at", 0)) < 15 * 60
            store.set(verifier=None, verifier_at=None)
            if not v or not fresh:
                return self.note("Connexion expirée : recommencez.")
            self.note("Connexion…")
            code = q["code"][0]

            def done(r):
                if isinstance(r, Reply) and r.code == 200 and isinstance(r.json, dict) and r.json.get("ok") and self.saved(r.json):
                    return
                self.note(nom() + " ne répond pas." if not isinstance(r, Reply) or r.code == -1 else "Connexion expirée : recommencez.")
            in_thread(lambda: auth("api/exchange", {"code": code, "verifier": v}), done)
        elif is_login and q.get("u"):
            self.e_user.set_text(q["u"][0].strip()[:254])
            self.e_pass.grab_focus()
            self.note("Identifiant : %s — saisissez le mot de passe reçu par mail." % q["u"][0].strip())
        else:
            self.note("Ce lien n'est pas celui de %s." % nom())
        self.e_link.set_text("")

    def sign_out(self):
        v = store.session()
        a = nd.current().get("auth")
        store.set(g_s2=None, basic=None, ouvert=None)
        if v and a:
            def out():
                req = urllib.request.Request(a + "signout", headers={"User-Agent": UA, "Cookie": "g_s2=" + v})
                try:
                    OPENER.open(req, timeout=8)
                except Exception:  # noqa: BLE001
                    pass
            in_thread(out)
        self.ms, self.messages, self.moi, self.appel, self.avec = None, [], "", "", ""
        self.first, self.recus_vus = True, -1
        self.show_page()

    # ── the phone ────────────────────────────────────────────────────────────
    def build_phone(self):
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        self.stack = Adw.ViewStack()
        sw = Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        hb.set_title_widget(sw)
        menu = Gio.Menu()
        menu.append("Nœud…", "app.noeud")
        menu.append("Ouvrir la console web", "app.site")
        menu.append("Effacer les conversations", "app.wipe")
        menu.append("Se déconnecter", "app.signout")
        menu.append("À propos", "app.about")
        hb.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu))
        tv.add_top_bar(hb)
        bottom = Adw.ViewSwitcherBar(stack=self.stack, reveal=True)
        tv.add_bottom_bar(bottom)
        tv.set_content(self.stack)

        # Clavier
        sc = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        clamp = Adw.Clamp(maximum_size=460, margin_top=10, margin_bottom=10, margin_start=12, margin_end=12)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        clamp.set_child(box)
        sc.set_child(clamp)
        mrow = Gtk.Box(spacing=8)
        self.b_mobile = Gtk.Button(label="Lancer mon mobile", hexpand=True, css_classes=["pill"])
        self.b_mobile.connect("clicked", lambda *_: self.mobile_tap())
        self.spin = Gtk.Spinner()
        mrow.append(self.b_mobile)
        mrow.append(self.spin)
        box.append(mrow)
        self.l_head = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, css_classes=["caption", "dim-label"])
        box.append(self.l_head)

        self.callbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["c54x-call"], visible=False)
        self.l_call = Gtk.Label(css_classes=["title-3"], wrap=True, justify=Gtk.Justification.CENTER)
        self.l_sound = Gtk.Label(css_classes=["caption"])
        crow = Gtk.Box(spacing=8, homogeneous=True)
        self.b_answer = Gtk.Button(label="Décrocher", css_classes=["suggested-action", "pill"])
        self.b_answer.connect("clicked", lambda *_: self.answer())
        self.b_hang = Gtk.Button(label="Raccrocher", css_classes=["destructive-action", "pill"])
        self.b_hang.connect("clicked", lambda *_: self.hangup())
        self.b_mute = Gtk.ToggleButton(label="Muet", css_classes=["pill"])
        self.b_mute.connect("toggled", lambda b: subprocess.run(
            ["pactl", "set-source-mute", "@DEFAULT_SOURCE@", "1" if b.get_active() else "0"],
            stderr=subprocess.DEVNULL, check=False))
        for w in (self.b_answer, self.b_hang, self.b_mute):
            crow.append(w)
        self.callbox.append(self.l_call)
        self.callbox.append(self.l_sound)
        self.callbox.append(crow)
        box.append(self.callbox)

        self.e_number = Gtk.Entry(placeholder_text="Numéro", input_purpose=Gtk.InputPurpose.PHONE,
                                  xalign=0.5, css_classes=["c54x-number"])
        self.e_number.connect("activate", lambda *_: self.dial(self.e_number.get_text()))
        box.append(self.e_number)
        grid = Gtk.Grid(row_spacing=6, column_spacing=6, column_homogeneous=True)
        for i, k in enumerate("123456789*0#"):
            b = Gtk.Button(label=k, css_classes=["c54x-key", "flat"])
            b.connect("clicked", lambda _b, k=k: self.key(k))
            grid.attach(b, i % 3, i // 3, 1, 1)
        box.append(grid)
        drow = Gtk.Box(spacing=8)
        b = Gtk.Button(label="Appeler", hexpand=True, css_classes=["suggested-action", "pill"])
        b.connect("clicked", lambda *_: self.dial(self.e_number.get_text()))
        bk = Gtk.Button(icon_name="edit-clear-symbolic", css_classes=["circular"])
        bk.connect("clicked", lambda *_: self.e_number.set_text(self.e_number.get_text()[:-1]))
        drow.append(b)
        drow.append(bk)
        box.append(drow)
        self.l_note2 = Gtk.Label(wrap=True, css_classes=["caption"])
        box.append(self.l_note2)
        box.append(Gtk.Label(label="Journal", xalign=0, css_classes=["heading"]))
        self.l_journal = Gtk.Label(xalign=0, wrap=True, selectable=True, css_classes=["caption", "dim-label"])
        self.l_journal.set_label(store.get("journal", ""))
        box.append(self.l_journal)
        p = self.stack.add_titled(sc, "calls", "Clavier")
        p.set_icon_name("call-start-symbolic")

        # SMS
        self.sms_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        lst = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=10, margin_start=12, margin_end=12)
        nrow = Gtk.Box(spacing=6)
        self.e_new = Gtk.Entry(placeholder_text="Nouveau message : numéro", hexpand=True,
                               input_purpose=Gtk.InputPurpose.PHONE)
        self.e_new.connect("activate", lambda *_: self.open_conv(self.e_new.get_text().strip()))
        bn = Gtk.Button(icon_name="mail-message-new-symbolic")
        bn.connect("clicked", lambda *_: self.open_conv(self.e_new.get_text().strip()))
        nrow.append(self.e_new)
        nrow.append(bn)
        lst.append(nrow)
        sc2 = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.lb_convs = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        self.lb_convs.set_placeholder(Gtk.Label(label="Aucune conversation", css_classes=["dim-label"], margin_top=20))
        sc2.set_child(self.lb_convs)
        lst.append(sc2)
        self.sms_stack.add_named(lst, "list")

        conv = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=6, margin_start=8, margin_end=8,
                       margin_bottom=8)
        top = Gtk.Box(spacing=6)
        back = Gtk.Button(icon_name="go-previous-symbolic", css_classes=["flat"])
        back.connect("clicked", lambda *_: self.close_conv())
        self.l_conv = Gtk.Label(css_classes=["heading"], hexpand=True, xalign=0)
        callb = Gtk.Button(icon_name="call-start-symbolic", css_classes=["flat"])
        callb.connect("clicked", lambda *_: (self.stack.set_visible_child_name("calls"), self.dial(self.avec)))
        top.append(back)
        top.append(self.l_conv)
        top.append(callb)
        conv.append(top)
        self.sc_msgs = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.box_msgs = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.sc_msgs.set_child(self.box_msgs)
        conv.append(self.sc_msgs)
        srow = Gtk.Box(spacing=6)
        self.e_text = Gtk.Entry(placeholder_text="Message", hexpand=True)
        self.e_text.connect("activate", lambda *_: self.send())
        bs = Gtk.Button(icon_name="mail-send-symbolic", css_classes=["suggested-action"])
        bs.connect("clicked", lambda *_: self.send())
        srow.append(self.e_text)
        srow.append(bs)
        conv.append(srow)
        self.sms_stack.add_named(conv, "conv")
        self.p_sms = self.stack.add_titled(self.sms_stack, "msgs", "SMS")
        self.p_sms.set_icon_name("mail-unread-symbolic")
        self.stack.connect("notify::visible-child-name", lambda *_: self.draw_badge())
        return tv

    def show_page(self):
        n = nd.current()
        if not n.get("choisi"):
            return self.ask_node()
        self.refresh_login()
        if store.signed_in():
            self.outer.set_visible_child_name("phone")
            self.draw()
            self.start()
        else:
            self.outer.set_visible_child_name("login")

    # ── polling ──────────────────────────────────────────────────────────────
    def start(self):
        if self.running:
            return
        self.running = True
        threading.Thread(target=self.poll, daemon=True).start()

    def poll(self):
        ms_at = 0.0
        while self.running:
            store.reload_if_changed()
            if store.signed_in():
                r = api("sms", None, 8)
                GLib.idle_add(self.got_sms, r)
                now = time.monotonic()
                if now - ms_at > (2.5 if (self.starting() or self.busy) else 6):
                    ms_at = now
                    GLib.idle_add(self.got_ms, api("ms", None, 8))
            else:
                GLib.idle_add(self.show_page)
            time.sleep(1 if self.appel else 2)

    def refresh_ms(self):
        in_thread(lambda: api("ms", None, 8), self.got_ms)

    def got_ms(self, r):
        if isinstance(r, Reply) and r.ok and isinstance(r.json, dict):
            self.ms, self.read_err = r.json, ""
        elif isinstance(r, Reply):
            self.read_err = r.why(nom())
            if r.sign_in and not store.signed_in():
                self.show_page()
        self.draw_head()
        return False

    def got_sms(self, r):
        d = r.json if isinstance(r, Reply) and r.ok else None
        if not isinstance(d, dict) or "messages" not in d:
            self.read_err = r.why(nom()) if isinstance(r, Reply) else nom() + " injoignable"
            self.draw_head()
            return False
        m = d.get("messages") or []
        self.moi = d.get("moi", self.moi) or self.moi
        if self.read_err:
            self.read_err = ""
            self.draw_head()
        recus = [o for o in m if o.get("sens") == "recu"]
        lus = store.get("lus")
        if self.first and lus is None:              # first run: what is there counts as read
            lus = {}
            for o in recus:
                lus[o.get("num", "")] = lus.get(o.get("num", ""), 0) + 1
            store.set(lus=lus)
        self.first = False
        self.recus_vus = len(recus)
        changed = m != self.messages
        self.messages = m
        self.set_appel(d.get("appel", "") or "")
        if changed:
            self.draw_sms()
        self.draw_badge()
        return False

    # ── call state ───────────────────────────────────────────────────────────
    def set_appel(self, e):
        if e == self.appel:
            return self.draw_call()
        was, self.appel = self.appel, e
        if e in INCOMING:                       # GNOME Calls rings (c54x-modem): here, the journal
            self.journal("Appel entrant")
        if e == "ACTIVE":
            self.appel_debut = time.monotonic()
            self.journal("En communication" + (" avec " + self.appel_vers if self.appel_vers else ""))
        if not e:
            if was == "ACTIVE":
                self.journal("Fin de l'appel (%s)" % self.dur())
            elif was in INCOMING:
                self.journal("Appel manqué ou refusé")
            self.appel_vers, self.appel_debut = "", 0.0
        self.draw_call()

    def dur(self):
        if not self.appel_debut:
            return "0:00"
        s = int(time.monotonic() - self.appel_debut)
        return "%d:%02d" % (s // 60, s % 60)

    def journal(self, t):
        line = time.strftime("%d/%m %H:%M") + "  " + t
        j = [x for x in ([line] + (store.get("journal", "") or "").split("\n")) if x.strip()][:30]
        store.set(journal="\n".join(j))
        self.l_journal.set_label("\n".join(j))

    def sound_note(self, t):
        self.sound = t
        self.l_sound.set_label(t)
        return False

    # ── the mobile ───────────────────────────────────────────────────────────
    def miens(self):
        return [m for m in ((self.ms or {}).get("miens") or []) if isinstance(m, dict)]

    def mine(self):
        m = self.miens()
        return next((x for x in m if x.get("banc")), m[0] if m else None)

    def up(self):
        return (self.mine() or {}).get("etat") == "en marche"

    def starting(self):
        return any(str(m.get("etat", "")).startswith("demarr") for m in self.miens())

    def numero(self):
        return (self.ms or {}).get("numero") or self.moi

    def who(self):
        d = self.ms or {}
        nom = "admin" if d.get("admin") else (d.get("nom") or store.email().split("@")[0])
        return " · ".join(x for x in (nom, self.numero()) if x) or "compte"

    def ms_action(self, body, wait):
        self.busy, self.ms_err = wait, ""
        self.draw_head()

        def done(r):
            self.busy = ""
            if not r.ok:
                self.ms_err = r.why()
            else:
                d = r.json if isinstance(r.json, dict) else {}
                if d.get("erreur"):
                    self.ms_err = d["erreur"]
                elif d.get("info"):
                    self.say(d["info"])
            self.draw_head()
            self.refresh_ms()
        in_thread(lambda: api("ms", body, 20), done)

    def mobile_tap(self):
        d = self.ms
        if d is None:
            return self.refresh_ms()
        admin = d.get("admin")
        acts = []
        for m in self.miens():
            n, banc = m.get("n"), m.get("banc")
            nom = "le téléphone du banc" if banc else ("l'instance %s" % n if admin else "mon mobile")
            if not banc or m.get("etat") == "en marche" or admin:
                acts.append(("Relancer " + nom + (" (le banc continue)" if banc else ""),
                             {"action": "relancer", "n": n}, "Relance de %s…" % nom))
            if not banc:
                acts.append(("Arrêter " + nom, {"action": "arreter", "n": n}, "Arrêt…"))
        if d.get("peut"):
            acts.append(("Lancer un autre mobile" if admin else "Lancer mon mobile",
                         {"action": "lancer"}, "Démarrage… (une minute)"))
        if not admin and not self.miens() and d.get("peut"):
            a = acts[-1]
            return self.ms_action(a[1], a[2])
        if not acts:
            self.ms_err = d.get("pourquoi") or "rien à faire pour l'instant"
            return self.draw_head()
        dlg = Adw.AlertDialog(heading="Mon mobile" + (" · " + self.numero() if self.numero() else ""))
        dlg.add_response("cancel", "Annuler")
        for i, a in enumerate(acts):
            dlg.add_response(str(i), a[0])
        dlg.set_response_appearance("cancel", Adw.ResponseAppearance.DEFAULT)

        def resp(_d, rid):
            if rid != "cancel":
                a = acts[int(rid)]
                self.ms_action(a[1], a[2])
        dlg.connect("response", resp)
        dlg.present(self)

    # ── calls ────────────────────────────────────────────────────────────────
    def say(self, t):
        self.l_note2.set_label(t or "")

    def key(self, k):
        self.e_number.set_text(self.e_number.get_text() + k)

    def call_api(self, body, done=None):
        def fin(r):
            err = None
            if not r.ok:
                err = r.why()
            elif isinstance(r.json, dict) and r.json.get("erreur"):
                err = r.json["erreur"]
            self.say(err or "")
            if done:
                done(err)
        in_thread(lambda: api("appel", body, 20), fin)

    def dial(self, n):
        v = "".join(c for c in (n or "") if c in "0123456789+*#")
        if not v:
            return self.say("Tapez un numéro")
        if not self.up():
            return self.say("Lancez d'abord votre mobile (bouton en haut)")
        self.appel_vers = v
        self.journal("Appel vers " + v)
        self.say("Appel de %s…" % v)
        self.draw_call()

        def done(err):
            if err:
                self.journal("Appel refusé : " + err)
                self.appel_vers = ""
                self.draw_call()
        self.call_api({"action": "appeler", "vers": v}, done)

    def answer(self):
        self.call_api({"action": "decrocher"})

    def hangup(self):
        def done(_e):
            if not self.appel:
                self.appel_vers = ""
                self.draw_call()
        self.call_api({"action": "raccrocher"}, done)

    # ── SMS ──────────────────────────────────────────────────────────────────
    def open_conv(self, num):
        num = "".join(c for c in (num or "") if c in "0123456789+*#")
        if not num:
            return
        self.avec = num
        self.e_new.set_text("")
        self.sms_stack.set_visible_child_name("conv")
        self.draw_sms()
        self.e_text.grab_focus()

    def close_conv(self):
        self.avec = ""
        self.sms_stack.set_visible_child_name("list")
        self.draw_sms()

    def send(self):
        t = self.e_text.get_text().strip()
        if not t or not self.avec:
            return
        to = self.avec

        def done(r):
            if not r.ok or (isinstance(r.json, dict) and r.json.get("erreur")):
                return self.toast.add_toast(Adw.Toast(title=r.why()))
            self.e_text.set_text("")
            if isinstance(r.json, dict) and isinstance(r.json.get("messages"), list):
                self.messages = r.json["messages"]
                self.draw_sms()
            self.toast.add_toast(Adw.Toast(title="Remis à votre mobile à " + time.strftime("%H:%M")))
        in_thread(lambda: api("sms", {"vers": to, "texte": t}, 20), done)

    def wipe(self):
        dlg = Adw.AlertDialog(heading="Tout effacer ?",
                              body="Effacer toutes les conversations et le journal des appels de votre mobile ?")
        dlg.add_response("cancel", "Annuler")
        dlg.add_response("ok", "Effacer")
        dlg.set_response_appearance("ok", Adw.ResponseAppearance.DESTRUCTIVE)

        def resp(_d, rid):
            if rid != "ok":
                return
            store.set(journal=None)
            self.l_journal.set_label("")

            def done(r):
                if r.ok:
                    self.messages = (r.json or {}).get("messages") or []
                    self.recus_vus = 0
                    store.set(lus=None)
                    self.close_conv()
                self.toast.add_toast(Adw.Toast(title="Conversations effacées" if r.ok else r.why()))
            in_thread(lambda: api("sms", {"vider": True}, 20), done)
        dlg.connect("response", resp)
        dlg.present(self)

    def unread(self):
        lus = store.get("lus") or {}
        n = 0
        cnt = {}
        for o in self.messages:
            if o.get("sens") == "recu":
                cnt[o.get("num", "")] = cnt.get(o.get("num", ""), 0) + 1
        for k, v in cnt.items():
            n += max(0, v - int(lus.get(k, 0)))
        return n

    def mark_read(self, num):
        lus = dict(store.get("lus") or {})
        c = sum(1 for o in self.messages if o.get("sens") == "recu" and o.get("num") == num)
        if lus.get(num) != c:
            lus[num] = c
            store.set(lus=lus)

    # ── drawing ──────────────────────────────────────────────────────────────
    def draw(self):
        self.draw_head()
        self.draw_call()
        self.draw_sms()
        self.draw_badge()

    def draw_head(self):
        b = self.b_mobile
        for c in ("c54x-up", "c54x-err", "suggested-action"):
            b.remove_css_class(c)
        self.spin.set_spinning(bool(self.busy) or self.starting())
        m = self.mine()
        if self.busy:
            b.set_label(self.busy)
        elif self.ms_err:
            b.set_label("Mon mobile : " + self.ms_err)
            b.add_css_class("c54x-err")
        elif m and m.get("etat") == "en marche":
            b.set_label("Mon mobile · " + (self.numero() or "en marche"))
            b.add_css_class("c54x-up")
        elif m:
            b.set_label("Mon mobile : " + str(m.get("etat", "?")))
        else:
            b.set_label("Lancer mon mobile")
            b.add_css_class("suggested-action")
        lines = [store.email()]
        if self.ms and self.ms.get("admin"):
            lines.append("administrateur du banc")
        if self.read_err:
            lines.append(self.read_err)
        elif self.ms and not self.miens() and not self.ms.get("peut") and self.ms.get("pourquoi"):
            lines.append(self.ms["pourquoi"])
        self.l_head.set_label("\n".join(x for x in lines if x))
        return False

    def draw_call(self):
        e = self.appel
        on = bool(e) or bool(self.appel_vers)
        self.callbox.set_visible(on)
        if not on:
            self.b_mute.set_active(False)
            return False
        txt = CALL_TEXT.get(e, e or "Appel…")
        if e == "ACTIVE":
            txt += " · " + self.dur()
        if self.appel_vers:
            txt += "\n" + self.appel_vers
        self.l_call.set_label(txt)
        self.l_sound.set_label(self.sound)
        self.b_answer.set_visible(e in INCOMING)
        self.b_mute.set_visible(e == "ACTIVE")
        return False

    def draw_badge(self):
        n = self.unread()
        if self.avec and self.stack.get_visible_child_name() == "msgs" and self.is_active():
            self.mark_read(self.avec)
            n = self.unread()
        self.p_sms.set_badge_number(n)
        self.p_sms.set_needs_attention(n > 0)
        return False

    def draw_sms(self):
        if self.avec:
            self.l_conv.set_label(self.avec)
            c = self.box_msgs.get_first_child()
            while c:
                nx = c.get_next_sibling()
                self.box_msgs.remove(c)
                c = nx
            for o in self.messages:
                if o.get("num") != self.avec:
                    continue
                out = o.get("sens") != "recu"
                t = o.get("t")
                when = time.strftime("%d/%m %H:%M", time.localtime(t)) if isinstance(t, (int, float)) else ""
                lab = Gtk.Label(label=o.get("texte", ""), wrap=True, selectable=True, xalign=0,
                                css_classes=["c54x-bubble-out" if out else "c54x-bubble-in"])
                lab.set_halign(Gtk.Align.END if out else Gtk.Align.START)
                lab.set_max_width_chars(34)
                self.box_msgs.append(lab)
                if when:
                    self.box_msgs.append(Gtk.Label(label=when, css_classes=["caption", "dim-label"],
                                                   halign=Gtk.Align.END if out else Gtk.Align.START))
            adj = self.sc_msgs.get_vadjustment()
            GLib.timeout_add(50, lambda: (adj.set_value(adj.get_upper()), False)[1])
            self.mark_read(self.avec)
        # the list of conversations, latest first
        last = {}
        for o in self.messages:
            last[o.get("num", "")] = o
        lus = store.get("lus") or {}
        self.lb_convs.remove_all()
        for num, o in sorted(last.items(), key=lambda kv: kv[1].get("t") or 0, reverse=True):
            recus = sum(1 for x in self.messages if x.get("sens") == "recu" and x.get("num") == num)
            nl = max(0, recus - int(lus.get(num, 0)))
            row = Adw.ActionRow(title=num + (" (%d)" % nl if nl else ""), subtitle=(o.get("texte") or "")[:80],
                                activatable=True)
            row.connect("activated", lambda _r, n=num: self.open_conv(n))
            self.lb_convs.append(row)
        return False

    def on_close(self, *_):
        self.running = False
        return False


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.win = None
        for name, fn in (("site", lambda *_: Gtk.UriLauncher.new(
                              (SITE if nd.is_c54x(nd.current()) else nd.current()["api"][:-4]) + "/").launch(self.win, None, None)),
                         ("noeud", lambda *_: self.win and self.win.ask_node()),
                         ("wipe", lambda *_: self.win and self.win.wipe()),
                         ("signout", lambda *_: self.win and self.win.sign_out()),
                         ("about", lambda *_: self.about()),
                         ("activate", lambda *_: self.activate())):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", fn)
            self.add_action(a)

    def do_activate(self):
        if not self.win:
            self.win = Window(self)
        self.win.present()

    def do_open(self, files, n, hint):
        self.do_activate()
        for f in files:
            self.win.handle_uri(f.get_uri())

    def about(self):
        Adw.AboutDialog(application_name="Téléphone c54x", application_icon=APP_ID, version=VERSION,
                        website=SITE, comments="Appels et SMS de votre mobile sur le banc, par " + nom(),
                        license_type=Gtk.License.MIT_X11).present(self.win)


if __name__ == "__main__":
    sys.exit(App().run(sys.argv))
