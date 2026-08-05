/* c_shade -- the shader library: generators that write an image, and
 * filters that read one and write another.
 *
 * drivers/nes.c's boundary, drivers/fire.c's shape: the per-pixel loop is
 * tulip5's, because surfer's frame path has none and these are output
 * stages rather than widgets. The fire itself stays in c_fire, which is
 * also where the hardware benches live; everything else is here.
 *
 * TWO ENTRY POINTS, AND THE SPLIT IS THE API'S MAIN DECISION.
 *
 *   render(img, which, t, p0..p3, tint)   f(x, y, t) -> colour
 *   filter(dst, src, which, p0..p3)       f(src, x, y) -> colour
 *
 * A generator needs one buffer; a filter needs two, because it reads
 * neighbours of pixels it is also writing. That is not a detail to hide:
 * two 512x336 images is 688 KB, which on this machine is a real decision
 * for the caller to make rather than something a library should quietly
 * allocate. So filters take both, and the app owns the memory.
 *
 * The knobs are FOUR NORMALISED FLOATS, p0..p3, whatever the shader is.
 * That makes the app data-driven -- a demo declares four names and hands
 * the knob positions straight through -- and it is why there is one
 * entry point per family rather than one per effect.
 *
 * WHAT THINGS COST HERE, since it decides what is worth writing (all
 * measured on the P4X at 512x336 = 172k pixels):
 *
 *   * writing the output ALONE is ~5 ms -- 344 KB at the ~69 MB/s this
 *     board writes PSRAM. That is the floor under every full-screen
 *     effect and it is most of the budget of a 16.6 ms frame.
 *   * AND ALMOST NOTHING HERE GETS NEAR THAT FLOOR, which is the part
 *     worth writing down because the guess was wrong. Measured, one
 *     frame at 512x336: gradient 50 ms, sdf 67, plasma 125, value fBm
 *     208, perlin fBm 260. Only the static (5.5) is at the floor,
 *     because it is the only one whose inner loop is a store and
 *     nothing else. A pixel of plasma is ~290 cycles, not the ~24 the
 *     bandwidth budget would allow -- the arithmetic dominates, and
 *     pack565's clamps and float-to-int conversions are a real part of
 *     it even for the cheap generators.
 *   * so these are meant to be RENDERED SMALL AND SCALED UP. The cost is
 *     per pixel and the scale is the PPA's, i.e. free; a rung down the
 *     ladder is a quarter of the work. The shaders app makes that a knob.
 *   * a FILTER reads as well as writes, so its floor is double, and a
 *     non-separable 3x3 kernel is nine reads a pixel. Everything here is
 *     separable or single-tap for that reason; it is the entry fee, not
 *     an optimisation. Measured: crt 37 ms, feedback 22, grade 39,
 *     sobel 59, blur 146, bloom 183.
 *   * ...and the blur has a rival it cannot beat. surf_image_scale on
 *     the P4 is the PPA, and a downscale-then-upscale is a WIDER blur
 *     than the 5-tap here for 5.0 ms against 146 -- twenty-nine times
 *     quicker, because no CPU touches a pixel. Reach for that first;
 *     this one is the portable fallback and the small-radius case.
 *
 * SMOOTH THINGS ARE DITHERED. RGB565 has 32 levels of red and blue, and
 * a gradient across 512 pixels crosses them in visible bands. A 4x4
 * ordered (Bayer) offset before the quantise costs an add and a table
 * lookup and removes the banding, so every generator with a continuous
 * ramp in it uses it -- plasma, gradients, the noises. The static does
 * not: its values are already random, which is its own dither.
 */
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "py/obj.h"
#include "py/mphal.h"
#include "py/runtime.h"

/* ---- the target ------------------------------------------------------
 * Duck-typed on what a surfer Image exposes, drivers/nes.c's rule. */
typedef struct {
    uint16_t *px;
    int       w, h;
    int       stride;          /* BYTES per row */
} shade_img;

static shade_img img_arg(mp_obj_t o, mp_uint_t flags)
{
    mp_buffer_info_t buf;
    mp_get_buffer_raise(o, &buf, flags);
    shade_img t;
    t.w      = mp_obj_get_int(mp_load_attr(o, MP_QSTR_w));
    t.h      = mp_obj_get_int(mp_load_attr(o, MP_QSTR_h));
    t.stride = mp_obj_get_int(mp_load_attr(o, MP_QSTR_stride));
    t.px     = (uint16_t *)buf.buf;
    if (t.w <= 0 || t.h <= 0 || t.stride < t.w * 2 ||
        (size_t)t.stride * t.h > buf.len)
        mp_raise_ValueError(MP_ERROR_TEXT("image too small for its size"));
    return t;
}

static inline uint16_t *row_of(const shade_img *t, int y)
{
    return (uint16_t *)((uint8_t *)t->px + (size_t)y * t->stride);
}

/* ---- colour ----------------------------------------------------------
 *
 * The 4x4 Bayer matrix, scaled to the gap between two RGB565 levels. Red
 * and blue step by 8/255, green by 4/255, so the dither offset is a
 * fraction of that -- big enough to break a band, small enough to read
 * as texture rather than noise. */
static const uint8_t bayer4[16] = {
     0,  8,  2, 10,
    12,  4, 14,  6,
     3, 11,  1,  9,
    15,  7, 13,  5,
};

static inline uint16_t pack565(float r, float g, float b, int dith)
{
    /* dith is 0..15 from the Bayer matrix; the +0.5 rounds, and the
     * (d-7.5)/16 spreads a level's worth of error over the cell */
    float d = ((float)dith - 7.5f) * (1.0f / 16.0f);
    float rr = r * 31.0f + d, gg = g * 63.0f + d * 2.0f, bb = b * 31.0f + d;
    int R = (int)(rr + 0.5f), G = (int)(gg + 0.5f), B = (int)(bb + 0.5f);
    if (R < 0) R = 0;
    if (R > 31) R = 31;
    if (G < 0) G = 0;
    if (G > 63) G = 63;
    if (B < 0) B = 0;
    if (B > 31) B = 31;
    return (uint16_t)((R << 11) | (G << 5) | B);
}

static inline void unpack565(uint16_t c, int *r, int *g, int *b)
{
    *r = (c >> 11) & 0x1f; *g = (c >> 5) & 0x3f; *b = c & 0x1f;
}

/* ---- noise -----------------------------------------------------------
 *
 * One integer hash serves both noises. The GLSL habit of hashing with
 * sin() costs two transcendentals a call and is hopeless on a CPU; a bit
 * mixer has the same character for a few ALU ops (see c_fire's note). */
static inline uint32_t hashi(int32_t x, int32_t y)
{
    uint32_t h = (uint32_t)x * 374761393u + (uint32_t)y * 668265263u;
    h = (h ^ (h >> 13)) * 1274126177u;
    return h ^ (h >> 16);
}

static inline float hashf(int32_t x, int32_t y)          /* [0,1) */
{
    return (float)(hashi(x, y) >> 8) * (1.0f / 16777216.0f);
}

static inline void hashg(int32_t x, int32_t y, float *gx, float *gy)
{
    uint32_t h = hashi(x, y);
    *gx = (float)(int32_t)(h & 0xffffu) * (1.0f / 32768.0f) - 1.0f;
    *gy = (float)(int32_t)(h >> 16) * (1.0f / 32768.0f) - 1.0f;
}

static inline int ifloorf(float v)
{
    int i = (int)v;
    return v < (float)i ? i - 1 : i;
}

/* VALUE noise: random values at the lattice, smoothstep between them.
 * The cheap one -- four hashes and a bilinear -- and the right default
 * for clouds and terrain where nobody is looking for isotropy. */
static float value_noise(float x, float y)
{
    int ix = ifloorf(x), iy = ifloorf(y);
    float fx = x - (float)ix, fy = y - (float)iy;
    float ux = fx * fx * (3.0f - 2.0f * fx);
    float uy = fy * fy * (3.0f - 2.0f * fy);
    float a = hashf(ix, iy),     b = hashf(ix + 1, iy);
    float c = hashf(ix, iy + 1), d = hashf(ix + 1, iy + 1);
    float ab = a + (b - a) * ux, cd = c + (d - c) * ux;
    return ab + (cd - ab) * uy;                    /* [0,1) */
}

/* PERLIN (gradient) noise: a random GRADIENT at each lattice point,
 * dotted with the offset to it. Costs two more multiplies a corner than
 * value noise and looks better for it -- value noise has its extrema on
 * the lattice, so it shows a faint square grid that gradient noise does
 * not. Quintic fade (6t^5-15t^4+10t^3), which is Perlin's own
 * improvement: its second derivative is zero at the lattice, so octaves
 * stacked on it have no visible creases. */
static float perlin_noise(float x, float y)
{
    int ix = ifloorf(x), iy = ifloorf(y);
    float fx = x - (float)ix, fy = y - (float)iy;
    float ux = fx * fx * fx * (fx * (fx * 6.0f - 15.0f) + 10.0f);
    float uy = fy * fy * fy * (fy * (fy * 6.0f - 15.0f) + 10.0f);

    float gx, gy, n00, n10, n01, n11;
    hashg(ix, iy, &gx, &gy);         n00 = gx * fx + gy * fy;
    hashg(ix + 1, iy, &gx, &gy);     n10 = gx * (fx - 1.0f) + gy * fy;
    hashg(ix, iy + 1, &gx, &gy);     n01 = gx * fx + gy * (fy - 1.0f);
    hashg(ix + 1, iy + 1, &gx, &gy); n11 = gx * (fx - 1.0f) + gy * (fy - 1.0f);

    float a = n00 + (n10 - n00) * ux, b = n01 + (n11 - n01) * ux;
    return 0.5f + 0.5f * (a + (b - a) * uy);        /* ~[0,1] */
}

/* fBm over EITHER noise, and composable on purpose: octave stacking is
 * not part of a noise, it is the layer that makes one look natural, so
 * it takes the basis as an argument. Lacunarity 2, gain 0.5, and the
 * lattice is ROTATED between octaves -- without that the octaves line up
 * on the same axes and the result has a visible weave. */
static float fbm(float x, float y, int octaves, int gradient)
{
    float f = 0.0f, amp = 0.5f, norm = 0.0f;
    for (int o = 0; o < octaves; o++) {
        f += amp * (gradient ? perlin_noise(x, y) : value_noise(x, y));
        norm += amp;
        amp *= 0.5f;
        /* rotate by ~31 degrees and scale by 2 */
        float nx = 1.7f * x + 1.0f * y, ny = -1.0f * x + 1.7f * y;
        x = nx; y = ny;
    }
    return norm > 0.0f ? f / norm : 0.0f;
}

/* ---- a sine table ----------------------------------------------------
 *
 * sinf is 42 cycles on this core (c_fire.bench), and plasma wants four
 * of them per pixel. A 256-entry table with linear interpolation is a
 * handful of ALU ops and nobody can see the difference in a colour ramp.
 */
static float sintab[257];
static int sintab_ready;

static void sintab_init(void)
{
    for (int i = 0; i <= 256; i++)
        sintab[i] = sinf((float)i * (6.2831853f / 256.0f));
    sintab_ready = 1;
}

static inline float fsin(float turns)       /* period 1.0, not 2pi */
{
    float p = turns - (float)ifloorf(turns);
    float f = p * 256.0f;
    int i = (int)f;
    float frac = f - (float)i;
    return sintab[i] + (sintab[i + 1] - sintab[i]) * frac;
}

/* ---- generators ------------------------------------------------------ */

enum {
    GEN_STATIC = 0, GEN_VALUE, GEN_PERLIN, GEN_PLASMA, GEN_GRADIENT,
    GEN_SDF, GEN_COUNT
};

/* television static: one random per CELL, one row built then memcpy'd
 * down. Built for the stores, because that is all it is -- see the tint
 * LUT below and the note at the top about the 5 ms floor. */
static uint16_t tint_lut[256];
static int tint_lut_for = -1;

static void build_tint_lut(uint16_t tint)
{
    uint32_t tr = (tint >> 11) & 0x1f, tg = (tint >> 5) & 0x3f, tb = tint & 0x1f;
    for (uint32_t g = 0; g < 256; g++)
        tint_lut[g] = (uint16_t)((((tr * g) / 255) << 11) |
                                 (((tg * g) / 255) << 5) | ((tb * g) / 255));
    tint_lut_for = tint;
}

static void gen_static(const shade_img *t, uint32_t rng, int cw, int ch,
                       uint16_t tint)
{
    if (cw < 1) cw = 1;
    if (ch < 1) ch = 1;
    if ((int)tint != tint_lut_for)
        build_tint_lut(tint);
    if (!rng) rng = 0x9e3779b9u;

    for (int y = 0; y < t->h; y += ch) {
        uint16_t *row = row_of(t, y);
        for (int x = 0; x < t->w; ) {
            rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
            uint16_t c = tint_lut[rng & 0xff];
            int end = x + cw;
            if (end > t->w) end = t->w;
            for (; x < end; x++)
                row[x] = c;
        }
        int rows = ch;
        if (y + rows > t->h) rows = t->h - y;
        for (int k = 1; k < rows; k++)
            memcpy(row_of(t, y + k), row, (size_t)t->w * 2);
    }
}

/* the two lattice noises, through fbm, tinted and dithered */
static void gen_noise(const shade_img *t, float time, float scale,
                      int octaves, float speed, uint16_t tint, int gradient)
{
    float tr = (float)((tint >> 11) & 0x1f) / 31.0f;
    float tg = (float)((tint >> 5) & 0x3f) / 63.0f;
    float tb = (float)(tint & 0x1f) / 31.0f;
    float zt = time * speed;

    for (int y = 0; y < t->h; y++) {
        uint16_t *row = row_of(t, y);
        const uint8_t *bay = &bayer4[(y & 3) * 4];
        float fy = (float)y * scale + zt;
        for (int x = 0; x < t->w; x++) {
            float v = fbm((float)x * scale, fy, octaves, gradient);
            row[x] = pack565(v * tr, v * tg, v * tb, bay[x & 3]);
        }
    }
}

/* plasma: the demoscene classic, four sines of x, y and their sum. All
 * table lookups, so it is one of the few things here that is genuinely
 * cheap enough to run full-screen at 60. */
static void gen_plasma(const shade_img *t, float time, float scale,
                       float warp, uint16_t tint)
{
    float tr = (float)((tint >> 11) & 0x1f) / 31.0f;
    float tg = (float)((tint >> 5) & 0x3f) / 63.0f;
    float tb = (float)(tint & 0x1f) / 31.0f;

    for (int y = 0; y < t->h; y++) {
        uint16_t *row = row_of(t, y);
        const uint8_t *bay = &bayer4[(y & 3) * 4];
        float fy = (float)y * scale;
        float sy = fsin(fy * 0.5f + time * 0.31f);
        for (int x = 0; x < t->w; x++) {
            float fx = (float)x * scale;
            float v = fsin(fx + time * 0.17f)
                    + sy
                    + fsin((fx + fy) * 0.5f + time * 0.23f)
                    + fsin(warp * (fx * fx + fy * fy) * 0.02f - time * 0.11f);
            v = 0.5f + 0.125f * v;                 /* [-4,4] -> [0,1] */
            /* three phase-shifted ramps of the same value give the
             * classic rolling colour without a palette table */
            float r = 0.5f + 0.5f * fsin(v);
            float g = 0.5f + 0.5f * fsin(v + 0.333f);
            float b = 0.5f + 0.5f * fsin(v + 0.666f);
            row[x] = pack565(r * tr, g * tg, b * tb, bay[x & 3]);
        }
    }
}

/* gradients: linear at an angle, or radial. Two colours, dithered --
 * this is the case that most needs it, since a smooth ramp across 512
 * pixels crosses every one of RGB565's 32 red levels. */
static void gen_gradient(const shade_img *t, float angle, float kind,
                         uint16_t c0, uint16_t c1)
{
    int r0, g0, b0, r1, g1, b1;
    unpack565(c0, &r0, &g0, &b0);
    unpack565(c1, &r1, &g1, &b1);
    float fr0 = (float)r0 / 31.0f, fg0 = (float)g0 / 63.0f, fb0 = (float)b0 / 31.0f;
    float fr1 = (float)r1 / 31.0f, fg1 = (float)g1 / 63.0f, fb1 = (float)b1 / 31.0f;

    float ax = fsin(angle + 0.25f), ay = fsin(angle);     /* cos, sin */
    float cx = (float)t->w * 0.5f, cy = (float)t->h * 0.5f;
    float inv = 1.0f / (float)(t->w > t->h ? t->w : t->h);

    for (int y = 0; y < t->h; y++) {
        uint16_t *row = row_of(t, y);
        const uint8_t *bay = &bayer4[(y & 3) * 4];
        for (int x = 0; x < t->w; x++) {
            float u;
            if (kind < 0.5f) {
                u = 0.5f + ((float)x - cx) * ax * inv + ((float)y - cy) * ay * inv;
            } else {
                float dx = ((float)x - cx) * inv, dy = ((float)y - cy) * inv;
                u = 2.0f * sqrtf(dx * dx + dy * dy);
            }
            if (u < 0.0f) u = 0.0f;
            if (u > 1.0f) u = 1.0f;
            row[x] = pack565(fr0 + (fr1 - fr0) * u,
                             fg0 + (fg1 - fg0) * u,
                             fb0 + (fb1 - fb0) * u, bay[x & 3]);
        }
    }
}

/* signed distance fields: a circle, a box and a rounded box, with the
 * edge antialiased from the distance itself. The point of an SDF is that
 * the shape is exact at any size and the edge is free -- no geometry, no
 * supersampling, just a number per pixel that says how far out you are. */
static void gen_sdf(const shade_img *t, float shape, float size,
                    float round, float soft, uint16_t tint)
{
    float tr = (float)((tint >> 11) & 0x1f) / 31.0f;
    float tg = (float)((tint >> 5) & 0x3f) / 63.0f;
    float tb = (float)(tint & 0x1f) / 31.0f;
    float cx = (float)t->w * 0.5f, cy = (float)t->h * 0.5f;
    float s = (float)(t->w < t->h ? t->w : t->h) * 0.5f * size;
    float edge = 1.0f + soft * 24.0f;         /* pixels of falloff */

    for (int y = 0; y < t->h; y++) {
        uint16_t *row = row_of(t, y);
        const uint8_t *bay = &bayer4[(y & 3) * 4];
        float dy = (float)y - cy;
        for (int x = 0; x < t->w; x++) {
            float dx = (float)x - cx, d;
            if (shape < 0.34f) {                       /* circle */
                d = sqrtf(dx * dx + dy * dy) - s;
            } else {                                   /* (rounded) box */
                float rr = shape < 0.67f ? 0.0f : s * round;
                float qx = fabsf(dx) - (s - rr), qy = fabsf(dy) - (s - rr);
                float mx = qx > 0.0f ? qx : 0.0f, my = qy > 0.0f ? qy : 0.0f;
                float outside = sqrtf(mx * mx + my * my);
                float inside = (qx > qy ? qx : qy);
                d = outside + (inside < 0.0f ? inside : 0.0f) - rr;
            }
            /* inside -> 1, outside -> 0, with `edge` pixels between */
            float a = 0.5f - d / edge;
            if (a < 0.0f) a = 0.0f;
            if (a > 1.0f) a = 1.0f;
            row[x] = pack565(a * tr, a * tg, a * tb, bay[x & 3]);
        }
    }
}

/* ---- filters --------------------------------------------------------- */

enum {
    FIL_BLUR = 0, FIL_BLOOM, FIL_FEEDBACK, FIL_CRT, FIL_GRADE,
    FIL_SOBEL, FIL_COUNT
};

/* A 5-tap separable Gaussian, run `passes` times.
 *
 * SEPARABLE IS THE ENTRY FEE, not an optimisation: a 5x5 kernel done
 * directly is 25 reads a pixel and this board reads and writes at
 * ~69 MB/s. Two 1D passes make it 5 + 5. Widening is done by REPEATING
 * the pass rather than growing the kernel, which is how a box blur
 * approximates a Gaussian anyway and keeps the row history small.
 *
 * The vertical pass keeps five rows of the pre-blur image, because it
 * writes rows it has not finished reading. Allocated lazily to the
 * width in hand rather than reserving a worst case. */
static uint16_t *vhist;
static int vhist_w;

static int vhist_want(int w)
{
    if (vhist_w >= w)
        return 1;
    free(vhist);
    vhist = malloc((size_t)w * 5 * sizeof *vhist);
    vhist_w = vhist ? w : 0;
    return vhist != NULL;
}

static void blur_once(const shade_img *d)
{
    const int w = d->w, h = d->h;
    /* horizontal, in place: a five-tap needs the two it has overwritten,
     * so carry them in registers rather than a buffer */
    for (int y = 0; y < h; y++) {
        uint16_t *row = row_of(d, y);
        int r2, g2, b2, r1, g1, b1;
        unpack565(row[0], &r2, &g2, &b2);
        r1 = r2; g1 = g2; b1 = b2;
        for (int x = 0; x < w; x++) {
            int r0, g0, b0, ra, ga, ba, rb, gb, bb;
            unpack565(row[x], &r0, &g0, &b0);
            unpack565(row[x + 1 < w ? x + 1 : w - 1], &ra, &ga, &ba);
            unpack565(row[x + 2 < w ? x + 2 : w - 1], &rb, &gb, &bb);
            /* 1 4 6 4 1 / 16 */
            row[x] = (uint16_t)(
                (((r2 + rb + 4 * (r1 + ra) + 6 * r0) >> 4) << 11) |
                (((g2 + gb + 4 * (g1 + ga) + 6 * g0) >> 4) << 5) |
                 ((b2 + bb + 4 * (b1 + ba) + 6 * b0) >> 4));
            r2 = r1; g2 = g1; b2 = b1;
            r1 = r0; g1 = g0; b1 = b0;
        }
    }
    if (!vhist_want(w))
        return;
    /* vertical: five rows of history, oldest first */
    for (int y = 0; y < h; y++) {
        memcpy(&vhist[(y % 5) * w], row_of(d, y), (size_t)w * 2);
        int oy = y - 2;
        if (oy < 0)
            continue;
        uint16_t *out = row_of(d, oy);
        const uint16_t *m2 = &vhist[((oy - 2 < 0 ? 0 : oy - 2) % 5) * w];
        const uint16_t *m1 = &vhist[((oy - 1 < 0 ? 0 : oy - 1) % 5) * w];
        const uint16_t *m0 = &vhist[(oy % 5) * w];
        const uint16_t *p1 = &vhist[((oy + 1) % 5) * w];
        const uint16_t *p2 = &vhist[((oy + 2) % 5) * w];
        for (int x = 0; x < w; x++) {
            int ra, ga, ba, rb, gb, bb, rc, gc, bc, rd, gd, bd, re, ge, be;
            unpack565(m2[x], &ra, &ga, &ba);
            unpack565(m1[x], &rb, &gb, &bb);
            unpack565(m0[x], &rc, &gc, &bc);
            unpack565(p1[x], &rd, &gd, &bd);
            unpack565(p2[x], &re, &ge, &be);
            out[x] = (uint16_t)(
                (((ra + re + 4 * (rb + rd) + 6 * rc) >> 4) << 11) |
                (((ga + ge + 4 * (gb + gd) + 6 * gc) >> 4) << 5) |
                 ((ba + be + 4 * (bb + bd) + 6 * bc) >> 4));
        }
    }
    /* the last two rows never got an output; leave them as the
     * horizontal pass left them rather than reading past the image */
}

static void fil_blur(const shade_img *d, const shade_img *s, int passes)
{
    if (d->px != s->px)
        for (int y = 0; y < d->h && y < s->h; y++)
            memcpy(row_of(d, y), row_of(s, y),
                   (size_t)(d->w < s->w ? d->w : s->w) * 2);
    for (int i = 0; i < passes; i++)
        blur_once(d);
}

/* bloom: keep only what is brighter than `thresh`, blur that, add it
 * back. Built from the blur rather than being its own kernel, which is
 * how it is done everywhere and why the blur is worth having first. */
static void fil_bloom(const shade_img *d, const shade_img *s, float thresh,
                      int passes, float amount)
{
    int cut = (int)(thresh * 31.0f);
    for (int y = 0; y < d->h; y++) {
        uint16_t *o = row_of(d, y);
        const uint16_t *i = row_of(s, y);
        for (int x = 0; x < d->w; x++) {
            int r, g, b;
            unpack565(i[x], &r, &g, &b);
            int lum = (r + (g >> 1) + b) / 3;
            o[x] = lum > cut ? i[x] : 0;
        }
    }
    for (int p = 0; p < passes; p++)
        blur_once(d);
    for (int y = 0; y < d->h; y++) {
        uint16_t *o = row_of(d, y);
        const uint16_t *i = row_of(s, y);
        for (int x = 0; x < d->w; x++) {
            int r, g, b, br, bg, bb;
            unpack565(i[x], &r, &g, &b);
            unpack565(o[x], &br, &bg, &bb);
            r += (int)(br * amount); g += (int)(bg * amount);
            b += (int)(bb * amount);
            if (r > 31) r = 31;
            if (g > 63) g = 63;
            if (b > 31) b = 31;
            o[x] = (uint16_t)((r << 11) | (g << 5) | b);
        }
    }
}

/* feedback: dst = dst*decay + src. Absurdly cheap and it is where
 * phosphor trails, motion blur and digital rain all come from. */
static void fil_feedback(const shade_img *d, const shade_img *s, float decay)
{
    int k = (int)(decay * 256.0f);
    if (k < 0) k = 0;
    if (k > 255) k = 255;
    for (int y = 0; y < d->h; y++) {
        uint16_t *o = row_of(d, y);
        const uint16_t *i = row_of(s, y);
        for (int x = 0; x < d->w; x++) {
            int r, g, b, sr, sg, sb;
            unpack565(o[x], &r, &g, &b);
            unpack565(i[x], &sr, &sg, &sb);
            r = (r * k >> 8) + sr; g = (g * k >> 8) + sg; b = (b * k >> 8) + sb;
            if (r > 31) r = 31;
            if (g > 63) g = 63;
            if (b > 31) b = 31;
            o[x] = (uint16_t)((r << 11) | (g << 5) | b);
        }
    }
}

/* the CRT set: scanlines, a vignette and chromatic aberration, which is
 * the trio that reads as "television" and costs one pass. Apt on a
 * machine with a NES in it. */
static void fil_crt(const shade_img *d, const shade_img *s, float scan,
                    float vig, float aberr)
{
    int off = (int)(aberr * 4.0f + 0.5f);
    float cx = (float)d->w * 0.5f, cy = (float)d->h * 0.5f;
    float inv = 1.0f / (cx * cx + cy * cy);
    for (int y = 0; y < d->h; y++) {
        uint16_t *o = row_of(d, y);
        const uint16_t *i = row_of(s, y);
        /* every other line dimmed, by `scan` */
        float line = (y & 1) ? (1.0f - scan) : 1.0f;
        float dy = (float)y - cy;
        for (int x = 0; x < d->w; x++) {
            int xr = x - off, xb = x + off;
            if (xr < 0) xr = 0;
            if (xb >= d->w) xb = d->w - 1;
            int r, g, b, t1, t2, t3;
            unpack565(i[xr], &r, &t1, &t2);
            unpack565(i[x], &t3, &g, &t2);
            unpack565(i[xb], &t1, &t3, &b);
            float dx = (float)x - cx;
            float v = 1.0f - vig * (dx * dx + dy * dy) * inv;
            float m = line * (v < 0.0f ? 0.0f : v);
            r = (int)(r * m); g = (int)(g * m); b = (int)(b * m);
            o[x] = (uint16_t)((r << 11) | (g << 5) | b);
        }
    }
}

/* grade: posterise and threshold, the one-in-one-out colour ops */
static void fil_grade(const shade_img *d, const shade_img *s, float levels,
                      float gain)
{
    int n = 1 + (int)(levels * 14.0f);        /* 1..15 bands */
    for (int y = 0; y < d->h; y++) {
        uint16_t *o = row_of(d, y);
        const uint16_t *i = row_of(s, y);
        for (int x = 0; x < d->w; x++) {
            int r, g, b;
            unpack565(i[x], &r, &g, &b);
            r = (int)(r * gain); g = (int)(g * gain); b = (int)(b * gain);
            if (r > 31) r = 31;
            if (g > 63) g = 63;
            if (b > 31) b = 31;
            r = (r * n / 32) * 32 / n;
            g = (g * n / 64) * 64 / n;
            b = (b * n / 32) * 32 / n;
            o[x] = (uint16_t)((r << 11) | (g << 5) | b);
        }
    }
}

/* sobel: the gradient magnitude, for a stylised edge look */
static void fil_sobel(const shade_img *d, const shade_img *s, float gain)
{
    for (int y = 0; y < d->h; y++) {
        uint16_t *o = row_of(d, y);
        const uint16_t *up = row_of(s, y > 0 ? y - 1 : 0);
        const uint16_t *mid = row_of(s, y);
        const uint16_t *dn = row_of(s, y + 1 < s->h ? y + 1 : s->h - 1);
        for (int x = 0; x < d->w; x++) {
            int xm = x > 0 ? x - 1 : 0, xp = x + 1 < d->w ? x + 1 : d->w - 1;
            int r, g, b;
#define LUM(p, i) (unpack565((p)[i], &r, &g, &b), (r + (g >> 1) + b))
            int a0 = LUM(up, xm), a1 = LUM(up, x), a2 = LUM(up, xp);
            int b0 = LUM(mid, xm), b2 = LUM(mid, xp);
            int c0 = LUM(dn, xm), c1 = LUM(dn, x), c2 = LUM(dn, xp);
#undef LUM
            int gx = (a2 + 2 * b2 + c2) - (a0 + 2 * b0 + c0);
            int gy = (c0 + 2 * c1 + c2) - (a0 + 2 * a1 + a2);
            if (gx < 0) gx = -gx;
            if (gy < 0) gy = -gy;
            int m = (int)((gx + gy) * gain);
            if (m > 31) m = 31;
            o[x] = (uint16_t)((m << 11) | ((m << 1) << 5) | m);
        }
    }
}

/* ---- the two entry points -------------------------------------------- */

static mp_obj_t c_shade_render(size_t n_args, const mp_obj_t *args)
{
    shade_img t = img_arg(args[0], MP_BUFFER_WRITE);
    int which = mp_obj_get_int(args[1]);
    float tm = (float)mp_obj_get_float(args[2]);
    float p0 = n_args > 3 ? (float)mp_obj_get_float(args[3]) : 0.5f;
    float p1 = n_args > 4 ? (float)mp_obj_get_float(args[4]) : 0.5f;
    float p2 = n_args > 5 ? (float)mp_obj_get_float(args[5]) : 0.5f;
    float p3 = n_args > 6 ? (float)mp_obj_get_float(args[6]) : 0.5f;
    uint16_t tint = n_args > 7 ? (uint16_t)mp_obj_get_int(args[7]) : 0xffff;

    if (!sintab_ready)
        sintab_init();
    uint32_t t0 = (uint32_t)mp_hal_ticks_us();

    switch (which) {
    case GEN_STATIC:
        gen_static(&t, (uint32_t)(tm * 65536.0f) ^ 0x5bd1e995u,
                   1 + (int)(p0 * 23.0f), 1 + (int)(p1 * 23.0f), tint);
        break;
    case GEN_VALUE:
    case GEN_PERLIN:
        gen_noise(&t, tm, 0.004f + p0 * 0.09f, 1 + (int)(p1 * 4.0f),
                  p2 * 0.5f, tint, which == GEN_PERLIN);
        break;
    case GEN_PLASMA:
        gen_plasma(&t, tm, 0.004f + p0 * 0.05f, p1, tint);
        break;
    case GEN_GRADIENT:
        gen_gradient(&t, p0, p1, tint, (uint16_t)(p2 * 65535.0f));
        break;
    case GEN_SDF:
        gen_sdf(&t, p0, 0.1f + p1 * 0.85f, p2, p3, tint);
        break;
    default:
        mp_raise_ValueError(MP_ERROR_TEXT("no such generator"));
    }

    mp_obj_t m[2];
    mp_load_method(args[0], MP_QSTR_flush, m);
    mp_call_method_n_kw(0, 0, m);
    return mp_obj_new_int_from_uint((uint32_t)mp_hal_ticks_us() - t0);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_shade_render_obj, 3, 8,
                                           c_shade_render);

static mp_obj_t c_shade_filter(size_t n_args, const mp_obj_t *args)
{
    shade_img d = img_arg(args[0], MP_BUFFER_WRITE);
    shade_img s = img_arg(args[1], MP_BUFFER_READ);
    int which = mp_obj_get_int(args[2]);
    float p0 = n_args > 3 ? (float)mp_obj_get_float(args[3]) : 0.5f;
    float p1 = n_args > 4 ? (float)mp_obj_get_float(args[4]) : 0.5f;
    float p2 = n_args > 5 ? (float)mp_obj_get_float(args[5]) : 0.5f;

    if (d.w != s.w || d.h != s.h)
        mp_raise_ValueError(MP_ERROR_TEXT("filter needs matching sizes"));

    uint32_t t0 = (uint32_t)mp_hal_ticks_us();
    switch (which) {
    case FIL_BLUR:     fil_blur(&d, &s, 1 + (int)(p0 * 3.0f)); break;
    case FIL_BLOOM:    fil_bloom(&d, &s, p0, 1 + (int)(p1 * 3.0f), p2 * 2.0f);
                       break;
    case FIL_FEEDBACK: fil_feedback(&d, &s, p0); break;
    case FIL_CRT:      fil_crt(&d, &s, p0, p1 * 2.0f, p2); break;
    case FIL_GRADE:    fil_grade(&d, &s, p0, 0.5f + p1 * 1.5f); break;
    case FIL_SOBEL:    fil_sobel(&d, &s, 0.05f + p0 * 0.5f); break;
    default:
        mp_raise_ValueError(MP_ERROR_TEXT("no such filter"));
    }

    mp_obj_t m[2];
    mp_load_method(args[0], MP_QSTR_flush, m);
    mp_call_method_n_kw(0, 0, m);
    return mp_obj_new_int_from_uint((uint32_t)mp_hal_ticks_us() - t0);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_shade_filter_obj, 3, 6,
                                           c_shade_filter);

static const mp_rom_map_elem_t c_shade_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_shade)},
    {MP_ROM_QSTR(MP_QSTR_render),   MP_ROM_PTR(&c_shade_render_obj)},
    {MP_ROM_QSTR(MP_QSTR_filter),   MP_ROM_PTR(&c_shade_filter_obj)},
    /* generators */
    {MP_ROM_QSTR(MP_QSTR_STATIC),   MP_ROM_INT(GEN_STATIC)},
    {MP_ROM_QSTR(MP_QSTR_VALUE),    MP_ROM_INT(GEN_VALUE)},
    {MP_ROM_QSTR(MP_QSTR_PERLIN),   MP_ROM_INT(GEN_PERLIN)},
    {MP_ROM_QSTR(MP_QSTR_PLASMA),   MP_ROM_INT(GEN_PLASMA)},
    {MP_ROM_QSTR(MP_QSTR_GRADIENT), MP_ROM_INT(GEN_GRADIENT)},
    {MP_ROM_QSTR(MP_QSTR_SDF),      MP_ROM_INT(GEN_SDF)},
    /* filters */
    {MP_ROM_QSTR(MP_QSTR_BLUR),     MP_ROM_INT(FIL_BLUR)},
    {MP_ROM_QSTR(MP_QSTR_BLOOM),    MP_ROM_INT(FIL_BLOOM)},
    {MP_ROM_QSTR(MP_QSTR_FEEDBACK), MP_ROM_INT(FIL_FEEDBACK)},
    {MP_ROM_QSTR(MP_QSTR_CRT),      MP_ROM_INT(FIL_CRT)},
    {MP_ROM_QSTR(MP_QSTR_GRADE),    MP_ROM_INT(FIL_GRADE)},
    {MP_ROM_QSTR(MP_QSTR_SOBEL),    MP_ROM_INT(FIL_SOBEL)},
};
static MP_DEFINE_CONST_DICT(c_shade_globals, c_shade_globals_table);

const mp_obj_module_t c_shade_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_shade_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_shade, c_shade_module);
