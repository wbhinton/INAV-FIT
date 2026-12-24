// ESP32-S3 SuperMini: ELRS receiver emulator for INAV-FIT.
//
// Thin Arduino glue around rxcore::Emulator, which holds all the logic and
// is unit-tested on the PC (esp32-rx/test/host). This file only moves bytes:
// harness lines in and out over native USB CDC, CRSF bytes to and from the
// FC's UART6 over UART1 on GPIO5 (TX) and GPIO6 (RX) (D-016).
#include <Arduino.h>
#include <esp_system.h>
#include <esp_timer.h>

#include "emulator.h"

namespace {

constexpr int kFcTxPin = 5;  // to FC UART6 RX (R6, PC7)
constexpr int kFcRxPin = 6;  // from FC UART6 TX (T6, PC6)

HardwareSerial& fcUart = Serial1;
rxcore::Emulator emulator;

char hostLine[rxcore::kMaxLineLength + 1];
size_t hostLineLen = 0;
bool hostLineOverflow = false;
uint32_t hostLinesLost = 0;  // log lines dropped because the USB buffer was full

class ArduinoSink : public rxcore::Sink {
 public:
  void toFc(const uint8_t* data, size_t len) override { fcUart.write(data, len); }

  // Never block the frame schedule on USB: a line that does not fit is
  // dropped and counted, and the harness sees the gap in the counters.
  void toHost(const char* line) override {
    const size_t len = strlen(line);
    if (static_cast<size_t>(Serial.availableForWrite()) < len + 1) {
      ++hostLinesLost;
      return;
    }
    Serial.write(reinterpret_cast<const uint8_t*>(line), len);
    Serial.write('\n');
  }
};

ArduinoSink sink;

uint64_t nowUs() { return static_cast<uint64_t>(esp_timer_get_time()); }

// Why the board last started, as one word for the PING reply.
const char* resetReason() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON: return "poweron";
    case ESP_RST_EXT: return "pin";
    case ESP_RST_SW: return "software";
    case ESP_RST_PANIC: return "panic";
    case ESP_RST_INT_WDT: return "int_wdt";
    case ESP_RST_TASK_WDT: return "task_wdt";
    case ESP_RST_WDT: return "wdt";
    case ESP_RST_BROWNOUT: return "brownout";
    case ESP_RST_USB: return "usb";
    case ESP_RST_JTAG: return "jtag";
    default: return "other";
  }
}

void readHost() {
  while (Serial.available() > 0) {
    const int c = Serial.read();
    if (c < 0) return;
    if (c == '\n') {
      hostLine[hostLineLen] = '\0';
      if (hostLineOverflow) {
        sink.toHost("ERR LINE too long");
      } else {
        emulator.onHostLine(hostLine, nowUs(), sink);
      }
      hostLineLen = 0;
      hostLineOverflow = false;
    } else if (hostLineLen < rxcore::kMaxLineLength) {
      hostLine[hostLineLen++] = static_cast<char>(c);
    } else {
      hostLineOverflow = true;
    }
  }
}

}  // namespace

void setup() {
  Serial.setTxTimeoutMs(0);  // USB writes never wait for the host
  Serial.begin(115200);      // baud is ignored on native USB CDC
  fcUart.setRxBufferSize(1024);
  fcUart.begin(crsf::kBaud, SERIAL_8N1, kFcRxPin, kFcTxPin);
  emulator.begin(nowUs(), sink, resetReason());
}

void loop() {
  // Busy loop on purpose while transmitting: frame timing comes from polling
  // the 64-bit microsecond timer, so nothing here may block.
  readHost();
  while (fcUart.available() > 0) {
    emulator.onFcByte(static_cast<uint8_t>(fcUart.read()), nowUs(), sink);
  }
  emulator.tick(nowUs(), sink);
  // Between tests nothing is timed: rest, so the chip runs cooler. 1 ms of
  // CRSF is about 42 bytes, well inside the UART buffer.
  if (!emulator.transmitting()) delay(1);
}
