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
//   - main() is not required: every function defined is an export
//
// What it still is NOT: no floats, structs, break/continue, switch,
// initialised globals, unsigned, preprocessor; && and || evaluate BOTH
// sides; postfix ++ is a statement, not an expression. Integers are 32-bit
// and signed, >> is arithmetic.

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
static int expr_type;
static int *lit_vals; static int *lit_types; static int n_lits;
static int *patch_offs; static int *patch_lits; static int n_patches;
static int frame_max; static int prologue_off; static int n_epi;
static int epi_offs[MAX_EPI];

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
    free(var_name_off); free(var_offsets); free(var_types);
    free(lit_vals); free(lit_types); free(patch_offs); free(patch_lits);
    code_data = NULL; rodata = NULL; name_buf = NULL;
    func_name_off = NULL; func_addrs = NULL;
    var_name_off = NULL; var_offsets = NULL; var_types = NULL;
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

// --- Code Emitter (RV32IM + the two compressed sp-relative word moves) ---
static void emit32(uint32_t v) {
    if (code_size + 4 > RCC_CODE_CAP) rcc_fail("program too big");
    put32(code_data + code_size, v); code_size += 4;
}
static void emit16(uint32_t v) {
    if (code_size + 2 > RCC_CODE_CAP) rcc_fail("program too big");
    put16(code_data + code_size, v); code_size += 2;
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
static int sp_word(int base, int off) { return base == SP && (off & 3) == 0 && off >= 0 && off < 256; }
static void emit_lw(int rd, int base, int off) {
    if (sp_word(base, off)) emit16(0x4002u | ((uint32_t)rd<<7) | ((((uint32_t)off>>5)&1)<<12) | ((((uint32_t)off>>2)&7)<<4) | ((((uint32_t)off>>6)&3)<<2)); // c.lwsp
    else emit_i(off, base, 2, rd, 3);
}
static void emit_s(int rs2, int base, int off, int f3) {
    emit32(((((uint32_t)off>>5)&0x7f)<<25)|((uint32_t)rs2<<20)|((uint32_t)base<<15)|((uint32_t)f3<<12)|(((uint32_t)off&0x1f)<<7)|0x23);
}
static void emit_sw(int rs2, int base, int off) {
    if (sp_word(base, off)) emit16(0xC002u | ((uint32_t)rs2<<2) | ((((uint32_t)off>>2)&0xf)<<9) | ((((uint32_t)off>>6)&3)<<7)); // c.swsp
    else emit_s(rs2, base, off, 2);
}
// Load/store one ELEMENT of the type: byte (lbu/sb), short (lh/sh), int.
static void emit_load(int ty, int rd, int base, int off) {
    if (ty & TF_BYTE) emit_i(off, base, 4, rd, 3);
    else if (ty & TF_SHORT) emit_i(off, base, 1, rd, 3);
    else emit_lw(rd, base, off);
}
static void emit_store(int ty, int rs2, int base, int off) {
    if (ty & TF_BYTE) emit_s(rs2, base, off, 0);
    else if (ty & TF_SHORT) emit_s(rs2, base, off, 1);
    else emit_sw(rs2, base, off);
}
static void emit_li(int rd, int v) {
    if (v >= -2048 && v < 2048) emit_addi(rd, ZERO, v);
    else {
        uint32_t hi = ((uint32_t)v + 0x800u) >> 12;
        emit32(((hi&0xfffff)<<12)|((uint32_t)rd<<7)|0x37);
        emit_addi(rd, rd, (int)((uint32_t)v - (hi<<12)));
    }
}
static void emit_ret(void) { emit_i(0, RA, 0, ZERO, 0x67); }
static void emit_beqz(int rs, int off) { emit32(enc_b(off, ZERO, rs, 0)); }
static void emit_j(int off) { emit32(enc_j(off, ZERO)); }

static void patch(int addr, int is_j) {
    int off = code_size - addr;
    put32(code_data + addr, get32(code_data + addr) | (is_j ? enc_j(off, ZERO) : enc_b(off, 0, 0, 0)));
}
static void patch_frame(int addr, int imm) {
    put32(code_data + addr, get32(code_data + addr) | (((uint32_t)imm & 0xfff) << 20));
}

static void push(void) {
    if (locals + esp >= MAXFRAME) rcc_fail("expression too deep");
    emit_sw(A0, SP, locals + esp); esp += 4;
    if (locals + esp > frame_max) frame_max = locals + esp;
}
static void pop(int r) { esp -= 4; emit_lw(r, SP, locals + esp); }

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
// rd = pool[lit], pc-relative: auipc rd, hi; lw rd, lo(rd). The immediates
// are filled in by rcc_link, once the pool's size is known.
static void emit_pool_lw(int rd, int lit) {
    if (n_patches >= MAX_PATCHES) rcc_fail("program too big (patches)");
    patch_offs[n_patches] = code_size; patch_lits[n_patches] = lit; ++n_patches;
    emit32(((uint32_t)rd << 7) | 0x17);
    emit_i(0, rd, 2, rd, 3); // always the 4-byte lw: the link patches it
}
static void emit_call(const char *name) {
    emit_pool_lw(T0, get_lit(get_func(name), L_FUNC));
    emit_i(0, T0, 0, RA, 0x67);
}
static void emit_load_str(void) {
    if (rodata_sz + str_len + 1 > RCC_RODATA_CAP) rcc_fail("too many strings");
    emit_pool_lw(A0, get_lit(rodata_sz, L_STR));
    memcpy(rodata + rodata_sz, str_val, (size_t)str_len + 1);
    rodata_sz += str_len + 1;
}

// --- Parser ---
static void parse_expr(int limit);
static void parse_factor(void);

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
static int is_type_tok(int t) { return t == T_INT || t == T_CHAR || t == T_SHORT || t == T_VOID; }
// the element flag (TF_BYTE / TF_SHORT / 0) a type keyword stands for
static int elem_of(int t) { return t == T_CHAR ? TF_BYTE : t == T_SHORT ? TF_SHORT : 0; }
// bytes an array of n such elements takes
static int arr_bytes(int elem, int n) {
    if (n < 0 || n > (1 << 24)) rcc_fail("bad array size");
    return elem & TF_BYTE ? align4(n) : elem & TF_SHORT ? align4(n * 2) : n * 4;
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

static void emit_binop(int op) { // a0 = t0 op a0  (t0 = lhs, a0 = rhs)
    if (op == '+') emit_r(0, A0, T0, 0, A0, 0x33);
    else if (op == '-') emit_r(0x20, A0, T0, 0, A0, 0x33);
    else if (op == '*') emit_r(1, A0, T0, 0, A0, 0x33);
    else if (op == '/') emit_r(1, A0, T0, 4, A0, 0x33);
    else if (op == '%') emit_r(1, A0, T0, 6, A0, 0x33);
    else if (op == '&') emit_r(0, A0, T0, 7, A0, 0x33);
    else if (op == '|') emit_r(0, A0, T0, 6, A0, 0x33);
    else if (op == '^') emit_r(0, A0, T0, 4, A0, 0x33);
    else if (op == T_SHL) emit_r(0, A0, T0, 1, A0, 0x33);
    else if (op == T_SHR) emit_r(0x20, A0, T0, 5, A0, 0x33);
    else if (op == '<') emit_r(0, A0, T0, 2, A0, 0x33);
    else if (op == '>') emit_r(0, T0, A0, 2, A0, 0x33);
    else if (op == T_GE) { emit_r(0, A0, T0, 2, A0, 0x33); emit_i(1, A0, 4, A0, 0x13); }
    else if (op == T_LE) { emit_r(0, T0, A0, 2, A0, 0x33); emit_i(1, A0, 4, A0, 0x13); }
    else if (op == T_EQ) { emit_r(0, A0, T0, 4, A0, 0x33); emit_i(1, A0, 3, A0, 0x13); }
    else if (op == T_NE) { emit_r(0, A0, T0, 4, A0, 0x33); emit_r(0, A0, ZERO, 3, A0, 0x33); }
    else if (op == T_LAND || op == T_LOR) { // 0/1; NOT short-circuit
        emit_r(0, T0, ZERO, 3, T0, 0x33);
        emit_r(0, A0, ZERO, 3, A0, 0x33);
        emit_r(0, A0, T0, op == T_LAND ? 7 : 6, A0, 0x33);
    }
    else rcc_fail("unknown operator");
    expr_type = TY_INT;
}

static int is_scalar_byte(int ty) { return (ty & ~TF_GLOBAL) == TY_BYTE; }

static void load_var_address(int i) {
    if (var_types[i] & TF_GLOBAL) emit_pool_lw(A0, get_lit(var_offsets[i], L_BSS));
    else emit_addi(A0, SP, var_offsets[i]);
}
static void load_var(int i) { // a0 = var (arrays decay to a pointer)
    int ty = var_types[i];
    int sc = is_scalar_byte(ty) ? TF_BYTE : 0;
    if (ty & TF_CONST) { emit_li(A0, var_offsets[i]); expr_type = TY_INT; }
    else if (ty & TF_ARR) { load_var_address(i); expr_type = TF_PTR | (ty & (TF_BYTE | TF_SHORT)); }
    else if (ty & TF_GLOBAL) {
        load_var_address(i);
        emit_load(sc, A0, A0, 0);
        expr_type = ty & ~TF_GLOBAL;
    } else {
        emit_load(sc, A0, SP, var_offsets[i]);
        expr_type = ty;
    }
}
static void store_var(int i) { // var = a0 (clobbers t0 for a global)
    int ty = var_types[i];
    int sc = is_scalar_byte(ty) ? TF_BYTE : 0;
    if (ty & (TF_CONST | TF_ARR)) rcc_fail("cannot assign to %s", name_buf + var_name_off[i]);
    if (ty & TF_GLOBAL) {
        emit_pool_lw(T0, get_lit(var_offsets[i], L_BSS));
        emit_store(sc, A0, T0, 0);
    } else emit_store(sc, A0, SP, var_offsets[i]);
}

static void parse_index(int base_type) { // a0 = a0 + index (scaled); '[' current
    next(); push();
    parse_expr(1); expect(']');
    if (base_type & TF_SHORT) emit_i(1, A0, 1, A0, 0x13);
    else if (!(base_type & TF_BYTE)) emit_i(2, A0, 1, A0, 0x13);
    pop(T0); emit_r(0, A0, T0, 0, A0, 0x33);
}

static void parse_call(const char *name) {
    int arg_cnt = 0; next();
    if (token != ')') {
        parse_expr(1); push(); ++arg_cnt;
        while (token == ',') { next(); parse_expr(1); push(); ++arg_cnt; }
        if (arg_cnt > 6) rcc_fail("more than 6 arguments");
        while (arg_cnt > 0) { --arg_cnt; pop(A0 + arg_cnt); }
    }
    expect(')'); emit_call(name);
}

static void parse_factor(void) { // result in a0
    if (token == T_INC || token == T_DEC) { // prefix ++/--
        int diff = (token == T_INC) ? 1 : -1; next();
        char name[64]; strcpy(name, str_val); expect(T_IDENT);
        int i = need_var(name);
        load_var(i); emit_addi(A0, A0, diff); store_var(i);
        expr_type = TY_INT;
    }
    else if (token == '!' || token == '~' || token == '-') {
        int op = token; next(); parse_factor();
        if (op == '-') emit_r(0x20, A0, ZERO, 0, A0, 0x33);
        else if (op == '~') emit_i(-1, A0, 4, A0, 0x13);
        else emit_i(1, A0, 3, A0, 0x13);
        expr_type = TY_INT;
    }
    else if (token == T_NUM) { emit_li(A0, num_val); expr_type = TY_INT; next(); }
    else if (token == T_STR) { emit_load_str(); expr_type = TY_BYTEPTR; next(); }
    else if (token == '*') {
        next(); parse_factor(); int pt = expr_type;
        emit_load(pt, A0, A0, 0);
        expr_type = pt & TF_BYTE ? TY_BYTE : TY_INT;
    }
    else if (token == '&') {
        next(); char name[64]; strcpy(name, str_val); expect(T_IDENT);
        int i = need_var(name);
        if (var_types[i] & TF_CONST) rcc_fail("cannot take the address of a constant");
        load_var_address(i);
        if (token == '[') { // &arr[i]
            int bt = TF_PTR | (var_types[i] & (TF_BYTE | TF_SHORT));
            if (!(var_types[i] & TF_ARR)) { load_var(i); bt = expr_type; }
            parse_index(bt); expr_type = bt;
        } else expr_type = TF_PTR | (var_types[i] & (TF_BYTE | TF_SHORT));
    }
    else if (token == T_IDENT) {
        char name[64]; strcpy(name, str_val); next();
        if (token == '(') { parse_call(name); expr_type = TY_INT; }
        else {
            int i = need_var(name);
            load_var(i);
            if (token == '[') {
                int bt = expr_type;
                if (!(bt & (TF_PTR | TF_ARR))) rcc_fail("%s is not an array or pointer", name);
                parse_index(bt);
                emit_load(bt, A0, A0, 0);
                expr_type = bt & TF_BYTE ? TY_BYTE : TY_INT;
            }
            if (token == T_INC || token == T_DEC)
                rcc_fail("postfix ++/-- only as a statement; use ++%s", name);
        }
    }
    else if (token == '(') {
        next();
        if (is_type_tok(token)) { // a cast
            int elem = elem_of(token); next();
            int is_ptr = 0; while (token == '*') { is_ptr = 1; next(); }
            expect(')'); parse_factor();
            expr_type = is_ptr ? (TF_PTR | elem) : TY_INT;
        } else { parse_expr(1); expect(')'); }
    }
    else unsupported("expected an expression");
}

static void parse_expr(int limit) {
    parse_factor();
    while (get_prec(token) >= limit) {
        int op = token; next();
        if (op == '?') {
            int p1 = code_size; emit_beqz(A0, 0);
            parse_expr(2);
            int p2 = code_size; emit_j(0);
            expect(':'); patch(p1, 0);
            parse_expr(1);
            patch(p2, 1);
        } else {
            push(); parse_expr(get_prec(op) + 1);
            pop(T0); emit_binop(op);
        }
    }
}

static void emit_epilogue(void) {
    emit_lw(RA, SP, 0);
    if (n_epi >= MAX_EPI) rcc_fail("too many returns in one function");
    epi_offs[n_epi] = code_size; ++n_epi;
    emit_addi(SP, SP, 0); emit_ret();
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

static int new_var(const char *name) {
    if (n_vars >= MAX_VARS) rcc_fail("too many variables");
    var_name_off[n_vars] = add_name(name);
    ++n_vars;
    return n_vars - 1;
}

// `a op= e` and `a++` with the ADDRESS of a already pushed and its type
// known: a0 = *addr; a0 = a0 op e; *addr = a0.
static void elem_update(int bt) {
    emit_lw(A0, SP, locals + esp - 4);       // a0 = the address just pushed
    emit_load(bt, A0, A0, 0);
    if (token == T_INC || token == T_DEC) {
        emit_addi(A0, A0, token == T_INC ? 1 : -1); next();
    } else {
        int op = assign_op; next();
        push(); parse_expr(1); pop(T0); emit_binop(op);
    }
    pop(T0); emit_store(bt, A0, T0, 0);
}

static void parse_stmt(void) {
    esp = 0;
    if (token == T_WHILE) {
        next(); int loop_start = code_size;
        expect('('); parse_expr(1); expect(')');
        int exit_patch = code_size; emit_beqz(A0, 0);
        parse_stmt();
        emit_j(loop_start - code_size);
        patch(exit_patch, 0);
    } else if (token == T_FOR) {
        // init; Lcond: cond, beqz exit, j Lbody; Lstep: step, j Lcond;
        // Lbody: body, j Lstep; exit:   -- one pass, so the step is
        // emitted before the body and jumped over.
        next(); expect('(');
        if (token == ';') next(); else parse_stmt();
        int l_cond = code_size;
        if (token == ';') emit_li(A0, 1); else parse_expr(1);
        expect(';');
        int exit_patch = code_size; emit_beqz(A0, 0);
        int body_patch = code_size; emit_j(0);
        int l_step = code_size;
        if (token == ')') next();
        else { stmt_term = ')'; parse_stmt(); stmt_term = ';'; }
        emit_j(l_cond - code_size);
        patch(body_patch, 1);
        parse_stmt();
        emit_j(l_step - code_size);
        patch(exit_patch, 0);
    } else if (token == T_IF) {
        next(); expect('('); parse_expr(1); expect(')');
        int p1 = code_size; emit_beqz(A0, 0);
        parse_stmt();
        if (token == T_ELSE) {
            int p2 = code_size; emit_j(0);
            patch(p1, 0); next(); parse_stmt(); patch(p2, 1);
        } else patch(p1, 0);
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
                locals += 4;
                if (token == '=') { next(); parse_expr(1); }
                else emit_li(A0, 0); // an uninitialised local is zero here
                store_var(v);
            }
            if (locals >= MAXFRAME) rcc_fail("too many locals (a big array wants to be static)");
            if (locals > frame_max) frame_max = locals;
            if (token != ',') break;
            next();
        }
        expect(stmt_term);
    } else if (token == T_RETURN) {
        next();
        if (token != ';') parse_expr(1); else emit_li(A0, 0);
        emit_epilogue(); expect(';');
    } else if (token == '{') {
        next(); while (token != '}' && token != T_EOF) parse_stmt(); expect('}');
    } else if (token == ';') {
        next();
    } else if (token == T_IDENT) {
        char name[64]; strcpy(name, str_val); next();
        if (token == '(') { parse_call(name); expect(stmt_term); }
        else {
            int i = need_var(name);
            if (token == '[') { // arr[idx] = e;  arr[idx] += e;  arr[idx]++;
                load_var(i);
                int bt = expr_type;
                if (!(bt & (TF_PTR | TF_ARR))) rcc_fail("%s is not an array or pointer", name);
                parse_index(bt); push();
                if (token == T_ASSIGN_OP || token == T_INC || token == T_DEC) elem_update(bt);
                else {
                    expect('='); parse_expr(1);
                    pop(T0); emit_store(bt, A0, T0, 0);
                }
            } else if (token == T_INC || token == T_DEC) { // x++;
                load_var(i); emit_addi(A0, A0, token == T_INC ? 1 : -1); next();
                store_var(i);
            } else if (token == T_ASSIGN_OP) { // x += e;
                int op = assign_op; next();
                load_var(i); push(); parse_expr(1); pop(T0); emit_binop(op);
                store_var(i);
            } else { // x = e;
                expect('='); parse_expr(1);
                store_var(i);
            }
            expect(stmt_term);
        }
    } else if (token == '*') { // *ptr = e;  *ptr += e;
        next(); parse_factor();
        int pt = expr_type;
        push();
        if (token == T_ASSIGN_OP || token == T_INC || token == T_DEC) elem_update(pt);
        else {
            expect('='); parse_expr(1);
            pop(T0); emit_store(pt, A0, T0, 0);
        }
        expect(stmt_term);
    } else { parse_expr(1); expect(stmt_term); }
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

    expect('('); n_vars = n_globals; locals = 4; int n_args = 0;
    frame_max = 4; n_epi = 0;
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
            var_offsets[v] = locals;
            // a char/short PARAMETER that is not a pointer is an int
            var_types[v] = ptr_count >= 2 ? TY_INTPTR : ptr_count ? (TF_PTR | pelem) : TY_INT;
            locals += 4; ++n_args;
        }
        if (token == ',') next();
    }
    expect(')');
    if (token == ';') { next(); get_func(name); n_vars = n_globals; return; } // prototype
    if (n_args > 6) rcc_fail("more than 6 parameters");
    if (locals > frame_max) frame_max = locals;
    int f = get_func(name);
    if (func_addrs[f] >= 0) rcc_fail("function defined twice: %s", name);
    func_addrs[f] = code_size;
    prologue_off = code_size; emit_addi(SP, SP, 0); emit_sw(RA, SP, 0);
    int first = n_vars - n_args;
    for (int j = 0; j < n_args; j++) emit_sw(A0 + j, SP, var_offsets[first + j]);
    expect('{');
    while (token != '}' && token != T_EOF) parse_stmt();
    expect('}');
    emit_li(A0, 0); emit_epilogue(); // implicit return 0
    int fsz = (frame_max + 15) & ~15;
    patch_frame(prologue_off, -fsz);
    for (int k = 0; k < n_epi; k++) patch_frame(epi_offs[k], fsz);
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
    var_types = malloc(sizeof(int) * MAX_VARS);
    lit_vals = malloc(sizeof(int) * MAX_LITS); lit_types = malloc(sizeof(int) * MAX_LITS);
    patch_offs = malloc(sizeof(int) * MAX_PATCHES); patch_lits = malloc(sizeof(int) * MAX_PATCHES);
    if (!code_data || !rodata || !name_buf || !func_name_off || !func_addrs || !var_name_off ||
            !var_offsets || !var_types || !lit_vals || !lit_types || !patch_offs || !patch_lits) {
        rcc_free();
        if (err != NULL && errlen > 0) snprintf(err, errlen, "out of memory");
        return -1;
    }
    if (setjmp(rcc_jmp)) { rcc_free(); return -1; }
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
    // point each auipc+lw pair at its slot, now the distances are known
    for (int i = 0; i < n_patches; i++) {
        int off = patch_offs[i];
        int delta = patch_lits[i] * 4 - (pool_sz + off);
        uint32_t hi = ((uint32_t)delta + 0x800u) >> 12;
        uint32_t lo = (uint32_t)delta - (hi << 12);
        put32(code_data + off, (get32(code_data + off) & 0xfffu) | ((hi & 0xfffff) << 12));
        put32(code_data + off + 4, (get32(code_data + off + 4) & 0xfffffu) | ((lo & 0xfff) << 20));
    }
    memcpy(dst + pool_sz, code_data, (size_t)code_size);
    memcpy(dst + rcc_rodata_off(), rodata, (size_t)rodata_sz);
    return 0;
}
