#!/usr/bin/env python
"""validate_against_firmware.py - prove our offline decrypt (decrypt_storage.try_pin) is
functionally identical to the ACTUAL Trezor One 1.13.1 storage code.

Loads the real firmware storage.c compiled into libtrezor-storage.so (built from
trezor-firmware-legacy-v1.13.1/storage/tests/c), has the FIRMWARE set a known PIN, extracts the
EDEK_PVC entry the firmware wrote, and checks that OUR try_pin recovers that PIN (and rejects a
wrong one). If this passes, our decrypt == the firmware's unlock for the PVC check.

Run: /home/tdaly/.cwvenv/bin/python storage-sim/validate_against_firmware.py
"""
import os, sys, hashlib, struct

FW = os.environ.get('FW_DIR', '/home/tdaly/trezor-btc/trezor-firmware-legacy-v1.13.1/storage/tests/c')
SIM = '/home/tdaly/trezor-btc/storage-sim'
sys.path.insert(0, FW)                       # harness storage.py (drives libtrezor-storage.so)
sys.path.insert(0, SIM)                      # our bl_norcow_parse + decrypt_storage
os.chdir(FW)                                 # storage.py loads the .so by relative path

from storage import Storage                   # the firmware CFFI wrapper
sys.path.insert(0, SIM)
import bl_norcow_parse as norcow
import decrypt_storage as D

K_EDEK_PVC = 0x0002

def extract_edek_pvc(flash_bytes):
    """Find the active NORCOW sector (NRC2) and return its EDEK_PVC (0x0002) value via our walker."""
    best = None
    off = 0
    while True:
        i = flash_bytes.find(b'NRC2', off)
        if i < 0:
            break
        off = i + 4
        img = flash_bytes[i:]                 # sector image starts at the magic
        try:
            for o, key, ln, val in norcow.walk(img, 8):
                if key == K_EDEK_PVC and ln == 60:
                    best = val
        except Exception:
            pass
    return best

def main():
    # Dummy salt/PIN only — the firmware sets its own EDEK_PVC, so any values validate the
    # round-trip. No real device data here (UID/OTP/PIN stay off the repo).
    TEST_SALT = bytes.fromhex('00112233445566778899aabb'                                    # 12B dummy "UID"
                              'cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc')  # 32B dummy "OTP"
    TEST_PIN = '1357924680'
    WRONG    = '1357924681'

    VER = int(os.environ.get('TZ_VER', '5'))
    s = Storage('libtrezor-storage.so')
    s.init(TEST_SALT)                         # storage_init: hardware_salt = SHA256(TEST_SALT)
    assert s.unlock(''), 'fresh storage should unlock with empty PIN'
    # change_pin API differs: <=v5 harness takes (oldpin, newpin); v6 (1.14.1) takes (newpin) after unlock
    try:
        ok_cp = s.change_pin(TEST_PIN) if VER >= 6 else s.change_pin('', TEST_PIN)
    except (ValueError, TypeError):
        ok_cp = s.change_pin('', TEST_PIN) if VER >= 6 else s.change_pin(TEST_PIN)
    assert ok_cp, 'firmware change_pin failed'
    assert s.unlock(TEST_PIN), 'firmware itself cannot unlock the PIN it just set?!'
    print(f'[+] firmware set PIN {TEST_PIN} and unlocks it (real firmware code, v{VER}).')

    flash = bytes(s.flash_buffer.raw)
    edek = extract_edek_pvc(flash)
    assert edek is not None and len(edek) == 60, 'could not extract firmware-written EDEK_PVC'
    print(f'[+] extracted firmware-written EDEK_PVC (60B): {edek.hex()}')

    hw_salt = hashlib.sha256(TEST_SALT).digest()   # == firmware hardware_salt
    ok   = D.try_pin(TEST_PIN, hw_salt, edek, version=int(os.environ.get('TZ_VER','5')))
    bad  = D.try_pin(WRONG,    hw_salt, edek, version=int(os.environ.get('TZ_VER','5')))
    print(f'[.] our decrypt_storage.try_pin: correct PIN -> {"MATCH" if ok else "fail"}; '
          f'wrong PIN -> {"MATCH(!)" if bad else "reject"}')
    if not (ok and not bad):
        print('\n[!] MISMATCH - our try_pin does NOT match the firmware. Investigate.'); return 1
    dek, sak = ok
    print(f'[+] recovered DEK from firmware EDEK_PVC: {dek.hex()}')

    # ---- full-chain: firmware stores an encrypted app entry; we decrypt it with the recovered DEK ----
    APP_KEY = 0x0101                      # a normal (encrypted) app key
    SECRET  = b'all wood climb quick fox jump lazy dog correct horse battery staple test'
    assert s.unlock(TEST_PIN), 're-unlock before set failed'
    s.set(APP_KEY, SECRET)                # harness set() returns None on success, raises on failure
    flash2 = bytes(s.flash_buffer.raw)
    entry = None
    off = 0
    while True:
        i = flash2.find(b'NRC2', off)
        if i < 0: break
        off = i + 4
        try:
            for o, key, ln, val in norcow.walk(flash2[i:], 8):
                if key == APP_KEY and ln > 0: entry = val
        except Exception: pass
    assert entry is not None, 'could not find the firmware-written app entry'
    pt = D.decrypt_entry(APP_KEY, entry, dek)
    print(f'[.] firmware-encrypted entry 0x{APP_KEY:04X} decrypted by OUR DEK -> '
          f'{"MATCHES plaintext" if pt == SECRET else "MISMATCH"}')
    if pt == SECRET:
        print(f'\n[*** VALIDATED] entire decrypt chain reproduces actual firmware (storage v{VER}):\n'
              '    PIN -> kek/keiv -> EDEK_PVC verify -> DEK -> ChaCha20-Poly1305 entry decrypt.\n'
              '    correct PIN verifies, wrong PIN rejected, and app data round-trips.')
        return 0
    print('\n[!] entry decrypt MISMATCH - investigate decrypt_entry / DEK handling.')
    return 1

if __name__ == '__main__':
    sys.exit(main())
