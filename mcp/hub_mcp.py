#!/usr/bin/env python3
"""Servidor MCP (stdio) para o hub AgriSense.

Portátil: usa apenas a biblioteca padrão do Python 3.10+ e o transporte MCP
stdio (JSON-RPC delimitado por newline). Pode ser registrado no OpenCode,
Claude Desktop, Cursor, Cline ou qualquer cliente MCP compatível.

Variáveis de ambiente:
  HUB_HOST   host do hub (padrão 192.168.1.14; aceita "ip", "ip:porta" ou URL)
"""

from __future__ import annotations

import json
import os
import socket
import struct
import sys
import time
from typing import Any, Callable
from urllib import error as urlerror
from urllib import request as urlrequest

PROTOCOL_VERSION = "2025-11-25"
SUPPORTED_VERSIONS = {PROTOCOL_VERSION, "2025-06-18", "2025-03-26", "2024-11-05"}
SERVER_INFO = {"name": "agrisense-hub", "version": "1.0.0"}
INSTRUCTIONS = (
    "Hub AgriSense: use hub_status/hub_sensors/hub_logs para diagnóstico. "
    "Ações destrutivas (restart, remove, clear, console c/r/w/m) exigem confirm=true. "
    "Troque o hub com HUB_HOST ou o argumento host."
)

DEFAULT_HOST = "192.168.1.14"
TELNET_PORT = 23
DISCOVERY_PORT = 5000
MSG_GW_DISCOVER = 0x0A
MSG_GW_ANNOUNCE = 0x09

CONSOLE_COMMANDS = {"h", "l", "s", "p", "b", "c", "r", "w", "m 0", "m 1", "m 2"}
CONSOLE_CONFIRM = {"c", "r", "w", "m 0", "m 1", "m 2"}


class HubError(Exception):
    code = -32000


class ParamError(HubError):
    code = -32602


class MethodNotFound(HubError):
    code = -32601


def log(message: str) -> None:
    print(f"[hub-mcp] {message}", file=sys.stderr, flush=True)


def emit(message: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def normalize_host(host: Any = None) -> str:
    value = str(host or os.environ.get("HUB_HOST") or DEFAULT_HOST).strip()
    if not value:
        value = DEFAULT_HOST
    if "://" not in value:
        value = "http://" + value
    return value.rstrip("/")


def http_request(
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    host: Any = None,
    timeout: float = 4.0,
) -> Any:
    url = normalize_host(host) + path
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urlrequest.Request(url, data=data, headers=headers, method=method)
    try:
        with urlrequest.urlopen(req, timeout=timeout) as response:
            status = int(response.status)
            text = response.read().decode("utf-8", "replace")
    except urlerror.HTTPError as exc:
        status = int(exc.code)
        text = exc.read().decode("utf-8", "replace")
    except (urlerror.URLError, TimeoutError, OSError) as exc:
        raise HubError(f"falha de conexão com {url}: {exc}") from exc
    try:
        payload: Any = json.loads(text) if text else None
    except json.JSONDecodeError:
        payload = text
    if status >= 400:
        raise HubError(f"HTTP {status} em {path}: {payload}")
    return payload


def host_name(host: Any = None) -> str:
    """Remove esquema, porta e path para usar em socket/Telnet."""
    value = normalize_host(host).split("://", 1)[1].split("/", 1)[0]
    return value.split(":", 1)[0]


def require_confirm(args: dict[str, Any]) -> None:
    if args.get("confirm") is not True:
        raise ParamError("ação destrutiva: envie confirm=true para autorizar")


def strip_iac(data: bytes) -> bytes:
    """Remove negociação Telnet (IAC) do texto recebido."""
    out = bytearray()
    i = 0
    while i < len(data):
        if data[i] == 0xFF and i + 1 < len(data):
            i += 2 if 240 <= data[i + 1] <= 249 else 3
        else:
            out.append(data[i])
            i += 1
    return bytes(out)


def telnet_command(command: str, host: Any = None) -> str:
    if command not in CONSOLE_COMMANDS:
        raise ParamError(
            f"comando '{command}' não permitido; use um de: {', '.join(sorted(CONSOLE_COMMANDS))}"
        )
    error: HubError | None = None
    for _ in range(2):
        try:
            return _telnet_once(command, host)
        except (HubError, OSError) as exc:
            error = HubError(str(exc))  # o loop do hub pode demorar a aceitar a sessão
    raise error if error else HubError("falha no console telnet")


def _telnet_once(command: str, host: Any = None) -> str:
    sock = socket.create_connection((host_name(host), TELNET_PORT), timeout=2.0)
    try:
        sock.settimeout(0.5)
        start = time.monotonic()
        while time.monotonic() - start < 1.5:
            try:
                sock.recv(4096)  # banner
            except socket.timeout:
                break
        sock.sendall((command + "\r\n").encode("utf-8"))
        chunks: list[bytes] = []
        deadline = time.monotonic() + 8.0
        last = time.monotonic()
        while time.monotonic() < deadline:
            try:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
                last = time.monotonic()
            except socket.timeout:
                # O loop do hub pode demorar a aceitar/processar o comando;
                # não desistir cedo (o logger MQTT também intercala linhas).
                if time.monotonic() - last >= 2.5:
                    break
        if not chunks:
            raise HubError("console telnet não respondeu ao comando " + command)
        return strip_iac(b"".join(chunks)).decode("utf-8", "replace").strip()
    finally:
        sock.close()


def local_ip() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return ""
    finally:
        sock.close()


def find_hubs(timeout: float = 3.0, host: Any = None) -> list[dict[str, Any]]:
    """Sonda o host configurado e varre a sub-rede via UDP discovery do hub."""
    found: dict[str, dict[str, Any]] = {}
    probe = host or os.environ.get("HUB_HOST") or DEFAULT_HOST
    try:
        info = http_request("GET", "/api/info", host=probe, timeout=1.2)
        if isinstance(info, dict):
            ip = host_name(info.get("ip") and str(info["ip"]) or probe)
            found[ip] = {
                "host": ip,
                "fw_version": info.get("fw_version"),
                "source": "configured",
            }
    except HubError:
        pass

    ip = local_ip()
    if ip:
        subnet = ".".join(ip.split(".")[:3]) + "."
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.05)
        try:
            packet = bytes([MSG_GW_DISCOVER])
            for i in range(1, 255):
                try:
                    sock.sendto(packet, (f"{subnet}{i}", DISCOVERY_PORT))
                except OSError:
                    pass
            try:
                sock.sendto(packet, ("255.255.255.255", DISCOVERY_PORT))
            except OSError:
                pass
            deadline = time.monotonic() + max(0.2, min(float(timeout), 10.0))
            while time.monotonic() < deadline:
                try:
                    data, addr = sock.recvfrom(2048)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if len(data) < 23 or data[0] != MSG_GW_ANNOUNCE:
                    continue
                fw = ".".join(str(b) for b in data[1:5])
                hub_ip = data[5:21].split(b"\x00")[0].decode("utf-8", "replace").strip()
                hub_ip = hub_ip or addr[0]
                port = struct.unpack("<H", data[21:23])[0]
                found[hub_ip] = {
                    "host": hub_ip,
                    "http_port": port,
                    "fw_version": fw,
                    "source": "udp-discovery",
                }
        finally:
            sock.close()
    return list(found.values())


def resolve_slot(args: dict[str, Any]) -> int:
    slot = args.get("slot")
    if slot is not None:
        try:
            return int(slot)
        except (TypeError, ValueError) as exc:
            raise ParamError("slot deve ser numérico") from exc
    name = str(args.get("name") or "").strip()
    if not name:
        raise ParamError("informe slot ou name")
    sensors = http_request("GET", "/api/sensors", host=args.get("host"))
    if not isinstance(sensors, list):
        raise HubError("/api/sensors não retornou uma lista")
    matches = [
        s for s in sensors if name.lower() in str(s.get("name", "")).lower()
    ]
    if len(matches) != 1:
        raise ParamError(f"nome '{name}' encontrou {len(matches)} sensores; use slot")
    return int(matches[0]["slot"])


def tool_status(args: dict[str, Any]) -> Any:
    return http_request("GET", "/api/info", host=args.get("host"))


def tool_sensors(args: dict[str, Any]) -> Any:
    sensors = http_request("GET", "/api/sensors", host=args.get("host"))
    if not isinstance(sensors, list):
        return sensors
    if args.get("slot") is not None:
        sensors = [s for s in sensors if int(s.get("slot", -1)) == int(args["slot"])]
    if args.get("name"):
        needle = str(args["name"]).lower()
        sensors = [s for s in sensors if needle in str(s.get("name", "")).lower()]
    return sensors


def tool_logs(args: dict[str, Any]) -> Any:
    data = http_request("GET", "/api/logs", host=args.get("host"))
    logs = data.get("logs", []) if isinstance(data, dict) else []
    if args.get("level"):
        level = str(args["level"]).lower()
        logs = [entry for entry in logs if str(entry.get("level", "")).lower() == level]
    try:
        limit = max(1, min(int(args.get("limit", 50)), 500))
    except (TypeError, ValueError) as exc:
        raise ParamError("limit deve ser numérico") from exc
    logs = logs[-limit:]
    return {
        "total": len(logs),
        "lines": [f"t={e.get('t')}ms [{e.get('level')}] {e.get('msg')}" for e in logs],
    }


def tool_discover(args: dict[str, Any]) -> Any:
    try:
        timeout = float(args.get("timeout", 3.0))
    except (TypeError, ValueError) as exc:
        raise ParamError("timeout deve ser numérico") from exc
    return find_hubs(timeout, args.get("host"))


def tool_command(args: dict[str, Any]) -> Any:
    if "state" not in args:
        raise ParamError("state é obrigatório (true = ligar, false = desligar)")
    slot = resolve_slot(args)
    state = bool(args["state"])
    result = http_request(
        "POST", f"/api/sensor/{slot}/command", {"state": state}, host=args.get("host")
    )
    return {"slot": slot, "state": "ON" if state else "OFF", "response": result}


def tool_sensor_action(args: dict[str, Any]) -> Any:
    action = args.get("action")
    if action not in {"name", "restart", "remove"}:
        raise ParamError("action deve ser name, restart ou remove")
    if action in {"name", "restart"} and action == "name" and not args.get("value"):
        raise ParamError("value é obrigatório para action=name")
    if action == "remove":
        require_confirm(args)
    slot = resolve_slot(args)
    body = {"name": str(args["value"])[:32]} if action == "name" else {}
    result = http_request(
        "POST", f"/api/sensor/{slot}/{action}", body, host=args.get("host")
    )
    return {"slot": slot, "action": action, "response": result}


def tool_pairing(args: dict[str, Any]) -> Any:
    action = args.get("action")
    if action not in {"start", "stop"}:
        raise ParamError("action deve ser start ou stop")
    return http_request("POST", f"/api/pair/{action}", {}, host=args.get("host"))


def tool_publish(args: dict[str, Any]) -> Any:
    return http_request("POST", "/api/broadcast", {}, host=args.get("host"))


def tool_restart(args: dict[str, Any]) -> Any:
    require_confirm(args)
    return http_request("POST", "/api/restart", {}, host=args.get("host"))


def tool_console(args: dict[str, Any]) -> Any:
    command = str(args.get("command") or "").strip().lower()
    if command in CONSOLE_CONFIRM:
        require_confirm(args)
    return telnet_command(command, args.get("host"))


def tool_api(args: dict[str, Any]) -> Any:
    method = str(args.get("method") or "GET").upper()
    path = str(args.get("path") or "")
    if method not in {"GET", "POST"}:
        raise ParamError("method deve ser GET ou POST")
    if not path.startswith("/api/") or "/update" in path or "/api/ota" in path:
        raise ParamError("path deve começar com /api/ (OTA multipart não é suportado)")
    body = args.get("body")
    if method == "POST" and path not in {
        "/api/pair/start",
        "/api/pair/stop",
        "/api/broadcast",
        "/api/time",
    }:
        require_confirm(args)
        if body is None:
            body = {}
    if body is not None and not isinstance(body, dict):
        raise ParamError("body deve ser um objeto JSON")
    return http_request(method, path, body, host=args.get("host"))


def obj(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


HOST_PROP = {
    "type": "string",
    "description": "Host do hub (opcional); Sobrescreve HUB_HOST",
}
CONFIRM_PROP = {"type": "boolean", "description": "Autoriza ação destrutiva"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "hub_status",
        "description": "Status do hub: FW, uptime, heap, sensores, MQTT, WiFi, pareamento.",
        "inputSchema": obj({"host": HOST_PROP}),
    },
    {
        "name": "hub_sensors",
        "description": "Lista sensores pareados; filtro opcional por slot ou nome (substring).",
        "inputSchema": obj(
            {
                "host": HOST_PROP,
                "slot": {"type": "integer", "description": "Filtra por slot"},
                "name": {"type": "string", "description": "Filtra por nome (substring)"},
            }
        ),
    },
    {
        "name": "hub_logs",
        "description": "Últimas linhas do log do hub; filtro opcional por nível.",
        "inputSchema": obj(
            {
                "host": HOST_PROP,
                "limit": {"type": "integer", "description": "Máximo de linhas (padrão 50)"},
                "level": {
                    "type": "string",
                    "enum": ["info", "warn", "error"],
                    "description": "Filtra por nível",
                },
            }
        ),
    },
    {
        "name": "hub_discover",
        "description": "Descobre hubs na LAN via UDP porta 5000 e sonda o host configurado.",
        "inputSchema": obj(
            {
                "host": HOST_PROP,
                "timeout": {"type": "number", "description": "Segundos de espera (padrão 3)"},
            }
        ),
    },
    {
        "name": "hub_command",
        "description": "Liga/desliga relé do sensor pelo slot ou nome (tipos 8/9).",
        "inputSchema": obj(
            {
                "host": HOST_PROP,
                "slot": {"type": "integer", "description": "Slot do sensor"},
                "name": {"type": "string", "description": "Nome ou parte do nome do sensor"},
                "state": {"type": "boolean", "description": "true = ON, false = OFF"},
            },
            ["state"],
        ),
    },
    {
        "name": "hub_sensor_action",
        "description": "Renomeia, reinicia ou remove um sensor pelo slot ou nome.",
        "inputSchema": obj(
            {
                "host": HOST_PROP,
                "slot": {"type": "integer", "description": "Slot do sensor"},
                "name": {"type": "string", "description": "Nome ou parte do nome do sensor"},
                "action": {"type": "string", "enum": ["name", "restart", "remove"]},
                "value": {"type": "string", "description": "Novo nome (action=name)"},
                "confirm": CONFIRM_PROP,
            },
            ["action"],
        ),
    },
    {
        "name": "hub_pairing",
        "description": "Inicia ou interrompe o modo de pareamento.",
        "inputSchema": obj(
            {
                "host": HOST_PROP,
                "action": {"type": "string", "enum": ["start", "stop"]},
            },
            ["action"],
        ),
    },
    {
        "name": "hub_publish",
        "description": "Publica discovery/estado de todos os sensores via MQTT.",
        "inputSchema": obj({"host": HOST_PROP}),
    },
    {
        "name": "hub_restart",
        "description": "Reinicia o hub (destrutivo; exige confirm=true).",
        "inputSchema": obj({"host": HOST_PROP, "confirm": CONFIRM_PROP}, ["confirm"]),
    },
    {
        "name": "hub_console",
        "description": (
            "Executa comando no console/telnet do hub: h, l, s, p, b, c, r, w, "
            "m 0/1/2 (c/r/w/m exigem confirm=true)."
        ),
        "inputSchema": obj(
            {
                "host": HOST_PROP,
                "command": {
                    "type": "string",
                    "enum": sorted(CONSOLE_COMMANDS),
                    "description": "Comando do console",
                },
                "confirm": CONFIRM_PROP,
            },
            ["command"],
        ),
    },
    {
        "name": "hub_api",
        "description": (
            "Escapa para qualquer endpoint /api/ do hub (GET/POST JSON); "
            "POST destrutivos exigem confirm=true. Não suporta upload de firmware."
        ),
        "inputSchema": obj(
            {
                "host": HOST_PROP,
                "method": {"type": "string", "enum": ["GET", "POST"]},
                "path": {"type": "string", "description": "Ex.: /api/config/telegram"},
                "body": {"type": "object", "description": "Corpo JSON para POST"},
                "confirm": CONFIRM_PROP,
            },
            ["method", "path"],
        ),
    },
]

HANDLERS: dict[str, Callable[[dict[str, Any]], Any]] = {
    "hub_status": tool_status,
    "hub_sensors": tool_sensors,
    "hub_logs": tool_logs,
    "hub_discover": tool_discover,
    "hub_command": tool_command,
    "hub_sensor_action": tool_sensor_action,
    "hub_pairing": tool_pairing,
    "hub_publish": tool_publish,
    "hub_restart": tool_restart,
    "hub_console": tool_console,
    "hub_api": tool_api,
}


def text_result(value: Any, is_error: bool = False) -> dict[str, Any]:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2, default=str)
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def dispatch(method: str, params: dict[str, Any]) -> Any:
    if method == "initialize":
        requested = str(params.get("protocolVersion") or PROTOCOL_VERSION)
        version = requested if requested in SUPPORTED_VERSIONS else PROTOCOL_VERSION
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
            "instructions": INSTRUCTIONS,
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        name = str(params.get("name") or "")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            raise ParamError("arguments deve ser um objeto")
        handler = HANDLERS.get(name)
        if handler is None:
            return text_result(f"ferramenta desconhecida: {name}", is_error=True)
        try:
            return text_result(handler(args))
        except HubError as exc:
            return text_result(str(exc), is_error=True)
    if method in {"resources/list", "prompts/list"}:
        return {"resources": []} if method == "resources/list" else {"prompts": []}
    if method in {"logging/setLevel", "shutdown"}:
        return {}
    raise MethodNotFound(f"método não suportado: {method}")


def process_message(message: dict[str, Any]) -> dict[str, Any] | None:
    method = str(message.get("method") or "")
    if "id" not in message:
        return None  # notificação
    try:
        if message.get("jsonrpc") != "2.0":
            raise ParamError("jsonrpc deve ser '2.0'")
        result = dispatch(method, message.get("params") or {})
        return {"jsonrpc": "2.0", "id": message["id"], "result": result}
    except HubError as exc:
        return {
            "jsonrpc": "2.0",
            "id": message["id"],
            "error": {"code": exc.code, "message": str(exc)},
        }
    except Exception as exc:  # falha inesperada não derruba o servidor
        log(f"erro interno em {method}: {exc!r}")
        return {
            "jsonrpc": "2.0",
            "id": message["id"],
            "error": {"code": -32603, "message": "erro interno do servidor"},
        }


def main() -> None:
    log(f"pronto — host={normalize_host()}, {len(TOOLS)} ferramentas")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            emit({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        if not isinstance(message, dict):
            emit({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}})
            continue
        response = process_message(message)
        if response is not None:
            emit(response)


if __name__ == "__main__":
    try:
        main()
    except (BrokenPipeError, KeyboardInterrupt):
        pass
