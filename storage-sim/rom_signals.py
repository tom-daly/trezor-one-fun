#!/usr/bin/env python
"""rom_signals.py - per-function behavioral signals for the bootloader ROM, to drive naming.
For each recovered function: resolved peripheral/mem constants it loads, notable immediates,
mem-access widths, and named callees. Output: sysmem_signals.txt
"""
import sys, struct, collections
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB, CS_MODE_MCLASS
from capstone.arm import ARM_OP_IMM, ARM_OP_MEM, ARM_GRP_CALL

BASE=0x1FFF0000
BIN='/home/tdaly/trezor-btc/storage-sim/glitch-results/sysmem_1FFF0000.bin'
OUT='/home/tdaly/trezor-btc/storage-sim/glitch-results/sysmem_signals.txt'
d=open(BIN,'rb').read(); END=BASE+len(d)
md=Cs(CS_ARCH_ARM, CS_MODE_THUMB|CS_MODE_MCLASS); md.detail=True

# known function names (seed set from analyze_rom)
NAMED={0x1FFF3DE4:'reset_handler',0x1FFF1EE0:'main_cmd_loop',0x1FFF1F00:'send_NACK',
 0x1FFF1F68:'cmd_Get',0x1FFF1F7E:'cmd_GetVersion',0x1FFF1F98:'cmd_GetID',0x1FFF1FAC:'cmd_ReadMemory',
 0x1FFF2020:'cmd_Go',0x1FFF2054:'cmd_WriteMemory',0x1FFF2172:'cmd_ExtendedErase',
 0x1FFF21F8:'cmd_WriteProtect',0x1FFF2250:'cmd_WriteUnprotect',0x1FFF226C:'cmd_ReadoutProtect',
 0x1FFF2284:'cmd_ReadoutUnprotect',0x1FFF2448:'addr_region_classify',0x1FFF2298:'is_region_invalid',
 0x1FFF22A4:'classify_thunk',0x1FFF22C2:'send_ACK',0x1FFF22C6:'uart_recv_byte',
 0x1FFF22E0:'uart_send_byte',0x1FFF2308:'recv_addr4',0x1FFF27F2:'program_RDP_and_masserase',
 0x1FFF24A4:'system_reset'}

def peri(a):
    tbl=[(0x40023800,0x400,'RCC'),(0x40023C00,0x400,'FLASH'),(0x40020000,0x400,'GPIOA'),
         (0x40020400,0x400,'GPIOB'),(0x40020800,0x400,'GPIOC'),(0x40020C00,0x400,'GPIOD'),
         (0x40011000,0x400,'USART1'),(0x40004400,0x400,'USART2'),(0x40004800,0x400,'USART3'),
         (0x40006400,0x400,'CAN'),(0x40005400,0x400,'I2C'),(0x40013000,0x400,'SPI1'),
         (0x40003800,0x400,'SPI2'),(0x1FFFC000,0x10,'OPTION_BYTES'),(0x1FFF7800,0x210,'OTP'),
         (0xE000E000,0x1000,'NVIC/SCB'),(0xE0042000,0x400,'DBGMCU'),(0x40007000,0x400,'PWR'),
         (0x40013800,0x400,'SYSCFG'),(0x40012C00,0x400,'ADC')]
    for b,sz,n in tbl:
        if b<=a<b+sz: return f'{n}+0x{a-b:X}'
    if 0x08000000<=a<0x08200000: return f'FLASH_MEM+0x{a-0x08000000:X}'
    if 0x20000000<=a<0x20020000: return f'SRAM+0x{a-0x20000000:X}'
    if BASE<=a<END: return f'ROM:0x{a:08X}'
    return None

# recover functions same as analyze_rom (compact)
def ins_at(a):
    o=a-BASE
    if 0<=o<len(d):
        for i in md.disasm(d[o:o+4],a): return i
    return None
seeds=set(NAMED)
for i in range(1,16):
    w=struct.unpack('<I',d[i*4:i*4+4])[0]
    if BASE<=(w&~1)<END: seeds.add(w&~1)
funcs={}; wl=list(seeds); seen=set()
while wl:
    e=wl.pop()
    if e in seen: continue
    seen.add(e); a=e; end=e; g=0; calls=[]
    while g<4000:
        g+=1; ins=ins_at(a)
        if not ins: break
        end=a+ins.size; mn=ins.mnemonic
        tgt=ins.operands[-1].imm if ins.operands and ins.operands[-1].type==ARM_OP_IMM else None
        if (ARM_GRP_CALL in ins.groups or mn.startswith('bl')) and tgt and BASE<=tgt<END:
            calls.append(tgt)
            if tgt not in seen: wl.append(tgt)
        elif mn in ('b','b.w') and tgt and BASE<=tgt<END:
            if tgt not in seen and tgt not in seeds: wl.append(tgt)
            break
        if mn.startswith('pop') and 'pc' in ins.op_str: break
        if mn in ('bx','bxns','b','b.w'): break
        a+=ins.size
    funcs[e]=(end,calls)

# resolve literal-pool loads: ldr rX,[pc,#imm] -> *(word at pc-aligned+imm)
def sig(e,end):
    consts=set(); imms=set(); widths=set()
    a=e
    while a<end:
        ins=ins_at(a)
        if not ins: break
        mn=ins.mnemonic
        # pc-relative literal load
        for op in ins.operands:
            if op.type==ARM_OP_MEM and op.mem.base==md.reg_name(ins.operands[-1].reg) if False else False:
                pass
        if mn.startswith('ldr') and 'pc' in ins.op_str:
            # capstone puts the resolved addr in op.mem.disp relative to pc; compute
            # find '[pc, #imm]'
            try:
                disp=ins.operands[-1].mem.disp
                pcbase=(a+4)&~3
                ptr=pcbase+disp
                w=struct.unpack('<I',d[ptr-BASE:ptr-BASE+4])[0]
                p=peri(w)
                if p and not p.startswith('ROM:0x1FFF2'): consts.add(p)
                elif p: consts.add(p)
            except Exception: pass
        if mn.startswith(('ldr','str')):
            if mn[3:4]=='b' or 'b.w' in mn: widths.add('8')
            elif mn[3:4]=='h' or 'h.w' in mn: widths.add('16')
            else: widths.add('32')
        if mn=='cmp' and ins.operands and ins.operands[-1].type==ARM_OP_IMM:
            v=ins.operands[-1].imm
            if v in (0xAA,0xCC,0x55,0x79,0x1F,0x7F,0xFF,0x11,0x21,0x31,0x44): imms.add(hex(v))
        a+=ins.size
    return consts,imms,widths

def nm(a): return NAMED.get(a,f'sub_{a:08X}')
lines=["per-function signals (unnamed first). PERIPH = resolved constants loaded; "
       "CMP = notable immediates; W = access widths; CALLS = named callees\n"]
callers=collections.defaultdict(int)
for e,(end,calls) in funcs.items():
    for c in calls: callers[c]+=1
def row(e):
    end,calls=funcs[e]; consts,imms,widths=sig(e,end)
    named_calls=sorted({NAMED[c] for c in calls if c in NAMED})
    sz=end-e
    return (f"0x{e:08X} {nm(e):22s} sz={sz:<4d} callers={callers[e]:<2d}\n"
            f"    PERIPH: {', '.join(sorted(consts)) or '-'}\n"
            f"    CMP: {', '.join(sorted(imms)) or '-'}   W:{','.join(sorted(widths)) or '-'}   "
            f"CALLS: {', '.join(named_calls) or '-'}")
for e in sorted(funcs):
    if e not in NAMED: lines.append(row(e))
lines.append("\n---- already-named (for reference) ----")
for e in sorted(funcs):
    if e in NAMED: lines.append(row(e))
open(OUT,'w').write('\n'.join(lines)+'\n')
# print the signal-rich unnamed ones (those touching peripherals)
printed=0
for e in sorted(funcs):
    if e in NAMED: continue
    consts,imms,widths=sig(e,funcs[e][0])
    if consts or imms:
        print(row(e)); printed+=1
print(f"\n[{printed} unnamed funcs touch peripherals/notable imms; full -> {OUT}]")
