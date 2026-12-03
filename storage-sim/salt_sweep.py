#!/usr/bin/env python
"""salt_sweep.py - with a KNOWN PIN fixed, sweep hardware_salt constructions + KDF variants
against the dump's EDEK_PVC. For a chip that might run non-genuine firmware (counterfeit clone),
the storage key derivation could differ from stock Trezor (different OTP block, ordering, no hash,
unprivileged 0x3C fallback, etc.). If any combination verifies the PVC, we've found this chip's
actual recipe and recover the DEK.

Inputs: the assembled storage image (for EDEK_PVC), the UID (12B hex), and the FULL 0x1FFF7800
OTP region read (256B = OTP blocks 0..7). PIN fixed.

  salt_sweep.py <storage_image> --pin <digits> --uid <hex12> --otp-region <bl_read_...1FFF7800.bin>

UID WORD ORDER (2026-12-02 21:10): this tool hashes --uid as given. The firmware reads the UID words from
0x1FFF7A18 down (ST desig_get_unique_id: UID[0] = 0x1FFF7A18 word, then 0x1FFF7A14, then 0x1FFF7A10), so a
UID copied from a memory dump of 0x1FFF7A10 must have its three words reversed FIRST (uid[8:12] + uid[4:8] +
uid[0:4]), e.g. with decrypt_storage.hw_salt_from_dump().  Hashing the dump order gave the false negatives
of 2026-12-02 on two real chips.
"""
import argparse, hashlib, sys, itertools
from Crypto.Cipher import ChaCha20_Poly1305
import decrypt_storage as D

K_EDEK_PVC = 0x0002

def verify(kek, keiv, ekeys, pvc):
    c = ChaCha20_Poly1305.new(key=kek, nonce=keiv); keys = c.decrypt(ekeys)
    c2 = ChaCha20_Poly1305.new(key=kek, nonce=keiv); c2.encrypt(keys); tag = c2.digest()
    return tag[:8] == pvc, keys

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image'); ap.add_argument('--pin', required=True)
    ap.add_argument('--uid', required=True, help='12-byte UID hex')
    ap.add_argument('--otp-region', required=True, help='256B read of the 0x1FFF7800 block (OTP 0..7)')
    args = ap.parse_args()

    items = D.parse_items(open(args.image, 'rb').read())
    entry = items[K_EDEK_PVC]; salt4, ekeys, pvc = entry[:4], entry[4:52], entry[52:60]
    uid = bytes.fromhex(args.uid)
    otp_region = open(args.otp_region, 'rb').read()
    otp_blocks = [otp_region[i*32:(i+1)*32] for i in range(8)]   # OTP blocks 0..7
    pin = args.pin.encode()
    print(f'PIN={args.pin}  salt4={salt4.hex()}  pvc={pvc.hex()}  uid={uid.hex()}')

    # candidate hardware_salt values (32 bytes each)
    cands = {}
    for n, ob in enumerate(otp_blocks):
        cands[f'sha256(uid|otp{n})'] = hashlib.sha256(uid + ob).digest()
        cands[f'sha256(otp{n}|uid)'] = hashlib.sha256(ob + uid).digest()
        cands[f'sha256(otp{n})']     = hashlib.sha256(ob).digest()
        cands[f'otp{n} raw']         = ob
    cands['sha256(uid)']        = hashlib.sha256(uid).digest()
    cands['sha256(0x3C*44) unpriv'] = hashlib.sha256(b'\x3c'*44).digest()
    cands['sha256(uid|ff*32)']  = hashlib.sha256(uid + b'\xff'*32).digest()
    cands['zeros']              = b'\x00'*32
    cands['sha256(uid|otp3) [stock]'] = hashlib.sha256(uid + otp_blocks[3]).digest()

    # salt orderings fed to PBKDF2, and KDF structures/iters
    orders = {'hw|salt4': lambda hw: hw+salt4, 'salt4|hw': lambda hw: salt4+hw,
              'hw only': lambda hw: hw, 'salt4|hw|?': lambda hw: salt4+hw}
    iters_list = [20000, 10000, 2000, 1000, 16384]

    n_tried = 0
    for cname, hw in cands.items():
        for oname, ob_fn in orders.items():
            salt = ob_fn(hw)
            for N in iters_list:
                # v5: kek=PBKDF2 block1, keiv=zeros
                kek = hashlib.pbkdf2_hmac('sha256', pin, salt, N, dklen=32); n_tried += 1
                ok, _ = verify(kek, b'\x00'*12, ekeys, pvc)
                if ok: print(f'\n[*** MATCH] hw={cname}  order={oname}  v5 iters={N}  keiv=zero'); return
                # v4: kek=dk[:32], keiv=dk[32:44]
                dk = hashlib.pbkdf2_hmac('sha256', pin, salt, N, dklen=44); n_tried += 1
                ok, _ = verify(dk[:32], dk[32:44], ekeys, pvc)
                if ok: print(f'\n[*** MATCH] hw={cname}  order={oname}  v4 iters={N}'); return
    print(f'\n[!] NO match across {n_tried} (hw-salt x order x kdf) combinations with PIN {args.pin}.')
    print('    The PIN does not pair with this EDEK_PVC under any tried salt/KDF recipe =>')
    print('    most likely a different chip / changed PIN, not a salt-recipe difference.')

if __name__ == '__main__':
    main()
