# rpi-displayhatmini-console

Shows diagnostic information about a Raspberry Pi on a
[Pimoroni Display HAT Mini](https://shop.pimoroni.com/products/display-hat-mini).
It runs as a systemd service, starting on boot.

| Button | Panel                                                               |
| ------ | ------------------------------------------------------------------- |
| A      | Clock and date (shown at start)                                     |
| B      | Network: IP address of each interface, and ping times               |
| X      | System: CPU, memory and temperature history, and free disk space    |
| Y      | Not used                                                            |

## Requirements

- A Raspberry Pi with a Display HAT Mini fitted
- 64-bit Raspberry Pi OS Trixie or later (Python 3.13+)
- Internet access on the Pi during installation

## Install

### 1. Build lgpio, once

On your computer, with Docker:

```sh
cd builders/lgpio
docker compose run --rm builder
```

The build must match the Pi's architecture. An Apple silicon Mac does; an Intel
Mac does not.

### 2. Copy the repository to the Pi and install

From the directory containing the repository:

```sh
rsync -a --exclude .git --exclude .venv rpi-displayhatmini-console pi@raspberrypi.local:
ssh -t pi@raspberrypi.local 'cd rpi-displayhatmini-console && sudo make install'
```

The install command:

- installs the system packages needed, and the lgpio library
- enables SPI if it is off, and frees GPIO 9 from it for the display to use
- installs the application into `/opt/rpi-displayhatmini-console`
- creates an unprivileged `displayhatmini` user to run it
- enables and starts the service, then checks that it stays up

The first install changes `/boot/firmware/config.txt` and ends by asking for a
reboot (`sudo reboot`); the service then starts by itself. Use `make status`
afterwards to check it. The copied repository is not used after installation, except for the
`make` commands below.

### Several Raspberry Pis

The install command never asks questions and fails with a non-zero exit code, so
it can be run in a loop. This needs SSH keys and passwordless `sudo` on the Pis:

```sh
for host in pi@pi-one.local pi@pi-two.local; do
    rsync -a --exclude .git --exclude .venv rpi-displayhatmini-console "$host": &&
        ssh -n "$host" 'cd rpi-displayhatmini-console && sudo -n make install' ||
        echo "FAILED: $host"
done
```

Then reboot each of them.

## Upgrade

Copy the new version over and run `sudo make install` again. Settings are kept.

## Settings

Edit `/etc/default/rpi-displayhatmini-console`, then run `sudo make restart`.

| Variable         | Meaning                                  | Default                   |
| ---------------- | ---------------------------------------- | ------------------------- |
| `NET_INTERFACES` | Comma-separated interfaces to show       | Detected when it starts   |
| `PING_HOSTS`     | Comma-separated IP addresses to ping     | `1.1.1.1,8.8.8.8`         |

## Commands

Run these in the repository on the Pi:

| Command               | Purpose                                                          |
| --------------------- | ---------------------------------------------------------------- |
| `make status`         | Show whether the service is running                              |
| `make logs`           | Follow the log                                                   |
| `sudo make restart`   | Restart the service                                              |
| `sudo make uninstall` | Remove the service; add `PURGE=1` to remove its settings as well |

Uninstalling leaves the system packages and the lgpio library in place, and SPI
enabled. SPI gets GPIO 9 back on the next reboot.

## Troubleshooting

- **"liblgpio.so.1 cannot be loaded here"**: lgpio was built for another
  architecture. Rebuild it on a matching machine.
- **The service keeps stopping**: see `make logs`. After five failures within a
  minute systemd gives up; `sudo make install` or a reboot tries again.
- **`ValueError: (22, 'Invalid argument')` at startup**: SPI is holding GPIO 9.
  Check that `/boot/firmware/config.txt` contains
  `dtoverlay=spi0-2cs,no_miso`, and that the Pi was rebooted since.
- **GPIO errors saying a pin is busy**: another program is using the display's
  pins. Only one can use them at a time.
