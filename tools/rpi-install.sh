#!/bin/sh
# =============================================================================
# rpi-install.sh - A RASPBERRY PI 4 ALREADY ON postmarketOS (an rpi4-phosh.img
# written earlier) BROUGHT TO THE LEVEL OF THE LATEST IMAGE, without
# re-flashing: our kernel (linux-postmarketos-stable + PPP, E3372h, 3.5" SPI
# TFT ILI9486 / ADS7846), device-osmo-rpi4 (TFT overlay, phoc.ini), osmo-e3372h,
# c54x-site, c54x-tel (with c54x-modem: GNOME Calls calls through the c54x
# node, no SIP). To run ON THE PI:
#
#   wget -qO- https://raw.githubusercontent.com/bbaranoff/pmos/main/tools/rpi-install.sh | sudo sh
#   (curl is not in the image: wget is busybox's; curl -fsSL works the same)
#   ... | sudo sh -s -- --noeud http://IP:PORT      the phone goes through THIS node
#                                                    (default: c54x.org; changeable
#                                                    in Téléphone c54x, menu « Nœud… »)
#   ... | sudo sh -s -- --noeud local   the Pi's OWN node (c54x-noeud-pi, v2:
#                                    osmo-web on 127.0.0.1:8080; once, then:
#                                    sudo c54x-noeud preparer)
#   ... | sudo sh -s -- --sans-noeud     without the Pi's own GSM node (v1)
#   ... | sudo sh -s -- --sans-autologin   phrog's PIN screen at boot (default:
#                                    the Phosh session opens by itself)
#   ... | sudo sh -s -- --hdmi       HDMI screen only (default: the 3.5" TFT,
#                                    HDMI off; osmo-rpi4-ecran tft|hdmi later)
#
# It downloads rpi4-apks.tar from the « pmos-image » release of
# bbaranoff/osmo-operator (built by tools/osmo-pmos-rpi.sh), checks its sha256,
# trusts the public key the packages are signed with (the one the image
# already carries), installs them with apk, refreshes /boot (Image, dtb,
# overlay) and asks for a reboot. Idempotent: run again, nothing changes.
# No secret here. OSMO_RPI_URL for another address.
# =============================================================================
set -eu

NOEUD=""
SANS_NOEUD=0
ECRAN=tft
AUTOLOGIN=on
while [ $# -gt 0 ]; do
	case "$1" in
		--noeud|--node) [ $# -ge 2 ] || { echo "--noeud : il faut une adresse (http://IP:PORT)" >&2; exit 1; }
			NOEUD="$2"; shift 2 ;;
		--noeud=*|--node=*) NOEUD="${1#*=}"; shift ;;
		--sans-noeud) SANS_NOEUD=1; shift ;;
		--hdmi) ECRAN=hdmi; shift ;;
		--tft) ECRAN=tft; shift ;;
		--sans-autologin) AUTOLOGIN=off; shift ;;
		--autologin) AUTOLOGIN=on; shift ;;
		-h|--help) sed -n '2,24p' "$0" 2>/dev/null || true; exit 0 ;;
		*) echo "option inconnue : $1 (--noeud ADRESSE|local, --sans-noeud, --tft, --hdmi, --sans-autologin)" >&2; exit 1 ;;
	esac
done
[ "$NOEUD" = local ] && NOEUD=http://127.0.0.1:8080

URL="${OSMO_RPI_URL:-https://github.com/bbaranoff/osmo-operator/releases/download/pmos-image}"
TAR=rpi4-apks.tar
DIR=/var/cache/osmo-rpi4

dit()    { printf '\033[0;36m->\033[0m %s\n' "$*"; }
bon()    { printf '\033[0;32mOK\033[0m %s\n' "$*"; }
arrete() { printf '\033[0;31mERREUR\033[0m %s\n' "$*" >&2; exit 1; }

# ── where are we ─────────────────────────────────────────────────────────────
[ "$(id -u)" = 0 ] || arrete "a lancer en root : wget -qO- ... | sudo sh"
[ "$(uname -m)" = aarch64 ] || arrete "ce n'est pas un Raspberry Pi 4 en 64 bits (uname -m = $(uname -m))"
. /etc/os-release 2>/dev/null || true
[ "${ID:-}" = postmarketos ] || arrete "ce n'est pas postmarketOS (ID=${ID:-?}) : ecrire d'abord rpi4-phosh.img.xz sur la carte SD"
command -v apk >/dev/null || arrete "apk introuvable"
if ! apk info -e device-osmo-rpi4 >/dev/null 2>&1; then
	arrete "ce postmarketOS n'est pas celui du banc (pas de device-osmo-rpi4) : ecrire rpi4-phosh.img.xz sur la carte SD"
fi
grep -q ' /boot ' /proc/mounts || arrete "/boot n'est pas monte : rien n'est touche"
if [ -n "$NOEUD" ]; then
	# an address, nothing else: [http[s]://]host[:port][/path], no space nor quote
	printf '%s' "$NOEUD" | grep -Eq '^(https?://)?[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?$' \
		|| arrete "--noeud $NOEUD : ce n'est pas une adresse (ex. http://192.168.1.20:8080)"
fi

# ── the packages ─────────────────────────────────────────────────────────────
mkdir -p "$DIR"
cd "$DIR"
get() {
	if command -v curl >/dev/null; then curl -fL --retry 3 -o "$2" "$1"
	else wget -O "$2" "$1"; fi
}
dit "telechargement de $URL/$TAR"
get "$URL/$TAR.sha256" "$TAR.sha256" || arrete "pas de $TAR.sha256 sur la release (reseau ?)"
if [ -f "$TAR" ] && sha256sum -c "$TAR.sha256" >/dev/null 2>&1; then
	bon "$TAR deja la et intact"
else
	get "$URL/$TAR" "$TAR.part" || arrete "telechargement de $TAR impossible"
	mv -f "$TAR.part" "$TAR"
	sha256sum -c "$TAR.sha256" >/dev/null 2>&1 || { rm -f "$TAR"; arrete "sha256 de $TAR faux : fichier abime, relancer"; }
	bon "$TAR telecharge, sha256 verifie"
fi
rm -rf pkgs
mkdir pkgs
tar xf "$TAR" -C pkgs
( cd pkgs && sha256sum -c SHA256SUMS >/dev/null 2>&1 ) || arrete "contenu de $TAR incoherent (SHA256SUMS)"

# the key the packages are signed with (pmbootstrap's, already in the image)
for k in pkgs/*.rsa.pub; do
	[ -f "$k" ] || continue
	if [ ! -f "/etc/apk/keys/$(basename "$k")" ]; then
		install -m644 "$k" /etc/apk/keys/
		bon "cle de signature ajoutee : $(basename "$k")"
	fi
done

# the TFT modules built out of tree for the r0 kernel (put by hand on a first
# Pi): our kernel has them in its tree, these would shadow them
for m in drm_mipi_dbi ili9486 ads7846; do
	for f in /lib/modules/*/extra/$m.ko*; do
		[ -f "$f" ] || continue
		mkdir -p "$DIR/extra-old"
		mv -f "$f" "$DIR/extra-old/"
		bon "module hors arbre $f mis de cote ($DIR/extra-old)"
	done
done
for d in /lib/modules/*/; do
	[ -d "$d" ] && depmod -a "$(basename "$d")" 2>/dev/null || true
done

# the Pi's own GSM node (c54x-noeud-pi and the bench it brings): left out on
# --sans-noeud (a node already installed is not removed)
if [ "$SANS_NOEUD" = 1 ]; then
	for p in c54x-noeud-pi libosmocore libosmo-netif libsmpp34 libosmo-sigtran osmo-stp libosmo-abis \
		osmo-hlr osmo-hlr-libs osmo-mgw osmo-mgw-libs osmo-msc osmo-bsc osmo-bts osmo-sip-connector \
		libosmo-gprs osmo-gapk osmocom-bb-host c54x-exe qosmo osmo-banc-pbx osmo-banc-operator \
		osmo-banc-interface osmo-gtk osmo-all; do
		rm -f pkgs/"$p"-[0-9]*.apk
	done
	bon "sans le noeud GSM du Pi (--sans-noeud)"
fi
dit "installation des paquets (apk)"
apk add --upgrade pkgs/*.apk || arrete "apk add a echoue (voir ci-dessus) : rien n'est casse, relancer apres correction"
bon "paquets installes : $(cd pkgs && ls *.apk | sed 's/\.apk$//' | tr '\n' ' ')"

# a hand-made rule for the E3372h seen as 12d1:14fe: osmo-e3372h has it now
if [ -f /etc/udev/rules.d/41-e3372h-14fe.rules ] && grep -q 14fe /usr/lib/udev/rules.d/40-osmo-e3372h.rules 2>/dev/null; then
	mv -f /etc/udev/rules.d/41-e3372h-14fe.rules /var/cache/osmo-rpi4/41-e3372h-14fe.rules.old
	bon "regle E3372h 14fe : celle du paquet osmo-e3372h (l'ancienne gardee dans /var/cache/osmo-rpi4)"
fi

# ── /boot: the kernel the Pi firmware starts, the dtb, the overlay ──────────
[ -x /usr/libexec/osmo-rpi4-boot ] && /usr/libexec/osmo-rpi4-boot
[ -f /boot/overlays/c54x-tft35.dtbo ] || arrete "overlay /boot/overlays/c54x-tft35.dtbo absent apres l'installation"
# the screen: the TFT (overlay + HDMI off: phoc crashes with both) or HDMI
# alone (--hdmi); config.txt / cmdline.txt edited by hand are kept by apk,
# osmo-rpi4-ecran puts the lines in them
/usr/bin/osmo-rpi4-ecran "$ECRAN" >/dev/null || arrete "osmo-rpi4-ecran $ECRAN a echoue"
bon "$(/usr/bin/osmo-rpi4-autologin "$AUTOLOGIN")"
bon "ecran : $ECRAN ($(grep -o 'video=HDMI-A-1:d' /boot/cmdline.txt >/dev/null && echo 'HDMI coupe' || echo 'HDMI actif'))"
grep -q '^kernel=Image' /boot/config.txt || arrete "/boot/config.txt ne demarre pas /boot/Image : a regarder avant de redemarrer"
xxd -s 56 -l 4 /boot/Image 2>/dev/null | grep -q ARMd || [ "$(dd if=/boot/Image bs=1 skip=56 count=4 2>/dev/null)" = ARMd ] \
	|| arrete "/boot/Image n'est pas un noyau arm64 : ne pas redemarrer, relancer le script"
for d in /lib/modules/*/; do
	[ -d "$d" ] && depmod -a "$(basename "$d")" 2>/dev/null || true
done
m="$(find /lib/modules/ -path '*/kernel/*' -name 'ili9486.ko*' | head -1)"
[ -n "$m" ] || arrete "le noyau installe n'a pas le pilote de l'ecran (ili9486)"
bon "noyau : $(apk info linux-postmarketos-stable 2>/dev/null | head -1 | cut -d' ' -f1)"
bon "ecran TFT 3.5\" : overlay, pilotes ili9486 + ads7846, /etc/phosh/phoc.ini"

# ── the node the whole phone goes through (Calls via c54x-modem, SMS, c54x-tel)
if [ -n "$NOEUD" ]; then
	mkdir -p /etc/c54x
	printf '%s\n' "$NOEUD" > /etc/c54x/noeud.tmp && mv -f /etc/c54x/noeud.tmp /etc/c54x/noeud
	bon "noeud du telephone : $NOEUD (/etc/c54x/noeud)"
	for f in /home/*/.config/c54x-tel/noeud.json; do
		[ -f "$f" ] && echo "   (attention : $f garde le choix fait dans l'appli ; Telephone c54x, menu « Noeud… » pour changer)"
	done
elif [ -f /etc/c54x/noeud ]; then
	bon "noeud du telephone : $(cat /etc/c54x/noeud) (/etc/c54x/noeud)"
else
	bon "noeud du telephone : c54x.org (ou au premier lancement de Telephone c54x)"
fi
sync

echo
echo "Fini. Redemarrer pour prendre le nouveau noyau et l'ecran :   sudo reboot"
echo "Apres le redemarrage : ouvrir « Telephone c54x » (barre du bas), choisir le noeud"
echo "(c54x.org ou le sien) et se connecter ; l'appli Telephone (GNOME Calls) appelle"
echo "alors par ce noeud, et les SMS du noeud arrivent en notification."
echo "Ecran : osmo-rpi4-ecran tft (TFT 3.5\", HDMI coupe) ou osmo-rpi4-ecran hdmi, puis redemarrer."
