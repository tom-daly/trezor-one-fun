#!/usr/bin/env python
"""bl_pinlog_check.py - READ-ONLY integrity check of a dumped storage area, needing no key material.

It applies the firmware's own PIN-log logic (trezor-firmware-legacy-v1.13.1/storage/pinlogs_bitwise.h) to the
PIN_LOGS item of the saved pieces (glitch-results/bl_read_*.bin, joined by bl_glitch_read.assembled()):
  - the guard key must pass check_guard_key() (modulus 6311, remainder 15, two set bits per byte of the
    even positions, no run of five equal bits),
  - every log word must carry the guard bits, the entry log must have the form the firmware checks,
  - and the firmware's pin_get_fails() must run to a count.
All of that depends on 132 bytes read off the chip, so a wrong read anywhere in the item shows up here.
It prints counts only - no key material.

Run (from storage-sim):  /home/tdaly/.cwvenv/bin/python bl_pinlog_check.py
"""
import os, sys, struct
os.environ.setdefault('S2_HP', '0'); os.environ.setdefault('S2_LP', '0')
sys.argv = [sys.argv[0]]
import bl_glitch_read as S

M32 = 0xFFFFFFFF
GUARD_KEY_MODULUS, GUARD_KEY_REMAINDER, LOW_MASK, PIN_LOG_WORDS, PIN_MAX_TRIES = 6311, 15, 0x55555555, 16, 16

def hw(x): return bin(x).count('1')

def check_guard_key(g):
    reasons = []
    if g % GUARD_KEY_MODULUS != GUARD_KEY_REMAINDER: reasons.append('modulus/remainder')
    count = (g & 0x22222222) + ((g >> 2) & 0x22222222)
    count = count + (count >> 4)
    if (count & 0x0E0E0E0E) != 0x04040404: reasons.append('two set bits per byte')
    z = (~g) & M32
    z = z & (z >> 2); z = z & (z >> 1); z = z & (z >> 1)
    o = g & (g >> 2); o = o & (o >> 1); o = o & (o >> 1)
    if o or z: reasons.append('a run of five equal bits')
    return reasons

def expand_guard_key(g):
    guard_mask = (((g & LOW_MASK) << 1) | ((~g) & LOW_MASK)) & M32
    guard = ((((g & LOW_MASK) << 1) & g) | (((~g) & LOW_MASK) & (g >> 1))) & M32
    return guard_mask, guard

def pin_get_fails(logs, tell=print):
    """The firmware's pin_get_fails(): returns the fail count, or None with the fault it would raise."""
    g = logs[0]
    r = check_guard_key(g)
    if r: tell('   guard key fails check_guard_key: %s' % ', '.join(r)); return None
    guard_mask, guard = expand_guard_key(g)
    unused = guard | (~guard_mask & M32)
    success_log = logs[1:1 + PIN_LOG_WORDS]; entry_log = logs[1 + PIN_LOG_WORDS:1 + 2 * PIN_LOG_WORDS]
    current = -1
    for i in range(PIN_LOG_WORDS):
        if ((entry_log[i] & guard_mask) != guard or (success_log[i] & guard_mask) != guard or
                (entry_log[i] & success_log[i]) != entry_log[i]):
            tell('   "PIN logs format check" at word %d' % i); return None
        if current == -1:
            if entry_log[i] != guard: current = i
        elif entry_log[i] != unused:
            tell('   "PIN entry log format check" at word %d' % i); return None
    if current < 0 or current >= PIN_LOG_WORDS:
        tell('   "PIN log exhausted"'); return None
    word = entry_log[current] & (~guard_mask & M32)
    word = ((word >> 1) | word) & LOW_MASK
    word = word | (word << 1)
    if (word & (word + 1)) & M32 != 0:
        tell('   "PIN entry log format check" on the current word'); return None
    if current == 0: current += 1
    return hw(success_log[current - 1] ^ entry_log[current - 1]) + hw(success_log[current] ^ entry_log[current])

def items(img):
    off = 8; n = len(img)
    while off + 4 <= n:
        key, ln = struct.unpack_from('<HH', img, off)
        if key == 0xFFFF: return
        if off + 4 + ln > n:
            yield off, key, ln, img[off + 4:n]; return
        yield off, key, ln, img[off + 4:off + 4 + ln]
        off = (off + 4 + ln + 3) // 4 * 4          # norcow_bitwise.h pads with zeros to FLASH_BLOCK_SIZE (4)

def main():
    img, pos = S.assembled()
    if len(img) < 140:
        print('nothing to check: %d bytes saved' % len(img)); return
    print('saved area: 0x%08X .. 0x%08X (%d bytes)' % (S.ADDR, pos - 1, len(img)))
    v = struct.unpack_from('<I', img, 4)[0]
    print('header: magic %s, stored version word 0x%08X -> version %d' % (img[:4], v, (~v) & M32))
    found = [(off, ln, val) for off, key, ln, val in items(img) if key == 0x0001]
    if not found:
        print('no PIN_LOGS item in the saved area'); return
    off, ln, val = found[-1]
    if ln != 132:
        print('PIN_LOGS at +0x%04X has length %d, the firmware expects 132' % (off, ln)); return
    logs = list(struct.unpack('<33I', val))
    guard_mask, guard = expand_guard_key(logs[0])
    unused = guard | (~guard_mask & M32)
    print('PIN_LOGS item at +0x%04X (132 bytes = guard key + 16 + 16 words):' % off)
    print('   guard key 0x%08X passes check_guard_key: %s' % (logs[0], not check_guard_key(logs[0])))
    print('   every log word has the guard bits: %s' % all(((w & guard_mask) == guard) for w in logs[1:]))
    print('   "unused" word derived from the guard key: 0x%08X' % unused)
    used_e = [i for i, w in enumerate(logs[17:33]) if w != unused]; used_s = [i for i, w in enumerate(logs[1:17]) if w != unused]
    print('   entry-log words that differ from "unused": %d (of 16)%s' % (len(used_e), ' - first at word %d' % used_e[0] if used_e else ''))
    print('   success-log words that differ from "unused": %d (of 16)' % len(used_s))
    print('   all other log words equal "unused": %s' % all((logs[1 + i] == unused) for i in range(32) if i not in used_e and i - 16 not in used_s))
    # Each PIN entry (storage_unlock calls pin_fails_increase before checking) turns the leading 1s of the data bits
    # of the current entry word into 0s, one more per entry; the firmware checks the form 0*1*.
    def data_bits(w): return ''.join('1' if (w >> b) & 1 else '0' for b in range(31, -1, -1) if not (guard_mask >> b) & 1)
    de = data_bits(logs[17]); entries = len(de) - len(de.lstrip('0'))
    print('   first entry-log word: data bits %s -> %d PIN entr%s recorded since the log was initialised' % (
        de, entries, 'y' if entries == 1 else 'ies'))
    print('   first success-log word %s the first entry-log word (the last entry was accepted, pin_fails_reset copies it)' % ('EQUALS' if logs[1] == logs[17] else 'DIFFERS from'))
    ctr = pin_get_fails(logs)
    if ctr is None:
        print('= the firmware would FAULT on this PIN log (a byte of this item is wrong, or the log is exhausted)')
    else:
        print('= the firmware\'s pin_get_fails() runs to the end on these bytes: fail count %d of %d' % (ctr, PIN_MAX_TRIES))
    print('= this checks 132 bytes of the dump against the firmware\'s own rules, with no key material.')

if __name__ == '__main__':
    main()
