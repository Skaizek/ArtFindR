/* psd-layers: read a Photoshop PSD/PSB for ArtFindR with little memory.
 *
 *   psd-layers <file.psd> <outdir> [--preview] [--layers] [--max N] [--layer-max N]
 *
 * Writes into <outdir>:
 *   preview.tga      the merged picture Photoshop saved in the file, scaled down to --max (with --preview)
 *   layer_<i>.tga    every pixel/text/smart-object layer, cropped to what's painted, scaled down to --layer-max
 *   manifest.json    canvas size, and per layer: name, folder path, kind, visible, opacity, painted box, file
 *
 * Built on openpsd (MIT, github.com/warrengalyen/openpsd) with a small patch: while parsing, layer pixels are
 * NOT loaded; we read one layer at a time straight from the file, decode it, write it out and free it.
 * So memory stays around one layer, even for multi-gigabyte files. The file is opened read-only and never
 * written.
 */
#define _FILE_OFFSET_BITS 64
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <sys/stat.h>

#include "openpsd/psd.h"
#include "openpsd/psd_stream.h"
#include "psd_context.h"
#include "psd_alloc.h"

#define STB_IMAGE_WRITE_IMPLEMENTATION
#include "stb_image_write.h"

extern int openpsd_defer_layer_pixels;

/* ---------------------------------------------------------------- file stream */
static int64_t f_read(psd_stream_t *s, void *buf, size_t n, void *u) { (void)s; return (int64_t)fread(buf, 1, n, (FILE *)u); }
static int64_t f_write(psd_stream_t *s, const void *buf, size_t n, void *u) { (void)s; (void)buf; (void)n; (void)u; return -1; }
static int64_t f_seek(psd_stream_t *s, int64_t off, void *u) { (void)s; return fseeko((FILE *)u, (off_t)off, SEEK_SET) == 0 ? off : -1; }
static int64_t f_tell(psd_stream_t *s, void *u) { (void)s; return (int64_t)ftello((FILE *)u); }

/* ---------------------------------------------------------------- helpers */
static void json_str(FILE *o, const char *s, size_t n) {
    fputc('"', o);
    for (size_t i = 0; i < n; i++) {
        unsigned char c = (unsigned char)s[i];
        if (c == 0) break;
        if (c == '"' || c == '\\') { fputc('\\', o); fputc(c, o); }
        else if (c < 0x20) fprintf(o, "\\u%04x", c);
        else fputc(c, o);
    }
    fputc('"', o);
}

/* crop RGBA to the alpha bounding box; returns 0 if empty */
static int alpha_box(const uint8_t *px, uint32_t w, uint32_t h, uint32_t *x0, uint32_t *y0, uint32_t *x1, uint32_t *y1) {
    uint32_t a0 = w, b0 = h, a1 = 0, b1 = 0;
    for (uint32_t y = 0; y < h; y++) {
        const uint8_t *row = px + (size_t)y * w * 4;
        for (uint32_t x = 0; x < w; x++) {
            if (row[x * 4 + 3] > 8) {
                if (x < a0) a0 = x;
                if (x + 1 > a1) a1 = x + 1;
                if (y < b0) b0 = y;
                if (y + 1 > b1) b1 = y + 1;
            }
        }
    }
    if (a1 <= a0 || b1 <= b0) return 0;
    *x0 = a0; *y0 = b0; *x1 = a1; *y1 = b1;
    return 1;
}

/* box-filter downscale of a region (alpha-weighted, so transparent pixels don't darken edges) */
static uint8_t *shrink(const uint8_t *px, uint32_t stride_w, uint32_t x0, uint32_t y0, uint32_t w, uint32_t h,
                       uint32_t maxside, uint32_t *ow, uint32_t *oh) {
    double k = 1.0;
    uint32_t m = w > h ? w : h;
    if (maxside && m > maxside) k = (double)maxside / m;
    uint32_t W = (uint32_t)(w * k + 0.5), H = (uint32_t)(h * k + 0.5);
    if (W < 1) W = 1;
    if (H < 1) H = 1;
    uint8_t *out = (uint8_t *)malloc((size_t)W * H * 4);
    if (!out) return NULL;
    for (uint32_t Y = 0; Y < H; Y++) {
        uint32_t sy0 = (uint32_t)((uint64_t)Y * h / H), sy1 = (uint32_t)((uint64_t)(Y + 1) * h / H);
        if (sy1 <= sy0) sy1 = sy0 + 1;
        for (uint32_t X = 0; X < W; X++) {
            uint32_t sx0 = (uint32_t)((uint64_t)X * w / W), sx1 = (uint32_t)((uint64_t)(X + 1) * w / W);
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
            uint8_t *q = out + ((size_t)Y * W + X) * 4;
            if (a > 0) {
                q[0] = (uint8_t)(r / a + 0.5); q[1] = (uint8_t)(g / a + 0.5); q[2] = (uint8_t)(b / a + 0.5);
            } else {
                q[0] = q[1] = q[2] = 0;
            }
            q[3] = (uint8_t)(a / n + 0.5);
        }
    }
    *ow = W; *oh = H;
    return out;
}

/* 8-bit RGB / grayscale merged picture: shrink straight from the planes, without a full-size RGBA copy */
static uint8_t *shrink_planar8(const uint8_t *data, uint32_t w, uint32_t h, int gray, uint32_t maxside,
                               uint32_t *ow, uint32_t *oh) {
    double k = 1.0;
    uint32_t m = w > h ? w : h;
    if (maxside && m > maxside) k = (double)maxside / m;
    uint32_t W = (uint32_t)(w * k + 0.5), H = (uint32_t)(h * k + 0.5);
    if (W < 1) W = 1;
    if (H < 1) H = 1;
    uint8_t *out = (uint8_t *)malloc((size_t)W * H * 4);
    if (!out) return NULL;
    size_t plane = (size_t)w * h;
    for (uint32_t Y = 0; Y < H; Y++) {
        uint32_t sy0 = (uint32_t)((uint64_t)Y * h / H), sy1 = (uint32_t)((uint64_t)(Y + 1) * h / H);
        if (sy1 <= sy0) sy1 = sy0 + 1;
        for (uint32_t X = 0; X < W; X++) {
            uint32_t sx0 = (uint32_t)((uint64_t)X * w / W), sx1 = (uint32_t)((uint64_t)(X + 1) * w / W);
            if (sx1 <= sx0) sx1 = sx0 + 1;
            uint64_t acc[3] = {0, 0, 0}, n = 0;
            for (uint32_t sy = sy0; sy < sy1; sy++) {
                size_t o = (size_t)sy * w;
                for (uint32_t sx = sx0; sx < sx1; sx++) {
                    acc[0] += data[o + sx];
                    if (!gray) { acc[1] += data[plane + o + sx]; acc[2] += data[2 * plane + o + sx]; }
                    n++;
                }
            }
            uint8_t *q = out + ((size_t)Y * W + X) * 4;
            q[0] = (uint8_t)((acc[0] + n / 2) / n);
            q[1] = gray ? q[0] : (uint8_t)((acc[1] + n / 2) / n);
            q[2] = gray ? q[0] : (uint8_t)((acc[2] + n / 2) / n);
            q[3] = 255;
        }
    }
    *ow = W; *oh = H;
    return out;
}

/* read one layer's channel payloads from the file (deferred by the openpsd patch) */
static int load_layer(psd_document_t *doc, FILE *f, int32_t i) {
    psd_layer_record_t *L = &doc->layers.layers[i];
    for (size_t c = 0; c < L->channel_count; c++) {
        psd_layer_channel_data_t *ch = &L->channels[c];
        if (ch->compressed_data || ch->compressed_length == 0) continue;
        ch->compressed_data = (uint8_t *)psd_alloc_malloc(doc->allocator, ch->compressed_length);
        if (!ch->compressed_data) return 0;
        if (fseeko(f, (off_t)ch->file_offset, SEEK_SET) != 0 ||
            fread(ch->compressed_data, 1, ch->compressed_length, f) != ch->compressed_length) {
            return 0;
        }
    }
    return 1;
}

static void unload_layer(psd_document_t *doc, int32_t i) {
    psd_layer_record_t *L = &doc->layers.layers[i];
    for (size_t c = 0; c < L->channel_count; c++) {
        psd_layer_channel_data_t *ch = &L->channels[c];
        if (ch->decoded_data && ch->decoded_data != ch->compressed_data) psd_alloc_free(doc->allocator, ch->decoded_data);
        if (ch->compressed_data) psd_alloc_free(doc->allocator, ch->compressed_data);
        ch->decoded_data = NULL;
        ch->compressed_data = NULL;
        ch->decoded_length = 0;
        ch->is_decoded = false;
    }
}

/* ---------------------------------------------------------------- main */
int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "usage: psd-layers <file.psd> <outdir> [--preview] [--layers] [--max N] [--layer-max N] [--only N]\n");
        return 2;
    }
    const char *path = argv[1], *outdir = argv[2];
    int want_preview = 0, want_layers = 0;
    long only = -1;                                    /* --only N: just this layer (the viewer's full-size layer) */
    uint32_t maxside = 1800, layer_max = 1800;
    for (int a = 3; a < argc; a++) {
        if (!strcmp(argv[a], "--preview")) want_preview = 1;
        else if (!strcmp(argv[a], "--layers")) want_layers = 1;
        else if (!strcmp(argv[a], "--max") && a + 1 < argc) maxside = (uint32_t)atoi(argv[++a]);
        else if (!strcmp(argv[a], "--layer-max") && a + 1 < argc) layer_max = (uint32_t)atoi(argv[++a]);
        else if (!strcmp(argv[a], "--only") && a + 1 < argc) { only = atol(argv[++a]); want_layers = 1; }
    }

    FILE *f = fopen(path, "rb");                     /* read-only */
    if (!f) { perror("open"); return 3; }
    psd_stream_vtable_t vt = {f_read, f_write, f_seek, f_tell, NULL};
    psd_stream_t *s = psd_stream_create_custom(NULL, &vt, f);
    openpsd_defer_layer_pixels = 1;
    psd_status_t st = PSD_OK;
    psd_document_t *doc = psd_parse_ex(s, NULL, &st);
    if (!doc) { fprintf(stderr, "cannot parse PSD (status %d)\n", (int)st); return 4; }

    char buf[4096];
    snprintf(buf, sizeof buf, "%s/manifest.json", outdir);
    FILE *m = fopen(buf, "w");
    if (!m) { perror("manifest"); return 5; }
    fprintf(m, "{\"canvas\": [%u, %u], \"depth\": %u, \"mode\": %d, \"psb\": %s",
            doc->width, doc->height, doc->depth, (int)doc->color_mode, doc->is_psb ? "true" : "false");

    /* the merged picture Photoshop saved */
    if (want_preview && doc->composite.data && doc->depth == 8 &&
        ((doc->color_mode == PSD_COLOR_RGB && doc->channels >= 3) || doc->color_mode == PSD_COLOR_GRAYSCALE)) {
        uint32_t ow, oh;
        uint8_t *small = shrink_planar8(doc->composite.data, doc->width, doc->height,
                                        doc->color_mode == PSD_COLOR_GRAYSCALE, maxside, &ow, &oh);
        if (small) {
            snprintf(buf, sizeof buf, "%s/preview.tga", outdir);
            stbi_write_tga(buf, (int)ow, (int)oh, 4, small);
            free(small);
            fprintf(m, ", \"preview\": \"preview.tga\"");
        }
        psd_alloc_free(doc->allocator, doc->composite.data);
        doc->composite.data = NULL;
    } else if (want_preview && doc->composite.data) {
        size_t need = 0;
        psd_document_render_composite_rgba8(doc, NULL, 0, &need);
        uint8_t *rgba = need ? (uint8_t *)malloc(need) : NULL;
        if (rgba && psd_document_render_composite_rgba8(doc, rgba, need, NULL) == PSD_OK) {
            uint32_t ow, oh;
            uint8_t *small = shrink(rgba, doc->width, 0, 0, doc->width, doc->height, maxside, &ow, &oh);
            free(rgba);
            rgba = NULL;
            if (small) {
                snprintf(buf, sizeof buf, "%s/preview.tga", outdir);
                stbi_write_tga(buf, (int)ow, (int)oh, 4, small);
                free(small);
                fprintf(m, ", \"preview\": \"preview.tga\"");
            }
        }
        free(rgba);
        /* the merged picture isn't needed any more */
        if (doc->composite.data) { psd_alloc_free(doc->allocator, doc->composite.data); doc->composite.data = NULL; }
    }

    fprintf(m, ", \"layers\": [");
    int first = 1, failed = 0;
    if (want_layers) {
        int32_t n = 0;
        psd_document_get_layer_count(doc, &n);
        /* folder path: the file lists layers bottom to top, a folder's end marker before its contents
         * and the folder itself after them; walk top to bottom to know which folder each layer is in */
        const char *stack[64];
        size_t stack_len[64];
        int32_t stack_idx[64];
        int depth = 0;
        for (int32_t i = n - 1; i >= 0; i--) {
            psd_layer_type_t type = PSD_LAYER_TYPE_PIXEL;
            psd_document_get_layer_type(doc, i, &type);
            const uint8_t *name = NULL;
            size_t name_len = 0;
            psd_document_get_layer_name(doc, i, &name, &name_len);
            uint8_t opacity = 255, flags = 0;
            psd_document_get_layer_properties(doc, i, &opacity, &flags);
            int32_t t = 0, l = 0, b = 0, r = 0;
            psd_document_get_layer_bounds(doc, i, &t, &l, &b, &r);
            int visible = !(flags & 0x02);

            if (type == PSD_LAYER_TYPE_GROUP_START) {
                if (!first) fputc(',', m);
                first = 0;
                fprintf(m, "\n {\"index\": %d, \"parent\": %d, \"kind\": \"group\", \"name\": ", i,
                        depth ? stack_idx[depth - 1] : -1);
                json_str(m, (const char *)name, name_len);
                fprintf(m, ", \"folder\": [");
                for (int d = 0; d < depth; d++) { if (d) fputc(',', m); json_str(m, stack[d], stack_len[d]); }
                fprintf(m, "], \"visible\": %s, \"opacity\": %u}", visible ? "true" : "false", opacity);
                if (depth < 64) {
                    stack[depth] = (const char *)name; stack_len[depth] = name ? name_len : 0; stack_idx[depth] = i;
                    depth++;
                }
                continue;
            }
            if (type == PSD_LAYER_TYPE_GROUP_END) {
                if (depth > 0) depth--;
                continue;
            }
            if (type == PSD_LAYER_TYPE_ADJUSTMENT || type == PSD_LAYER_TYPE_FILL || type == PSD_LAYER_TYPE_3D ||
                type == PSD_LAYER_TYPE_VIDEO || type == PSD_LAYER_TYPE_EMPTY)
                continue;
            if (r <= l || b <= t) continue;
            if (only >= 0 && i != only) continue;      /* folders above are still walked, for the names */

            if (!load_layer(doc, f, i)) { unload_layer(doc, i); failed++; continue; }
            size_t need = 0;
            psd_document_render_layer_rgba8(doc, i, NULL, 0, &need);
            uint8_t *rgba = need ? (uint8_t *)malloc(need) : NULL;
            int ok = rgba && psd_document_render_layer_rgba8(doc, i, rgba, need, NULL) == PSD_OK;
            unload_layer(doc, i);                    /* free the file data before working on the picture */
            if (!ok) { free(rgba); failed++; continue; }
            uint32_t lw = (uint32_t)(r - l), lh = (uint32_t)(b - t), x0, y0, x1, y1;
            /* layers without their own transparency are fully opaque (e.g. the Background layer) */
            if (!alpha_box(rgba, lw, lh, &x0, &y0, &x1, &y1)) { free(rgba); continue; }
            uint32_t ow, oh;
            uint8_t *small = shrink(rgba, lw, x0, y0, x1 - x0, y1 - y0, layer_max, &ow, &oh);
            free(rgba);
            if (!small) { failed++; continue; }
            snprintf(buf, sizeof buf, "%s/layer_%d.tga", outdir, i);
            stbi_write_tga(buf, (int)ow, (int)oh, 4, small);
            free(small);
            if (!first) fputc(',', m);
            first = 0;
            fprintf(m, "\n {\"index\": %d, \"parent\": %d, \"kind\": \"%s\", \"name\": ", i,
                    depth ? stack_idx[depth - 1] : -1,
                    type == PSD_LAYER_TYPE_TEXT ? "text" : type == PSD_LAYER_TYPE_SMART_OBJECT ? "smartobject" : "pixel");
            json_str(m, (const char *)name, name_len);
            fprintf(m, ", \"folder\": [");
            for (int d = 0; d < depth; d++) { if (d) fputc(',', m); json_str(m, stack[d], stack_len[d]); }
            fprintf(m, "], \"visible\": %s, \"opacity\": %u, \"x\": %d, \"y\": %d, \"w\": %u, \"h\": %u, "
                       "\"file\": \"layer_%d.tga\"}",
                    visible ? "true" : "false", opacity, l + (int)x0, t + (int)y0, x1 - x0, y1 - y0, i);
            fflush(m);
        }
    }
    fprintf(m, "\n], \"failed_layers\": %d}\n", failed);
    fclose(m);
    psd_document_free(doc);
    psd_stream_destroy(s);
    fclose(f);
    return 0;
}
