#!/usr/bin/env python
"""Offline decryptor for a Trezor-legacy v4 storage dump (the rehearsal
counterpart of make_storage.py, and the template for the locked-device run).

Parse a norcow sector image, take the (0,2) salt/EDEK/PVC entry, derive
KEK/KEIV from a candidate PIN (or brute-force a range), check the PVC,
decrypt the protected entries with the recovered DEK, print the mnemonic.

Usage:
  known PIN:   decrypt_storage.py storage.bin --pin <PIN> --uid <hex> [--otp3 <hex>]
  brute-force: decrypt_storage.py storage.bin --brute 0000-9999 --uid <hex> [--otp3 <hex>]

For the real locked device: --uid/--otp3 come from the dump/OTP read,
and the sector image comes from the glitch-2 flash dump at 0x08008000.

--uid is the 12 bytes AS READ from 0x1FFF7A10.  Since 2026-12-02 21:10 the three UID words are
reversed here before hashing (hw_salt_from_dump): the firmware reads them from 0x1FFF7A18 down.
Until that fix every run of this tool hashed the dump order and could never match a real device.
"""
import argparse
import hashlib
import hmac
import itertools
import struct
import sys
import time

from Crypto.Cipher import ChaCha20_Poly1305

import bl_norcow_parse as norcow   # reuse the one correct norcow walker (ALIGN=4 on the F2 build)


NORCOW_MAGIC = 0x3243524E
BLOCK = 16
SMALL_ITEM_MAX = 12
K_EDEK_PVC = 0x0002
K_VERSION = 0x0004
K_MNEMONIC = 0x0102


def parse_items(img: bytes) -> dict:
    # NORCOW is append-only / copy-on-write: a key is "updated" by marking the old
    # entry deleted (key 0x0000) and appending a new one, so the ACTIVE value is the
    # LAST non-deleted entry with that key. Reuse bl_norcow_parse.walk (F2 ALIGN=4),
    # which skips deleted items and stops at free space — the old inline parser assumed
    # 16-byte blocks and broke on the first deleted item.
    magic = img[:4]
    if magic != b'NRC2':
        sys.exit(f'bad norcow magic {magic!r} (expected b"NRC2") — '
                 f'wrong offset or corrupted dump')
    items = {}
    for off, key, ln, val in norcow.walk(img, 8):
        if key == 0x0000 or ln < 0:   # deleted entry, or a resync-skipped junk region
            continue
        items[key] = val              # COW: last write wins
    return items


def _kek_keiv(pin: str, hw_salt: bytes, salt4: bytes, version: int):
    """Derive (kek, keiv) exactly as the firmware does, by storage version.
    v5 (set_pin/stretch_pin on a no-Optiga Trezor One): kek = PBKDF2 block1 @20000 iters,
       keiv = 12 zero bytes (reference/storage_storage.c set_pin + stretch_pin).
    v<=4 (derive_kek_v4): kek = PBKDF2 block1 @10000, keiv = PBKDF2 block2 @10000
       (a single pbkdf2 dklen=44 yields block1||block2)."""
    if version >= 5:
        kek = hashlib.pbkdf2_hmac('sha256', pin.encode(), hw_salt + salt4, 20000, dklen=32)
        return kek, b'\x00' * 12
    dk = hashlib.pbkdf2_hmac('sha256', pin.encode(), hw_salt + salt4, 10000, dklen=44)
    return dk[:32], dk[32:44]


def try_pin(pin: str, hw_salt: bytes, edek_entry: bytes, version: int = 5):
    """Returns (dek, sak) if the PIN is correct, else None."""
    salt4 = edek_entry[:4]
    ekeys = edek_entry[4:52]
    pvc = edek_entry[52:60]
    kek, keiv = _kek_keiv(pin, hw_salt, salt4, version)
    c = ChaCha20_Poly1305.new(key=kek, nonce=keiv)
    keys = c.decrypt(ekeys)
    # recompute the tag the only way pycryptodome offers
    c2 = ChaCha20_Poly1305.new(key=kek, nonce=keiv)
    c2.encrypt(keys)
    tag = c2.digest()
    if tag[:8] != pvc:
        return None
    return keys[:32], keys[32:48]


def decrypt_entry(key: int, data: bytes, dek: bytes):
    iv, ct, tag = data[:12], data[12:-16], data[-16:]
    c = ChaCha20_Poly1305.new(key=dek, nonce=iv)
    c.update(struct.pack('<H', key))
    try:
        return c.decrypt_and_verify(ct, tag)
    except ValueError:
        return None


def hw_salt_from_dump(uid: bytes, otp3: bytes, firmware_order: bool = False) -> bytes:
    """hardware_salt exactly as the Trezor One firmware computes it, from the two inputs AS DUMPED.

    trezor.c collect_hw_entropy(): desig_get_unique_id((uint32_t *)HW_ENTROPY_DATA), then OTP block 3
    at offset 12; storage_init hashes the 44 bytes.  The ST routine fills the three UID words from
    the TOP address down - read out of both the 1.13.1-based and the 1.14.1 firmware images on
    2026-12-02 (official 1.14.1 at 0x0804FAE0):
        UID[0] = *(uint32_t *)0x1FFF7A18, UID[1] = *(uint32_t *)0x1FFF7A14, UID[2] = *(uint32_t *)0x1FFF7A10
    A dump of 0x1FFF7A10 starts with the 0x1FFF7A10 word, so its three words must be REVERSED before
    hashing.  Hashing the dump order gives a wrong salt and a silent negative: it cost a day on two
    chips (chip 3: every search of 2026-12-02; chip 4: 1,195,740 tries).  With the words reversed the
    owner's PIN opened both storages (FINDINGS 2026-12-02 21:06).  firmware_order=True: the caller
    already supplies the words the way the firmware reads them.
    """
    if len(uid) != 12 or len(otp3) != 32:
        raise ValueError('hw_salt_from_dump needs 12 UID bytes and 32 OTP block 3 bytes')
    if not firmware_order:
        uid = uid[8:12] + uid[4:8] + uid[0:4]
    return hashlib.sha256(uid + otp3).digest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('--pin')
    ap.add_argument('--brute', help='PIN range like 0000-9999')
    ap.add_argument('--mask', help="known-digit mask, '?' = unknown "
                                    "(only the ? positions are brute-forced)")
    ap.add_argument('--alphabet', default='123456789',
                    help="digits tried for each '?' (Trezor keypad is 1-9; use 0123456789 to include 0)")
    ap.add_argument('--uid', required=True,
                    help='12-byte UID hex AS READ from 0x1FFF7A10 (memory order); the three words are '
                         'reversed here, which is the order the firmware hashes them in (see hw_salt_from_dump)')
    ap.add_argument('--uid-firmware-order', action='store_true',
                    help='the --uid hex is already in the firmware order (0x1FFF7A18, 0x1FFF7A14, 0x1FFF7A10 word)')
    ap.add_argument('--otp3', default='ff' * 32, help='OTP block 3 hex')
    ap.add_argument('--kdf', choices=['auto', 'v4', 'v5', 'both'], default='auto',
                    help='which key-derivation to try: auto=by storage version, '
                         'or force v4 / v5, or both (an upgraded dump may keep EDEK_PVC in v4)')
    args = ap.parse_args()

    img = open(args.image, 'rb').read()
    items = parse_items(img)
    print(f'parsed {len(items)} entries: ' +
          ', '.join(f'{k:04X}({len(v)}B)' for k, v in sorted(items.items())))
    K_UNAUTH_VERSION = 0x0008   # plaintext 4-byte version (K_VERSION 0x0004 is the 32-byte encrypted copy)
    version = 5
    if K_UNAUTH_VERSION in items and len(items[K_UNAUTH_VERSION]) == 4:
        version = struct.unpack("<I", items[K_UNAUTH_VERSION])[0]
    if args.kdf == 'v4':
        kdf_versions = [4]
    elif args.kdf == 'v5':
        kdf_versions = [5]
    elif args.kdf == 'both':
        kdf_versions = [5, 4]
    else:                                # auto: by storage version
        kdf_versions = [version]
    print(f'storage version = {version}; trying KDF(s): ' +
          ', '.join('v5 (stretch_pin, 20000, zero IV)' if v >= 5 else 'v4 (pbkdf2 10000 x2)' for v in kdf_versions))
    if K_EDEK_PVC not in items or len(items[K_EDEK_PVC]) != 60:
        sys.exit('missing/bad (0,2) EDEK entry')

    hw_salt = hw_salt_from_dump(bytes.fromhex(args.uid), bytes.fromhex(args.otp3),
                                firmware_order=args.uid_firmware_order)

    candidates = []
    total = None
    if args.pin:
        candidates = [args.pin]; total = 1
    elif args.mask:
        mask = args.mask; alpha = args.alphabet
        qpos = [i for i, c in enumerate(mask) if c == '?']
        if not qpos:
            candidates = [mask]; total = 1
        else:
            total = len(alpha) ** len(qpos)
            print(f'mask {mask!r}: {len(qpos)} unknown of {len(mask)} digits, '
                  f'alphabet {alpha!r} -> {total} candidates')
            base = list(mask)
            def _gen():
                for combo in itertools.product(alpha, repeat=len(qpos)):
                    for p, c in zip(qpos, combo):
                        base[p] = c
                    yield ''.join(base)
            candidates = _gen()
    elif args.brute:
        lo, hi = args.brute.split('-')
        total = int(hi) - int(lo) + 1
        candidates = (f'{i:0{len(hi)}d}' for i in range(int(lo), int(hi) + 1))
    else:
        sys.exit('need --pin, --mask, or --brute')

    t0 = time.time()
    n = 0
    for pin in candidates:
        n += 1
        got = None; hit_ver = None
        for v in kdf_versions:
            got = try_pin(pin, hw_salt, items[K_EDEK_PVC], v)
            if got:
                hit_ver = v; break
        if got:
            dek, sak = got
            print(f'*** PIN FOUND: {pin}  (KDF v{hit_ver}, {n} candidates, '
                  f'{time.time() - t0:.1f}s)')
            for key in (K_MNEMONIC,):
                if key in items:
                    pt = decrypt_entry(key, items[key], dek)
                    if pt is None:
                        print(f'entry {key:04X}: TAG MISMATCH')
                    else:
                        print(f'entry {key:04X}: {pt.decode(errors="replace")}')
            return
    print(f'PIN not found in {n} candidates ({time.time() - t0:.1f}s)')
    sys.exit(1)


if __name__ == '__main__':
    main()
