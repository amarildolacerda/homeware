// Teste host do log_buffer do hub: compila o .cpp real com stubs mínimos.
#include "../../hub/src/log_buffer.cpp"

#include <cassert>
#include <cstdio>
#include <string>

unsigned long g_fake_millis = 0;

static const std::string json() { return std::string(log_get_json()); }

static void validate_json(const std::string& s) {
    assert(s.size() > 12);
    assert(s.compare(s.size() - 2, 2, "]}") == 0);

    size_t pos = 0;
    int entries = 0;
    while (true) {
        size_t start = s.find("{\"t\":", pos);
        if (start == std::string::npos) break;
        size_t next = s.find(",{\"t\":", start + 1);
        size_t end = (next == std::string::npos) ? s.size() - 2 : next;
        std::string entry = s.substr(start, end - start);
        assert(entry.size() > 20);
        assert(entry.back() == '}');
        assert(entry.find(",\"msg\":\"") != std::string::npos);
        assert(entry.find("\",\"level\":\"") != std::string::npos);
        int quotes = 0;
        bool escaped = false;
        for (char c : entry) {
            if (escaped) { escaped = false; continue; }
            if (c == '\\') { escaped = true; continue; }
            if (c == '"') quotes++;
        }
        assert(quotes % 2 == 0);  // aspas não escapadas balanceadas
        bool valid_level = entry.find("\"level\":\"info\"}") != std::string::npos ||
                           entry.find("\"level\":\"warn\"}") != std::string::npos ||
                           entry.find("\"level\":\"error\"}") != std::string::npos;
        assert(valid_level);
        entries++;
        if (next == std::string::npos) break;
        pos = next + 1;
    }
    assert(entries > 0);
}

static void test_boot_message_has_single_v() {
    log_buffer_init();
    std::string s = json();
    assert(s.find("Gateway iniciado v1.2.30") != std::string::npos);
    assert(s.find("vv1.2.30") == std::string::npos);
    validate_json(s);
}

static void test_long_messages_are_not_cut_in_the_middle() {
    log_buffer_clear();
    for (int i = 0; i < LOG_BUFFER_SIZE; i++) {
        char msg[96];
        snprintf(msg, sizeof(msg), "[tcp] Command dispatch: device_%02d -> cmd=off slot=%d (remaining=6)", i, i);
        log_add("info", "%s", msg);
    }
    std::string s = json();
    validate_json(s);  // nenhuma linha termina em "(remainin" ou similar
    assert(s.find("device_49") != std::string::npos);  // entradas recentes preservadas
    assert(s.find("(remaining=6)") != std::string::npos);
}

static void test_saturated_buffer_keeps_newest_entries() {
    log_buffer_clear();
    for (int i = 0; i < LOG_BUFFER_SIZE; i++) {
        log_add("error", "linha_%02d 1234567890123456789012345678901234567890123456789012345678901234567890123456789012345678901234567890", i);
    }
    std::string s = json();
    validate_json(s);
    assert(s.find("linha_49") != std::string::npos);
}

static void test_escaped_quotes_and_backslashes() {
    log_buffer_clear();
    log_add("error", "aspas \" e barra \\ no meio");
    std::string s = json();
    validate_json(s);
    assert(s.find("\\\"") != std::string::npos);
    assert(s.find("\\\\") != std::string::npos);
}

int main() {
    test_boot_message_has_single_v();
    test_long_messages_are_not_cut_in_the_middle();
    test_saturated_buffer_keeps_newest_entries();
    test_escaped_quotes_and_backslashes();
    std::puts("log_buffer: 4 testes OK");
    return 0;
}
