#!/bin/bash
# tests/boot-test.sh ISO [OUTDIR] — boot the live ISO in QEMU and check that the G-OS
# desktop really appears (niri + wallpaper on screen), not just a text console.
# Uses KVM when available. Exit 0 = desktop seen. Screenshots + serial log land in OUTDIR.
set -uo pipefail
iso=$(readlink -f "$1"); out=$(readlink -f "${2:-boot-test-out}")
mkdir -p "$out/boot"
label=$(blkid -o value -s LABEL "$iso" 2>/dev/null || isoinfo -d -i "$iso" | sed -n 's/^Volume id: //p')
bsdtar -xf "$iso" -C "$out/boot" arch/boot/x86_64/vmlinuz-linux arch/boot/x86_64/initramfs-linux.img
accel=tcg; [[ -w /dev/kvm ]] && accel=kvm
limit=${BOOT_TIMEOUT:-$([[ $accel == kvm ]] && echo 300 || echo 1500)}
echo "label=$label accel=$accel timeout=${limit}s"
qemu-system-x86_64 -machine q35 -accel "$accel" -cpu max -smp 4 -m 6G \
    -kernel "$out/boot/arch/boot/x86_64/vmlinuz-linux" -initrd "$out/boot/arch/boot/x86_64/initramfs-linux.img" \
    -append "archisobasedir=arch archisolabel=$label console=tty0 console=ttyS0,115200 gos.diag" \
    -drive file="$iso",media=cdrom,readonly=on -device virtio-vga -display none \
    -netdev user,id=n0 -device virtio-net,netdev=n0 \
    -chardev "socket,id=s0,path=$out/serial.sock,server=on,wait=off,logfile=$out/serial.log" -serial chardev:s0 -monitor unix:"$out/mon.sock",server,nowait &
qpid=$!
trap 'kill $qpid 2>/dev/null' EXIT
start=$(date +%s); n=0
while (( $(date +%s) - start < limit )); do
    sleep 20; n=$((n + 1))
    shot="$out/screen-$(printf %03d $n).ppm"
    echo "screendump $shot" | socat - unix-connect:"$out/mon.sock" >/dev/null 2>&1
    sleep 2
    [[ -s $shot ]] || continue
    # share of "wallpaper purple" pixels on screen
    ratio=$(python3 - "$shot" <<'PY'
import sys
data = open(sys.argv[1], "rb").read()
# binary PPM: P6\n<w> <h>\n<max>\n<pixels>
parts = data.split(b"\n", 3)
w, h = map(int, parts[1].split()); px = parts[3]
n = hits = 0
for i in range(0, len(px) - 2, 3 * 37):
    r, g, b = px[i], px[i + 1], px[i + 2]
    n += 1
    if b > r > g and b - g > 12 and r + g + b > 25:
        hits += 1
print(f"{hits / max(n, 1):.3f}")
PY
)
    echo "t=$(( $(date +%s) - start ))s purple=$ratio"
    if python3 -c "import sys; sys.exit(0 if float('$ratio') > 0.30 else 1)"; then
        echo "PASS: desktop with G-OS wallpaper is on screen"
        cp "$shot" "$out/desktop.ppm"
        for _ in $(seq 1 15); do grep -aq "GOS-DIAG-END" "$out/serial.log" && break; sleep 10; done
        sed -n '/=====GOS-DIAG-BEGIN=====/,/== eglinfo/p' "$out/serial.log" | tr -d '\r'
        exit 0
    fi
done
echo "FAIL: no desktop after ${limit}s"
echo "---- diagnostics (gos-diag.service, printed on the serial console) ----"
for _ in $(seq 1 30); do grep -aq "GOS-DIAG-END" "$out/serial.log" && break; sleep 10; done
sed -n '/=====GOS-DIAG-BEGIN=====/,/=====GOS-DIAG-END=====/p' "$out/serial.log" | sed 's/\x1b\[[0-9;?]*[A-Za-z]//g' | tr -d '\r'
exit 1
