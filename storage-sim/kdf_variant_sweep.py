#!/usr/bin/env python
"""kdf_variant_sweep.py - offline search for a short PIN when the standard search found nothing.

The standard search (crack_brute.py / decrypt_storage.py) assumes what the stock firmware does:
hardware salt = SHA256(UID[12] || OTP block 3[32]) of the chip the storage was created on, kek =
PBKDF2-HMAC-SHA256(pin, hw_salt || storage_salt, 20000), zero IV (v5+), or 10000 with the IV from
the second block (v4).  When that fails on a storage whose PIN is known to be short, one of the
assumptions is wrong.  This tool tests the alternatives, stage by stage, each stage = the whole PIN
space under one hypothesis:

  hardware salt     chip4 uid|otp3 (the standard one: the UID's three words in the order the firmware reads
                    them, 0x1FFF7A18 / A14 / A10, then OTP block 3), the same in memory order (the mistake of
                    2026-12-02), uid|otp blank (OTP was FF when the keys were
                    made), zeros44 (a firmware built with fixed all-zero entropy, as the emulator
                    does), const3C44 (the firmware's unprivileged constant 0x3C x 44), allFF44,
                    otp3|uid (the other order)
  iteration count   1, 2, 10, 100, 1000 (a testing-mode build: PIN_ITER_COUNT 1), then the stock
                    20000 / 10000
  structure         v5 (kek = PBKDF2 block 1, IV = 0), v4 (PBKDF2 of 44 bytes, IV = block 2)

Read-only; nothing here touches the rig.  The PIN is printed; the decrypted mnemonic is written to
chips/<name>/CRACKED.txt, not printed.

  python kdf_variant_sweep.py <storage image> --uid <hex> --otp3 <hex> --name chip-4
        [--lengths 1-6] [--alphabet 123456789] [--procs 7]
        [--salts a,b,c] [--iters 1,2,...] [--structures v5,v4]      (restrict the plan)
"""
import argparse, hashlib, itertools, os, struct, sys, time
from multiprocessing import Pool
from Crypto.Cipher import ChaCha20_Poly1305
import decrypt_storage as D
import bl_norcow_parse as P

C = None  # (entry, plan stage) in each worker


def check(pin, hw, iters, v4):
    entry = C[0]
    salt4, ekeys, pvc = entry[:4], entry[4:52], entry[52:60]
    if v4:
        dk = hashlib.pbkdf2_hmac('sha256', pin.encode(), hw + salt4, iters, dklen=44)
        kek, keiv = dk[:32], dk[32:44]
    else:
        kek = hashlib.pbkdf2_hmac('sha256', pin.encode(), hw + salt4, iters, dklen=32)
        keiv = b'\x00' * 12
    # the PIN check is the authentication tag over the PLAINTEXT keys (the firmware decrypts, then
    # finishes).  This pycryptodome refuses digest() after decrypt(), so the tag is taken from an
    # encryption of the recovered plaintext - the same way decrypt_storage.try_pin does it.
    keys = ChaCha20_Poly1305.new(key=kek, nonce=keiv).decrypt(ekeys)
    c = ChaCha20_Poly1305.new(key=kek, nonce=keiv)
    c.encrypt(keys)
    return pin if c.digest()[:8] == pvc else None


def work(job):
    pin, hw, iters, v4 = job
    return check(pin, hw, iters, v4)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image'); ap.add_argument('--uid', required=True); ap.add_argument('--otp3', required=True)
    ap.add_argument('--name', default='chip'); ap.add_argument('--lengths', default='1-6'); ap.add_argument('--alphabet', default='123456789')
    ap.add_argument('--procs', type=int, default=7)
    ap.add_argument('--salts', default='', help='comma list of salt names to test (default: all)')
    ap.add_argument('--iters', default='', help='comma list of iteration counts (default: 1,2,10,100,1000,20000,10000)')
    ap.add_argument('--structures', default='v5,v4')
    a = ap.parse_args()

    img = open(a.image, 'rb').read()
    items = {k: v for off, k, ln, v in P.walk(img, 8) if k != 0 and ln >= 0}
    global C
    C = (items[D.K_EDEK_PVC], None)
    uid, otp3 = bytes.fromhex(a.uid), bytes.fromhex(a.otp3)
    sh = lambda b: hashlib.sha256(b).digest()
    # the firmware reads the UID words from 0x1FFF7A18 down; a dump of 0x1FFF7A10 starts with the other end
    uid_fw = uid[8:12] + uid[4:8] + uid[0:4] if len(uid) == 12 else uid
    salts_all = [
        ('uid|otp3', D.hw_salt_from_dump(uid, otp3)),
        ('uid|otp3 memory-order', sh(uid + otp3)),
        ('uid|otp blank', sh(uid_fw + b'\xff' * 32)),
        ('zeros44', sh(b'\x00' * 44)),
        ('const3C44', sh(b'\x3c' * 44)),
        ('allFF44', sh(b'\xff' * 44)),
        ('otp3|uid', sh(otp3 + uid_fw)),
    ]
    # (the order of --salts on the command line is the order the stages run in)
    if a.salts:
        by = dict(salts_all)
        unknown = [s for s in a.salts.split(',') if s and s not in by]
        if unknown:
            sys.exit('unknown salt name(s): %s (choose from %s)' % (unknown, ', '.join(n for n, _ in salts_all)))
        salts = [(s, by[s]) for s in a.salts.split(',') if s]
    else:
        salts = salts_all
    iters_all = [1, 2, 10, 100, 1000, 20000, 10000]
    want_i = [int(x) for x in a.iters.split(',') if x]
    iters = [i for i in iters_all if not want_i or i in want_i]
    structs = [('v4', True) if s == 'v4' else ('v5', False) for s in a.structures.split(',')]
    lo, hi = (int(x) for x in a.lengths.split('-'))
    npins = sum(len(a.alphabet) ** n for n in range(lo, hi + 1))
    stages = [(sn, sh_, it, stn, v4) for it in iters for sn, sh_ in salts for stn, v4 in structs]
    print('[.] %s: %s; PINs of %d-%d places over %r = %d; %d stage(s), each the whole PIN space (%d processes)' % (
        a.name, a.image, lo, hi, a.alphabet, npins, len(stages), a.procs), flush=True)
    print('[.] plan: ' + '; '.join('%s @%d %s' % (sn, it, stn) for sn, sh_, it, stn, v4 in stages), flush=True)

    def pins():
        for n in range(lo, hi + 1):
            for t in itertools.product(a.alphabet, repeat=n):
                yield ''.join(t)
    t0 = time.time(); done = 0; hit = None
    for sn, hw, it, stn, v4 in stages:
        ts = time.time(); n = 0
        def jobs():
            for p in pins():
                yield (p, hw, it, v4)
        with Pool(a.procs) as pool:
            for res in pool.imap_unordered(work, jobs(), chunksize=64 if it <= 100 else (256 if it <= 1000 else 300)):
                n += 1
                if res:
                    hit = (res, sn, it, stn)
                    pool.terminate()
                    break
        done += n
        if hit:
            break
        print('[.] %-13s @%-5d %s: NOT FOUND (%d tries in %.0f s, %.0f tries/s; %d min since start)' % (
            sn, it, stn, n, time.time() - ts, n / max(time.time() - ts, 1e-9), (time.time() - t0) / 60), flush=True)
    if not hit:
        print('[=] NOT FOUND under any of the %d hypotheses (%d tries in %.0f s)' % (len(stages), done, time.time() - t0), flush=True)
        sys.exit(1)
    pin, sn, it, stn = hit
    print('[***] PIN FOUND: %s   (salt hypothesis "%s", %d iterations, structure %s; %d tries, %.0f s)' % (
        pin, sn, it, stn, done, time.time() - t0), flush=True)
    hw = dict(salts)[sn]
    salt4, ekeys, pvc = C[0][:4], C[0][4:52], C[0][52:60]
    if stn == 'v4':
        dk = hashlib.pbkdf2_hmac('sha256', pin.encode(), hw + salt4, it, dklen=44); kek, keiv = dk[:32], dk[32:44]
    else:
        kek = hashlib.pbkdf2_hmac('sha256', pin.encode(), hw + salt4, it, dklen=32); keiv = b'\x00' * 12
    dek = ChaCha20_Poly1305.new(key=kek, nonce=keiv).decrypt(ekeys)[:32]
    out = os.path.join('chips', a.name, 'CRACKED.txt')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w') as f:
        f.write('PIN: %s\n(found with salt hypothesis "%s", %d iterations, structure %s)\n' % (pin, sn, it, stn))
        for k, data in sorted(items.items()):
            if 0x01 <= (k >> 8) <= 0x7F and len(data) >= 28:
                pt = D.decrypt_entry(k, data, dek)
                if pt is not None:
                    f.write('0x%04X (%d bytes): %s\n' % (k, len(pt), pt.decode(errors='replace')))
                    print('[+] entry 0x%04X decrypted (%d bytes) -> %s' % (k, len(pt), out), flush=True)
                else:
                    print('[.] entry 0x%04X (%d bytes) does not decrypt with this key' % (k, len(data)), flush=True)


if __name__ == '__main__':
    main()
