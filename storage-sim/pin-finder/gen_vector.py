#!/usr/bin/env python3
"""gen_vector.py - generate a KNOWN-ANSWER Trezor-One storage vector.

Produces a valid (storage_salt, ekeys, pvc) EDEK_PVC entry for a chosen PIN and
chosen hardware salt (UID/OTP), plus a minimal NORCOW storage image, so the
pin-finder can be tested end-to-end with NO real device. Self-contained: uses only
hashlib + pycryptodome, matching decrypt_storage.py's _kek_keiv / try_pin math.

NEVER feed this real device data; it is a test-vector generator. The DEK/SAK and
(by default) UID/OTP/storage-salt are random.

Examples:
  # v5 vector for PIN 492871, write image + print edek/uid/otp
  python3 gen_vector.py --pin 492871 --out-image /tmp/t.bin
  # deterministic (fixed uid/otp/salt) so CI is reproducible
  python3 gen_vector.py --pin 4836 --uid 001122334455667788990011 \
      --otp3 ff..ff --storage-salt 0a0b0c0d --version 5 --out-image /tmp/t.bin
"""
import argparse
import hashlib
import os
import struct
import sys

from Crypto.Cipher import ChaCha20_Poly1305


def kek_keiv(pin: str, hw_salt: bytes, salt4: bytes, version: int):
    """Identical to decrypt_storage.py _kek_keiv."""
    if version >= 5:
        kek = hashlib.pbkdf2_hmac('sha256', pin.encode(), hw_salt + salt4,
                                  20000, dklen=32)
        return kek, b'\x00' * 12
    dk = hashlib.pbkdf2_hmac('sha256', pin.encode(), hw_salt + salt4, 10000,
                             dklen=44)
    return dk[:32], dk[32:44]


def make_edek(pin: str, hw_salt: bytes, salt4: bytes, keys48: bytes,
              version: int) -> bytes:
    kek, keiv = kek_keiv(pin, hw_salt, salt4, version)
    c = ChaCha20_Poly1305.new(key=kek, nonce=keiv)
    ekeys = c.encrypt(keys48)        # 48-byte ciphertext
    tag = c.digest()                 # 16-byte Poly1305 tag
    pvc = tag[:8]
    return salt4 + ekeys + pvc       # 60 bytes


def norcow_item(key: int, value: bytes) -> bytes:
    prefix = struct.pack('<HH', key, len(value))
    body = prefix + value
    pad = (-len(body)) % 4
    return body + b'\x00' * pad


def make_image(edek: bytes, version: int, size: int = 0x200) -> bytes:
    hdr = b'NRC2' + struct.pack('<I', (~version) & 0xFFFFFFFF)
    items = norcow_item(0x0008, struct.pack('<I', version))  # UNAUTH_VERSION
    items += norcow_item(0x0002, edek)                       # EDEK_PVC
    img = hdr + items
    img += b'\xFF' * (size - len(img))                       # free space
    return img


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--pin', required=True, help='PIN (ascii digits)')
    ap.add_argument('--version', type=int, default=5, choices=[4, 5])
    ap.add_argument('--uid', help='12-byte UID hex (default: random)')
    ap.add_argument('--otp3', help='32-byte OTP block 3 hex (default: all 0xFF)')
    ap.add_argument('--storage-salt', help='4-byte storage salt hex (default: random)')
    ap.add_argument('--keys', help='48-byte DEK||SAK hex (default: random)')
    ap.add_argument('--out-image', help='write a NORCOW storage image here')
    ap.add_argument('--out-meta', help='write edek/uid/otp/pin to this file')
    args = ap.parse_args()

    uid = bytes.fromhex(args.uid) if args.uid else os.urandom(12)
    otp3 = bytes.fromhex(args.otp3) if args.otp3 else b'\xFF' * 32
    salt4 = bytes.fromhex(args.storage_salt) if args.storage_salt else os.urandom(4)
    keys48 = bytes.fromhex(args.keys) if args.keys else os.urandom(48)
    assert len(uid) == 12 and len(otp3) == 32 and len(salt4) == 4 and len(keys48) == 48

    hw_salt = hashlib.sha256(uid + otp3).digest()
    edek = make_edek(args.pin, hw_salt, salt4, keys48, args.version)

    # Self-check: re-derive and confirm the PVC matches (proves the vector is
    # internally valid, independent of the pin-finder under test).
    kek, keiv = kek_keiv(args.pin, hw_salt, salt4, args.version)
    c = ChaCha20_Poly1305.new(key=kek, nonce=keiv)
    c.encrypt(keys48)
    assert c.digest()[:8] == edek[52:60], 'self-check failed'

    print(f'PIN         : {args.pin}')
    print(f'KDF version : v{args.version}')
    print(f'UID         : {uid.hex()}')
    print(f'OTP3        : {otp3.hex()}')
    print(f'EDEK (60B)  : {edek.hex()}')
    print(f'PVC         : {edek[52:60].hex()}')

    if args.out_image:
        img = make_image(edek, args.version)
        with open(args.out_image, 'wb') as f:
            f.write(img)
        print(f'image       : {args.out_image} ({len(img)} bytes)')
    if args.out_meta:
        with open(args.out_meta, 'w') as f:
            f.write(f'PIN={args.pin}\nVERSION={args.version}\nUID={uid.hex()}\n'
                    f'OTP3={otp3.hex()}\nEDEK={edek.hex()}\nPVC={edek[52:60].hex()}\n')
        print(f'meta        : {args.out_meta}')


if __name__ == '__main__':
    main()
