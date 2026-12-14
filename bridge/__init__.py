"""X-Plane <-> INAV flight controller bridge.

The core (MSP framing, MSP_SIMULATOR codec, fault transforms) stays free of
X-Plane and hardware calls so it can be tested offline with recorded data.
"""
