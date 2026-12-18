/* xcf-layers: read a GIMP .xcf file for ArtFindR, one layer at a time.
 *
 *   xcf-layers <file.xcf> <outdir> [--layers] [--layer-max N]
 *
 * Written from the XCF specification (GIMP's devel-docs/xcf.txt). Handles XCF version 0 to 2x (GIMP 1.x - 3.x):
 * 32/64-bit offsets, uncompressed / RLE / zlib tiles, RGB / grayscale / indexed, every precision (8/16/32-bit
 * integer, 16/32/64-bit float, linear or gamma), layer groups and hidden layers.
 *
 * XCF files don't contain a merged picture, so every layer is written out (even with only the whole picture
 * wanted): ArtFindR puts the visible ones together itself.
 *
 * Writes into <outdir>:
 *   layer_<i>.tga    every pixel layer, cropped to what's painted, scaled down to --layer-max
 *   manifest.json    canvas size, and per layer (topmost first): name, folder path, kind, visible, opacity,
 *                    painted box, file
 * The file is opened read-only and never written.
 */
#define _FILE_OFFSET_BITS 64
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>

#define STB_IMAGE_WRITE_IMPLEMENTATION
#include "stb_image_write.h"

static FILE *F;
static int version, ptr64;
static uint32_t W, H, base_type, precision = 150;
static int compression = 1;            /* 0 none, 1 RLE, 2 zlib */
static uint8_t cmap[256 * 3];
static uint32_t ncolors;
static long long file_size;

/* ---------------------------------------------------------------- reading */
static int rd(void *p, size_t n) { return fread(p, 1, n, F) == n; }
static int u32(uint32_t *v) {
    uint8_t b[4];
    if (!rd(b, 4)) return 0;
    *v = (uint32_t)b[0] << 24 | (uint32_t)b[1] << 16 | (uint32_t)b[2] << 8 | b[3];
    return 1;
}
static int ptr(uint64_t *v) {
    if (ptr64) {
        uint32_t hi, lo;
        if (!u32(&hi) || !u32(&lo)) return 0;
        *v = (uint64_t)hi << 32 | lo;
        return 1;
    }
    uint32_t x;
    if (!u32(&x)) return 0;
    *v = x;
    return 1;
}
static int seek(uint64_t off) { return fseeko(F, (off_t)off, SEEK_SET) == 0; }

/* ---------------------------------------------------------------- pixels */
static int comp_bytes(void) __attribute__((unused));
static int comp_bytes(void) {             /* bytes per colour component */
    switch (precision) {
        case 0: case 100: case 150: return 1;
        case 1: case 200: case 250: case 3: case 400: case 450: return 2;
        case 2: case 300: case 350: case 4: return 4;
        case 500: case 550: return version >= 7 ? 2 : 4;
        case 600: case 650: return 4;
        case 700: case 750: return 8;
        default: return 1;
    }
}
static int is_float(void) {
    if (version == 4) return precision == 3 || precision == 4;
    if (version == 5 || version == 6) return precision >= 400;
    return precision >= 500;
}
static int is_linear(void) {
    if (version < 4) return 0;
    if (version == 4) return precision >= 2;
    return (precision / 50) % 2 == 0;      /* 100, 200, 300, 400, 500, 600, 700 = linear */
}
static float half_to_float(uint16_t h) {
    uint32_t s = (h >> 15) & 1, e = (h >> 10) & 31, m = h & 1023;
    float v;
    if (e == 0) v = ldexpf((float)m, -24);
    else if (e == 31) v = m ? 0.0f : INFINITY;
    else v = ldexpf((float)(m | 1024), (int)e - 25);
    return s ? -v : v;
}
static float comp_value(const uint8_t *p, int nb, int flt) {
    if (nb == 1) return p[0] / 255.0f;
    if (nb == 2) {
        uint16_t v = (uint16_t)(p[0] << 8 | p[1]);
        return flt ? half_to_float(v) : v / 65535.0f;
    }
    if (nb == 4) {
        uint32_t v = (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
        if (flt) { float f; memcpy(&f, &v, 4); return f; }
        return (float)(v / 4294967295.0);
    }
    uint64_t v = 0;
    for (int i = 0; i < 8; i++) v = v << 8 | p[i];
    double d;
    memcpy(&d, &v, 8);
    return (float)d;
}
static uint8_t to8(float v, int linear) {
    if (!(v > 0)) return 0;
    if (v >= 1) return 255;
    if (linear) v = v <= 0.0031308f ? v * 12.92f : 1.055f * powf(v, 1.0f / 2.4f) - 0.055f;
    return (uint8_t)(v * 255.0f + 0.5f);
}

/* decode one tile into `out` (npix * bpp bytes, interleaved) */
static int read_tile(uint64_t off, uint64_t next, int bpp, int npix, uint8_t *out) {
    size_t raw = (size_t)npix * bpp;
    size_t want;
    if (compression == 0) want = raw;
    else if (next > off) want = (size_t)(next - off);
    else want = raw * 2 + 1024;                       /* last tile of a level: read enough */
    if ((long long)(off + want) > file_size) want = (size_t)(file_size - (long long)off);
    if (!seek(off)) return 0;
    uint8_t *buf = (uint8_t *)malloc(want ? want : 1);
    if (!buf) return 0;
    size_t got = fread(buf, 1, want, F);
    int ok = 0;
    if (compression == 0) {
        if (got == raw) { memcpy(out, buf, raw); ok = 1; }
    } else if (compression == 2) {
        uLongf outlen = (uLongf)raw;
        z_stream z;
        memset(&z, 0, sizeof z);
        if (inflateInit(&z) == Z_OK) {
            z.next_in = buf; z.avail_in = (uInt)got;
            z.next_out = out; z.avail_out = (uInt)outlen;
            int r = inflate(&z, Z_FINISH);
            ok = (r == Z_STREAM_END || r == Z_OK || r == Z_BUF_ERROR) && z.total_out == raw;
            inflateEnd(&z);
        }
    } else {                                          /* RLE: one stream per byte of a pixel */
        size_t i = 0;
        ok = 1;
        for (int b = 0; b < bpp && ok; b++) {
            int n = 0;
            while (n < npix) {
                if (i >= got) { ok = 0; break; }
                int op = buf[i++];
                if (op <= 126 || op == 127) {
                    int count = op + 1;
                    if (op == 127) {
                        if (i + 2 > got) { ok = 0; break; }
                        count = buf[i] * 256 + buf[i + 1]; i += 2;
                    }
                    if (i >= got) { ok = 0; break; }
                    uint8_t v = buf[i++];
                    if (n + count > npix) count = npix - n;
                    for (int k = 0; k < count; k++) out[(size_t)(n + k) * bpp + b] = v;
                    n += count;
                } else {
                    int count = 256 - op;
                    if (op == 128) {
                        if (i + 2 > got) { ok = 0; break; }
                        count = buf[i] * 256 + buf[i + 1]; i += 2;
                    }
                    if (i + (size_t)count > got) { ok = 0; break; }
                    int c = count;
                    if (n + c > npix) c = npix - n;
                    for (int k = 0; k < c; k++) out[(size_t)(n + k) * bpp + b] = buf[i + k];
                    i += count;
                    n += c;
                }
            }
        }
    }
    free(buf);
    return ok;
}

/* read a layer's pixels (level 0 of its hierarchy) as RGBA8; NULL on failure */
static uint8_t *read_pixels(uint64_t hptr, uint32_t lw, uint32_t lh, uint32_t ltype) {
    uint32_t hw, hh, bpp;
    uint64_t level;
    if (!seek(hptr) || !u32(&hw) || !u32(&hh) || !u32(&bpp) || !ptr(&level) || !level) return NULL;
    uint32_t vw, vh;
    if (!seek(level) || !u32(&vw) || !u32(&vh)) return NULL;
    int channels = (ltype == 0) ? 3 : (ltype == 1) ? 4 : (ltype == 2 || ltype == 4) ? 1 : 2;
    int nb = (int)bpp / channels;
    if (nb < 1 || nb * channels != (int)bpp) return NULL;
    int flt = is_float() && nb > 1, lin = is_linear();
    if (nb == 1 && version >= 4) flt = 0;
    uint32_t tx = (vw + 63) / 64, ty = (vh + 63) / 64, nt = tx * ty;
    uint64_t *tiles = (uint64_t *)calloc(nt + 1, sizeof(uint64_t));
    if (!tiles) return NULL;
    for (uint32_t i = 0; i <= nt; i++) {
        if (!ptr(&tiles[i])) { tiles[i] = 0; break; }
        if (!tiles[i]) break;
    }
    uint8_t *rgba = (uint8_t *)calloc((size_t)vw * vh, 4);
    uint8_t *tile = (uint8_t *)malloc((size_t)64 * 64 * bpp);
    if (!rgba || !tile) { free(tiles); free(rgba); free(tile); return NULL; }
    (void)lw; (void)lh;
    for (uint32_t t = 0; t < nt; t++) {
        if (!tiles[t]) break;
        uint32_t x0 = (t % tx) * 64, y0 = (t / tx) * 64;
        uint32_t w = vw - x0 < 64 ? vw - x0 : 64, h = vh - y0 < 64 ? vh - y0 : 64;
        if (!read_tile(tiles[t], tiles[t + 1], (int)bpp, (int)(w * h), tile)) continue;   /* skip a bad tile */
        for (uint32_t y = 0; y < h; y++) {
            for (uint32_t x = 0; x < w; x++) {
                const uint8_t *p = tile + ((size_t)y * w + x) * bpp;
                uint8_t *q = rgba + ((size_t)(y0 + y) * vw + x0 + x) * 4;
                float c[4];
                for (int k = 0; k < channels; k++) c[k] = comp_value(p + k * nb, nb, flt);
                if (ltype == 4 || ltype == 5) {                       /* indexed */
                    uint32_t idx = p[0];
                    if (idx >= ncolors) idx = 0;
                    q[0] = cmap[idx * 3]; q[1] = cmap[idx * 3 + 1]; q[2] = cmap[idx * 3 + 2];
                    q[3] = ltype == 5 ? p[1] : 255;
                } else if (channels >= 3) {
                    q[0] = to8(c[0], lin); q[1] = to8(c[1], lin); q[2] = to8(c[2], lin);
                    q[3] = channels == 4 ? to8(c[3], 0) : 255;
                } else {
                    q[0] = q[1] = q[2] = to8(c[0], lin);
                    q[3] = channels == 2 ? to8(c[1], 0) : 255;
                }
            }
        }
    }
    free(tile);
    free(tiles);
    return rgba;
}

/* ---------------------------------------------------------------- output helpers */
static void json_str(FILE *o, const char *s) {
    fputc('"', o);
    for (; *s; s++) {
        unsigned char c = (unsigned char)*s;
        if (c == '"' || c == '\\') { fputc('\\', o); fputc(c, o); }
        else if (c < 0x20) fprintf(o, "\\u%04x", c);
        else fputc(c, o);
    }
    fputc('"', o);
}
static int alpha_box(const uint8_t *px, uint32_t w, uint32_t h, uint32_t *x0, uint32_t *y0, uint32_t *x1, uint32_t *y1) {
    uint32_t a0 = w, b0 = h, a1 = 0, b1 = 0;
    for (uint32_t y = 0; y < h; y++)
        for (uint32_t x = 0; x < w; x++)
            if (px[((size_t)y * w + x) * 4 + 3] > 8) {
                if (x < a0) a0 = x;
                if (x + 1 > a1) a1 = x + 1;
                if (y < b0) b0 = y;
                if (y + 1 > b1) b1 = y + 1;
            }
    if (a1 <= a0 || b1 <= b0) return 0;
    *x0 = a0; *y0 = b0; *x1 = a1; *y1 = b1;
    return 1;
}
static uint8_t *shrink(const uint8_t *px, uint32_t stride_w, uint32_t x0, uint32_t y0, uint32_t w, uint32_t h,
                       uint32_t maxside, uint32_t *ow, uint32_t *oh) {
    double k = 1.0;
    uint32_t m = w > h ? w : h;
    if (maxside && m > maxside) k = (double)maxside / m;
    uint32_t OW = (uint32_t)(w * k + 0.5), OH = (uint32_t)(h * k + 0.5);
    if (OW < 1) OW = 1;
    if (OH < 1) OH = 1;
    uint8_t *out = (uint8_t *)malloc((size_t)OW * OH * 4);
    if (!out) return NULL;
    for (uint32_t Y = 0; Y < OH; Y++) {
        uint32_t sy0 = (uint32_t)((uint64_t)Y * h / OH), sy1 = (uint32_t)((uint64_t)(Y + 1) * h / OH);
        if (sy1 <= sy0) sy1 = sy0 + 1;
        for (uint32_t X = 0; X < OW; X++) {
            uint32_t sx0 = (uint32_t)((uint64_t)X * w / OW), sx1 = (uint32_t)((uint64_t)(X + 1) * w / OW);
            if (sx1 <= sx0) sx1 = sx0 + 1;
            double r = 0, g = 0, b = 0, a = 0;
            uint32_t n = 0;
            for (uint32_t sy = sy0; sy < sy1; sy++) {
                const uint8_t *p = px + ((size_t)(y0 + sy) * stride_w + x0 + sx0) * 4;
                for (uint32_t sx = sx0; sx < sx1; sx++, p += 4) {
                    double al = p[3];
                    r += p[0] * al; g += p[1] * al; b += p[2] * al; a += al; n++;
                }
            }
            uint8_t *q = out + ((size_t)Y * OW + X) * 4;
            if (a > 0) { q[0] = (uint8_t)(r / a + 0.5); q[1] = (uint8_t)(g / a + 0.5); q[2] = (uint8_t)(b / a + 0.5); }
            else q[0] = q[1] = q[2] = 0;
            q[3] = (uint8_t)(a / n + 0.5);
        }
    }
    *ow = OW; *oh = OH;
    return out;
}

/* ---------------------------------------------------------------- layers */
typedef struct {
    char *name;
    int32_t x, y;
    uint32_t w, h, type, opacity, visible, group, floating;
    uint32_t apply_mask;
    uint32_t path[16];
    int depth;
    uint64_t hptr, mptr;
} layer_t;

static int read_props(layer_t *L) {
    for (int guard = 0; guard < 10000; guard++) {
        uint32_t type, len;
        if (!u32(&type) || !u32(&len)) return 0;
        if (type == 0) return 1;
        off_t start = ftello(F);
        if (L) {
            uint32_t v;
            if (type == 6 && len >= 4 && u32(&v)) L->opacity = v > 255 ? 255 : v;
            else if (type == 33 && len >= 4 && u32(&v)) { float f; memcpy(&f, &v, 4); L->opacity = (uint32_t)(f < 0 ? 0 : f > 1 ? 255 : f * 255 + 0.5f); }
            else if (type == 8 && len >= 4 && u32(&v)) L->visible = v != 0;
            else if (type == 15 && len >= 8) { uint32_t a, b; u32(&a); u32(&b); L->x = (int32_t)a; L->y = (int32_t)b; }
            else if (type == 29) L->group = 1;
            else if (type == 11 && len >= 4 && u32(&v)) L->apply_mask = v != 0;
            else if (type == 5) L->floating = 1;
            else if (type == 30) {
                L->depth = 0;
                for (uint32_t k = 0; k < len / 4 && k < 16; k++) { u32(&v); L->path[L->depth++] = v; }
            }
        } else {
            if (type == 17 && len >= 1) { uint8_t c; if (rd(&c, 1)) compression = c; }
            else if (type == 1) {
                uint32_t n;
                if (u32(&n)) {
                    ncolors = n > 256 ? 256 : n;
                    rd(cmap, ncolors * 3);
                    len = 4 + 3 * n;                       /* old files sometimes stored a wrong length */
                }
            }
        }
        if (fseeko(F, start + (off_t)len, SEEK_SET) != 0) return 0;
    }
    return 0;
}

static int read_layer(uint64_t off, layer_t *L) {
    memset(L, 0, sizeof *L);
    L->opacity = 255;
    L->visible = 1;
    uint32_t nlen;
    if (!seek(off) || !u32(&L->w) || !u32(&L->h) || !u32(&L->type) || !u32(&nlen)) return 0;
    if (nlen > 4096) return 0;
    L->name = (char *)calloc(nlen + 1, 1);
    if (nlen && !rd(L->name, nlen)) return 0;
    if (!read_props(L)) return 0;
    if (!ptr(&L->hptr)) return 0;
    if (!ptr(&L->mptr)) L->mptr = 0;
    return 1;
}

/* a layer mask (a channel structure): its grey values 0..255, w*h; NULL if none / unreadable */
static uint8_t *read_mask(uint64_t off, uint32_t w, uint32_t h) {
    uint32_t mw, mh, nlen;
    if (!off || !seek(off) || !u32(&mw) || !u32(&mh) || !u32(&nlen) || nlen > 4096) return NULL;
    if (mw != w || mh != h) return NULL;
    if (fseeko(F, (off_t)nlen, SEEK_CUR) != 0) return NULL;
    layer_t dummy;
    memset(&dummy, 0, sizeof dummy);
    if (!read_props(&dummy)) return NULL;
    uint64_t hp;
    if (!ptr(&hp)) return NULL;
    uint8_t *rgba = read_pixels(hp, w, h, 2);                /* masks are single-channel grey */
    if (!rgba) return NULL;
    uint8_t *g = (uint8_t *)malloc((size_t)w * h);
    if (g) for (size_t i = 0; i < (size_t)w * h; i++) g[i] = rgba[i * 4];
    free(rgba);
    return g;
}

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "usage: xcf-layers <file.xcf> <outdir> [--layers] [--layer-max N]\n");
        return 2;
    }
    const char *outdir = argv[2];
    uint32_t layer_max = 1800;
    long only = -1;                                    /* --only N: just this layer (the viewer's full-size layer) */
    for (int a = 3; a < argc; a++) {
        if (!strcmp(argv[a], "--layer-max") && a + 1 < argc) layer_max = (uint32_t)atoi(argv[++a]);
        else if (!strcmp(argv[a], "--only") && a + 1 < argc) only = atol(argv[++a]);
    }
    /* every layer is always written: there is no merged picture in an XCF to fall back on */

    F = fopen(argv[1], "rb");                         /* read-only */
    if (!F) { perror("open"); return 3; }
    fseeko(F, 0, SEEK_END);
    file_size = (long long)ftello(F);
    fseeko(F, 0, SEEK_SET);
    char magic[14];
    if (!rd(magic, 14) || memcmp(magic, "gimp xcf ", 9) != 0) { fprintf(stderr, "not an XCF file\n"); return 4; }
    if (!memcmp(magic + 9, "file", 4)) version = 0;
    else if (magic[9] == 'v') version = atoi(magic + 10);
    else { fprintf(stderr, "unknown XCF version\n"); return 4; }
    if (version >= 100) { fprintf(stderr, "CinePaint XCF is not supported\n"); return 4; }
    ptr64 = version >= 11;
    if (!u32(&W) || !u32(&H) || !u32(&base_type)) return 4;
    if (version >= 4 && !u32(&precision)) return 4;
    if (version < 4) precision = 150;
    if (!read_props(NULL)) { fprintf(stderr, "bad image properties\n"); return 4; }

    /* layer pointers, topmost first */
    uint64_t *lp = NULL;
    size_t nl = 0, cap = 0;
    for (;;) {
        uint64_t p;
        if (!ptr(&p)) break;
        if (!p) break;
        if (nl == cap) { cap = cap ? cap * 2 : 64; lp = (uint64_t *)realloc(lp, cap * sizeof *lp); }
        lp[nl++] = p;
    }

    char buf[4096];
    snprintf(buf, sizeof buf, "%s/manifest.json", outdir);
    FILE *m = fopen(buf, "w");
    if (!m) { perror("manifest"); return 5; }
    fprintf(m, "{\"canvas\": [%u, %u], \"version\": %d, \"precision\": %u, \"base_type\": %u, \"layers\": [",
            W, H, version, precision, base_type);

    /* names of all groups, by their item path, so each layer knows its folders */
    layer_t *all = (layer_t *)calloc(nl ? nl : 1, sizeof(layer_t));
    for (size_t i = 0; i < nl; i++) read_layer(lp[i], &all[i]);
    /* top-level layers carry no item path: their path is their position among the top-level items */
    uint32_t top = 0;
    for (size_t i = 0; i < nl; i++)
        if (all[i].depth == 0) { all[i].path[0] = top++; all[i].depth = 1; }

    int first = 1, failed = 0;
    for (size_t i = 0; i < nl; i++) {
        layer_t *L = &all[i];
        if (!L->name || L->floating) continue;
        /* folder path: for each prefix of this layer's item path, the group with exactly that path */
        const char *folders[16];
        int nf = 0;
        for (int d = 1; d < L->depth && nf < 16; d++) {
            for (size_t j = 0; j < nl; j++) {
                layer_t *G = &all[j];
                if (!G->group || G->depth != d) continue;
                if (!memcmp(G->path, L->path, (size_t)d * sizeof(uint32_t))) { folders[nf++] = G->name; break; }
            }
        }
        long parent = -1;
        if (L->depth > 1)
            for (size_t j = 0; j < nl; j++) {
                layer_t *G = &all[j];
                if (G->group && G->depth == L->depth - 1 &&
                    !memcmp(G->path, L->path, (size_t)(L->depth - 1) * sizeof(uint32_t))) { parent = (long)j; break; }
            }
        if (L->group) {
            if (!first) fputc(',', m);
            first = 0;
            fprintf(m, "\n {\"index\": %zu, \"parent\": %ld, \"kind\": \"group\", \"name\": ", i, parent);
            json_str(m, L->name);
            fprintf(m, ", \"folder\": [");
            for (int d = 0; d < nf; d++) { if (d) fputc(',', m); json_str(m, folders[d]); }
            fprintf(m, "], \"visible\": %s, \"opacity\": %u", L->visible ? "true" : "false", L->opacity);
            if (L->mptr && L->apply_mask && L->w && L->h) {          /* a folder mask (GIMP 2.10+) */
                uint8_t *g = read_mask(L->mptr, L->w, L->h);
                if (g) {
                    uint8_t *rgba = (uint8_t *)malloc((size_t)L->w * L->h * 4);
                    if (rgba) {
                        for (size_t k = 0; k < (size_t)L->w * L->h; k++) {
                            rgba[k * 4] = rgba[k * 4 + 1] = rgba[k * 4 + 2] = g[k];
                            rgba[k * 4 + 3] = 255;
                        }
                        uint32_t ow, oh;
                        uint8_t *small = shrink(rgba, L->w, 0, 0, L->w, L->h, layer_max, &ow, &oh);
                        if (small) {
                            snprintf(buf, sizeof buf, "%s/mask_%zu.tga", outdir, i);
                            stbi_write_tga(buf, (int)ow, (int)oh, 4, small);
                            free(small);
                            fprintf(m, ", \"mask\": \"mask_%zu.tga\", \"mask_box\": [%d, %d, %u, %u]",
                                    i, L->x, L->y, L->w, L->h);
                        }
                        free(rgba);
                    }
                    free(g);
                }
            }
            fputc('}', m);
            continue;
        }
        if (!L->w || !L->h) continue;
        if (only >= 0 && (long)i != only) continue;
        uint8_t *rgba = read_pixels(L->hptr, L->w, L->h, L->type);
        if (!rgba) { failed++; continue; }
        if (L->mptr && L->apply_mask) {                             /* what you see: the layer through its mask */
            uint8_t *g = read_mask(L->mptr, L->w, L->h);
            if (g) {
                for (size_t k = 0; k < (size_t)L->w * L->h; k++) rgba[k * 4 + 3] = (uint8_t)(rgba[k * 4 + 3] * g[k] / 255);
                free(g);
            }
        }
        uint32_t x0, y0, x1, y1;
        if (!alpha_box(rgba, L->w, L->h, &x0, &y0, &x1, &y1)) { free(rgba); continue; }
        uint32_t ow, oh;
        uint8_t *small = shrink(rgba, L->w, x0, y0, x1 - x0, y1 - y0, layer_max, &ow, &oh);
        free(rgba);
        if (!small) { failed++; continue; }
        snprintf(buf, sizeof buf, "%s/layer_%zu.tga", outdir, i);
        stbi_write_tga(buf, (int)ow, (int)oh, 4, small);
        free(small);
        if (!first) fputc(',', m);
        first = 0;
        fprintf(m, "\n {\"index\": %zu, \"parent\": %ld, \"kind\": \"pixel\", \"name\": ", i, parent);
        json_str(m, L->name);
        fprintf(m, ", \"folder\": [");
        for (int d = 0; d < nf; d++) { if (d) fputc(',', m); json_str(m, folders[d]); }
        fprintf(m, "], \"visible\": %s, \"opacity\": %u, \"x\": %d, \"y\": %d, \"w\": %u, \"h\": %u, "
                   "\"file\": \"layer_%zu.tga\"}",
                L->visible ? "true" : "false", L->opacity, L->x + (int)x0, L->y + (int)y0, x1 - x0, y1 - y0, i);
        fflush(m);
    }
    fprintf(m, "\n], \"failed_layers\": %d}\n", failed);
    fclose(m);
    fclose(F);
    return 0;
}
