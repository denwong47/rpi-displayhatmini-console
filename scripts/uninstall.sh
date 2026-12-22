#!/usr/bin/env bash
#
# Remove what install.sh set up. Normally invoked through `sudo make uninstall`.
#
# Deliberately left in place, as other software may rely on them: the apt
# packages, liblgpio in /usr/local, and SPI being enabled. The settings file is
# kept too, unless PURGE=1 is set.

set -euo pipefail

NAME=rpi-displayhatmini-console
SERVICE_USER=displayhatmini
INSTALL_DIR="/opt/$NAME"
ENV_FILE="/etc/default/$NAME"
BOOT_CONFIG=/boot/firmware/config.txt

if [[ $EUID -ne 0 ]]; then
    echo "ERROR: Must be run as root: sudo make uninstall" >&2
    exit 1
fi

systemctl disable --now "$NAME" 2>/dev/null || true
rm -f "/etc/systemd/system/$NAME.service" "/etc/sysctl.d/60-$NAME.conf"
systemctl daemon-reload

# Only the venv is ours: the repository itself may have been copied here.
rm -rf "$INSTALL_DIR/.venv" "/var/cache/$NAME"
if [[ -d $INSTALL_DIR ]]; then
    rmdir --ignore-fail-on-non-empty "$INSTALL_DIR"
fi

# Give GPIO 9 back to SPI (as MISO) from the next boot.
if [[ -f $BOOT_CONFIG ]]; then
    sed -i "/^# Added by $NAME\$/,/^dtoverlay=spi0-2cs,no_miso\$/d" "$BOOT_CONFIG"
fi

if id "$SERVICE_USER" &>/dev/null; then
    userdel "$SERVICE_USER"
fi

if [[ ${PURGE:-0} == 1 ]]; then
    rm -f "$ENV_FILE"
elif [[ -e $ENV_FILE ]]; then
    echo "Kept $ENV_FILE (use PURGE=1 to remove it)."
fi

echo "$NAME has been removed."
