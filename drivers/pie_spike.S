/* pie_spike.S -- does the P4's vector unit do anything for us?
 *
 * A spike, deliberately, and it comes before any attempt at a shader:
 * before rewriting simplex noise into 128-bit integer lanes it is worth
 * proving that PIE assembles, links into a usermod, runs, gives the
 * right answers, and is actually faster than the scalar float it would
 * replace. Each of those has been an assumption at some point.
 *
 * AND IT ASKS THE HARDWARE WHAT THE INSTRUCTIONS MEAN. There is no ISA
 * reference in the toolchain and no intrinsics -- the instruction NAMES
 * come from IDF's gdbstub decoder test (xesppie.S) and the operand forms
 * from FreeRTOS's port test, which between them give syntax and not
 * semantics. Whether esp.vmul.s16 keeps the low half of the product,
 * saturates, or shifts is exactly the kind of thing to measure rather
 * than guess, so mul_s16 below is a probe: feed it known lanes from
 * Python and read back what the silicon did.
 *
 * The register model, from those files: q0..q7 are the 128-bit vectors,
 * esp.vld.128.ip / esp.vst.128.ip move them with a post-increment
 * immediate, and the ALU ops take (qDst, qSrcA, qSrcB).
 *
 * WHAT THE SPIKE FOUND, on the P4X:
 *
 *   vector ALU, s16 x 8 lanes   0.612 ns/element-op  (0.24 cy)
 *   scalar float, 4-way         4.736 ns/op          (1.89 cy)
 *   scalar float, serial       12.580 ns/op          (5.03 cy)
 *   vector madd WITH loads      2.795 ns/element
 *
 * So 7.7x over scalar float per element, ALU to ALU -- eight lanes at
 * about two cycles a vector instruction against one float at 1.9. The
 * prize is real.
 *
 * COMPARE THROUGHPUT WITH THROUGHPUT. The first version of this measured
 * the vector's throughput against the float's LATENCY chain and reported
 * 4.8x, which was both wrong and, funnily enough, an understatement; the
 * honest arms are the four independent chains on each side. And note the
 * third row: put memory traffic back in and 7.7x collapses to 1.7x, so a
 * kernel that spills out of the eight q registers gives most of it back.
 *
 * esp.vmul.s16 SATURATES, established by probe rather than by document:
 * 300*300 came back 32767 and -20000*5 came back -32768, on every row
 * that distinguishes the cases. It does not shift, so Q-format work
 * needs operands pre-scaled to fit, or the wide qacc accumulator (the
 * esp.vmulas.* family) with a shift on the way out -- unprobed.
 *
 * WHAT STANDS BETWEEN THIS AND A NOISE KERNEL, so the next person starts
 * from the real obstacles rather than the optimism:
 *
 *   * there is no s32 x s32 vector multiply -- only s8/s16, plus a
 *     widening esp.vmul.s32.s16xs16. hash2's 32-bit integer mixer, the
 *     thing that replaced the GLSL's sin(), does not survive that and
 *     needs redesigning for 16-bit lanes.
 *   * eight q registers is not many for simplex noise, which wants three
 *     corner offsets, three gradients, the falloffs and the accumulator
 *     live at once -- and the row above says spilling is what kills it.
 *   * the numerics: Q8.8 or Q4.12 through a h^4 falloff and three dot
 *     products, with a saturating multiply, is where the picture would
 *     quietly go wrong rather than obviously fail.
 *
 * DEVICE ONLY. This is RISC-V with Espressif's extension; the desktop
 * and web builds never see the file (micropython.cmake includes it,
 * bindings/tulip2/micropython.mk does not) and the guard makes that
 * doubly true.
 */
#include "sdkconfig.h"
#include "soc/soc_caps.h"

#if SOC_CPU_HAS_PIE

    .text
    .align 4

/* void pie_add_s16(const int16_t *a, const int16_t *b, int16_t *out, int n)
 *
 * n BLOCKS of eight lanes. The simplest thing that can possibly work:
 * esp.vadd.s16 has unambiguous semantics, so if this comes back wrong the
 * fault is in the build or the calling convention and not in my reading
 * of the ISA. Everything harder is built on it. */
    .type pie_add_s16, @function
    .global pie_add_s16
pie_add_s16:
    beqz    a3, 2f
1:
    esp.vld.128.ip  q0, a0, 16
    esp.vld.128.ip  q1, a1, 16
    esp.vadd.s16    q2, q0, q1
    esp.vst.128.ip  q2, a2, 16
    addi    a3, a3, -1
    bnez    a3, 1b
2:
    ret
    .size pie_add_s16, .-pie_add_s16

/* void pie_mul_s16(const int16_t *a, const int16_t *b, int16_t *out)
 *
 * ONE block, and it is a question rather than a kernel: what does
 * esp.vmul.s16 do with the top half of an s16 x s16 product? Feed it
 * pairs whose answers distinguish the possibilities -- small values
 * (fits in 16 bits either way), values whose product overflows (low-half
 * truncation wraps, saturation clamps), and negatives. */
    .type pie_mul_s16, @function
    .global pie_mul_s16
pie_mul_s16:
    esp.vld.128.ip  q0, a0, 0
    esp.vld.128.ip  q1, a1, 0
    esp.vmul.s16    q2, q0, q1
    esp.vst.128.ip  q2, a2, 0
    ret
    .size pie_mul_s16, .-pie_mul_s16

/* void pie_madd_s16(const int16_t *a, const int16_t *b, int16_t *out, int n)
 *
 * The shape a fixed-point shader's inner loop actually has: multiply and
 * accumulate, eight lanes at a time, nothing touching memory but one
 * load pair and one store. This is what gets timed against scalar float. */
    .type pie_madd_s16, @function
    .global pie_madd_s16
pie_madd_s16:
    beqz    a3, 2f
    esp.vld.128.ip  q3, a2, 0        /* running total, not advanced */
1:
    esp.vld.128.ip  q0, a0, 16
    esp.vld.128.ip  q1, a1, 16
    esp.vmul.s16    q2, q0, q1
    esp.vadd.s16    q3, q3, q2
    addi    a3, a3, -1
    bnez    a3, 1b
    esp.vst.128.ip  q3, a2, 0
2:
    ret
    .size pie_madd_s16, .-pie_madd_s16

/* void pie_alu_s16(int n)
 *
 * THE COMPARISON THAT DECIDES IT: vector ALU throughput with nothing
 * touching memory, which is what a shader's inner loop looks like once
 * its values are in registers. Four independent multiply-accumulate
 * chains to fill the pipeline, mirroring exactly what the scalar float
 * arm does with four independent a = a*b + c chains -- otherwise the
 * comparison is one unit's throughput against the other's latency, which
 * flatters the vector by 3x and is how the first version of this got a
 * 4.8x that was not real.
 *
 * 4 chains x 8 lanes = 32 elements an iteration. */
    .type pie_alu_s16, @function
    .global pie_alu_s16
pie_alu_s16:
    beqz    a0, 2f
1:
    esp.vmul.s16    q4, q0, q1
    esp.vadd.s16    q0, q4, q2
    esp.vmul.s16    q5, q1, q2
    esp.vadd.s16    q1, q5, q3
    esp.vmul.s16    q6, q2, q3
    esp.vadd.s16    q2, q6, q0
    esp.vmul.s16    q7, q3, q0
    esp.vadd.s16    q3, q7, q1
    addi    a0, a0, -1
    bnez    a0, 1b
2:
    ret
    .size pie_alu_s16, .-pie_alu_s16

#endif /* SOC_CPU_HAS_PIE */
