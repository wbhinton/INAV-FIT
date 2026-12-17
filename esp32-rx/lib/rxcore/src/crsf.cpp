#include "crsf.h"

namespace crsf {

uint8_t crc8(const uint8_t* data, size_t len) {
  uint8_t crc = 0;
  for (size_t i = 0; i < len; ++i) {
    crc ^= data[i];
    for (int bit = 0; bit < 8; ++bit) {
      crc = (crc & 0x80) ? static_cast<uint8_t>((crc << 1) ^ 0xD5) : static_cast<uint8_t>(crc << 1);
    }
  }
  return crc;
}

uint16_t rawToUs(uint16_t raw) {
  return static_cast<uint16_t>(static_cast<uint32_t>(raw) * 1024u / 1639u + 881u);
}

uint16_t usToRaw(uint16_t us) {
  if (us < kMinUs) return 0;
  if (us > kMaxUs) return 2047;
  // Round the exact inverse of the standard line (172 -> 988, 1811 -> 2012),
  // raw = (us - 1443204/1639) * 1639/1024, to the nearest integer. That gives
  // the usual 172 / 992 / 1811, and the rounding error (under 0.5 raw, 0.31 us)
  // is too small to move INAV's floor(), so every us in range round-trips.
  const uint32_t scaled = static_cast<uint32_t>(us) * 1639u - 1443204u;
  return static_cast<uint16_t>((scaled + 512u) / 1024u);
}

size_t encodeRcChannels(const Channels& us, uint8_t* out) {
  RawChannels raw{};
  for (size_t i = 0; i < kNumChannels; ++i) raw[i] = usToRaw(us[i]);
  return encodeRcChannelsRaw(raw, out);
}

size_t encodeRcChannelsRaw(const RawChannels& raw, uint8_t* out) {
  out[0] = kAddrFlightController;
  out[1] = static_cast<uint8_t>(kRcFrameSize - 2);
  out[2] = kTypeRcChannelsPacked;
  // 16 channels x 11 bits, least significant bit first: 22 bytes.
  uint32_t bits = 0;
  int bitCount = 0;
  size_t idx = 3;
  for (uint16_t value : raw) {
    bits |= static_cast<uint32_t>(value & 0x7FFu) << bitCount;
    bitCount += 11;
    while (bitCount >= 8) {
      out[idx++] = static_cast<uint8_t>(bits & 0xFF);
      bits >>= 8;
      bitCount -= 8;
    }
  }
  out[kRcFrameSize - 1] = crc8(out + 2, kRcFrameSize - 3);
  return kRcFrameSize;
}

std::array<uint16_t, kNumChannels> unpackChannels(const uint8_t* payload) {
  std::array<uint16_t, kNumChannels> raw{};
  for (size_t ch = 0; ch < kNumChannels; ++ch) {
    const size_t bit = ch * 11;
    const uint32_t word = static_cast<uint32_t>(payload[bit / 8]) |
                          static_cast<uint32_t>(payload[bit / 8 + 1]) << 8 |
                          (bit / 8 + 2 < 22 ? static_cast<uint32_t>(payload[bit / 8 + 2]) << 16 : 0u);
    raw[ch] = static_cast<uint16_t>((word >> (bit % 8)) & 0x7FF);
  }
  return raw;
}

size_t encodeLinkStats(const LinkStats& s, uint8_t* out) {
  out[0] = kAddrFlightController;
  out[1] = static_cast<uint8_t>(kLinkStatsFrameSize - 2);
  out[2] = kTypeLinkStatistics;
  out[3] = s.uplinkRssiAnt1;
  out[4] = s.uplinkRssiAnt2;
  out[5] = s.uplinkLq;
  out[6] = static_cast<uint8_t>(s.uplinkSnr);
  out[7] = s.activeAntenna;
  out[8] = s.rfMode;
  out[9] = s.uplinkTxPower;
  out[10] = s.downlinkRssi;
  out[11] = s.downlinkLq;
  out[12] = static_cast<uint8_t>(s.downlinkSnr);
  out[13] = crc8(out + 2, kLinkStatsFrameSize - 3);
  return kLinkStatsFrameSize;
}

bool FrameParser::feed(uint8_t byte) {
  if (pos_ == 0) {
    if (byte == kAddrFlightController || byte == kAddrRadioTransmitter || byte == kAddrReceiver) {
      buf_[pos_++] = byte;
    }
    return false;
  }
  if (pos_ == 1) {
    if (byte < kMinLength || byte > kMaxLength) {
      ++lengthErrors_;
      pos_ = 0;
      return false;
    }
  }
  buf_[pos_++] = byte;
  if (pos_ < 2 || pos_ < static_cast<size_t>(buf_[1]) + 2) return false;

  const size_t total = pos_;
  pos_ = 0;
  if (crc8(buf_ + 2, total - 3) != buf_[total - 1]) {
    ++crcErrors_;
    return false;
  }
  size_ = total;
  return true;
}

}  // namespace crsf
