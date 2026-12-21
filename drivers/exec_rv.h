/* exec_rv.h -- a RISC-V interpreter, for running a .tx where the
 * processor is not a RISC-V (docs/exec_design.md).
 *
 * A .tx is RV32IMAFC code built by tools/mktx.py for the Tulip's own
 * processor. On the desktop and in a browser the same file runs here
 * instead: slower than the hardware, with nothing rebuilt. exec.c owns
 * the program's life and the BIOS; this file is only the machine --
 * registers, memory, one instruction at a time.
 *
 * WHAT IT COVERS: RV32I, M (multiply and divide), F (single floats), C
 * (the 16-bit forms, expanded to their 32-bit twins and run by the one
 * decoder), the A atomics as the single-threaded operations they are
 * here, and the float control register. No double floats, no privileged
 * instructions: an ecall or anything unknown ends the program with a
 * message naming the instruction and where it was.
 *
 * THE BIOS IS A RANGE OF ADDRESSES THAT ARE NOT MEMORY. The table the
 * program is handed holds one address per call, each in RV_TRAP's
 * range. A jump there stops rv_run() with RV_CALL and the call's number;
 * exec.c does the work with the arguments it finds in a0..a7 and the
 * program carries on at its return address. That is why the BIOS takes
 * integers and pointers only: there is one register file to read.
 *
 * MEMORY IS A HANDFUL OF REGIONS, each a range of the program's
 * addresses backed by a block of ours: its image, its stack, the screen,
 * the BIOS table, and one per alloc(). Every load and store is checked
 * against them, so a wild pointer ends the program rather than writing
 * through this process -- the safe mode the device does not have. The
 * region last used is tried first, which is nearly always right: a
 * pixel loop stores into the screen a few hundred thousand times
 * running.
 *
 * Little-endian hosts only, which is every one this builds for.
 */
#ifndef TULIP_EXEC_RV_H
#define TULIP_EXEC_RV_H

#include <stdint.h>
#include <string.h>
#include <math.h>

#define RV_BIOS    0x00010000u      /* the table the program is handed */
#define RV_TRAP    0x00020000u      /* one address per BIOS call */
#define RV_TRAP_N  64
#define RV_RETURN  0x00030000u      /* where tx_main returns to */
#define RV_IMAGE   0x00100000u
#define RV_HEAP    0x20000000u      /* alloc() i is at RV_HEAP + i * RV_SLOT */
#define RV_SLOT    0x01000000u
#define RV_STACK   0x7f000000u      /* the stack's TOP; it grows down */
#define RV_FB      0x80000000u

enum { RV_RG_IMAGE, RV_RG_STACK, RV_RG_FB, RV_RG_BIOS, RV_RG_HEAP0 };
#define RV_HEAPS   64
#define RV_REGIONS (RV_RG_HEAP0 + RV_HEAPS)

/* what rv_run() came back for */
enum { RV_BUDGET = 0, RV_CALL = 1, RV_DONE = 2, RV_FAULT = 3 };

typedef struct {
    uint32_t base, size;        /* size 0: not there */
    uint8_t *host;
    int writable;
} rv_region;

typedef struct {
    uint32_t x[32];
    uint32_t f[32];             /* single floats, as their bits */
    uint32_t pc;
    uint32_t fcsr;
    uint32_t reserved;          /* lr.w's address, for sc.w */
    rv_region rg[RV_REGIONS];
    int last_r, last_w;
    int call;                   /* RV_CALL: which BIOS call */
    const char *fault;          /* RV_FAULT: why */
    uint32_t fault_pc, fault_at;
    uint8_t scratch[8];         /* where a refused access lands */
} rv_vm;

static uint8_t *rv_mem_slow(rv_vm *vm, uint32_t a, uint32_t n, int w)
{
    for (int i = 0; i < RV_REGIONS; i++) {
        rv_region *r = &vm->rg[i];
        uint32_t off = a - r->base;
        if (off < r->size && n <= r->size - off) {
            if (w && !r->writable)
                break;
            if (w)
                vm->last_w = i;
            else
                vm->last_r = i;
            return r->host + off;
        }
    }
    if (vm->fault == NULL) {
        vm->fault = w ? "wrote outside its memory" : "read outside its memory";
        vm->fault_at = a;
    }
    return vm->scratch;
}

/* The host's address for `n` bytes of the program's memory at `a`. A
 * refused access sets vm->fault and returns a scratch buffer, so the
 * caller need not test: the run loop sees the fault before the next
 * instruction. */
static inline uint8_t *rv_mem(rv_vm *vm, uint32_t a, uint32_t n, int w)
{
    rv_region *r = &vm->rg[w ? vm->last_w : vm->last_r];
    uint32_t off = a - r->base;
    if (off < r->size && n <= r->size - off && (!w || r->writable))
        return r->host + off;
    return rv_mem_slow(vm, a, n, w);
}

static inline uint32_t rv_r32(rv_vm *vm, uint32_t a)
{
    uint32_t v;
    memcpy(&v, rv_mem(vm, a, 4, 0), 4);
    return v;
}
static inline void rv_w32(rv_vm *vm, uint32_t a, uint32_t v)
{
    memcpy(rv_mem(vm, a, 4, 1), &v, 4);
}

static inline float rv_f(uint32_t bits)
{
    float v;
    memcpy(&v, &bits, 4);
    return v;
}
static inline uint32_t rv_u(float v)
{
    uint32_t bits;
    memcpy(&bits, &v, 4);
    return bits;
}

/* ---- the 16-bit forms, as the 32-bit instruction each stands for ---- */
#define RV_I(imm, rs1, f3, rd, op) \
    ((((uint32_t)(imm) & 0xfff) << 20) | ((uint32_t)(rs1) << 15) | \
     ((uint32_t)(f3) << 12) | ((uint32_t)(rd) << 7) | (op))
#define RV_S(imm, rs2, rs1, f3, op) \
    (((((uint32_t)(imm) >> 5) & 0x7f) << 25) | ((uint32_t)(rs2) << 20) | \
     ((uint32_t)(rs1) << 15) | ((uint32_t)(f3) << 12) | \
     (((uint32_t)(imm) & 0x1f) << 7) | (op))
#define RV_R(f7, rs2, rs1, f3, rd, op) \
    (((uint32_t)(f7) << 25) | ((uint32_t)(rs2) << 20) | ((uint32_t)(rs1) << 15) | \
     ((uint32_t)(f3) << 12) | ((uint32_t)(rd) << 7) | (op))

static inline uint32_t rv_enc_b(uint32_t imm, uint32_t rs2, uint32_t rs1, uint32_t f3)
{
    return (((imm >> 12) & 1) << 31) | (((imm >> 5) & 0x3f) << 25) | (rs2 << 20) |
           (rs1 << 15) | (f3 << 12) | (((imm >> 1) & 0xf) << 8) |
           (((imm >> 11) & 1) << 7) | 0x63;
}
static inline uint32_t rv_enc_j(uint32_t imm, uint32_t rd)
{
    return (((imm >> 20) & 1) << 31) | (((imm >> 1) & 0x3ff) << 21) |
           (((imm >> 11) & 1) << 20) | (((imm >> 12) & 0xff) << 12) | (rd << 7) | 0x6f;
}

#define RV_BIT(c, n) (((c) >> (n)) & 1u)

/* 0 for a form that does not exist on this machine. */
static uint32_t rv_expand(uint32_t c)
{
    uint32_t f3 = (c >> 13) & 7;
    uint32_t rdp = 8 + ((c >> 2) & 7), rs1p = 8 + ((c >> 7) & 7);
    uint32_t rd = (c >> 7) & 31, rs2 = (c >> 2) & 31;
    uint32_t imm6 = (RV_BIT(c, 12) << 5) | ((c >> 2) & 31);
    uint32_t simm6 = RV_BIT(c, 12) ? (imm6 | 0xffffffc0u) : imm6;

    switch (c & 3) {
    case 0: {
        uint32_t uimm = (((c >> 10) & 7) << 3) | (RV_BIT(c, 6) << 2) | (RV_BIT(c, 5) << 6);
        switch (f3) {
        case 0: {                                   /* c.addi4spn */
            uint32_t imm = (((c >> 11) & 3) << 4) | (((c >> 7) & 15) << 6) |
                           (RV_BIT(c, 6) << 2) | (RV_BIT(c, 5) << 3);
            return imm ? RV_I(imm, 2, 0, rdp, 0x13) : 0;
        }
        case 2: return RV_I(uimm, rs1p, 2, rdp, 0x03);     /* c.lw */
        case 3: return RV_I(uimm, rs1p, 2, rdp, 0x07);     /* c.flw */
        case 6: return RV_S(uimm, rdp, rs1p, 2, 0x23);     /* c.sw */
        case 7: return RV_S(uimm, rdp, rs1p, 2, 0x27);     /* c.fsw */
        default: return 0;                                 /* doubles */
        }
    }
    case 1:
        switch (f3) {
        case 0: return RV_I(simm6, rd, 0, rd, 0x13);       /* c.addi, c.nop */
        case 1:                                            /* c.jal */
        case 5: {                                          /* c.j */
            uint32_t imm = (RV_BIT(c, 12) << 11) | (RV_BIT(c, 11) << 4) |
                           (((c >> 9) & 3) << 8) | (RV_BIT(c, 8) << 10) |
                           (RV_BIT(c, 7) << 6) | (RV_BIT(c, 6) << 7) |
                           (((c >> 3) & 7) << 1) | (RV_BIT(c, 2) << 5);
            if (imm & 0x800)
                imm |= 0xfffff000u;
            return rv_enc_j(imm, f3 == 1 ? 1 : 0);
        }
        case 2: return RV_I(simm6, 0, 0, rd, 0x13);        /* c.li */
        case 3:
            if (rd == 2) {                                 /* c.addi16sp */
                uint32_t imm = (RV_BIT(c, 12) << 9) | (RV_BIT(c, 6) << 4) |
                               (RV_BIT(c, 5) << 6) | (((c >> 3) & 3) << 7) |
                               (RV_BIT(c, 2) << 5);
                if (imm & 0x200)
                    imm |= 0xfffffc00u;
                return imm ? RV_I(imm, 2, 0, 2, 0x13) : 0;
            }
            return simm6 ? ((simm6 << 12) | (rd << 7) | 0x37) : 0;   /* c.lui */
        case 4:
            switch ((c >> 10) & 3) {
            case 0: return RV_I(imm6 & 31, rs1p, 5, rs1p, 0x13);            /* c.srli */
            case 1: return RV_I((imm6 & 31) | 0x400, rs1p, 5, rs1p, 0x13);  /* c.srai */
            case 2: return RV_I(simm6, rs1p, 7, rs1p, 0x13);                /* c.andi */
            default:
                if (RV_BIT(c, 12))
                    return 0;
                switch ((c >> 5) & 3) {
                case 0: return RV_R(0x20, rdp, rs1p, 0, rs1p, 0x33);        /* c.sub */
                case 1: return RV_R(0, rdp, rs1p, 4, rs1p, 0x33);           /* c.xor */
                case 2: return RV_R(0, rdp, rs1p, 6, rs1p, 0x33);           /* c.or */
                default: return RV_R(0, rdp, rs1p, 7, rs1p, 0x33);          /* c.and */
                }
            }
        default: {                                         /* c.beqz, c.bnez */
            uint32_t imm = (RV_BIT(c, 12) << 8) | (((c >> 10) & 3) << 3) |
                           (((c >> 5) & 3) << 6) | (((c >> 3) & 3) << 1) |
                           (RV_BIT(c, 2) << 5);
            if (imm & 0x100)
                imm |= 0xfffffe00u;
            return rv_enc_b(imm, 0, rs1p, f3 == 6 ? 0 : 1);
        }
        }
    case 2:
        switch (f3) {
        case 0: return RV_I(imm6 & 31, rd, 1, rd, 0x13);   /* c.slli */
        case 2:                                            /* c.lwsp */
        case 3: {                                          /* c.flwsp */
            uint32_t imm = (RV_BIT(c, 12) << 5) | (((c >> 4) & 7) << 2) |
                           (((c >> 2) & 3) << 6);
            return RV_I(imm, 2, 2, rd, f3 == 2 ? 0x03 : 0x07);
        }
        case 4:
            if (!RV_BIT(c, 12)) {
                if (rs2 == 0)
                    return rd ? RV_I(0, rd, 0, 0, 0x67) : 0;        /* c.jr */
                return RV_R(0, rs2, 0, 0, rd, 0x33);                /* c.mv */
            }
            if (rs2 == 0)
                return rd ? RV_I(0, rd, 0, 1, 0x67) : 0x00100073;   /* c.jalr, c.ebreak */
            return RV_R(0, rs2, rd, 0, rd, 0x33);                   /* c.add */
        case 6:                                            /* c.swsp */
        case 7: {                                          /* c.fswsp */
            uint32_t imm = (((c >> 9) & 15) << 2) | (((c >> 7) & 3) << 6);
            return RV_S(imm, rs2, 2, 2, f3 == 6 ? 0x23 : 0x27);
        }
        default: return 0;
        }
    }
    return 0;
}

/* float -> int with RISC-V's answers at the edges: a NaN or anything
 * too big is the largest value, too small the smallest. */
static float rv_round(float v, uint32_t rm)
{
    switch (rm) {
    case 1: return truncf(v);
    case 2: return floorf(v);
    case 3: return ceilf(v);
    case 4: return roundf(v);
    default: return rintf(v);       /* nearest, ties to even */
    }
}
static uint32_t rv_f2i(float v, uint32_t rm, int is_unsigned)
{
    if (v != v)
        return is_unsigned ? 0xffffffffu : 0x7fffffffu;
    v = rv_round(v, rm);
    if (is_unsigned) {
        if (v <= -1.0f)
            return 0;
        if (v >= 4294967296.0f)
            return 0xffffffffu;
        return v < 0 ? 0 : (uint32_t)v;
    }
    if (v >= 2147483648.0f)
        return 0x7fffffffu;
    if (v < -2147483648.0f)
        return 0x80000000u;
    return (uint32_t)(int32_t)v;
}

static uint32_t rv_fclass(uint32_t b)
{
    uint32_t sign = b >> 31, exp = (b >> 23) & 0xff, frac = b & 0x7fffff;
    if (exp == 0xff) {
        if (frac == 0)
            return sign ? 1u << 0 : 1u << 7;
        return (frac & 0x400000) ? 1u << 9 : 1u << 8;
    }
    if (exp == 0)
        return frac == 0 ? (sign ? 1u << 3 : 1u << 4) : (sign ? 1u << 2 : 1u << 5);
    return sign ? 1u << 1 : 1u << 6;
}

/* Run up to `budget` instructions. Stops early for a BIOS call
 * (RV_CALL, vm->call set, pc already at the return address), when
 * tx_main returns (RV_DONE, its result in a0), or on a fault. */
static int rv_run(rv_vm *vm, uint32_t budget)
{
    uint32_t *x = vm->x;
    uint32_t pc = vm->pc;
    const rv_region *im = &vm->rg[RV_RG_IMAGE];
    int why = RV_BUDGET;

    while (budget--) {
        uint32_t po = pc - im->base;
        if (po + 1 >= im->size) {
            uint32_t t = pc - RV_TRAP;
            if (t < RV_TRAP_N * 4u && (t & 3) == 0) {
                vm->call = (int)(t >> 2);
                pc = x[1];
                why = RV_CALL;
            } else if (pc == RV_RETURN) {
                why = RV_DONE;
            } else {
                vm->fault = "jumped outside its code";
                vm->fault_at = pc;
                why = RV_FAULT;
            }
            break;
        }
        const uint8_t *ip = im->host + po;
        uint32_t insn = (uint32_t)ip[0] | ((uint32_t)ip[1] << 8);
        uint32_t len = 2;
        if ((insn & 3) == 3) {
            if (po + 3 >= im->size) {
                vm->fault = "ran off the end of its code";
                vm->fault_at = pc;
                why = RV_FAULT;
                break;
            }
            insn |= ((uint32_t)ip[2] << 16) | ((uint32_t)ip[3] << 24);
            len = 4;
        } else {
            insn = rv_expand(insn);
            if (insn == 0)
                goto illegal;
        }

        uint32_t op = insn & 0x7f, rd = (insn >> 7) & 31, f3 = (insn >> 12) & 7;
        uint32_t rs1 = (insn >> 15) & 31, rs2 = (insn >> 20) & 31;
        uint32_t next = pc + len;
        uint32_t v = 0;
        int wr = 0;                     /* write v to x[rd] */

        switch (op) {
        case 0x37: v = insn & 0xfffff000u; wr = 1; break;               /* lui */
        case 0x17: v = pc + (insn & 0xfffff000u); wr = 1; break;        /* auipc */
        case 0x6f: {                                                    /* jal */
            uint32_t imm = (((insn >> 21) & 0x3ff) << 1) | (((insn >> 20) & 1) << 11) |
                           (((insn >> 12) & 0xff) << 12) | ((insn >> 31) << 20);
            if (imm & 0x100000)
                imm |= 0xffe00000u;
            v = next; wr = 1;
            next = pc + imm;
            break;
        }
        case 0x67: {                                                    /* jalr */
            uint32_t t = (x[rs1] + (uint32_t)((int32_t)insn >> 20)) & ~1u;
            v = next; wr = 1;
            next = t;
            break;
        }
        case 0x63: {                                                    /* branches */
            uint32_t a = x[rs1], b = x[rs2];
            int take;
            switch (f3) {
            case 0: take = a == b; break;
            case 1: take = a != b; break;
            case 4: take = (int32_t)a < (int32_t)b; break;
            case 5: take = (int32_t)a >= (int32_t)b; break;
            case 6: take = a < b; break;
            case 7: take = a >= b; break;
            default: goto illegal;
            }
            if (take) {
                uint32_t imm = (((insn >> 8) & 0xf) << 1) | (((insn >> 25) & 0x3f) << 5) |
                               (((insn >> 7) & 1) << 11) | ((insn >> 31) << 12);
                if (imm & 0x1000)
                    imm |= 0xffffe000u;
                next = pc + imm;
            }
            break;
        }
        case 0x03: {                                                    /* loads */
            uint32_t a = x[rs1] + (uint32_t)((int32_t)insn >> 20);
            switch (f3) {
            case 0: v = (uint32_t)(int32_t)(int8_t)*rv_mem(vm, a, 1, 0); break;
            case 4: v = *rv_mem(vm, a, 1, 0); break;
            case 1: { int16_t t; memcpy(&t, rv_mem(vm, a, 2, 0), 2); v = (uint32_t)(int32_t)t; break; }
            case 5: { uint16_t t; memcpy(&t, rv_mem(vm, a, 2, 0), 2); v = t; break; }
            case 2: v = rv_r32(vm, a); break;
            default: goto illegal;
            }
            wr = 1;
            break;
        }
        case 0x23: {                                                    /* stores */
            uint32_t a = x[rs1] + (uint32_t)(((int32_t)(insn & 0xfe000000u) >> 20) |
                                             (int32_t)((insn >> 7) & 31));
            uint32_t b = x[rs2];
            switch (f3) {
            case 0: *rv_mem(vm, a, 1, 1) = (uint8_t)b; break;
            case 1: { uint16_t t = (uint16_t)b; memcpy(rv_mem(vm, a, 2, 1), &t, 2); break; }
            case 2: rv_w32(vm, a, b); break;
            default: goto illegal;
            }
            break;
        }
        case 0x13: {                                                    /* op-imm */
            uint32_t a = x[rs1], imm = (uint32_t)((int32_t)insn >> 20);
            switch (f3) {
            case 0: v = a + imm; break;
            case 2: v = (int32_t)a < (int32_t)imm; break;
            case 3: v = a < imm; break;
            case 4: v = a ^ imm; break;
            case 6: v = a | imm; break;
            case 7: v = a & imm; break;
            case 1: v = a << (imm & 31); break;
            default:
                v = (imm & 0x400) ? (uint32_t)((int32_t)a >> (imm & 31)) : a >> (imm & 31);
                break;
            }
            wr = 1;
            break;
        }
        case 0x33: {                                                    /* op */
            uint32_t a = x[rs1], b = x[rs2], f7 = insn >> 25;
            if (f7 == 1) {                                              /* M */
                switch (f3) {
                case 0: v = a * b; break;
                case 1: v = (uint32_t)(((int64_t)(int32_t)a * (int64_t)(int32_t)b) >> 32); break;
                case 2: v = (uint32_t)(((int64_t)(int32_t)a * (int64_t)(uint64_t)b) >> 32); break;
                case 3: v = (uint32_t)(((uint64_t)a * (uint64_t)b) >> 32); break;
                case 4:
                    v = b == 0 ? 0xffffffffu
                        : (a == 0x80000000u && b == 0xffffffffu) ? a
                        : (uint32_t)((int32_t)a / (int32_t)b);
                    break;
                case 5: v = b == 0 ? 0xffffffffu : a / b; break;
                case 6:
                    v = b == 0 ? a
                        : (a == 0x80000000u && b == 0xffffffffu) ? 0
                        : (uint32_t)((int32_t)a % (int32_t)b);
                    break;
                default: v = b == 0 ? a : a % b; break;
                }
            } else if (f7 == 0 || f7 == 0x20) {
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
            } else {
                goto illegal;
            }
            wr = 1;
            break;
        }
        case 0x0f: break;                                               /* fence */
        case 0x73: {                                                    /* csr */
            if (f3 == 0 || f3 == 4)
                goto illegal;                       /* ecall, ebreak, the rest */
            uint32_t csr = insn >> 20;
            uint32_t src = (f3 & 4) ? rs1 : x[rs1];
            uint32_t old = csr == 1 ? (vm->fcsr & 31)
                           : csr == 2 ? ((vm->fcsr >> 5) & 7)
                           : csr == 3 ? vm->fcsr : 0;
            uint32_t now = old;
            switch (f3 & 3) {
            case 1: now = src; break;
            case 2: now = old | src; break;
            default: now = old & ~src; break;
            }
            if (csr == 1)
                vm->fcsr = (vm->fcsr & ~31u) | (now & 31);
            else if (csr == 2)
                vm->fcsr = (vm->fcsr & 31u) | ((now & 7) << 5);
            else if (csr == 3)
                vm->fcsr = now & 0xff;
            v = old; wr = 1;
            break;
        }
        case 0x2f: {                                                    /* atomics */
            if (f3 != 2)
                goto illegal;
            uint32_t a = x[rs1], b = x[rs2], f5 = insn >> 27;
            if (f5 == 2) {                                              /* lr.w */
                v = rv_r32(vm, a);
                vm->reserved = a;
            } else if (f5 == 3) {                                       /* sc.w */
                if (vm->reserved == a) {
                    rv_w32(vm, a, b);
                    v = 0;
                } else {
                    v = 1;
                }
                vm->reserved = 0xffffffffu;
            } else {
                uint32_t m = rv_r32(vm, a), n;
                switch (f5) {
                case 1: n = b; break;
                case 0: n = m + b; break;
                case 4: n = m ^ b; break;
                case 12: n = m & b; break;
                case 8: n = m | b; break;
                case 16: n = (int32_t)m < (int32_t)b ? m : b; break;
                case 20: n = (int32_t)m > (int32_t)b ? m : b; break;
                case 24: n = m < b ? m : b; break;
                case 28: n = m > b ? m : b; break;
                default: goto illegal;
                }
                rv_w32(vm, a, n);
                v = m;
            }
            wr = 1;
            break;
        }
        case 0x07:                                                      /* flw */
            if (f3 != 2)
                goto illegal;
            vm->f[rd] = rv_r32(vm, x[rs1] + (uint32_t)((int32_t)insn >> 20));
            break;
        case 0x27:                                                      /* fsw */
            if (f3 != 2)
                goto illegal;
            rv_w32(vm, x[rs1] + (uint32_t)(((int32_t)(insn & 0xfe000000u) >> 20) |
                                           (int32_t)((insn >> 7) & 31)),
                   vm->f[rs2]);
            break;
        case 0x43: case 0x47: case 0x4b: case 0x4f: {                   /* fused multiply-add */
            if ((insn >> 25) & 3)
                goto illegal;
            float a = rv_f(vm->f[rs1]), b = rv_f(vm->f[rs2]), c = rv_f(vm->f[insn >> 27]);
            float r = op == 0x43 ? fmaf(a, b, c)
                      : op == 0x47 ? fmaf(a, b, -c)
                      : op == 0x4b ? fmaf(-a, b, c)
                      : fmaf(-a, b, -c);
            vm->f[rd] = rv_u(r);
            break;
        }
        case 0x53: {                                                    /* floats */
            uint32_t f7 = insn >> 25;
            uint32_t ua = vm->f[rs1], ub = vm->f[rs2];
            float a = rv_f(ua), b = rv_f(ub);
            uint32_t rm = f3 == 7 ? ((vm->fcsr >> 5) & 7) : f3;
            switch (f7) {
            case 0x00: vm->f[rd] = rv_u(a + b); break;
            case 0x04: vm->f[rd] = rv_u(a - b); break;
            case 0x08: vm->f[rd] = rv_u(a * b); break;
            case 0x0c: vm->f[rd] = rv_u(a / b); break;
            case 0x2c: vm->f[rd] = rv_u(sqrtf(a)); break;
            case 0x10:
                vm->f[rd] = (ua & 0x7fffffffu) |
                            ((f3 == 0 ? ub : f3 == 1 ? ~ub : ua ^ ub) & 0x80000000u);
                break;
            case 0x14: vm->f[rd] = rv_u(f3 == 0 ? fminf(a, b) : fmaxf(a, b)); break;
            case 0x60: v = rv_f2i(a, rm, rs2 & 1); wr = 1; break;
            case 0x68:
                vm->f[rd] = rv_u((rs2 & 1) ? (float)x[rs1] : (float)(int32_t)x[rs1]);
                break;
            case 0x70: v = f3 == 0 ? ua : rv_fclass(ua); wr = 1; break;
            case 0x78: vm->f[rd] = x[rs1]; break;
            case 0x50:
                v = f3 == 2 ? a == b : f3 == 1 ? a < b : a <= b;
                wr = 1;
                break;
            default: goto illegal;
            }
            break;
        }
        default:
            goto illegal;
        }

        if (wr && rd)
            x[rd] = v;
        if (vm->fault != NULL) {
            why = RV_FAULT;
            break;
        }
        pc = next;
        continue;

illegal:
        vm->fault = "an instruction this Tulip cannot run";
        vm->fault_at = insn;
        why = RV_FAULT;
        break;
    }
    if (why == RV_FAULT)
        vm->fault_pc = pc;
    vm->pc = pc;
    return why;
}

#endif
