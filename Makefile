# pmos - make install: the osmo-pmos commands in BINDIR (symbolic links to this tree)
BINDIR ?= /usr/local/bin
CMDS := osmo-pmos osmo-pmos-build osmo-pmos-install osmo-pmos-qemu osmo-pmos-setup osmo-pmos-rpi osmo-pmos-opi5max

.PHONY: install uninstall check
install:
	install -d $(BINDIR)
	chmod 755 tools/*.sh packaging/*.sh
	for c in $(CMDS); do ln -sfn $(CURDIR)/tools/$$c.sh $(BINDIR)/$$c; done
	@echo "pmos : $(CMDS) -> $(BINDIR)"

# removes only the links that point into this tree
uninstall:
	for c in $(CMDS); do \
	  case "$$(readlink $(BINDIR)/$$c)" in $(CURDIR)/*) unlink $(BINDIR)/$$c ;; esac; done

check:
	for f in tools/*.sh packaging/*.sh; do bash -n $$f || exit 1; done
	@echo "syntaxe : ok"

# make deb: the package osmo-banc-pmos into dist/ (Ubuntu 24.04; needs dpkg-dev and debhelper).
# Built in a copy: nothing is left beside the repository. -d: nothing is compiled, no build-essential needed.
.PHONY: deb
deb:
	@command -v dpkg-buildpackage >/dev/null || { echo "sudo apt install dpkg-dev debhelper"; exit 1; }
	@D="$$(mktemp -d)" && mkdir "$$D/src" \
	  && tar --exclude=./dist --exclude=./.git -cf - . | tar -C "$$D/src" -xf - \
	  && (cd "$$D/src" && dpkg-buildpackage -us -uc -b -d >"$$D/build.log" 2>&1 || { tail -20 "$$D/build.log"; exit 1; }) \
	  && mkdir -p dist && cp "$$D"/osmo-banc-pmos_*.deb dist/ && rm -r "$$D"
	@ls -1 dist/osmo-banc-pmos_*.deb
