#!/usr/bin/env python
"""chip4_parse.py - READ-ONLY: list the NORCOW items of a whole storage sector saved by chip_look.py."""
import sys, struct, glob, os
sys.argv = [sys.argv[0]]
import bl_norcow_parse as P
files = sorted(glob.glob(os.path.join('chips', os.environ.get('NAME', 'chip-4'), 'look', 'storage_*.bin')))
for fp in files:
    img = open(fp, 'rb').read(); base = int(fp[-12:-4], 16)
    if img[:4] != b'NRC2':
        print('%s: not NORCOW (first bytes %s)' % (fp, img[:8].hex())); continue
    v = (~struct.unpack_from('<I', img, 4)[0]) & 0xFFFFFFFF
    print('== %s: 0x%08X, %d bytes, magic %s, storage version %d' % (fp, base, len(img), img[:4], v))
    end = 8
    for off, key, ln, val in P.walk(img, 8):
        if ln < 0:
            print('   +0x%04X (0x%08X)  NOT AN ITEM: key 0x%04X - %d bytes skipped: %s' % (off, base + off, key, len(val), val[:16].hex(' '))); continue
        rep = len(val) >= 8 and len(set(val[i:i + 4] for i in range(0, len(val) - 3, 4))) == 1
        print('   +0x%04X (0x%08X)  key 0x%04X  len %5d  %s%s%s' % (off, base + off, key, ln, val[:20].hex(' '), '   = ' + P.NAMES[key] if P.NAMES.get(key) else '', '   <- repeated' if rep else ''))
        end = (off + 4 + abs(ln) + 3) // 4 * 4
    k = struct.unpack_from('<H', img, end)[0] if end + 2 <= len(img) else None
    print('   walk ended at +0x%04X: %s' % (end, 'free space (key FFFF)' if k == 0xFFFF else 'key 0x%044x??' % (k or 0)))
