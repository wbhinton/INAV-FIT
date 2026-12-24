#include "emulator.h"

#include <cinttypes>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace rxcore {

namespace {

constexpr uint32_t kDefaultRateHz = 150;
constexpr uint32_t kDefaultLinkStatsHz = 10;
constexpr uint32_t kDefaultWatchdogMs = 500;
constexpr int kMaxTokens = 20;

// Safe start-up values (candidate test RX-A4): sticks centred, throttle and every switch low.
crsf::Channels defaultChannels() {
  crsf::Channels ch{};
  ch.fill(1000);
  ch[0] = 1500;  // CH1 aileron
  ch[1] = 1500;  // CH2 elevator
  ch[3] = 1500;  // CH4 rudder
  return ch;     // CH3 throttle and CH5-CH16 at 1000
}

bool parseLong(const char* text, long lo, long hi, long& out) {
  char* end = nullptr;
  const long value = std::strtol(text, &end, 10);
  if (end == text || *end != '\0' || value < lo || value > hi) return false;
  out = value;
  return true;
}

bool parseU32(const char* text, uint32_t& out) {
  char* end = nullptr;
  if (*text == '-') return false;
  const unsigned long value = std::strtoul(text, &end, 0);  // decimal or 0x hex
  if (end == text || *end != '\0' || value > 0xFFFFFFFFul) return false;
  out = static_cast<uint32_t>(value);
  return true;
}

bool parseOnOff(const char* text, bool& out) {
  if (std::strcmp(text, "ON") == 0) {
    out = true;
    return true;
  }
  if (std::strcmp(text, "OFF") == 0) {
    out = false;
    return true;
  }
  return false;
}

const char* switchModeName(SwitchMode mode) {
  switch (mode) {
    case SwitchMode::Hybrid:
      return "HYBRID";
    case SwitchMode::Wide:
      return "WIDE";
    case SwitchMode::Ch8:
      return "8CH";
    case SwitchMode::Ch16:
      return "16CH";
    case SwitchMode::Ch12:
      return "12CH";
  }
  return "?";
}

bool parseSwitchMode(const char* text, SwitchMode& out) {
  const struct {
    const char* name;
    SwitchMode mode;
  } kModes[] = {{"HYBRID", SwitchMode::Hybrid},
                {"WIDE", SwitchMode::Wide},
                {"8CH", SwitchMode::Ch8},
                {"16CH", SwitchMode::Ch16},
                {"12CH", SwitchMode::Ch12}};
  for (const auto& m : kModes) {
    if (std::strcmp(text, m.name) == 0) {
      out = m.mode;
      return true;
    }
  }
  return false;
}

int hexDigit(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

}  // namespace

Emulator::Emulator()
    : channels_(defaultChannels()),
      periodUs_(1000000u / kDefaultRateHz),
      linkStatsPeriodUs_(1000000u / kDefaultLinkStatsHz),
      watchdogMs_(kDefaultWatchdogMs) {}

void Emulator::reply(Sink& sink, const char* fmt, ...) {
  char line[512];  // STATUS is the longest reply
  va_list args;
  va_start(args, fmt);
  std::vsnprintf(line, sizeof line, fmt, args);
  va_end(args);
  sink.toHost(line);
}

void Emulator::begin(uint64_t now_us, Sink& sink, const char* resetReason) {
  resetReason_ = resetReason;
  lastHostUs_ = now_us;
  nextRcUs_ = now_us;
  reply(sink, "HELLO esp32-rx %s proto=%d reset=%s", kFirmwareVersion, kProtocolVersion,
        resetReason_);
}

uint32_t Emulator::slotPeriodUs() const {
  return profile_ == Profile::Elrs ? elrs_.rate().intervalUs : periodUs_;
}

void Emulator::startTx(uint64_t now_us) {
  txOn_ = true;
  nextRcUs_ = now_us;
  nextLinkStatsUs_ = now_us;
}

void Emulator::onHostLine(const char* line, uint64_t now_us, Sink& sink) {
  lastHostUs_ = now_us;  // any line feeds the watchdog
  char buf[kMaxLineLength + 1];
  const size_t len = std::strlen(line);
  if (len > kMaxLineLength) {
    reply(sink, "ERR LINE too long (%u > %u)", static_cast<unsigned>(len),
          static_cast<unsigned>(kMaxLineLength));
    return;
  }
  std::memcpy(buf, line, len + 1);

  char* tokens[kMaxTokens];
  int count = 0;
  char* p = buf;
  while (*p != '\0') {
    while (*p == ' ' || *p == '\t' || *p == '\r') *p++ = '\0';
    if (*p == '\0') break;
    if (count == kMaxTokens) {
      reply(sink, "ERR LINE too many words");
      return;
    }
    tokens[count++] = p;
    while (*p != '\0' && *p != ' ' && *p != '\t' && *p != '\r') ++p;
  }
  if (count == 0) return;
  handleCommand(tokens, count, now_us, sink);
}

void Emulator::handleCommand(char** tok, int n, uint64_t now_us, Sink& sink) {
  const char* cmd = tok[0];
  auto is = [cmd](const char* name) { return std::strcmp(cmd, name) == 0; };
  long a = 0;
  long b = 0;
  long c = 0;
  uint32_t seed = 0;

  if (is("HB")) return;  // heartbeat: feeds the watchdog, no reply

  if (is("PING") && n == 1) {
    reply(sink, "OK PING esp32-rx %s proto=%d t=%" PRIu64 " reset=%s", kFirmwareVersion,
          kProtocolVersion, now_us, resetReason_);
    return;
  }
  if (is("TX") && n == 2) {
    bool on = false;
    if (!parseOnOff(tok[1], on)) return reply(sink, "ERR TX expects ON or OFF");
    if (on && !txOn_) startTx(now_us);
    if (!on) txOn_ = false;
    return reply(sink, "OK TX %s t=%" PRIu64, on ? "ON" : "OFF", now_us);
  }
  if (is("RATE") && n == 2) {
    if (!parseLong(tok[1], 1, 1000, a)) return reply(sink, "ERR RATE expects 1-1000 Hz");
    periodUs_ = 1000000u / static_cast<uint32_t>(a);
    profile_ = Profile::Ideal;
    nextRcUs_ = now_us;
    return reply(sink, "OK RATE %ld profile=IDEAL", a);
  }
  if (is("PROFILE") && n == 2) {
    if (std::strcmp(tok[1], "ELRS") == 0) {
      profile_ = Profile::Elrs;
      elrs_.setRate(elrs_.rate().name);  // start from a dropped link
      reportedState_ = elrs_.state();
    } else if (std::strcmp(tok[1], "IDEAL") == 0) {
      profile_ = Profile::Ideal;
    } else {
      return reply(sink, "ERR PROFILE expects ELRS or IDEAL");
    }
    nextRcUs_ = now_us;
    return reply(sink, "OK PROFILE %s", tok[1]);
  }
  if (is("ELRS") && n == 2) {
    if (!elrs_.setRate(tok[1])) return reply(sink, "ERR ELRS unknown rate %s (see RATES)", tok[1]);
    profile_ = Profile::Elrs;
    reportedState_ = elrs_.state();
    nextRcUs_ = now_us;
    const AirRate& r = elrs_.rate();
    return reply(sink,
                 "OK ELRS %s label=\"%s\" interval_us=%" PRIu32 " sends=%u full=%d tlm_std=1:%u "
                 "disconnect_ms=%u switch=%s",
                 r.name, r.label, r.intervalUs, r.sends, r.fullRes ? 1 : 0, r.stdTlmDenom,
                 r.disconnectMs, switchModeName(elrs_.switchMode()));
  }
  if (is("RATES") && n == 1) {
    char line[kMaxLineLength + 64] = "OK RATES";
    size_t pos = std::strlen(line);
    for (size_t i = 0; i < airRateCount(); ++i) {
      const int w = std::snprintf(line + pos, sizeof line - pos, " %s", airRateAt(i).name);
      if (w < 0 || static_cast<size_t>(w) >= sizeof line - pos) break;
      pos += static_cast<size_t>(w);
    }
    sink.toHost(line);
    return;
  }
  if (is("SWITCH") && n == 2) {
    SwitchMode mode = SwitchMode::Hybrid;
    if (!parseSwitchMode(tok[1], mode)) return reply(sink, "ERR SWITCH expects HYBRID, WIDE, 8CH, 16CH or 12CH");
    if (!elrs_.setSwitchMode(mode)) {
      return reply(sink, "ERR SWITCH %s does not suit %s (%s rates take %s)", tok[1], elrs_.rate().name,
                   elrs_.rate().fullRes ? "Full" : "4-byte",
                   elrs_.rate().fullRes ? "8CH, 16CH or 12CH" : "HYBRID or WIDE");
    }
    return reply(sink, "OK SWITCH %s", tok[1]);
  }
  if (is("TLM") && n == 2) {
    if (std::strcmp(tok[1], "STD") == 0) {
      elrs_.setTlm(TlmRatio::Std);
    } else if (std::strcmp(tok[1], "OFF") == 0) {
      elrs_.setTlm(TlmRatio::Off);
    } else if (std::strcmp(tok[1], "RACE") == 0) {
      elrs_.setTlm(TlmRatio::Race);
    } else if (parseLong(tok[1], 2, 128, a) && (a & (a - 1)) == 0) {
      elrs_.setTlm(TlmRatio::Fixed, static_cast<uint8_t>(a));
    } else {
      return reply(sink, "ERR TLM expects STD, OFF, RACE or 2, 4, 8, 16, 32, 64, 128 (1:N)");
    }
    return reply(sink, "OK TLM %s", tok[1]);
  }
  if (is("LSRATE") && n == 2) {
    if (!parseLong(tok[1], 0, 100, a)) return reply(sink, "ERR LSRATE expects 0-100 Hz");
    linkStatsPeriodUs_ = a == 0 ? 0 : 1000000u / static_cast<uint32_t>(a);
    nextLinkStatsUs_ = now_us;
    return reply(sink, "OK LSRATE %ld", a);
  }
  if (is("LS") && n == 4) {
    if (!parseLong(tok[1], -255, 0, a) || !parseLong(tok[2], 0, 100, b) ||
        !parseLong(tok[3], -128, 127, c)) {
      return reply(sink, "ERR LS expects <rssi dBm -255..0> <lq 0-100> <snr -128..127>");
    }
    linkStats_.uplinkRssiAnt1 = static_cast<uint8_t>(-a);
    linkStats_.uplinkRssiAnt2 = static_cast<uint8_t>(-a);
    linkStats_.uplinkLq = static_cast<uint8_t>(b);  // IDEAL only: ELRS computes its own LQ
    linkStats_.uplinkSnr = static_cast<int8_t>(c);
    elrs_.setRssi(static_cast<int>(a), static_cast<int8_t>(c));
    return reply(sink, "OK LS %ld %ld %ld", a, b, c);
  }
  if (is("CH") && n >= 2 && n <= 1 + static_cast<int>(crsf::kNumChannels)) {
    crsf::Channels next = channels_;
    for (int i = 1; i < n; ++i) {
      if (!parseLong(tok[i], crsf::kMinUs, crsf::kMaxUs, a)) {
        return reply(sink, "ERR CH value %d must be %u-%u us", i, crsf::kMinUs, crsf::kMaxUs);
      }
      next[static_cast<size_t>(i - 1)] = static_cast<uint16_t>(a);
    }
    channels_ = next;
    return reply(sink, "OK CH %d", n - 1);
  }
  if (is("SET") && n == 3) {
    if (!parseLong(tok[1], 1, crsf::kNumChannels, a) ||
        !parseLong(tok[2], crsf::kMinUs, crsf::kMaxUs, b)) {
      return reply(sink, "ERR SET expects <channel 1-16> <%u-%u us>", crsf::kMinUs, crsf::kMaxUs);
    }
    channels_[static_cast<size_t>(a - 1)] = static_cast<uint16_t>(b);
    return reply(sink, "OK SET %ld %ld", a, b);
  }
  if (is("OUTAGE") && n == 2) {
    if (!parseLong(tok[1], 0, 3600000, a)) return reply(sink, "ERR OUTAGE expects 0-3600000 ms");
    faults_.startOutage(now_us, static_cast<uint32_t>(a));
    return reply(sink, "OK OUTAGE %ld t=%" PRIu64, a, now_us);
  }
  if (is("DROP") && n == 3) {
    if (!parseLong(tok[1], 0, 1000, a) || !parseU32(tok[2], seed)) {
      return reply(sink, "ERR DROP expects <permille 0-1000> <seed>");
    }
    faults_.setDrop(static_cast<uint16_t>(a), seed);
    return reply(sink, "OK DROP %ld %" PRIu32 " t=%" PRIu64, a, seed, now_us);
  }
  if (is("BURST") && n == 4) {
    if (!parseLong(tok[1], 0, 1000, a) || !parseLong(tok[2], 0, 1000, b) ||
        !parseU32(tok[3], seed)) {
      return reply(sink, "ERR BURST expects <enter permille> <exit permille> <seed>");
    }
    faults_.setBurst(static_cast<uint16_t>(a), static_cast<uint16_t>(b), seed);
    return reply(sink, "OK BURST %ld %ld %" PRIu32 " t=%" PRIu64, a, b, seed, now_us);
  }
  if (is("CORRUPT") && n == 3) {
    if (!parseLong(tok[1], 0, 1000, a) || !parseU32(tok[2], seed)) {
      return reply(sink, "ERR CORRUPT expects <permille 0-1000> <seed>");
    }
    faults_.setCorrupt(static_cast<uint16_t>(a), seed);
    return reply(sink, "OK CORRUPT %ld %" PRIu32 " t=%" PRIu64, a, seed, now_us);
  }
  if (is("CLEAR") && n == 1) {
    faults_.clear();
    return reply(sink, "OK CLEAR t=%" PRIu64, now_us);
  }
  if (is("WDOG") && n == 2) {
    if (!parseLong(tok[1], 0, 60000, a)) return reply(sink, "ERR WDOG expects 0-60000 ms");
    watchdogMs_ = static_cast<uint32_t>(a);
    return reply(sink, "OK WDOG %ld", a);
  }
  if (is("LOG") && n == 2) {
    if (!parseOnOff(tok[1], log_)) return reply(sink, "ERR LOG expects ON or OFF");
    return reply(sink, "OK LOG %s", log_ ? "ON" : "OFF");
  }
  if (is("RAW") && n == 2) {
    const size_t digits = std::strlen(tok[1]);
    if (digits == 0 || digits % 2 != 0 || digits / 2 > crsf::kMaxFrameSize) {
      return reply(sink, "ERR RAW expects 1-%u bytes as hex", static_cast<unsigned>(crsf::kMaxFrameSize));
    }
    uint8_t bytes[crsf::kMaxFrameSize];
    for (size_t i = 0; i < digits / 2; ++i) {
      const int hi = hexDigit(tok[1][2 * i]);
      const int lo = hexDigit(tok[1][2 * i + 1]);
      if (hi < 0 || lo < 0) return reply(sink, "ERR RAW bad hex digit");
      bytes[i] = static_cast<uint8_t>(hi << 4 | lo);
    }
    sink.toFc(bytes, digits / 2);
    return reply(sink, "OK RAW %u t=%" PRIu64, static_cast<unsigned>(digits / 2), now_us);
  }
  if (is("STATUS") && n == 1) return status(sink);

  reply(sink, "ERR %s unknown command or wrong number of arguments", cmd);
}

void Emulator::status(Sink& sink) {
  const Counters& k = counters_;
  const bool armed = channels_[4] > 1500;
  reply(sink,
        "OK STATUS profile=%s elrs=%s switch=%s tlm=1:%u rx=%s lq=%d"
        " tx=%d slot_us=%" PRIu32 " ls_us=%" PRIu32 " wdog=%" PRIu32
        " log=%d drop=%u burst=%u/%u corrupt=%u slots=%" PRIu32 " sent=%" PRIu32
        " dropped=%" PRIu32 " corrupted=%" PRIu32 " outage=%" PRIu32 " late=%" PRIu32
        " ls=%" PRIu32 " tlm=%" PRIu32 " tlm_crc_err=%" PRIu32,
        profile_ == Profile::Elrs ? "ELRS" : "IDEAL", elrs_.rate().name,
        switchModeName(elrs_.switchMode()), elrs_.tlmDenom(armed), rxStateName(elrs_.state()),
        elrs_.lqPercent(), txOn_ ? 1 : 0, slotPeriodUs(), linkStatsPeriodUs_, watchdogMs_, log_ ? 1 : 0,
        faults_.dropPermille(), faults_.burstEnterPermille(), faults_.burstExitPermille(),
        faults_.corruptPermille(), k.slots, k.sent, k.dropped, k.corrupted, k.outage, k.late,
        k.linkStats, k.telemetry, telemetry_.crcErrors());
}

void Emulator::onFcByte(uint8_t byte, uint64_t now_us, Sink& sink) {
  if (!telemetry_.feed(byte)) return;
  ++counters_.telemetry;
  char line[2 * crsf::kMaxFrameSize + 32];
  int pos = std::snprintf(line, sizeof line, "T %" PRIu64 " ", now_us);
  static const char kHex[] = "0123456789ABCDEF";
  for (size_t i = 0; i < telemetry_.frameSize(); ++i) {
    line[pos++] = kHex[telemetry_.frame()[i] >> 4];
    line[pos++] = kHex[telemetry_.frame()[i] & 0x0F];
  }
  line[pos] = '\0';
  sink.toHost(line);
}

void Emulator::tick(uint64_t now_us, Sink& sink) {
  if (faults_.outageEnded(now_us)) reply(sink, "E %" PRIu64 " OUTAGE_END", now_us);

  if (txOn_ && watchdogMs_ > 0 && now_us - lastHostUs_ > static_cast<uint64_t>(watchdogMs_) * 1000u) {
    txOn_ = false;
    reply(sink, "W %" PRIu64 " watchdog: no host line for %" PRIu32 " ms, TX OFF", now_us, watchdogMs_);
  }
  // ELRS: the air-slot clock always runs, so the receiver model keeps its
  // timeouts and link statistics going while the transmitter is off.
  const bool elrs = profile_ == Profile::Elrs;
  if (elrs && elrs_.poll(now_us)) reportStateChange(now_us, sink);
  if (!elrs && !txOn_) return;

  if (now_us >= nextRcUs_) {
    const uint32_t period = slotPeriodUs();
    const uint64_t behind = now_us - nextRcUs_;
    if (behind >= period) {  // the loop stalled: skip the missed slots, keep the phase
      const uint64_t missed = behind / period;
      counters_.late += static_cast<uint32_t>(missed);
      nextRcUs_ += missed * period;
      if (log_) reply(sink, "LATE %" PRIu64 " %" PRIu64, now_us, missed);
    }
    nextRcUs_ += period;
    if (elrs) {
      elrsSlot(now_us, sink);
    } else {
      sendRcSlot(now_us, sink);
    }
  }
  if (elrs) {
    crsf::LinkStats stats;
    if (elrs_.linkStatsDue(now_us, stats)) {
      uint8_t frame[crsf::kLinkStatsFrameSize];
      crsf::encodeLinkStats(stats, frame);
      sink.toFc(frame, sizeof frame);
      ++counters_.linkStats;
    }
    return;
  }
  if (linkStatsPeriodUs_ > 0 && now_us >= nextLinkStatsUs_) {
    nextLinkStatsUs_ = now_us + linkStatsPeriodUs_;
    sendLinkStats(now_us, sink);
  }
}

void Emulator::sendRcSlot(uint64_t now_us, Sink& sink) {
  ++counters_.slots;
  const FrameAction action = faults_.decide(now_us);
  uint8_t frame[crsf::kRcFrameSize];
  switch (action) {
    case FrameAction::Send:
      crsf::encodeRcChannels(channels_, frame);
      sink.toFc(frame, sizeof frame);
      ++counters_.sent;
      break;
    case FrameAction::Corrupt:
      crsf::encodeRcChannels(channels_, frame);
      frame[crsf::kRcFrameSize - 1] ^= 0xFF;
      sink.toFc(frame, sizeof frame);
      ++counters_.corrupted;
      break;
    case FrameAction::Drop:
      ++counters_.dropped;
      break;
    case FrameAction::Outage:
      ++counters_.outage;
      break;
  }
  if (log_) logSlot(now_us, sink, static_cast<char>(action));
}

void Emulator::logSlot(uint64_t now_us, Sink& sink, char fate) {
  reply(sink, "F %" PRIu64 " %" PRIu32 " %c", now_us, counters_.slots, fate);
}

void Emulator::reportStateChange(uint64_t now_us, Sink& sink) {
  if (elrs_.state() == reportedState_) return;
  reportedState_ = elrs_.state();
  reply(sink, "S %" PRIu64 " %s", now_us, rxStateName(reportedState_));
}

void Emulator::elrsSlot(uint64_t now_us, Sink& sink) {
  // Faults act on the air: DROP, BURST and OUTAGE lose packets, and the
  // receiver model decides what the FC sees. CORRUPT stays a wire fault: it
  // breaks the CRC of a frame the receiver does send.
  const FrameAction action = txOn_ ? faults_.decide(now_us) : FrameAction::Send;
  const bool lost = action == FrameAction::Drop || action == FrameAction::Outage;
  crsf::RawChannels handset{};
  for (size_t i = 0; i < crsf::kNumChannels; ++i) handset[i] = crsf::usToRaw(channels_[i]);

  const SlotResult r = elrs_.slot(now_us, handset, txOn_, lost);
  char fate = r.fate;
  if (txOn_) {
    ++counters_.slots;
    if (action == FrameAction::Drop) ++counters_.dropped;
    if (action == FrameAction::Outage) ++counters_.outage;
    if (fate != 'T' && action == FrameAction::Drop) fate = 'D';
    if (fate != 'T' && action == FrameAction::Outage) fate = 'O';
  }
  if (r.frameOut) {
    uint8_t frame[crsf::kRcFrameSize];
    crsf::encodeRcChannelsRaw(r.raw, frame);
    if (action == FrameAction::Corrupt) {
      frame[crsf::kRcFrameSize - 1] ^= 0xFF;
      ++counters_.corrupted;
      fate = 'C';
    } else {
      ++counters_.sent;
    }
    sink.toFc(frame, sizeof frame);
  }
  reportStateChange(now_us, sink);
  if (log_ && (txOn_ || elrs_.state() != RxState::Disconnected)) logSlot(now_us, sink, fate);
}

void Emulator::sendLinkStats(uint64_t now_us, Sink& sink) {
  if (faults_.outageActive(now_us)) return;  // a silent link sends nothing at all
  uint8_t frame[crsf::kLinkStatsFrameSize];
  crsf::encodeLinkStats(linkStats_, frame);
  sink.toFc(frame, sizeof frame);
  ++counters_.linkStats;
}

}  // namespace rxcore
