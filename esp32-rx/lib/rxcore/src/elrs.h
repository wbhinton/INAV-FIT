// A model of an ExpressLRS link and receiver, as seen from the flight
// controller's UART. Based on ExpressLRS 4.1.0 (tag 4.1.0, July 2026):
// src/src/common.cpp (air rates), src/include/crsf_protocol.h (conversions),
// src/lib/OTA/OTA.cpp (switch modes), src/src/rx_main.cpp and
// src/src/rx-serial/SerialCRSF.cpp (receiver), src/lib/LQCALC/LQCALC.h.
//
// What the FC sees from a real ELRS receiver, and this model reproduces:
// - One RC_CHANNELS_PACKED frame per RC packet received, nothing else: lost
//   packets, telemetry slots and SYNC slots leave gaps; stale frames are never sent.
// - Channel values quantised by the switch mode (Hybrid, Wide, 8ch, 16ch, 12ch).
// - LINK_STATISTICS at most every 100 ms while connected or tentative, none
//   once disconnected.
// - A connection state machine: connected -> disconnected after the rate's
//   DisconnectTimeoutMs without a packet; reconnecting needs a SYNC packet,
//   a few good packets, then a full set of channels before RC frames resume.
//
// Simplifications are listed in esp32-rx/README.md ("ELRS model").
#pragma once

#include <cstddef>
#include <cstdint>

#include "crsf.h"

namespace rxcore {

struct AirRate {
  const char* name;       // our command name, e.g. "250", "F1000", "333F", "900-100F"
  const char* label;      // as the ELRS Lua shows it
  uint8_t enumRate;       // expresslrs_RFrates_e, sent as LINK_STATISTICS rf_mode
  uint32_t intervalUs;    // air slot interval
  uint8_t sends;          // 1, or 2/4 for DVDA rates (each RC packet sent this many times)
  bool fullRes;           // OTA8 "Full" rate: 8ch / 16ch / 12ch switch modes
  uint8_t stdTlmDenom;    // telemetry ratio "Std" for this rate (1:N)
  uint16_t disconnectMs;  // receiver: no packet for this long -> disconnected
  uint16_t rxLockMs;      // receiver: tentative must become connected within this
  uint16_t syncDisconnectedMs;  // transmitter SYNC interval while it thinks the link is down
  int8_t sensitivityDbm;  // RXsensitivity, used to scale RSSI into CH16
  uint8_t hopInterval;    // FHSShopInterval
  uint8_t fhssChannels;   // FHSS channel count of the band
};

const AirRate* findAirRate(const char* name);
size_t airRateCount();
const AirRate& airRateAt(size_t index);

enum class SwitchMode : uint8_t {
  Hybrid,  // OTA4: AUX2-7 6-position, AUX8 16-position, round robin
  Wide,    // OTA4: AUX2-8 64-position, nonce-driven round robin
  Ch8,     // OTA8: CH1-8 10-bit every packet
  Ch16,    // OTA8: CH1-8 and CH9-16 alternate ("16ch Rate/2")
  Ch12,    // OTA8: CH1-4 every packet, CH5-8 and CH9-12 alternate ("12ch Mixed")
};

enum class TlmRatio : uint8_t { Std, Off, Race, Fixed };  // Fixed: 1:fixedDenom

enum class RxState : uint8_t { Disconnected, Tentative, Connected };

const char* rxStateName(RxState state);

// ELRS's own channel conversions (crsf_protocol.h), on 11-bit CRSF values.
namespace elrsconv {
constexpr uint16_t kStdMin = 172;
constexpr uint16_t k1000 = 191;
constexpr uint16_t kMid = 992;
constexpr uint16_t k2000 = 1792;
constexpr uint16_t kStdMax = 1811;
constexpr uint16_t kUnset = 0xFFFF;

uint16_t fmap(uint16_t x, uint16_t inMin, uint16_t inMax, uint16_t outMin, uint16_t outMax);
uint16_t uint10ToCrsf(uint16_t v);
uint16_t crsfToUint10(uint16_t v);
uint16_t nToCrsf(uint16_t v, uint16_t max);
uint16_t crsfToN(uint16_t v, uint16_t count);
uint8_t crsfToSwitch3b(uint16_t v);
uint16_t switch3bToCrsf(uint16_t v);
uint8_t crsfToBit(uint16_t v);
uint16_t bitToCrsf(uint8_t v);
}  // namespace elrsconv

// LQCALC<100>: a 100-period window of "packet received" bits.
class LqCalc {
 public:
  void inc();  // start a new period
  void add();  // a packet arrived in this period
  void reset();
  void reset100();
  bool currentIsSet() const;
  uint8_t lq() const;  // percent
  uint8_t raw() const { return count_; }

 private:
  uint8_t bits_[13] = {};
  uint8_t index_ = 0;
  uint8_t count_ = 0;   // set bits
  uint8_t periods_ = 1;  // periods counted, up to 100
};

// What one air slot produced.
struct SlotResult {
  char fate = 'X';      // T telemetry slot, Y sync, R RC received (no output), S frame out,
                        // L lost, X link off
  bool frameOut = false;
  crsf::RawChannels raw{};  // the frame's channels when frameOut
};

class ElrsLink {
 public:
  ElrsLink();

  bool setRate(const char* name);  // keeps the switch mode family consistent
  bool setSwitchMode(SwitchMode mode);  // false if it does not suit the rate
  void setTlm(TlmRatio ratio, uint8_t fixedDenom = 0);
  void setRssi(int rssiDbm, int8_t snrDb);

  const AirRate& rate() const { return *rate_; }
  SwitchMode switchMode() const { return switchMode_; }
  RxState state() const { return state_; }
  uint8_t uplinkLq() const { return uplinkLq_; }
  uint8_t tlmDenom(bool armed) const;  // effective ratio; 1 = no telemetry
  uint32_t nonce() const { return nonce_; }

  // Runs one air slot. txOn: the transmitter is sending. lost: the uplink
  // packet (or the downlink telemetry in a telemetry slot) is lost.
  SlotResult slot(uint64_t nowUs, const crsf::RawChannels& handset, bool txOn, bool lost);

  // Receiver timeouts (disconnect, tentative lock); true when the state changed.
  bool poll(uint64_t nowUs);
  // The LQ value the receiver would report now (percent).
  int lqPercent() const { return uplinkLq_; }

  // A LINK_STATISTICS frame is due (receiver loop, 100 ms minimum spacing).
  bool linkStatsDue(uint64_t nowUs, crsf::LinkStats& out);

 private:
  void resetLink();
  void lostConnection();
  void tentativeConnection(uint64_t nowUs);
  bool channelsComplete() const;
  void unpack();  // receiver side of the packet in the air
  void encodePacket(const crsf::RawChannels& handset);
  crsf::RawChannels outputChannels() const;

  const AirRate* rate_ = nullptr;
  SwitchMode switchMode_ = SwitchMode::Hybrid;
  TlmRatio tlm_ = TlmRatio::Std;
  uint8_t fixedDenom_ = 0;
  int rssiDbm_ = -50;
  int8_t snrDb_ = 10;

  // Transmitter
  uint32_t nonce_ = 0;
  uint8_t hybridIndex_ = 0;
  bool fullResHigh_ = false;
  uint64_t lastSyncUs_ = 0;
  bool syncSent_ = false;
  uint64_t lastTlmUs_ = 0;  // transmitter last heard telemetry
  bool tlmHeard_ = false;
  // The packet in the air (also repeated across a DVDA group).
  uint8_t pktSwitchIndex_ = 0;
  uint16_t pktSwitchValue_ = 0;
  bool pktHigh_ = false;
  crsf::RawChannels pktChannels_{};
  bool pktArmed_ = false;

  // Receiver
  RxState state_ = RxState::Disconnected;
  uint64_t lastValidPacketUs_ = 0;
  uint64_t tentativeAtUs_ = 0;
  crsf::RawChannels channelData_{};
  uint16_t seenMask_ = 0;  // channels received since the last tentative connection
  LqCalc lq_;
  LqCalc lqDvda_;
  bool dvdaGotOne_ = false;
  uint8_t uplinkLq_ = 0;
  bool lastSlotWasTlm_ = false;
  uint64_t linkStatsSentUs_ = 0;
};

}  // namespace rxcore
