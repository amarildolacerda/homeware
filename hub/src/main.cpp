#include <Arduino.h>
#include "platform.h"
#include <WiFiUdp.h>
#include <ArduinoJson.h>
#include "config.h"
#include "sensor_registry.h"
#include "radio_manager.h"
#include "mqtt_client.h"
#ifdef ESPNOW_ENABLED
#include "espnow_handler.h"
#endif
#include "web_server.h"
#include "common_ota.h"
#include "log_buffer.h"
#ifdef LORA_ENABLED
#include "lora_handler.h"
#include "lora_protocol.h"
#endif
#ifdef TCP_ENABLED
#include "tcp_radio_handler.h"
#endif
#if defined(DISPLAY_TTGO) || defined(DISPLAY_HELTEC)
#include "display_handler.h"
#endif
#include "common_console.h"
#include "common_watchdog.h"
#include "device_router.h"
#ifdef TELEGRAM_ENABLED
#include "telegram_bot.h"
#endif
#include "../include/config_store.h"

time_t gateway_ntp_epoch();
bool gateway_ntp_synced();

static const char *TAG = PLATFORM_PREFIX "_gateway";

#ifdef ESP32
// Motivo do reset anterior (sobrevive ao reboot via log_add no boot).
// Permite separar crash/panic e WDT de um ESP.restart() intencional.
static const char* reset_reason_str(esp_reset_reason_t reason) {
    switch (reason) {
        case ESP_RST_POWERON:   return "power-on";
        case ESP_RST_EXT:       return "external pin";
        case ESP_RST_SW:        return "software (ESP.restart)";
        case ESP_RST_PANIC:     return "panic/exception";
        case ESP_RST_INT_WDT:   return "interrupt WDT";
        case ESP_RST_TASK_WDT:  return "task WDT";
        case ESP_RST_WDT:       return "other WDT";
        case ESP_RST_DEEPSLEEP: return "deep sleep";
        case ESP_RST_BROWNOUT:  return "brownout";
        case ESP_RST_SDIO:      return "SDIO";
        case ESP_RST_USB:       return "USB";
        case ESP_RST_JTAG:      return "JTAG";
        case ESP_RST_EFUSE:     return "efuse";
        case ESP_RST_PWR_GLITCH:return "power glitch";
        case ESP_RST_CPU_LOCKUP:return "CPU lockup";
        default:                return "unknown";
    }
}
#endif

static unsigned long s_start_time = 0;
static unsigned long s_last_telemetry = 0;
static bool s_ntp_synced = false;
static unsigned long s_last_ntp_retry = 0;
static time_t s_ntp_epoch = 0;
static unsigned long s_last_time_sync = 0;
static time_t s_browser_epoch = 0;
static unsigned long s_last_rx_change_ms = 0;
// Watchdog de RX a prova de flip-flop: init() no setup()
static StableWatchdog g_hub_rx_wd;

#ifdef ESPNOW_ENABLED
static EspnowHandler s_espnow;
#endif
#ifdef LORA_ENABLED
static LoraHandler s_lora;
#define LORA_PENDING_STATE_MAX 5
static uint8_t s_lora_pending_state_slots[LORA_PENDING_STATE_MAX];
static int s_lora_pending_state_head = 0;
static int s_lora_pending_state_tail = 0;
#endif
#ifdef TCP_ENABLED
static TcpRadioHandler s_tcp;
#endif

RadioManager s_radio_mgr;

void print_help() {
    console.println("\n=== Comandos ===");
    console.println("  h/?  - Esta ajuda");
    console.println("  l    - Listar sensores pareados");
    console.printf( "  p    - Iniciar modo pareamento (%us)\n", PAIRING_WINDOW_MS / 1000);
    console.println("  c    - Limpar TODOS os sensores");
    console.println("  r    - Reiniciar");
    console.println("  b    - Publicar todos os sensores via MQTT");
    console.println("  s    - Status do gateway (+ resumo do dia)");
    console.println("  w    - Forçar portal WiFi");
    console.printf( "  m    - Modo de operacao (atual: %d)\n", op_mode_load());
    console.println("  m 0  - Terminal | m 1 - AP | m 2 - Hibrido");
    console.println("================\n");
}

void handle_console(char c) {
    switch (c) {
        case 'h':
        case 'H':
        case '?':
            print_help();
            break;
            
        case 'l':
        case 'L':
            sensor_registry_print_all();
            break;

        case 'p':
        case 'P':
            if (s_radio_mgr.any_start_pairing()) {
                console.println("Modo pareamento iniciado. LED piscando...");
            } else {
                console.println("Falha: máximo de sensores atingido ou já em pareamento");
            }
            break;
            
        case 'c':
        case 'C':
            sensor_registry_clear_all();
            console.println("Todos os sensores removidos");
            break;
            
        case 'r':
        case 'R':
            log_add("warn", "Reiniciando...");
            console.println("Reiniciando...");
            delay(100);
            ESP.restart();
            break;
            
        case 'b':
        case 'B':
            mqtt_client_publish_all();
            break;
            
        case 's':
        case 'S': {
            console.printf("\n=== Status Gateway ===\n");
            console.printf("Device ID: %s\n", get_gateway_device_id());
            uint8_t sta_mac[6];
            WiFi.macAddress(sta_mac);
            char mac_buf[18];
            mac_to_str(sta_mac, mac_buf, sizeof(mac_buf));
            console.printf("MAC: %s\n", mac_buf);
            console.printf("FW: %s\n", FW_VERSION);
            console.printf("Uptime: %lu s\n", millis() / 1000);
            console.printf("NTP: %s\n", s_ntp_synced ? "sincronizado" : "aguardando...");
            console.printf("Sensores: %d pareados, %d online\n",
                          sensor_registry_count_paired(), sensor_registry_count_online());
            console.printf("Radio RX=%lu ACK=%lu CRC_ERR=%lu\n",
                          s_radio_mgr.total_rx_count(), s_radio_mgr.total_ack_count(), s_radio_mgr.total_crc_errors());
            console.printf("MQTT: %s:%d (%s)\n",
                          mqtt_client_get_host(), mqtt_client_get_port(),
                          mqtt_client_is_connected() ? "conectado" : "desconectado");
            console.printf("WiFi: http://%s ch=%d (RSSI: %d dBm)\n",
                          WiFi.status() == WL_CONNECTED ? WiFi.localIP().toString().c_str() : "desconectado",
                          WiFi.channel(), WiFi.RSSI());
            {
                int op = op_mode_load();
                console.printf("Modo: %d (%s)\n", op,
                    op == 0 ? "Terminal" : op == 1 ? "AP" : "Hibrido");
            }
            console.printf("Pareamento: %s\n", s_radio_mgr.any_pairing_active() ? "ATIVO" : "inativo");
            {
                char summary[1024];
                sensor_registry_daily_summary(summary, sizeof(summary), gateway_ntp_epoch());
                console.println("\n" + String(summary));
            }
            console.printf("========================\n\n");
            break;
        }
            
        case 'w':
        case 'W':
            console.println("Forçando portal WiFi...");
            web_server_wifi_setup(true);
            break;

        case 'm':
        case 'M': {
            int cur = op_mode_load();
            int next = -1;
            if (Serial.available() > 0) {
                char nc = Serial.peek();
                if (nc >= '0' && nc <= '2') {
                    next = nc - '0';
                    Serial.read();
                }
            } else if (console.telnet_available() > 0) {
                char nc = console.telnet_read();
                if (nc >= '0' && nc <= '2') {
                    next = nc - '0';
                }
            }
            if (next >= 0) {
                if (next == cur) {
                    console.printf("Modo ja e %d (%s)\n", cur,
                        cur == 0 ? "Terminal" : cur == 1 ? "AP" : "Hibrido");
                } else {
                    op_mode_save(next);
                    console.printf("Modo alterado: %d -> %d (%s). Reiniciando...\n",
                        cur, next,
                        next == 0 ? "Terminal" : next == 1 ? "AP" : "Hibrido");
                    delay(300);
                    ESP.restart();
                }
            } else {
                console.printf("Modo atual: %d (%s)\n", cur,
                    cur == 0 ? "Terminal" : cur == 1 ? "AP" : "Hibrido");
                console.println("  m 0 - Terminal | m 1 - AP | m 2 - Hibrido");
            }
            break;
        }
    }
}

#ifdef LORA_ENABLED
static void queue_bridge_state(int slot) {
    int next = (s_lora_pending_state_head + 1) % LORA_PENDING_STATE_MAX;
    if (next == s_lora_pending_state_tail) return;
    s_lora_pending_state_slots[s_lora_pending_state_head] = slot;
    s_lora_pending_state_head = next;
}

static void lora_process_bridge_queue(void) {
    while (s_lora_pending_state_tail != s_lora_pending_state_head) {
        int slot = s_lora_pending_state_slots[s_lora_pending_state_tail];
        s_lora_pending_state_tail = (s_lora_pending_state_tail + 1) % LORA_PENDING_STATE_MAX;
        virtual_sensor_t *s = sensor_registry_get(slot);
        if (s && s->paired && mqtt_client_is_connected()) {
            mqtt_client_publish_state(s);
        }
    }
}

static void lora_rx_cb(const uint8_t* data, size_t len, int16_t rssi, void* arg) {
    if (len < LORA_HEADER_SIZE) return;
    const lora_frame_t* frame = (const lora_frame_t*)data;

    int slot = sensor_registry_find_by_mac(frame->sensor_id);

    switch (frame->msg_type) {
        case MSG_PAIR_REQUEST: {
            if (slot < 0) {
                slot = sensor_registry_find_free_slot();
                if (slot < 0) return;
                uint8_t sensor_type = frame->payload_len > 0 ? frame->payload[0] : 0;
                char dev_name[17] = {0};
                if (len >= (int)sizeof(lora_pair_request_t)) {
                    const lora_pair_request_t *req = (const lora_pair_request_t*)data;
                    strncpy(dev_name, req->device_name, sizeof(dev_name) - 1);
                }
                sensor_registry_add(frame->sensor_id, sensor_type, slot, dev_name, HW_CHIP_UNKNOWN, RADIO_LORA);
                if (mqtt_client_is_connected()) {
                    mqtt_client_publish_discovery(sensor_registry_get(slot));
                    mqtt_client_publish_availability(sensor_registry_get(slot), true);
                }
            }
            lora_pair_response_t resp;
            memset(&resp, 0, sizeof(resp));
            resp.msg_type = MSG_PAIR_RESPONSE;
            resp.sequence = frame->sequence;
            memcpy(resp.sensor_id, frame->sensor_id, 6);
            resp.payload_len = 1;
            resp.assigned_slot = slot;
            s_lora.send((const uint8_t*)&resp, sizeof(resp));
            break;
        }
        case MSG_SENSOR_DATA: {
            if (slot >= 0) {
                virtual_sensor_t *s = sensor_registry_get(slot);
                bool was_offline = s && !s->online;
                espnow_header_t hdr;
                memset(&hdr, 0, sizeof(hdr));
                hdr.sequence = frame->sequence;
                hdr.rssi = rssi;
                hdr.payload_len = frame->payload_len;
                sensor_registry_update_state(slot, &hdr, frame->payload, frame->payload_len);
                if (was_offline && s && mqtt_client_is_connected()) {
                    mqtt_client_publish_availability(s, true);
                }
                queue_bridge_state(slot);
            }
            break;
        }
        case MSG_HEARTBEAT: {
            if (slot >= 0) {
                virtual_sensor_t *s = sensor_registry_get(slot);
                if (s) {
                    bool was_offline = !s->online;
                    s->last_seen = millis();
                    s->online = true;
                    if (was_offline && mqtt_client_is_connected()) {
                        mqtt_client_publish_availability(s, true);
                    }
                }
            }
            break;
        }
    }
}
#endif

void setup() {
    Serial.begin(115200);
    delay(1000);
    s_start_time = millis();
    
    pinMode(STATUS_LED_GPIO, OUTPUT);
    digitalWrite(STATUS_LED_GPIO, HIGH);
    pinMode(PAIR_BUTTON_GPIO, INPUT_PULLUP);
    
    console.printf("\n");
    console.printf("============================================\n");
#if defined(LORA_ENABLED) && defined(ESPNOW_ENABLED)
    console.printf("  " PLATFORM_PREFIX " LoRa + ESP-NOW Gateway %s\n", FW_VERSION);
#elif defined(ESPNOW_ENABLED)
    console.printf("  " PLATFORM_PREFIX " ESP-NOW Gateway %s\n", FW_VERSION);
#elif defined(LORA_ENABLED)
    console.printf("  " PLATFORM_PREFIX " LoRa Gateway %s\n", FW_VERSION);
#else
    console.printf("  " PLATFORM_PREFIX " Gateway %s\n", FW_VERSION);
#endif
    console.printf("  Device: %s\n", get_gateway_device_id());
    console.printf("============================================\n");
    
    sensor_registry_init();
    config_store_init();
    mqtt_client_load_config();
    mqtt_client_generate_device_ids();
    // Watchdog de RX: arma apos 60s saudaveis continuos, reinicia apos 5min
    // sem dados (arm_from_start=true: hub que nunca recebe tambem reinicia)
    g_hub_rx_wd.init(WATCHDOG_STABLE_RESET_MS, HUB_RX_WATCHDOG_MS, true);

    console.printf("  Mode: %d (%s)\n", op_mode_load(),
        op_mode_load() == 0 ? "Terminal" : op_mode_load() == 1 ? "AP" : "Hibrido");

    if (!web_server_wifi_setup(false)) {
        console.printf("[%s] WiFi setup failed, restarting...\n", TAG);
        delay(5000);
        ESP.restart();
    }
    
    ota_setup(get_gateway_device_id());
    log_add("info", "OTA: free=%u sketch=%u", ESP.getFreeSketchSpace(), ESP.getSketchSize());
    console.printf("[OTA] free_sketch=%u sketch=%u\n", ESP.getFreeSketchSpace(), ESP.getSketchSize());
    console.begin();
#ifdef ESP32
    {
        esp_reset_reason_t reason = esp_reset_reason();
        console.printf("[BOOT] Reset reason: %s (%d)\n", reset_reason_str(reason), (int)reason);
    }
#endif
    {
        char banner[64];
#if defined(LORA_ENABLED) && defined(ESPNOW_ENABLED)
        snprintf(banner, sizeof(banner), PLATFORM_PREFIX " LoRa + ESP-NOW Gateway %s", FW_VERSION);
#elif defined(ESPNOW_ENABLED)
        snprintf(banner, sizeof(banner), PLATFORM_PREFIX " ESP-NOW Gateway %s", FW_VERSION);
#elif defined(LORA_ENABLED)
        snprintf(banner, sizeof(banner), PLATFORM_PREFIX " LoRa Gateway %s", FW_VERSION);
#else
        snprintf(banner, sizeof(banner), PLATFORM_PREFIX " Gateway %s", FW_VERSION);
#endif
        console.set_banner(banner);
    }
#ifdef ESPNOW_ENABLED
    s_espnow.set_rx_callback(nullptr, nullptr);
    s_radio_mgr.add_radio(RADIO_ESPNOW, &s_espnow);
    console.println("ESPNOW provisioned");
#endif
#ifdef LORA_ENABLED
    s_lora.set_rx_callback(lora_rx_cb, nullptr);
    s_radio_mgr.add_radio(RADIO_LORA, &s_lora);
    console.println("LoRa provisioned");
#endif
#ifdef TCP_ENABLED
    s_radio_mgr.add_radio(RADIO_TCP, &s_tcp);
    console.println("TCP provisioned");
#endif
    log_buffer_init();
#ifdef ESP32
    // log_buffer_init() zera o buffer — logar o motivo do reset DEPOIS dele.
    {
        esp_reset_reason_t reason = esp_reset_reason();
        log_add("info", "Boot: reset reason %s (%d)", reset_reason_str(reason), (int)reason);
    }
#endif
    log_add("info", "m_count=%d types=%d,%d", s_radio_mgr.get_count(),
            s_radio_mgr.get_type(0), s_radio_mgr.get_type(1));
    s_radio_mgr.init_all();
#if defined(DISPLAY_ENABLED) || defined(DISPLAY_TTGO) || defined(DISPLAY_HELTEC)
    display_handler_init();
#endif
    s_radio_mgr.all_announce();
    
    configTime(0, 0, "162.159.200.123", "216.239.35.0");
    console.printf("[%s] NTP: 162.159.200.123 (cloudflare), non-blocking sync\n", TAG);
    
    if (op_mode_load() != OP_MODE_AP) {
        mqtt_client_connect();
    } else {
        console.println("[MQTT] Desabilitado no modo AP");
    }
    
#ifdef TELEGRAM_ENABLED
    telegram_bot_init();
#endif
    
    console.printf("============================================\n");
    console.printf("  Pronto! 'h' para ajuda\n");
    console.printf("  Dashboard: http://%s\n", WiFi.localIP().toString().c_str());
    console.printf("  Telnet: %s:23\n", WiFi.localIP().toString().c_str());
    console.printf("============================================\n\n");
}

void loop() {
    console.loop();
    sensor_registry_flush_if_dirty();

    // Watchdog: only in Terminal and Hybrid (with STA connected)
    // A prova de flip-flop: so (re)arma apos 60s saudaveis continuos; um pico
    // isolado de RX nao desarma o watchdog.
    int cur_op_mode = op_mode_load();
    if (cur_op_mode != OP_MODE_AP && sensor_registry_count_paired() > 0) {
        unsigned long total_rx = s_radio_mgr.total_rx_count();
        static unsigned long s_prev_rx = 0;
        if (total_rx != s_prev_rx) {
            s_prev_rx = total_rx;
            s_last_rx_change_ms = millis();
        }
        if (s_last_rx_change_ms == 0) s_last_rx_change_ms = millis();
        bool rx_healthy = (millis() - s_last_rx_change_ms < HUB_RX_HEALTHY_MS);
        // MQTT só entra na saúde se configurado como obrigatório; sem isso,
        // broker fora do ar não reinicia o hub (nodes e dashboard seguem).
        if (mqtt_client_is_required() && !mqtt_client_is_connected()) rx_healthy = false;
        if (g_hub_rx_wd.check(rx_healthy)) {
            console.printf("[%s] No RX for %lus with %d sensors paired, restarting...\n",
                           TAG, (millis() - s_last_rx_change_ms) / 1000,
                           sensor_registry_count_paired());
            delay(100);
            ESP.restart();
        }
    }
    
    if (Serial.available() > 0) {
        handle_console(Serial.read());
    }
    if (console.telnet_available() > 0) {
        char c = console.telnet_read();
        handle_console(c);
    }
    
    static unsigned long last_button_check = 0;
    static unsigned long press_start = 0;
    if (millis() - last_button_check > 50) {
        last_button_check = millis();
        if (digitalRead(PAIR_BUTTON_GPIO) == LOW) {
            if (press_start == 0) press_start = millis();
            else if (millis() - press_start > 3000) {
                if (!s_radio_mgr.any_pairing_active()) {
                    s_radio_mgr.any_start_pairing();
                }
                press_start = 0;
            }
        } else {
            press_start = 0;
        }
    }
    
    ota_handle();
    web_server_loop();
    web_server_maintain_wifi();
    s_radio_mgr.loop_all();
#ifdef LORA_ENABLED
    lora_process_bridge_queue();
#endif
#if defined(DISPLAY_TTGO) || defined(DISPLAY_HELTEC)
    display_handler_loop();
#endif
    if (op_mode_load() != OP_MODE_AP) {
        mqtt_client_loop();
    }

#ifdef TELEGRAM_ENABLED    
    telegram_bot_loop();
    #endif

    /* LED pisca durante o modo de pareamento */
    {
        static unsigned long s_led_toggle = 0;
        static bool s_led_state = false;
        if (s_radio_mgr.any_pairing_active()) {
            if (millis() - s_led_toggle > 300) {
                s_led_toggle = millis();
                s_led_state = !s_led_state;
                digitalWrite(STATUS_LED_GPIO, s_led_state ? LOW : HIGH);
            }
        }
    }
    
    unsigned long now = millis();
    
    if (now - s_last_telemetry > 30000) {
        s_last_telemetry = now;
        console.printf("[%s] Uptime=%lus RX=%lu ACK=%lu Paired=%d Online=%d MQTT=%d\n",
                      TAG, now / 1000, s_radio_mgr.total_rx_count(), s_radio_mgr.total_ack_count(),
                      sensor_registry_count_paired(), sensor_registry_count_online(),
                      mqtt_client_is_connected());

    }

    if (!s_ntp_synced && millis() - s_last_ntp_retry > NTP_RETRY_INTERVAL_MS) {
        s_last_ntp_retry = millis();
        s_ntp_epoch = time(nullptr);
        if (s_ntp_epoch > 100000) {
            s_ntp_synced = true;
            struct tm *ti = localtime(&s_ntp_epoch);
            console.printf("[%s] NTP synced: %04d-%02d-%02d %02d:%02d:%02d\n",
                TAG, ti->tm_year + 1900, ti->tm_mon + 1, ti->tm_mday,
                ti->tm_hour, ti->tm_min, ti->tm_sec);
        } else {
            console.printf("[%s] NTP sync failed, will retry in %d min\n",
                TAG, NTP_RETRY_INTERVAL_MS / 60000);
        }
    }

    /* Update s_ntp_epoch every loop tick while synced */
    if (s_ntp_synced) {
        s_ntp_epoch = time(nullptr);
    }

    // Rollover dos contadores diários (resumo do dia) — avalia epoch NTP ou browser
    sensor_registry_daily_check(gateway_ntp_epoch());

    // Agenda de reinício (usa NTP ou epoch do browser)
    {
        static unsigned long s_last_agenda_check = 0;
        static uint32_t s_last_agenda_fired_min = 0;
        if (millis() - s_last_agenda_check > 15000) {
            s_last_agenda_check = millis();
            AgendaConfig ag;
            config_agenda_load(&ag);
            if (ag.enabled) {
                time_t epoch = gateway_ntp_epoch();
                if (epoch > 100000) {
                    struct tm *tm = localtime(&epoch);
                    uint8_t mask = ag.days_mask ? ag.days_mask : 0x7F;
                    bool day_ok = (mask & (1 << tm->tm_wday)) != 0;
                    if (day_ok && tm->tm_hour == ag.hour && tm->tm_min == ag.minute) {
                        uint32_t cur_min = (uint32_t)(epoch / 60);
                        if (cur_min != s_last_agenda_fired_min) {
                            s_last_agenda_fired_min = cur_min;
                            console.printf("[AGENDA] Horario %02d:%02d atingido (wday %d), reiniciando hub...\n", ag.hour, ag.minute, tm->tm_wday);
                            log_add("warn", "Agenda: reinicio %02d:%02d", ag.hour, ag.minute);
                            delay(500);
                            ESP.restart();
                        }
                    }
                }
            }
        }
    }

    if (s_ntp_synced && millis() - s_last_time_sync > TIME_SYNC_INTERVAL_MS) {
        s_last_time_sync = millis();
        s_radio_mgr.all_broadcast_time_sync((uint32_t)s_ntp_epoch);
    }
    
    // Broadcast device list to nodes periodically (every 60s)
    static unsigned long s_last_device_list_broadcast = 0;
    if (millis() - s_last_device_list_broadcast > 60000) {
        s_last_device_list_broadcast = millis();
        s_radio_mgr.all_broadcast_device_list();
    }

    delay(1);
}

bool gateway_ntp_synced() { return s_ntp_synced; }
time_t gateway_ntp_epoch() { return s_ntp_synced ? s_ntp_epoch : s_browser_epoch; }

void gateway_set_browser_epoch(time_t epoch) {
    if (epoch > 100000 && !s_ntp_synced) s_browser_epoch = epoch;
}