# bridge

X-Plane <-> FC bridge. Packs and parses MSP_SIMULATOR frames, applies sensor-fault transforms, timestamps and logs every frame. Python first; Rust if the Phase 0 timing spike shows Python cannot hold 50-100 Hz.
