// CRSF frame encoding and decoding, as INAV 10 reads it (src/main/rx/crsf.c, crsf.h).
//
// A frame is: address, length, type, payload, CRC. "length" counts type,
// payload and CRC. The CRC is CRC-8/DVB-S2 over type and payload.
// Pure C++: no Arduino or ESP-IDF calls, so it is unit-tested on the PC.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

namespace crsf {

constexpr uint32_t kBaud = 420000;  // 8N1, not inverted

constexpr uint8_t kAddrFlightController = 0xC8;
constexpr uint8_t kAddrRadioTransmitter = 0xEA;
constexpr uint8_t kAddrReceiver = 0xEC;

constexpr uint8_t kTypeLinkStatistics = 0x14;
constexpr uint8_t kTypeRcChannelsPacked = 0x16;
constexpr uint8_t kTypeDevicePing = 0x28;
constexpr uint8_t kTypeDeviceInfo = 0x29;
constexpr uint8_t kTypeMspRequest = 0x7A;
constexpr uint8_t kTypeMspResponse = 0x7B;
constexpr uint8_t kTypeMspWrite = 0x7C;

constexpr size_t kNumChannels = 16;
constexpr size_t kMaxFrameSize = 64;  // address + length byte + up to 62
constexpr uint8_t kMinLength = 2;     // type + CRC
constexpr uint8_t kMaxLength = 62;
constexpr size_t kRcFrameSize = 26;         // 2 + type + 22 payload + CRC
constexpr size_t kLinkStatsFrameSize = 14;  // 2 + type + 10 payload + CRC

// Channel values in microseconds that a CRSF frame can carry, after INAV's
// conversion: 881 us (raw 0) to 2159 us (raw 2047).
constexpr uint16_t kMinUs = 881;
constexpr uint16_t kMaxUs = 2159;

using Channels = std::array<uint16_t, kNumChannels>;  // microseconds, CH1 first

// CRC-8/DVB-S2: polynomial 0xD5, initial value 0, not reflected.
uint8_t crc8(const uint8_t* data, size_t len);

// INAV's conversion from a raw 11-bit CRSF value to microseconds:
// (raw * 1024 / 1639) + 881, so 172 -> 988, 992 -> 1500, 1811 -> 2012.
uint16_t rawToUs(uint16_t raw);

// The raw value nearest the standard CRSF line (988 -> 172, 1500 -> 992,
// 2012 -> 1811). Every value in kMinUs..kMaxUs reads back exactly through
// rawToUs(). Below kMinUs gives raw 0, above kMaxUs gives raw 2047.
uint16_t usToRaw(uint16_t us);

using RawChannels = std::array<uint16_t, kNumChannels>;  // 11-bit CRSF values, CH1 first

// Writes a 26-byte RC_CHANNELS_PACKED frame addressed to the FC; returns 26.
size_t encodeRcChannels(const Channels& us, uint8_t* out);

// The same from raw values. Only the low 11 bits are packed, so 0xFFFF (ELRS's
// "unset") goes out as 2047, as it does from a real ELRS receiver's bitfields.
size_t encodeRcChannelsRaw(const RawChannels& raw, uint8_t* out);

// Unpacks the 22-byte payload of RC_CHANNELS_PACKED into raw 11-bit values.
std::array<uint16_t, kNumChannels> unpackChannels(const uint8_t* payload);

struct LinkStats {
  uint8_t uplinkRssiAnt1 = 50;  // dBm, stored as a positive number (50 = -50 dBm)
  uint8_t uplinkRssiAnt2 = 50;
  uint8_t uplinkLq = 100;  // percent
  int8_t uplinkSnr = 10;   // dB
  uint8_t activeAntenna = 0;
  uint8_t rfMode = 4;  // ELRS mode index; INAV only displays it
  uint8_t uplinkTxPower = 3;
  uint8_t downlinkRssi = 50;
  uint8_t downlinkLq = 100;
  int8_t downlinkSnr = 10;
};

// Writes a 14-byte LINK_STATISTICS frame addressed to the FC; returns 14.
size_t encodeLinkStats(const LinkStats& stats, uint8_t* out);

// Finds frames in a byte stream (the FC's telemetry). A frame starts with one
// of the three known addresses; a bad length or CRC drops it and the parser
// looks for the next address byte.
class FrameParser {
 public:
  // Returns true when `byte` completes a frame with a good CRC.
  bool feed(uint8_t byte);

  const uint8_t* frame() const { return buf_; }
  size_t frameSize() const { return size_; }
  uint32_t crcErrors() const { return crcErrors_; }
  uint32_t lengthErrors() const { return lengthErrors_; }

 private:
  uint8_t buf_[kMaxFrameSize] = {};
  size_t pos_ = 0;   // bytes collected of the frame in progress
  size_t size_ = 0;  // size of the last complete frame
  uint32_t crcErrors_ = 0;
  uint32_t lengthErrors_ = 0;
};

}  // namespace crsf
