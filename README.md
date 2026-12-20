# kiosk-satellite-helper-enabler

Starts the [Kiosk Satellite optional update helper](https://kiosksatellite.com/docs/updates/#optional-update-helper) on every kiosk on your network, over ADB.

The helper lets a kiosk install app updates without a tap on its screen. It stops after every reboot and whenever ADB is switched off, and the docs give one `adb` command per device to start it again. With several kiosks that means repeating the command on each one after every reboot or power cut. This script does it for all of them, checks that each helper reports `ready`, and tells you which kiosks failed and why.

## Requirements

- [`uv`](https://docs.astral.sh/uv/). It installs the one dependency (`rich`) on first run.
- `adb` on your PATH (`brew install android-platform-tools` on macOS).
- Network ADB enabled on each kiosk, with the kiosk on the same subnet as your computer.

## Quick start

```bash
cp devices.example.toml devices.toml    # then edit the names and IPs
uv run enable_update_helper.py
```

`devices.toml` is git-ignored, so your addresses stay out of the repo.

## Usage

| Option | What it does |
|---|---|
| `--toml PATH` | Read devices from another TOML file. Default: `devices.toml` next to the script. |
| `--scan [CIDR]` | Ignore the TOML and scan for kiosks. Default range: the local /24. |
| `--dry-run` | Check the kiosk page, the ADB port and the connection, then disconnect. The helper is not started. |
| `--log-dir DIR` | Where to write the log. Default: `logs/` next to the script. |

If `devices.toml` is missing or has no `[[device]]` entries, the script scans the local /24 instead. A scan probes port 2324 on every host and keeps only those whose page title is `Kiosk Satellite Remote`, so other Android devices with ADB open are left alone.

## Per device

1. Loads `http://IP:2324/` and checks it is a Kiosk Satellite remote admin page.
2. Checks that the ADB port (default 5555) is open.
3. Runs `adb connect`.
4. Runs `adb shell "content read --uri content://me.jxl.kiosk_satellite.update-helper/start | sh"` and expects `ready` or `started`.
5. Runs the same command again. A running helper answers `ready`.
6. Runs `adb disconnect`, but only if this run opened the connection. A session you already had open stays open.

The terminal shows a live table with one column per step. The same results, with the raw ADB output, go to `logs/enable-YYYYMMDD-HHMMSS.log`.

## When something fails

The script exits with 0 only if every device passes, and 1 otherwise. Each failed device gets a reason on the last lines.

| Failure | Meaning and fix |
|---|---|
| Kiosk Satellite UI not reachable on :2324 | Wrong IP, the device is asleep or offline, or something else answers on that port. |
| network ADB not enabled | The ADB port is closed. Enable ADB debugging over the network in Developer options. If the port stays closed, run `adb tcpip 5555` once over USB. |
| accept the RSA debugging prompt | The device is `unauthorized`. Accept the prompt on its screen and tick Always allow. |
| helper start failed or not ready | The command ran but the reply was not `ready`. The raw reply is in the log. |
| adb not found on PATH | Install `adb` and run again. |

Run the script again after any reboot, since the helper stops then. Repeating it while a helper is ready leaves it running.

## Tested on

Echo Show 5 and Echo Show 8 running LineageOS 18.1 (Android 11) with Kiosk Satellite. The helper only matters on devices where Android's native silent install is unavailable. On those where it is available, the Device page in the remote admin does not show the helper.

## License

MIT
