/* c_fire -- a fragment shader, per pixel, in C.
 *
 * A port of the classic Shadertoy fire: simplex-ish value noise, four
 * octaves of fbm, a bump-mapped distortion pass, and a gradient ramp into
 * an orange/red palette. It exists to answer "how fast can this machine
 * draw procedurally", so it reports what it cost and lets the caller pick
 * the resolution.
 *
 * WHERE THIS LIVES IS THE POINT. surfer's rule is no per-pixel loops in
 * ITS frame path; this is an output stage that writes a surfer Image and
 * hands it over, exactly the shape drivers/nes.c already has for an
 * emulator's PPU. A shader is not something a non-Tulip user of surfer
 * would want in the library, so it is tulip2's.
 *
 * WHAT IT COSTS, measured on the P4X (400 MHz, RV32 with an FPU) -- and
 * the shape of it is the useful part rather than any one number:
 *
 *   * the shader is ~16 noise evaluations per pixel: fbm is four octaves,
 *     bumpMap calls fbm three times (the point and two neighbours), and
 *     the fire layer calls it once more.
 *   * so the cost is per PIXEL and the picture is SCALED UP by the
 *     sprite, which on the P4 is the PPA's hardware scaler and free. A
 *     quarter-size render is a sixteenth of the work.
 *
 * WHAT THE SILICON CAN AND CANNOT HELP WITH -- asked once, so answered
 * here rather than re-derived. Read out of IDF v5.5.3's soc_caps and
 * driver headers for esp32p4:
 *
 *   * NO NEURAL ACCELERATOR. Nothing in soc_caps matches NPU, neural or
 *     AI. The P4 has no inference engine to borrow.
 *   * the PPA does exactly three things -- SCALE-ROTATE-MIRROR, BLEND
 *     and FILL. No programmable per-pixel stage, so it cannot evaluate
 *     noise. It IS already earning its keep here: the upscale from the
 *     render size to the window is a PPA SRM and costs the CPU nothing,
 *     which is the whole reason rendering small works.
 *   * the ISP is a fixed CAMERA pipeline fed from CSI/DVP -- demosaic,
 *     black level, lens shading, auto exposure/focus/white balance,
 *     colour correction matrix, gamma, sharpen. Fixed function, sensor
 *     side, not a memory-to-memory compute engine. It cannot run this.
 *   * SOC_SIMD_INSTRUCTION_SUPPORTED and SOC_CPU_HAS_PIE are both 1, and
 *     that is the interesting one: the core has Espressif's PIE vector
 *     unit, 128-bit (SOC_SIMD_PREFERRED_DATA_ALIGNMENT is 16 bytes), and
 *     it is why the march string carries `xespv`.
 *
 * AND THE VECTOR UNIT IS INTEGER-ONLY. All 360 of its instructions are
 * s8/u8/s16/u16/s32 -- multiplies, MACs, complex multiplies, an FFT
 * helper set -- and not one is float. Which turns the fixed-point
 * question in c_fire.bench on its head: SCALAR fixed point loses to
 * scalar float here (5.0 cycles against 1.9, measured), but the only
 * road to SIMD on this chip is integer, so a VECTORISED fixed-point
 * shader is the one shape that could go several times faster. Eight
 * int16 lanes at once against one float at a time.
 *
 * Untried, and not cheap: gcc will not auto-vectorise into PIE, and the
 * toolchain ships no intrinsics for it, so it means hand-written
 * assembly and a numeric redesign (Q8.8 or Q4.12 through the h^4 term
 * and the dot products, which is where the precision would bite).
 *
 * THE HASH IS NOT THE ORIGINAL'S, and that is the one deliberate
 * departure. The GLSL hashes with sin(), which costs two transcendentals
 * per hash and three hashes per noise -- six sin() calls per noise
 * evaluation, ~5.5 million a frame at full size, which is hopeless on a
 * CPU. An integer bit-mixer gives the same character of randomness for a
 * handful of ALU ops. Everything else -- the skew constants, the octave
 * weights, the matrix, the gradient, the colour ramp -- is the original's.
 */
#include <math.h>
#include <stdint.h>
#include <string.h>

#include "lazy_mem.h"
#include "py/obj.h"
#include "py/mphal.h"
#include "py/runtime.h"

/* ---- the target ------------------------------------------------------
 *
 * Duck-typed on the five names a surfer Image exposes, drivers/nes.c's
 * rule and for its reason: anything with a buffer, a size, a stride and a
 * format is a valid destination, including a test harness's stand-in. */
typedef struct {
    uint16_t *px;
    int       w, h;
    int       stride;      /* BYTES per row, not pixels */
} fire_target;

static int img_int(mp_obj_t img, qstr name)
{
    return mp_obj_get_int(mp_load_attr(img, name));
}

static fire_target target_arg(mp_obj_t img_in)
{
    mp_buffer_info_t buf;
    mp_get_buffer_raise(img_in, &buf, MP_BUFFER_WRITE);

    fire_target t;
    t.w      = img_int(img_in, MP_QSTR_w);
    t.h      = img_int(img_in, MP_QSTR_h);
    t.stride = img_int(img_in, MP_QSTR_stride);
    t.px     = (uint16_t *)buf.buf;

    if (t.w <= 0 || t.h <= 0 || t.stride < t.w * 2 ||
        (size_t)t.stride * t.h > buf.len)
        mp_raise_ValueError(MP_ERROR_TEXT("image too small for its size"));
    return t;
}

/* ---- noise -----------------------------------------------------------
 *
 * The GLSL's hash returns a gradient in [-1,1]^2 per lattice point. This
 * is the same contract from an integer mixer: two floats, deterministic
 * in the lattice coordinates, no transcendentals. */
static inline void hash2(int32_t ix, int32_t iy, float *ox, float *oy)
{
    uint32_t h = (uint32_t)ix * 374761393u + (uint32_t)iy * 668265263u;
    h = (h ^ (h >> 13)) * 1274126177u;
    h ^= h >> 16;
    /* two independent halves, each mapped to [-1, 1) */
    *ox = (float)(int32_t)(h & 0xffffu) * (1.0f / 32768.0f) - 1.0f;
    *oy = (float)(int32_t)(h >> 16)     * (1.0f / 32768.0f) - 1.0f;
}

#define K1 0.366025404f      /* (sqrt(3)-1)/2 */
#define K2 0.211324865f      /* (3-sqrt(3))/6 */

static inline float ffloor(float v)
{
    /* the coordinates here are small and positive-ish; a cast plus a
     * correction beats calling floorf per octave per pixel */
    int32_t i = (int32_t)v;
    return (float)(v < (float)i ? i - 1 : i);
}

static float noise2(float px, float py)
{
    float s  = (px + py) * K1;
    float ix = ffloor(px + s), iy = ffloor(py + s);

    float t  = (ix + iy) * K2;
    float ax = px - ix + t,  ay = py - iy + t;

    /* step(a.yx, a.xy): which triangle of the simplex we are in */
    float ox = (ay <= ax) ? 1.0f : 0.0f;
    float oy = (ax <= ay) ? 1.0f : 0.0f;
    if (ox == 1.0f && oy == 1.0f) oy = 0.0f;   /* the diagonal, once */

    float bx = ax - ox + K2,        by = ay - oy + K2;
    float cx = ax - 1.0f + 2.0f * K2, cy = ay - 1.0f + 2.0f * K2;

    float ha = 0.5f - (ax * ax + ay * ay);
    float hb = 0.5f - (bx * bx + by * by);
    float hc = 0.5f - (cx * cx + cy * cy);
    if (ha < 0.0f) ha = 0.0f;
    if (hb < 0.0f) hb = 0.0f;
    if (hc < 0.0f) hc = 0.0f;
    ha *= ha; ha *= ha;      /* h^4 */
    hb *= hb; hb *= hb;
    hc *= hc; hc *= hc;

    int32_t i0 = (int32_t)ix, j0 = (int32_t)iy;
    float gx, gy, n = 0.0f;
    hash2(i0, j0, &gx, &gy);                       n += ha * (ax * gx + ay * gy);
    hash2(i0 + (int32_t)ox, j0 + (int32_t)oy, &gx, &gy);
                                                   n += hb * (bx * gx + by * gy);
    hash2(i0 + 1, j0 + 1, &gx, &gy);               n += hc * (cx * gx + cy * gy);
    return 70.0f * n;
}

/* Four octaves through the original's rotation matrix, remapped to
 * [0,1] the way the GLSL does. */
static float fbm(float px, float py)
{
    float f = 0.5000f * noise2(px, py);
    float nx = 1.6f * px + 1.2f * py, ny = -1.2f * px + 1.6f * py;
    f += 0.2500f * noise2(nx, ny);
    px = 1.6f * nx + 1.2f * ny; py = -1.2f * nx + 1.6f * ny;
    f += 0.1250f * noise2(px, py);
    nx = 1.6f * px + 1.2f * py; ny = -1.2f * px + 1.6f * py;
    f += 0.0625f * noise2(nx, ny);
    return 0.5f + 0.5f * f;
}

#define NORMAL_STRENGTH     40.0f
#define DISTORTION_STRENGTH 0.1f

static inline uint16_t rgb565f(float r, float g, float b)
{
    if (r > 1.0f) r = 1.0f;
    if (g > 1.0f) g = 1.0f;
    if (b > 1.0f) b = 1.0f;
    if (r < 0.0f) r = 0.0f;
    if (g < 0.0f) g = 0.0f;
    if (b < 0.0f) b = 0.0f;
    uint32_t R = (uint32_t)(r * 31.0f + 0.5f);
    uint32_t G = (uint32_t)(g * 63.0f + 0.5f);
    uint32_t B = (uint32_t)(b * 31.0f + 0.5f);
    return (uint16_t)((R << 11) | (G << 5) | B);
}

/* c_fire.render(img, t, bump=True) -> microseconds
 *
 * `t` is seconds; the two movement vectors of the original scroll with
 * it. `bump` turns off the distortion pass, which is THREE of the four
 * fbm calls -- the honest way to see what the effect costs rather than
 * guessing, and the first thing to drop when a frame has to fit. */
static mp_obj_t c_fire_render(size_t n_args, const mp_obj_t *args)
{
    fire_target t = target_arg(args[0]);
    float time = (float)mp_obj_get_float(args[1]);
    bool bump = n_args < 3 || mp_obj_is_true(args[2]);

    uint32_t t0 = (uint32_t)mp_hal_ticks_us();

    const float inv_w = 1.0f / (float)t.w, inv_h = 1.0f / (float)t.h;
    /* iResolution-relative neighbour step, as in the original's bumpMap */
    const float sx = inv_w, sy = inv_h;
    const float dmx = -0.01f * time, dmy = -0.3f * time;   /* distortion */
    const float fmx = -0.01f * time, fmy = -0.5f * time;   /* fire */

    for (int y = 0; y < t.h; y++) {
        uint16_t *row = (uint16_t *)((uint8_t *)t.px + (size_t)y * t.stride);
        float v = (float)y * inv_h;
        for (int x = 0; x < t.w; x++) {
            float u = (float)x * inv_w;

            float ux = u, uy = v;
            if (bump) {
                /* bumpMap(uv * vec2(1.0, 0.3) + distortionMovement * t) */
                float bx = u * 1.0f + dmx, by = v * 0.3f + dmy;
                float p  = fbm(bx, by);
                float h1 = fbm(bx + sx, by);
                float v1 = fbm(bx, by + sy);
                float nx = (p - h1) * NORMAL_STRENGTH + 0.5f;
                float ny = (p - v1) * NORMAL_STRENGTH + 0.5f;
                float dx = (nx - 0.5f) * DISTORTION_STRENGTH;
                float dy = (ny - 0.5f) * DISTORTION_STRENGTH;
                if (dx >  1.0f) dx =  1.0f;
                if (dx < -1.0f) dx = -1.0f;
                if (dy >  1.0f) dy =  1.0f;
                if (dy < -1.0f) dy = -1.0f;
                ux += dx; uy += dy;
            }

            float n = fbm(8.0f * (ux * 1.0f + fmx), 8.0f * (uy * 0.5f + fmy));

            /* gradient = pow(1.0 - uv.y, 2.0) * 5.0 -- and uv.y is 0 at the
             * TOP in GLSL's convention, so the flames climb from the bottom
             * of the image, which is where a row index of h-1 is. */
            float g = 1.0f - (1.0f - v);
            g = g * g * 5.0f;
            float f = n * g;

            float n3 = n * n * n;
            row[x] = rgb565f(f * 2.0f * n, f * 2.0f * n3, f * n3 * n);
        }
    }

    /* Publishing is OURS -- we wrote the pixels, and on the P4 they sit in
     * cache while the PPA reads physical memory. drivers/nes.c's rule: the
     * flush belongs to whoever wrote, the damage to whoever owns the node. */
    mp_obj_t m[2];
    mp_load_method(args[0], MP_QSTR_flush, m);
    mp_call_method_n_kw(0, 0, m);

    return mp_obj_new_int_from_uint((uint32_t)mp_hal_ticks_us() - t0);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_fire_render_obj, 2, 3,
                                           c_fire_render);

/* c_fire.bench(n) -> (float_lat, float_tput, int_lat, int_tput, div, sqrt)
 * nanoseconds per operation.
 *
 * "Is the FPU any good on this thing, or would fixed point be quicker?"
 * is a question about the CORE, not about the shader, and the shader is
 * too big to answer it -- a thousand ops a pixel hides which ops cost.
 *
 * LATENCY AND THROUGHPUT SEPARATELY, because they are different numbers
 * and shader code lives between them: a serial chain (each op waiting on
 * the last) measures latency, four independent chains measure how many
 * can be in flight. A core whose FP latency is 4 cycles but which
 * retires one per cycle looks terrible on the first and fine on the
 * second, and real code with any ILP gets the second.
 *
 * MEASURED ON THE P4X (400 MHz), ns per op and cycles:
 *
 *   float mul-add          serial 14.4 (5.8 cy)   4-way  4.6 (1.9 cy)
 *   Q16.16, 64-bit mul     serial 24.2 (9.7 cy)   4-way 17.6 (7.0 cy)
 *   Q16.16, 32-bit lossy                          4-way 12.5 (5.0 cy)
 *   float divide                  60.9 (24.3 cy)
 *   sqrtf                        104.0 (41.6 cy)
 *
 * SO FIXED POINT IS NOT THE ANSWER HERE, which is worth writing down
 * because it is the natural next thought when a shader runs slowly. The
 * FPU is pipelined and good: a float multiply-add retires in under two
 * cycles given any instruction-level parallelism, and shader code is
 * full of it. Q16.16 done properly needs the 64-bit product -- mul plus
 * mulh on RV32 -- at 7 cycles; even the lossy 32-bit-only form, which
 * throws away eight bits of each operand and is as fast as fixed point
 * can go, is 5. Float wins every arm, and by 2.6x at best.
 *
 * What IS worth avoiding is on the last two lines: divide and sqrt cost
 * 24 and 42 cycles. The shader has neither in its inner loop -- the
 * reciprocals are hoisted out of the row loops -- and that is the part
 * of "write it carefully" that actually paid.
 *
 * THE BARRIER IS PER-ARCHITECTURE, and it has to be: "+f" is a RISC-V
 * float-register constraint and clang rejects it outright on a desktop,
 * which broke `make mac`. Elsewhere the portable "+r,m" form is used --
 * slightly pessimistic, because a float may spill to memory to satisfy
 * it, but the desktop numbers here are not the ones anything rests on.
 * On the P4 the accurate constraint is kept.
 *
 * `volatile` sinks are NOT enough, which cost a measurement: `a = a*b + c`
 * is an affine recurrence and gcc solves it in closed form, so the loop
 * vanishes and the first run reported 0.01 ns an op. An empty asm barrier
 * on the accumulator each iteration forces it to be materialised and
 * costs no instructions. (FP divide and sqrt were honest even then --
 * nothing closes those.) */
#if defined(__riscv)
#define FLOAT_BARRIER(x) __asm__ volatile("" : "+f"(x))
#define INT_BARRIER(x)   __asm__ volatile("" : "+r"(x))
#else
#define FLOAT_BARRIER(x) __asm__ volatile("" : "+r,m"(x) : : "memory")
#define INT_BARRIER(x)   __asm__ volatile("" : "+r,m"(x) : : "memory")
#endif

static mp_obj_t c_fire_bench(size_t n_args, const mp_obj_t *args)
{
    int n = n_args > 0 ? mp_obj_get_int(args[0]) : 200000;
    if (n < 1000) n = 1000;
    /* WRITTEN AND NEVER READ, on purpose: they exist so the optimiser
     * cannot delete the loops whose results land in them. The esp32
     * build downgrades -Wunused-but-set-variable; emscripten's does not
     * and -Werror stops the build, so say so rather than inventing a
     * read that would itself be measured. */
    static volatile float fsink __attribute__((unused));
    static volatile int32_t isink __attribute__((unused));
    uint32_t t0;
    mp_obj_t out[7];

    /* float, serial: a = a * b + c */
    float a = 1.0001f, b = 0.9999f, c = 0.0001f;
    t0 = (uint32_t)mp_hal_ticks_us();
    for (int i = 0; i < n; i++) { a = a * b + c; FLOAT_BARRIER(a); }
    uint32_t f_lat = (uint32_t)mp_hal_ticks_us() - t0;
    fsink = a;

    /* float, four independent chains */
    float a0 = 1.0001f, a1 = 1.0002f, a2 = 1.0003f, a3 = 1.0004f;
    t0 = (uint32_t)mp_hal_ticks_us();
    for (int i = 0; i < n; i++) {
        a0 = a0 * b + c; a1 = a1 * b + c; a2 = a2 * b + c; a3 = a3 * b + c;
        FLOAT_BARRIER(a0); FLOAT_BARRIER(a1);
        FLOAT_BARRIER(a2); FLOAT_BARRIER(a3);
    }
    uint32_t f_tput = (uint32_t)mp_hal_ticks_us() - t0;
    fsink = a0 + a1 + a2 + a3;

    /* Q16.16, serial: the fixed-point equivalent, a mul plus a shift */
    int32_t x = 65536, y = 65530, z = 7;
    t0 = (uint32_t)mp_hal_ticks_us();
    for (int i = 0; i < n; i++) {
        x = (int32_t)(((int64_t)x * y) >> 16) + z;
        INT_BARRIER(x);
    }
    uint32_t i_lat = (uint32_t)mp_hal_ticks_us() - t0;
    isink = x;

    /* Q16.16, four independent chains */
    int32_t x0 = 65536, x1 = 65537, x2 = 65538, x3 = 65539;
    t0 = (uint32_t)mp_hal_ticks_us();
    for (int i = 0; i < n; i++) {
        x0 = (int32_t)(((int64_t)x0 * y) >> 16) + z;
        x1 = (int32_t)(((int64_t)x1 * y) >> 16) + z;
        x2 = (int32_t)(((int64_t)x2 * y) >> 16) + z;
        x3 = (int32_t)(((int64_t)x3 * y) >> 16) + z;
        INT_BARRIER(x0); INT_BARRIER(x1);
        INT_BARRIER(x2); INT_BARRIER(x3);
    }
    uint32_t i_tput = (uint32_t)mp_hal_ticks_us() - t0;
    isink = x0 + x1 + x2 + x3;

    /* ...and fixed point's BEST case: a 32-bit-only multiply. Q16.16
     * done properly needs the 64-bit product (mul + mulh on RV32), which
     * is what the arm above measures. Halving both operands first keeps
     * it to one `mul` at the cost of eight bits of precision each --
     * the fastest fixed point can possibly go here. */
    int32_t y0 = 65530, w0 = 65536, w1 = 65537, w2 = 65538, w3 = 65539;
    t0 = (uint32_t)mp_hal_ticks_us();
    for (int i = 0; i < n; i++) {
        w0 = ((w0 >> 8) * (y0 >> 8)) + z;
        w1 = ((w1 >> 8) * (y0 >> 8)) + z;
        w2 = ((w2 >> 8) * (y0 >> 8)) + z;
        w3 = ((w3 >> 8) * (y0 >> 8)) + z;
        INT_BARRIER(w0); INT_BARRIER(w1);
        INT_BARRIER(w2); INT_BARRIER(w3);
    }
    uint32_t i_cheap = (uint32_t)mp_hal_ticks_us() - t0;
    isink = w0 + w1 + w2 + w3;

    /* the two the shader would rather avoid either way */
    float d = 3.0f;
    t0 = (uint32_t)mp_hal_ticks_us();
    for (int i = 0; i < n; i++) d = 1.0f + 1.0f / d;
    uint32_t f_div = (uint32_t)mp_hal_ticks_us() - t0;
    fsink = d;

    float q = 2.0f;
    t0 = (uint32_t)mp_hal_ticks_us();
    for (int i = 0; i < n; i++) q = 1.0f + sqrtf(q);
    uint32_t f_sqrt = (uint32_t)mp_hal_ticks_us() - t0;
    fsink = q;

    out[0] = mp_obj_new_float((mp_float_t)f_lat * 1000.0 / n);
    out[1] = mp_obj_new_float((mp_float_t)f_tput * 1000.0 / (n * 4));
    out[2] = mp_obj_new_float((mp_float_t)i_lat * 1000.0 / n);
    out[3] = mp_obj_new_float((mp_float_t)i_tput * 1000.0 / (n * 4));
    out[4] = mp_obj_new_float((mp_float_t)f_div * 1000.0 / n);
    out[5] = mp_obj_new_float((mp_float_t)f_sqrt * 1000.0 / n);
    out[6] = mp_obj_new_float((mp_float_t)i_cheap * 1000.0 / (n * 4));
    return mp_obj_new_tuple(7, out);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_fire_bench_obj, 0, 1,
                                           c_fire_bench);

/* ---- the PIE spike ----------------------------------------------------
 *
 * Device only; see drivers/pie_spike.S for what these are and why they
 * come before any attempt at a vectorised shader. */
#ifdef ESP_PLATFORM
void pie_add_s16(const int16_t *a, const int16_t *b, int16_t *out, int n);
void pie_mul_s16(const int16_t *a, const int16_t *b, int16_t *out);
void pie_madd_s16(const int16_t *a, const int16_t *b, int16_t *acc, int n);
void pie_alu_s16(int n);

/* 16-byte aligned, because esp.vld.128 wants it (soc_caps says the
 * preferred alignment is 16) and an unaligned vector load is the kind of
 * fault that would look like a wrong answer. */
static int16_t *pie_a, *pie_b, *pie_o;     /* 8 * 64 each, at first use */
static void pie_up(void)
{
    if (pie_a)
        return;
    uint8_t *p = tulip_ext_calloc(3 * 1024 + 15);
    if (p == NULL)
        mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("no room for the PIE probe"));
    pie_a = (int16_t *)(((uintptr_t)p + 15) & ~(uintptr_t)15);
    pie_b = pie_a + 8 * 64;
    pie_o = pie_b + 8 * 64;
}

/* c_fire.pie_probe(list_a, list_b) -> list of 8
 *
 * ONE vector multiply, with lanes you chose, handed straight back. The
 * ISA reference does not exist here, so this is how esp.vmul.s16's
 * semantics get established: pick inputs whose products distinguish
 * truncation from saturation and read what came out. */
static mp_obj_t c_fire_pie_probe(mp_obj_t a_in, mp_obj_t b_in)
{
    pie_up();
    for (int i = 0; i < 8; i++) {
        pie_a[i] = (int16_t)mp_obj_get_int(mp_obj_subscr(
            a_in, MP_OBJ_NEW_SMALL_INT(i), MP_OBJ_SENTINEL));
        pie_b[i] = (int16_t)mp_obj_get_int(mp_obj_subscr(
            b_in, MP_OBJ_NEW_SMALL_INT(i), MP_OBJ_SENTINEL));
    }
    pie_mul_s16(pie_a, pie_b, pie_o);
    mp_obj_t out[8];
    for (int i = 0; i < 8; i++)
        out[i] = MP_OBJ_NEW_SMALL_INT(pie_o[i]);
    return mp_obj_new_tuple(8, out);
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_fire_pie_probe_obj, c_fire_pie_probe);

/* c_fire.pie_check() -> True if 8-lane vector add matches scalar
 *
 * The build/ABI/alignment check, on the one instruction whose meaning is
 * not in question. A wrong answer here is not a misread ISA. */
static mp_obj_t c_fire_pie_check(void)
{
    pie_up();
    for (int i = 0; i < 8 * 64; i++) {
        pie_a[i] = (int16_t)(i * 7 - 300);
        pie_b[i] = (int16_t)(1000 - i * 3);
        pie_o[i] = 0;
    }
    pie_add_s16(pie_a, pie_b, pie_o, 64);
    for (int i = 0; i < 8 * 64; i++)
        if (pie_o[i] != (int16_t)(pie_a[i] + pie_b[i]))
            return mp_const_false;
    return mp_const_true;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_fire_pie_check_obj, c_fire_pie_check);

/* c_fire.pie_bench(n) -> (pie_ns_per_lane_op, scalar_float_ns_per_op)
 *
 * The number the whole idea rests on: eight int16 lanes of multiply-add
 * against one float multiply-add, per ELEMENT, so they are comparable. */
static mp_obj_t c_fire_pie_bench(size_t n_args, const mp_obj_t *args)
{
    pie_up();
    int n = n_args > 0 ? mp_obj_get_int(args[0]) : 20000;
    static volatile float fsink;
    uint32_t t0;

    for (int i = 0; i < 8 * 64; i++) {
        pie_a[i] = (int16_t)(i | 1);
        pie_b[i] = (int16_t)(3 + (i & 7));
    }
    /* 64 blocks x 8 lanes = 512 madds per call */
    t0 = (uint32_t)mp_hal_ticks_us();
    for (int r = 0; r < n; r++)
        pie_madd_s16(pie_a, pie_b, pie_o, 64);
    uint32_t pie_us = (uint32_t)mp_hal_ticks_us() - t0;

    float a = 1.0001f, b = 0.9999f, c = 0.0001f;
    t0 = (uint32_t)mp_hal_ticks_us();
    for (int r = 0; r < n; r++)
        for (int i = 0; i < 512; i++) {
            a = a * b + c;
            FLOAT_BARRIER(a);
        }
    uint32_t f_us = (uint32_t)mp_hal_ticks_us() - t0;
    fsink = a;

    /* ALU to ALU: 4 chains x 8 lanes x 2 ops an iteration, against the
     * float arm's 4 chains x 1 lane x 1 op. Per ELEMENT-OP either way. */
    t0 = (uint32_t)mp_hal_ticks_us();
    pie_alu_s16(n * 16);
    uint32_t alu_us = (uint32_t)mp_hal_ticks_us() - t0;

    mp_obj_t out[3] = {
        mp_obj_new_float((mp_float_t)pie_us * 1000.0 / ((double)n * 512.0)),
        mp_obj_new_float((mp_float_t)f_us * 1000.0 / ((double)n * 512.0)),
        mp_obj_new_float((mp_float_t)alu_us * 1000.0 /
                         ((double)n * 16.0 * 32.0 * 2.0)),
    };
    return mp_obj_new_tuple(3, out);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_fire_pie_bench_obj, 0, 1,
                                           c_fire_pie_bench);
#else  /* not ESP_PLATFORM: the vector unit is a P4 thing */
/* Real functions with the right shapes rather than one stub behind
 * casts -- clang rejects a cast between incompatible function types
 * under -Werror, which is the other half of what broke `make mac`. */
static mp_obj_t c_fire_pie_check(void)
{
    mp_raise_NotImplementedError(MP_ERROR_TEXT("PIE is device only"));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_fire_pie_check_obj, c_fire_pie_check);

static mp_obj_t c_fire_pie_probe(mp_obj_t a_in, mp_obj_t b_in)
{
    (void)a_in; (void)b_in;
    mp_raise_NotImplementedError(MP_ERROR_TEXT("PIE is device only"));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_fire_pie_probe_obj, c_fire_pie_probe);

static mp_obj_t c_fire_pie_bench(size_t n_args, const mp_obj_t *args)
{
    (void)n_args; (void)args;
    mp_raise_NotImplementedError(MP_ERROR_TEXT("PIE is device only"));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_fire_pie_bench_obj, 0, 1,
                                           c_fire_pie_bench);
#endif /* ESP_PLATFORM */

static const mp_rom_map_elem_t c_fire_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_fire)},
    {MP_ROM_QSTR(MP_QSTR_render),   MP_ROM_PTR(&c_fire_render_obj)},
    {MP_ROM_QSTR(MP_QSTR_bench),    MP_ROM_PTR(&c_fire_bench_obj)},
    /* the PIE spike. Present on EVERY target so the module surface does
     * not change shape per platform -- and because the QSTR scan does not
     * preprocess with ESP_PLATFORM defined, so names hidden behind it are
     * simply never collected (CLAUDE.md's note on that define). Off the
     * device the bodies raise. */
    {MP_ROM_QSTR(MP_QSTR_pie_probe), MP_ROM_PTR(&c_fire_pie_probe_obj)},
    {MP_ROM_QSTR(MP_QSTR_pie_check), MP_ROM_PTR(&c_fire_pie_check_obj)},
    {MP_ROM_QSTR(MP_QSTR_pie_bench), MP_ROM_PTR(&c_fire_pie_bench_obj)},
};
static MP_DEFINE_CONST_DICT(c_fire_globals, c_fire_globals_table);

const mp_obj_module_t c_fire_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_fire_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_fire, c_fire_module);
