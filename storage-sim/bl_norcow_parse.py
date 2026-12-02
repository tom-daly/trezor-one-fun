#!/usr/bin/env python
"""bl_norcow_parse.py - READ-ONLY: list the NORCOW items in the storage pieces that bl_glitch_read.py saved
(glitch-results/bl_read_*_<address>.bin), in address order, and assemble them into one image.

Format (trezor-firmware-legacy-v1.13.1/storage/norcow.c and norcow_bitwise.h - the implementation the legacy
firmware uses on STM32; reference/ in this folder holds the blockwise variant, which is NOT what the chip shows):
the area starts with the magic "NRC2" (4 bytes) and the storage version stored bit-inverted (4 bytes); then items
of prefix (key 2 bytes, length 2 bytes, little-endian) and the value, padded with zeros to a multiple of 4 bytes.
A deleted item keeps its length, has key 0x0000 and a zeroed value.  A key of 0xFFFF is free space; the walk stops
there.  A prefix whose length cannot be right is reported and skipped to the nearest offset where items chain again.

Key numbers and names are the firmware's (reference/storage_storage.c lines 45-72, APP_STORAGE = 0x00):
  0x0001 PIN_LOGS, 0x0002 EDEK_PVC (salt 4 + two 32-byte keys + PVC 8 = 76 bytes), 0x0003 PIN_NOT_SET,
  0x0004 VERSION (protected), 0x0005 STORAGE_TAG, 0x0006 WIPE_CODE_DATA, 0x0007 STORAGE_UPGRADED,
  0x0008 UNAUTH_VERSION; key 0x0000 = a deleted item (NORCOW_KEY_DELETED); 0xFFFF = free space.

Run (from storage-sim):  /home/tdaly/.cwvenv/bin/python bl_norcow_parse.py [glitch-results] [--out image.bin]
"""
import glob, os, sys, struct

NAMES = {0x0000: 'a deleted item', 0x0001: 'PIN_LOGS', 0x0002: 'EDEK_PVC', 0x0003: 'PIN_NOT_SET', 0x0004: 'VERSION (protected)',
         0x0005: 'STORAGE_TAG', 0x0006: 'WIPE_CODE_DATA', 0x0007: 'STORAGE_UPGRADED', 0x0008: 'UNAUTH_VERSION'}

def load(folder):
    pieces = []
    for q in glob.glob(os.path.join(folder, 'bl_read_*.bin')):
        b = os.path.basename(q)[:-4]
        try: pieces.append((int(b[-8:], 16), open(q, 'rb').read(), q))
        except ValueError: pass
    return sorted(pieces)

START = os.environ.get('S2_ADDR', '0x08008000')          # the storage set's first address (pieces below it, e.g. the vector table, are left out)

def assemble(pieces, base=None):
    """Concatenate from START; returns (image, coverage, first gap)."""
    if not pieces: return b'', [], None
    base = base if base is not None else int(START, 0)
    pos = base; img = b''; cov = []; gap = None; seen = {}
    for a, d, q in pieces:
        if a + len(d) <= pos:                         # entirely below the start (or an old copy): left out
            cov.append((a, len(d), q, 'left out (below the storage set)')); continue
        if a < pos:                                   # an overlapping re-read: compare it with what we have
            off = a - pieces[0][0]; n = min(len(d), len(img) - off)
            same = img[off:off + n] == d[:n]
            cov.append((a, len(d), q, 'same as the copy already there' if same else 'DIFFERS from the copy already there'))
            if a + len(d) <= pos: continue
            d = d[pos - a:]; a = pos
        if a != pos:
            gap = pos; break
        img += d; pos = a + len(d); cov.append((a, len(d), q, ''))
    return img, cov, gap

MAX_LEN = 4096          # no NORCOW item is larger than a quarter sector
ALIGN = 4               # norcow_bitwise.h pads every item with zeros to FLASH_BLOCK_SIZE (4 on the STM32F2 build)

def prefix_at(img, off):
    """(key, length) at off, or None."""
    if off + 4 > len(img): return None
    return struct.unpack_from('<HH', img, off)

def plausible(img, off):
    """Can an item start at off?  (key, length) readable, length sane, key not the free marker."""
    p = prefix_at(img, off)
    return p is not None and p[0] != 0xFFFF and p[1] <= MAX_LEN

def chain_ok(img, off, need=2):
    """Do at least `need` plausible items follow at off (the last may run past the end of the image)?"""
    n = 0; o = off
    while o + 4 <= len(img) and n < need:
        if not plausible(img, o): return n
        n += 1; o = (o + 4 + prefix_at(img, o)[1] + ALIGN - 1) // ALIGN * ALIGN
    return n

def walk(img, start):
    """Yield (offset, key, length, value).  At a prefix that cannot be an item (length > MAX_LEN) the walk looks
    for the nearest offset where a plausible chain of items continues and reports the bytes skipped."""
    off = start; n = len(img)
    while off + 4 <= n:
        key, ln = struct.unpack_from('<HH', img, off)
        if key == 0xFFFF: return
        if ln > MAX_LEN:
            for skip in range(4, 1025, 4):
                if chain_ok(img, off + skip, 2) >= 2:
                    yield (off, key, -(off + skip - off), img[off:off + skip]); off += skip; break
            else:
                yield (off, key, ln, img[off + 4:n]); return
            continue
        if off + 4 + ln > n:                          # the value runs past the end of what is saved
            yield (off, key, ln, img[off + 4:n]); return
        yield (off, key, ln, img[off + 4:off + 4 + ln])
        off = (off + 4 + ln + ALIGN - 1) // ALIGN * ALIGN

def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    folder = args[0] if args else 'glitch-results'
    out = None
    if '--out' in sys.argv: out = sys.argv[sys.argv.index('--out') + 1]; args = [a for a in args if a != out]
    pieces = load(folder)
    print('%d saved piece(s) in %s' % (len(pieces), folder))
    for a, d, q in pieces:
        print('   0x%08X  %5d bytes  xor %02x  not-FF %4d  %s' % (a, len(d), __import__('functools').reduce(lambda x, y: x ^ y, d, 0), sum(1 for b in d if b != 0xFF), os.path.basename(q)))
    if not pieces: return
    img, cov, gap = assemble(pieces)
    base = int(START, 0)
    for a, n, q, note in cov:
        if note: print('   0x%08X (%d bytes) %s' % (a, n, note))
    print('image: 0x%08X .. 0x%08X (%d bytes)%s' % (base, base + len(img) - 1, len(img), '' if gap is None else '  - STOPS at the gap 0x%08X' % gap))
    if out:
        with open(out, 'wb') as f: f.write(img)
        print('written: %s' % out)
    magic = img[:4]; ver = struct.unpack_from('<I', img, 4)[0]
    print('header: magic %s (%s), stored version word 0x%08X -> version %d' % (magic, 'NORCOW NRC2' if magic == b'NRC2' else 'NOT NRC2', ver, (~ver) & 0xFFFFFFFF))
    print('items (offset, key, length, first bytes):')
    for off, key, ln, val in walk(img, 8):
        if ln < 0:
            print('   +0x%04X (0x%08X)  NOT AN ITEM: key 0x%04X length %d - %d bytes skipped: %s%s' % (
                off, base + off, key, struct.unpack_from('<H', val[:4])[0], len(val), val[:16].hex(' '), ' ...' if len(val) > 16 else ''))
            continue
        nz = sum(1 for b in val if b != 0)
        rep = len(val) >= 8 and len(set(val[i:i + 4] for i in range(0, len(val) - 3, 4))) == 1
        print('   +0x%04X (0x%08X)  key 0x%04X  len %5d  %s%s%s%s' % (off, base + off, key, ln, val[:16].hex(' '), '   = ' + NAMES.get(key, '') if NAMES.get(key) else '',
              ('   = value %d' % struct.unpack_from('<I', val)[0]) if key == 0x0008 and len(val) == 4 else '',
              '   <- 4-byte pattern repeated' if rep else ('   <- all zero' if nz == 0 else '')))
    end = 8
    for off, key, ln, val in walk(img, 8): end = (off + 4 + abs(ln) + ALIGN - 1) // ALIGN * ALIGN
    if end + 4 <= len(img):
        k = struct.unpack_from('<H', img, end)[0]
        print('walk ended at +0x%04X: %s' % (end, 'free space (key FFFF)' if k == 0xFFFF else 'key 0x%04X with its value not saved yet' % k))

if __name__ == '__main__':
    main()
