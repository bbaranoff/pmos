# pmos - make install: the osmo-pmos commands in BINDIR (symbolic links to this tree)
BINDIR ?= /usr/local/bin
CMDS := osmo-pmos osmo-pmos-build osmo-pmos-install osmo-pmos-qemu osmo-pmos-setup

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
