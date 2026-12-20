# kiosk-satellite-helper-enabler

Starts the [Kiosk Satellite optional update helper](https://kiosksatellite.com/docs/updates/#optional-update-helper) on every kiosk on your network, over ADB. The helper stops after every reboot and whenever ADB is switched off. This script restarts it on all your kiosks, checks that each one reports `ready`, and lists any failures with the reason.

## Requirements

- [`uv`](https://docs.astral.sh/uv/), which installs the one dependency (`rich`) on first run
- `adb` on your PATH (`brew install android-platform-tools` on macOS)
- Network ADB enabled on each kiosk, on the same subnet as your computer

## Quick start

```bash
cp devices.example.toml devices.toml    # then edit the names and IPs
uv run enable_update_helper.py
```

`devices.toml` is git-ignored, so your addresses stay out of the repo.

![Dry run against two kiosks, every step OK](img/cli2.png)

## Options

| Option | What it does |
|---|---|
| `--toml PATH` | Read devices from another TOML file. Default: `devices.toml` next to the script. |
| `--scan [CIDR]` | Ignore the TOML and port-scan for kiosks instead of using mDNS. Default: the local /24. |
| `--dry-run` | Check the kiosk page, ADB port and connection, then disconnect. The helper is not started. |
| `--log-dir DIR` | Log location. Default: `logs/` next to the script. |

With no `devices.toml`, or no `[[device]]` entries, the script finds kiosks over mDNS. Each kiosk advertises `_kiosk-satellite._tcp.local` with its name, version and admin port when Remote Administration and "Find other kiosks" are enabled in Kiosk Satellite, so the answer comes back in about 3 seconds. mDNS stays on the local subnet. If nothing answers, the script falls back to scanning the local /24, which keeps only hosts whose port 2324 page is titled `Kiosk Satellite Remote`, so other Android devices with ADB open are left alone.

## Per device

1. Checks that `http://IP:2324/` is a Kiosk Satellite remote admin page.
2. Checks that the ADB port (default 5555) is open.
3. Runs `adb connect`.
4. Starts the helper with `content read --uri content://me.jxl.kiosk_satellite.update-helper/start | sh` and expects `ready` or `started`.
5. Runs the same command again. A running helper answers `ready`.
6. Runs `adb disconnect`, only if this run opened the connection.

Results appear in a live table and in `logs/enable-YYYYMMDD-HHMMSS.log`, with the raw ADB output. The exit code is 0 only if every device passes. Rerun after any reboot. Repeating it while a helper is ready leaves it running.

## When something fails

| Failure | Fix |
|---|---|
| Kiosk Satellite UI not reachable on :2324 | Wrong IP, device asleep or offline, or another service on that port. |
| network ADB not enabled | Enable ADB debugging over the network in Developer options. If the port stays closed, run `adb tcpip 5555` once over USB. |
| accept the RSA debugging prompt | Accept the prompt on the device screen and tick Always allow. |
| helper start failed or not ready | The reply was not `ready`. The raw reply is in the log. |
| adb not found on PATH | Install `adb`. |

## Tested on

Echo Show 5 and Echo Show 8 running LineageOS 18.1 (Android 11). The helper only matters where Android's native silent install is unavailable.

## License

MIT
