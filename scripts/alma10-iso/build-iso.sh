#!/usr/bin/env bash
# Build an unattended AlmaLinux 10 install stick from the official ISO and one
# host config file (created with homeserver-config.sh).
#
#   build-iso.sh <host>.yml <AlmaLinux-10.x-x86_64_v2-minimal.iso> [-w /dev/sdX] [-o out.iso] [--keep-iso]
#   build-iso.sh --ks-only <host>.yml [-o ks.cfg]     render the kickstart only
#   build-iso.sh --wipe /dev/sdX                      overwrite a used stick
#
#   -w <dev>     write the ISO to this USB stick (whole disk, e.g. /dev/sdb);
#                the ISO file is deleted afterwards unless --keep-iso
#   -o <file>    output file (default: alma10-<host>-auto.iso / ks.cfg)
#
# The config (with all secrets) and, if it is encrypted, its password file
# <host>.yml.key are embedded in the kickstart inside the ISO.
# The installer wipes it from the stick at the end of the install, the first
# boot removes the copies on the server. Keep the config in your password
# manager.
#
# Requires: sudo apt install xorriso isomd5sum mtools python3-yaml ansible-core
set -euo pipefail
trap 'rc=$?; echo "ERROR: line $LINENO: $BASH_COMMAND (exit $rc)" >&2' ERR
export PATH="$PATH:/usr/sbin:/sbin"

HERE="$(cd "$(dirname "$0")" && pwd)"
usage() { sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-2}"; }
die() { echo "ERROR: $*" >&2; exit 1; }

check_stick() {
  [[ -b "$1" ]] || die "not a block device: $1"
  [[ "$(lsblk -dno TYPE "$1")" == disk ]] || die "$1 is not a whole disk (do not give a partition)"
  [[ "$(lsblk -dno TRAN "$1")" == usb ]] || die "$1 is not a USB device"
}
confirm_stick() {
  echo
  lsblk -o NAME,SIZE,TRAN,MODEL,LABEL,MOUNTPOINT "$1"
  read -rp "ALL data on $1 will be erased. Type '$1' to confirm: " a
  [[ "$a" == "$1" ]] || die "aborted"
  for part in $(lsblk -lnpo NAME "$1" | tail -n +2); do sudo umount "$part" 2>/dev/null || true; done
}

CONF="" SRC_ISO="" OUT="" DEV="" KS_ONLY=0 KEEP_ISO=0 WIPE=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -o) OUT="${2:?}"; shift 2 ;;
    -w) DEV="${2:?}"; shift 2 ;;
    --keep-iso) KEEP_ISO=1; shift ;;
    --ks-only) KS_ONLY=1; shift ;;
    --wipe) WIPE="${2:?}"; shift 2 ;;
    -h|--help) usage 0 ;;
    -*) usage ;;
    *) if [[ -z "$CONF" ]]; then CONF="$1"; else SRC_ISO="$1"; fi; shift ;;
  esac
done

# ---------------------------------------------------------------- --wipe
if [[ -n "$WIPE" ]]; then
  check_stick "$WIPE"
  confirm_stick "$WIPE"
  # The config sits in the ISO image (first ~2 GB); zero 4 GB to be safe.
  sudo dd if=/dev/zero of="$WIPE" bs=4M count=1024 status=progress conv=fsync 2>&1 || true
  sudo wipefs -a "$WIPE" >/dev/null 2>&1 || true
  echo "==> $WIPE overwritten. Format it as you like."
  exit 0
fi

[[ -n "$CONF" ]] || usage
[[ -f "$CONF" ]] || die "config not found: $CONF"
need=(python3)
[[ $KS_ONLY -eq 1 ]] || need+=(xorriso implantisomd5 mcopy)
for cmd in "${need[@]}"; do
  command -v "$cmd" >/dev/null || die "missing: $cmd (sudo apt install xorriso isomd5sum mtools python3-yaml)"
done
python3 -c 'import yaml' 2>/dev/null || die "missing: PyYAML (sudo apt install python3-yaml)"

if [[ $KS_ONLY -eq 0 ]]; then
  [[ -n "$SRC_ISO" ]] || usage
  [[ -f "$SRC_ISO" ]] || die "ISO not found: $SRC_ISO"
  # e.g. OptiPlex 3000 TC (Celeron N5105 / Pentium N6005) lacks AVX2 -> x86-64-v2 build
  if [[ "$(basename "$SRC_ISO")" != *x86_64_v2* ]]; then
    echo "WARNING: the file name does not contain 'x86_64_v2'. The plain x86_64 ISO"
    echo "         does not boot on CPUs without AVX2 (e.g. OptiPlex 3000 TC)."
    read -rp "Continue anyway? [y/N] " a; [[ "$a" == [yYjJ] ]] || exit 1
  fi
  [[ -z "$DEV" ]] || check_stick "$DEV"
fi

PLAIN_CONF() { python3 "$HERE/../config_file.py" cat "$CONF"; }
HOST="$(PLAIN_CONF | python3 -c 'import sys,yaml; print((yaml.safe_load(sys.stdin) or {}).get("install_hostname",""))')"
[[ -n "$HOST" ]] || die "install_hostname missing in $CONF — create it with homeserver-config.sh"

# Work dir next to the script: the extracted ISO (~1.5 GB) should not go to a RAM /tmp
WORK="$(mktemp -d -p "$HERE" .work-XXXXXX)"
chmod 700 "$WORK"
trap 'rm -rf "$WORK"' EXIT

render_ks() { # render_ks <volid> <out>
  python3 - "$CONF" "$HERE/ks.cfg.tmpl" "$HERE/homeserver-firstboot.sh" "$1" "$2" "$HERE/.." <<'PY'
import base64, os, re, secrets, sys, yaml
conf_path, tmpl_path, fb_path, volid, out_path, scripts = sys.argv[1:7]
sys.path.insert(0, scripts)
import config_file
raw = open(conf_path, "rb").read()
try:
    c = yaml.safe_load(config_file.read(conf_path)) or {}
except config_file.ConfigError as error:
    sys.exit(f"ERROR: {error}")
key = b""
if config_file.is_encrypted(conf_path):
    with open(config_file.key_file(os.path.abspath(conf_path)), "rb") as handle:
        key = handle.read()
else:
    print("WARNING: the config file is not encrypted; homeserver-config.sh encrypts it.", file=sys.stderr)

def check(key, pattern, default=None):
    v = c.get(key, default)
    v = "" if v is None else str(v)
    if not re.fullmatch(pattern, v):
        sys.exit(f"ERROR: invalid value for {key} in {conf_path}: {v!r}")
    return v

host   = check("install_hostname", r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
user   = check("install_user", r"[a-z_][a-z0-9_-]{0,30}")
if user == "root":
    sys.exit("ERROR: install_user must not be root (homeserver.sh refuses root)")
model  = check("install_model", r"-|[A-Za-z0-9][A-Za-z0-9 ._-]{2,}", "-")
for k in ("caddy_domain", "caddy_acme_token", "smtp_username", "smtp_password", "home_server_release"):
    if not c.get(k) and not (k == "caddy_acme_token" and c.get("caddy_acme_credentials")):
        sys.exit(f"ERROR: {k} missing in {conf_path} — run homeserver-config.sh {conf_path}")

net = f"network --device=link --activate --onboot=yes --hostname={host}"
if check("install_network", r"dhcp|static", "dhcp") == "dhcp":
    net += " --bootproto=dhcp"
else:
    ipv4 = r"(\d{1,3}\.){3}\d{1,3}"
    net += (f" --bootproto=static --ip={check('install_ip', ipv4)} --netmask={check('install_netmask', ipv4)}"
            f" --gateway={check('install_gateway', ipv4)} --nameserver={check('install_dns', ipv4)}")

values = {
    "TOKEN": secrets.token_hex(16), "VOLID": volid, "HOST": host, "USER": user,
    "PWHASH": check("install_password_hash", r"\$6\$[./A-Za-z0-9$=]+"),
    "SSH_PUBKEY": check("install_ssh_pubkey", r'(ssh-ed25519|ssh-rsa|ecdsa-\S+|sk-\S+) [A-Za-z0-9+/=]+( [^"\n]*)?'),
    "LOCALE": check("install_locale", r"[A-Za-z]{2}_[A-Z]{2}\.UTF-8", "de_DE.UTF-8"),
    "KEYMAP": check("install_keymap", r"[a-z]{2}( \([a-z_]+\))?", "de"),
    "TIMEZONE": check("install_timezone", r"[A-Za-z_]+(/[A-Za-z_+-]+)*", "Europe/Berlin"),
    "DISK": check("install_disk", r"auto|nvme\d+n\d+|mmcblk\d+|sd[a-z]|vd[a-z]", "auto"),
    "SWAP_MB": check("install_swap_mb", r"[1-9]\d{2,5}", "4096"),
    "MODEL": "" if model == "-" else model, "NETWORK": net,
    "CONFIG_B64": base64.encodebytes(raw).decode().rstrip("\n"),
    "KEY_B64": base64.encodebytes(key).decode().rstrip("\n"),
    "RELEASE": check("home_server_release", r"[A-Za-z0-9._/-]+"),
    "FIRSTBOOT": open(fb_path).read().rstrip("\n"),
}
text = re.sub(r"@([A-Z0-9_]+)@", lambda m: values[m.group(1)], open(tmpl_path).read())
fd = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    f.write(text)
PY
  if command -v ksvalidator >/dev/null; then ksvalidator -v RHEL10 "$2"; fi
}

if [[ $KS_ONLY -eq 1 ]]; then
  OUT="${OUT:-ks.cfg}"
  render_ks "ISO-LABEL" "$OUT"
  echo "==> Done: $OUT (contains secrets — delete it when no longer needed)"
  exit 0
fi

# ---------------------------------------------------------------- build ISO
OUT="${OUT:-alma10-$HOST-auto.iso}"
[[ "$(realpath -m "$OUT")" != "$(realpath "$SRC_ISO")" ]] || die "output must not be the source ISO"

echo "==> SHA-256 of the source ISO (compare with AlmaLinux's CHECKSUM file):"
sha256sum "$SRC_ISO"

echo "==> Reading boot options of the original"
# xorriso returns an error code here because of the hidden EFI copy; the output is complete anyway
{ xorriso -indev "$SRC_ISO" -report_el_torito as_mkisofs 2>/dev/null || true; } \
  | sed '/^-eltorito-alt-boot/,$d' >"$WORK/bootopts.txt"
sed 's/^/    /' "$WORK/bootopts.txt"
grep -q -- "^-b '/images/eltorito.img'" "$WORK/bootopts.txt" || die "unexpected boot options in the source ISO"
esp="$(sed -n 's/^-efi-boot-part --interval:local_fs:\([0-9]*\)d-\([0-9]*\)d::.*/\1 \2/p' "$WORK/bootopts.txt")"
[[ -n "$esp" ]] || die "EFI partition not found in the source ISO"
VOLID="$(sed -n "s/^-V '\(.*\)'\$/\1/p" "$WORK/bootopts.txt")"
[[ -n "$VOLID" ]] || die "ISO label not found"
# The EFI partition is replaced by a file below, so drop the original's option
eval "bootopts=($(grep -v '^-efi-boot-part' "$WORK/bootopts.txt" | tr '\n' ' '))"

echo "==> Rendering kickstart"
render_ks "$VOLID" "$WORK/ks.cfg"

# Not a separate OEMDRV partition on the stick: Anaconda then holds the whole
# stick as install medium and cannot open the partition ("Can't open blockdev").
echo "==> Extracting ISO"
xorriso -osirrox on -indev "$SRC_ISO" -extract / "$WORK/iso" >/dev/null 2>"$WORK/xorriso.log" \
  || { cat "$WORK/xorriso.log" >&2; die "extract failed"; }
chmod -R u+w "$WORK/iso"
install -m 644 "$WORK/ks.cfg" "$WORK/iso/ks.cfg"
rm -f "$WORK/ks.cfg"

echo "==> Patching boot entries (inst.ks=hd:LABEL=$VOLID:/ks.cfg)"
read -r esp_start esp_end <<<"$esp"
mkdir -p "$WORK/iso/images"
dd if="$SRC_ISO" of="$WORK/iso/images/efiboot.img" bs=512 skip="$esp_start" \
   count=$((esp_end - esp_start + 1)) status=none
grub_cfgs=()
for f in EFI/BOOT/grub.cfg boot/grub2/grub.cfg; do
  [[ -f "$WORK/iso/$f" ]] && grub_cfgs+=("$WORK/iso/$f")
done
export MTOOLS_SKIP_CHECK=1
if mcopy -n -i "$WORK/iso/images/efiboot.img" ::/EFI/BOOT/grub.cfg "$WORK/esp-grub.cfg" 2>/dev/null; then
  grub_cfgs+=("$WORK/esp-grub.cfg")
fi
python3 - "$VOLID" "${grub_cfgs[@]}" <<'PY2'
import re, sys
volid, files = sys.argv[1], sys.argv[2:]
total = 0
for f in files:
    t = open(f).read()
    t, n = re.subn(r"^(\s*linux(?:efi)?\s+\S+.*inst\.stage2=\S+.*?)\s*$",
                   lambda m: m.group(1) if "inst.ks=" in m.group(1)
                   else m.group(1) + f" inst.ks=hd:LABEL={volid}:/ks.cfg",
                   t, flags=re.M)
    t = re.sub(r'^\s*set\s+default=.*$', 'set default="0"', t, flags=re.M)
    t = re.sub(r'^\s*set\s+timeout=.*$', 'set timeout=5', t, flags=re.M)
    # grub reads these when the menu is shown, i.e. after the whole file ran —
    # appending guarantees they win over whatever the stock config sets.
    t = t.rstrip("\n") + '\n\n# autostart (build-iso.sh)\nset timeout_style=menu\nset timeout=5\nset default="0"\n'
    open(f, "w").write(t)
    print(f"    {f.split('/.work-')[-1]}: {n} entries")
    total += n
if total == 0:
    sys.exit("ERROR: no boot entry with inst.stage2= found")
PY2
[[ -f "$WORK/esp-grub.cfg" ]] && mcopy -o -i "$WORK/iso/images/efiboot.img" "$WORK/esp-grub.cfg" ::/EFI/BOOT/grub.cfg
grep -m1 -E '^\s*linux' "${grub_cfgs[0]}" | sed 's/^\s*/    example: /'

echo "==> Writing ISO: $OUT"
rm -f "$OUT"
( umask 077
  xorriso -as mkisofs -o "$OUT" -R -J -joliet-long -iso-level 3 \
    "${bootopts[@]}" \
    -eltorito-alt-boot -e images/efiboot.img -no-emul-boot \
    -efi-boot-part --efi-boot-image \
    "$WORK/iso" >/dev/null 2>"$WORK/xorriso.log" ) \
  || { cat "$WORK/xorriso.log" >&2; die "xorriso failed"; }
[[ -s "$OUT" ]] || { cat "$WORK/xorriso.log" >&2; die "no ISO written"; }
rm -rf "$WORK/iso"

echo "==> Checking the partition table of the new ISO"
xorriso -indev "$OUT" -report_system_area plain >"$WORK/sa.txt" 2>&1 || true
grep -E '^GPT (partname local|start and size)' "$WORK/sa.txt" | sed 's/^/    /' || true
grep -q 'EFI boot partition' "$WORK/sa.txt" \
  || { sed 's/^/    /' "$WORK/sa.txt" >&2; cat "$WORK/xorriso.log" >&2; die "EFI partition missing in the new ISO"; }

echo "==> Re-implanting the media-test checksum"
implantisomd5 --force "$OUT" >/dev/null

if [[ -z "$DEV" ]]; then
  echo "==> Done: $OUT"
  echo "    It CONTAINS SECRETS. Write it to a stick and delete it:"
  echo "    sudo dd if=$OUT of=/dev/sdX bs=4M status=progress conv=fsync && shred -u $OUT"
  exit 0
fi

confirm_stick "$DEV"
sudo dd if="$OUT" of="$DEV" bs=4M status=progress conv=fsync
sudo partprobe "$DEV" 2>/dev/null || true
sudo udevadm settle
lsblk -lno LABEL "$DEV" | grep -qxF "$VOLID" || die "label $VOLID not found on $DEV — do not use this stick"
if [[ $KEEP_ISO -eq 0 ]]; then
  rm -f "$OUT"
  echo "==> $OUT deleted (contains secrets)"
fi
echo "==> Done: stick $DEV (label $VOLID). Boot the server from it — the install"
echo "    runs unattended and powers off; remove the stick and power on again."
