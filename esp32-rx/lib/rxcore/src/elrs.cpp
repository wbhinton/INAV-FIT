#include "elrs.h"

#include <cstring>

namespace rxcore {

namespace {

// ExpressLRS 4.1.0 src/src/common.cpp. Hop intervals are only confirmed for the
// SX1280 table; the 900 MHz and LR1121 FSK rows assume 4 and 2 (affects only
// how many packets a reconnect needs). FHSS channels: 80 at 2.4 GHz, 40 for FCC915.
constexpr AirRate kRates[] = {
    // SX1280, 2.4 GHz
    {"F1000", "F1000", 33, 1000, 1, false, 128, 2500, 2500, 3, -104, 2, 80},
    {"F500", "F500", 32, 2000, 1, false, 128, 2500, 2500, 3, -104, 2, 80},
    {"D500", "D500", 31, 1000, 2, false, 128, 2500, 2500, 3, -104, 2, 80},
    {"D250", "D250", 30, 1000, 4, false, 128, 2500, 2500, 3, -104, 2, 80},
    {"500", "500Hz", 29, 2000, 1, false, 128, 2500, 2500, 3, -105, 4, 80},
    {"333F", "333Hz Full", 28, 3003, 1, true, 128, 2500, 2500, 4, -105, 4, 80},
    {"250", "250Hz", 27, 4000, 1, false, 64, 3000, 2500, 6, -108, 4, 80},
    {"150", "150Hz", 24, 6666, 1, false, 32, 3500, 2500, 10, -112, 4, 80},
    {"100F", "100Hz Full", 23, 10000, 1, true, 32, 3500, 2500, 11, -112, 4, 80},
    {"50", "50Hz", 21, 20000, 1, false, 16, 4000, 2500, 0, -115, 2, 80},
    // LR1121, 2.4 GHz FSK
    {"K1000", "K1000", 36, 1000, 1, false, 128, 2500, 2500, 3, -103, 2, 80},
    {"DK500", "DK500", 35, 1000, 2, false, 128, 2500, 2500, 3, -103, 2, 80},
    {"DK250", "DK250", 34, 1000, 4, false, 128, 2500, 2500, 3, -103, 2, 80},
    // SX127x / LR1121, 900 MHz (FCC915)
    {"900-K1000F", "K1000 Full", 11, 1000, 1, true, 128, 2500, 2500, 3, -101, 2, 40},
    {"900-250", "250Hz", 7, 4000, 1, false, 64, 3500, 2500, 600, -111, 4, 40},
    {"900-200F", "200Hz Full", 6, 5000, 1, true, 64, 3500, 2500, 600, -111, 4, 40},
    {"900-200", "200Hz", 5, 5000, 1, false, 64, 3000, 2500, 600, -112, 4, 40},
    {"900-100F", "100Hz Full", 3, 10000, 1, true, 32, 3500, 2500, 600, -112, 4, 40},
    {"900-100", "100Hz", 2, 10000, 1, false, 32, 3500, 2500, 600, -117, 4, 40},
    {"900-50", "50Hz", 1, 20000, 1, false, 16, 4000, 2500, 600, -120, 4, 40},
    {"900-25", "25Hz", 0, 40000, 1, false, 8, 6000, 4000, 600, -123, 4, 40},
    {"900-D50", "D50Hz", 10, 5000, 4, false, 64, 3000, 2500, 600, -112, 4, 40},
    // LR1121 dual band (X-Band)
    {"X150", "150Hz", 101, 6666, 1, false, 32, 3500, 2500, 10, -112, 4, 80},
    {"X100F", "100Hz Full", 100, 10000, 1, true, 32, 3500, 2500, 11, -112, 4, 80},
};

constexpr uint32_t kSyncConnectedMs = 5000;  // SyncPktIntervalConnected, every rate
constexpr uint32_t kLinkStatsIntervalUs = 100000;  // SEND_LINK_STATS_TO_FC_INTERVAL

uint16_t clamp16(uint16_t v, uint16_t lo, uint16_t hi) { return v < lo ? lo : (v > hi ? hi : v); }

// Arduino map(): integer, truncating.
long arduinoMap(long x, long inMin, long inMax, long outMin, long outMax) {
  return (x - inMin) * (outMax - outMin) / (inMax - inMin) + outMin;
}

uint8_t wideNonceToSwitchIndex(uint32_t nonce) {
  // OTA.cpp HybridWideNonceToSwitchIndex: 0..7, then 0..7 rotated by one.
  // The real nonce is 8 bits; only its low 4 bits matter here.
  return static_cast<uint8_t>(((nonce & 0b111u) + ((nonce >> 3) & 0b1u)) % 8u);
}

}  // namespace

const AirRate* findAirRate(const char* name) {
  for (const AirRate& r : kRates) {
    if (std::strcmp(r.name, name) == 0) return &r;
  }
  return nullptr;
}

size_t airRateCount() { return sizeof kRates / sizeof kRates[0]; }
const AirRate& airRateAt(size_t index) { return kRates[index]; }

const char* rxStateName(RxState state) {
  switch (state) {
    case RxState::Disconnected:
      return "DISCONNECTED";
    case RxState::Tentative:
      return "TENTATIVE";
    case RxState::Connected:
      return "CONNECTED";
  }
  return "?";
}

namespace elrsconv {

uint16_t fmap(uint16_t x, uint16_t inMin, uint16_t inMax, uint16_t outMin, uint16_t outMax) {
  const int32_t result = ((static_cast<int32_t>(x) - inMin) * (outMax - outMin) * 2 / (inMax - inMin) +
                          outMin * 2 + 1) /
                         2;
  return static_cast<uint16_t>(result < 0 ? 0 : (result > 65535 ? 65535 : result));
}

uint16_t uint10ToCrsf(uint16_t v) { return fmap(v, 0, 1023, kStdMin, kStdMax); }
uint16_t crsfToUint10(uint16_t v) { return fmap(v, kStdMin, kStdMax, 0, 1023); }

uint16_t nToCrsf(uint16_t v, uint16_t max) {
  return static_cast<uint16_t>(v * (k2000 - k1000) / max + k1000);
}

uint16_t crsfToN(uint16_t v, uint16_t count) {
  if (v <= k1000) return 0;
  if (v >= k2000) return static_cast<uint16_t>(count - 1);
  return static_cast<uint16_t>((v - k1000) * count / (k2000 - k1000 + 1));
}

uint8_t crsfToSwitch3b(uint16_t v) {
  constexpr uint16_t kBinSize = (kStdMax - kStdMin) / 6;
  if (v < kMid - kBinSize / 4 || v > kMid + kBinSize / 4) return static_cast<uint8_t>(crsfToN(v, 6));
  return 7;
}

uint16_t switch3bToCrsf(uint16_t v) {
  switch (v) {
    case 0:
      return k1000;
    case 5:
      return k2000;
    case 6:
    case 7:
      return kMid;
    default:
      return static_cast<uint16_t>(v * 240 + 391);
  }
}

uint8_t crsfToBit(uint16_t v) { return v > kMid ? 1 : 0; }
uint16_t bitToCrsf(uint8_t v) { return v ? k2000 : k1000; }

}  // namespace elrsconv

// ---- LqCalc ---------------------------------------------------------------

void LqCalc::inc() {
  index_ = static_cast<uint8_t>((index_ + 1) % 100);
  const uint8_t mask = static_cast<uint8_t>(1u << (index_ % 8));
  if (bits_[index_ / 8] & mask) {
    bits_[index_ / 8] = static_cast<uint8_t>(bits_[index_ / 8] & ~mask);
    --count_;
  }
  if (periods_ < 100) ++periods_;
}

void LqCalc::add() {
  if (currentIsSet()) return;
  bits_[index_ / 8] = static_cast<uint8_t>(bits_[index_ / 8] | (1u << (index_ % 8)));
  ++count_;
}

void LqCalc::reset() {
  std::memset(bits_, 0, sizeof bits_);
  count_ = 0;
}

void LqCalc::reset100() {
  reset();
  periods_ = 1;
}

bool LqCalc::currentIsSet() const { return (bits_[index_ / 8] >> (index_ % 8)) & 1u; }

uint8_t LqCalc::lq() const { return static_cast<uint8_t>(count_ * 100u / periods_); }

// ---- ElrsLink -------------------------------------------------------------

ElrsLink::ElrsLink() {
  rate_ = findAirRate("150");
  resetLink();
}

void ElrsLink::resetLink() {
  state_ = RxState::Disconnected;
  nonce_ = 0;
  hybridIndex_ = 0;
  fullResHigh_ = false;
  syncSent_ = false;
  tlmHeard_ = false;
  seenMask_ = 0;
  channelData_.fill(elrsconv::kUnset);
  lq_.reset100();
  lqDvda_.reset100();
  uplinkLq_ = 0;
  lastSlotWasTlm_ = false;
}

bool ElrsLink::setRate(const char* name) {
  const AirRate* r = findAirRate(name);
  if (r == nullptr) return false;
  rate_ = r;
  // ELRS adjusts the switch mode to the packet size of the new rate.
  if (rate_->fullRes) {
    if (switchMode_ == SwitchMode::Hybrid) switchMode_ = SwitchMode::Ch16;
    if (switchMode_ == SwitchMode::Wide) switchMode_ = SwitchMode::Ch8;
  } else if (switchMode_ == SwitchMode::Ch8) {
    switchMode_ = SwitchMode::Wide;
  } else if (switchMode_ == SwitchMode::Ch16 || switchMode_ == SwitchMode::Ch12) {
    switchMode_ = SwitchMode::Hybrid;
  }
  resetLink();  // a rate change drops the link; both ends resync
  return true;
}

bool ElrsLink::setSwitchMode(SwitchMode mode) {
  const bool ota8Mode = mode == SwitchMode::Ch8 || mode == SwitchMode::Ch16 || mode == SwitchMode::Ch12;
  if (ota8Mode != rate_->fullRes) return false;
  switchMode_ = mode;
  // updateSwitchMode() calls ChannelDataReset(): output waits for a full set again.
  channelData_.fill(elrsconv::kUnset);
  seenMask_ = 0;
  return true;
}

void ElrsLink::setTlm(TlmRatio ratio, uint8_t fixedDenom) {
  tlm_ = ratio;
  fixedDenom_ = fixedDenom;
}

void ElrsLink::setRssi(int rssiDbm, int8_t snrDb) {
  rssiDbm_ = rssiDbm;
  snrDb_ = snrDb;
}

uint8_t ElrsLink::tlmDenom(bool armed) const {
  switch (tlm_) {
    case TlmRatio::Std:
      return rate_->stdTlmDenom;
    case TlmRatio::Off:
      return 1;
    case TlmRatio::Race:  // "Race": Std while disarmed, no telemetry while armed
      return armed ? 1 : rate_->stdTlmDenom;
    case TlmRatio::Fixed:
      return fixedDenom_;
  }
  return 1;
}

void ElrsLink::lostConnection() {
  state_ = RxState::Disconnected;
  uplinkLq_ = 0;
  lq_.reset();
  lqDvda_.reset();
  seenMask_ = 0;  // OtaResetChannelDataComplete(); ChannelData itself is kept
}

void ElrsLink::tentativeConnection(uint64_t nowUs) {
  state_ = RxState::Tentative;
  tentativeAtUs_ = nowUs;
  channelData_.fill(elrsconv::kUnset);  // ChannelDataReset()
  seenMask_ = 0;
}

bool ElrsLink::channelsComplete() const {
  // OtaIsChannelDataComplete: OTA4 and 12ch need CH1-12, 8ch CH1-8, 16ch all 16.
  uint16_t need = 0x0FFF;
  if (switchMode_ == SwitchMode::Ch8) need = 0x00FF;
  if (switchMode_ == SwitchMode::Ch16) need = 0xFFFF;
  return (seenMask_ & need) == need;
}

void ElrsLink::encodePacket(const crsf::RawChannels& handset) {
  using namespace elrsconv;
  pktChannels_ = handset;
  pktArmed_ = crsfToBit(handset[4]) != 0;
  if (!rate_->fullRes) {
    if (switchMode_ == SwitchMode::Hybrid) {
      pktSwitchIndex_ = hybridIndex_;
      pktSwitchValue_ = hybridIndex_ == 6 ? crsfToN(handset[11], 16) : crsfToSwitch3b(handset[5 + hybridIndex_]);
      hybridIndex_ = static_cast<uint8_t>((hybridIndex_ + 1) % 7);  // advances per RC packet only
    } else {
      pktSwitchIndex_ = wideNonceToSwitchIndex(nonce_ - 1);
      pktSwitchValue_ = pktSwitchIndex_ == 7 ? 0 : crsfToN(handset[5 + pktSwitchIndex_], 64);
    }
  } else if (switchMode_ == SwitchMode::Ch8) {
    pktHigh_ = false;
  } else {
    pktHigh_ = fullResHigh_;
    fullResHigh_ = !fullResHigh_;  // 12ch and 16ch alternate every RC packet
  }
}

void ElrsLink::unpack() {
  using namespace elrsconv;
  const crsf::RawChannels& h = pktChannels_;
  auto put = [this](size_t ch, uint16_t value) {
    channelData_[ch] = value;
    seenMask_ = static_cast<uint16_t>(seenMask_ | (1u << ch));
  };
  if (!rate_->fullRes) {
    for (size_t ch = 0; ch < 4; ++ch) put(ch, uint10ToCrsf(crsfToUint10(clamp16(h[ch], kStdMin, kStdMax))));
    put(4, bitToCrsf(pktArmed_ ? 1 : 0));
    put(13, channelData_[4]);  // arm copy in CH14 "for consistency with fullres"
    if (switchMode_ == SwitchMode::Hybrid) {
      if (pktSwitchIndex_ >= 6) {
        put(11, nToCrsf(static_cast<uint16_t>(pktSwitchValue_ & 0b1111), 15));
      } else {
        put(5 + pktSwitchIndex_, switch3bToCrsf(static_cast<uint16_t>(pktSwitchValue_ & 0b111)));
      }
    } else if (pktSwitchIndex_ != 7) {  // index 7 carries the TX power
      put(5 + pktSwitchIndex_, nToCrsf(static_cast<uint16_t>(pktSwitchValue_ & 0b111111), 63));
    }
    return;
  }
  // Full resolution: 10 bits on air (11-bit >> 1), back as << 1, no clamp.
  auto tenBit = [&h](size_t ch) { return static_cast<uint16_t>(((h[ch] & 0x7FFu) >> 1) << 1); };
  size_t lowSrc = 0;
  size_t highSrc = 4;
  if (switchMode_ == SwitchMode::Ch12 && pktHigh_) highSrc = 8;
  if (switchMode_ == SwitchMode::Ch16 && pktHigh_) {
    lowSrc = 8;
    highSrc = 12;
  }
  for (size_t i = 0; i < 4; ++i) {
    put(lowSrc + i, tenBit(lowSrc + i));
    put(highSrc + i, tenBit(highSrc + i));
  }
  if (switchMode_ != SwitchMode::Ch16) put(13, bitToCrsf(pktArmed_ ? 1 : 0));  // 16ch has no room for arm
}

crsf::RawChannels ElrsLink::outputChannels() const {
  crsf::RawChannels out = channelData_;
  if (!(rate_->fullRes && switchMode_ == SwitchMode::Ch16)) {
    // SerialCRSF::sendRCFrame: LQ into CH15 and RSSI into CH16.
    using elrsconv::fmap;
    using elrsconv::uint10ToCrsf;
    out[14] = uint10ToCrsf(fmap(uplinkLq_, 0, 100, 0, 1023));
    const long sens = rate_->sensitivityDbm;
    long rssi = rssiDbm_;
    if (rssi < sens) rssi = sens;
    if (rssi > -50) rssi = -50;
    out[15] = uint10ToCrsf(static_cast<uint16_t>(arduinoMap(rssi, sens, -50, 0, 1023)));
  }
  return out;
}

SlotResult ElrsLink::slot(uint64_t nowUs, const crsf::RawChannels& handset, bool txOn, bool lost) {
  SlotResult r;
  const uint32_t n = nonce_++;
  const bool armed = elrsconv::crsfToBit(handset[4]) != 0;
  const uint8_t denom = tlmDenom(armed);
  const bool tlmSlot = denom > 1 && n % denom == 0;
  const uint8_t sends = rate_->sends;
  const bool groupEnd = sends > 1 && n % sends == static_cast<uint32_t>(sends - 1);
  if (!txOn) lost = true;

  if (tlmSlot) {
    // The receiver answers with telemetry in this slot; no RC packet is sent.
    // LQ skips the period (rx_main: only inc() if no telemetry was sent).
    const bool rxSends = state_ != RxState::Disconnected;
    if (rxSends && !lost) {
      tlmHeard_ = true;
      lastTlmUs_ = nowUs;
    }
    if (!rxSends) lq_.inc();
    r.fate = 'T';
  } else {
    // Transmitter: SYNC at its interval, otherwise an RC packet. A transmitter
    // with telemetry off never hears the receiver and keeps the slow interval.
    uint64_t txTimeoutUs = 512000;
    const uint64_t tlmPeriodUs = static_cast<uint64_t>(denom) * rate_->intervalUs;
    if (5 * tlmPeriodUs > txTimeoutUs) txTimeoutUs = 5 * tlmPeriodUs;
    const bool txThinksUp = denom <= 1 || (tlmHeard_ && nowUs - lastTlmUs_ < txTimeoutUs);
    const uint64_t syncIntervalUs =
        static_cast<uint64_t>(txThinksUp ? kSyncConnectedMs : rate_->syncDisconnectedMs) * 1000u;
    const bool isSync = txOn && (!syncSent_ || nowUs - lastSyncUs_ >= syncIntervalUs);
    if (isSync) {
      lastSyncUs_ = nowUs;
      syncSent_ = true;
    } else if (txOn && (sends == 1 || n % sends == 0)) {
      encodePacket(handset);  // DVDA: one new packet per group, repeated
    }

    lq_.inc();
    if (lost) {
      r.fate = txOn ? 'L' : 'X';
    } else {
      lastValidPacketUs_ = nowUs;
      lq_.add();  // any valid packet counts for LQ
      if (isSync) {
        r.fate = 'Y';
        if (state_ == RxState::Disconnected) tentativeConnection(nowUs);
      } else {
        r.fate = 'R';
        if (state_ == RxState::Connected) {  // RC packets are dropped unless connected
          unpack();
          if (sends > 1) {
            if (!lqDvda_.currentIsSet()) lqDvda_.add();
          } else if (channelsComplete()) {
            r.frameOut = true;
          }
        }
      }
    }
    // Tentative becomes connected once enough packets arrive (minLqForChaos).
    if (state_ == RxState::Tentative) {
      const uint32_t hops = static_cast<uint32_t>(rate_->hopInterval) * rate_->fhssChannels;
      const uint32_t minLq = rate_->hopInterval * ((hops + 99) / hops);
      if (lq_.raw() > minLq) state_ = RxState::Connected;
    }
  }

  if (sends > 1) {
    if (groupEnd) {
      // One frame per DVDA group, if any copy of it arrived.
      if (state_ == RxState::Connected && lqDvda_.currentIsSet() && channelsComplete()) {
        r.frameOut = true;
      }
      uplinkLq_ = state_ == RxState::Disconnected ? 0 : lqDvda_.lq();
      lqDvda_.inc();
    }
  } else {
    uplinkLq_ = state_ == RxState::Disconnected ? 0 : lq_.lq();
  }

  if (r.frameOut) {
    r.fate = 'S';
    r.raw = outputChannels();
  }
  return r;
}

bool ElrsLink::poll(uint64_t nowUs) {
  if (state_ == RxState::Connected &&
      nowUs - lastValidPacketUs_ > static_cast<uint64_t>(rate_->disconnectMs) * 1000u) {
    lostConnection();
    return true;
  }
  if (state_ == RxState::Tentative &&
      nowUs - tentativeAtUs_ > static_cast<uint64_t>(rate_->rxLockMs) * 1000u) {
    lostConnection();
    return true;
  }
  return false;
}

bool ElrsLink::linkStatsDue(uint64_t nowUs, crsf::LinkStats& out) {
  if (state_ == RxState::Disconnected) return false;
  if (nowUs - linkStatsSentUs_ <= kLinkStatsIntervalUs) return false;
  linkStatsSentUs_ = nowUs;
  const int rssi = rssiDbm_ > 0 ? 0 : -rssiDbm_;
  out = crsf::LinkStats{};
  out.uplinkRssiAnt1 = static_cast<uint8_t>(rssi > 255 ? 255 : rssi);
  out.uplinkRssiAnt2 = out.uplinkRssiAnt1;
  out.uplinkLq = uplinkLq_;
  out.uplinkSnr = snrDb_;
  out.activeAntenna = 0;
  out.rfMode = rate_->enumRate;
  out.uplinkTxPower = 0;  // not modelled
  out.downlinkRssi = 0;   // the receiver leaves the downlink fields unset
  out.downlinkLq = 0;
  out.downlinkSnr = 0;
  return true;
}

}  // namespace rxcore
