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
 * would want in the library, so it is tulip5's.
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

static const mp_rom_map_elem_t c_fire_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_fire)},
    {MP_ROM_QSTR(MP_QSTR_render),   MP_ROM_PTR(&c_fire_render_obj)},
};
static MP_DEFINE_CONST_DICT(c_fire_globals, c_fire_globals_table);

const mp_obj_module_t c_fire_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_fire_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_fire, c_fire_module);
