// mandel.c -- a mandelbrot that zooms in and out, one pixel at a time.
//
// ONE FILE, TWO COMPILERS. main.py hands it to the C compiler on the Tulip
// and calls it as a shader. mandel_tx.c includes it in an exclusive app, so
// GCC builds it on your computer. Nothing here differs between the two.
//
//   px      RGB565 pixels, `stride` BYTES to a row
//   t       where in the zoom: 0 is the whole set, 1024 is 17 times closer,
//           2048 is back out again
//
// Integers only, 12 bits of fraction: 1.0 is 4096.
enum { ITERS = 48 };

int mandel(short *px, int w, int h, int stride, int t) {
    int level = t & 2047;
    if (level > 1024) level = 2048 - level;
    int span = 201326592 / (64 + level);       // 3.0 across, 20 bits here
    int step = span / w;
    int mid = 178258;                          // it closes in on -0.77, 0.17
    if (level < 64) mid = mid * level / 64;    // from the middle of the set
    int left = -807404 - span / 2;
    int top = mid - step * (h / 2);
    for (int y = 0; y < h; y++) {
        short *row = (short *)((char *)px + y * stride);
        int cy = (top + y * step) >> 8;
        for (int x = 0; x < w; x++) {
            int cx = (left + x * step) >> 8;
            int zx = 0;
            int zy = 0;
            int xx = 0;
            int yy = 0;
            int n = 0;
            while ((n < ITERS) & (xx + yy < 16384)) {
                zy = ((zx * zy) >> 11) + cy;
                zx = xx - yy + cx;
                xx = (zx * zx) >> 12;
                yy = (zy * zy) >> 12;
                n = n + 1;
            }
            if (n == ITERS) row[x] = 0;
            else row[x] = ((n & 31) << 11) | (((n * 3) & 63) << 5) | (31 - (n >> 1));
        }
    }
    return 0;
}
