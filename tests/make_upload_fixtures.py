# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""Create tiny, disposable integration fixtures, without model inference."""
from pathlib import Path
import struct
import wave
import zlib

root = Path(__file__).resolve().parents[1] / 'data' / 'upload-test'
root.mkdir(exist_ok=True)
def chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
pixels = b''.join(b'\0' + bytes([100, 160, 80]) * 64 for _ in range(64))
(root / 'test-reference.png').write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB',64,64,8,2,0,0,0)) + chunk(b'IDAT',zlib.compress(pixels)) + chunk(b'IEND',b''))
with wave.open(str(root / 'test-silence.wav'), 'wb') as out:
    out.setnchannels(1)
    out.setsampwidth(2)
    out.setframerate(16000)
    out.writeframes(b'\0\0' * 16000)
print(root)
