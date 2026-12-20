#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["rich"]
# ///
"""Start the Kiosk Satellite update helper on every Echo over network ADB.

Docs: https://kiosksatellite.com/docs/updates/#optional-update-helper
The helper stops after every reboot (or when ADB is switched off), so re-run
this script afterwards. Repeating the command while the helper is ready is harmless.
"""
from __future__ import annotations

import argparse
import ipaddress
import re
import shutil
import socket
import subprocess
import sys
import tomllib
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.live import Live
from rich.table import Table

HERE = Path(__file__).resolve().parent
UI_PORT = 2324
KIOSK_TITLE = "Kiosk Satellite Remote"
HELPER_CMD = "content read --uri content://me.jxl.kiosk_satellite.update-helper/start | sh"
STEPS = ["kiosk", "adb port", "connect", "start", "verify", "disconnect"]
ENABLE_ADB_HINT = (
    "network ADB not enabled. On the Echo enable Developer options > ADB debugging "
    "(network ADB); if the port stays closed run `adb tcpip 5555` once over USB"
)
UNAUTH_HINT = "accept the RSA debugging prompt on the Echo screen (tick Always allow)"


@dataclass
class Device:
    name: str
    ip: str
    adb_port: int = 5555
    status: dict[str, str] = field(default_factory=dict)  # step -> OK/FAIL/SKIP
    error: str = ""

    @property
    def serial(self) -> str:
        return f"{self.ip}:{self.adb_port}"


class Log:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.fh = path.open("w")

    def write(self, msg: str) -> None:
        self.fh.write(f"{datetime.now():%H:%M:%S} {msg}\n")
        self.fh.flush()


def port_open(ip: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def is_kiosk(ip: str, timeout: float = 3.0) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(f"http://{ip}:{UI_PORT}/", timeout=timeout) as r:
            body = r.read(8192).decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"
    m = re.search(r"<title>(.*?)</title>", body, re.S | re.I)
    title = m.group(1).strip() if m else ""
    if title == KIOSK_TITLE:
        return True, title
    return False, f"unexpected page title {title!r} (want {KIOSK_TITLE!r})"


def adb(*args: str, timeout: float = 20.0) -> tuple[int, str]:
    try:
        p = subprocess.run(["adb", *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"timeout after {timeout:.0f}s"
    return p.returncode, (p.stdout + p.stderr).strip()


def adb_state(serial: str) -> str | None:
    _, out = adb("devices")
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[0] == serial:
            return parts[1]
    return None


def local_cidr() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))  # no packet sent; picks the default-route interface
        ip = s.getsockname()[0]
    return str(ipaddress.ip_network(f"{ip}/24", strict=False))


def scan(cidr: str, log: Log) -> list[Device]:
    hosts = [str(h) for h in ipaddress.ip_network(cidr, strict=False).hosts()]
    log.write(f"scan {cidr}: probing {len(hosts)} hosts on :{UI_PORT}")
    with ThreadPoolExecutor(64) as ex:
        up = [h for h, ok in zip(hosts, ex.map(lambda h: port_open(h, UI_PORT, 0.6), hosts)) if ok]
    found = []
    for ip in up:
        ok, info = is_kiosk(ip)
        log.write(f"scan {ip}: {'kiosk' if ok else 'not a kiosk'} ({info})")
        if ok:
            found.append(Device(name=f"kiosk-{ip}", ip=ip))
    return found


def load_toml(path: Path) -> list[Device]:
    if not path.exists():
        return []
    data = tomllib.loads(path.read_text())
    return [
        Device(d.get("name", d["ip"]), d["ip"], int(d.get("adb_port", 5555)))
        for d in data.get("device", [])
    ]


def process(dev: Device, dry_run: bool, log: Log, refresh) -> None:
    def step(name: str, ok: bool, detail: str = "", fail_hint: str = "") -> bool:
        dev.status[name] = "OK" if ok else "FAIL"
        log.write(f"[{dev.name}] {name}: {dev.status[name]} {detail}".rstrip())
        if not ok:
            dev.error = fail_hint or detail
        refresh()
        return ok

    def skip_rest(after: str) -> None:
        seen = False
        for s in STEPS:
            if seen and s not in dev.status:
                dev.status[s] = "SKIP"
            seen = seen or s == after
        refresh()

    opened = False
    ok, info = is_kiosk(dev.ip)
    if not step("kiosk", ok, info, f"Kiosk Satellite UI not reachable on :{UI_PORT} ({info})"):
        return skip_rest("kiosk")
    if not step("adb port", port_open(dev.ip, dev.adb_port), f"{dev.serial}", ENABLE_ADB_HINT):
        return skip_rest("adb port")

    was_connected = adb_state(dev.serial) == "device"
    rc, out = adb("connect", dev.serial)
    log.write(f"[{dev.name}] adb connect -> {out}")
    state = adb_state(dev.serial)
    if not step("connect", state == "device", f"state={state} ({out})",
                UNAUTH_HINT if state == "unauthorized" else f"adb connect failed: {out}"):
        return skip_rest("connect")
    opened = not was_connected

    if dry_run:
        dev.status["start"] = dev.status["verify"] = "SKIP"
        log.write(f"[{dev.name}] dry-run: helper command not sent")
    else:
        rc, out = adb("-s", dev.serial, "shell", HELPER_CMD, timeout=30)
        log.write(f"[{dev.name}] start output: {out!r}")
        good = rc == 0 and re.search(r"\b(ready|started)\b", out, re.I) is not None
        if step("start", good, out.splitlines()[-1] if out else "", f"helper start failed: {out or 'no output'}"):
            rc, out = adb("-s", dev.serial, "shell", HELPER_CMD, timeout=30)
            log.write(f"[{dev.name}] verify output: {out!r}")
            step("verify", rc == 0 and re.search(r"\bready\b", out, re.I) is not None,
                 out.splitlines()[0] if out else "", f"helper not ready on second check: {out or 'no output'}")
        else:
            dev.status["verify"] = "SKIP"

    if opened:
        rc, out = adb("disconnect", dev.serial)
        step("disconnect", True, out)
    else:
        dev.status["disconnect"] = "SKIP"
        log.write(f"[{dev.name}] disconnect skipped: session existed before this run")
    refresh()


def render(devs: list[Device]) -> Table:
    t = Table(title="Kiosk Satellite update helper")
    for col in ["Device", "IP", *STEPS, "Result"]:
        t.add_column(col)
    style = {"OK": "[green]✔[/]", "FAIL": "[red]✘[/]", "SKIP": "[dim]-[/]"}
    for d in devs:
        failed = any(v == "FAIL" for v in d.status.values())
        done = all(s in d.status for s in STEPS)
        result = "[red]FAIL[/]" if failed else ("[green]OK[/]" if done else "[yellow]...[/]")
        t.add_row(d.name, d.ip, *[style.get(d.status.get(s, ""), "") for s in STEPS], result)
    return t


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--toml", type=Path, default=HERE / "devices.toml", help="device list (default: devices.toml next to the script)")
    ap.add_argument("--scan", nargs="?", const="auto", metavar="CIDR", help="scan the network for kiosks instead of the TOML (default: local /24)")
    ap.add_argument("--dry-run", action="store_true", help="check kiosk, ADB port and connect only; do not start the helper")
    ap.add_argument("--log-dir", type=Path, default=HERE / "logs")
    args = ap.parse_args()

    console = Console()
    log = Log(args.log_dir / f"enable-{datetime.now():%Y%m%d-%H%M%S}.log")
    log.write(f"start dry_run={args.dry_run}")

    if shutil.which("adb") is None:
        msg = "adb not found on PATH (brew install android-platform-tools)"
        log.write(f"FATAL {msg}")
        console.print(f"[red]FAIL[/] {msg}\nlog: {log.path}")
        return 1

    if args.scan:
        cidr = local_cidr() if args.scan == "auto" else args.scan
        with console.status(f"Scanning {cidr} for Kiosk Satellite on :{UI_PORT}..."):
            devs = scan(cidr, log)
    else:
        devs = load_toml(args.toml)
        if not devs:
            cidr = local_cidr()
            console.print(f"No devices in {args.toml}; scanning {cidr}")
            with console.status(f"Scanning {cidr}..."):
                devs = scan(cidr, log)
    if not devs:
        msg = "no Kiosk Satellite devices found"
        log.write(f"FATAL {msg}")
        console.print(f"[red]FAIL[/] {msg}\nlog: {log.path}")
        return 1

    with Live(render(devs), console=console, refresh_per_second=4) as live:
        refresh = lambda: live.update(render(devs))  # noqa: E731
        for d in devs:
            process(d, args.dry_run, log, refresh)

    bad = [d for d in devs if any(v == "FAIL" for v in d.status.values())]
    log.write(f"done ok={len(devs) - len(bad)} failed={len(bad)}")
    console.print(f"log: {log.path}")
    if bad:
        for d in bad:
            console.print(f"[red]FAILED[/] {d.name} ({d.ip}): {d.error}")
        return 1
    console.print(f"[green]All {len(devs)} device(s) OK.[/] The helper stops on reboot; re-run afterwards.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
