// CRSF encoding against INAV 10's decoder (rx/crsf.c, maintenance-10.x).
#include <cstring>

#include "check.h"
#include "crsf.h"

namespace {

// INAV's crsfReadRawRC(), copied as written, as an independent oracle.
uint16_t inavReadRawRc(uint16_t raw) { return static_cast<uint16_t>((raw * 1024 / 1639) + 881); }

const uint8_t kCheckString[] = {'1', '2', '3', '4', '5', '6', '7', '8', '9'};

}  // namespace

TEST(crc8_matches_dvb_s2_check_value) {
  // The catalogued check value of CRC-8/DVB-S2 for "123456789".
  CHECK_EQ(crsf::crc8(kCheckString, sizeof kCheckString), 0xBC);
  CHECK_EQ(crsf::crc8(nullptr, 0), 0x00);
}

TEST(standard_points_map_to_standard_raw_values) {
  CHECK_EQ(crsf::usToRaw(988), 172);
  CHECK_EQ(crsf::usToRaw(1500), 992);
  CHECK_EQ(crsf::usToRaw(2012), 1811);
  CHECK_EQ(crsf::rawToUs(172), 988);
  CHECK_EQ(crsf::rawToUs(992), 1500);
  CHECK_EQ(crsf::rawToUs(1811), 2012);
}

TEST(every_us_in_range_round_trips_through_inav) {
  int mismatches = 0;
  for (uint32_t us = crsf::kMinUs; us <= crsf::kMaxUs; ++us) {
    const uint16_t raw = crsf::usToRaw(static_cast<uint16_t>(us));
    if (raw > 2047 || inavReadRawRc(raw) != us) ++mismatches;
  }
  CHECK_EQ(mismatches, 0);
  CHECK_EQ(crsf::rawToUs(0), crsf::kMinUs);
  CHECK_EQ(crsf::rawToUs(2047), crsf::kMaxUs);
}

TEST(out_of_range_us_is_clamped) {
  CHECK_EQ(crsf::usToRaw(0), 0);
  CHECK_EQ(crsf::usToRaw(880), 0);
  CHECK_EQ(crsf::usToRaw(2160), 2047);
  CHECK_EQ(crsf::usToRaw(65535), 2047);
}

TEST(rc_frame_header_length_and_crc) {
  crsf::Channels ch{};
  ch.fill(1500);
  uint8_t frame[crsf::kRcFrameSize];
  CHECK_EQ(crsf::encodeRcChannels(ch, frame), crsf::kRcFrameSize);
  CHECK_EQ(frame[0], 0xC8);
  CHECK_EQ(frame[1], 24);  // type + 22 payload + CRC
  CHECK_EQ(frame[2], 0x16);
  CHECK_EQ(frame[25], crsf::crc8(frame + 2, 23));
}

TEST(rc_frame_packs_11_bits_lsb_first) {
  // Raw 2046 (0x7FE) in one channel, raw 0 everywhere else; bytes worked out by hand.
  crsf::Channels ch{};
  uint8_t frame[crsf::kRcFrameSize];
  const uint8_t* payload = frame + 3;

  ch.fill(0);
  ch[0] = crsf::kMaxUs;  // CH1: bits 0-10
  crsf::encodeRcChannels(ch, frame);
  CHECK_EQ(payload[0], 0xFE);
  CHECK_EQ(payload[1], 0x07);
  CHECK_EQ(payload[2], 0x00);

  ch.fill(0);
  ch[1] = crsf::kMaxUs;  // CH2: bits 11-21
  crsf::encodeRcChannels(ch, frame);
  CHECK_EQ(payload[0], 0x00);
  CHECK_EQ(payload[1], 0xF0);
  CHECK_EQ(payload[2], 0x3F);
  CHECK_EQ(payload[3], 0x00);

  ch.fill(0);
  ch[15] = crsf::kMaxUs;  // CH16: bits 165-175
  crsf::encodeRcChannels(ch, frame);
  CHECK_EQ(payload[19], 0x00);
  CHECK_EQ(payload[20], 0xC0);
  CHECK_EQ(payload[21], 0xFF);
}

TEST(rc_frame_channels_decode_as_inav_reads_them) {
  crsf::Channels ch{};
  for (size_t i = 0; i < crsf::kNumChannels; ++i) {
    ch[i] = static_cast<uint16_t>(990 + 67 * i);  // a distinct value per channel
  }
  uint8_t frame[crsf::kRcFrameSize];
  crsf::encodeRcChannels(ch, frame);
  const auto raw = crsf::unpackChannels(frame + 3);
  for (size_t i = 0; i < crsf::kNumChannels; ++i) CHECK_EQ(inavReadRawRc(raw[i]), ch[i]);
}

TEST(link_stats_frame_layout) {
  crsf::LinkStats s;
  s.uplinkRssiAnt1 = 70;
  s.uplinkRssiAnt2 = 71;
  s.uplinkLq = 42;
  s.uplinkSnr = -5;
  s.activeAntenna = 1;
  s.rfMode = 6;
  s.uplinkTxPower = 2;
  s.downlinkRssi = 80;
  s.downlinkLq = 90;
  s.downlinkSnr = 7;
  uint8_t frame[crsf::kLinkStatsFrameSize];
  CHECK_EQ(crsf::encodeLinkStats(s, frame), crsf::kLinkStatsFrameSize);
  const uint8_t expected[13] = {0xC8, 12, 0x14, 70, 71, 42, 0xFB, 1, 6, 2, 80, 90, 7};
  CHECK(std::memcmp(frame, expected, sizeof expected) == 0);
  CHECK_EQ(frame[13], crsf::crc8(frame + 2, 11));
}

TEST(parser_finds_frames_after_garbage) {
  crsf::Channels ch{};
  ch.fill(1500);
  uint8_t frame[crsf::kRcFrameSize];
  crsf::encodeRcChannels(ch, frame);

  crsf::FrameParser parser;
  const uint8_t junk[] = {0x00, 0x55, 0xFF, 0x13};
  for (uint8_t b : junk) CHECK(!parser.feed(b));
  int complete = 0;
  for (size_t i = 0; i < sizeof frame; ++i) {
    if (parser.feed(frame[i])) ++complete;
  }
  CHECK_EQ(complete, 1);
  CHECK_EQ(parser.frameSize(), crsf::kRcFrameSize);
  CHECK(std::memcmp(parser.frame(), frame, sizeof frame) == 0);
}

TEST(parser_rejects_bad_crc_and_bad_length) {
  uint8_t frame[crsf::kLinkStatsFrameSize];
  crsf::encodeLinkStats(crsf::LinkStats{}, frame);
  frame[13] ^= 0x01;

  crsf::FrameParser parser;
  bool any = false;
  for (uint8_t b : frame) any = parser.feed(b) || any;
  CHECK(!any);
  CHECK_EQ(parser.crcErrors(), 1u);

  CHECK(!parser.feed(0xC8));
  CHECK(!parser.feed(63));  // longer than any CRSF frame
  CHECK_EQ(parser.lengthErrors(), 1u);

  // A good frame straight after still parses.
  frame[13] ^= 0x01;
  int complete = 0;
  for (uint8_t b : frame) complete += parser.feed(b) ? 1 : 0;
  CHECK_EQ(complete, 1);
}
