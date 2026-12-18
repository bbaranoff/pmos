# =============================================================================
# c54x_noeud - THE NODE THE WHOLE TELEPHONE OF THE PI GOES THROUGH, shared by
# c54x-tel (the window: choice of the node, sign-in, SMS) and c54x-modem (the
# « modem » GNOME Calls dials with, and the sound of the calls).
#
# ONE CHOICE for the whole phone: c54x.org (default) or the address of the
# user's own node (IP or name, optional port, http or https), made on the
# first launch of c54x-tel, changeable in its menu, or preset by
#   rpi-install.sh --noeud http://IP:PORT     (-> /etc/c54x/noeud)
#   ~/.config/c54x-tel/noeud.json             {"url", "api", "auth", "choisi"}   (the user's choice, wins)
# The way is the same everywhere: the HTTP(S) API of the web console (osmo-web)
#   <api>ms  <api>sms  <api>appel  <api>son  <api>son-ws  (<api>mobile-vty)
# c54x.org: api = https://m.c54x.org/web/api/, sign-in = https://c54x.org/web/_auth/
# (Cloudflare Worker: login / password, Google, GitHub, console QR link).
# Own node: <url>/web/api/ (a node made like c54x.org) or <url>/api/ (osmo-web
# alone), found by asking /api/etat; its sign-in, if it has one, at
# <url>/web/_auth/ (same protocol), else a login / password sent as HTTP Basic
# (a reverse proxy in front of osmo-web), or nothing (osmo-web on the LAN).
# NO SIP: everything goes over this API (SIP is closed on c54x.org).
# Sessions are kept per node in ~/.config/c54x-tel/session.json (0600).
# =============================================================================
import base64
import json
import os
import socket
import ssl
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

VERSION = "0.3.0"
UA = "c54x-tel-pmOS/" + VERSION
SITE = "https://c54x.org"
C54X = {"url": "https://c54x.org", "api": "https://m.c54x.org/web/api/", "auth": SITE + "/web/_auth/",
        "nom": "c54x.org"}
SYS_CONF = "/etc/c54x/noeud"
CONF = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "c54x-tel")
NOEUD = os.path.join(CONF, "noeud.json")
STATE = os.path.join(CONF, "session.json")


def _write(path, d):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.replace(tmp, path)


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


# ── which node ───────────────────────────────────────────────────────────────
def normalise(url):
    """'192.168.1.5:8089', 'http://x/web/', 'c54x.org' -> 'http://192.168.1.5:8089', 'http://x/web', ''
    ('' = c54x.org). Raises ValueError if it is not an address."""
    u = (url or "").strip()
    if not u:
        return ""
    if "://" not in u:
        u = "http://" + u
    p = urllib.parse.urlparse(u)
    if p.scheme not in ("http", "https") or not p.hostname or any(c in u for c in " \"'<>\\"):
        raise ValueError("adresse invalide : " + url)
    if p.hostname.lower() in ("c54x.org", "www.c54x.org", "m.c54x.org"):
        return ""
    return "%s://%s%s" % (p.scheme, p.netloc, p.path.rstrip("/"))


# [0.3] THE PI'S OWN NODE (c54x-noeud-pi): the bench runs on this Pi and its
# osmo-web listens on 127.0.0.1:8080 only (nothing leaves the Pi, no SIP).
LOCAL = "http://127.0.0.1:8080"
LOCAL_MARK = ("/usr/bin/osmo-web", "/etc/c54x/noeud-local")


def local_node():
    """LOCAL when this Pi carries its own node (package c54x-noeud-pi), else ''."""
    return LOCAL if any(os.path.exists(f) for f in LOCAL_MARK) else ""


def is_c54x(n):
    return not n or n.get("url") in ("", C54X["url"])


def key(n):
    return "c54x.org" if is_c54x(n) else n["url"]


def system_default():
    try:
        with open(SYS_CONF, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def current():
    """The node in use: the user's choice, else the one rpi-install.sh preset, else c54x.org.
    ('choisi': False when nobody chose yet: c54x-tel then asks)."""
    d = _read(NOEUD)
    if d.get("url") is not None and d.get("api"):
        n = dict(d)
    else:
        s = system_default()
        try:
            s = normalise(s)
        except ValueError:
            s = ""
        n = dict(C54X) if not s else {"url": s, "api": s + "/web/api/", "auth": s + "/web/_auth/", "nom": host_of(s)}
        n["choisi"] = bool(s)
    if is_c54x(n):
        n.update(C54X)
    return n


def host_of(url):
    p = urllib.parse.urlparse(url)
    return p.netloc + (p.path if p.path not in ("", "/") else "")


def probe(url):
    """Where the API and the sign-in of this node are: {"url","api","auth"|None,"nom","joint": bool, "info"}."""
    url = normalise(url)
    if not url:
        return dict(C54X, joint=True, info="")
    p = urllib.parse.urlparse(url).path
    bases = [url] if p else [url + "/web", url]
    found, info = None, "le nœud ne répond pas"
    for b in bases:
        r = http(b + "/api/etat", timeout=6, noeud=None)
        if r.code == 200 and isinstance(r.json, dict):
            found = b
            break
        if r.code in (301, 302, 303, 401, 403):       # behind a sign-in: it is there
            found = b
            break
        if r.code != -1:
            info = "le nœud répond HTTP %d sur %s/api/etat" % (r.code, b)
    b = found or bases[0]
    auth = None
    a = http(b + "/_auth/api/config", timeout=6, noeud=None)
    if a.code == 200 and isinstance(a.json, dict):
        auth = b + "/_auth/"
    return {"url": url, "api": b + "/api/", "auth": auth, "nom": host_of(url), "joint": bool(found),
            "info": "" if found else info, "config": a.json if auth else None}


def choose(n):
    """The user's choice, for the whole phone (c54x-tel, c54x-modem, GNOME Calls)."""
    d = {k: n.get(k) for k in ("url", "api", "auth", "nom")}
    d["choisi"] = True
    _write(NOEUD, d)


# ── sessions, per node ───────────────────────────────────────────────────────
class Store:
    """session.json: {"noeuds": {key: {"g_s2", "login", "basic", "lus", "journal", "verifier"...}}}"""
    def __init__(self):
        self.d = _read(STATE)
        if "g_s2" in self.d or "login" in self.d:                  # 0.1: one session, c54x.org's
            old = {k: v for k, v in self.d.items() if k != "noeuds"}
            self.d = {"noeuds": {"c54x.org": old}}
        self.d.setdefault("noeuds", {})
        self.mtime = self._mt()

    def _mt(self):
        try:
            return os.stat(STATE).st_mtime
        except OSError:
            return 0

    def reload_if_changed(self):
        if self._mt() != self.mtime:
            self.__init__()

    def save(self):
        _write(STATE, self.d)
        self.mtime = self._mt()

    def of(self, n=None):
        return self.d["noeuds"].setdefault(key(n or current()), {})

    def get(self, k, default=None, n=None):
        return self.of(n).get(k, default)

    def set(self, n=None, **kw):
        s = self.of(n)
        for k, v in kw.items():
            if v is None:
                s.pop(k, None)
            else:
                s[k] = v
        self.save()

    def session(self, n=None):
        """« address|expiry ms|signature », valid one more minute at least."""
        v = self.get("g_s2", "", n) or ""
        parts = v.split("|")
        if len(parts) != 3:
            return None
        try:
            exp = int(parts[1])
        except ValueError:
            return None
        return v if exp > time.time() * 1000 + 60_000 else None

    def email(self, n=None):
        s = self.session(n)
        return s.split("|")[0] if s else (self.get("login", "", n) or "")

    def signed_in(self, n=None):
        """Can this node be asked: a session, HTTP Basic credentials, or a node that asks nothing."""
        n = n or current()
        return bool(self.session(n) or self.get("basic", None, n) or self.get("ouvert", False, n))


store = Store()


# ── HTTP ─────────────────────────────────────────────────────────────────────
class Reply:
    def __init__(self, code, text):
        self.code, self.text = code, text
        try:
            self.json = json.loads(text) if text else None
        except ValueError:
            self.json = None

    @property
    def ok(self):
        return 200 <= self.code < 300

    @property
    def sign_in(self):
        return self.code == 401 or 300 <= self.code < 400

    def why(self, nom="le nœud"):
        d = self.json if isinstance(self.json, dict) else {}
        e = d.get("erreur") or ""
        if e:
            return e
        if self.code == -1:
            return "%s injoignable" % nom
        if self.sign_in:
            return "%s demande la connexion" % nom
        if self.code == 403:
            return "réservé à l'administrateur du banc"
        return "%s répond HTTP %d" % (nom, self.code)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


OPENER = urllib.request.build_opener(_NoRedirect)


def headers(n, with_cookie=True):
    h = {"User-Agent": UA}
    if not with_cookie or n is None:
        return h
    s = store.session(n)
    h["Cookie"] = ("g_s2=%s; g_vis=1" % s) if s else "g_vis=1"
    b = store.get("basic", None, n)
    if b:
        h["Authorization"] = "Basic " + b
    return h


def http(url, body=None, timeout=10, noeud=None, with_cookie=True):
    h = headers(noeud, with_cookie)
    h["Accept"] = "application/json"
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=h, method="POST" if data is not None else "GET")
    try:
        with OPENER.open(req, timeout=timeout) as r:
            return Reply(r.status, r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        try:
            t = e.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            t = ""
        return Reply(e.code, t)
    except Exception:  # noqa: BLE001
        return Reply(-1, "")


def api(path, body=None, timeout=10, n=None):
    n = n or current()
    return http(n["api"] + path, body, timeout, noeud=n)


def auth(path, body=None, n=None):
    n = n or current()
    if not n.get("auth"):
        return Reply(404, "")
    return http(n["auth"] + path, body, 20, noeud=n, with_cookie=False)


def basic(user, password):
    return base64.b64encode(("%s:%s" % (user, password)).encode()).decode()


# ── the sound of a call: <api>son-ws (one WebSocket, both ways) <-> PulseAudio
class WebSocket:
    """A small RFC 6455 client (binary frames), enough for /api/son-ws."""
    def __init__(self, url, hdrs, timeout=10):
        u = urllib.parse.urlparse(url)
        port = u.port or (443 if u.scheme == "https" else 80)
        s = socket.create_connection((u.hostname, port), timeout=timeout)
        if u.scheme == "https":
            s = ssl.create_default_context().wrap_socket(s, server_hostname=u.hostname)
        k = base64.b64encode(os.urandom(16)).decode()
        req = ["GET %s HTTP/1.1" % ((u.path or "/") + ("?" + u.query if u.query else "")),
               "Host: %s" % u.netloc, "Upgrade: websocket", "Connection: Upgrade",
               "Sec-WebSocket-Key: %s" % k, "Sec-WebSocket-Version: 13"]
        req += ["%s: %s" % kv for kv in hdrs.items()]
        s.sendall(("\r\n".join(req) + "\r\n\r\n").encode())
        self.f = s.makefile("rb")
        line = self.f.readline().decode("latin-1")
        code = int(line.split()[1]) if len(line.split()) > 1 else 0
        while self.f.readline() not in (b"\r\n", b"\n", b""):
            pass
        if code != 101:
            s.close()
            raise OSError("son-ws : HTTP %d" % code)
        s.settimeout(None)
        self.s, self.lock, self.closed = s, threading.Lock(), False

    def send(self, data, op=2):
        n = len(data)
        h = bytes([0x80 | op])
        h += bytes([0x80 | n]) if n < 126 else struct.pack("!BH", 0x80 | 126, n) if n < 65536 else \
            struct.pack("!BQ", 0x80 | 127, n)
        m = os.urandom(4)
        body = (int.from_bytes(data, "little") ^ int.from_bytes(m * (n // 4 + 1), "little")
                & ((1 << (8 * n)) - 1)).to_bytes(n, "little") if n else b""
        with self.lock:
            self.s.sendall(h + m + body)

    def recv(self):
        """The next binary / text payload, None once closed."""
        while True:
            h = self.f.read(2)
            if len(h) < 2:
                return None
            op, n = h[0] & 0x0F, h[1] & 0x7F
            if n == 126:
                n = struct.unpack("!H", self.f.read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self.f.read(8))[0]
            if h[1] & 0x80:
                mk = self.f.read(4)
                d = bytes(b ^ mk[i & 3] for i, b in enumerate(self.f.read(n)))
            else:
                d = self.f.read(n)
            if op == 8:
                return None
            if op == 9:
                self.send(d, 10)
                continue
            if op in (0, 1, 2):
                return d

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self.send(struct.pack("!H", 1000), 8)
        except OSError:
            pass
        try:
            self.s.shutdown(socket.SHUT_RDWR)
            self.s.close()
        except OSError:
            pass


class CallAudio:
    """The sound of the mobile's call <-> the speaker and microphone of the Pi (PulseAudio, or
    PipeWire's pulse server), as a phone stream (media.role=phone: callaudiod routes it,
    GNOME Calls' mute mutes the microphone it records from). WebSocket first, else the
    older HTTP pair (GET <api>son, POST <api>son {"pcm"})."""
    def __init__(self, say=lambda t: None):
        self.say = say
        self.on = False
        self.gen = 0
        self.procs = []
        self.ws = None
        self.n = None

    def start(self, n=None):
        if self.on:
            return
        self.on, self.n = True, (n or current())
        self.gen += 1
        g = self.gen
        self.say("son : connexion…")
        threading.Thread(target=self._run, args=(g,), daemon=True).start()

    def stop(self):
        if not self.on:
            return
        self.on = False
        self.gen += 1
        if self.ws:
            self.ws.close()
            self.ws = None
        for p in self.procs:
            try:
                p.kill()
            except Exception:  # noqa: BLE001
                pass
        self.procs = []
        self.say("")

    def alive(self, g):
        return self.on and self.gen == g

    def _pipe(self, mode):
        import shutil
        if shutil.which("pacat"):
            cmd = ["pacat", "--playback" if mode == "playback" else "--record", "--raw", "--rate=8000",
                   "--channels=1", "--format=s16le", "--latency-msec=100", "--property=media.role=phone",
                   "--client-name=c54x"]
        elif shutil.which("pw-cat"):
            cmd = ["pw-cat", "--" + mode, "--rate", "8000", "--channels", "1", "--format", "s16",
                   "--media-role", "Communication", "-"]
        else:
            raise OSError("ni pacat ni pw-cat (paquet pulseaudio-utils)")
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE if mode == "playback" else subprocess.DEVNULL,
                             stdout=subprocess.PIPE if mode == "record" else subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        self.procs.append(p)
        return p

    def _run(self, g):
        try:
            out, rec = self._pipe("playback"), self._pipe("record")
        except OSError as e:
            self.say("son : %s" % e)
            return
        tries = 0
        while self.alive(g):
            try:
                ws = WebSocket(self.n["api"] + "son-ws", headers(self.n))
            except OSError as e:
                tries += 1
                if tries >= 2:          # the node has no WebSocket (or refuses it): the HTTP pair
                    self.say("son : HTTP (%s)" % e)
                    return self._http(g, out, rec)
                time.sleep(1)
                continue
            self.ws = ws
            self.say("son : en ligne")
            up = threading.Thread(target=self._mic_ws, args=(g, ws, rec), daemon=True)
            up.start()
            while self.alive(g):
                try:
                    b = ws.recv()
                except (OSError, ValueError, struct.error):
                    b = None
                if b is None:
                    break
                try:
                    out.stdin.write(b)
                    out.stdin.flush()
                except OSError:
                    break
            ws.close()
            if self.alive(g):
                self.say("son : reconnexion")
                time.sleep(1)

    def _mic_ws(self, g, ws, rec):
        while self.alive(g) and not ws.closed:
            b = rec.stdout.read(640)           # 40 ms
            if not b:
                return
            try:
                ws.send(b)
            except OSError:
                return

    def _http(self, g, out, rec):
        def mic():
            while self.alive(g):
                buf = b""
                while len(buf) < 3200 and self.alive(g):
                    b = rec.stdout.read(3200 - len(buf))
                    if not b:
                        return
                    buf += b
                r = api("son", {"pcm": base64.b64encode(buf).decode()}, 4, self.n)
                if r.code == 409 and "micro" in r.why():
                    return
        threading.Thread(target=mic, daemon=True).start()
        while self.alive(g):
            req = urllib.request.Request(self.n["api"] + "son", headers=headers(self.n))
            try:
                with OPENER.open(req, timeout=10) as r:
                    self.say("son : en ligne (HTTP)")
                    while self.alive(g):
                        b = r.read(1600)
                        if not b:
                            break
                        out.stdin.write(b)
                        out.stdin.flush()
            except urllib.error.HTTPError as e:
                self.say("son : HTTP %d" % e.code)
                if e.code in (401, 403) or 300 <= e.code < 400:
                    return
                time.sleep(2)
            except Exception as e:  # noqa: BLE001
                if self.alive(g):
                    self.say("son : reconnexion (%s)" % type(e).__name__)
                    time.sleep(2)
