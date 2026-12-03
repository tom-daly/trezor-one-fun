/* romstub.c - tiny SRAM program for the owner's RDP2 test chip (STM32F205, Cortex-M3).
 *
 * Loaded over SWD after a landed downgrade, then started by a pin reset: with BOOT0 high and
 * BOOT1 high the chip SRAM-boots, i.e. it takes SP and the reset vector from 0x20000000.
 * Talks on USART1 (PA9 = TX, PA10 = RX), 115200 8E1, on the internal 16 MHz HSI, no PLL.
 *
 * Layout copied from the joegrand payload (payload_f2.bin), the only image PROVEN to start on
 * this chip (2026-11-30, 3/3 lands): reset vector 0x20000301, code from 0x20000300, interrupts and
 * faults enabled first thing. (Its SP was 0x20001000; run 6 showed the stack pointer makes no
 * difference, and the image outgrew that stack, so it is 0x20001800 now.) An earlier build with SP 0x20004000 and
 * its entry elsewhere printed nothing in three runs; whether the layout had anything to do with
 * that was never measured.
 *
 * The program only READS. It never writes flash or option bytes and it changes no chip state
 * except USART1, GPIOA and the clock selection, which it puts back before a jump.
 *
 * Host protocol (one command byte, then parameters):
 *   0x04 + addr(LE32) + len(LE32)  CMD_READCRC - same wire format as the joegrand payload, so
 *                                  fpb_jg_dump.read_data() works unchanged: echoes the 8
 *                                  parameter bytes, streams len bytes, then crc32 (LE32).
 *   'X' + addr(BE32)               answers 4 bytes (BE) read from that address.
 *   'I'                            answers one INFO line of register values.
 *   'J' + addr(BE32)               puts the peripherals back to their reset state, VTOR to 0, and jumps
 *                                  to addr (bit 0 must be set: Thumb) on the stack as it is. Nothing is
 *                                  read from the ROM first, so a jump into the ROM really tests the fetch.
 * Banner "ROMDUMP stub ready (boot 0x..)" at start, and again whenever the command loop has
 * been idle for 700000 loop passes (about 2 s at the pass rate run 6 measured) - so one lost banner
 * cannot look like "not running".
 * AUTOBAUD (v5, 2026-11-30 run 6): the first banner goes out at a FIXED BRR of 139, which is right only
 * if the chip clock is 16 MHz; the host never decoded it (53 garbled bytes for 31 characters) although
 * the stub provably ran. The stub then measures the host's baud the way the joegrand payload does (one
 * 0x55 from the host, timed with SysTick), sets BRR from it and repeats the banner with "brr 0x..".
 * Every later 'U' (0x55) command repeats the measurement. The measured value is MARK[24] (ticks per
 * host bit = HCLK / 115200) and MARK[25] (ticks for 8 host bits).
 * On a fault: the record goes to SRAM first, then "CRASH ..." on the UART if it is up, then halt.
 * A pin reset restarts the stub: the chip SRAM-boots again and RDP1 holds across a pin reset.
 */
#include <stdint.h>
#include <stddef.h>

#define __IO volatile

/* ---- STM32F205 registers (RM0033 Rev 10) ---- */
#define PERIPH_BASE   0x40000000UL
#define RCC_BASE      (PERIPH_BASE + 0x00023800UL)      /* 0x40023800 */
#define RCC_CR        (*(__IO uint32_t *)(RCC_BASE + 0x00))
#define RCC_CFGR      (*(__IO uint32_t *)(RCC_BASE + 0x08))
#define RCC_AHB1ENR   (*(__IO uint32_t *)(RCC_BASE + 0x30))
#define RCC_APB2RSTR  (*(__IO uint32_t *)(RCC_BASE + 0x24))
#define RCC_APB2ENR   (*(__IO uint32_t *)(RCC_BASE + 0x44))

typedef struct {
    __IO uint32_t MODER, OTYPER, OSPEEDR, PUPDR, IDR, ODR, BSRR, LCKR, AFRL, AFRH;
} GPIO_TypeDef;
#define GPIOA         ((GPIO_TypeDef *)(PERIPH_BASE + 0x00020000UL))   /* 0x40020000 */

typedef struct {
    __IO uint32_t SR, DR, BRR, CR1, CR2, CR3, GTPR;
} USART_TypeDef;
#define USART1        ((USART_TypeDef *)(PERIPH_BASE + 0x00011000UL))  /* 0x40011000 */
#define USART_SR_PE   (1u << 0)
#define USART_SR_FE   (1u << 1)
#define USART_SR_NE   (1u << 2)
#define USART_SR_ORE  (1u << 3)
#define USART_SR_RXNE (1u << 5)
#define USART_SR_TC   (1u << 6)
#define USART_SR_TXE  (1u << 7)
#define USART_CR1_UE  (1u << 13)

#define FLASH_ACR     (*(__IO uint32_t *)0x40023C00UL)
#define FLASH_SR      (*(__IO uint32_t *)0x40023C0CUL)
#define FLASH_OPTCR   (*(__IO uint32_t *)0x40023C14UL)
#define SCB_CPUID     (*(__IO uint32_t *)0xE000ED00UL)
#define SCB_VTOR      (*(__IO uint32_t *)0xE000ED08UL)
#define SCB_ICSR      (*(__IO uint32_t *)0xE000ED04UL)
#define SCB_CFSR      (*(__IO uint32_t *)0xE000ED28UL)
#define SCB_HFSR      (*(__IO uint32_t *)0xE000ED2CUL)
#define SCB_MMFAR     (*(__IO uint32_t *)0xE000ED34UL)
#define SCB_BFAR      (*(__IO uint32_t *)0xE000ED38UL)
#define DHCSR         (*(__IO uint32_t *)0xE000EDF0UL)
#define FP_CTRL       (*(__IO uint32_t *)0xE0002000UL)
#define ROM_VECTORS   0x1FFF0000UL

/* ---- progress markers in SRAM (read by the host over SWD; the host zeroes them before a boot) ----
 * Above the stack top, so the stack can never reach them.
 *  0: 'STU'+stage      1: boot count      2: heartbeat (incremented while waiting for a command)
 *  3: fault record valid
 *  4..20: fault record: exception number pc lr psr r0 r1 r2 r3 r12 cfsr hfsr mmfar bfar optcr rcc_cfgr rcc_cr vtor
 * 21: 'OP'+code of the last operation started   22: its address   23: its length
 * 24: BRR measured from the host's 0x55 (0 until measured)   25: HCLK ticks for 8 host bits
 * Stages: 1 entry  2 memory cleared + vector table set  3 clock on HSI  4 peripheral clocks on
 *         5 UART initialised  6 fixed-rate banner sent  7 waiting for the host's 0x55
 *         8 baud measured, banner sent at it  9 command received
 * Operations: 1 INFO   2 'X' read   3 CMD_READCRC   4 'J' jump                                      */
#define MARK          ((__IO uint32_t *)0x20002000u)
#define STAGE(s)      do { MARK[0] = 0x53545500u | (s); } while (0)
#define OP(c, a, n)   do { MARK[22] = (a); MARK[23] = (n); MARK[21] = 0x4f500000u | (c); } while (0)

/* ---- compiler may synthesize calls to these; freestanding, so define them ---- */
void *memset(void *d, int c, size_t n) { unsigned char *p = d; while (n--) *p++ = (unsigned char)c; return d; }
void *memcpy(void *d, const void *s, size_t n) { unsigned char *a = d; const unsigned char *b = s; while (n--) *a++ = *b++; return d; }

/* ---- USART1 helpers ---- */
static void force_hsi(void)
{
    RCC_CR |= (1u << 0);                                  /* HSION */
    while (!(RCC_CR & (1u << 1))) { }                     /* HSIRDY */
    RCC_CFGR &= ~0x0000FCF3u;                             /* SW = HSI, prescalers /1 */
    while (((RCC_CFGR >> 2) & 3u) != 0u) { }              /* SWS = HSI */
}
static void init_usart1(void)
{
    GPIOA->MODER   &= ~((3u << (9 * 2)) | (3u << (10 * 2)));
    GPIOA->MODER   |=  ((2u << (9 * 2)) | (2u << (10 * 2)));         /* alternate function */
    GPIOA->OSPEEDR |=  ((3u << (9 * 2)) | (3u << (10 * 2)));         /* high speed */
    GPIOA->AFRH    &= ~((0xFu << ((9 - 8) * 4)) | (0xFu << ((10 - 8) * 4)));
    GPIOA->AFRH    |=  ((7u   << ((9 - 8) * 4)) | (7u   << ((10 - 8) * 4)));  /* AF7 = USART1 */
    USART1->CR1 = 0; USART1->CR2 = 0; USART1->CR3 = 0;
    USART1->BRR = (16000000u + 115200u / 2u) / 115200u;              /* 139 */
    (void)USART1->SR; (void)USART1->DR;                             /* drop stale flags/bytes */
    USART1->CR1 = (1u << 12) | (1u << 10) | (1u << 3) | (1u << 2) | USART_CR1_UE; /* 9-bit word, even parity, TE, RE, UE */
    for (volatile uint32_t i = 0; i < 2000; i++) { }
}
static int uart_up(void) { return (USART1->CR1 & USART_CR1_UE) != 0; }
static void putc_(uint8_t c)
{
    /* bounded wait: never hang forever if the UART is not alive (e.g. in a fault handler) */
    for (uint32_t t = 0; !(USART1->SR & USART_SR_TXE); t++) if (t > 2000000u) return;
    USART1->DR = c;
}
static void puts_(const char *s) { while (*s) putc_((uint8_t)*s++); }
static void puthex(uint32_t v)
{
    for (int i = 28; i >= 0; i -= 4) { uint8_t d = (v >> i) & 0xFu; putc_(d < 10 ? '0' + d : 'a' + d - 10); }
}
static void put4le(uint32_t v) { for (int i = 0; i < 4; i++) putc_((uint8_t)(v >> (8 * i))); }
static void put4be(uint32_t v) { for (int i = 3; i >= 0; i--) putc_((uint8_t)(v >> (8 * i))); }
/* waits up to `limit` passes; -1 on timeout. The cost of a pass was never computed; run 6 measured
 * roughly 350000 passes per second on this chip (700000 passes = about 2 s). Parameter bytes get a
 * shorter limit: a command whose parameters stop arriving is dropped instead of blocking the loop. */
static int getc_(uint32_t limit)
{
    for (uint32_t n = 0; !limit || n < limit; n++) {
        MARK[2]++;                                          /* heartbeat: the command loop is alive */
        uint32_t sr = USART1->SR;
        if (sr & (USART_SR_PE | USART_SR_FE | USART_SR_NE | USART_SR_ORE)) { (void)USART1->DR; continue; }
        if (sr & USART_SR_RXNE) return (int)(uint8_t)USART1->DR;
    }
    return -1;
}
/* 0 = got 4 bytes, -1 = timed out */
static int get32be(uint32_t *out) { uint32_t v = 0; for (int i = 0; i < 4; i++) { int c = getc_(300000u); if (c < 0) return -1; v = (v << 8) | (uint32_t)c; } *out = v; return 0; }
static int get32le(uint32_t *out) { uint32_t v = 0; for (int i = 0; i < 4; i++) { int c = getc_(300000u); if (c < 0) return -1; v |= (uint32_t)c << (8 * i); } *out = v; return 0; }

/* ---- autobaud: the joegrand payload's method ---- */
#define SYST_CSR (*(__IO uint32_t *)0xE000E010u)
#define SYST_RVR (*(__IO uint32_t *)0xE000E014u)
#define SYST_CVR (*(__IO uint32_t *)0xE000E018u)
#define PA10    (1u << 10)

/* PA10 becomes a pulled-up input and SysTick counts HCLK cycles while the host sends one 0x55
 * (0101 0101 LSB first: eight edges one bit apart after the start bit). Returns the HCLK ticks per
 * host bit, i.e. the BRR that matches our UART to the host whatever the clock is. Only a byte whose
 * eight edges are evenly spaced (within a third) is accepted as the 0x55; any other byte is ignored.
 * Blocks until then. PA10 is put back to alternate function afterwards. */
static uint32_t autobaud(void)
{
    uint32_t elapsed = 0;
    for (uint32_t t = 0; !(USART1->SR & USART_SR_TC); t++) if (t > 2000000u) break;   /* let the last byte leave */
    USART1->CR1 &= ~USART_CR1_UE;
    GPIOA->MODER &= ~(3u << (10 * 2));
    GPIOA->PUPDR = (GPIOA->PUPDR & ~(3u << (10 * 2))) | (1u << (10 * 2));
    SYST_CSR = 0; SYST_RVR = 0x00FFFFFFu; SYST_CVR = 0; SYST_CSR = 5u;   /* enable, HCLK, no interrupt */
    for (;;) {
        while (!(GPIOA->IDR & PA10)) { MARK[2]++; }        /* wait for the line to be idle */
        while (GPIOA->IDR & PA10) { MARK[2]++; }           /* wait for the start bit */
        uint32_t t[9]; t[0] = SYST_CVR;
        for (int i = 1; i <= 8; i++) {
            if (i & 1) { while (!(GPIOA->IDR & PA10)) { } }
            else      { while (GPIOA->IDR & PA10) { } }
            t[i] = SYST_CVR;
        }
        uint32_t mx = 0, mn = 0xFFFFFFFFu; int even = 1;
        for (int i = 0; i < 8; i++) {
            uint32_t d = (t[i] - t[i + 1]) & 0x00FFFFFFu;
            if (d < 8u) { even = 0; break; }               /* shorter than a bit of a 2 Mbaud line: noise */
            if (d > mx) mx = d;
            if (d < mn) mn = d;
        }
        if (even && mn * 3u > mx * 2u) { elapsed = (t[0] - t[8]) & 0x00FFFFFFu; break; }
    }
    SYST_CSR = 0;
    while (!(GPIOA->IDR & PA10)) { }                       /* let the stop bit pass */
    GPIOA->PUPDR &= ~(3u << (10 * 2));
    GPIOA->MODER |= (2u << (10 * 2));                      /* PA10 back to USART1_RX */
    return elapsed;
}
static void set_brr(uint32_t brr)
{
    USART1->CR1 &= ~USART_CR1_UE; USART1->BRR = brr; USART1->CR1 |= USART_CR1_UE;
}

/* ---- CRC-32 (zlib-compatible), one byte at a time, no table ---- */
static uint32_t crc32_byte(uint32_t crc, uint8_t b)
{
    crc ^= b;
    for (int i = 0; i < 8; i++) crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
    return crc;
}

/* ---- fault reporting ---- */
__attribute__((used)) void fault_c(uint32_t *frame)       /* called from Fault_Entry's asm */
{
    /* the record first: it survives even if a later line of this handler faults too */
    MARK[4]=frame[7]&0x1FFu;                                /* exception number, from the stacked xPSR */
    MARK[5]=frame[6]; MARK[6]=frame[5]; MARK[7]=frame[7];
    MARK[8]=frame[0]; MARK[9]=frame[1]; MARK[10]=frame[2]; MARK[11]=frame[3]; MARK[12]=frame[4];
    MARK[13]=SCB_CFSR; MARK[14]=SCB_HFSR; MARK[15]=SCB_MMFAR; MARK[16]=SCB_BFAR;
    MARK[17]=0; MARK[18]=RCC_CFGR; MARK[19]=RCC_CR; MARK[20]=SCB_VTOR; MARK[3]=1;
    MARK[17]=FLASH_OPTCR;
    if (uart_up()) {
        puts_("\nCRASH exc="); puthex(frame[7]&0x1FFu);    /* 3 hard fault, 4 memory management, 5 bus, 6 usage */
        puts_(" pc=");  puthex(frame[6]);
        puts_(" lr=");  puthex(frame[5]);
        puts_(" psr="); puthex(frame[7]);
        puts_(" r0=");  puthex(frame[0]);
        puts_(" r1=");  puthex(frame[1]);
        puts_(" r2=");  puthex(frame[2]);
        puts_(" r3=");  puthex(frame[3]);
        puts_(" r12="); puthex(frame[4]);
        puts_(" cfsr="); puthex(SCB_CFSR);
        puts_(" hfsr="); puthex(SCB_HFSR);
        puts_(" mmfar="); puthex(SCB_MMFAR);
        puts_(" bfar="); puthex(SCB_BFAR);
        puts_("\n");
    }
    for (;;) { }                                           /* halt; a pin reset restarts the stub */
}
__attribute__((naked)) void Fault_Entry(void)
{
    __asm volatile(
        "tst lr, #4            \n"
        "ite eq                \n"
        "mrseq r0, msp         \n"
        "mrsne r0, psp         \n"
        "b fault_c             \n"
        ::: "memory");
}

/* ---- jump: leave the chip as the stub found it, then enter addr ---- */
__attribute__((noreturn)) static void restore_and_jump(uint32_t addr)
{
    while (!(USART1->SR & USART_SR_TC)) { }                /* last character fully sent */
    RCC_APB2RSTR |= (1u << 4); RCC_APB2RSTR &= ~(1u << 4); /* reset USART1 */
    RCC_APB2ENR  &= ~(1u << 4);
    RCC_AHB1ENR  &= ~(1u << 0);                            /* GPIOA clock off */
    GPIOA->MODER = 0xA8000000u; GPIOA->OSPEEDR = 0x00000000u;
    GPIOA->PUPDR = 0x64000000u; GPIOA->AFRH = 0x00000000u;  /* reset values */
    RCC_CFGR = 0x00000000u;                                /* HSI, prescalers /1 */
    RCC_CR   = 0x00000001u;                                /* HSI on, everything else off */
    SCB_VTOR = 0;                                          /* vector table at address 0 */
    /* The stack is kept as it is. Reading the ROM's initial SP (as this did before run 7) would itself
     * fault in the state measured on 2026-11-30, before the jump could test anything. */
    __asm volatile("bx %0" :: "r"(addr) : "memory");
    __builtin_unreachable();
}

static void banner(void)
{
    puts_("\nROMDUMP stub ready (boot 0x"); puthex(MARK[1]);
    if (MARK[24]) { puts_(" brr 0x"); puthex(MARK[24]); }
    puts_(")\n");
}

static void main_stub(void)
{
    STAGE(3); force_hsi();  STAGE(4);
    RCC_AHB1ENR |= (1u << 0);                              /* GPIOA clock */
    RCC_APB2ENR |= (1u << 4);                              /* USART1 clock */
    (void)RCC_AHB1ENR;
    for (volatile uint32_t i = 0; i < 2000; i++) { }
    init_usart1();  STAGE(5);
    banner();       STAGE(6);                          /* fixed rate: right only if HCLK is 16 MHz */

    for (;;) {
        STAGE(7);                                      /* waiting for the host's 0x55 */
        uint32_t elapsed = autobaud();
        MARK[25] = elapsed; MARK[24] = (elapsed + 4u) >> 3;
        set_brr(MARK[24]);  STAGE(8);
        for (volatile uint32_t i = 0; i < 60000; i++) { }   /* let the line sit idle before the first byte */
        banner();                                      /* at the measured rate */
        for (;;) {
            int c = getc_(700000u);
            if (c < 0) { banner(); continue; }         /* idle: say so again */
            STAGE(9);
            if (c == 0x55) break;                      /* 'U': measure the baud again */
            switch (c) {
            case 0x04: {                                       /* CMD_READCRC */
                uint32_t addr, len;
                if (get32le(&addr) || get32le(&len)) break;
                OP(3, addr, len);
                put4le(addr); put4le(len);
                const uint8_t *p = (const uint8_t *)addr;
                uint32_t crc = 0xFFFFFFFFu;
                for (uint32_t i = 0; i < len; i++) {
                    uint8_t b = p[i];
                    putc_(b);
                    crc = crc32_byte(crc, b);
                }
                put4le(crc ^ 0xFFFFFFFFu);
                break;
            }
            case 'X': {                                        /* one 32-bit word */
                uint32_t a;
                if (get32be(&a)) break;
                OP(2, a, 4);
                put4be(*(__IO uint32_t *)a);
                break;
            }
            case 'I': {                                        /* register line */
                OP(1, 0, 0);
                puts_("INFO VTOR="); puthex(SCB_VTOR);       /* no flash-controller register here: see fault_c */
                puts_(" ICSR="); puthex(SCB_ICSR);
                puts_(" DHCSR="); puthex(DHCSR);
                puts_(" FP_CTRL="); puthex(FP_CTRL);
                puts_(" CFSR="); puthex(SCB_CFSR);
                puts_(" RCC_CR="); puthex(RCC_CR);
                puts_(" RCC_CFGR="); puthex(RCC_CFGR);
                puts_(" BRR="); puthex(USART1->BRR);
                puts_(" T8="); puthex(MARK[25]);
                puts_("\n");
                break;
            }
            case 'J': {                                        /* jump */
                uint32_t addr;
                if (get32be(&addr)) break;
                OP(4, addr, 0);
                puts_("JUMP "); puthex(addr); puts_("\n");
                restore_and_jump(addr);
            }
            default:
                break;
            }
        }
    }
}

/* ---- vector table at 0x20000000: word 0 = SP, word 1 = reset (Thumb) ---- */
extern uint32_t _estack;
void Reset_Handler(void);
typedef void (*vector_t)(void);
__attribute__((section(".vectors"), used))
const vector_t vectors[] = {
    (vector_t)&_estack,
    Reset_Handler,          /*  1 reset      */
    Fault_Entry,            /*  2 NMI        */
    Fault_Entry,            /*  3 hard fault */
    Fault_Entry,            /*  4 memory management */
    Fault_Entry,            /*  5 bus fault  */
    Fault_Entry,            /*  6 usage fault */
    0, 0, 0, 0,             /*  7..10        */
    0,                      /* 11 SVCall     */
    0,                      /* 12 debug monitor */
    0,                      /* 13 reserved   */
    0,                      /* 14 PendSV     */
    0,                      /* 15 SysTick    */
};

/* First function in memory (0x20000300), so the reset vector is 0x20000301 like the payload's. */
__attribute__((section(".text.entry"), used, noreturn))
void Reset_Handler(void)
{
    extern uint32_t _sbss, _ebss;
    __asm volatile("cpsie if" ::: "memory");               /* as the joegrand payload does */
    uint32_t boots = ((MARK[0] & 0xFFFFFF00u) == 0x53545500u) ? MARK[1] + 1u : 1u;
    MARK[1] = boots; STAGE(1);                             /* entry reached */
    for (uint32_t *p = &_sbss; p < &_ebss; ) *p++ = 0;    /* SRAM keeps stale data across a pin reset */
    SCB_VTOR = (uint32_t)vectors;                         /* 0x20000000: bit 29 set = SRAM */
    STAGE(2);
    main_stub();
    for (;;) { }
}
