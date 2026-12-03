#!/usr/bin/env python
"""kdf_sweep.py - with a KNOWN PIN, sweep plausible Trezor storage KDF parameterizations
against the extracted EDEK_PVC to settle "pipeline bug vs corrupted data".

If ANY (iteration count x structure x salt order x hardware-salt order) reproduces the stored
PVC, we have found the chip's real KDF and the extracted data is sound. If NONE matches across
the plausible Trezor KDF space, the extracted data (OTP / storage_salt / ekeys / UID) is corrupt
and no re-parameterisation will help - a cleaner read is needed.

No hardware, no risk. Reuses decrypt_storage.parse_items + bl_norcow_parse.

  kdf_sweep.py <storage_image> --pin <digits> --uid <hex> --otp3 <hex>

UID WORD ORDER (2026-12-02 21:10): this tool hashes --uid as given. The firmware reads the UID words from
0x1FFF7A18 down (ST desig_get_unique_id: UID[0] = 0x1FFF7A18 word, then 0x1FFF7A14, then 0x1FFF7A10), so a
UID copied from a memory dump of 0x1FFF7A10 must have its three words reversed FIRST (uid[8:12] + uid[4:8] +
uid[0:4]), e.g. with decrypt_storage.hw_salt_from_dump().  Hashing the dump order gave the false negatives
of 2026-12-02 on two real chips.
"""
import argparse, hashlib, sys, time
from Crypto.Cipher import ChaCha20_Poly1305
import decrypt_storage as D

K_EDEK_PVC = 0x0002
ITERS = [1000, 2000, 5000, 8192, 10000, 16384, 20000, 32768, 50000, 100000]


def verify(kek, keiv, ekeys, pvc):
    c = ChaCha20_Poly1305.new(key=kek, nonce=keiv); keys = c.decrypt(ekeys)
    c2 = ChaCha20_Poly1305.new(key=kek, nonce=keiv); c2.encrypt(keys); tag = c2.digest()
    return tag[:8] == pvc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('--pin', required=True)
    ap.add_argument('--uid', required=True)
    ap.add_argument('--otp3', required=True)
    args = ap.parse_args()

    items = D.parse_items(open(args.image, 'rb').read())
    if K_EDEK_PVC not in items or len(items[K_EDEK_PVC]) != 60:
        sys.exit('missing/bad EDEK_PVC (0x0002)')
    entry = items[K_EDEK_PVC]
    salt4, ekeys, pvc = entry[:4], entry[4:52], entry[52:60]
    uid = bytes.fromhex(args.uid); otp = bytes.fromhex(args.otp3)
    pin = args.pin.encode()
    print(f'PIN={args.pin}  salt4={salt4.hex()} pvc={pvc.hex()}')

    hw_variants = {'sha256(uid|otp)': hashlib.sha256(uid + otp).digest(),
                   'sha256(otp|uid)': hashlib.sha256(otp + uid).digest()}
    # salt fed to PBKDF2: name -> builder(hw)
    salt_variants = {
        'hw|salt4': lambda hw: hw + salt4,
        'salt4|hw': lambda hw: salt4 + hw,
        'hw only':  lambda hw: hw,
        'salt4 only': lambda hw: salt4,
    }
    n = 0; t0 = time.time()
    for hwname, hw in hw_variants.items():
        for sname, sbuild in salt_variants.items():
            salt = sbuild(hw)
            for N in ITERS:
                # v5 structure: kek = PBKDF2 block1 (dkLen=32), keiv = 12 zero bytes
                kek5 = hashlib.pbkdf2_hmac('sha256', pin, salt, N, dklen=32)
                n += 1
                if verify(kek5, b'\x00' * 12, ekeys, pvc):
                    print(f'\n[*** MATCH] v5-struct  iters={N}  hw={hwname}  salt={sname}  '
                          f'keiv=zero12   ({n} tried, {time.time()-t0:.1f}s)'); return
                # v4 structure: kek=dk[:32], keiv=dk[32:44], dkLen=44
                dk = hashlib.pbkdf2_hmac('sha256', pin, salt, N, dklen=44)
                n += 1
                if verify(dk[:32], dk[32:44], ekeys, pvc):
                    print(f'\n[*** MATCH] v4-struct  iters={N}  hw={hwname}  salt={sname}  '
                          f'keiv=block2   ({n} tried, {time.time()-t0:.1f}s)'); return
    print(f'\n[!] NO match across {n} parameterizations ({time.time()-t0:.1f}s).')
    print('    => the extracted EDEK_PVC / UID / OTP data is corrupt (or the PIN is wrong); '
          'no KDF re-parameterization fixes it. A cleaner read of 0x080082E0 / 0x1FFF7800 / '
          '0x1FFF7A00 is required.')


if __name__ == '__main__':
    main()
