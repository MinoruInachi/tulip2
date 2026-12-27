/* cc.c -- c_cc: compile a small C program ON THE MACHINE and run it.
 *
 *     p = c_cc.compile(open("shader.c").read())   # ValueError: line 12: ...
 *     p.call("shade", img, w, h, stride, t)       # ints and buffers in, int out
 *     c_cc.effect(p, "process", bus)              # ...or on AMY's audio thread
 *
 * It is for the loop Python cannot run: a pixel per iteration, a sample per
 * iteration. The compiler is rcc700 (drivers/rcc700/rcc700t.c, a 700-line
 * single-pass C compiler for RV32, forked -- its header says how), and the
 * dialect is small: integers only. See docs/c_cc.md.
 *
 * ONE COMPILER, TWO WAYS TO RUN WHAT IT MAKES.
 *
 * The compiler always emits RV32 machine code. On the P4 that is the CPU:
 * the image goes into executable RAM and a call is a jump. Everywhere
 * else -- an arm64 laptop, a browser -- the same bytes are run by the
 * interpreter at the bottom of this file, ~200 lines covering exactly what
 * the compiler emits. So a program has one meaning on every target, the
 * desktop can TEST what the device will execute, and nothing here needs a
 * second compiler backend. The interpreter is also the SAFE one: every
 * load and store is checked against the buffers the call was handed, and a
 * loop that never ends runs out of budget instead of hanging the machine.
 * On the device there is no net: it is native code with real pointers, and
 * a wild one is a crash, as in any C.
 *
 * THE IMAGE IS NOT AN ELF. rcc_link() lays out pool | code | rodata | bss
 * at an address and writes one absolute address per pool slot; there is no
 * loader component because there is nothing left to load.
 *
 * WHAT A PROGRAM MAY CALL is the helper table below and nothing else: a
 * name that is neither defined in the source nor in the table fails the
 * link with the name. Helpers take and return ints only, so the same table
 * serves the native path and the interpreter.
 */

#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#include "lazy_mem.h"
#include "py/obj.h"
#include "py/runtime.h"
#include "py/mphal.h"

#include "amy.h"

#include "rcc700/rcc700t.c"

#if defined(__riscv) && (__riscv_xlen == 32)
#define CC_NATIVE 1
#include "esp_heap_caps.h"
#include "exec_mem.h"
#else
#define CC_NATIVE 0
#endif

/* ---- helpers a program may call --------------------------------------- */

#define CC_SIN_N 1024
static int16_t *cc_sintab;      /* made by the first compile(), kept */

/* isin(phase): one cycle is 65536; the answer is -32767..32767 */
static int32_t h_isin(int32_t ph, int32_t b, int32_t c, int32_t d)
{
    (void)b; (void)c; (void)d;
    return cc_sintab[((uint32_t)ph >> 6) & (CC_SIN_N - 1)];
}
static int32_t h_icos(int32_t ph, int32_t b, int32_t c, int32_t d)
{
    (void)b; (void)c; (void)d;
    return cc_sintab[(((uint32_t)ph + 16384u) >> 6) & (CC_SIN_N - 1)];
}
/* fxmul(a, b, shift): (a * b) >> shift through 64 bits -- the fixed-point
 * multiply a 32-bit `a * b` overflows on */
static int32_t h_fxmul(int32_t a, int32_t b, int32_t sh, int32_t d)
{
    (void)d;
    return (int32_t)(((int64_t)a * (int64_t)b) >> (sh & 63));
}
static uint32_t cc_rng = 0x2545f491u;
static int32_t h_irand(int32_t a, int32_t b, int32_t c, int32_t d)
{
    (void)a; (void)b; (void)c; (void)d;
    uint32_t x = cc_rng;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    cc_rng = x;
    return (int32_t)(x & 0x7fffffffu);
}
static int32_t h_isqrt(int32_t v, int32_t b, int32_t c, int32_t d)
{
    (void)b; (void)c; (void)d;
    if (v <= 0)
        return 0;
    uint32_t x = (uint32_t)v, r = 0, bit = 1u << 30;
    while (bit > x)
        bit >>= 2;
    while (bit) {
        if (x >= r + bit) { x -= r + bit; r = (r >> 1) + bit; }
        else r >>= 1;
        bit >>= 2;
    }
    return (int32_t)r;
}

typedef int32_t (*cc_helper_fn)(int32_t, int32_t, int32_t, int32_t);
static const struct { const char *name; cc_helper_fn fn; } cc_helpers[] = {
    {"isin",  h_isin},
    {"icos",  h_icos},
    {"fxmul", h_fxmul},
    {"irand", h_irand},
    {"isqrt", h_isqrt},
};
#define CC_N_HELPERS ((int)(sizeof(cc_helpers) / sizeof(cc_helpers[0])))

/* ---- the interpreter's address space ---------------------------------- */

#define CC_IMAGE_BASE 0x00100000u
#define CC_STACK_BASE 0x00800000u
#define CC_STACK_SIZE 65536u
#define CC_ARG_BASE   0x10000000u   /* argument i's buffer: this * (i + 1) */
#define CC_MAGIC_RET  0xfffffff0u   /* the return address of the outermost call */
#define CC_MAGIC_HOST 0xfffe0000u   /* + 4 * helper index */
#define CC_CALL_BUDGET 400000000ull /* instructions one call() may run */
#define CC_FX_BUDGET   20000000ull  /* ...and one audio block */

static int cc_resolve(const char *name, uint32_t *addr)
{
    for (int i = 0; i < CC_N_HELPERS; i++) {
        if (strcmp(name, cc_helpers[i].name) == 0) {
#if CC_NATIVE
            *addr = (uint32_t)(uintptr_t)cc_helpers[i].fn;
#else
            *addr = CC_MAGIC_HOST + 4u * (uint32_t)i;
#endif
            return 1;
        }
    }
    return 0;
}

#if !CC_NATIVE

typedef struct {
    uint32_t base, len;
    uint8_t *host;
    bool rw;
} cc_region;

typedef struct {
    cc_region r[8];           /* [0] stack, [1] image, then argument buffers */
    int n;
    const char *fault;        /* NULL, or why the run stopped */
    uint32_t fault_addr, fault_pc;
} cc_vm;

static inline uint8_t *cc_mem(cc_vm *vm, uint32_t a, uint32_t n, bool w)
{
    for (int i = 0; i < vm->n; i++) {
        uint32_t off = a - vm->r[i].base;
        if (off < vm->r[i].len && vm->r[i].len - off >= n) {
            if (w && !vm->r[i].rw)
                break;
            return vm->r[i].host + off;
        }
    }
    vm->fault = w ? "bad memory write" : "bad memory read";
    vm->fault_addr = a;
    return NULL;
}

/* Run from pc until the outermost function returns. RV32IM plus c.lwsp and
 * c.swsp -- what rcc700t emits, nothing more. */
static int32_t cc_run(cc_vm *vm, uint32_t pc, const int32_t *args, int nargs,
                      uint64_t budget)
{
    uint32_t x[32];
    memset(x, 0, sizeof(x));
    x[1] = CC_MAGIC_RET;
    x[2] = vm->r[0].base + vm->r[0].len - 16;
    for (int i = 0; i < nargs && i < 6; i++)
        x[10 + i] = (uint32_t)args[i];
    const cc_region *im = &vm->r[1];

    for (;;) {
        if (budget-- == 0) {
            vm->fault = "ran too long (a loop that never ends?)";
            vm->fault_pc = pc;
            return 0;
        }
        uint32_t po = pc - im->base;
        if (po >= im->len || im->len - po < 4) {
            vm->fault = "jumped outside the program";
            vm->fault_pc = pc;
            return 0;
        }
        const uint8_t *ip = im->host + po;
        uint32_t insn = (uint32_t)ip[0] | ((uint32_t)ip[1] << 8);
        uint8_t *m;

        if ((insn & 3) != 3) {                       /* compressed */
            uint32_t f3 = insn >> 13;
            if ((insn & 3) == 2 && f3 == 2) {        /* c.lwsp */
                uint32_t rd = (insn >> 7) & 31;
                uint32_t off = (((insn >> 4) & 7) << 2) | (((insn >> 12) & 1) << 5) |
                               (((insn >> 2) & 3) << 6);
                if ((m = cc_mem(vm, x[2] + off, 4, false)) == NULL) goto fault;
                uint32_t v; memcpy(&v, m, 4);
                if (rd) x[rd] = v;
            } else if ((insn & 3) == 2 && f3 == 6) { /* c.swsp */
                uint32_t rs2 = (insn >> 2) & 31;
                uint32_t off = (((insn >> 9) & 15) << 2) | (((insn >> 7) & 3) << 6);
                if ((m = cc_mem(vm, x[2] + off, 4, true)) == NULL) goto fault;
                memcpy(m, &x[rs2], 4);
            } else {
                vm->fault = "illegal instruction";
                goto fault;
            }
            pc += 2;
            continue;
        }

        insn |= ((uint32_t)ip[2] << 16) | ((uint32_t)ip[3] << 24);
        uint32_t op = insn & 0x7f, rd = (insn >> 7) & 31, f3 = (insn >> 12) & 7;
        uint32_t rs1 = (insn >> 15) & 31, rs2 = (insn >> 20) & 31, f7 = insn >> 25;
        int32_t imm_i = (int32_t)insn >> 20;
        uint32_t a = x[rs1], b = x[rs2], v = 0;
        uint32_t next_pc = pc + 4;

        switch (op) {
        case 0x37: v = insn & 0xfffff000u; break;                 /* lui */
        case 0x17: v = pc + (insn & 0xfffff000u); break;          /* auipc */
        case 0x6f: {                                              /* jal */
            int32_t off = (int32_t)((((insn >> 31) & 1) << 20) | (((insn >> 21) & 0x3ff) << 1) |
                                    (((insn >> 20) & 1) << 11) | (((insn >> 12) & 0xff) << 12));
            off = (off << 11) >> 11;
            v = pc + 4; next_pc = pc + (uint32_t)off;
            break;
        }
        case 0x67: {                                              /* jalr */
            uint32_t t = (a + (uint32_t)imm_i) & ~1u;
            v = pc + 4;
            if (t == CC_MAGIC_RET)
                return (int32_t)x[10];
            if (t >= CC_MAGIC_HOST && t < CC_MAGIC_HOST + 4u * CC_N_HELPERS) {
                x[10] = (uint32_t)cc_helpers[(t - CC_MAGIC_HOST) / 4].fn(
                    (int32_t)x[10], (int32_t)x[11], (int32_t)x[12], (int32_t)x[13]);
                /* what a real call may leave in the registers it owns */
                for (int i = 5; i < 32; i++)
                    if (i < 8 || (i > 10 && i < 18) || i > 27)
                        x[i] = 0xdeadbeefu;
                next_pc = pc + 4;
            } else
                next_pc = t;
            break;
        }
        case 0x63: {                                              /* branch */
            int32_t off = (int32_t)((((insn >> 31) & 1) << 12) | (((insn >> 25) & 0x3f) << 5) |
                                    (((insn >> 8) & 15) << 1) | (((insn >> 7) & 1) << 11));
            off = (off << 19) >> 19;
            bool take;
            switch (f3) {
            case 0: take = a == b; break;
            case 1: take = a != b; break;
            case 4: take = (int32_t)a < (int32_t)b; break;
            case 5: take = (int32_t)a >= (int32_t)b; break;
            case 6: take = a < b; break;
            default: take = a >= b; break;
            }
            if (take)
                next_pc = pc + (uint32_t)off;
            pc = next_pc;
            continue;
        }
        case 0x03: {                                              /* load */
            uint32_t n = (f3 & 3) == 0 ? 1 : (f3 & 3) == 1 ? 2 : 4;
            if ((m = cc_mem(vm, a + (uint32_t)imm_i, n, false)) == NULL) goto fault;
            if (n == 1) v = f3 == 0 ? (uint32_t)(int32_t)(int8_t)m[0] : m[0];
            else if (n == 2) {
                uint16_t h; memcpy(&h, m, 2);
                v = f3 == 1 ? (uint32_t)(int32_t)(int16_t)h : h;
            } else memcpy(&v, m, 4);
            break;
        }
        case 0x23: {                                              /* store */
            int32_t off = (int32_t)((f7 << 5) | rd);
            off = (off << 20) >> 20;
            uint32_t n = f3 == 0 ? 1 : f3 == 1 ? 2 : 4;
            if ((m = cc_mem(vm, a + (uint32_t)off, n, true)) == NULL) goto fault;
            if (n == 1) m[0] = (uint8_t)b;
            else if (n == 2) { uint16_t h = (uint16_t)b; memcpy(m, &h, 2); }
            else memcpy(m, &b, 4);
            pc = next_pc;
            continue;
        }
        case 0x13: {                                              /* op-imm */
            uint32_t i = (uint32_t)imm_i;
            switch (f3) {
            case 0: v = a + i; break;
            case 1: v = a << (i & 31); break;
            case 2: v = (int32_t)a < imm_i; break;
            case 3: v = a < i; break;
            case 4: v = a ^ i; break;
            case 5: v = (insn >> 30) & 1 ? (uint32_t)((int32_t)a >> (i & 31)) : a >> (i & 31); break;
            case 6: v = a | i; break;
            default: v = a & i; break;
            }
            break;
        }
        case 0x33:                                                /* op */
            if (f7 == 1) {                                        /* M */
                switch (f3) {
                case 0: v = a * b; break;
                case 1: v = (uint32_t)(((int64_t)(int32_t)a * (int64_t)(int32_t)b) >> 32); break;
                case 2: v = (uint32_t)(((int64_t)(int32_t)a * (int64_t)(uint64_t)b) >> 32); break;
                case 3: v = (uint32_t)(((uint64_t)a * (uint64_t)b) >> 32); break;
                case 4: v = b == 0 ? 0xffffffffu
                            : (a == 0x80000000u && b == 0xffffffffu) ? a
                            : (uint32_t)((int32_t)a / (int32_t)b); break;
                case 5: v = b == 0 ? 0xffffffffu : a / b; break;
                case 6: v = b == 0 ? a
                            : (a == 0x80000000u && b == 0xffffffffu) ? 0
                            : (uint32_t)((int32_t)a % (int32_t)b); break;
                default: v = b == 0 ? a : a % b; break;
                }
            } else {
                switch (f3) {
                case 0: v = f7 ? a - b : a + b; break;
                case 1: v = a << (b & 31); break;
                case 2: v = (int32_t)a < (int32_t)b; break;
                case 3: v = a < b; break;
                case 4: v = a ^ b; break;
                case 5: v = f7 ? (uint32_t)((int32_t)a >> (b & 31)) : a >> (b & 31); break;
                case 6: v = a | b; break;
                default: v = a & b; break;
                }
            }
            break;
        default:
            vm->fault = "illegal instruction";
            goto fault;
        }
        if (rd)
            x[rd] = v;
        pc = next_pc;
        continue;
fault:
        vm->fault_pc = pc;
        return 0;
    }
}

#endif /* !CC_NATIVE */

/* ---- a compiled program ----------------------------------------------- */

typedef struct {
    mp_obj_base_t base;
    uint8_t *image;           /* malloc'd, NOT in the GC heap: the audio
                               * thread may be running it */
    uint32_t size, code_bytes, bss_bytes;
    uint8_t *stack;           /* the interpreter's, per program */
    mp_obj_t names;           /* tuple of str */
    uint32_t *offs;           /* each name's entry, from the image's start */
    int n;
} cc_prog_t;

static const mp_obj_type_t cc_prog_type;

static uint8_t *cc_image_alloc(size_t n)
{
#if CC_NATIVE
    /* exec_mem.h: fast internal RAM if there is any, else PSRAM. Never
     * the low-power RAM a bare MALLOC_CAP_EXEC falls through to, where
     * code runs 40 times slower. */
    int where = 0;
    return exec_mem_alloc(&n, 0, &where);
#else
    return malloc(n);
#endif
}
static void cc_image_free(uint8_t *p)
{
#if CC_NATIVE
    heap_caps_free(p);
#else
    free(p);
#endif
}

/* ---- the effect slot: one program on AMY's audio thread ---------------- *
 *
 * The hook holds C statics only -- never the Python object -- because a soft
 * reset wipes the heap while AMY, in C, carries on rendering. `busy` is set
 * BEFORE `on` is read and `on` is cleared BEFORE `busy` is waited on, so
 * whoever frees the image has either stopped the hook entering or sees it
 * inside. */
static struct {
    volatile int on, busy;
    uint8_t *image;
    uint32_t size, entry;
    uint16_t bus;
    volatile uint32_t calls;
    const char *volatile fault;
    void (*prev)(uint16_t, SAMPLE *, uint16_t);
    int hooked;
} FX;

#if !CC_NATIVE
/* the interpreter's stack for audio-thread calls. One, because off the P4
 * AMY renders on one thread and the effect and the oscillators take turns. */
static uint8_t cc_audio_stack[16384];
#endif

static void cc_bus_hook(uint16_t bus, SAMPLE *buf, uint16_t len)
{
    if (FX.prev)
        FX.prev(bus, buf, len);
    __atomic_store_n(&FX.busy, 1, __ATOMIC_SEQ_CST);
    if (__atomic_load_n(&FX.on, __ATOMIC_SEQ_CST) && bus == FX.bus) {
#if CC_NATIVE
        ((int32_t (*)(SAMPLE *, int32_t, int32_t))(uintptr_t)(FX.image + FX.entry))(
            buf, len, AMY_NCHANS);
#else
        cc_vm vm;
        memset(&vm, 0, sizeof(vm));
        vm.r[0] = (cc_region){CC_STACK_BASE, sizeof(cc_audio_stack), cc_audio_stack, true};
        vm.r[1] = (cc_region){CC_IMAGE_BASE, FX.size, FX.image, true};
        vm.r[2] = (cc_region){CC_ARG_BASE, (uint32_t)len * AMY_NCHANS * sizeof(SAMPLE),
                              (uint8_t *)buf, true};
        vm.n = 3;
        int32_t a[3] = {(int32_t)CC_ARG_BASE, len, AMY_NCHANS};
        cc_run(&vm, CC_IMAGE_BASE + FX.entry, a, 3, CC_FX_BUDGET);
        if (vm.fault) {             /* stop: a fault every block is a noise */
            FX.fault = vm.fault;
            __atomic_store_n(&FX.on, 0, __ATOMIC_SEQ_CST);
        }
#endif
        FX.calls++;
    }
    __atomic_store_n(&FX.busy, 0, __ATOMIC_SEQ_CST);
}

static void cc_fx_stop(void)
{
    __atomic_store_n(&FX.on, 0, __ATOMIC_SEQ_CST);
    for (int i = 0; i < 500 && __atomic_load_n(&FX.busy, __ATOMIC_SEQ_CST); i++)
        mp_hal_delay_us(100);
    FX.image = NULL;
}

/* ---- oscillator slots: a program as an AMY oscillator ------------------ *
 *
 * AMY has a wave type for exactly this, CUSTOM, with a render callback that
 * runs INSIDE render_osc_wave -- before the osc's distortion and filter, and
 * in step with chained oscillators -- so a C oscillator is a first-class
 * AMY osc: it takes a patch, voices, an envelope, a filter, pan and a bus
 * like any other. (The external render hook runs AFTER all of that, and is
 * what the CV driver and the NES hold.) Which program an osc plays is its
 * `preset`: preset=n is slot n, so a patch can name one.
 *
 * WHAT THE C SEES is one block of ints, `p`, built here from AMY's own
 * state for that osc on every block. The indices are named by an enum that
 * compile() puts in front of every program, generated from the SAME list as
 * the C enum below, so the two cannot drift.
 *
 * The phase is 32 bits to the cycle: it wraps for free in an int, and it
 * keeps pitch exact where a 16-bit phase is 2.5% out at 27 Hz. AMY's own
 * phase is not used -- this one is kept here per osc, reset at note-on.
 */
#define CC_PARAMS(X) \
    X(P_OSC)         /* AMY's number for this oscillator */ \
    X(P_NOTE_ON)     /* 1 on the first block of a note */ \
    X(P_RELEASED)    /* 1 once the note-off has arrived */ \
    X(P_T)           /* samples since the note-on */ \
    X(P_SR)          /* sample rate */ \
    X(P_STEP)        /* phase per sample; a cycle is 2^32 */ \
    X(P_PHASE)       /* phase at the start of this block; kept for you */ \
    X(P_FREQ)        /* Hz << 16, bend and portamento included */ \
    X(P_NOTE)        /* MIDI note << 8, or -1 */ \
    X(P_VEL)         /* velocity, 1.0 == 32768 */ \
    X(P_AMP0)        /* envelope level as the block starts, 1.0 == 1 << 23 */ \
    X(P_AMP)         /* ...and as it ends */ \
    X(P_AMP_INC)     /* per-sample step between the two */ \
    X(P_DUTY)        /* 1.0 == 32768 */ \
    X(P_PAN)         /* 0..32768, centre 16384 */ \
    X(P_FEEDBACK)    /* 1.0 == 32768 */ \
    X(P_FILTER_FREQ) /* Hz */ \
    X(P_RESONANCE)   /* << 8 */ \
    X(P_PRESET)      /* the slot number that chose this program */ \
    X(P_BUS)

#define CC_X_ENUM(name) name,
enum { CC_PARAMS(CC_X_ENUM) CC_N_PARAMS };
#define CC_P_STATE 24       /* p[P_STATE .. P_STATE+7]: yours, kept per note */
#define CC_N_STATE 8
#define CC_P_LEN   (CC_P_STATE + CC_N_STATE)
_Static_assert(CC_N_PARAMS <= CC_P_STATE, "parameter block overlaps the state");

#define CC_X_NAME(name) #name ","
static const char cc_prelude[] =
    "enum{" CC_PARAMS(CC_X_NAME) "P_STATE=24};";

#define CC_OSC_SLOTS 4
static struct {
    volatile int on;
    uint8_t *image;
    uint32_t size, entry;
    volatile uint32_t calls;
    const char *volatile fault;
} OSC[CC_OSC_SLOTS];
static volatile int cc_osc_inflight;   /* a COUNT: the P4 renders on two cores */

typedef struct {
    uint32_t phase;
    uint32_t t;               /* samples since the note-on */
    uint8_t fresh;
    int32_t st[CC_N_STATE];
} cc_osc_state;
static cc_osc_state *cc_osc_st;        /* one per AMY osc, made at first use */
static uint32_t cc_osc_n;
static struct custom_oscillator cc_custom;
extern struct custom_oscillator *custom_osc;   /* amy/src/custom.c */

static void cc_co_nop(void) {}
static void cc_co_note_on(uint16_t osc, float freq)
{
    (void)freq;
    if (cc_osc_st == NULL || osc >= cc_osc_n)
        return;
    cc_osc_state *st = &cc_osc_st[osc];
    float tp = synth[osc]->trigger_phase;
    st->phase = (tp > 0.0f && tp < 1.0f) ? (uint32_t)(tp * 4294967296.0f) : 0;
    st->t = 0;
    st->fresh = 1;
    memset(st->st, 0, sizeof(st->st));
}
/* AMY leaves a CUSTOM osc's note-off to the oscillator (amy.c's note-off
 * switch: KS, ALGO, PCM and CUSTOM each handle their own). This one wants
 * exactly what an ordinary wave gets -- the envelope goes into its release
 * and the osc is stopped once its block is quiet -- so it does what that
 * switch's default case does. Without it a note never ends. */
static void cc_co_note_off(uint16_t osc)
{
    AMY_UNSET(synth[osc]->note_on_clock);
    if (AMY_IS_UNSET(synth[osc]->note_off_clock))
        synth[osc]->note_off_clock = amy_global.total_samples;
}
static void cc_co_osc(uint16_t osc) { (void)osc; }
static SAMPLE cc_co_mod(uint16_t osc) { (void)osc; return 0; }

static inline int32_t cc_q(float v, float one, float lo, float hi)
{
    if (!(v >= lo))
        v = lo;
    if (v > hi)
        v = hi;
    return (int32_t)(v * one);
}

/* bus_tap.c's presets: another bus, played as an oscillator */
extern bool tulip_tap_render(SAMPLE *buf, uint16_t osc, SAMPLE *max);

static SAMPLE cc_co_render(SAMPLE *buf, uint16_t osc)
{
    SAMPLE tap_max;
    if (tulip_tap_render(buf, osc, &tap_max))
        return tap_max;
    struct synthinfo *sy = synth[osc];
    struct mod_synthinfo *ms = msynth[osc];
    int slot = (sy->preset >= 0 && sy->preset < CC_OSC_SLOTS) ? sy->preset : 0;
    SAMPLE max = 0;

    __atomic_add_fetch(&cc_osc_inflight, 1, __ATOMIC_SEQ_CST);
    if (__atomic_load_n(&OSC[slot].on, __ATOMIC_SEQ_CST) && cc_osc_st != NULL &&
            osc < cc_osc_n && !(ms->amp == 0 && ms->last_amp == 0)) {
        cc_osc_state *st = &cc_osc_st[osc];
        float freq = freq_of_logfreq(ms->logfreq);
        uint32_t step = (uint32_t)(int64_t)((double)freq * (4294967296.0 / AMY_SAMPLE_RATE));
        int32_t p[CC_P_LEN];
        memset(p, 0, sizeof(p));
        p[P_OSC] = osc;
        p[P_NOTE_ON] = st->fresh;
        p[P_RELEASED] = AMY_IS_SET(sy->note_off_clock) ? 1 : 0;
        p[P_T] = (int32_t)st->t;
        p[P_SR] = AMY_SAMPLE_RATE;
        p[P_STEP] = (int32_t)step;
        p[P_PHASE] = (int32_t)st->phase;
        p[P_FREQ] = cc_q(freq, 65536.0f, 0.0f, 32767.0f);
        p[P_NOTE] = (sy->midi_note >= 0.0f && sy->midi_note < 128.0f)
                    ? (int32_t)(sy->midi_note * 256.0f) : -1;
        p[P_VEL] = cc_q(sy->velocity, 32768.0f, 0.0f, 16.0f);
        p[P_AMP0] = cc_q(ms->last_amp, 8388608.0f, 0.0f, 64.0f);
        p[P_AMP] = cc_q(ms->amp, 8388608.0f, 0.0f, 64.0f);
        p[P_AMP_INC] = (p[P_AMP] - p[P_AMP0]) / AMY_BLOCK_SIZE;
        p[P_DUTY] = cc_q(ms->duty, 32768.0f, 0.0f, 1.0f);
        p[P_PAN] = cc_q(ms->pan, 32768.0f, 0.0f, 1.0f);
        p[P_FEEDBACK] = cc_q(ms->feedback, 32768.0f, 0.0f, 16.0f);
        p[P_FILTER_FREQ] = cc_q(freq_of_logfreq(ms->filter_logfreq), 1.0f, 0.0f, 30000.0f);
        p[P_RESONANCE] = cc_q(ms->resonance, 256.0f, 0.0f, 64.0f);
        p[P_PRESET] = slot;
        p[P_BUS] = sy->bus;
        memcpy(&p[CC_P_STATE], st->st, sizeof(st->st));
#if CC_NATIVE
        ((int32_t (*)(SAMPLE *, int32_t, int32_t *))(uintptr_t)(OSC[slot].image + OSC[slot].entry))(
            buf, AMY_BLOCK_SIZE, p);
#else
        cc_vm vm;
        memset(&vm, 0, sizeof(vm));
        vm.r[0] = (cc_region){CC_STACK_BASE, sizeof(cc_audio_stack), cc_audio_stack, true};
        vm.r[1] = (cc_region){CC_IMAGE_BASE, OSC[slot].size, OSC[slot].image, true};
        vm.r[2] = (cc_region){CC_ARG_BASE, AMY_BLOCK_SIZE * sizeof(SAMPLE), (uint8_t *)buf, true};
        vm.r[3] = (cc_region){CC_ARG_BASE * 2, sizeof(p), (uint8_t *)p, true};
        vm.n = 4;
        int32_t a[3] = {(int32_t)CC_ARG_BASE, AMY_BLOCK_SIZE, (int32_t)(CC_ARG_BASE * 2)};
        cc_run(&vm, CC_IMAGE_BASE + OSC[slot].entry, a, 3, CC_FX_BUDGET);
        if (vm.fault) {
            OSC[slot].fault = vm.fault;
            __atomic_store_n(&OSC[slot].on, 0, __ATOMIC_SEQ_CST);
            memset(buf, 0, AMY_BLOCK_SIZE * sizeof(SAMPLE));
        }
#endif
        memcpy(st->st, &p[CC_P_STATE], sizeof(st->st));
        st->phase += step * (uint32_t)AMY_BLOCK_SIZE;
        st->t += AMY_BLOCK_SIZE;
        st->fresh = 0;
        /* AMY ends a released note when its block goes quiet, so it wants
         * the loudest sample -- which is why a program must scale by amp */
        for (int i = 0; i < AMY_BLOCK_SIZE; i++) {
            SAMPLE v = buf[i] < 0 ? -buf[i] : buf[i];
            if (v > max)
                max = v;
        }
        OSC[slot].calls++;
    }
    ms->last_amp = ms->amp;
    __atomic_sub_fetch(&cc_osc_inflight, 1, __ATOMIC_SEQ_CST);
    return max;
}

static void cc_osc_stop(int slot)
{
    __atomic_store_n(&OSC[slot].on, 0, __ATOMIC_SEQ_CST);
    for (int i = 0; i < 500 && __atomic_load_n(&cc_osc_inflight, __ATOMIC_SEQ_CST); i++)
        mp_hal_delay_us(100);
    OSC[slot].image = NULL;
}

/* ---- Program ----------------------------------------------------------- */

static void cc_prog_release(cc_prog_t *p)
{
    if (p->image == NULL)
        return;
    if (FX.image == p->image)
        cc_fx_stop();
    for (int i = 0; i < CC_OSC_SLOTS; i++)
        if (OSC[i].image == p->image)
            cc_osc_stop(i);
    cc_image_free(p->image);
    free(p->stack);
    p->image = NULL;
    p->stack = NULL;
}

static mp_obj_t cc_prog_close(mp_obj_t self_in)
{
    cc_prog_release(MP_OBJ_TO_PTR(self_in));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(cc_prog_close_obj, cc_prog_close);

static cc_prog_t *cc_prog_live(mp_obj_t o)
{
    if (!mp_obj_is_type(o, &cc_prog_type))
        mp_raise_TypeError(MP_ERROR_TEXT("not a compiled program"));
    cc_prog_t *p = MP_OBJ_TO_PTR(o);
    if (p->image == NULL)
        mp_raise_ValueError(MP_ERROR_TEXT("program was closed"));
    return p;
}

static uint32_t cc_prog_entry(cc_prog_t *p, mp_obj_t name)
{
    size_t n;
    mp_obj_t *items;
    mp_obj_get_array(p->names, &n, &items);
    for (size_t i = 0; i < n; i++)
        if (mp_obj_equal(items[i], name))
            return p->offs[i];
    mp_raise_msg_varg(&mp_type_KeyError, MP_ERROR_TEXT("no function %s in this program"),
                      mp_obj_str_get_str(name));
}

/* call(name, *args): each argument an int or a buffer (the function gets a
 * pointer to its first byte). Up to six. Returns the function's int. */
static mp_obj_t cc_prog_call(size_t n_args, const mp_obj_t *args)
{
    cc_prog_t *p = cc_prog_live(args[0]);
    uint32_t entry = cc_prog_entry(p, args[1]);
    int n = (int)n_args - 2;
    if (n > 6)
        mp_raise_ValueError(MP_ERROR_TEXT("at most 6 arguments"));

#if CC_NATIVE
    int32_t a[6] = {0, 0, 0, 0, 0, 0};
    for (int i = 0; i < n; i++) {
        mp_obj_t o = args[2 + i];
        if (mp_obj_is_int(o))
            a[i] = (int32_t)mp_obj_get_int_truncated(o);
        else {
            mp_buffer_info_t bi;
            if (!mp_get_buffer(o, &bi, MP_BUFFER_RW))
                mp_get_buffer_raise(o, &bi, MP_BUFFER_READ);
            a[i] = (int32_t)(uintptr_t)bi.buf;
        }
    }
    int32_t r = ((int32_t (*)(int32_t, int32_t, int32_t, int32_t, int32_t, int32_t))
                 (uintptr_t)(p->image + entry))(a[0], a[1], a[2], a[3], a[4], a[5]);
    return mp_obj_new_int(r);
#else
    cc_vm vm;
    memset(&vm, 0, sizeof(vm));
    vm.r[0] = (cc_region){CC_STACK_BASE, CC_STACK_SIZE, p->stack, true};
    vm.r[1] = (cc_region){CC_IMAGE_BASE, p->size, p->image, true};
    vm.n = 2;
    int32_t a[6] = {0, 0, 0, 0, 0, 0};
    for (int i = 0; i < n; i++) {
        mp_obj_t o = args[2 + i];
        if (mp_obj_is_int(o))
            a[i] = (int32_t)mp_obj_get_int_truncated(o);
        else {
            mp_buffer_info_t bi;
            bool rw = mp_get_buffer(o, &bi, MP_BUFFER_RW);
            if (!rw)
                mp_get_buffer_raise(o, &bi, MP_BUFFER_READ);
            if (bi.len >= CC_ARG_BASE)
                mp_raise_ValueError(MP_ERROR_TEXT("buffer too big"));
            uint32_t base = CC_ARG_BASE * (uint32_t)(i + 1);
            vm.r[vm.n++] = (cc_region){base, (uint32_t)bi.len, bi.buf, rw};
            a[i] = (int32_t)base;
        }
    }
    int32_t r = cc_run(&vm, CC_IMAGE_BASE + entry, a, n, CC_CALL_BUDGET);
    if (vm.fault) {
        if (vm.fault_addr)
            mp_raise_msg_varg(&mp_type_RuntimeError, MP_ERROR_TEXT("%s at 0x%08x"),
                              vm.fault, (unsigned)vm.fault_addr);
        mp_raise_msg_varg(&mp_type_RuntimeError, MP_ERROR_TEXT("%s"), vm.fault);
    }
    return mp_obj_new_int(r);
#endif
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(cc_prog_call_obj, 2, 8, cc_prog_call);

static mp_obj_t cc_prog_symbols(mp_obj_t self_in)
{
    return ((cc_prog_t *)MP_OBJ_TO_PTR(self_in))->names;
}
static MP_DEFINE_CONST_FUN_OBJ_1(cc_prog_symbols_obj, cc_prog_symbols);

/* size() -> (code bytes, bss bytes, whole image) */
static mp_obj_t cc_prog_size(mp_obj_t self_in)
{
    cc_prog_t *p = MP_OBJ_TO_PTR(self_in);
    mp_obj_t t[3] = {
        mp_obj_new_int_from_uint(p->code_bytes),
        mp_obj_new_int_from_uint(p->bss_bytes),
        mp_obj_new_int_from_uint(p->size),
    };
    return mp_obj_new_tuple(3, t);
}
static MP_DEFINE_CONST_FUN_OBJ_1(cc_prog_size_obj, cc_prog_size);

static const mp_rom_map_elem_t cc_prog_locals_table[] = {
    {MP_ROM_QSTR(MP_QSTR_call),    MP_ROM_PTR(&cc_prog_call_obj)},
    {MP_ROM_QSTR(MP_QSTR_symbols), MP_ROM_PTR(&cc_prog_symbols_obj)},
    {MP_ROM_QSTR(MP_QSTR_size),    MP_ROM_PTR(&cc_prog_size_obj)},
    {MP_ROM_QSTR(MP_QSTR_close),   MP_ROM_PTR(&cc_prog_close_obj)},
    {MP_ROM_QSTR(MP_QSTR___del__), MP_ROM_PTR(&cc_prog_close_obj)},
};
static MP_DEFINE_CONST_DICT(cc_prog_locals, cc_prog_locals_table);

static MP_DEFINE_CONST_OBJ_TYPE(
    cc_prog_type, MP_QSTR_Program, MP_TYPE_FLAG_NONE,
    locals_dict, &cc_prog_locals);

/* ---- the module -------------------------------------------------------- */

/* compile(source) -> Program. ValueError carries the line and the reason. */
static mp_obj_t c_cc_compile(mp_obj_t src_in)
{
    const char *source = mp_obj_str_get_str(src_in);
    char err[160];

    if (cc_sintab == NULL) {
        cc_sintab = tulip_ext_calloc(CC_SIN_N * sizeof *cc_sintab);
        if (cc_sintab == NULL)
            mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("no room for the sine table"));
        for (int i = 0; i < CC_SIN_N; i++)
            cc_sintab[i] = (int16_t)lrintf(32767.0f * sinf((float)i * (6.2831853f / CC_SIN_N)));
    }
    /* every program starts with the oscillator parameter names. No newline
     * in it, so the user's line 1 is still line 1. */
    size_t slen = strlen(source);
    char *full = malloc(sizeof(cc_prelude) + slen);
    if (full == NULL)
        mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("no memory to compile"));
    memcpy(full, cc_prelude, sizeof(cc_prelude) - 1);
    memcpy(full + sizeof(cc_prelude) - 1, source, slen + 1);
#if CC_NATIVE
    /* MicroPython's own limit for this task's stack, and 2 KB for a message */
    stack_low = (char *)MP_STATE_THREAD(stack_top) - MP_STATE_THREAD(stack_limit) + 2048;
#endif
    int bad = rcc_compile(full, err, sizeof(err));
    free(full);
    if (bad != 0)
        mp_raise_msg_varg(&mp_type_ValueError, MP_ERROR_TEXT("%s"), err);

    /* the object that will own the image is made FIRST, so that nothing
     * that can raise sits between allocating the image and having a
     * finaliser to free it. (A raise here leaves the compiler's tables
     * allocated; the next compile frees them.) */
    cc_prog_t *p = mp_obj_malloc_with_finaliser(cc_prog_t, &cc_prog_type);
    p->image = NULL;
    p->stack = NULL;
    p->names = mp_const_empty_tuple;
    p->offs = NULL;
    p->n = 0;

    size_t size = (size_t)rcc_image_size();
    uint8_t *image = cc_image_alloc(size ? size : 4);
    uint8_t *stack = NULL;
#if !CC_NATIVE
    stack = malloc(CC_STACK_SIZE);
    if (stack == NULL && image != NULL) {
        cc_image_free(image);
        image = NULL;
    }
#endif
    if (image == NULL) {
        rcc_free();
        mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("no memory for the program"));
    }
#if CC_NATIVE
    uint32_t base = (uint32_t)(uintptr_t)image;
#else
    uint32_t base = CC_IMAGE_BASE;
#endif
    if (rcc_link(image, base, cc_resolve, err, sizeof(err)) != 0) {
        rcc_free();
        cc_image_free(image);
        free(stack);
        mp_raise_msg_varg(&mp_type_ValueError, MP_ERROR_TEXT("%s"), err);
    }
#if CC_NATIVE
    /* the image is complete: tell the cache before anything jumps in */
    exec_mem_ready(image, ((size ? size : 4) + 63u) & ~(size_t)63u);
#endif
    p->image = image;
    p->stack = stack;
    p->size = (uint32_t)size;
    p->code_bytes = (uint32_t)code_size;
    p->bss_bytes = (uint32_t)bss_size;

    int n = 0;
    for (int i = 0; i < n_funcs; i++)
        if (rcc_func_offset(i) >= 0)
            n++;
    nlr_buf_t nlr;
    if (nlr_push(&nlr) == 0) {
        mp_obj_t *names = m_new(mp_obj_t, n ? n : 1);
        p->offs = m_new(uint32_t, n ? n : 1);
        int k = 0;
        for (int i = 0; i < n_funcs; i++) {
            if (rcc_func_offset(i) < 0)
                continue;
            names[k] = mp_obj_new_str(rcc_func_name(i), strlen(rcc_func_name(i)));
            p->offs[k++] = (uint32_t)rcc_func_offset(i);
        }
        p->names = mp_obj_new_tuple(n, names);
        p->n = n;
        nlr_pop();
    } else {
        rcc_free();
        nlr_jump(nlr.ret_val);
    }
    rcc_free();
    return MP_OBJ_FROM_PTR(p);
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_cc_compile_obj, c_cc_compile);

/* native() -> True where the program runs as machine code (the P4), False
 * where the interpreter runs it. */
/* AMY takes ONE custom oscillator, once (amy_set_custom asserts on a
 * second), so it is registered at first use and never taken back. This one
 * is C programs and bus_tap.c's both, told apart by the preset. */
bool tulip_custom_install(void);
bool tulip_custom_install(void)
{
    if (custom_osc == NULL) {
        cc_custom.init = cc_co_nop;
        cc_custom.deinit = cc_co_nop;
        cc_custom.note_on = cc_co_note_on;
        cc_custom.note_off = cc_co_note_off;
        cc_custom.mod_trigger = cc_co_osc;
        cc_custom.render = cc_co_render;
        cc_custom.compute_mod = cc_co_mod;
        amy_set_custom(&cc_custom);
    }
    return custom_osc == &cc_custom;
}

static mp_obj_t c_cc_native(void)
{
    return mp_obj_new_bool(CC_NATIVE);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_cc_native_obj, c_cc_native);

static mp_obj_t c_cc_helpers(void)
{
    mp_obj_t t[CC_N_HELPERS];
    for (int i = 0; i < CC_N_HELPERS; i++)
        t[i] = mp_obj_new_str(cc_helpers[i].name, strlen(cc_helpers[i].name));
    return mp_obj_new_tuple(CC_N_HELPERS, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_cc_helpers_obj, c_cc_helpers);

/* effect(program, name, bus=0): run `int name(int *buf, int frames, int
 * chans)` at the end of that AMY bus's effects chain, every block, on the
 * audio thread. buf is chans blocks of `frames` samples one after another,
 * each sample S8.23 (1.0 == 1 << 23). effect(None) takes it off. One slot. */
static mp_obj_t c_cc_effect(size_t n_args, const mp_obj_t *args)
{
    cc_fx_stop();
    if (args[0] == mp_const_none)
        return mp_const_none;
    if (n_args < 2)
        mp_raise_TypeError(MP_ERROR_TEXT("effect(program, name, bus=0)"));
    cc_prog_t *p = cc_prog_live(args[0]);
    uint32_t entry = cc_prog_entry(p, args[1]);
    FX.bus = (uint16_t)(n_args > 2 ? mp_obj_get_int(args[2]) : 0);
    FX.size = p->size;
    FX.entry = entry;
    FX.calls = 0;
    FX.fault = NULL;
    FX.image = p->image;
    /* claimed on use and chained, like every other holder of an AMY hook:
     * amy_start() and a default config both overwrite the slot */
    /* ...and claimed ONCE: exec_audio.h chains onto the same slot, and
     * taking it again from on top of us would make the chain a circle.
     * Only an empty slot means it was really taken away. */
    if (!FX.hooked || amy_global.config.amy_external_bus_postprocess_hook == NULL) {
        FX.hooked = 1;
        FX.prev = amy_global.config.amy_external_bus_postprocess_hook;
        amy_global.config.amy_external_bus_postprocess_hook = cc_bus_hook;
    }
    __atomic_store_n(&FX.on, 1, __ATOMIC_SEQ_CST);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_cc_effect_obj, 1, 3, c_cc_effect);

/* effect_stats() -> (running, blocks processed, fault or None) */
static mp_obj_t c_cc_effect_stats(void)
{
    const char *f = FX.fault;
    mp_obj_t t[3] = {
        mp_obj_new_bool(FX.on),
        mp_obj_new_int_from_uint(FX.calls),
        f ? mp_obj_new_str(f, strlen(f)) : mp_const_none,
    };
    return mp_obj_new_tuple(3, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_cc_effect_stats_obj, c_cc_effect_stats);

/* osc(program, name, slot=0): make `int name(int *buf, int frames, int *p)`
 * the sound of every AMY oscillator whose wave is CUSTOM and whose preset is
 * `slot`. buf is one mono block to FILL, S8.23; p is the parameter block
 * (see CC_PARAMS). osc(None, None, slot) takes it off. */
static mp_obj_t c_cc_osc(size_t n_args, const mp_obj_t *args)
{
    int slot = n_args > 2 ? mp_obj_get_int(args[2]) : 0;
    if (slot < 0 || slot >= CC_OSC_SLOTS)
        mp_raise_ValueError(MP_ERROR_TEXT("slot out of range"));
    cc_osc_stop(slot);
    if (args[0] == mp_const_none)
        return mp_const_none;
    if (n_args < 2)
        mp_raise_TypeError(MP_ERROR_TEXT("osc(program, name, slot=0)"));
    cc_prog_t *p = cc_prog_live(args[0]);
    uint32_t entry = cc_prog_entry(p, args[1]);

    if (cc_osc_st == NULL) {
        uint32_t n = amy_global.config.max_oscs;
        cc_osc_state *st = calloc(n ? n : 1, sizeof(cc_osc_state));
        if (st == NULL)
            mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("no memory for oscillator state"));
        cc_osc_n = n;
        cc_osc_st = st;
    }
    if (!tulip_custom_install())
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("AMY's custom oscillator is taken"));

    OSC[slot].size = p->size;
    OSC[slot].entry = entry;
    OSC[slot].calls = 0;
    OSC[slot].fault = NULL;
    OSC[slot].image = p->image;
    __atomic_store_n(&OSC[slot].on, 1, __ATOMIC_SEQ_CST);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_cc_osc_obj, 1, 3, c_cc_osc);

/* osc_stats(slot=0) -> (running, blocks rendered, fault or None) */
static mp_obj_t c_cc_osc_stats(size_t n_args, const mp_obj_t *args)
{
    int slot = n_args > 0 ? mp_obj_get_int(args[0]) : 0;
    if (slot < 0 || slot >= CC_OSC_SLOTS)
        mp_raise_ValueError(MP_ERROR_TEXT("slot out of range"));
    const char *f = OSC[slot].fault;
    mp_obj_t t[3] = {
        mp_obj_new_bool(OSC[slot].on),
        mp_obj_new_int_from_uint(OSC[slot].calls),
        f ? mp_obj_new_str(f, strlen(f)) : mp_const_none,
    };
    return mp_obj_new_tuple(3, t);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_cc_osc_stats_obj, 0, 1, c_cc_osc_stats);

/* params() -> the names of p[]'s indices, in order */
static mp_obj_t c_cc_params(void)
{
#define CC_X_STR(name) mp_obj_new_str(#name, sizeof(#name) - 1),
    mp_obj_t t[] = { CC_PARAMS(CC_X_STR) };
    return mp_obj_new_tuple(MP_ARRAY_SIZE(t), t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_cc_params_obj, c_cc_params);

static const mp_rom_map_elem_t c_cc_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__),     MP_ROM_QSTR(MP_QSTR_c_cc)},
    {MP_ROM_QSTR(MP_QSTR_compile),      MP_ROM_PTR(&c_cc_compile_obj)},
    {MP_ROM_QSTR(MP_QSTR_native),       MP_ROM_PTR(&c_cc_native_obj)},
    {MP_ROM_QSTR(MP_QSTR_helpers),      MP_ROM_PTR(&c_cc_helpers_obj)},
    {MP_ROM_QSTR(MP_QSTR_effect),       MP_ROM_PTR(&c_cc_effect_obj)},
    {MP_ROM_QSTR(MP_QSTR_effect_stats), MP_ROM_PTR(&c_cc_effect_stats_obj)},
    {MP_ROM_QSTR(MP_QSTR_osc),          MP_ROM_PTR(&c_cc_osc_obj)},
    {MP_ROM_QSTR(MP_QSTR_osc_stats),    MP_ROM_PTR(&c_cc_osc_stats_obj)},
    {MP_ROM_QSTR(MP_QSTR_params),       MP_ROM_PTR(&c_cc_params_obj)},
    {MP_ROM_QSTR(MP_QSTR_SLOTS),        MP_ROM_INT(CC_OSC_SLOTS)},
};
static MP_DEFINE_CONST_DICT(c_cc_globals, c_cc_globals_table);

const mp_obj_module_t c_cc_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_cc_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_cc, c_cc_module);
