#!/usr/bin/env python
"""pin_try_variants.py - one KNOWN PIN against every key-derivation variant I can construct from the firmware source.

Use when the owner states the PIN of a storage and the stock rule does not open it.  A fixed PIN makes each
test one PBKDF2 call, so the whole matrix below takes seconds.  For every combination of

  hardware salt    sha256(uid|otp3) [the stock rule], sha256(otp3|uid), sha256(uid|ff*32) [OTP still blank],
                   sha256(ff*12|otp3), sha256(ff*44), sha256(00*44) [emulator: zero entropy],
                   sha256(3c*44) [the firmware's unprivileged constant], uid|otp3 unhashed, uid alone,
                   otp3 alone, sha256(uid), sha256(otp3), no hardware salt,
                   optionally sha256(uid|whole OTP area), and the same stock rule for a second chip
                   (--uid-b/--otp3-b: a storage copied from another device)
  KDF salt order   hw|storage_salt [stock], storage_salt|hw [the order the wipe-code check uses], hw, storage_salt
  iterations       1, 2, 10, 100, 1000, 2000, 4096, 5000, 8192, 10000, 16384, 20000, 25000, 32768, 50000, 100000
  structure        v5 (kek = PBKDF2 of 32 bytes, IV = 0) and v4 (PBKDF2 of 44 bytes, IV = the last 12)

it derives the key, decrypts EDEK_PVC and compares the first 8 tag bytes with the stored PVC.  Every hit is
printed with the variant that produced it; a hit is then confirmed by opening the mnemonic entry with the
recovered key (authenticated - a wrong key cannot pass).  Read-only, no rig.

  python pin_try_variants.py <storage image> --pin 926184 --uid <hex> --otp3 <hex> [--otp-full <hex file>]
                            [--uid-b <hex> --otp3-b <hex>] [--name chip-4]

--uid / --otp3 are the bytes AS DUMPED (0x1FFF7A10, OTP block 3).  The stock rule on a real chip is the first
candidate: the UID's three words in the order the firmware reads them (0x1FFF7A18, 0x1FFF7A14, 0x1FFF7A10).
The second candidate is the dump order - what every tool hashed before 2026-12-02 21:10, and the reason two
real chips came out "PIN not found" that day.
"""
import argparse, hashlib, os, struct, sys, time
from Crypto.Cipher import ChaCha20_Poly1305
import decrypt_storage as D
import bl_norcow_parse as P

ITERS = [1, 2, 10, 100, 1000, 2000, 4096, 5000, 8192, 10000, 16384, 20000, 25000, 32768, 50000, 100000]


def kek_keiv(pin, kdf_salt, iters, v4):
    if v4:
        dk = hashlib.pbkdf2_hmac('sha256', pin.encode(), kdf_salt, iters, dklen=44)
        return dk[:32], dk[32:44]
    return hashlib.pbkdf2_hmac('sha256', pin.encode(), kdf_salt, iters, dklen=32), b'\x00' * 12


def open_edek(entry, kek, keiv):
    """(dek, sak) if the tag over the recovered keys starts with the stored PVC, else None."""
    keys = ChaCha20_Poly1305.new(key=kek, nonce=keiv).decrypt(entry[4:52])
    c = ChaCha20_Poly1305.new(key=kek, nonce=keiv)
    c.encrypt(keys)
    return (keys[:32], keys[32:48]) if c.digest()[:8] == entry[52:60] else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image'); ap.add_argument('--pin', required=True)
    ap.add_argument('--uid', default='', help='12-byte UID hex'); ap.add_argument('--otp3', default='', help='32-byte OTP block 3 hex')
    ap.add_argument('--otp-full', default='', help='file: the whole 528-byte OTP area (adds one more salt candidate)')
    ap.add_argument('--uid-b', default=''); ap.add_argument('--otp3-b', default='', help='a second chip (UID / OTP block 3 hex)')
    ap.add_argument('--name', default='chip')
    a = ap.parse_args()
    img = open(a.image, 'rb').read()
    items = {k: v for off, k, ln, v in P.walk(img, 8) if k != 0 and ln >= 0}
    if D.K_EDEK_PVC not in items or len(items[D.K_EDEK_PVC]) != 60:
        sys.exit('no 60-byte EDEK_PVC (0x0002) item in %s' % a.image)
    entry = items[D.K_EDEK_PVC]
    uid, otp3 = bytes.fromhex(a.uid) if a.uid else b'', bytes.fromhex(a.otp3) if a.otp3 else b''
    sh = lambda b: hashlib.sha256(b).digest()
    # the firmware reads the UID words from 0x1FFF7A18 down (ST's desig_get_unique_id, read out of the firmware
    # images on 2026-12-02); a dump of 0x1FFF7A10 starts with the other end, so the words are reversed here.
    uid_fw = uid[8:12] + uid[4:8] + uid[0:4] if len(uid) == 12 else uid
    hw = [
        ('sha256(uid|otp3)  [stock rule: UID words in the order the firmware reads them - 0x1FFF7A18, A14, A10]',
         sh(uid_fw + otp3) if len(uid_fw) == 12 and len(otp3) == 32 else b''),
        ('sha256(uid|otp3) with the UID words in MEMORY order (0x1FFF7A10 first) - the mistake of 2026-12-02',
         sh(uid + otp3) if len(uid) == 12 and len(otp3) == 32 else b''),
        ('sha256(otp3|uid)', sh(otp3 + uid_fw)),
        ('sha256(uid|ff*32)  [OTP still blank]', sh(uid_fw + b'\xff' * 32)),
        ('sha256(ff*12|otp3)', sh(b'\xff' * 12 + otp3)),
        ('sha256(ff*44)', sh(b'\xff' * 44)),
        ('sha256(00*44)  [emulator: zero entropy]', sh(b'\x00' * 44)),
        ('sha256(3c*44)  [unprivileged constant]', sh(b'\x3c' * 44)),
        ('uid|otp3 unhashed (44 bytes)', uid_fw + otp3),
        ('uid (12 bytes)', uid_fw),
        ('otp3 (32 bytes)', otp3),
        ('sha256(uid)', sh(uid_fw)),
        ('sha256(otp3)', sh(otp3)),
        ('no hardware salt (empty)', b''),
    ]
    if a.otp_full:
        hw.append(('sha256(uid|whole OTP area 528 B)', sh(uid_fw + open(a.otp_full, 'rb').read()[:528])))
    if a.uid_b and a.otp3_b:
        ub, ob = bytes.fromhex(a.uid_b), bytes.fromhex(a.otp3_b)
        hw.append(('sha256(uid|otp3) of the SECOND chip  [storage copied from it]', sh(ub[8:12] + ub[4:8] + ub[0:4] + ob)))
    salt4 = entry[:4]
    comps = [('hw|storage_salt [stock]', lambda h: h + salt4), ('storage_salt|hw [wipe-code order]', lambda h: salt4 + h),
             ('hw alone', lambda h: h), ('storage_salt alone', lambda h: salt4)]
    total = len(hw) * len(comps) * len(ITERS) * 2
    print('[.] %s: PIN %s against %d variants (%d hardware salts x %d salt orders x %d iteration counts x 2 structures)' % (
        a.image, '*' * len(a.pin), total, len(hw), len(comps), len(ITERS)), flush=True)
    t0 = time.time(); hits = []; n = 0
    for hn, h in hw:
        if not h and hn[0] not in 'sn':
            continue  # a chip's UID/OTP was not given: skip the candidates that need it
        for cn, f in comps:
            ks = f(h)
            for it in ITERS:
                for v4 in (False, True):
                    n += 1
                    kek, keiv = kek_keiv(a.pin, ks, it, v4)
                    got = open_edek(entry, kek, keiv)
                    if got:
                        hits.append((hn, cn, it, 'v4' if v4 else 'v5', got))
                        print('[***] OPENED with: hardware salt %s; KDF salt %s; %d iterations; structure %s' % (
                            hn, cn, it, 'v4' if v4 else 'v5'), flush=True)
    print('[.] %d tests in %.1f s; %d hit(s)' % (n, time.time() - t0, len(hits)), flush=True)
    if not hits:
        print('[=] NOT OPENED: the stated PIN does not pass the check under any of these variants.', flush=True)
        sys.exit(1)
    dek, sak = hits[0][4]
    out = os.path.join('chips', a.name, 'CRACKED.txt')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    opened = 0
    with open(out, 'w') as fo:
        fo.write('PIN: %s\n(opened with: hardware salt %s; KDF salt %s; %d iterations; structure %s)\n' % ((a.pin,) + hits[0][:4]))
        for k, data in sorted(items.items()):
            if 0x01 <= (k >> 8) <= 0x7F and len(data) >= 28:
                pt = D.decrypt_entry(k, data, dek)
                if pt is not None:
                    opened += 1
                    fo.write('0x%04X (%d bytes): %s\n' % (k, len(pt), pt.decode(errors='replace')))
                    print('[+] entry 0x%04X opened (%d bytes) -> %s%s' % (
                        k, len(pt), out, '; %d words' % len(pt.split()) if k == D.K_MNEMONIC else ''), flush=True)
                else:
                    print('[.] entry 0x%04X (%d bytes) does not open with this key' % (k, len(data)), flush=True)
    print('[=] %d encrypted entr%s opened and written to %s (not printed here)' % (opened, 'y' if opened == 1 else 'ies', out), flush=True)
    sys.exit(0 if opened else 2)


if __name__ == '__main__':
    main()
