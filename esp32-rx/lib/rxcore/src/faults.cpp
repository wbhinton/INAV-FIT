#include "faults.h"

namespace rxcore {

void FaultEngine::clear() {
  outage_ = false;
  outageEndUs_ = 0;
  dropPermille_ = 0;
  corruptPermille_ = 0;
  burstEnter_ = 0;
  burstExit_ = 0;
  burstBad_ = false;
}

void FaultEngine::startOutage(uint64_t now_us, uint32_t duration_ms) {
  outage_ = true;
  outageEndUs_ = duration_ms == 0 ? 0 : now_us + static_cast<uint64_t>(duration_ms) * 1000u;
}

void FaultEngine::setDrop(uint16_t permille, uint32_t seed) {
  dropPermille_ = permille;
  dropRng_.reseed(seed);
}

void FaultEngine::setBurst(uint16_t enterPermille, uint16_t exitPermille, uint32_t seed) {
  burstEnter_ = enterPermille;
  burstExit_ = exitPermille;
  burstBad_ = false;
  burstRng_.reseed(seed);
}

void FaultEngine::setCorrupt(uint16_t permille, uint32_t seed) {
  corruptPermille_ = permille;
  corruptRng_.reseed(seed);
}

bool FaultEngine::outageActive(uint64_t now_us) const {
  return outage_ && (outageEndUs_ == 0 || now_us < outageEndUs_);
}

bool FaultEngine::outageEnded(uint64_t now_us) {
  if (outage_ && outageEndUs_ != 0 && now_us >= outageEndUs_) {
    outage_ = false;
    outageEndUs_ = 0;
    return true;
  }
  return false;
}

FrameAction FaultEngine::decide(uint64_t now_us) {
  if (outageActive(now_us)) return FrameAction::Outage;
  // Draw every generator once per slot, whatever the outcome, so each fault's
  // pattern depends only on its own seed and the slot count.
  bool burstLost = false;
  if (burstEnter_ > 0 || burstBad_) {
    burstBad_ = burstBad_ ? !burstRng_.chance(burstExit_) : burstRng_.chance(burstEnter_);
    burstLost = burstBad_;
  }
  const bool dropped = dropPermille_ > 0 && dropRng_.chance(dropPermille_);
  const bool corrupted = corruptPermille_ > 0 && corruptRng_.chance(corruptPermille_);
  if (burstLost || dropped) return FrameAction::Drop;
  if (corrupted) return FrameAction::Corrupt;
  return FrameAction::Send;
}

}  // namespace rxcore
