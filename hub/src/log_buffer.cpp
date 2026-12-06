#include "log_buffer.h"
#include "config.h"
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

typedef struct {
    unsigned long time;
    char msg[LOG_MSG_MAX];
    char level[8];
} log_entry_t;

static log_entry_t s_buffer[LOG_BUFFER_SIZE];
static int s_head = 0;
static int s_count = 0;
static char s_json[6144];

void log_buffer_init() {
    s_head = 0;
    s_count = 0;
    log_add("info", "Gateway iniciado " FW_VERSION);
}

void log_buffer_clear() {
    s_head = 0;
    s_count = 0;
}

void log_add(const char *level, const char *fmt, ...) {
    va_list args;
    va_start(args, fmt);
    vsnprintf(s_buffer[s_head].msg, LOG_MSG_MAX, fmt, args);
    va_end(args);
    s_buffer[s_head].time = millis();
    strncpy(s_buffer[s_head].level, level, sizeof(s_buffer[s_head].level) - 1);
    s_buffer[s_head].level[sizeof(s_buffer[s_head].level) - 1] = '\0';
    s_head = (s_head + 1) % LOG_BUFFER_SIZE;
    if (s_count < LOG_BUFFER_SIZE) s_count++;
}

// Escapa aspas/contrabarras sem estourar o destino; NUNCA devolve string pela metade.
static void escape_message(const char *src, char *dst, size_t dst_size) {
    size_t j = 0;
    for (size_t i = 0; src[i] && j + 2 < dst_size; i++) {
        char c = src[i];
        if (c == '"' || c == '\\') {
            dst[j++] = '\\';
        }
        dst[j++] = c;
    }
    dst[j] = '\0';
}

static int entry_len(const log_entry_t *entry, char *esc, size_t esc_size) {
    escape_message(entry->msg, esc, esc_size);
    return snprintf(nullptr, 0, "{\"t\":%lu,\"msg\":\"%s\",\"level\":\"%s\"}",
                    entry->time, esc, entry->level);
}

static void write_entry(char *dst, size_t dst_size, int *pos, const log_entry_t *entry) {
    char esc[LOG_MSG_MAX * 2 + 1];
    escape_message(entry->msg, esc, sizeof(esc));
    *pos += snprintf(dst + *pos, dst_size - *pos,
                     "{\"t\":%lu,\"msg\":\"%s\",\"level\":\"%s\"}",
                     entry->time, esc, entry->level);
}

const char* log_get_json() {
    // Cabeçalho {"logs":[ (9), rodapé ]} (2) e terminador (1).
    const size_t budget = sizeof(s_json) - 12;
    const int start = (s_count < LOG_BUFFER_SIZE) ? 0 : s_head;
    const int count = s_count;

    // Conta de trás para frente: só entram entradas COMPLETAS, privilegiando
    // as mais recentes. Evita cortar uma mensagem no meio quando o buffer enche.
    char esc[LOG_MSG_MAX * 2 + 1];
    int keep = 0;
    size_t used = 0;
    for (int i = count - 1; i >= 0; i--) {
        const log_entry_t *entry = &s_buffer[(start + i) % LOG_BUFFER_SIZE];
        int len = entry_len(entry, esc, sizeof(esc));
        if (len < 0) break;
        size_t need = (size_t)len + (keep > 0 ? 1u : 0u);  // vírgula separadora
        if (used + need > budget) break;
        used += need;
        keep++;
    }

    int pos = snprintf(s_json, sizeof(s_json), "{\"logs\":[");
    const int first = count - keep;
    for (int i = first; i < count; i++) {
        if (pos >= (int)sizeof(s_json)) break;
        if (i > first) s_json[pos++] = ',';
        write_entry(s_json, sizeof(s_json), &pos, &s_buffer[(start + i) % LOG_BUFFER_SIZE]);
    }
    if (pos > (int)sizeof(s_json) - 2) pos = (int)sizeof(s_json) - 2;
    s_json[pos++] = ']';
    s_json[pos++] = '}';
    s_json[pos] = '\0';
    return s_json;
}
