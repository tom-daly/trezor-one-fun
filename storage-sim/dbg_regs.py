#!/usr/bin/env python
"""dbg_regs.py - register access and single-stepping over the debug port, done slowly enough for this ST-Link.

Why: jg_3b_run / romstab read core registers with a 3 ms pause before polling S_REGRDY. A first version of the
single-instruction test (2026-12-01 22:40) polled at once, read the stale DCRDR every time and printed the NMI
handler's PC as the value of every register. Nothing it printed means anything.

    import dbg_regs as D
    D.open()                      # attaches (with the usual retries); D.rd / D.wr are the plain 32-bit accesses
    D.halt()                      # -> True when S_HALT is set
    D.rdn(n), D.wrn(n, v)         # core register n (0-12 r0-r12, 13 SP, 14 LR, 15 PC, 16 xPSR, 17 MSP, 18 PSP, 20 CFBP)
    D.regs()                      # dict
    D.step()                      # one instruction when halted with debug enabled; -> True when halted again
"""
import time
import fpb_jg_dump as J
import romstub_run as R

DHCSR, DCRSR, DCRDR, DEMCR = 0xE000EDF0, 0xE000EDF4, 0xE000EDF8, 0xE000EDFC
CFSR, HFSR, MMFAR, BFAR = 0xE000ED28, 0xE000ED2C, 0xE000ED34, 0xE000ED38
NAMES = {k: 'r%d' % k for k in range(13)}
NAMES.update({13: 'SP', 14: 'LR', 15: 'PC', 16: 'xPSR', 17: 'MSP', 18: 'PSP', 20: 'CFBP'})

def open():
    return R.swd_attach()

def rd(a):
    return J._dev.get_mem32(a)

def wr(a, v):
    J._dev.set_mem32(a, v & 0xFFFFFFFF)

def _rdy():
    time.sleep(0.003)
    for _ in range(200):
        if rd(DHCSR) & 0x10000:
            return True
        time.sleep(0.001)
    return False

def rdn(n):
    wr(DCRSR, n & 0x3F)
    if not _rdy():
        raise IOError('DCRSR read of %s did not complete' % NAMES.get(n, n))
    return rd(DCRDR)

def wrn(n, v):
    wr(DCRDR, v)
    time.sleep(0.003)
    wr(DCRSR, 0x00010000 | (n & 0x3F))     # DCRSR: REGWNP is bit 16, REGSEL bits [5:0] (MEASURED 22:46: bit 31 does nothing)
    if not _rdy():
        raise IOError('DCRSR write of %s did not complete' % NAMES.get(n, n))

def halt():
    wr(DEMCR, 0)
    wr(DHCSR, 0xA05F0003)                 # C_DEBUGEN | C_HALT, no vector catch
    for _ in range(300):
        if rd(DHCSR) & 0x20000:
            return True
        time.sleep(0.001)
    return False

def step():
    """One instruction from where the core is halted; True when it has halted again."""
    wr(DHCSR, 0xA05F0007)                 # with the core halted: key | C_DEBUGEN | C_HALT | C_STEP (MEASURED 22:46: C_HALT must stay 1;
    for _ in range(400):                  #  clearing it (0xA05F0005) simply RESUMES the core)
        if rd(DHCSR) & 0x20000:
            return True
        time.sleep(0.001)
    return False

def resume():
    wr(DHCSR, 0xA05F0000)

def regs(keys=('r0', 'r1', 'r2', 'r3', 'r4', 'r5', 'r6', 'r7', 'r8', 'r9', 'r10', 'r11', 'r12', 'SP', 'LR', 'PC', 'xPSR')):
    inv = {v: k for k, v in NAMES.items()}
    return {k: rdn(inv[k]) for k in keys}

def setregs(d):
    inv = {v: k for k, v in NAMES.items()}
    for k, v in d.items():
        wrn(inv[k], v)

def faults():
    c = rd(CFSR)
    return 'CFSR 0x%08x (PRECISERR %d, BFARVALID %d, IBUSERR %d) BFAR 0x%08x HFSR 0x%08x' % (
        c, (c >> 9) & 1, (c >> 15) & 1, (c >> 8) & 1, rd(BFAR), rd(HFSR))

def clear_faults():
    wr(CFSR, 0x00030FF)
    wr(HFSR, 0xFFFFFFFF)
