#!/usr/bin/env python3
# =============================================================================
# osmo-pmos-kconfig.py - THE KERNEL OF THE RELEASE, ON ANOTHER ARCHITECTURE.
#
# The bench phone's kernel is linux-postmarketos-stable rebuilt with our
# options (PPP...). Its exact config is in the GitHub release « pmos-image »
# of bbaranoff/osmo-operator (osmo-build-pmos-kernel_<branch>_amd64.deb ->
# the apk -> /boot/config). It is x86_64: it cannot be used as is on the
# Raspberry Pi 4 (aarch64). So:
#   OURS   = what the release config changes in pmaports' config-stable.x86_64
#            (same pkgver), minus the toolchain / x86-only symbols;
#   target = config-stable.aarch64 of the same pmaports + OURS + the fragments
#            given (rpi4-kernel-e3372h.config), in that order (merge_config).
#
#   osmo-pmos-kconfig.py RELEASE_CONFIG BASE_X86_64 TARGET_AARCH64 [FRAGMENT...]
# TARGET is rewritten in place; a report goes to stderr (one line per option).
# =============================================================================
import re
import sys

SKIP = re.compile(r"^CONFIG_(CC_|RUSTC_|LD_|AS_|PAHOLE_|GCC_|CLANG_|X86|BINDGEN_|TOOLS_SUPPORT_)")
LINE = re.compile(r"^(?:(CONFIG_[A-Za-z0-9_]+)=(.*)|# (CONFIG_[A-Za-z0-9_]+) is not set)$")


def parse(path):
    d = {}
    for ln in open(path, encoding="utf-8"):
        m = LINE.match(ln.rstrip("\n"))
        if m:
            if m.group(1):
                d[m.group(1)] = m.group(2)
            else:
                d[m.group(3)] = "n"
    return d


def fmt(k, v):
    return "# %s is not set" % k if v == "n" else "%s=%s" % (k, v)


def main(a):
    if len(a) < 3:
        sys.exit(__doc__ or "usage: RELEASE BASE TARGET [FRAGMENT...]")
    rel, base, target = parse(a[0]), parse(a[1]), a[2]
    ours = {k: v for k, v in rel.items()
            if base.get(k, "n") != v and not SKIP.match(k)}
    # « is not set » kept too (PPP_MPPE, PPPOE...): new symbols that come
    # with PPP, written down rather than left to the defaults of the build
    want = [("release", k, v) for k, v in sorted(ours.items())]
    for frag in a[3:]:
        for k, v in parse(frag).items():
            want.append((frag.rsplit("/", 1)[-1], k, v))
    lines = open(target, encoding="utf-8").read().split("\n")
    idx = {}
    for i, ln in enumerate(lines):
        m = LINE.match(ln)
        if m:
            idx[m.group(1) or m.group(3)] = i
    for src, k, v in want:
        new = fmt(k, v)
        if k in idx:
            old = lines[idx[k]]
            lines[idx[k]] = new
            state = "=" if old == new else "<- %s" % old
        else:
            lines.append(new)
            idx[k] = len(lines) - 1
            state = "+ (nouveau)"
        print("%-28s %-40s %s" % (src, new, state), file=sys.stderr)
    open(target, "w", encoding="utf-8").write("\n".join(lines))


if __name__ == "__main__":
    main(sys.argv[1:])
