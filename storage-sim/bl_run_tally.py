#!/usr/bin/env python
"""bl_run_tally.py - what a stage-2 log (bl_glitch_read.py) contains: verdicts, rate, every ACK event by reply class,
glitch time and strength; the no-answer shots by strength and time.  Read-only; works on a finished or a running log.

Run (from storage-sim):  /home/tdaly/.cwvenv/bin/python bl_run_tally.py glitch-results/<date>_bl_glitch*.log [...]
"""
import re, sys, collections, statistics as st

SOAK = re.compile(r"\[soak\] (\d+) shots in ([\d.]+) min \(([\d.]+)/s\); \{'nack': (\d+), 'ACK': (\d+), 'dead': (\d+)\}; reads with (?:a valid checksum|data) (\d+)(?:; saved up to (0x[0-9A-F]+))?(?:; seam checks (\d+) \((\d+) identical\))?; passes (\d+); resyncs (\d+)")
END = re.compile(r"STAGE 2 ENDED: (\d+) shots in ([\d.]+) min; \{'nack': (\d+), 'ACK': (\d+), 'dead': (\d+)\}; (?:valid reads|reads with data) (\d+)(?:; saved up to (0x[0-9A-F]+) of (0x[0-9A-F]+))?(?:; seam checks (\d+) \((\d+) identical\))?; resyncs (\d+)")
HEAD = re.compile(r"stage 2: (\d+) shots; window ([\d.]+)-([\d.]+) us after the trigger edge = ext (\d+)-(\d+) cycles(?: \(([\d.]+) ns steps\))?")
ACK = re.compile(r"\[\+\] ACK without data at shot (\d+), ext \d+ \(([\d.]+) us\), REPEAT (\d+): (.*?) \(reply ([0-9a-f]*)\)")
READ = re.compile(r"\[\*\*\*\] (READ|PARTIAL READ|follow-on \d+(?: \(partial\))?): shot (\d+), ext \d+ \(([\d.]+) us\), REPEAT (\d+): (\d+) bytes from (0x[0-9A-F]+)")
VER = re.compile(r"\[\*\*\*\] VERIFY (SAME|DIFFERS): shot (\d+), ext \d+ \(([\d.]+) us\), REPEAT (\d+): (\d+) bytes from (0x[0-9A-F]+)(.*)")
DEAD = re.compile(r"no answer \(ext (\d+), REPEAT (\d+)\)")
DIRTY = re.compile(r"\[\.\] dirty reply ([0-9a-f]+) at shot (\d+), ext \d+ \(([\d.]+) us\), REPEAT (\d+)")
SEAML = re.compile(r"seam check: (\d+) of these (\d+) bytes were read before; (IDENTICAL this time|DIFFERENT now at \d+ byte\(s\), the first at 0x([0-9A-F]{8}) \(saved ([0-9a-f]{2}), now ([0-9a-f]{2})\))")
FOLLOW = re.compile(r"follow-on block (\d+): (.*)")

def section(txt, pos):
    """The next run in the file: from its 'stage 2:' header to its END line (or the end of the file)."""
    m = HEAD.search(txt, pos)
    if not m: return None, len(txt)
    e = END.search(txt, m.end())
    return txt[m.start():(e.end() if e else len(txt))], (e.end() if e else len(txt))

def tally(path):
    whole = open(path, errors='replace').read(); pos = 0; k = 0
    while True:
        txt, pos = section(whole, pos)
        if txt is None: break
        k += 1
        h = HEAD.search(txt); g = h.groups(); hstep = g[5]
        print('== %s  (run %d)' % (path, k))
        e = END.search(txt); soaks = SOAK.findall(txt)
        print('   planned %s shots, window %s-%s us after the trigger edge (ext %s-%s)' % (g[0], g[1], g[2], g[3], g[4]))
        def nz(x): return '-' if x is None else x
        if e:
            g = e.groups()
            print('   ENDED: %s shots in %s min; nack %s, ACK %s, no-answer %s; reads with data %s; saved up to %s of %s; seam checks %s (%s identical); resyncs %s' % (
                g[0], g[1], g[2], g[3], g[4], g[5], nz(g[6]), nz(g[7]), nz(g[8]), nz(g[9]), g[10]))
        elif soaks:
            g = soaks[-1]
            print('   not ended: last count %s shots in %s min (%s/s); nack %s, ACK %s, no-answer %s; reads with data %s; saved up to %s; seam checks %s (%s identical); passes %s; resyncs %s' % (
                g[0], g[1], g[2], g[3], g[4], g[5], g[6], nz(g[7]), nz(g[8]), nz(g[9]), g[10], g[11]))
        acks = [(int(a), float(b), int(c), d.strip(), r) for a, b, c, d, r in ACK.findall(txt)]
        reads = [(k, int(a), float(b), int(c), int(n), ad) for k, a, b, c, n, ad in READ.findall(txt)]
        got = sorted(set(int(x[5], 16) for x in reads))
        step = float(hstep) if hstep else 6.0                      # ns per ext cycle (6 at 166.67 MHz)
        dead = [(int(a) * step / 1000.0, int(b)) for a, b in DEAD.findall(txt)]
        dirty2 = DIRTY.findall(txt)
        for rb, s_, us, rp in dirty2:
            print('      DIRTY  shot %5d  %7.3f us  REPEAT %d  reply %s' % (int(s_), float(us), int(rp), rb))
        vers = VER.findall(txt)
        for kind, s_, us, rp, n_, ad, rest in vers:
            print('      VERIFY %-7s shot %5d  %7.3f us  REPEAT %d  %s bytes from %s%s' % (kind, int(s_), float(us), int(rp), n_, ad, rest if kind == 'DIFFERS' else ''))
        done = int(e.group(1)) if e else (int(soaks[-1][0]) if soaks else 0)
        full = [x for x in reads if x[4] == 256]; part = [x for x in reads if x[4] != 256]
        print('   ACK events %d (%s); reads with data %d (%d of 256 bytes, %d shorter pieces); no-answer %d (%s)' % (
            len(acks) + len(dirty2), ', '.join('%s x%d' % (c, n) for c, n in collections.Counter([x[3] for x in acks] + ['reply ' + x[0] for x in dirty2]).most_common()), len(reads), len(full), len(part), len(dead),
            '%.1f %% of the shots counted' % (100.0 * len(dead) / done) if done else '-'))
        for s_, us, rp, c, rb in acks:
            print('      ACK   shot %5d  %7.3f us  REPEAT %d  reply %-18s %s' % (s_, us, rp, rb or '-', c))
        for k, s_, us, rp, n_, ad in reads:
            print('      %-11s shot %5d  %7.3f us  REPEAT %d  %s bytes from %s' % (k, s_, us, rp, n_, ad))
        if got:
            print('      pieces saved: %d, 0x%08X .. 0x%08X' % (len(got), got[0], got[-1]))
        for line in FOLLOW.findall(txt):
            print('      follow-on block %s: %s' % line)
        sl = SEAML.findall(txt)
        if sl:
            print('      seam checks: %d, %d identical' % (len(sl), sum(1 for x in sl if x[2].startswith('IDENTICAL'))))
            for k, n, what, ad, was, now in sl:
                if what.startswith('DIFFERENT'): print('      DIFFERENT: 0x%s was %s in the saved copy, now %s' % (ad, was, now))
        if dead:
            byrep = collections.Counter(rp for _, rp in dead); t = sorted(x[0] for x in dead)
            print('      no-answer by REPEAT %s; time min %.1f / median %.1f / max %.1f us' % (dict(sorted(byrep.items())), t[0], st.median(t), t[-1]))
        if acks or reads:
            reps = collections.Counter([x[2] for x in acks] + [x[3] for x in reads] + [int(x[3]) for x in dirty2])
            print('      events by REPEAT %s' % dict(sorted(reps.items())))

if __name__ == '__main__':
    for p in sys.argv[1:]:
        tally(p)
