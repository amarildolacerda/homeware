# MCP do Hub AgriSense

Servidor MCP **stdio** que expõe a API REST e o console/telnet do hub como ferramentas para
assistentes de IA. É independente do OpenCode: qualquer cliente MCP pode usar o mesmo
`hub_mcp.py`.

- Arquivo: `mcp/hub_mcp.py` (Python 3.10+, **somente biblioteca padrão**)
- Transporte: stdio, JSON-RPC 2.0 delimitado por newline
- Host padrão: `192.168.1.14` — configure com `HUB_HOST` (aceita `ip`, `ip:porta` ou URL)

## Ferramentas

| Ferramenta | Ação | Confirmação |
|---|---|---|
| `hub_status` | `GET /api/info` (FW, uptime, heap, MQTT, WiFi) | — |
| `hub_sensors` | `GET /api/sensors`, filtra por `slot` ou `name` | — |
| `hub_logs` | `GET /api/logs`, filtra por `level` e limita linhas | — |
| `hub_discover` | varre a sub-rede via UDP 5000 (`MSG_GW_DISCOVER`) e sonda o host configurado | — |
| `hub_command` | liga/desliga relé (`state`) por `slot` ou `name` | — |
| `hub_sensor_action` | `name`, `restart` ou `remove` em um sensor | `remove` exige `confirm=true` |
| `hub_pairing` | `start` / `stop` do modo pareamento | — |
| `hub_publish` | `POST /api/broadcast` (publica discovery/estado MQTT) | — |
| `hub_restart` | `POST /api/restart` | exige `confirm=true` |
| `hub_console` | comandos telnet: `h`, `l`, `s`, `p`, `b`, `c`, `r`, `w`, `m 0/1/2` | `c`, `r`, `w`, `m` exigem `confirm=true` |
| `hub_api` | escape para qualquer `/api/` GET/POST JSON | POST fora da lista segura exige `confirm=true` |

`hub_api` não faz upload de firmware (`/update`, `/api/ota` são multipart). O host pode ser
sobrescrito por chamada via argumento `host`, útil quando há mais de um hub na rede.

## OpenCode

Já registrado no `opencode.json` deste repositório:

```jsonc
{
  "mcp": {
    "servers": {
      "hub": {
        "type": "local",
        "command": ["python3", "mcp/hub_mcp.py"],
        "protocol": "legacy",
        "environment": { "HUB_HOST": "{env:HUB_HOST}" }
      }
    }
  }
}
```

`protocol: "legacy"` evita o probe da revisão 2026-07-28 (o servidor usa o handshake clássico,
compatível com a maioria dos clientes). As ferramentas aparecem como `hub_<nome>`; com Code Mode,
em `tools.hub.*`. Para outro projeto, use o caminho absoluto para `hub_mcp.py`.

Verificar: `opencode mcp list` (status `connected`) ou `/mcps` na TUI.

## Outros clientes MCP

Mesmo comando, mudando apenas o registro:

```jsonc
// Claude Desktop — claude_desktop_config.json
{
  "mcpServers": {
    "agrisense-hub": {
      "command": "python3",
      "args": ["/mnt/windows/git/homeware/mcp/hub_mcp.py"],
      "env": { "HUB_HOST": "192.168.1.14" }
    }
  }
}
```

```jsonc
// Cursor / Cline / cliente genérico (mcp.json)
{
  "mcpServers": {
    "agrisense-hub": {
      "command": "python3",
      "args": ["/mnt/windows/git/homeware/mcp/hub_mcp.py"],
      "env": { "HUB_HOST": "192.168.1.14" }
    }
  }
}
```

Em Windows, se `python3` não existir, use o caminho do interpretador (ex.:
`C:\Python312\python.exe`). O servidor não grava arquivos nem abre portas — apenas faz
requisições HTTP/Telnet/UDP para o hub.

## Testes

```sh
python3 mcp/test_hub_mcp.py -v
```

Cobre handshake, catálogo de ferramentas, filtros, resolução de nome→slot, guard de
confirmação, allowlist do console, bloqueio de OTA e o protocolo stdio de ponta a ponta.
