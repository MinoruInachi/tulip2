// rcc700t.c -- tulip2's fork of rcc700, a mini C compiler for RV32.
// Upstream: https://github.com/valdanylchuk/rcc700 (MIT, see LICENSE).
//
// This file is #included by drivers/cc.c (one translation unit, so only one
// source joins the build lists) and everything in it is static.
//
// TULIP changes, all marked where they are not simply the rewrite of the
// tail of the file:
//   - a callable API: rcc_compile() parses a source STRING into the
//     compiler's own tables, rcc_link() lays the result out at an address
//     the caller chose. There is NO ELF: the image is
//         pool | code | rodata | bss
//     and every reference in the code is pc-relative through the pool, so
//     linking is writing one absolute address into each pool slot. A
//     function the source does not define is looked up by name through a
//     callback (the host's helper table) and is an error if nobody has it.
//   - errors longjmp out with a message and a line number instead of
//     printf + exit
//   - the tables are allocated per compile and freed after the link, not
//     26 KB of permanent .bss
//   - language additions, because these are what people (and models) write
//     without thinking: `for`, compound assignment (+= -= *= /= %= &= |= ^=
//     <<= >>=) and postfix ++/-- as STATEMENTS, `short`/int16_t pointers
//     and arrays (lh/sh, x2 indexing; scalars are ints), casts (a pointer
//     cast changes the element size, an int cast is accepted and ignored),
//     `static` locals (function-scoped zeroed bss: how a DSP function keeps
//     state between calls), `const` skipped, /* */ comments
//   - the code generator is ours: variables live in registers, constants
//     fold, a comparison is a branch (see "HOW THE CODE IS MADE")
//   - main() is not required: every function defined is an export
//
// What it still is NOT: no floats, structs, break/continue, switch,
// initialised globals, unsigned, preprocessor; postfix ++ is
// a statement, not an expression. Integers are 32-bit and signed, >> is
// arithmetic. Pointer arithmetic is in bytes.

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdarg.h>
#include <setjmp.h>

enum {
    MAX_FUNCS=128, MAX_VARS=256, MAX_LITS=512, MAX_PATCHES=2400, NAMES=8192,
    MAXFRAME=2000, MAX_EPI=64,
    RCC_CODE_CAP=65536, RCC_RODATA_CAP=4096,
    ZERO=0, RA=1, SP=2, T0=5, T1=6, A0=10,
    L_FUNC=0, L_STR=1, L_BSS=2
};

enum {
    T_EOF=0, T_INT=256, T_CHAR, T_VOID, T_IDENT, T_NUM, T_STR, T_RETURN,
    T_EQ, T_NE, T_LE, T_GE, T_IF, T_ELSE, T_WHILE, T_ENUM, T_ELLIPSIS,
    T_SHL, T_SHR, T_LAND, T_LOR, T_INC, T_DEC,
    T_SHORT, T_STATIC, T_FOR, T_ASSIGN_OP
};

// Variable/expression types. TF_SHORT marks 16-bit ELEMENTS: a short
// pointer or array loads with lh and indexes x2. A scalar short is an int.
enum {
    TF_BYTE=1, TF_PTR=2, TF_ARR=4, TF_GLOBAL=8, TF_CONST=16, TF_SHORT=32,
    TY_INT=0, TY_BYTE=1, TY_INTPTR=2, TY_BYTEPTR=3, TY_INTARR=4, TY_BYTEARR=5
};

static jmp_buf rcc_jmp;
static char *rcc_err; static int rcc_errcap;

static const char *src;
static int token; static int num_val; static int line; static int assign_op;
static int stmt_term; // ';' normally, ')' while parsing a for's step
static char str_val[256]; static int str_len;
static uint8_t *code_data; static int code_size;
static uint8_t *rodata; static int rodata_sz;
static char *name_buf; static int name_sz;

static int *func_name_off; static int *func_addrs; static int n_funcs;
static int *var_name_off; static int *var_offsets; static int *var_types;
static int n_vars;
static int n_globals; static int bss_size;
static int locals; static int esp;
static int *var_info; // which info[] a visible variable is
static int *lit_vals; static int *lit_types; static int n_lits;
static int *patch_offs; static int *patch_lits; static int n_patches;
static int frame_max; static int n_epi;
static int epi_offs[MAX_EPI];

// The function being compiled. Every local it declares, in the order it does
// (the same on every pass), and every global whose address it needs.
typedef struct {
    int uses;       // weighted by loop depth
    int from, end;  // when it is in scope
    int reg;        // the register it lives in; negative, the frame
    int addr;       // & was applied: it must be in memory
    int arg;        // which argument, or -1
    int mid;        // ++ or -- in the middle of an expression
} info_t;
static info_t *info; static int n_decl; static int clock_now;
enum { MAX_GADDR = 32 };
static struct { int off, uses, reg; } gaddr[MAX_GADDR];
static int n_gaddr;
static int pass; static int loop_depth;
static int leaf, has_call, no_frame, use_long, need_long;
static int func_start, last_label; static uint32_t tused; // temps in use
static const char *tok_start; static int tok_line; // the token last read
static char *stack_low; // how far down the C stack may go, or NULL
static uint32_t mid_regs; // registers of variables with .mid set
static int own_fxmul; // the source defines a fxmul of its own

static void rcc_fail(const char *fmt, ...) {
    if (rcc_err != NULL && rcc_errcap > 0) {
        int n = snprintf(rcc_err, rcc_errcap, "line %d: ", line);
        if (n > 0 && n < rcc_errcap) {
            va_list ap; va_start(ap, fmt);
            vsnprintf(rcc_err + n, rcc_errcap - n, fmt, ap);
            va_end(ap);
        }
    }
    longjmp(rcc_jmp, 1);
}

static void rcc_free(void) {
    free(code_data); free(rodata); free(name_buf);
    free(func_name_off); free(func_addrs);
    free(var_name_off); free(var_offsets); free(var_types); free(var_info); free(info);
    free(lit_vals); free(lit_types); free(patch_offs); free(patch_lits);
    code_data = NULL; rodata = NULL; name_buf = NULL;
    func_name_off = NULL; func_addrs = NULL;
    var_name_off = NULL; var_offsets = NULL; var_types = NULL; var_info = NULL; info = NULL;
    lit_vals = NULL; lit_types = NULL; patch_offs = NULL; patch_lits = NULL;
}

static int rcc_isdigit(int c) { return c >= '0' && c <= '9'; }
static int rcc_isalpha(int c) { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z'); }
static int rcc_isspace(int c) { return c == ' ' || c == '\t' || c == '\n' || c == '\r'; }
static int rcc_isalnum(int c) { return rcc_isdigit(c) || rcc_isalpha(c); }

static void put32(uint8_t *b, uint32_t v) { b[0]=(uint8_t)v; b[1]=(uint8_t)(v>>8); b[2]=(uint8_t)(v>>16); b[3]=(uint8_t)(v>>24); }
static void put16(uint8_t *b, uint32_t v) { b[0]=(uint8_t)v; b[1]=(uint8_t)(v>>8); }
static uint32_t get32(const uint8_t *b) { return (uint32_t)b[0] | ((uint32_t)b[1]<<8) | ((uint32_t)b[2]<<16) | ((uint32_t)b[3]<<24); }
static int align4(int x) { return (x + 3) & ~3; }

static void unsupported(const char *what) {
    if (token == T_IDENT) rcc_fail("%s: %s", what, str_val);
    rcc_fail("not supported here: %s", what);
}

// --- Lexer ---
static int escape(int c) {
    return c == 'n' ? '\n' : c == 't' ? '\t' : c == 'r' ? '\r' : c == '0' ? 0 : c;
}

static void next(void) {
    for (;;) {
        while (rcc_isspace(*src)) { if (*src == '\n') ++line; ++src; }
        if (src[0] == '/' && src[1] == '/') { while (*src && *src != '\n') ++src; continue; }
        if (src[0] == '/' && src[1] == '*') {
            src += 2;
            while (*src && !(src[0] == '*' && src[1] == '/')) { if (*src == '\n') ++line; ++src; }
            if (*src) src += 2;
            continue;
        }
        if (*src == '#') rcc_fail("no preprocessor: use enum { NAME = 1 }; for constants");
        break;
    }
    tok_start = src; tok_line = line;
    if (!*src) { token = T_EOF; return; }
    // three-character operators first, then op= forms, then the pairs
    if (src[0]=='.' && src[1]=='.' && src[2]=='.') { token=T_ELLIPSIS; src+=3; return; }
    if (src[0]=='<' && src[1]=='<' && src[2]=='=') { token=T_ASSIGN_OP; assign_op=T_SHL; src+=3; return; }
    if (src[0]=='>' && src[1]=='>' && src[2]=='=') { token=T_ASSIGN_OP; assign_op=T_SHR; src+=3; return; }
    if (src[1]=='=' && strchr("+-*/%&|^", src[0]) != NULL) { token=T_ASSIGN_OP; assign_op=src[0]; src+=2; return; }
    if (src[0]=='+' && src[1]=='+') { token=T_INC; src+=2; return; }
    if (src[0]=='-' && src[1]=='-') { token=T_DEC; src+=2; return; }
    if (src[0]=='=' && src[1]=='=') { token=T_EQ; src+=2; return; }
    if (src[0]=='!' && src[1]=='=') { token=T_NE; src+=2; return; }
    if (src[0]=='<' && src[1]=='=') { token=T_LE; src+=2; return; }
    if (src[0]=='>' && src[1]=='=') { token=T_GE; src+=2; return; }
    if (src[0]=='<' && src[1]=='<') { token=T_SHL; src+=2; return; }
    if (src[0]=='>' && src[1]=='>') { token=T_SHR; src+=2; return; }
    if (src[0]=='&' && src[1]=='&') { token=T_LAND; src+=2; return; }
    if (src[0]=='|' && src[1]=='|') { token=T_LOR; src+=2; return; }
    if (rcc_isalpha(*src) || *src == '_') {
        char *p = str_val;
        while (rcc_isalnum(*src) || *src == '_') {
            if (p - str_val >= 62) rcc_fail("name too long");
            *p++ = *src++;
        }
        *p = 0;
        if (!strcmp(str_val, "const")) { next(); return; }
        token = !strcmp(str_val,"int") || !strcmp(str_val,"int32_t") ? T_INT :
            !strcmp(str_val,"char") || !strcmp(str_val,"uint8_t") ? T_CHAR :
            !strcmp(str_val,"short") || !strcmp(str_val,"int16_t") ? T_SHORT :
            !strcmp(str_val,"void") ? T_VOID : !strcmp(str_val,"if") ? T_IF :
            !strcmp(str_val,"else") ? T_ELSE : !strcmp(str_val,"while") ? T_WHILE :
            !strcmp(str_val,"for") ? T_FOR : !strcmp(str_val,"static") ? T_STATIC :
            !strcmp(str_val,"enum") ? T_ENUM :
            !strcmp(str_val,"return") ? T_RETURN : T_IDENT;
        if (token == T_IDENT && (!strcmp(str_val,"float") || !strcmp(str_val,"double")))
            rcc_fail("no floats: this compiler is integer only");
        if (token == T_IDENT && (!strcmp(str_val,"break") || !strcmp(str_val,"continue") ||
                !strcmp(str_val,"struct") || !strcmp(str_val,"switch") || !strcmp(str_val,"unsigned")))
            rcc_fail("'%s' is not supported", str_val);
    } else if (rcc_isdigit(*src)) {
        char *end; num_val = (int)strtoul(src, &end, 0); src = end; token = T_NUM;
        if (*src == '.') rcc_fail("no floats: this compiler is integer only");
    } else if (*src == '\'') {
        ++src;
        if (*src == '\\') { ++src; num_val = escape(*src); } else num_val = *src;
        if (*src) ++src;
        if (*src == '\'') ++src;
        token = T_NUM;
    } else if (*src == '"') {
        char *p = str_val; ++src;
        while (*src && *src != '"') {
            if (p - str_val >= 254) rcc_fail("string too long");
            if (*src == '\\') { ++src; *p = (char)escape(*src); } else *p = *src;
            if (*src) ++src;
            ++p;
        }
        *p = 0; if (*src) ++src;
        str_len = (int)(p - str_val);
        token = T_STR;
    } else { token = (unsigned char)*src; ++src; }
}

static const char *tok_name(int t, char *buf) {
    if (t == T_EOF) return "end of file";
    if (t == T_IDENT) return "a name";
    if (t == T_NUM) return "a number";
    if (t < 256) { buf[0] = '\''; buf[1] = (char)t; buf[2] = '\''; buf[3] = 0; return buf; }
    return "a keyword or operator";
}

static void expect(int tok) {
    if (token != tok) {
        char a[4], b[4];
        if (token == T_IDENT) rcc_fail("expected %s, got '%s'", tok_name(tok, a), str_val);
        rcc_fail("expected %s, got %s", tok_name(tok, a), tok_name(token, b));
    }
    next();
}

// --- Code Emitter (RV32IM, every instruction four bytes) ---
//
// HOW THE CODE IS MADE. Each function is parsed two or more times. The first
// pass emits code nobody keeps and COUNTS: how often each variable is used,
// weighted by loop depth, whose address is taken, whether anything is
// called. Then alloc_regs() gives the busiest variables a register for as
// long as they are in scope, and the last pass emits the real thing. An
// expression is a `val`, which is WHERE a value is (a constant, a register, a
// comparison not yet made) and not a value already in a0, so `x + 1` is one
// instruction and a loop's test is one branch.
static void emit32(uint32_t v) {
    if (code_size + 4 > RCC_CODE_CAP) rcc_fail("program too big");
    put32(code_data + code_size, v); code_size += 4;
}
static void emit_r(int f7, int rs2, int rs1, int f3, int rd, int op) {
    emit32(((uint32_t)f7<<25)|((uint32_t)rs2<<20)|((uint32_t)rs1<<15)|((uint32_t)f3<<12)|((uint32_t)rd<<7)|(uint32_t)op);
}
static void emit_i(int imm, int rs1, int f3, int rd, int op) {
    emit32((((uint32_t)imm&0xfff)<<20)|((uint32_t)rs1<<15)|((uint32_t)f3<<12)|((uint32_t)rd<<7)|(uint32_t)op);
}
static uint32_t enc_j(int o, int rd) {
    uint32_t off = (uint32_t)o;
    return (((off>>20)&1)<<31)|(((off>>1)&0x3ff)<<21)|(((off>>11)&1)<<20)|(((off>>12)&0xff)<<12)|((uint32_t)rd<<7)|0x6f;
}
static uint32_t enc_b(int o, int rs2, int rs1, int f3) {
    uint32_t off = (uint32_t)o;
    return (((off>>12)&1)<<31)|(((off>>5)&0x3f)<<25)|((uint32_t)rs2<<20)|((uint32_t)rs1<<15)|((uint32_t)f3<<12)|(((off>>1)&0xf)<<8)|(((off>>11)&1)<<7)|0x63;
}
static void emit_addi(int rd, int rs1, int imm) { emit_i(imm, rs1, 0, rd, 0x13); }
static void emit_lw(int rd, int base, int off) { emit_i(off, base, 2, rd, 3); }
static void emit_s(int rs2, int base, int off, int f3) {
    emit32(((((uint32_t)off>>5)&0x7f)<<25)|((uint32_t)rs2<<20)|((uint32_t)base<<15)|((uint32_t)f3<<12)|(((uint32_t)off&0x1f)<<7)|0x23);
}
static void emit_sw(int rs2, int base, int off) { emit_s(rs2, base, off, 2); }
// Load/store one ELEMENT of the type: byte (lbu/sb), short (lh/sh), int.
static void emit_load(int ty, int rd, int base, int off) {
    emit_i(off, base, ty & TF_BYTE ? 4 : ty & TF_SHORT ? 1 : 2, rd, 3);
}
static void emit_store(int ty, int rs2, int base, int off) {
    emit_s(rs2, base, off, ty & TF_BYTE ? 0 : ty & TF_SHORT ? 1 : 2);
}
static int fits12(int v) { return v >= -2048 && v < 2048; }
static void emit_li(int rd, int v) {
    if (fits12(v)) emit_addi(rd, ZERO, v);
    else {
        uint32_t hi = ((uint32_t)v + 0x800u) >> 12;
        int lo = (int)((uint32_t)v - (hi<<12));
        emit32(((hi&0xfffff)<<12)|((uint32_t)rd<<7)|0x37);
        if (lo) emit_addi(rd, rd, lo);
    }
}
static int emit_j(int off) { emit32(enc_j(off, ZERO)); return code_size - 4; }

static void label_here(void) { last_label = code_size; }
// Point the jump or branch at `addr` here. A branch reaches 4 KB; one that
// does not makes the function compile again with long ones.
static void patch(int addr) {
    if (addr < 0) return;
    int off = code_size - addr;
    uint32_t in = get32(code_data + addr);
    label_here();
    if ((in & 0x7f) == 0x6f) put32(code_data + addr, in | enc_j(off, ZERO));
    else if (off > 4094) need_long = 1;
    else put32(code_data + addr, in | (enc_b(off, 0, 0, 0) & ~0x63u));
}

// --- Symbols & patches ---
static int add_name(const char *s) {
    int len = (int)strlen(s) + 1;
    if (name_sz + len > NAMES) rcc_fail("too many names");
    int off = name_sz; memcpy(name_buf + off, s, (size_t)len);
    name_sz += len; return off;
}
static int get_func(const char *name) {
    int i = 0;
    while (i < n_funcs) { if (!strcmp(name_buf + func_name_off[i], name)) return i; ++i; }
    if (n_funcs >= MAX_FUNCS) rcc_fail("too many functions");
    func_name_off[n_funcs] = add_name(name);
    func_addrs[n_funcs] = -1;
    ++n_funcs;
    return n_funcs - 1;
}
static int get_lit(int val, int type) {
    int i = 0;
    while (i < n_lits && (lit_vals[i] != val || lit_types[i] != type)) ++i;
    if (i == n_lits) {
        if (n_lits >= MAX_LITS) rcc_fail("too many globals, calls and strings");
        lit_vals[i] = val; lit_types[i] = type; ++n_lits;
    }
    return i;
}
// rd = what the literal stands for, pc-relative. rcc_link fills it in: an
// address inside the image is auipc + addi, one outside is loaded from the
// pool with auipc + lw.
static void emit_pool(int rd, int lit) {
    if (n_patches >= MAX_PATCHES) rcc_fail("program too big (patches)");
    patch_offs[n_patches] = code_size; patch_lits[n_patches] = lit; ++n_patches;
    emit32(((uint32_t)rd << 7) | 0x17);
    emit_i(0, rd, 2, rd, 3);
}

// --- Values ---
enum { V_CONST, V_REG, V_STK, V_CMP, V_FRAME };
typedef struct {
    signed char k;       // V_*
    signed char r, own;  // V_REG, V_CMP: the register, and whether it is a temp
    signed char r2, own2;// V_CMP: the right side, or r2 < 0 for the constant n
    signed char f3;      // V_CMP: 0 ==, 1 !=, 4 <, 5 >=  (a branch's own code)
    int n;               // the constant; V_STK, V_FRAME: the offset from sp
    int ty;
} val;

static const uint8_t temps[] = { 5, 6, 7, 28, 29, 30, 31, 16, 17 };

static val v_const(int n) { val v = { V_CONST, 0, 0, -1, 0, 0, n, TY_INT }; return v; }
static val v_reg(int r, int own, int ty) { val v = { V_REG, (signed char)r, (signed char)own, -1, 0, 0, 0, ty }; return v; }
static int n_temps(void) { return leaf ? 7 : 9; } // a6, a7 are for variables in a leaf
static int n_free(void) {
    int n = 0;
    for (int i = 0; i < n_temps(); i++) n += !(tused >> temps[i] & 1);
    return n;
}
static int tmp(void) {
    for (int i = 0; i < n_temps(); i++)
        if (!(tused >> temps[i] & 1)) { tused |= 1u << temps[i]; return temps[i]; }
    rcc_fail("expression too deep");
    return 0;
}
static void drop(val *v) { // done with it
    if (v->own) tused &= ~(1u << v->r);
    if (v->own2) tused &= ~(1u << v->r2);
    if (v->k == V_STK) esp -= 4;
    v->own = v->own2 = 0;
}
static int slot(int n) { // n bytes of frame above whatever is there
    int off = locals + esp;
    if (off + n > MAXFRAME) rcc_fail("expression too deep");
    if (off + n > frame_max) frame_max = off + n;
    return off;
}

// If the last instruction made register r and nothing jumps to here, it is
// where r's value came from: its opcode, or 0.
static int last_made(int r) {
    if (code_size - 4 < func_start || last_label == code_size) return 0;
    uint32_t in = get32(code_data + code_size - 4);
    int op = (int)(in & 0x7f);
    if (op != 0x33 && op != 0x13 && op != 0x37 && op != 0x03) return 0;
    return (int)(in >> 7 & 31) == r ? op : 0;
}

static void cmp_to(val *v, int rd) { // rd = the comparison, 0 or 1
    int f3 = v->f3, src = rd;
    if (v->r2 < 0 && f3 < 4 && v->n == 0) src = v->r;
    else if (v->r2 < 0 && f3 < 4 && fits12(-v->n)) emit_addi(rd, v->r, -v->n);
    else if (v->r2 < 0 && f3 >= 4 && fits12(v->n)) emit_i(v->n, v->r, 2, rd, 0x13);
    else {
        int r2 = v->r2;
        if (r2 < 0) { r2 = v->r2 = tmp(); v->own2 = 1; emit_li(r2, v->n); }
        emit_r(0, r2, v->r, f3 < 4 ? 4 : 2, rd, 0x33);
    }
    if (f3 == 0) emit_i(1, src, 3, rd, 0x13);
    else if (f3 == 1) emit_r(0, src, ZERO, 3, rd, 0x33);
    else if (f3 == 5) emit_i(1, rd, 4, rd, 0x13);
    drop(v);
}

// Put it in register rd. A temp the last instruction made is made in rd
// instead, which is most assignments.
static void to_reg(val *v, int rd) {
    if (v->k == V_CONST) emit_li(rd, v->n);
    else if (v->k == V_STK) emit_lw(rd, SP, v->n);
    else if (v->k == V_FRAME) emit_addi(rd, SP, v->n);
    else if (v->k == V_CMP) { cmp_to(v, rd); return; }
    else if (v->r != rd) {
        if (v->own && last_made(v->r)) {
            uint32_t in = (get32(code_data + code_size - 4) & ~0xf80u) | ((uint32_t)rd << 7);
            if (in == (((uint32_t)rd << 15) | ((uint32_t)rd << 7) | 0x13)) code_size -= 4; // mv rd, rd
            else put32(code_data + code_size - 4, in);
        } else emit_addi(rd, v->r, 0);
    }
    drop(v);
}
// Make it a register, whichever is easiest, and say which.
static int reg(val *v) {
    if (v->k == V_REG) return v->r;
    int ty = v->ty;
    if (v->k == V_CONST && v->n == 0) { *v = v_reg(ZERO, 0, ty); return ZERO; }
    int r;
    if (v->k == V_CMP && v->own) { // reuse its own
        r = v->r; v->own = 0; cmp_to(v, r);
    } else { r = tmp(); to_reg(v, r); }
    *v = v_reg(r, 1, ty);
    return r;
}
static void own(val *v);
// It is about to wait while something else is worked out: finish it, and
// if registers are short, put it in the frame.
static void pend(val *v) {
    if (v->k == V_CMP) reg(v);
    if (v->k == V_REG && !v->own && (mid_regs >> v->r & 1)) own(v); // x + ++x
    if (v->k == V_REG && v->own && n_free() < 4) {
        int off = slot(4), ty = v->ty;
        emit_sw(v->r, SP, off); drop(v); esp += 4;
        v->k = V_STK; v->n = off; v->ty = ty;
    }
}
// A register of its own, so that it can be written again
static void own(val *v) {
    if (v->k == V_REG && v->own) return;
    int r = tmp(), ty = v->ty;
    to_reg(v, r); *v = v_reg(r, 1, ty);
}

static void set_cmp(val *v) { // as a comparison: what it is, or v != 0
    if (v->k == V_CMP) return;
    int r = reg(v);
    v->k = V_CMP; v->r = r; v->r2 = -1; v->n = 0; v->f3 = 1; v->ty = TY_INT;
}
// Branch if (v is true) == sense: to `target`, or with -1 to somewhere
// patch() will be told of. Returns what to patch, or -1.
static int branch(val v, int sense, int target) {
    if (v.k == V_CONST) {
        if ((v.n != 0) != sense) return -1;
        int at = emit_j(target < 0 ? 0 : target - code_size);
        return target < 0 ? at : -1;
    }
    set_cmp(&v);
    int f3 = v.f3 ^ !sense, r2 = v.r2;
    if (r2 < 0 && v.n == 0) r2 = ZERO;
    else if (r2 < 0) { r2 = v.r2 = tmp(); v.own2 = 1; emit_li(r2, v.n); }
    drop(&v);
    if (target >= 0 ? target - code_size >= -4096 : !use_long) {
        emit32(enc_b(target < 0 ? 0 : target - code_size, r2, v.r, f3));
        return target < 0 ? code_size - 4 : -1;
    }
    emit32(enc_b(8, r2, v.r, f3 ^ 1));
    int at = emit_j(target < 0 ? 0 : target - code_size);
    return target < 0 ? at : -1;
}

static int fold(int op, int a, int b) {
    uint32_t x = (uint32_t)a, y = (uint32_t)b;
    switch (op) {
    case '+': return (int)(x + y);
    case '-': return (int)(x - y);
    case '*': return (int)(x * y);
    case '/': return b == 0 ? -1 : b == -1 ? (int)(0 - x) : a / b;
    case '%': return b == 0 ? a : b == -1 ? 0 : a % b;
    case '&': return a & b;
    case '|': return a | b;
    case '^': return a ^ b;
    case T_SHL: return (int)(x << (y & 31));
    case T_SHR: return a >> (y & 31);
    case '<': return a < b;
    case '>': return a > b;
    case T_LE: return a <= b;
    case T_GE: return a >= b;
    case T_EQ: return a == b;
    default: return a != b;
    }
}
static int log2_of(int n) { // k where n == 1 << k, or -1
    if (n <= 0 || (n & (n - 1))) return -1;
    int k = 0;
    while ((1 << k) != n) ++k;
    return k;
}
static val op_rr(int f7, int f3, val *a, val *b) {
    int ra = reg(a), rb = reg(b);
    drop(a); drop(b);
    int rd = tmp(); emit_r(f7, rb, ra, f3, rd, 0x33);
    return v_reg(rd, 1, TY_INT);
}
static val op_ri(int f3, val *a, int imm) {
    int ra = reg(a); drop(a);
    int rd = tmp(); emit_i(imm, ra, f3, rd, 0x13);
    return v_reg(rd, 1, TY_INT);
}
static val v_cmp(int f3, val *a, val *b) { // b may be a constant
    val v = v_const(0);
    v.k = V_CMP; v.f3 = f3;
    if (b->k == V_CONST) v.n = b->n; else { v.r2 = reg(b); v.own2 = b->own; }
    v.r = reg(a); v.own = a->own;
    return v;
}

static val binop(int op, val a, val b) {
    if (a.k == V_CONST && b.k == V_CONST) return v_const(fold(op, a.n, b.n));
    if (a.k == V_CONST) { // the constant goes on the right where it can
        int flip = op == '<' ? '>' : op == '>' ? '<' : op == T_LE ? T_GE : op == T_GE ? T_LE :
            op == '+' || op == '*' || op == '&' || op == '|' || op == '^' || op == T_EQ || op == T_NE ? op : 0;
        if (flip) { val t = a; a = b; b = t; op = flip; }
    }
    if (b.k == V_CONST) {
        int n = b.n, k = log2_of(n);
        if (op == '-') { op = '+'; n = b.n = (int)(0u - (uint32_t)n); }
        switch (op) {
        case '+':
            if (a.k == V_FRAME && fits12(a.n + n) && fits12(n)) { a.n += n; a.ty = TY_INT; return a; }
            if (n == 0) { a.ty = TY_INT; return a; }
            if (fits12(n)) return op_ri(0, &a, n);
            break;
        case '&': if (fits12(n)) return op_ri(7, &a, n); break;
        case '|': if (fits12(n)) return op_ri(6, &a, n); break;
        case '^': if (fits12(n)) return op_ri(4, &a, n); break;
        case T_SHL: return op_ri(1, &a, n & 31);
        case T_SHR: return op_ri(5, &a, (n & 31) | 0x400);
        case '*': if (k >= 0) return op_ri(1, &a, k); break;
        case '/': case '%':
            if (k == 0 && op == '/') { a.ty = TY_INT; return a; }
            if (k == 0) { drop(&a); return v_const(0); }
            if (k > 0 && (op == '/' || k <= 11)) {
                // toward zero: a negative number is first moved up by 2^k - 1
                int ra = reg(&a), t = tmp();
                emit_i(31 | 0x400, ra, 5, t, 0x13);
                emit_i(32 - k, t, 5, t, 0x13);
                val v = v_reg(tmp(), 1, TY_INT);
                emit_r(0, ra, t, 0, v.r, 0x33);
                if (op == '/') emit_i(k | 0x400, v.r, 5, v.r, 0x13);
                else { emit_i(n - 1, v.r, 7, v.r, 0x13); emit_r(0x20, t, v.r, 0, v.r, 0x33); }
                drop(&a); tused &= ~(1u << t);
                return v;
            }
            break;
        case '<': return v_cmp(4, &a, &b);
        case T_GE: return v_cmp(5, &a, &b);
        case '>': case T_LE:
            if (n == 0x7fffffff) { drop(&a); return v_const(op == T_LE); }
            b.n = n + 1; return v_cmp(op == '>' ? 5 : 4, &a, &b);
        case T_EQ: return v_cmp(0, &a, &b);
        case T_NE: return v_cmp(1, &a, &b);
        }
    }
    switch (op) {
    case '+': return op_rr(0, 0, &a, &b);
    case '-': return op_rr(0x20, 0, &a, &b);
    case '*': return op_rr(1, 0, &a, &b);
    case '/': return op_rr(1, 4, &a, &b);
    case '%': return op_rr(1, 6, &a, &b);
    case '&': return op_rr(0, 7, &a, &b);
    case '|': return op_rr(0, 6, &a, &b);
    case '^': return op_rr(0, 4, &a, &b);
    case T_SHL: return op_rr(0, 1, &a, &b);
    case T_SHR: return op_rr(0x20, 5, &a, &b);
    case '<': return v_cmp(4, &a, &b);
    case '>': return v_cmp(4, &b, &a);
    case T_GE: return v_cmp(5, &a, &b);
    case T_LE: return v_cmp(5, &b, &a);
    case T_EQ: return v_cmp(0, &a, &b);
    case T_NE: return v_cmp(1, &a, &b);
    }
    rcc_fail("unknown operator");
    return a;
}

// --- Variables ---
static int find_var(const char *name) {
    int i = n_vars;
    while (i > 0) { --i; if (!strcmp(name_buf + var_name_off[i], name)) return i; }
    return -1;
}
static int need_var(const char *name) {
    int i = find_var(name);
    if (i < 0) rcc_fail("undefined variable: %s", name);
    return i;
}
static int new_var(const char *name) {
    if (n_vars >= MAX_VARS || n_decl >= MAX_VARS) rcc_fail("too many variables");
    var_name_off[n_vars] = add_name(name);
    var_info[n_vars] = n_decl;
    if (pass == 0) { info_t z = { 0, ++clock_now, 0x7fffffff, -1, 0, -1, 0 }; info[n_decl] = z; }
    ++n_decl; ++n_vars;
    return n_vars - 1;
}
static void end_scope(int keep) { // variables past `keep` are gone
    if (pass == 0) {
        ++clock_now;
        for (int i = keep; i < n_vars; i++) info[var_info[i]].end = clock_now;
    }
    n_vars = keep;
}
static int weight(void) { return 1 << (3 * (loop_depth > 6 ? 6 : loop_depth)); }
// the register a local lives in, or -1; and count the use
static int var_reg(int i) {
    info_t *p = &info[var_info[i]];
    if (pass == 0) p->uses += weight();
    return p->reg;
}
static int is_scalar_byte(int ty) { return (ty & ~TF_GLOBAL) == TY_BYTE; }
static int is_type_tok(int t) { return t == T_INT || t == T_CHAR || t == T_SHORT || t == T_VOID; }
// the element flag (TF_BYTE / TF_SHORT / 0) a type keyword stands for
static int elem_of(int t) { return t == T_CHAR ? TF_BYTE : t == T_SHORT ? TF_SHORT : 0; }
// bytes an array of n such elements takes
static int arr_bytes(int elem, int n) {
    if (n < 0 || n > (1 << 24)) rcc_fail("bad array size");
    return elem & TF_BYTE ? align4(n) : elem & TF_SHORT ? align4(n * 2) : n * 4;
}

static val global_addr(int i) { // held in a register if it is used enough
    int off = var_offsets[i], g = 0;
    while (g < n_gaddr && gaddr[g].off != off) ++g;
    if (g == n_gaddr && pass == 0 && g < MAX_GADDR) {
        gaddr[g].off = off; gaddr[g].uses = 0; gaddr[g].reg = -1; ++n_gaddr;
    }
    if (g < n_gaddr) {
        if (pass == 0) gaddr[g].uses += weight();
        if (gaddr[g].reg >= 0) return v_reg(gaddr[g].reg, 0, TY_INT);
    }
    int r = tmp(); emit_pool(r, get_lit(off, L_BSS));
    return v_reg(r, 1, TY_INT);
}
static val v_frame(int off, int ty) { val v = v_const(off); v.k = V_FRAME; v.ty = ty; return v; }

static val load_var(int i) { // arrays decay to a pointer
    int ty = var_types[i];
    if (ty & TF_CONST) return v_const(var_offsets[i]);
    if (ty & TF_ARR) {
        int pt = TF_PTR | (ty & (TF_BYTE | TF_SHORT));
        if (!(ty & TF_GLOBAL)) return v_frame(var_offsets[i], pt);
        val a = global_addr(i); a.ty = pt; return a;
    }
    int sc = is_scalar_byte(ty) ? TF_BYTE : 0, base = SP, off = 0;
    if (ty & TF_GLOBAL) { val a = global_addr(i); base = a.r; drop(&a); }
    else {
        int r = var_reg(i);
        if (r >= 0) return v_reg(r, 0, ty);
        off = var_offsets[i];
    }
    int r = tmp(); emit_load(sc, r, base, off);
    return v_reg(r, 1, ty & ~TF_GLOBAL);
}
static void store_var(int i, val v) {
    int ty = var_types[i];
    int sc = is_scalar_byte(ty) ? TF_BYTE : 0;
    if (ty & (TF_CONST | TF_ARR)) rcc_fail("cannot assign to %s", name_buf + var_name_off[i]);
    if (ty & TF_GLOBAL) {
        int r = reg(&v); val a = global_addr(i);
        emit_store(sc, r, a.r, 0); drop(&a); drop(&v); return;
    }
    int r = var_reg(i);
    if (r < 0) { r = reg(&v); emit_store(sc, r, SP, var_offsets[i]); drop(&v); }
    else if (sc && v.k != V_CMP) {
        if (v.k == V_CONST) emit_li(r, v.n & 255);
        else { int s = reg(&v); emit_i(255, s, 7, r, 0x13); drop(&v); }
    } else to_reg(&v, r);
}

// --- Parser ---
static val parse_expr(int limit);
static val parse_factor(void);

// Go back to a token already read. Loops are parsed out of order.
typedef struct { const char *src; int line; } pos_t;
static pos_t here(void) { pos_t p = { tok_start, tok_line }; return p; }
static void go(pos_t p) { src = p.src; line = p.line; next(); }
// The name that starts there. THE PARSER RECURSES ON A 16 KB STACK, so it
// keeps a pointer to a name and not a copy, and `val` is small.
static const char *name_at(const char *id) {
    static char buf[64]; int n = 0;
    while (n < 63 && (rcc_isalnum(id[n]) || id[n] == '_')) { buf[n] = id[n]; ++n; }
    buf[n] = 0; return buf;
}
static void deep(void) {
    if ((char *)__builtin_frame_address(0) < stack_low) rcc_fail("nested too deep: split it up");
}

static int get_prec(int t) {
    if (t == '?') return 1;
    if (t == T_LOR) return 2;
    if (t == T_LAND) return 3;
    if (t == '|') return 4;
    if (t == '^') return 5;
    if (t == '&') return 6;
    if (t == T_EQ || t == T_NE) return 7;
    if (t == '<' || t == '>' || t == T_LE || t == T_GE) return 8;
    if (t == T_SHL || t == T_SHR) return 9;
    if (t == '+' || t == '-') return 10;
    if (t == '*' || t == '/' || t == '%') return 11;
    return 0;
}

// `(x + 3)` as part of an address: undo the addi just made and carry the 3,
// times 1 << sh, in the load or store's own offset.
static void peel(val *v, int sh, int *off) {
    if (v->k != V_REG || !v->own || last_made(v->r) != 0x13) return;
    uint32_t in = get32(code_data + code_size - 4);
    int rs = (int)(in >> 15 & 31), n = (int32_t)in >> 20;
    if ((in >> 12 & 7) != 0 || n == 0 || rs == ZERO || rs == SP || !fits12(*off + n * (1 << sh))) return;
    code_size -= 4;
    *off += n * (1 << sh);
    if (rs == v->r) return;
    int ty = v->ty, is_tmp = 0;
    for (int i = 0; i < n_temps(); i++) is_tmp |= temps[i] == rs;
    drop(v);
    if (is_tmp) tused |= 1u << rs;
    *v = v_reg(rs, is_tmp, ty);
}

// base[index], '[' current -> the address, less *off to go in the access
static val parse_index(val base, int *off) {
    int ty = base.ty, sh = ty & TF_BYTE ? 0 : ty & TF_SHORT ? 1 : 2;
    *off = 0;
    next(); pend(&base);
    val ix = parse_expr(1); expect(']');
    if (base.k == V_FRAME) { *off = base.n; base = v_reg(SP, 0, ty); }
    if (ix.k == V_CONST && ix.n > -4096 && ix.n < 4096 && fits12(*off + ix.n * (1 << sh))) {
        *off += ix.n * (1 << sh);
        reg(&base); base.ty = ty; return base;
    }
    if (ix.k == V_CMP) reg(&ix);
    peel(&ix, sh, off);
    if (sh) ix = binop(T_SHL, ix, v_const(sh));
    val a = op_rr(0, 0, &base, &ix); a.ty = ty;
    return a;
}
static val load_elem(val a, int off, int ty) {
    int r = reg(&a); drop(&a);
    int rd = tmp(); emit_load(ty, rd, r, off);
    return v_reg(rd, 1, ty & TF_BYTE ? TY_BYTE : TY_INT);
}

static val parse_call(const char *id) {
    val v[6]; int n = 0; next();
    if (token != ')') for (;;) {
        val a = parse_expr(1);
        if (n == 6) rcc_fail("more than 6 arguments");
        pend(&a); v[n++] = a;
        if (token != ',') break;
        next();
    }
    expect(')');
    if (own_fxmul == 0 && n == 3 && v[2].k == V_CONST && !strcmp(name_at(id), "fxmul")) {
        // the fixed-point multiply everything uses, in place of a call
        int s = v[2].n & 63, a = reg(&v[0]), b = reg(&v[1]), hi = tmp();
        if (s) emit_r(1, b, a, 1, hi, 0x33);
        if (s < 32) {
            drop(&v[1]); drop(&v[0]);
            int lo = tmp(); emit_r(1, b, a, 0, lo, 0x33);
            if (s == 0) { tused &= ~(1u << hi); return v_reg(lo, 1, TY_INT); }
            emit_i(s, lo, 5, lo, 0x13);
            emit_i(32 - s, hi, 1, hi, 0x13);
            tused &= ~(1u << lo);
            emit_r(0, lo, hi, 6, hi, 0x33);
        } else {
            drop(&v[1]); drop(&v[0]);
            if (s > 32) emit_i((s - 32) | 0x400, hi, 5, hi, 0x13);
        }
        return v_reg(hi, 1, TY_INT);
    }
    has_call = 1;
    // temps somebody is still waiting on do not survive a call
    uint32_t live = tused;
    for (int j = 0; j < n; j++) if (v[j].own) live &= ~(1u << v[j].r);
    int cnt = 0, base = 0;
    for (int r = 0; r < 32; r++) cnt += (int)(live >> r & 1);
    if (cnt) base = slot(cnt * 4);
    for (int r = 0, k = 0; r < 32; r++) if (live >> r & 1) emit_sw(r, SP, base + 4 * k++);
    for (int j = 0; j < n; j++) to_reg(&v[j], A0 + j);
    emit_pool(T0, get_lit(get_func(name_at(id)), L_FUNC));
    emit_i(0, T0, 0, RA, 0x67);
    for (int r = 0, k = 0; r < 32; r++) if (live >> r & 1) emit_lw(r, SP, base + 4 * k++);
    int rd = tmp(); emit_addi(rd, A0, 0);
    return v_reg(rd, 1, TY_INT);
}

static val parse_factor(void) {
    deep();
    if (token == T_INC || token == T_DEC) { // prefix ++/--
        int diff = (token == T_INC) ? 1 : -1; next();
        const char *id = tok_start; expect(T_IDENT);
        int i = need_var(name_at(id));
        if (pass == 0 && (tused || esp)) info[var_info[i]].mid = 1;
        val v = binop('+', load_var(i), v_const(diff));
        if (v.k == V_CONST) store_var(i, v); // says it cannot
        if (!(var_types[i] & (TF_GLOBAL | TF_ARR)) && var_reg(i) >= 0) {
            store_var(i, v); return v_reg(var_reg(i), 0, TY_INT);
        }
        int r = reg(&v); store_var(i, v_reg(r, 0, TY_INT));
        v.ty = TY_INT; return v;
    }
    if (token == '!' || token == '~' || token == '-') {
        int op = token; next(); val v = parse_factor();
        if (op == '-') return binop('-', v_const(0), v);
        if (op == '~') return binop('^', v, v_const(-1));
        if (v.k == V_CONST) return v_const(!v.n);
        set_cmp(&v); v.f3 ^= 1; return v;
    }
    if (token == T_NUM) { val v = v_const(num_val); next(); return v; }
    if (token == T_STR) {
        if (rodata_sz + str_len + 1 > RCC_RODATA_CAP) rcc_fail("too many strings");
        int r = tmp(); emit_pool(r, get_lit(rodata_sz, L_STR));
        memcpy(rodata + rodata_sz, str_val, (size_t)str_len + 1);
        rodata_sz += str_len + 1;
        next(); return v_reg(r, 1, TY_BYTEPTR);
    }
    if (token == '*') {
        next(); val a = parse_factor(); int off = 0, ty = a.ty;
        if (a.k == V_FRAME) { off = a.n; a = v_reg(SP, 0, ty); }
        peel(&a, 0, &off);
        return load_elem(a, off, ty);
    }
    if (token == '&') {
        next(); const char *id = tok_start; expect(T_IDENT);
        int i = need_var(name_at(id)), ty = var_types[i];
        if (ty & TF_CONST) rcc_fail("cannot take the address of a constant");
        if (token == '[') { // &arr[i]
            int off; val b = load_var(i); int bt = b.ty;
            val a = parse_index(b, &off);
            if (a.k == V_REG && a.r == SP) return v_frame(off, bt);
            a = binop('+', a, v_const(off)); a.ty = bt; return a;
        }
        int pt = TF_PTR | (ty & (TF_BYTE | TF_SHORT));
        if (ty & TF_GLOBAL) { val a = global_addr(i); a.ty = pt; return a; }
        info[var_info[i]].addr = 1; // it has to be in memory
        return v_frame(var_offsets[i], pt);
    }
    if (token == T_IDENT) {
        const char *id = tok_start; next();
        if (token == '(') return parse_call(id);
        val v = load_var(need_var(name_at(id)));
        if (token == '[') {
            int bt = v.ty, off;
            if (!(bt & (TF_PTR | TF_ARR))) rcc_fail("%s is not an array or pointer", name_at(id));
            val a = parse_index(v, &off);
            v = load_elem(a, off, bt);
        }
        if (token == T_INC || token == T_DEC)
            rcc_fail("postfix ++/-- only as a statement; use ++%s", name_at(id));
        return v;
    }
    if (token == '(') {
        next();
        if (is_type_tok(token)) { // a cast
            int elem = elem_of(token); next();
            int is_ptr = 0; while (token == '*') { is_ptr = 1; next(); }
            expect(')'); val v = parse_factor();
            v.ty = is_ptr ? (TF_PTR | elem) : TY_INT;
            return v;
        }
        val v = parse_expr(1); expect(')'); return v;
    }
    unsupported("expected an expression");
    return v_const(0);
}

// Two ways round to one value: h is where the first put it.
static void to_home(val *v, val *h) {
    if (h->k == V_STK) { int r = reg(v); emit_sw(r, SP, h->n); drop(v); }
    else to_reg(v, h->r);
}
static void as_bool(val *v) {
    if (v->k == V_CONST) v->n = v->n != 0;
    else set_cmp(v);
}

static val parse_expr(int limit) {
    val a = parse_factor();
    while (get_prec(token) >= limit) {
        int op = token; next();
        if (op == '?') {
            int p1 = branch(a, 0, -1);
            val h = parse_expr(2); own(&h); pend(&h);
            int p2 = emit_j(0);
            expect(':'); patch(p1);
            val b = parse_expr(1); h.ty = b.ty;
            to_home(&b, &h); patch(p2);
            a = h;
        } else if (op == T_LAND || op == T_LOR) { // 0 or 1, and the right only if it matters
            as_bool(&a); own(&a);
            int r = a.r; pend(&a);
            int p = branch(v_reg(r, 0, TY_INT), op == T_LOR, -1);
            val b = parse_expr(get_prec(op) + 1);
            as_bool(&b); to_home(&b, &a); patch(p);
            a.ty = TY_INT;
        } else {
            pend(&a);
            val b = parse_expr(get_prec(op) + 1);
            a = binop(op, a, b);
        }
    }
    return a;
}

// Jumps waiting for the same place: a list through one pool. 0 is empty.
typedef uint8_t jumps_t;
static struct { int at; jumps_t next; } jump[128]; static int n_jumps;
static jumps_t free_jumps;
static void add_jump(jumps_t *j, int at) {
    if (at < 0) return;
    int i = free_jumps;
    if (i) free_jumps = jump[i].next;
    else if ((i = ++n_jumps) >= 128) rcc_fail("condition too long");
    jump[i].at = at; jump[i].next = *j; *j = (jumps_t)i;
}
static void patch_all(jumps_t *j) {
    while (*j) {
        int i = *j; *j = jump[i].next;
        patch(jump[i].at);
        jump[i].next = free_jumps; free_jumps = (jumps_t)i;
    }
}

// A whole condition, up to its ')' or ';'. With loop_to < 0 it falls
// through when true and its jumps for false go in *no. Otherwise it jumps
// back to loop_to when true and falls through when not.
static void parse_cond(jumps_t *no, int loop_to) {
    esp = 0; tused = 0;
    jumps_t yes = 0;
    pos_t start = here();
    int s_code = code_size, s_lits = n_lits, s_patches = n_patches, s_rodata = rodata_sz, s_label = last_label;
    val v;
    for (;;) {
        v = parse_expr(4);
        if (token == T_LAND) { add_jump(no, branch(v, 0, -1)); next(); }
        else if (token == T_LOR) {
            add_jump(&yes, branch(v, 1, loop_to)); next();
            patch_all(no);
        } else break;
    }
    if (token == '?') { // rare, and it owns everything before it: start over
        drop(&v); *no = yes = 0;
        code_size = s_code; n_lits = s_lits; n_patches = s_patches; rodata_sz = s_rodata; last_label = s_label;
        go(start); v = parse_expr(1);
    }
    if (loop_to >= 0) branch(v, 1, loop_to);
    else { add_jump(no, branch(v, 0, -1)); patch_all(&yes); }
}

static int const_size(void) { // array size: a number or an enum constant
    int sz = 0;
    if (token == T_NUM) { sz = num_val; next(); }
    else if (token == T_IDENT) {
        int i = find_var(str_val);
        if (i < 0 || !(var_types[i] & TF_CONST)) rcc_fail("undefined constant: %s", str_val);
        sz = var_offsets[i]; next();
    } else rcc_fail("array size expected");
    return sz;
}

// What follows an element's address: `= e`, `op= e`, `++` or `--`.
static void elem_stmt(val a, int off, int ty) {
    int op;
    if (token == T_INC || token == T_DEC) {
        int r = reg(&a);
        val v = binop('+', load_elem(v_reg(r, 0, ty), off, ty), v_const(token == T_INC ? 1 : -1));
        next(); emit_store(ty, reg(&v), r, off);
        drop(&v); drop(&a); return;
    }
    op = token == T_ASSIGN_OP ? assign_op : 0;
    if (op) next(); else expect('=');
    val old = v_const(0);
    if (op) { int r = reg(&a); old = load_elem(v_reg(r, 0, ty), off, ty); }
    pend(&a);
    if (op) pend(&old);
    val v = parse_expr(1);
    if (op) v = binop(op, old, v);
    int r = reg(&v); emit_store(ty, r, reg(&a), off);
    drop(&v); drop(&a);
}

static void parse_stmt(void) {
    deep();
    esp = 0; tused = 0;
    if (token == T_WHILE) {
        // the test is written twice, before the loop and after the body, so
        // going round is one branch
        jumps_t no = 0;
        next(); ++loop_depth;
        expect('('); pos_t cond = here();
        parse_cond(&no, -1); expect(')');
        int top = code_size; label_here();
        parse_stmt();
        pos_t end = here();
        jumps_t no2 = 0;
        go(cond); parse_cond(&no2, top); patch_all(&no2);
        patch_all(&no); go(end); --loop_depth;
    } else if (token == T_FOR) {
        jumps_t no = 0, no2 = 0;
        int scope = n_vars, open = 0;
        next(); expect('(');
        if (token == ';') next(); else parse_stmt();
        esp = 0; tused = 0; ++loop_depth;
        pos_t cond = here();
        if (token != ';') parse_cond(&no, -1);
        expect(';');
        pos_t step = here(); // read past it for now
        while (token != ')' || open) {
            if (token == T_EOF) expect(')');
            open += token == '(' ? 1 : token == ')' ? -1 : 0; next();
        }
        next();
        int top = code_size; label_here();
        parse_stmt();
        pos_t end = here();
        go(step);
        if (token != ')') { stmt_term = ')'; parse_stmt(); stmt_term = ';'; }
        esp = 0; tused = 0;
        go(cond);
        if (token == ';') emit_j(top - code_size); else parse_cond(&no2, top);
        patch_all(&no2); patch_all(&no);
        go(end); --loop_depth; end_scope(scope);
    } else if (token == T_IF) {
        jumps_t no = 0;
        next(); expect('('); parse_cond(&no, -1); expect(')');
        parse_stmt();
        if (token == T_ELSE) {
            int p2 = emit_j(0);
            patch_all(&no); next(); parse_stmt(); patch(p2);
        } else patch_all(&no);
    } else if (token == T_STATIC) {
        // a function-scoped global: zeroed once, kept between calls
        next();
        if (token != T_INT && token != T_CHAR && token != T_SHORT) rcc_fail("static needs int, short or char");
        int elem = elem_of(token); next();
        int is_ptr = 0; while (token == '*') { is_ptr = 1; next(); }
        int v = new_var(str_val); expect(T_IDENT);
        var_offsets[v] = bss_size;
        if (token == '[') {
            next(); int sz = const_size(); expect(']');
            var_types[v] = TF_GLOBAL | TF_ARR | elem;
            bss_size += arr_bytes(elem, sz);
        } else {
            var_types[v] = TF_GLOBAL | (is_ptr ? (TF_PTR | elem) : (elem & TF_BYTE));
            bss_size += 4;
        }
        if (token == '=') rcc_fail("a static starts at zero and cannot have an initialiser");
        expect(';');
    } else if (token == T_INT || token == T_CHAR || token == T_SHORT) {
        int elem = elem_of(token); next();
        for (;;) { // int a = 1, b = 2;
            int is_ptr = 0; while (token == '*') { is_ptr = 1; next(); }
            int v = new_var(str_val); expect(T_IDENT);
            var_offsets[v] = locals;
            if (token == '[') {
                next(); int sz = const_size(); expect(']');
                var_types[v] = TF_ARR | elem;
                locals += arr_bytes(elem, sz);
            } else {
                var_types[v] = is_ptr ? (TF_PTR | elem) : (elem & TF_BYTE);
                if (info[var_info[v]].reg < 0) locals += 4;
                if (locals >= MAXFRAME) rcc_fail("too many locals (a big array wants to be static)");
                val e = v_const(0); // an uninitialised local is zero here
                if (token == '=') { next(); e = parse_expr(1); }
                store_var(v, e);
            }
            if (locals >= MAXFRAME) rcc_fail("too many locals (a big array wants to be static)");
            if (locals > frame_max) frame_max = locals;
            if (token != ',') break;
            next();
        }
        expect(stmt_term);
    } else if (token == T_RETURN) {
        next();
        val v = v_const(0);
        if (token != ';') v = parse_expr(1);
        to_reg(&v, A0);
        if (n_epi >= MAX_EPI) rcc_fail("too many returns in one function");
        epi_offs[n_epi++] = emit_j(0);
        expect(';');
    } else if (token == '{') {
        int scope = n_vars;
        next(); while (token != '}' && token != T_EOF) parse_stmt();
        expect('}'); end_scope(scope);
    } else if (token == ';') {
        next();
    } else if (token == T_IDENT) {
        const char *id = tok_start; next();
        if (token == '(') {
            val v = parse_call(id);
            if (last_made(v.r)) code_size -= 4; // nobody wants the answer
            expect(stmt_term);
        } else {
            int i = need_var(name_at(id));
            if (token == '[') { // arr[idx] = e;  arr[idx] += e;  arr[idx]++;
                val b = load_var(i);
                int bt = b.ty, off;
                if (!(bt & (TF_PTR | TF_ARR))) rcc_fail("%s is not an array or pointer", name_at(id));
                val a = parse_index(b, &off);
                elem_stmt(a, off, bt);
            } else if (token == T_INC || token == T_DEC) { // x++;
                int d = token == T_INC ? 1 : -1; next();
                store_var(i, binop('+', load_var(i), v_const(d)));
            } else if (token == T_ASSIGN_OP) { // x += e;
                int op = assign_op; next();
                val a = load_var(i); pend(&a);
                val b = parse_expr(1);
                store_var(i, binop(op, a, b));
            } else { // x = e;
                expect('='); store_var(i, parse_expr(1));
            }
            expect(stmt_term);
        }
    } else if (token == '*') { // *ptr = e;  *ptr += e;
        next(); val a = parse_factor();
        int ty = a.ty, off = 0;
        if (a.k == V_FRAME) { off = a.n; a = v_reg(SP, 0, ty); }
        peel(&a, 0, &off);
        elem_stmt(a, off, ty);
        expect(stmt_term);
    } else { val v = parse_expr(1); drop(&v); expect(stmt_term); }
}

// --- Which variables get a register ---
static int reg_busy(int r, int from, int to) {
    for (int i = 0; i < n_decl; i++)
        if (info[i].reg == r && info[i].from < to && from < info[i].end) return 1;
    for (int g = 0; g < n_gaddr; g++) if (gaddr[g].reg == r) return 1;
    return 0;
}
static int pick_reg(int uses, int from, int to) {
    static const uint8_t saved[] = { 8, 9, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27 };
    if (leaf) for (int r = 17; r >= 10; r--) if (!reg_busy(r, from, to)) return r; // costs nothing
    if (uses < 3) return -1; // ...where one of these is a save and a restore
    for (int i = 0; i < 12; i++) if (!reg_busy(saved[i], from, to)) return saved[i];
    return -1;
}
static void alloc_regs(void) {
    if (leaf) for (int i = 0; i < n_decl; i++) // an argument is best where it arrives
        if (info[i].arg >= 0 && info[i].uses && !info[i].addr) info[i].reg = A0 + info[i].arg;
    for (;;) { // the busiest first
        int best = 0, at = -1, is_g = 0;
        for (int i = 0; i < n_decl; i++)
            if (info[i].reg == -1 && !info[i].addr && info[i].uses > best) { best = info[i].uses; at = i; }
        for (int g = 0; g < n_gaddr; g++)
            if (gaddr[g].reg == -1 && gaddr[g].uses > best) { best = gaddr[g].uses; at = g; is_g = 1; }
        if (at < 0) break;
        if (is_g) {
            int r = best < 3 ? -1 : pick_reg(best, 0, 0x7fffffff);
            gaddr[at].reg = r < 0 ? -2 : r;
        } else {
            int r = pick_reg(best, info[at].from, info[at].end);
            info[at].reg = r < 0 ? -2 : r; // -2: asked and refused
        }
    }
    for (int i = 0; i < n_decl; i++) if (info[i].mid && info[i].reg >= 0) mid_regs |= 1u << info[i].reg;
}

static void parse_body(int n_args, int fixed_vars) {
    uint32_t saves = 0;
    if (pass) for (int r = 8; r < 28; r++)
        if ((r < 10 || r > 17) && reg_busy(r, 0, 0x7fffffff)) saves |= 1u << r;
    esp = 0; tused = 0; loop_depth = 0; n_epi = 0; last_label = -1;
    n_jumps = 0; free_jumps = 0;
    n_decl = n_args; n_vars = fixed_vars;
    locals = 4;
    func_start = code_size;
    if (!no_frame) { emit_addi(SP, SP, 0); if (has_call) emit_sw(RA, SP, 0); }
    has_call = 0;
    for (int r = 8; r < 28; r++) if (saves >> r & 1) { emit_sw(r, SP, locals); locals += 4; }
    for (int j = 0; j < n_args; j++) {
        int v = fixed_vars - n_args + j, r = info[j].reg;
        if (r < 0) { // -1 in the counting pass, -2 after: it lives in the frame
            var_offsets[v] = locals; locals += 4;
            if (info[j].uses || info[j].addr || pass == 0) emit_sw(A0 + j, SP, var_offsets[v]);
        } else if (r != A0 + j) emit_addi(r, A0 + j, 0);
    }
    for (int g = 0; g < n_gaddr; g++) if (gaddr[g].reg >= 0) emit_pool(gaddr[g].reg, get_lit(gaddr[g].off, L_BSS));
    frame_max = locals;
    func_start = code_size; // peepholes stop here
    expect('{');
    while (token != '}' && token != T_EOF) parse_stmt();
    if (token != '}') expect('}');
    // every return comes here; one that is already here just carries on
    if (n_epi && epi_offs[n_epi - 1] == code_size - 4 && last_label != code_size) { --n_epi; code_size -= 4; }
    else emit_li(A0, 0);
    while (n_epi > 0) patch(epi_offs[--n_epi]);
    if (!no_frame) {
        int off = 4;
        if (has_call) emit_lw(RA, SP, 0);
        for (int r = 8; r < 28; r++) if (saves >> r & 1) { emit_lw(r, SP, off); off += 4; }
        emit_addi(SP, SP, (frame_max + 15) & ~15);
    }
    emit_i(0, RA, 0, ZERO, 0x67);
    if (frame_max > 2016) rcc_fail("too many locals (a big array wants to be static)");
}

// The frame's size is known only at the end: fill it in at the start.
static void patch_frame(int addr) {
    if (no_frame) return;
    put32(code_data + addr, get32(code_data + addr) | (((uint32_t)-((frame_max + 15) & ~15) & 0xfff) << 20));
}

static void parse_func(void) {
    if (token == T_ENUM) {
        next(); if (token == T_IDENT) next();
        expect('{'); int val = 0;
        while (token == T_IDENT) {
            if (n_globals >= MAX_VARS) rcc_fail("too many globals");
            var_name_off[n_globals] = add_name(str_val);
            var_offsets[n_globals] = val;
            var_types[n_globals] = TF_CONST;
            ++n_globals; n_vars = n_globals; next();
            if (token == '=') {
                next(); int neg = 0;
                if (token == '-') { neg = 1; next(); }
                if (token != T_NUM) rcc_fail("an enum value must be a number");
                val = neg ? -num_val : num_val; var_offsets[n_globals-1] = val; next();
            }
            ++val; if (token == ',') next();
        }
        expect('}'); expect(';'); return;
    }

    if (token == T_STATIC) next(); // file-scope static: the same thing here
    if (!is_type_tok(token)) unsupported("expected a declaration");
    int elem = elem_of(token); next();
    int is_ptr = 0; while (token == '*') { is_ptr = 1; next(); }
    char name[64]; strcpy(name, str_val); expect(T_IDENT);

    if (token == '=') rcc_fail("a global starts at zero and cannot have an initialiser");
    if (token == ';' || token == '[') { // global: zero-initialised bss
        if (n_globals >= MAX_VARS) rcc_fail("too many globals");
        int ty = TF_GLOBAL | (is_ptr ? (TF_PTR | elem) : (elem & TF_BYTE));
        var_offsets[n_globals] = bss_size;
        if (token == '[') {
            next(); int sz = const_size(); expect(']');
            ty = TF_GLOBAL | TF_ARR | elem;
            bss_size += arr_bytes(elem, sz);
        } else bss_size += 4;
        var_name_off[n_globals] = add_name(name);
        var_types[n_globals] = ty;
        ++n_globals; n_vars = n_globals;
        expect(';'); return;
    }

    expect('('); n_vars = n_globals; int n_args = 0;
    pass = 0; n_decl = 0; clock_now = 0;
    while (token != ')' && token != T_EOF) { // parameters
        int pelem = 0; int ptr_count = 0; char pname[64]; pname[0] = 0;
        while (token != ',' && token != ')' && token != T_EOF) {
            if (token == T_CHAR || token == T_SHORT) pelem = elem_of(token);
            else if (token == '*') ++ptr_count;
            else if (token == T_IDENT) strcpy(pname, str_val);
            else if (token == '[') { next(); if (token == T_NUM) next(); if (token != ']') rcc_fail("expected ']'"); ++ptr_count; }
            else if (token != T_INT && token != T_VOID && token != T_ELLIPSIS) unsupported("bad parameter");
            next();
        }
        if (pname[0]) {
            int v = new_var(pname);
            info[var_info[v]].arg = n_args;
            // a char/short PARAMETER that is not a pointer is an int
            var_types[v] = ptr_count >= 2 ? TY_INTPTR : ptr_count ? (TF_PTR | pelem) : TY_INT;
            ++n_args;
        }
        if (token == ',') next();
    }
    expect(')');
    if (token == ';') { next(); get_func(name); n_vars = n_globals; return; } // prototype
    if (n_args > 6) rcc_fail("more than 6 parameters");
    int f = get_func(name);
    if (func_addrs[f] >= 0) rcc_fail("function defined twice: %s", name);

    // Count, choose registers, then compile it for real; and once more if
    // that showed it needs no frame, or that a branch had too far to go.
    pos_t body = here();
    int s_code = code_size, s_rodata = rodata_sz, s_lits = n_lits, s_patches = n_patches;
    int s_bss = bss_size, s_names = name_sz, s_funcs = n_funcs, s_vars = n_vars;
    n_gaddr = 0; mid_regs = 0; leaf = 0; no_frame = 0; use_long = 0; has_call = 1;
    for (;; ++pass) {
        if (pass) {
            code_size = s_code; rodata_sz = s_rodata; n_lits = s_lits; n_patches = s_patches;
            bss_size = s_bss; name_sz = s_names; n_funcs = s_funcs; go(body);
        }
        need_long = 0; func_addrs[f] = code_size;
        parse_body(n_args, s_vars);
        if (pass == 0) { leaf = !has_call; alloc_regs(); continue; }
        int bare = leaf && frame_max == 4;
        if (bare == no_frame && !need_long) break;
        no_frame = bare; use_long |= need_long;
    }
    patch_frame(s_code);
    next(); // the closing brace
    // statics declared inside stay allocated in bss but leave scope with
    // the function, like the locals
    n_vars = n_globals;
}

// --- The API -----------------------------------------------------------

// Parse `source`. 0 on success, with the tables left in place for
// rcc_image_size()/rcc_link(); -1 with a message in err. Not reentrant:
// one global compiler state, so the caller serialises (the VM does).
static int rcc_compile(const char *source, char *err, int errlen) {
    rcc_free();
    rcc_err = err; rcc_errcap = errlen;
    if (err != NULL && errlen > 0) err[0] = 0;
    line = 1; code_size = 0; rodata_sz = 0; name_sz = 0;
    n_funcs = 0; n_vars = 0; n_globals = 0; bss_size = 0;
    n_lits = 0; n_patches = 0; stmt_term = ';';
    code_data = malloc(RCC_CODE_CAP); rodata = malloc(RCC_RODATA_CAP);
    name_buf = malloc(NAMES);
    func_name_off = malloc(sizeof(int) * MAX_FUNCS); func_addrs = malloc(sizeof(int) * MAX_FUNCS);
    var_name_off = malloc(sizeof(int) * MAX_VARS); var_offsets = malloc(sizeof(int) * MAX_VARS);
    var_types = malloc(sizeof(int) * MAX_VARS); var_info = malloc(sizeof(int) * MAX_VARS);
    info = malloc(sizeof(info_t) * MAX_VARS);
    lit_vals = malloc(sizeof(int) * MAX_LITS); lit_types = malloc(sizeof(int) * MAX_LITS);
    patch_offs = malloc(sizeof(int) * MAX_PATCHES); patch_lits = malloc(sizeof(int) * MAX_PATCHES);
    if (!code_data || !rodata || !name_buf || !func_name_off || !func_addrs || !var_name_off ||
            !var_offsets || !var_types || !var_info || !info || !lit_vals || !lit_types || !patch_offs || !patch_lits) {
        rcc_free();
        if (err != NULL && errlen > 0) snprintf(err, errlen, "out of memory");
        return -1;
    }
    if (setjmp(rcc_jmp)) { rcc_free(); return -1; }
    own_fxmul = strstr(source, "int fxmul") != NULL;
    src = source;
    next();
    while (token != T_EOF) parse_func();
    return 0;
}

static int rcc_pool_size(void) { return n_lits * 4; }
static int rcc_rodata_off(void) { return align4(rcc_pool_size() + code_size); }
static int rcc_bss_off(void) { return align4(rcc_rodata_off() + rodata_sz); }
static int rcc_image_size(void) { return rcc_bss_off() + align4(bss_size); }

// Where function i starts in the image, or -1 if it is only called.
static int rcc_func_offset(int i) { return func_addrs[i] < 0 ? -1 : rcc_pool_size() + func_addrs[i]; }
static const char *rcc_func_name(int i) { return name_buf + func_name_off[i]; }

// Write the image into dst (rcc_image_size() bytes) as it will run at
// address `base` -- which is dst itself natively, and a guest address under
// the interpreter. resolve(name, &addr) supplies each function the source
// calls and does not define. 0, or -1 with the missing name in err.
static int rcc_link(uint8_t *dst, uint32_t base, int (*resolve)(const char *, uint32_t *),
                    char *err, int errlen) {
    int pool_sz = rcc_pool_size();
    memset(dst, 0, (size_t)rcc_image_size());
    for (int i = 0; i < n_lits; i++) {
        uint32_t val = 0;
        if (lit_types[i] == L_STR) val = base + (uint32_t)(rcc_rodata_off() + lit_vals[i]);
        else if (lit_types[i] == L_BSS) val = base + (uint32_t)(rcc_bss_off() + lit_vals[i]);
        else if (func_addrs[lit_vals[i]] >= 0) val = base + (uint32_t)(pool_sz + func_addrs[lit_vals[i]]);
        else if (resolve == NULL || !resolve(rcc_func_name(lit_vals[i]), &val)) {
            if (err != NULL && errlen > 0)
                snprintf(err, errlen, "undefined function: %s", rcc_func_name(lit_vals[i]));
            return -1;
        }
        put32(dst + i * 4, val);
    }
    // point each pair at its target, now the distances are known: the
    // address itself if it is in the image, else the pool slot holding it
    for (int i = 0; i < n_patches; i++) {
        int off = patch_offs[i], lit = patch_lits[i], val = lit_vals[lit], at = lit * 4, in = 1;
        if (lit_types[lit] == L_STR) at = rcc_rodata_off() + val;
        else if (lit_types[lit] == L_BSS) at = rcc_bss_off() + val;
        else if (func_addrs[val] >= 0) at = pool_sz + func_addrs[val];
        else in = 0;
        int delta = at - (pool_sz + off);
        uint32_t hi = ((uint32_t)delta + 0x800u) >> 12;
        uint32_t lo = (uint32_t)delta - (hi << 12);
        uint32_t second = get32(code_data + off + 4);
        if (in) second = (second & ~0x707fu) | 0x13; // lw -> addi
        put32(code_data + off, (get32(code_data + off) & 0xfffu) | ((hi & 0xfffff) << 12));
        put32(code_data + off + 4, (second & 0xfffffu) | ((lo & 0xfff) << 20));
    }
    memcpy(dst + pool_sz, code_data, (size_t)code_size);
    memcpy(dst + rcc_rodata_off(), rodata, (size_t)rodata_sz);
    return 0;
}
