#!/usr/bin/env python3
"""Monitora o console/telnet do hub por uma janela curta (padrão 60 s).

A cada intervalo envia 's' (status) para medir uptime e detectar reboot mesmo
quando o console está silencioso. Guarda o último uptime em /tmp/opencode para
comparar com a próxima execução. Usado pelo automation "hub-telnet-60s".
"""

from __future__ import annotations

import argparse
import json
import os
import re
import select
import socket
import sys
import time
from pathlib import Path

STATE_FILE = Path("/tmp/opencode/hub_telnet_monitor_state.json")
RE_ALERT = re.compile(r"panic|wdt|watchdog|brownout|reinici|falh|erro|error|warn|offline|desconect", re.I)
RE_UPTIME = re.compile(r"Uptime:\s*(\d+)\s*s")
RE_SENSORS = re.compile(r"Sensores:\s*(\d+)\s*pareados,\s*(\d+)\s*online")
RE_MQTT = re.compile(r"MQTT:\s*\S+\s*\([^)]*\)")
RE_FW = re.compile(r"FW:\s*(\S+)")


def strip_iac(data: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(data):
        if data[i] == 0xFF and i + 1 < len(data):
            i += 2 if 240 <= data[i + 1] <= 249 else 3
        else:
            out.append(data[i])
            i += 1
    return bytes(out)


def host_ip(host: str) -> str:
    value = host.strip()
    if "://" in value:
        value = value.split("://", 1)[1]
    return value.split("/", 1)[0].split(":", 1)[0]


def connect(host: str, timeout: float) -> socket.socket:
    sock = socket.create_connection((host_ip(host), 23), timeout=timeout)
    sock.setblocking(False)
    return sock


def main() -> int:
    parser = argparse.ArgumentParser(description="Monitora o console telnet do hub")
    parser.add_argument("--host", default=os.environ.get("HUB_HOST", "192.168.1.14"))
    parser.add_argument("--duration", type=float, default=60.0, help="segundos de monitoramento")
    parser.add_argument("--interval", type=float, default=15.0, help="segundos entre comandos 's'")
    args = parser.parse_args()

    previous = None
    try:
        previous = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else None
    except (OSError, ValueError):
        pass

    started = time.monotonic()
    deadline = started + args.duration
    sock = None
    lines: list[str] = []
    buffer = b""
    next_status = 0.0
    reconnects = 0

    try:
        while time.monotonic() < deadline:
            now = time.monotonic()
            if sock is None or now >= next_status:
                if sock is None:
                    try:
                        sock = connect(args.host, 5.0)
                        if reconnects:
                            lines.append(f"[monitor] reconectado ao telnet (tentativa {reconnects})")
                    except OSError as exc:
                        lines.append(f"[monitor] falha ao conectar: {exc}")
                        reconnects += 1
                        next_status = now + args.interval
                        time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
                        continue
                try:
                    sock.sendall(b"s\r\n")
                except BlockingIOError:
                    pass  # buffer temporariamente cheio; tenta de novo no próximo ciclo
                except OSError:
                    sock.close()
                    sock = None
                    reconnects += 1
                next_status = now + args.interval

            remaining = max(0.0, deadline - time.monotonic())
            if sock is not None and remaining:
                try:
                    ready, _, _ = select.select([sock], [], [], min(1.0, remaining))
                except OSError:
                    ready = []
                if ready:
                    try:
                        data = sock.recv(4096)
                    except BlockingIOError:
                        data = None
                    except OSError:
                        data = b""
                    if data == b"":
                        sock.close()
                        sock = None
                        reconnects += 1
                        lines.append("[monitor] console telnet fechou a conexão")
                    elif data is not None:
                        buffer += data
                        while b"\n" in buffer:
                            raw, _, buffer = buffer.partition(b"\n")
                            line = strip_iac(raw).decode("utf-8", "replace").strip()
                            if line:
                                lines.append(line)
    finally:
        if sock is not None:
            sock.close()

    uptimes = [int(m.group(1)) for line in lines if (m := RE_UPTIME.search(line))]
    alerts = [line for line in lines if RE_ALERT.search(line)]
    reboot = bool(uptimes and any(b < a for a, b in zip(uptimes, uptimes[1:])))
    if previous and uptimes and uptimes[-1] < int(previous.get("uptime_s", 0)):
        reboot = True

    print(f"[hub-telnet] {time.strftime('%H:%M:%S')} janela={args.duration:g}s host={host_ip(args.host)}")
    if uptimes:
        delta = uptimes[-1] - uptimes[0]
        print(f"uptime: {uptimes[0]}s -> {uptimes[-1]}s (delta {delta:+d}s)")
        for pattern, label in ((RE_FW, "FW"), (RE_SENSORS, "Sensores"), (RE_MQTT, "MQTT")):
            match = next((m.group(0) for line in reversed(lines) if (m := pattern.search(line))), None)
            if match:
                print(f"{label}: {match}")
    else:
        print("uptime: sem resposta do console")

    print(f"alertas: {len(alerts)}" + (" | " + " / ".join(alerts[-5:]) if alerts else " (nenhum)"))
    print("reboot: " + ("SIM" if reboot else "não") + f" | reconexões telnet: {reconnects}")

    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps({
            "uptime_s": uptimes[-1] if uptimes else None,
            "checked_at": time.time(),
            "reboot": reboot,
        }))
    except OSError as exc:
        print(f"[monitor] não salvou estado: {exc}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
