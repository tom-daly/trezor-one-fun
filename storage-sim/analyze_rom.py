#!/usr/bin/env python
"""analyze_rom.py - recursive-descent function recovery + call graph for the dumped
STM32F2 system bootloader ROM (sysmem_1FFF0000.bin). Capstone Thumb (Cortex-M3).

Seeds from the vector table and the known command handlers, follows bl/b.w targets,
recovers function entries + extents, and emits a function table with a call graph and
named well-known functions. Output: sysmem_1FFF0000.functions.txt
"""
import sys, struct, collections
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB, CS_MODE_MCLASS
from capstone.arm import ARM_OP_IMM, ARM_GRP_CALL, ARM_GRP_JUMP

BASE=0x1FFF0000
BIN='/home/tdaly/trezor-btc/storage-sim/glitch-results/sysmem_1FFF0000.bin'
OUT='/home/tdaly/trezor-btc/storage-sim/glitch-results/sysmem_1FFF0000.functions.txt'
d=open(BIN,'rb').read(); END=BASE+len(d)

NAMED={0x1FFF3DE4:'reset_handler',0x1FFF3DD8:'nmi/dflt',0x1FFF3DDC:'default_handler',
       0x1FFF1EE0:'main_cmd_loop',0x1FFF1F00:'send_NACK',0x1FFF1F68:'cmd_Get',
       0x1FFF1F7E:'cmd_GetVersion',0x1FFF1F98:'cmd_GetID',0x1FFF1FAC:'cmd_ReadMemory',
       0x1FFF2020:'cmd_Go',0x1FFF2054:'cmd_WriteMemory',0x1FFF2172:'cmd_ExtendedErase',
       0x1FFF21F8:'cmd_WriteProtect',0x1FFF2250:'cmd_WriteUnprotect',0x1FFF226C:'cmd_ReadoutProtect',
       0x1FFF2284:'cmd_ReadoutUnprotect',0x1FFF2448:'addr_region_classify',
       0x1FFF2298:'is_region_invalid',0x1FFF22A4:'classify_thunk',0x1FFF22C2:'send_ACK',
       0x1FFF22C6:'uart_recv_byte',0x1FFF22E0:'uart_send_byte',0x1FFF2308:'recv_addr4',
       # --- flash / option-byte primitives (evidence: FLASH regs 0x40023C00+) ---
       0x1FFF24B6:'flash_cr_unlock',       # KEYR=0x45670123/0xCDEF89AB if CR.LOCK
       0x1FFF24CE:'flash_opt_unlock',      # OPTKEYR=0x08192A3B/0x4C5D6E7F if OPTCR.OPTLOCK
       0x1FFF24E6:'flash_opt_program',     # set OPTCR.OPTSTRT -> commit option bytes
       0x1FFF2814:'rdp_is_active',         # (OPTCR&0xFF00)==0xAA00 ? 0 : 1  (the sw RDP check)
       0x1FFF27F2:'set_rdp_level',         # RDP image = 0xAA(unprot r4=0)/0xBB(prot) + commit
       0x1FFF266A:'flash_clear_sr',        # FLASH_SR=0xF2 (clear error flags)
       0x1FFF282A:'flash_read_sr',0x1FFF285A:'flash_wait_bsy',0x1FFF26CC:'flash_wait_bsy_inf',
       0x1FFF26C4:'flash_clear_sr_and_wait',
       0x1FFF2718:'flash_program_block',   # WriteMemory callee (unlock CR, program)
       0x1FFF25A6:'flash_erase',           # ExtendedErase callee (unlock CR, erase)
       0x1FFF20E4:'read_write_protection', # reads OPTION_BYTES nWRP
       0x1FFF24A4:'flash_lock',
       # --- clock / init / reset ---
       0x1FFF29D0:'startup_init',          # IWDG(0x40003000) + clock + rdp
       0x1FFF31EA:'clock_flash_init',      # FLASH_ACR=0x701 (latency+caches) + RCC
       0x1FFF31C2:'rcc_clock_config',      # RCC_CR
       0x1FFF3180:'deinit_for_jump',       # cmd_Go: reset clocks/latency before jump
       0x1FFF2A2A:'deinit_peripherals',    # GPIOA/B/C + SysTick + RCC RSTR
       0x1FFF18E6:'nvic_periph_init',0x1FFF3830:'gpio_init',0x1FFF387A:'rcc_ahb2_enable',
       0x1FFF3C5C:'systick_init',0x1FFF3394:'get_tick',0x1FFF3C6C:'system_reset'}

md=Cs(CS_ARCH_ARM, CS_MODE_THUMB|CS_MODE_MCLASS); md.detail=True

def ins_at(addr):
    o=addr-BASE
    if o<0 or o>=len(d): return None
    for ins in md.disasm(d[o:o+4],addr): return ins
    return None

# ---- seeds: vector table entries (thumb, clear bit0) + named handlers ----
seeds=set()
for i in range(1,16):                       # skip SP (word0); words 1..15 are handlers
    w=struct.unpack('<I',d[i*4:i*4+4])[0]
    if BASE<=(w&~1)<END: seeds.add(w&~1)
seeds|= {a for a in NAMED}

# ---- recursive descent: within each function, linear sweep until terminator; record calls ----
funcs={}                      # entry -> dict(end, calls:set, is_leaf)
callers=collections.defaultdict(set)
worklist=list(seeds); visited_entry=set()
TERM_MN={'pop','bx','b'}      # 'b'/'bx'/'pop{..pc}' end linear flow (b handled: unconditional)
while worklist:
    entry=worklist.pop()
    if entry in visited_entry: continue
    visited_entry.add(entry)
    addr=entry; calls=set(); end=entry; guard=0
    while guard<4000:
        guard+=1
        ins=ins_at(addr)
        if ins is None: break
        end=addr+ins.size
        mn=ins.mnemonic
        # call?
        is_call = ARM_GRP_CALL in ins.groups or mn.startswith('bl')
        tgt=None
        if ins.operands and ins.operands[-1].type==ARM_OP_IMM:
            tgt=ins.operands[-1].imm
        if is_call and tgt is not None and BASE<=tgt<END:
            calls.add(tgt); callers[tgt].add(entry)
            if tgt not in visited_entry: worklist.append(tgt)
        # unconditional branch within? treat b.w/b target as tail (new/continued fn)
        elif mn in ('b','b.w') and tgt is not None and BASE<=tgt<END:
            callers[tgt].add(entry)
            if tgt not in visited_entry and tgt not in seeds: worklist.append(tgt)
            break   # end of this linear block
        # terminators
        if mn.startswith('pop') and 'pc' in ins.op_str: break
        if mn in ('bx','bxns') : break
        if mn=='b' or mn=='b.w': break
        addr+=ins.size
    funcs[entry]=dict(end=end,calls=calls)

# ---- emit ----
def nm(a): return NAMED.get(a, f'sub_{a:08X}')
lines=[]
lines.append(f"STM32F2 bootloader ROM - recovered functions  (base 0x{BASE:08X}, {len(d)} bytes)")
lines.append(f"{len(funcs)} functions reached by recursive descent from {len(seeds)} seeds\n")
lines.append("ENTRY        NAME                      SIZE  #CALLERS  CALLS-OUT")
for e in sorted(funcs):
    f=funcs[e]; sz=f['end']-e; cs=sorted(f['calls'])
    callout=', '.join(nm(c) for c in cs[:6])+(' ...' if len(cs)>6 else '')
    lines.append(f"0x{e:08X} {nm(e):24s} {sz:5d}  {len(callers[e]):7d}  {callout}")
# call graph for the command handlers
lines.append("\n=== CALL GRAPH (command handlers -> callees) ===")
for e in sorted(funcs):
    if NAMED.get(e,'').startswith('cmd_') or NAMED.get(e,'')=='main_cmd_loop':
        cs=sorted(funcs[e]['calls'])
        lines.append(f"{nm(e)}:")
        for c in cs: lines.append(f"    -> {nm(c)}  (0x{c:08X})")
# most-called (shared utility) functions
lines.append("\n=== MOST-CALLED functions (shared utilities) ===")
for a,cc in sorted(callers.items(),key=lambda x:-len(x[1]))[:15]:
    lines.append(f"  {len(cc):3d} callers  {nm(a)}  0x{a:08X}")
open(OUT,'w').write('\n'.join(lines)+'\n')
print('\n'.join(lines[:40]))
print(f"\n... full map -> {OUT}  ({len(funcs)} functions)")
