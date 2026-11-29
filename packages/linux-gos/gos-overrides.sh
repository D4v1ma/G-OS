# ---------------------------------------------------------------------------
# G-OS overrides, appended to Arch's linux-zen PKGBUILD by build.sh.
# Everything above this line is Arch's packaging (sources, checksums, package
# functions); this only renames the kernel and adjusts its configuration.
# ---------------------------------------------------------------------------
pkgbase=linux-gos
pkgdesc='G-OS kernel: Linux with the zen patch set, tuned for desktop latency and gaming'
url='https://github.com/D4v1ma/G-OS'
pkgname=("$pkgbase" "$pkgbase-headers")      # no -docs: skips the slow htmldocs build

# documentation-only build dependencies are not needed without -docs
_gos_md=()
for _d in "${makedepends[@]}"; do
    case $_d in graphviz|imagemagick|python-sphinx*|python-yaml|texlive-*) ;; *) _gos_md+=("$_d") ;; esac
done
makedepends=("${_gos_md[@]}")

eval "_zen_prepare() $(declare -f prepare | sed 1d)"
prepare() {
    _zen_prepare
    cd "$srcdir/$_srcname"
    echo "==> Applying the G-OS kernel configuration"
    scripts/config \
        `# responsiveness: full preemption, 1000 Hz tick` \
        -e PREEMPT -d PREEMPT_VOLUNTARY -d PREEMPT_NONE -e PREEMPT_DYNAMIC \
        -d HZ_100 -d HZ_250 -d HZ_300 -e HZ_1000 --set-val HZ 1000 \
        `# Wine/Proton NT synchronisation primitives (/dev/ntsync)` \
        -m NTSYNC \
        `# BBR congestion control (lower latency for online games/streaming)` \
        -e TCP_CONG_BBR -d DEFAULT_CUBIC -e DEFAULT_BBR --set-str DEFAULT_TCP_CONG bbr \
        `# huge pages only where apps ask for them (avoids stalls)` \
        -d TRANSPARENT_HUGEPAGE_ALWAYS -e TRANSPARENT_HUGEPAGE_MADVISE \
        `# zen's "optimise harder" (-O3) if the tree offers it` \
        -d CC_OPTIMIZE_FOR_PERFORMANCE -e CC_OPTIMIZE_FOR_PERFORMANCE_O3 \
        `# no debug info: much faster builds and a far smaller package` \
        -d DEBUG_INFO -d DEBUG_INFO_DWARF_TOOLCHAIN_DEFAULT -d DEBUG_INFO_DWARF4 -d DEBUG_INFO_DWARF5 \
        -d DEBUG_INFO_BTF -d DEBUG_INFO_BTF_MODULES -e DEBUG_INFO_NONE \
        --set-str DEFAULT_HOSTNAME g-os
    make olddefconfig
    make -s kernelrelease > version
    echo "==> G-OS kernel release: $(<version)"
    for o in PREEMPT HZ_1000 NTSYNC DEFAULT_BBR DEBUG_INFO_NONE; do
        grep -q "^CONFIG_$o=[ym]" .config && echo "    CONFIG_$o ok" || echo "    CONFIG_$o NOT SET"
    done
}

build() {
    cd "$srcdir/$_srcname"
    make all
    # Arch also generates the BPF CO-RE header from BTF; BTF is off here, so ship an
    # empty one (only BPF tool developers need it; they can use the stock kernel).
    mkdir -p tools/bpf/bpftool && : > tools/bpf/bpftool/vmlinux.h
}

for _p in "${pkgname[@]}"; do
    eval "package_$_p() {
        $(declare -f "_package${_p#$pkgbase}")
        _package${_p#$pkgbase}
    }"
done
