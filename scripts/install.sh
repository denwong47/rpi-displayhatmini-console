#!/usr/bin/env bash
#
# Install (or upgrade) rpi-displayhatmini-console as a systemd service.
# Safe to re-run. Normally invoked through `sudo make install`.

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

NAME=rpi-displayhatmini-console
SERVICE_USER=displayhatmini
VENV="/opt/$NAME/.venv" # Must match ExecStart= in the unit.
ENV_FILE="/etc/default/$NAME"
UNIT_FILE="/etc/systemd/system/$NAME.service"
SYSCTL_FILE="/etc/sysctl.d/60-$NAME.conf"
LGPIO_BIN="$REPO/builders/lgpio/bin"
SPI_DEVICE=/dev/spidev0.1 # The display is on SPI port 0, chip select 1.
BOOT_CONFIG=/boot/firmware/config.txt
REBOOT_MARKER="/run/$NAME.reboot-required" # /run is emptied on boot.
APT_PACKAGES=(build-essential python3-dev python3-venv swig)

step() { printf '\n==> %s\n' "$*"; }
die() {
    printf '\nERROR: %s\n' "$*" >&2
    exit 1
}

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# --- Checks: fail before changing anything ----------------------------------

[[ $EUID -eq 0 ]] || die "Must be run as root: sudo make install"

/usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 13))' ||
    die "Python 3.13+ is required (Raspberry Pi OS Trixie or later)."

for group in gpio spi; do
    getent group "$group" >/dev/null ||
        die "Group '$group' does not exist. Is this Raspberry Pi OS?"
done

[[ -f "$LGPIO_BIN/liblgpio.so.1" && -f "$LGPIO_BIN/lgpio.h" ]] ||
    die "lgpio has not been built. See builders/lgpio/README.md."

# Loading it catches a build for the wrong architecture (e.g. an Intel Mac).
/usr/bin/python3 -c 'import ctypes, sys; ctypes.CDLL(sys.argv[1])' \
    "$LGPIO_BIN/liblgpio.so.1" ||
    die "liblgpio.so.1 cannot be loaded here; was it built for $(uname -m)?"

[[ -f $BOOT_CONFIG ]] || die "$BOOT_CONFIG does not exist. Is this Raspberry Pi OS?"

# --- System packages and libraries ------------------------------------------

# netifaces, spidev and the lgpio Python bindings have no wheels on PyPI, so
# pip compiles them.
missing=()
for package in "${APT_PACKAGES[@]}"; do
    status="$(dpkg-query -W -f='${Status}' "$package" 2>/dev/null || true)"
    [[ $status == *"ok installed" ]] || missing+=("$package")
done
if ((${#missing[@]})); then
    step "Installing system packages: ${missing[*]}"
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y "${missing[@]}"
fi

step "Installing the prebuilt lgpio library"
# Not lgpio's own `make install`: that may recompile, and also installs into
# the system Python.
install -d /usr/local/lib /usr/local/include
install -m 0755 "$LGPIO_BIN/liblgpio.so.1" /usr/local/lib/
install -m 0644 "$LGPIO_BIN/lgpio.h" /usr/local/include/
ln -sfn liblgpio.so.1 /usr/local/lib/liblgpio.so
ldconfig

if [[ ! -e $SPI_DEVICE ]]; then
    step "Enabling SPI"
    command -v raspi-config >/dev/null ||
        die "SPI is disabled and raspi-config is unavailable to enable it."
    raspi-config nonint do_spi 0 # 0 means "enable".
    udevadm settle || true
    [[ -e $SPI_DEVICE ]] || touch "$REBOOT_MARKER"
fi

# The display uses GPIO 9 as its data/command pin, but SPI claims that pin as
# MISO by default. Kernel 6.18+ then refuses to let the application have it
# ("Invalid argument"). The display never sends data back, so MISO isn't needed.
if ! grep -Eq '^[[:space:]]*dtoverlay=spi0-[^#]*no_miso' "$BOOT_CONFIG"; then
    step "Freeing GPIO 9 for the display in $BOOT_CONFIG"
    cp "$BOOT_CONFIG" "$BOOT_CONFIG.$NAME.bak"
    # uninstall.sh removes these lines by matching them exactly.
    printf '\n[all]\n%s\n%s\n' "# Added by $NAME" \
        "dtoverlay=spi0-2cs,no_miso" >>"$BOOT_CONFIG"
    touch "$REBOOT_MARKER"
fi

# --- Application ------------------------------------------------------------

if ! id "$SERVICE_USER" &>/dev/null; then
    step "Creating the $SERVICE_USER system user"
    useradd --system --user-group --no-create-home --home-dir /nonexistent \
        --shell /usr/sbin/nologin "$SERVICE_USER"
fi
usermod -aG gpio,spi "$SERVICE_USER"

step "Installing the application into $VENV"
# Build from a clean copy so no root-owned or stale build files are involved.
mkdir "$WORK/source"
cp -R "$REPO/pyproject.toml" "$REPO/src" "$REPO/data" "$WORK/source/"
find "$WORK/source" -name '*.egg-info' -prune -exec rm -rf {} +

/usr/bin/python3 -m venv "$VENV"
# The rpi5 extra (rpi-lgpio) is used on every model: the original RPi.GPIO in
# the rpi4 extra cannot detect button presses on kernel 6.6 and later.
"$VENV/bin/pip" install --disable-pip-version-check "$WORK/source[rpi5]"

step "Checking that the application loads"
# lgpio creates a pipe in the current directory on import, so the service user
# needs a writable one.
install -d -o "$SERVICE_USER" "$WORK/check"
chmod 0711 "$WORK"
(
    cd "$WORK/check"
    MPLCONFIGDIR="$WORK/check" runuser -u "$SERVICE_USER" -- "$VENV/bin/python" \
        -c 'import rpi_displayhatmini_console.__main__'
) || die "The application was installed but cannot be imported (see above)."

# --- Service ----------------------------------------------------------------

step "Installing the systemd service"
if [[ ! -e $ENV_FILE ]]; then
    install -m 0644 "$REPO/systemd/$NAME.env.example" "$ENV_FILE"
fi
install -m 0644 "$REPO/systemd/$NAME.sysctl.conf" "$SYSCTL_FILE"
sysctl -q -p "$SYSCTL_FILE"
install -m 0644 "$REPO/systemd/$NAME.service" "$UNIT_FILE"
systemctl daemon-reload
systemctl enable "$NAME"

if [[ -e $REBOOT_MARKER ]]; then
    systemctl stop "$NAME"
    step "Installed. REBOOT NEEDED for the SPI changes: sudo reboot"
    echo "The service will start by itself on boot."
    exit 0
fi

systemctl reset-failed "$NAME" 2>/dev/null || true
systemctl restart "$NAME"

step "Waiting to see that the service stays up"
sleep 15
restarts="$(systemctl show -p NRestarts --value "$NAME")"
if ! systemctl is-active --quiet "$NAME" || [[ $restarts != 0 ]]; then
    journalctl -u "$NAME" -n 40 --no-pager >&2 || true
    die "The service is not running properly; its log is above."
fi

step "Done. $NAME is running and will start on boot."
