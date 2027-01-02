# compact.md — última posição do trabalho

> **Leia este arquivo antes de iniciar qualquer sessão nova.** Ele registra onde o
> trabalho parou, o que está em andamento, o que foi decidido e o que falta.
> Atualize-o ao final de cada sessão (data + seção "Última posição").

Regras gerais do projeto continuam valendo em `AGENTS.md` (branch `dev`,
política de push, shared como fonte única, regras 1–57).

---

## Última posição

**Data:** 2027-01-01 · **Branch:** `dev` · **Tag/versão do repo:** `v1.2.30` → **`v1.2.31`** (hub em produção reporta `v1.2.31`, OTA aplicado)

### Sessão 17 — versão não mudava no OTA + checkbox "MQTT obrigatório" ausente no dashboard

1. **Causa da versão não mudar**: o upload funcionava (`sketch_size` passou de 1430544 → 1430992), mas `FW_VERSION` em `shared/src/shared_config.h` continuava `v1.2.30` (mesmo valor da tag/produção), apesar dos commits novos no `dev` (`700dc7e` etc.). Dashboard/API/log de boot exibem a constante compilada, não o binário.
2. **Bump autorizado**: `FW_VERSION` → `v1.2.31` no submodule `shared` (branch `dev`, commit local `5ce60c7`) + bump do ponteiro no homeware.
3. **Causa do checkbox ausente**: `700dc7e` adicionou `mqtt_required` só em `PAGE_PORTAL` + `/api/portal/setup`; o modal "Configurar MQTT" do dashboard (`PAGE_SETTINGS`), `saveMqttConfig()` e `/api/info` não tinham o campo.
4. **Fix**: `hub/include/pages.h` — linha "Obrigatório" no card MQTT, checkbox `mqtt-required-input` no modal, `showMqttForm()` lê `/api/config/mqtt`, `saveMqttConfig()` envia `required`, `/docs` documenta o parâmetro; `hub/src/web_server.cpp` — `/api/info` expõe `mqtt_required`.
5. **Validação**: `hub_32_ota` SUCCESS; `bash hub/flash.sh -o 192.168.1.14` SUCCESS (47,75 s). Após reboot: `fw_version=v1.2.31`, `mqtt_required=false`, boot reason `software (ESP.restart) (3)`, `Gateway iniciado v1.2.31`, 4/4 sensores online; `curl /settings` contém o checkbox e a linha de estado; `/api/config/mqtt` retorna `required`.
6. Commit local no `dev`, **sem push** (shared e homeware). Observação: boot anterior ao OTA foi `panic/exception (4)` (regra 23, root cause ainda em aberto) e MQTT estava desconectado.

---

### Sessão anterior (2026-12-06) — sessão 16 — logs do hub: fim do corte no meio e `vv` no boot

### Sessão 16 — logs do hub: fim do corte no meio e `vv` no boot

1. Autorizado pelo usuário: corrigidos os itens 1 e 2 da avaliação de saúde dos logs. Causa real da truncação era `LOG_MSG_MAX=64` em `log_add()` (mensagens tipo `[tcp] Command dispatch: ... (remaining=6)` eram cortadas em 63 caracteres), não o buffer JSON.
2. `hub/include/config.h`: `LOG_MSG_MAX` 64 → **128**. `hub/src/log_buffer.cpp`: `s_json` 4096 → **6144**, `log_get_json()` reescrito para contar entradas completas de trás para frente e emitir só as que cabem (recentes primeiro), escapando `"`/`\` sem estourar o destino; `Gateway iniciado " FW_VERSION` (sem `v` duplicado).
3. Teste host novo `tests/log_buffer/` (stubs `Arduino.h`/`config.h`) + `tests/run_log_buffer_test.sh`: 4 testes OK (boot, mensagens longas, buffer saturado, escapes). `hub_32_ota` SUCCESS (flash 1.401.550 B, RAM 77.260 B). `hub_8266_ota` falha **pré-existente** (`FreeRTOS.h`/`AsyncJson.h` ausentes) — não relacionada.
4. `AGENTS.md` regra 59. Commit local `656c13a` no `dev`, sem push.
5. **OTA autorizado e aplicado** (2026-12-06 20:22): `./hub/flash.sh -o 192.168.1.14` → SUCCESS em 103,65 s (espota). Verificado após reboot: `/api/info` `fw_version=v1.2.30`, `sketch_size=1.430.544` (era 1.430.432), boot reason `software (ESP.restart)`; `/api/logs` → `Gateway iniciado v1.2.30` (sem `vv`) e rádios 0/2 OK. Sensores 1/4 online nos primeiros segundos (reconexão TCP em andamento).

### Sessão anterior (2026-12-06) — sessão 15 — MCP do hub para assistentes de IA (portátil)

1. Criado `mcp/hub_mcp.py`: servidor MCP **stdio** (JSON-RPC 2.0, só stdlib Python 3.10+) com 11 ferramentas: `hub_status`, `hub_sensors`, `hub_logs`, `hub_discover`, `hub_command`, `hub_sensor_action`, `hub_pairing`, `hub_publish`, `hub_restart`, `hub_console` e `hub_api`. `HUB_HOST` define o alvo (padrão `192.168.1.14`).
2. Registrado em `opencode.json` (`mcp.servers.hub`, `type: local`, `protocol: legacy`, `HUB_HOST={env:HUB_HOST}`). O OpenCode reconectou ao vivo e as ferramentas apareceram como `tools.hub.*` via Code Mode. Validação real no hub: `/api/info` → `v1.2.30`, 4 paired/4 online, MQTT conectado; `/api/sensors` → 4 luzes; `/api/logs` e console `s` OK.
3. **Console telnet é lento/intermitente na aceitação da sessão** (banner às vezes demora >1 s; uma tentativa sem resposta). Ajustado no MCP: banner até 1,5 s, espera de até 8 s, 2 tentativas; firmware do hub intacto. Ações destrutivas (`restart`, `remove`, console `c/r/w/m`, POST fora da lista segura no `hub_api`) exigem `confirm=true`.
4. Documentação em `mcp/README.md` (config idêntica para OpenCode, Claude Desktop, Cursor/Cline); `AGENTS.md` regra 58 registrada. Testes `mcp/test_hub_mcp.py`: 14/14 OK (handshake, catálogo, filtros, name→slot, guards, allowlist, stdio ponta a ponta).
5. Commit local no `dev`, **sem push**. Pendência: reiniciar a sessão/OpenCode para que o processo MCP carregue a versão final do script (o conectado na sessão 15 usa o código anterior ao ajuste do console).

### Sessão anterior (2026-12-06) — sessão 14 — hub TCP: re-register redundante + reboot sem mensagem

1. **Redundância confirmada**: `handle_register()` (`hub/src/tcp_radio_handler.cpp:286-321`, branch "already registered") chama `sensor_registry_save()` mesmo alterando só campos RAM (`online`, `last_seen`, `reconnect_count`, `fw_version`, `type`, `mac`, `radio_type`). O save grava `paired/type/slot/mac/name/client_chip/radio_type/bridge_id` — bytes idênticos. O node TCP re-registra a cada **120 s** (`REREGISTER_INTERVAL_MS`, `shared/src/tcp_node_protocol.cpp:26,352`), por isso a mensagem aparece continuamente. É ineficiência, não causa confirmada de reboot.
2. **Hipótese do watchdog de RX descartada por evidência ao vivo**: `GET /api/info` em 192.168.1.14 → uptime 1131 s, RX=151, 4 paired/4 online, `ntp_synced=false`, MQTT conectado. `/api/logs` mostra boot contínuo (sem reboot) com reconexões MQTT em ~511 s e ~926 s. Teste telnet de 25 s: conexão estável, `s` respondeu, uptime subiu normalmente.
3. **Sintoma do usuário**: console é **telnet**, sessão cai sem mensagem e o uptime volta a zero → reboot duro (panic/WDT/brownout), cujo backtrace vai só para o serial; não é nenhum `ESP.restart()` do código (todos logam antes).
4. **Instrumentação adicionada** (`hub/src/main.cpp`): `reset_reason_str()` + log no boot `[BOOT] Reset reason: ... (N)` via `console.printf` e `log_add("info", "Boot: reset reason ...")`; sobrevive ao reboot no `/api/logs`. O `log_add` teve que ir **depois** de `log_buffer_init()` (que zera o buffer) — na primeira versão o log era apagado. Build `hub_32_ota` SUCCESS (RAM 72.012 B, flash 1.401.426 B).
5. **OTA autorizado e aplicado** (2026-12-06): 1º upload OK; 2 tentativas seguintes falharam (`Broken pipe`/`timeout` em 0–2%, sessão ArduinoOTA possivelmente presa) — resolvido com `POST /api/restart` e novo upload, OK. Verificado: `/api/info` → `fw_version=v1.2.30`, uptime 12,3 s, 4 paired/4 online, MQTT conectado; `/api/logs` → `Boot: reset reason software (ESP.restart) (3)` (baseline do reboot do OTA). Hub agora está na mesma versão do repo (`v1.2.30`).
6. **Próximo passo**: aguardar o próximo reboot "natural" e ler `/api/logs`; se aparecer `panic`/`task WDT`, capturar backtrace no serial USB (`monitor.ps1`) — suspeita de escrita concorrente no `WiFiClient` do console a partir da task async do HTTP (handler de `/node/register` chama `console.printf` + `sensor_registry_save()` fora da task do `loop()`).

---

### Sessão anterior (2026-11-25)

**Data:** 2026-11-25 · **Branch:** `dev` → `main_v1.2.30` → `main` · **Tag/versão:** `v1.2.30`
**Estado:** `setup.sh`/scripts corrigidos; tipo da Sacada Branca confirmado como light após reflash. Promoção **concluída**: `dev` e `main` pushed, tag `v1.2.30` publicada; shared `b1dc22a` em `origin/dev`.

### Trabalho concluído nesta sessão (sessão 13 — setup.sh não rodava)

1. **Causa**: Ubuntu 24.04 / Python 3.12 com PEP 668 (*externally-managed-environment*). `python3 -m pip install --user -U platformio` falhou duas vezes; como a segunda tentativa vinha depois de `||`, o `set -e` abortou o script antes de chegar ao `pio --version`.
2. **`setup.sh`**: removido `pip --user`. Ordem agora: `pio` no PATH → `~/.platformio/penv/bin/pio` → criar/reparar `.venv` e instalar PlatformIO dentro dele. Bloco antigo que só procurava o bin do user-site foi trocado por fallback para `.venv/bin` + mensagem de PATH persistente.
3. **`setup_venv.sh`**: passou a recriar o venv quando ele está ausente **ou quebrado** — validação por saída não-vazia de `python -m pip --version` (um arquivo executável de 0 bytes responde exit 0 sem saída, então `-x` sozinho não detecta).
4. **`AGENTS.md`**: regra 57 registrada (PEP 668 / setup sem pip de sistema).
5. **Validação**: `bash setup.sh` → EXIT=0, sem erros de externally-managed; `pio --version` = 6.2.0 (via `~/.platformio/penv/bin`); `.venv` recriado com deps de `requirements.txt`.
6. **Sequência do usuário**: `cd hub && ./flash.sh -o 192.168.1.14` falhou com `platformio: comando não encontrado` — o `export PATH` dentro do `setup.sh` não persiste no shell. Criado `pio_env.sh` (raiz) que resolve o executável; scripts `flash.sh`, `hub/flash.sh`, `hub/build.sh`, `hub/monitor.sh`, `hub/erase.sh` agora sourceiam e chamam `"$PIO"`. Validado com `PATH=/usr/bin:/bin`: resolve para `~/.platformio/penv/bin/pio` 6.2.0. Sem push; OTA não executado por mim.
7. **Dúvida respondida (sem código)**: tipos 8/9 não vêm do nome do device — o node envia `sensor_type` no `/node/register` (TCP) ou PAIR_REQUEST (ESP-NOW); hub só persiste/refresha no re-register. `nodes/switch` → 8 (Interruptor), `nodes/lamp` → 9 (Lâmpada, desde commit 81a90da em 2026-08-03; antes era 8). Firmware lamp antigo ou pré-fix de `sync_callbacks()` (fallback TCP = ONOFF) também registra 8. Conferir via `GET /api/sensors` (`type`, `type_name`, `fw_version`); corrigir com reflash + reboot do node ou `b` no console do hub.
8. **Investigação no hub 192.168.1.14**: `Sacada Branca` (slot 0, IP .43) = type 8/onoff; `Deposito` (slot 4, IP .150) = type 9/light — ambos `fw_version v1.2.29` e ambos reportam `"type":"lampada"` no `/api/state` do node (campo hardcoded, não prova o tipo registrado). `Deposito` expõe `repeater_supported` no `/api/state` (build `esp8266_espnow`, REPEATER_ENABLED); `Sacada Branca` não expõe (build `esp8266_ota`, REPEATER_ENABLED comentado) → **não são o mesmo .bin**. Ambos têm `radio_mode` (feature de 2026-11-01), mas o fix `sync_callbacks()` do shared é `ad33fdb` (2026-11-16): diagnose mais provável é o .bin da Sacada Branca ser anterior a esse fix, com `callbacks.get_sensor_type == nullptr` → fallback `SENSOR_TYPE_ONOFF` (8) no `/node/register`. Uptime: Sacada Branca 1d3h47m, Deposito 34m. Correção: recompilar/flashar Sacada Branca com `nodes/lamp` + shared atual e reboot; conferir `type` no `/api/sensors`. **Confirmado pelo usuário: funcionou** — Sacada Branca passou a type 9/light após reflash com o build atual.
9. **Promoção v1.2.30 (autorizada pelo usuário)**: commitado `hub/src/sensor_registry.cpp` (guard de slot ocupado + correção do slot lido do NVS) no `dev`; bump `FW_VERSION` para `v1.2.30` no shared (`b1dc22a`, pushed em `origin/dev` do submodule). `bridge/` é gitignored e não tem versão versionada para bump. **Concluído**: ponteiro do submodule + docs commitados no `dev` (`34269f7`) e pushed; branch `main_v1.2.30` criada e pushed; merge em `main` (`72c3788`) e tag lightweight `v1.2.30` pushed. `bridge/` (gitignored) não tem versão versionada para bump.

### Trabalho concluído nesta sessão (sessão 12 — Telnet em Powered Mode)

1. Telnet usa `WiFiServer` na porta 23; `console.begin()` inicia o listener e `loop_powered()` aceita clientes/processa comandos.
2. `console.set_banner(DEVICE_NAME)` identifica a sessão remota; `setup_powered()` mostra o IP e a porta quando WiFi está conectado.
3. Build `esp32_c3` passou. A tentativa de upload falhou porque `/dev/ttyACM0` estava ocupado; nenhum processo foi encerrado.

### Trabalho concluído nesta sessão (sessão 11 — dashboard em Powered Mode)

1. Verificado que `setup()` chama `setup_powered()` quando o modo detectado é `POWERED_MODE`.
2. `setup_powered()` já chama `dashboard_begin()`; isso registra `/` e `/docs` e inicia o servidor na porta 80. `loop_powered()` chama `dashboard_loop()` em cada iteração.
3. Nenhuma alteração de código necessária para ativar o dashboard. Acessar `http://<IP-do-node>/` após conectar ao WiFi.

### Trabalho concluído nesta sessão (sessão 10 — avisos de defines duplicados)

1. Removido `-DWIFI_ENABLED` dos envs TCP: `main.cpp` já ativa WiFi quando `TCP_ENABLED` está definido.
2. No C3, mantido somente `WIFI_CHANNEL=4` (valor efetivo anterior; o define `=1` duplicado não era usado no código).
3. Removidas as definições locais duplicadas `WIFI_CONFIG_PORTAL_SSID/PASS` de `config.h`; o valor efetivo já era o default do `shared_config.h`.
4. Validação: builds `esp32_c3`, `esp8266_tcp` e `esp8266_ota` passaram sem avisos de macro redefinida. Ainda há warnings independentes de APIs deprecated e variáveis unused.

### Trabalho concluído nesta sessão (sessão 9 — reinício do acquiry-bat ESP32-C3)

1. **Causa raiz do assert**: stack da placa mostrou `ConsoleOutput::begin()` → `NetworkServer::begin()` → `lwip_socket()` → `sys_mutex_lock()`, antes de `WiFi.mode()` inicializar `Network.begin()`. Movido `console.begin()` para depois de `WiFi.mode(WIFI_STA)` em `nodes/acquiry-bat/src/main.cpp`.
2. **Modo de alimentação**: por decisão do usuário, `platformio.ini` define `-DPOWERED_USB=1` somente em `env:esp32_c3`; `detect_power_source()` consome a flag e retorna `POWERED_MODE`. Outros alvos mantêm a detecção atual.
3. **Robustez adicional**: expiração do portal WiFi em Powered Mode não reinicia e deixa a reconexão para `powered_maintain_wifi()`.
4. **Validação**: `pio run -e esp32_c3` passou; firmware gravado/verificado em `/dev/ttyACM0`. A captura posterior não encontrou linhas de monitor; build ainda avisa redefinição de `WIFI_CHANNEL`.
5. **Próximo passo**: abrir monitor a 115200 antes de resetar a placa e confirmar o banner/boot. O firmware não imprime telemetria continuamente.

### Trabalho concluído nesta sessão (sessão 8 — botão ligar/desligar do hub não chega ao lamp)

1. **Causa raiz** (`shared/src/selectable_node_protocol.*`): `NodeProtocol::callbacks` é membro por instância. O `lamp` (envs `esp8266_espnow`/`esp8266_ota` têm `RADIO_SELECT_ENABLED`) usa `s_radio.callbacks = {...}`, que ficava só no `SelectableNodeProtocol`; `m_espnow` e `m_tcp` continuavam com `nullptr`. Resultado: `on_command` nunca chamado (botão do hub inócuo), `get_sensor_payload` nunca chamado (estado nunca atualiza no hub) e `get_sensor_type` nulo → registra como `SENSOR_TYPE_ONOFF` (TCP) / 0 (ESP-NOW).
2. **Fix**: novo `SelectableNodeProtocol::sync_callbacks()` copiando `callbacks` para `m_espnow` e `m_tcp`, chamado em `set_mode()`, `begin()` e `loop()` (cobre atribuição depois do `begin`).
3. **Defensivo**: `NodeCallbacks callbacks = {}` em `node_protocol.h` — callback ausente é `nullptr` (já checado), não ponteiro indefinido.
4. **Validação**: `pio run -e esp8266_espnow` no `nodes/lamp` SUCCESS. `tests/unit` (native) **não compila por breakage pré-existente** (`platform.h` inclui `ESP8266WiFi.h` no env native, sem mock) — não relacionado a esta mudança.
5. **Bancada pendente**: reflashar o lamp, conferir que o tipo passa a 9 (Lâmpada) no card do hub e que `[lamp] Command received` / `TCP cmd: ON` aparece no serial ao clicar. No hub, `[tcp] Command queued for ...` (modo TCP) ou `[ESP-NOW] cmd to <mac> hop 1/6` (modo ESP-NOW).
6. **Follow-up em aberto**: `dest_for_chip()` (hub) envia unicast ESP32→ESP8266 para o MAC WiFi do registry, enquanto a regra 19 pede derivar o MAC alt (`mywifi_espnow_mac`, hoje sem uso). Não alterado por falta de validação em bancada.

### Trabalho concluído nesta sessão (sessão 7 — comandos Telegram param de responder)

1. **Cursor do Telegram inicializado** (`hub/src/telegram_bot.cpp`): `last_message_received` começava sem valor definido na biblioteca; agora parte de 0.
2. **Conexão TLS encerrada após `getUpdates()`**: força cada resposta/consulta a iniciar conexão limpa, evitando depender de socket persistente potencialmente obsoleto.
3. **Alertas críticos sem repetição contínua**: bateria crítica e fumaça enviam imediatamente ao entrar em condição crítica e só podem enviar de novo após normalizar e reativar.
4. **Relatório diário consolidado** em uma única mensagem, evitando envio serial de uma mensagem por node.
5. **Validação**: `$HOME/.platformio/penv/bin/pio run -e hub_32_ota` passou (RAM 72.004 bytes; flash 1.446.210 bytes). Issue search não encontrou issue existente para esse sintoma.

### Trabalho concluído nesta sessão (sessão 6 — build hub_32_ota)

1. **Callback ESP-NOW do hub** (`hub/src/espnow_handler.cpp`): usa `esp_now_recv_info_t` e `src_addr` em ESP-IDF 5+, mantendo a assinatura antiga para versões anteriores e ESP8266.
2. **Callbacks no shared** (`shared/src/espnow_node_protocol.cpp`): adapta recepção para ESP-IDF 5+ e envio para ESP-IDF 5.5+, preservando APIs antigas e ESP8266.
3. **Validação**: `$HOME/.platformio/penv/bin/pio run -e hub_32_ota` passou. `firmware.bin` tem 1.482.448 bytes e cabe nos slots de 0x1D0000 configurados em `hub/partitions.csv`; não cabe em hubs com partição OTA antiga de 1 MiB (regra 35).

### Trabalho concluído nesta sessão (sessão 5 — gating WiFi/TCP do acquiry-bat)

1. **Semântica dos flags definida**: `WIFI_ENABLED` = conectar ao AP (portal/IP); `TCP_ENABLED` = enviar via TCP. `main.cpp:14-16` define `WIFI_ENABLED` a partir de `TCP_ENABLED` (TCP implica WiFi).
2. **Gates `WIFI_ENABLED` → `TCP_ENABLED` flipados** em `nodes/acquiry-bat/src/main.cpp`: `:50` (decl `s_wifi_radio`), `:93` (get_sensor_type), `:177/:183` (espnow_send_cb), `:191` (handle_espnow_recv), `:291` (espnow_send_data), `:437` (espnow_load_gateway_mac), `:487` (setup radio), `:522` (s_wifi_radio.loop), `:624` (force_repair), `:655/698/741/810` (state machine). Gates restantes em `WIFI_ENABLED`: `:14-16`, `:18` (`#error`), `:441`, `:468` — intencionais (conexão).
3. **`setup()` com gating WiFi**: `wifi_setup()` + espera de IP (com deep-sleep em falha) só sob `#ifdef WIFI_ENABLED` (`:441`/`:468`); no `#else` (ESP-NOW puro) portal só pela tecla de config e sem espera de IP.
4. **Verificação IP/RSSI (sem bug)**: hub lê IP do **tail do payload** em `sensor_registry.cpp:305-310` (`payload_len >= expected+4`); node manda `sizeof(payload_int_t)+4` (`:311-317`) — caminho correto (mesmo padrão extender/presence-bat/soil-moisture). `WiFi.RSSI()` sem conexão = 0 não dispara alerta telegram. Node não envia `MSG_HEARTBEAT` ESP-NOW.
5. **Bloco "herdar canal" concluído** (`main.cpp:484-518`, `#else` de `WIFI_ENABLED`): ESP-NOW puro conecta ao AP **só para herdar o canal** (regra 25) — `WiFi.setAutoReconnect(false)` (evita retentativas que pulam de canal), `WiFi.begin()` com creds salvas + espera curta `WIFI_INHERIT_TIMEOUT_MS` (3000 ms, `config.h`), **sem portal e sem exigir IP**: sucesso → loga canal+IP e segue; falha → `WiFi.disconnect(false, false)` (mantém creds — `disconnect()` simples as apaga no core 3.1.2) e segue no canal atual **sem dormir**; sem creds → segue no canal atual. Base: pesquisa `lib-1` (core Arduino 3.1.2: `WL_CONNECTED` = IP; STA reconecta sozinho e pula canal; `WiFi.channel()` = 1–13).
6. **RSSI guard** (`espnow_send_data`, `main.cpp:305`): enviar `WiFi.RSSI()` só se `WL_CONNECTED`, senão 0 — core retorna 31 (fail) desconectado; 0 não dispara alerta telegram.
7. **Verificação IP/RSSI (sem bug)**: hub lê IP do **tail do payload** em `sensor_registry.cpp:305-310` (`payload_len >= expected+4`); node manda `sizeof(payload_int_t)+4` — caminho correto (mesmo padrão extender/presence-bat/soil-moisture). Node não envia `MSG_HEARTBEAT` ESP-NOW.

### Trabalho concluído nesta sessão (sessão 4 — fix leitura acquiry-bat)

1. **`read_acquiry()` corrigido** (`nodes/acquiry-bat/src/main.cpp:156`): lógica de borda com `static old = !val` forçava `state=1` em todo wake após deep sleep (statics zeram no RAM; pino em GND lia 1). Agora semântica nível+hold: HIGH → 1 (reinicia hold); LOW → mantém 1 por `ACQUIRY_HOLD_TIME_MS` e volta a 0. **Validado em bancada** (GPIO4 em GND → `acquiry=0`). Regra 54 adicionada ao AGENTS.md.

### Trabalho concluído nesta sessão (sessão 3 — remoção de `ext_value`)

1. **`payload_int_t` simplificado** (`shared/src/espnow_protocol.h:71-75`, packed **13 bytes**, antes 17):
   - Removido `uint16_t ext_value`. Campo único `value` agora cobre: **`value ≤ 1` = on/off, `value > 1` = leitura do sensor (0-1024)**. `accepts_command` e `label[12]` mantidos. Semântica do espelho `value ≤ 1 → onoff.state` inalterada.
2. **Writers**: `nodes/acquiry-bat/src/main.cpp` — removidos `pl.ext_value = 0` (TCP `get_sensor_payload`) e `pl->ext_value = 0` (ESP-NOW `send_data`). `shared/src/tcp_node_protocol.cpp` `publish_state()` — JSON sem `doc["ext_value"]` (check `len >= sizeof(payload_int_t)` = 13 bytes, automático).
3. **Hub**: `sensor_registry.cpp` case 13 — removida cópia de `ext_value`; `tcp_radio_handler.cpp` — removidos parses `"ext_value"` (case 13 e default); `web_server.cpp` `/api/sensors` default — removido `state["ext_value"]`.
4. **MQTT**: removida a entity genérica `"ext"` (discovery + state + availability) — com `ext_value` fora do protocolo ela duplicaria a entity `"value"`. Entity única `value` (0/1 = on/off, >1 = leitura). **Nota**: HA pode reter entity órfã `*_ext` até remoção manual/re-discovery.
5. **Dashboard**: `pages.h` — removida row "Ext" do fallback genérico de Detalhes (badge/value/label inalterados).
6. **Docs**: `SPEC_TCP.md` (tabela de campos + tipo 13), `SPEC_LORA.md:68`, `SPEC_ESPNOW.md:144`, `AGENTS.md` regra 53 — struct de 13 bytes sem `ext_value`, semântica `value ≤1/>1` documentada.
7. **Quebra de compat 17→13 bytes**: atualizar hub e node acquiry-bat juntos (regra 17); payload 17 bytes de firmware intermediário é rejeitado nos checks `>= sizeof` do hub novo (e vice-versa).

### Trabalho concluído na sessão 2 — protocolo genérico

1. **`payload_int_t` estendido** (`shared/src/espnow_protocol.h:71-76`, packed **17 bytes na época → 13 após sessão 3**, antes 5):
   - `uint16_t value` + `uint8_t accepts_command` + `char label[12]` (`'\0'`-terminado). `ext_value` foi adicionado aqui e **removido na sessão 3** (ver acima).
   - **Rename `eventEnabled` → `accepts_command`** (0 = somente leitura, 1 = aceita comando OnOff do hub). Zero ocorrências de `eventEnabled` no repo (verificado).
   - `label` = texto dinâmico de estado exibido no card do hub (ex.: "aberto"/"fechado") — decisão do usuário: vai no payload de state (muda com o estado), não no registro.

2. **Node `acquiry-bat`**: `get_sensor_payload()` retorna `payload_int_t` (value/ext_value/accepts_command=0/label); labels via `ACQ_LABEL_ON "aberto"` / `ACQ_LABEL_OFF "fechado"` (`config.h:33-36`); ESP-NOW `send_data` preenche label via strncpy+null-term.

3. **Shared TCP** (`tcp_node_protocol.cpp:398-421`): branch nova em `publish_state()` — se o payload for `payload_int_t` (≥17 bytes), envia `value`/`ext_value`/`state`/`label` no JSON `/node/state`; nodes lamp/switch (1 byte `payload_onoff_t`) inalterados.

4. **Hub**:
   - `sensor_registry.cpp:267-288`: case 13 copia ext_value+label; default genérico sanitiza label após memcpy.
   - `tcp_radio_handler.cpp:427-461`: case 13 + default — `label` opcional no JSON, casts `ext_value` uint8→uint16.
   - `web_server.cpp:413-416` e `:430-436`: `/api/sensors` emite `label` (só se `label[0]`) nos cases 13 e default. **Lacuna menor:** case 13 não emite `ext_value` (cosmético; node hoje envia 0).
   - `pages.h:652-657`: badge do card — label (escHtml) prioriza sobre ATIVA/INATIVA e sobre value; `:882` Detalhes 13 — label prioriza; `:890-895` genérico — linha "Estado" com label.
   - Docs: `SPEC_LORA.md:68`, `SPEC_ESPNOW.md:144`, `SPEC_TCP.md:91+` com struct novo.

5. **Decisões/limites**: MQTT intocado (state topic incompatível se mudasse; label é feature dashboard/API — expor no HA = follow-up). `accepts_command` ainda não altera semântica de comando do hub (follow-up). `label` só gravado em case 13 + default (evita clobber da união, ex.: temp_hum).

6. **Quebra de compat 5→17 bytes**: atualizar hub e node acquiry-bat juntos (regra 17). Firmware antigo × hub novo = payload rejeitado nos checks `>= sizeof`.

### Trabalho concluído nesta sessão (sessão 1 — node + hub + OTA)

1. **Node `nodes/acquiry-bat`** (sensor genérico de aquisição, `SENSOR_TYPE_ACQUIRY = 13`, ESP-NOW **ou** TCP exclusivos) — revisão + correções:
   - **Causa raiz do não-registro em ESP-NOW removida**: `#ifndef WIFI_ENABLED → force_config_portal = true` forçava o portal WiFiManager em todo boot (node nunca entrava no AP → canal errado → PAIR_REQUEST nunca chegava). Agora portal só: tecla, sem SSID salvo, ou falha de conexão.
   - Exclusividade WiFi/TCP × ESP-NOW agora é `#error` (era `#undef` silencioso).
   - `firmware_version` do pair request derivado de `FW_VERSION` (era `0x000A000B` hardcoded).
   - Bateria via ADC (`BATTERY_ADC_PIN -1` = desabilitado por padrão; sem simulação de drift).
   - `delay(1000)`/busy-spin do `STATE_WAIT_ACK` → `delay(50)` por iteração.
   - `platformio.ini`: sem `-I` manual; novo env `[env:esp8266_espnow]` (só `-DESPNOW_ENABLED`).
   - Comentário stale `PIR_HOLD_TIME_MS` corrigido.

2. **Hub** — suporte ao tipo 13 + robustez:
   - `sensor_registry`: payload `payload_int_t.value` → `state.onoff.state`; nomes "Aquisição"/"acquiry".
   - `tcp_radio_handler::handle_state`: aceita `state` bool/uint8 (como o node TCP envia).
   - MQTT: `binary_sensor` entity suffix `acq`, read-only (sem command_topic/optimistic), discovery/state/availability.
   - `/api/sensors`: emite `state`; dashboard: badge ATIVA/INATIVA, ícone 📡, linha em Detalhes.
   - Docs: tabelas de tipo 12/13 em `SPEC_ESPNOW.md`/`SPEC_LORA.md`/`SPEC_TCP.md`.
   - **Fallback genérico em 8 switches por tipo** (`// fallback genérico: tipos novos nunca são descartados`): qualquer tipo desconhecido cai em `value`/`ext_value` (+ espelho `onoff.state` quando 0/1). Nenhum caminho de registro rejeita tipo novo (verificado: sem whitelist).
   - **OTA web `/update` corrigido**: causa do "erro no final do upload" era `delay(500)`+`ESP.restart()` dentro do handler async (morreria antes de drenar a resposta). Agora: resposta com `Connection: close`, `Update.end(true)`, restart agendado via `web_server_request_restart(1500)` no `web_server_loop()`, diagnóstico `Update.errorString()` em begin/write/end (console + `/logs`).
   - OTA capacity visível: boot log `[OTA] free_sketch=%u sketch=%u`; `/api/info` com `free_sketch`/`sketch_size`/`ota_port`.

3. **`compact.md` criado** e `AGENTS.md` com a regra de lê-lo/atualizá-lo por sessão.

### Pendências (próxima sessão)

1. **Rodar builds** (bash indisponível nas sessões 2–3): `cd hub && platformio run -e hub_32 && platformio run -e hub_32_ota`; `cd nodes/acquiry-bat && platformio run -e esp8266 && platformio run -e esp8266_espnow`; `cd tests/unit && platformio test`. Struct final = **13 bytes**; validar que tudo compila.
2. **Commits pendentes** (não executáveis sem bash): commit local no submodule `shared` (branch dev) com o struct novo, depois commit no homeware bumpando o SHA. Sem push em ambos. Nada commitado ainda.
3. **Bancada**: (a) OTA web no hub — upload deve dar 200 + browser sem erro + restart ~1,5s; conferir `/logs` se falhar. (b) espota — se ainda falhar: IP via `scan.py`, firewall, `OTA: erro N` no serial. (c) `acquiry-bat` ESP-NOW: flashar env `esp8266_espnow`, primeiro boot abre portal → configurar → deve parear; card deve mostrar "aberto"/"fechado". (d) Hub com tipo desconhecido (ex.: 99) → genérico com label. (e) Testar TCP do acquiry-bat (JSON `/node/state` com value/label) e conferir no HA se a entity órfã `*_ext` de tipos genéricos precisa de limpeza.
4. **Follow-ups conhecidos** (fora do escopo desta sessão):
   - `/api/restart` e `/api/config/mode` ainda fazem `delay`+`ESP.restart()` no handler async — migrar para `web_server_request_restart()`.
   - Hub ainda ignora `accepts_command` — implementar liberação de comando OnOff quando = 1 (web/telegram/MQTT).
   - Se quiser label no HA: expor como atributo/entity field no MQTT (state topic intocado por compat).
5. Após validação: commit local no `dev` (push só com autorização do usuário). Considerar issues para os follow-ups.

---

## Mapa rápido do que foi tocado nesta sessão

| Arquivo | Mudança |
|---|---|
| `shared/src/espnow_protocol.h` | `payload_int_t` final **13 bytes**: `value` (0/1 = on/off, >1 = leitura) + `accepts_command` (rename de `eventEnabled`) + `label[12]`; `ext_value` removido (sessão 3) |
| `shared/src/tcp_node_protocol.cpp` | `publish_state()` branch `payload_int_t` → JSON com value/state/label |
| `nodes/acquiry-bat/src/main.cpp` | `get_sensor_payload()` + ESP-NOW `send_data` com label |
| `nodes/acquiry-bat/include/config.h` | `ACQ_LABEL_ON/OFF` ("aberto"/"fechado") |
| `hub/src/sensor_registry.cpp` | tipo 13: label; default: sanitiza label |
| `hub/src/tcp_radio_handler.cpp` | 13 + default: label opcional; parses ext_value removidos |
| `hub/src/web_server.cpp` | `/api/sensors` emite label (13 + default); OTA corrigido |
| `hub/src/mqtt_client.cpp` | discovery/state/availability `binary_sensor acq`; entity genérica `ext` removida (sessão 3) |
| `hub/include/pages.h` | badge/ Detalhes: label prioriza; fallback genérico |
| `hub/SPEC_*.md` | tabelas de tipos 12/13 com struct novo |
| `nodes/acquiry-bat/*` | correções de modo ESP-NOW/TCP |
| `compact.md` | este arquivo |
