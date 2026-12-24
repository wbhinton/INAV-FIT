// The ELRS receiver emulator: RC frame schedule, link statistics, faults,
// harness watchdog, telemetry relay and the text protocol to the harness.
//
// Time comes in as a 64-bit microsecond count and all I/O goes through a
// Sink, so the whole emulator runs unchanged in host unit tests. The
// protocol is documented in esp32-rx/README.md.
#pragma once

#include <cstddef>
#include <cstdint>

#include "crsf.h"
#include "elrs.h"
#include "faults.h"

namespace rxcore {

constexpr const char* kFirmwareVersion = "0.3.1";
constexpr int kProtocolVersion = 2;

// ELRS: behave like an ExpressLRS 4.1 receiver at the chosen packet rate (default).
// IDEAL: one exact frame per slot at RATE Hz, every channel at full resolution.
enum class Profile : uint8_t { Elrs, Ideal };
constexpr size_t kMaxLineLength = 200;  // longest host command, without the newline

// Where the emulator's output goes: CRSF bytes to the FC, text lines to the harness.
class Sink {
 public:
  virtual ~Sink() = default;
  virtual void toFc(const uint8_t* data, size_t len) = 0;
  virtual void toHost(const char* line) = 0;  // one line, without the newline
};

struct Counters {
  uint32_t slots = 0;      // frame slots (ELRS: air slots) while transmitting
  uint32_t sent = 0;       // RC frames sent intact to the FC
  uint32_t dropped = 0;    // slots lost to DROP or BURST (ELRS: air packets)
  uint32_t corrupted = 0;  // RC frames sent with a bad CRC
  uint32_t outage = 0;     // slots silenced by OUTAGE
  uint32_t late = 0;       // slots missed because the loop ran late
  uint32_t linkStats = 0;  // link statistics frames sent
  uint32_t telemetry = 0;  // telemetry frames relayed from the FC
};

class Emulator {
 public:
  Emulator();

  // Says hello to the harness; call once at start-up. resetReason is one word (a string
  // that stays valid): why the board last started, repeated in every PING reply.
  void begin(uint64_t now_us, Sink& sink, const char* resetReason = "unknown");
  // One complete line from the harness, without the newline.
  void onHostLine(const char* line, uint64_t now_us, Sink& sink);
  // One byte received from the FC.
  void onFcByte(uint8_t byte, uint64_t now_us, Sink& sink);
  // Call as often as possible: sends frames that are due and runs the watchdog.
  void tick(uint64_t now_us, Sink& sink);

  bool transmitting() const { return txOn_; }
  const crsf::Channels& channels() const { return channels_; }
  const Counters& counters() const { return counters_; }
  Profile profile() const { return profile_; }
  const ElrsLink& elrs() const { return elrs_; }

 private:
  uint32_t slotPeriodUs() const;
  void elrsSlot(uint64_t now_us, Sink& sink);
  void reportStateChange(uint64_t now_us, Sink& sink);
  void logSlot(uint64_t now_us, Sink& sink, char fate);
  void reply(Sink& sink, const char* fmt, ...) __attribute__((format(printf, 3, 4)));
  void startTx(uint64_t now_us);
  void sendRcSlot(uint64_t now_us, Sink& sink);
  void sendLinkStats(uint64_t now_us, Sink& sink);
  void handleCommand(char** tokens, int count, uint64_t now_us, Sink& sink);
  void status(Sink& sink);

  crsf::Channels channels_{};
  crsf::LinkStats linkStats_{};
  crsf::FrameParser telemetry_{};
  FaultEngine faults_{};
  Counters counters_{};
  ElrsLink elrs_{};
  Profile profile_ = Profile::Elrs;
  RxState reportedState_ = RxState::Disconnected;

  const char* resetReason_ = "unknown";
  bool txOn_ = false;
  bool log_ = false;
  uint32_t periodUs_ = 0;           // IDEAL: RC frame period
  uint32_t linkStatsPeriodUs_ = 0;  // 0: no link statistics
  uint32_t watchdogMs_ = 0;         // 0: watchdog off
  uint64_t nextRcUs_ = 0;
  uint64_t nextLinkStatsUs_ = 0;
  uint64_t lastHostUs_ = 0;
};

}  // namespace rxcore
