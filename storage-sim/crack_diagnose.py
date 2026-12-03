#!/usr/bin/env python
"""crack_diagnose.py - with a KNOWN PIN, locate a single-byte error in the extracted
crack inputs (UID / OTP / storage_salt / ekeys / PVC).

When decrypt_storage.py fails on a PIN we KNOW is correct (e.g. the rehearsal test chip),
the cause is a byte flipped by a glitch read, not the crypto. This tool holds the PIN fixed
and brute-forces single-byte corrections of each input region until the PVC check passes,
pinpointing exactly which byte is wrong and its correct value. If it finds one, the pipeline
is proven AND we know precisely what to re-read (or can repair in place).

It only finds SINGLE-byte errors; a multi-byte / whole-block misread needs a hardware re-read.

Reuses decrypt_storage.try_pin (the validated KDF) and bl_norcow_parse for the EDEK_PVC entry.

  crack_diagnose.py <storage_image> --pin <digits> --uid <hex> --otp3 <hex> [--kdf v4|v5|both]

UID WORD ORDER (2026-12-02 21:10): this tool hashes --uid as given. The firmware reads the UID words from
0x1FFF7A18 down (ST desig_get_unique_id: UID[0] = 0x1FFF7A18 word, then 0x1FFF7A14, then 0x1FFF7A10), so a
UID copied from a memory dump of 0x1FFF7A10 must have its three words reversed FIRST (uid[8:12] + uid[4:8] +
uid[0:4]), e.g. with decrypt_storage.hw_salt_from_dump().  Hashing the dump order gave the false negatives
of 2026-12-02 on two real chips.
"""
import argparse, hashlib, sys, time
import bl_norcow_parse as norcow
import decrypt_storage as D

K_EDEK_PVC = 0x0002


def hw_salt_of(uid: bytes, otp: bytes) -> bytes:
    return hashlib.sha256(uid + otp).digest()


def check(pin, uid, otp, salt4, ekeys, pvc, versions):
    """True if (uid,otp,salt4,ekeys,pvc) + pin pass the PVC check under any listed KDF version."""
    hw = hw_salt_of(uid, otp)
    entry = salt4 + ekeys + pvc
    for v in versions:
        if D.try_pin(pin, hw, entry, v) is not None:
            return v
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('--pin', required=True, help='the KNOWN-correct PIN')
    ap.add_argument('--uid', required=True, help='12-byte UID hex')
    ap.add_argument('--otp3', required=True, help='32-byte OTP block-3 hex')
    ap.add_argument('--kdf', choices=['v4', 'v5', 'both'], default='both')
    args = ap.parse_args()

    versions = {'v4': [4], 'v5': [5], 'both': [5, 4]}[args.kdf]
    img = open(args.image, 'rb').read()
    items = D.parse_items(img)
    if K_EDEK_PVC not in items or len(items[K_EDEK_PVC]) != 60:
        sys.exit('missing/bad EDEK_PVC (0x0002) entry')
    entry = items[K_EDEK_PVC]
    salt4, ekeys, pvc = entry[:4], entry[4:52], entry[52:60]
    uid = bytes.fromhex(args.uid)
    otp = bytes.fromhex(args.otp3)
    pin = args.pin
    print(f'PIN={pin}  KDF={args.kdf}  UID={uid.hex()}  OTP={otp.hex()}')
    print(f'EDEK_PVC: salt4={salt4.hex()} ekeys={ekeys.hex()} pvc={pvc.hex()}')

    # 0) baseline: does it already pass?
    if check(pin, uid, otp, salt4, ekeys, pvc, versions):
        print('[+] baseline already PASSES - no error to find.'); return

    # 1) cheap tell: with the given inputs, how far is the computed tag from the stored PVC?
    #    ~all 8 bytes differ => error is in kek inputs (UID/OTP/salt) or ekeys (random tag).
    #    1-2 bytes differ   => the stored PVC itself is the corrupted field.
    hw = hw_salt_of(uid, otp)
    for v in versions:
        kek, keiv = D._kek_keiv(pin, hw, salt4, v)
        from Crypto.Cipher import ChaCha20_Poly1305
        c = ChaCha20_Poly1305.new(key=kek, nonce=keiv); keys = c.decrypt(ekeys)
        c2 = ChaCha20_Poly1305.new(key=kek, nonce=keiv); c2.encrypt(keys); tag = c2.digest()
        ndiff = sum(1 for a, b in zip(tag[:8], pvc) if a != b)
        print(f'[.] KDF v{v}: computed tag[:8]={tag[:8].hex()} vs stored PVC={pvc.hex()}  '
              f'({ndiff}/8 bytes differ -> {"PVC field likely corrupted" if ndiff <= 2 else "error upstream (kek inputs / ekeys)"})')

    t0 = time.time()
    # 2) single-byte corrections of kek-affecting inputs (re-derive kek each trial)
    for name, buf in (('OTP', otp), ('storage_salt', salt4), ('UID', uid)):
        for i in range(len(buf)):
            for b in range(256):
                if b == buf[i]:
                    continue
                cand = bytearray(buf); cand[i] = b; cand = bytes(cand)
                u, o, s = uid, otp, salt4
                if name == 'OTP': o = cand
                elif name == 'storage_salt': s = cand
                else: u = cand
                hit = check(pin, u, o, s, ekeys, pvc, versions)
                if hit:
                    print(f'\n[*** FOUND] {name} byte {i}: 0x{buf[i]:02X} -> 0x{b:02X} '
                          f'makes the PIN verify (KDF v{hit}).  ({time.time()-t0:.1f}s)')
                    print(f'    corrected {name} = {cand.hex()}')
                    return
        print(f'[.] no single-byte fix in {name} ({time.time()-t0:.1f}s)')

    # 3) single-byte corrections of ekeys / PVC (kek fixed from given inputs; cheap)
    for name, buf, isek in (('ekeys', ekeys, True), ('PVC', pvc, False)):
        for i in range(len(buf)):
            for b in range(256):
                if b == buf[i]:
                    continue
                cand = bytearray(buf); cand[i] = b; cand = bytes(cand)
                ek = cand if isek else ekeys
                pv = pvc if isek else cand
                hit = check(pin, uid, otp, salt4, ek, pv, versions)
                if hit:
                    print(f'\n[*** FOUND] {name} byte {i}: 0x{buf[i]:02X} -> 0x{b:02X} '
                          f'makes the PIN verify (KDF v{hit}).  ({time.time()-t0:.1f}s)')
                    return
        print(f'[.] no single-byte fix in {name} ({time.time()-t0:.1f}s)')

    print(f'\n[!] no single-byte correction found in any region ({time.time()-t0:.1f}s).')
    print('    => likely a multi-byte / whole-block misread (or a wrong known digit). '
          'Re-read OTP (0x1FFF7800), the EDEK_PVC block (0x080082E0), and UID (0x1FFF7A00) '
          'for a second witness and diff.')


if __name__ == '__main__':
    main()
