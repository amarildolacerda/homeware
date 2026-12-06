#ifndef ARDUINO_H
#define ARDUINO_H

#include <stdint.h>

// Stub mínimo para compilar log_buffer.cpp no host (testes unitários).
extern unsigned long g_fake_millis;
inline unsigned long millis() { return g_fake_millis; }

#endif
