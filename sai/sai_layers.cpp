// sai-layers: read a PaintTool SAI 1 (.sai) document with libsai and write
//   <outdir>/composite.tga   the picture rebuilt from its layers, the way SAI stacks them
//   <outdir>/layer_<n>.tga   every raster layer on its own (with --layers), hidden ones too
//   <outdir>/manifest.json   canvas size + one entry per layer
//
// Only reads the input file. The rebuild follows SAI's layer stack:
//   * folders are composited on their own, then blended into the folder below (their own blend mode and opacity)
//   * blend modes Normal, Multiply, Screen, Overlay, Luminosity, Shade, Lumi & Shade, Binary Color
//   * clipping layers are clipped to the nearest non-clipping layer (or folder) below them in the same folder
//   * hidden layers / folders are left out, and so are layers clipped to a hidden one
//   * layer masks (on layers and folders), decoded from /sublayers (libsai doesn't read their pixels)
//   * linework (vector) layers: their pen strokes are drawn (see DrawLinework)
// Not drawn: paper texture. Linework layers only count as missing ("linework_layers" in the manifest) when the
// picture isn't rebuilt (--no-composite); the app then keeps SAI's thumbnail ("linework_layers", "mask_layers"), so the app can fall back to SAI's own
// thumbnail rather than show a picture with missing lines.
//
// Memory: layers are read one at a time and shrunk to the output size before blending, so even big sketchbooks
// with hundreds of layers only need a few output-sized buffers (one per open folder).
//
// Raster decoding (RLE tiles) follows libsai's samples/Document.cpp by Wunkolo (MIT).
// SPDX-License-Identifier: MIT

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <map>
#include <memory>
#include <string>
#include <vector>

#include <sai.hpp>

#define STB_IMAGE_WRITE_IMPLEMENTATION
#include "stb_image_write.h"

namespace fs = std::filesystem;

// Paths on the command line and in file names are UTF-8. On Windows (desktop app) std::filesystem would read a
// narrow string in the C library's code page, so a folder like "Rysunki/Łódź" would break: convert explicitly.
#ifdef _WIN32
static fs::path ArgPath(const char* S) { return fs::u8path(S); }
static std::string NarrowPath(const fs::path& P) { const auto U = P.u8string(); return std::string(U.begin(), U.end()); }
#else
static fs::path ArgPath(const char* S) { return fs::path(S); }
static std::string NarrowPath(const fs::path& P) { return P.string(); }
#endif

struct LayerInfo
{
	std::uint32_t id = 0, parent = 0, type = 0;
	std::string   name;
	bool          visible = true, clipping = false;
	float         opacity = 1.0f;
	std::int32_t  x = 0, y = 0;
	std::uint32_t w = 0, h = 0;
	std::unique_ptr<std::uint32_t[]> pixels; // premultiplied BGRA, w*h (only kept for compositing)
	std::string   file;                       // written layer image (with --layers)
	std::uint32_t tx = 0, ty = 0, tw = 0, th = 0; // painted area inside the layer
	bool          raster = false;
};

static void RLEDecompressStride(std::byte* Dst, const std::byte* Src, std::size_t SrcSize, std::size_t Stride,
                                std::size_t StrideCount, std::size_t Channel)
{
	Dst += Channel;
	std::size_t Written = 0;
	const std::byte* End = Src + SrcSize;
	while( Written < StrideCount && Src < End )
	{
		std::uint8_t Length = std::to_integer<std::uint8_t>(*Src++);
		if( Length == 128 ) continue;
		if( Length < 128 )
		{
			Length++;
			for( ; Length && Written < StrideCount && Src < End; --Length, ++Written )
			{
				*Dst = *Src++;
				Dst += Stride;
			}
		}
		else
		{
			Length ^= 0xFF;
			Length += 2;
			if( Src >= End ) break;
			const std::byte V = *Src++;
			for( ; Length && Written < StrideCount; --Length, ++Written )
			{
				*Dst = V;
				Dst += Stride;
			}
		}
	}
}

// Decode a raster layer from its data, read into memory in one go. (Reading it piece by piece through libsai was
// very slow: every Seek walks the file's page chain from the start, so big layers took minutes.)
static std::unique_ptr<std::uint32_t[]> ReadRaster(const sai::LayerHeader& H, const std::vector<std::byte>& Data)
{
	constexpr std::size_t T = 32;
	const std::size_t TX = H.Bounds.Width / T, TY = H.Bounds.Height / T;
	if( !TX || !TY || TX * TY > 1u << 22 || Data.size() < TX * TY ) return nullptr;
	const std::byte* P = Data.data();
	const std::byte* End = Data.data() + Data.size();
	const std::byte* TileMap = P;
	P += TX * TY;
	auto U16 = [&](std::uint16_t& V) {
		if( End - P < 2 ) return false;
		std::memcpy(&V, P, 2);
		P += 2;
		return true;
	};
	auto Img = std::make_unique<std::uint32_t[]>(std::size_t(H.Bounds.Width) * H.Bounds.Height);
	std::array<std::byte, 0x1000> Decomp{};
	for( std::size_t ty = 0; ty < TY; ++ty )
		for( std::size_t tx = 0; tx < TX; ++tx )
		{
			if( !std::to_integer<std::uint8_t>(TileMap[tx + ty * TX]) ) continue;
			Decomp.fill(std::byte{0});
			std::uint8_t Ch = 0;
			std::uint16_t Size = 0;
			while( U16(Size) )
			{
				if( Size > 0x1000 || End - P < Size ) return Img;
				RLEDecompressStride(Decomp.data(), P, Size, 4, 0x1000 / 4, Ch);
				P += Size;
				if( ++Ch >= 4 )
				{
					for( int k = 0; k < 4; k++ )
					{
						std::uint16_t Skip = 0;
						if( !U16(Skip) || End - P < Skip ) return Img;
						P += Skip;
					}
					break;
				}
			}
			const auto* Src = reinterpret_cast<const std::uint32_t*>(Decomp.data());
			for( std::size_t k = 0; k < T * T; k++ )
				Img[(tx * T + k % T) + (ty * T + k / T) * H.Bounds.Width] = Src[k];
		}
	return Img;
}

static std::string JsonEscape(const std::string& S)
{
	std::string O;
	for( unsigned char c : S )
	{
		if( c == '"' || c == '\\' ) { O += '\\'; O += char(c); }
		else if( c < 0x20 ) { char b[8]; std::snprintf(b, sizeof b, "\\u%04x", c); O += b; }
		else O += char(c);
	}
	return O;
}

// area-average downscale of a premultiplied float canvas into straight RGBA bytes
static std::vector<std::uint8_t> Downscale(const std::vector<float>& C, std::uint32_t W, std::uint32_t H,
                                           std::uint32_t& OW, std::uint32_t& OH, std::uint32_t Max)
{
	const double S = std::max(1.0, double(std::max(W, H)) / Max);
	OW = std::max<std::uint32_t>(1, std::uint32_t(W / S));
	OH = std::max<std::uint32_t>(1, std::uint32_t(H / S));
	std::vector<double> Acc(std::size_t(OW) * OH * 4, 0.0), Cnt(std::size_t(OW) * OH, 0.0);
	for( std::uint32_t y = 0; y < H; y++ )
	{
		const std::uint32_t oy = std::min(OH - 1, std::uint32_t(y / S));
		for( std::uint32_t x = 0; x < W; x++ )
		{
			const std::uint32_t ox = std::min(OW - 1, std::uint32_t(x / S));
			const std::size_t o = std::size_t(oy) * OW + ox, i = (std::size_t(y) * W + x) * 4;
			for( int k = 0; k < 4; k++ ) Acc[o * 4 + k] += C[i + k];
			Cnt[o] += 1;
		}
	}
	std::vector<std::uint8_t> Out(std::size_t(OW) * OH * 4);
	for( std::size_t o = 0; o < std::size_t(OW) * OH; o++ )
	{
		const double a = Acc[o * 4 + 3] / Cnt[o];
		for( int k = 0; k < 3; k++ )
			Out[o * 4 + k] = a > 1e-6 ? std::uint8_t(std::clamp(Acc[o * 4 + k] / Cnt[o] / a * 255.0 + 0.5, 0.0, 255.0)) : 0;
		Out[o * 4 + 3] = std::uint8_t(std::clamp(a * 255.0 + 0.5, 0.0, 255.0));
	}
	return Out;
}

static std::vector<std::uint8_t> Downscale(const std::vector<float>& C, std::uint32_t W, std::uint32_t H,
                                           std::uint32_t& OW, std::uint32_t& OH, std::uint32_t Max);

// crop a layer to its painted area, downscale, write layer_<n>.tga
static void WriteLayer(LayerInfo& L, const fs::path& OutDir, std::size_t Index, std::uint32_t Max)
{
	std::uint32_t x0 = L.w, y0 = L.h, x1 = 0, y1 = 0;
	for( std::uint32_t y = 0; y < L.h; y++ )
		for( std::uint32_t x = 0; x < L.w; x++ )
			if( L.pixels[std::size_t(y) * L.w + x] >> 24 )
			{
				x0 = std::min(x0, x); y0 = std::min(y0, y); x1 = std::max(x1, x); y1 = std::max(y1, y);
			}
	if( x1 < x0 ) return; // empty layer
	L.tx = x0; L.ty = y0; L.tw = x1 - x0 + 1; L.th = y1 - y0 + 1;
	std::vector<float> Crop(std::size_t(L.tw) * L.th * 4);
	for( std::uint32_t y = 0; y < L.th; y++ )
		for( std::uint32_t x = 0; x < L.tw; x++ )
		{
			const std::uint32_t px = L.pixels[std::size_t(y + y0) * L.w + (x + x0)];
			float* d = &Crop[(std::size_t(y) * L.tw + x) * 4];
			d[0] = ((px >> 16) & 0xFF) / 255.0f; d[1] = ((px >> 8) & 0xFF) / 255.0f;
			d[2] = (px & 0xFF) / 255.0f; d[3] = (px >> 24) / 255.0f;
		}
	std::uint32_t LW = 0, LH = 0;
	const auto Small = Downscale(Crop, L.tw, L.th, LW, LH, Max);
	L.file = "layer_" + std::to_string(Index) + ".tga";
	stbi_write_tga(NarrowPath(OutDir / L.file).c_str(), LW, LH, 4, Small.data());
}

static std::uint32_t Tag4(const char* s) { return (std::uint32_t(s[0]) << 24) | (std::uint32_t(s[1]) << 16) | (std::uint32_t(s[2]) << 8) | std::uint32_t(s[3]); }

// A layer mask (SAI 1 keeps them in /sublayers): the same 32x32 tiles and RLE as paint layers, but two channels,
// the low and high byte of a 16-bit value per pixel, where 16384 = fully shown and 0 = hidden. Worked out from a
// real file and checked against SAI's own export. Returns the mask shrunk onto the output grid (0..1).
static std::vector<float> ReadMask(const sai::LayerHeader& H, const std::vector<std::byte>& Data, std::int32_t X,
                                   std::int32_t Y, const struct Grid& G, std::uint32_t CW, std::uint32_t CH);

// one blended channel, straight colours 0..1
static inline float BlendCh(std::uint32_t Mode, float b, float s)
{
	switch( Mode )
	{
	case 0x6D756C20: return b * s;                                          // 'mul ' Multiply
	case 0x7363726E: return b + s - b * s;                                  // 'scrn' Screen
	case 0x6F766572: return b <= 0.5f ? 2 * b * s : 1 - 2 * (1 - b) * (1 - s); // 'over' Overlay
	case 0x61646420: return std::min(1.0f, b + s);                          // 'add ' Luminosity (linear dodge)
	case 0x73756220: return std::max(0.0f, b + s - 1);                      // 'sub ' Shade (linear burn)
	case 0x61647362: return std::clamp(b + 2 * s - 1, 0.0f, 1.0f);          // 'adsb' Lumi & Shade (linear light)
	default: return s;                                                      // Normal, Binary Color, Pass Through
	}
}

// grid = the output picture (W x H, premultiplied RGBA floats)
struct Grid
{
	std::uint32_t W = 0, H = 0;
	double S = 1;                           // canvas pixels per output pixel
	std::vector<float> Cnt;                 // canvas pixels that fall into each output pixel
};

// blend premultiplied source Src onto premultiplied Dst with mode/opacity, optionally masked by Mask (alpha 0..1)
static void BlendInto(std::vector<float>& Dst, const std::vector<float>& Src, std::uint32_t Mode, float Opacity,
                      const std::vector<float>* Mask)
{
	const std::size_t N = Dst.size() / 4;
	const bool Binary = Mode == 0x6362696E; // 'cbin'
	for( std::size_t i = 0; i < N; i++ )
	{
		const float* s = &Src[i * 4];
		float sa = s[3];
		if( sa <= 0.0f ) continue;
		float k = Opacity * (Mask ? (*Mask)[i] : 1.0f);
		if( k <= 0.0f ) continue;
		float cs[3] = {s[0] / sa, s[1] / sa, s[2] / sa};
		if( Binary ) sa = sa >= 0.5f ? 1.0f : 0.0f;
		const float as = std::min(1.0f, sa * k);
		float* d = &Dst[i * 4];
		const float ab = d[3];
		for( int c = 0; c < 3; c++ )
		{
			const float cb = ab > 0 ? std::clamp(d[c] / ab, 0.0f, 1.0f) : 0.0f;
			const float B = BlendCh(Mode, cb, std::clamp(cs[c], 0.0f, 1.0f));
			d[c] = as * (1 - ab) * cs[c] + as * ab * B + (1 - as) * d[c];
		}
		d[3] = as + ab * (1 - as);
	}
}

// shrink a decoded layer (premultiplied BGRA at canvas position x,y) onto the output grid
static std::vector<float> ToGrid(const LayerInfo& L, const Grid& G, std::uint32_t CW, std::uint32_t CH)
{
	std::vector<float> Out(std::size_t(G.W) * G.H * 4, 0.0f);
	for( std::uint32_t ly = 0; ly < L.h; ly++ )
	{
		const std::int64_t cy = std::int64_t(L.y) + ly;
		if( cy < 0 || cy >= CH ) continue;
		const std::uint32_t oy = std::min(G.H - 1, std::uint32_t(cy / G.S));
		for( std::uint32_t lx = 0; lx < L.w; lx++ )
		{
			const std::uint32_t px = L.pixels[std::size_t(ly) * L.w + lx];
			if( !(px >> 24) ) continue;
			const std::int64_t cx = std::int64_t(L.x) + lx;
			if( cx < 0 || cx >= CW ) continue;
			const std::uint32_t ox = std::min(G.W - 1, std::uint32_t(cx / G.S));
			float* d = &Out[(std::size_t(oy) * G.W + ox) * 4];
			d[0] += ((px >> 16) & 0xFF) / 255.0f; d[1] += ((px >> 8) & 0xFF) / 255.0f;
			d[2] += (px & 0xFF) / 255.0f;         d[3] += (px >> 24) / 255.0f;
		}
	}
	for( std::size_t i = 0; i < std::size_t(G.W) * G.H; i++ )
		for( int k = 0; k < 4; k++ ) Out[i * 4 + k] /= G.Cnt[i];
	return Out;
}

static std::vector<float> ReadMask(const sai::LayerHeader& H, const std::vector<std::byte>& Data, std::int32_t X,
                                   std::int32_t Y, const Grid& G, std::uint32_t CW, std::uint32_t CH)
{
	std::vector<float> Out(std::size_t(G.W) * G.H, 0.0f);
	constexpr std::size_t T = 32;
	const std::size_t TX = H.Bounds.Width / T, TY = H.Bounds.Height / T;
	if( !TX || !TY || TX * TY > 1u << 22 || Data.size() < TX * TY ) return Out;
	const std::byte* P = Data.data() + TX * TY;
	const std::byte* End = Data.data() + Data.size();
	std::array<std::byte, 0x400> Lo{}, Hi{};
	for( std::size_t t = 0; t < TX * TY; t++ )
	{
		if( !std::to_integer<std::uint8_t>(Data[t]) ) continue;
		for( int ch = 0; ch < 2; ch++ )
		{
			std::uint16_t Size = 0;
			if( End - P < 2 ) return Out;
			std::memcpy(&Size, P, 2);
			P += 2;
			if( Size > 0x1000 || End - P < Size ) return Out;
			auto& Dst = ch ? Hi : Lo;
			Dst.fill(std::byte{0});
			RLEDecompressStride(Dst.data(), P, Size, 1, 0x400, 0);
			P += Size;
		}
		const std::size_t tx = t % TX, ty = t / TX;
		for( std::size_t k = 0; k < T * T; k++ )
		{
			const std::int64_t cx = X + std::int64_t(tx * T + k % T), cy = Y + std::int64_t(ty * T + k / T);
			if( cx < 0 || cy < 0 || cx >= CW || cy >= CH ) continue;
			const float v = std::min(1.0f, float(std::to_integer<std::uint8_t>(Lo[k]) |
			                                     (std::to_integer<std::uint8_t>(Hi[k]) << 8)) / 16384.0f);
			Out[std::size_t(std::min(G.H - 1, std::uint32_t(cy / G.S))) * G.W + std::min(G.W - 1, std::uint32_t(cx / G.S))] += v;
		}
	}
	for( std::size_t i = 0; i < Out.size(); i++ ) Out[i] /= G.Cnt[i];
	return Out;
}

static void ApplyMask(std::vector<float>& Buf, const std::vector<float>& M)
{
	for( std::size_t i = 0; i < M.size(); i++ )
		for( int k = 0; k < 4; k++ ) Buf[i * 4 + k] *= M[i];
}

// ---- linework (vector) layers
// SAI 1 stores only the pen strokes. Format, worked out from real files (no public description exists):
//   per stroke: u32 id, u32 16 (bytes per point), u32 point count, u32 ?, then a 26-byte header
//   (pen size at bytes 2-3; colour as 0x80,B,0x80,G,0x80,R at bytes 14-19), then the points:
//   i32 x, i32 y (16.16 fixed, canvas pixels + 8), u32 pressure (65536 = 1), u32 flags (bit 15: smooth point,
//   otherwise a sharp corner).
// Drawn like SAI: a curve through smooth points (straight into corners), thickness changing linearly between
// points (radius = size / 2 x pressure), round soft-edged dots stamped densely along it; where hundreds overlap
// (the sides) the edge is hard, at the ends it stays soft. Checked against SAI's own export of a test file with
// sizes 3-180, seven colours, pressure tapers and corners: average difference ~1/255.
static void DrawLinework(const std::vector<std::byte>& Data, const Grid& G, std::vector<float>& Px)
{
	struct Pt { double x, y, p; bool smooth; };
	std::size_t P = 0;
	auto U32 = [&](std::size_t At) { std::uint32_t V; std::memcpy(&V, Data.data() + At, 4); return V; };
	std::vector<float> T;
	while( P + 42 <= Data.size() )
	{
		const std::uint32_t PointSize = U32(P + 4), N = U32(P + 8);
		if( PointSize != 16 || !N || P + 42 + std::size_t(N) * 16 > Data.size() ) break;
		const std::byte* H = Data.data() + P + 16;
		const double Size = double(std::to_integer<std::uint8_t>(H[2]) | (std::to_integer<std::uint8_t>(H[3]) << 8));
		const float Col[3] = {std::to_integer<std::uint8_t>(H[19]) / 255.0f, std::to_integer<std::uint8_t>(H[17]) / 255.0f,
		                      std::to_integer<std::uint8_t>(H[15]) / 255.0f};
		std::vector<Pt> Pts(N);
		for( std::uint32_t i = 0; i < N; i++ )
		{
			std::int32_t X, Y;
			const std::size_t A = P + 42 + std::size_t(i) * 16;
			std::memcpy(&X, Data.data() + A, 4);
			std::memcpy(&Y, Data.data() + A + 4, 4);
			Pts[i] = {X / 65536.0 - 8, Y / 65536.0 - 8, U32(A + 8) / 65536.0, (U32(A + 12) & 0x8000) != 0};
		}
		P += 42 + std::size_t(N) * 16;
		// path: Catmull-Rom between points, straight into corners; pressure linear
		std::vector<Pt> Path;
		for( std::size_t i = 0; i + 1 < Pts.size(); i++ )
		{
			const Pt& p1 = Pts[i]; const Pt& p2 = Pts[i + 1];
			const Pt& p0 = (i > 0 && p1.smooth) ? Pts[i - 1] : p1;
			const Pt& p3 = (i + 2 < Pts.size() && p2.smooth) ? Pts[i + 2] : p2;
			const int L = std::max(1, int(std::hypot(p2.x - p1.x, p2.y - p1.y) / 0.25));
			for( int k = 0; k < L; k++ )
			{
				const double t = double(k) / L, t2 = t * t, t3 = t2 * t;
				auto C = [&](double a, double b, double c, double d) {
					return 0.5 * (2 * b + (-a + c) * t + (2 * a - 5 * b + 4 * c - d) * t2 + (-a + 3 * b - 3 * c + d) * t3);
				};
				Path.push_back({C(p0.x, p1.x, p2.x, p3.x), C(p0.y, p1.y, p2.y, p3.y), p1.p + (p2.p - p1.p) * t, true});
			}
		}
		Path.push_back(Pts.back());
		// stamps: soft-edged dots (edge fades over 45 % of the radius), piled up
		T.assign(std::size_t(G.W) * G.H, 1.0f);
		std::uint32_t bx0 = G.W, by0 = G.H, bx1 = 0, by1 = 0;
		double Acc = 1e9;
		for( std::size_t i = 0; i < Path.size(); i++ )
		{
			const double r = Size / 2 * std::max(0.0, Path[i].p);
			if( i ) Acc += std::hypot(Path[i].x - Path[i - 1].x, Path[i].y - Path[i - 1].y);
			if( !(Acc >= std::max(0.25, 0.005 * r) || i + 1 == Path.size()) || r <= 0 ) continue;
			Acc = 0;
			const double gx = Path[i].x / G.S, gy = Path[i].y / G.S, gr = r / G.S;
			const double w = std::max(1.0, 0.45 * gr);
			const int x0 = std::max(0, int(gx - gr - 1)), x1 = std::min(int(G.W) - 1, int(gx + gr + 1));
			const int y0 = std::max(0, int(gy - gr - 1)), y1 = std::min(int(G.H) - 1, int(gy + gr + 1));
			for( int y = y0; y <= y1; y++ )
				for( int x = x0; x <= x1; x++ )
				{
					const double d = std::hypot(x + 0.5 - gx, y + 0.5 - gy);
					const double a = std::clamp((gr - d) / w, 0.0, 1.0);
					if( a > 0 ) T[std::size_t(y) * G.W + x] *= float(1 - a);
				}
			bx0 = std::min<std::uint32_t>(bx0, x0); by0 = std::min<std::uint32_t>(by0, y0);
			bx1 = std::max<std::uint32_t>(bx1, x1); by1 = std::max<std::uint32_t>(by1, y1);
		}
		for( std::uint32_t y = by0; y <= by1 && y < G.H; y++ )
			for( std::uint32_t x = bx0; x <= bx1 && x < G.W; x++ )
			{
				const std::size_t i = std::size_t(y) * G.W + x;
				const float a = 1 - T[i];
				if( a <= 0 ) continue;
				float* d = &Px[i * 4];
				for( int c = 0; c < 3; c++ ) d[c] = Col[c] * a + d[c] * (1 - a);
				d[3] = a + d[3] * (1 - a);
			}
	}
}

static std::vector<float> AlphaOf(const std::vector<float>& B)
{
	std::vector<float> A(B.size() / 4);
	for( std::size_t i = 0; i < A.size(); i++ ) A[i] = B[i * 4 + 3];
	return A;
}

// one open folder while streaming through the layers (the canvas itself is the bottom one)
struct Level
{
	std::uint32_t id = 0, blend = 0;
	bool visible = true, clipping = false;
	float opacity = 1.0f;
	std::vector<float> buf;                 // what has been stacked inside this folder so far
	std::vector<float> base;                // alpha of the current clipping base in this folder
	bool baseVisible = false, hasBase = false;
};

int main(int argc, char* argv[])
{
	if( argc < 3 )
	{
		std::puts("usage: sai-layers <file.sai> <outdir> [--layers] [--no-composite] [--max <px>] [--layer-max <px>] [--only <n>]");
		return 2;
	}
	const fs::path In = ArgPath(argv[1]), OutDir = ArgPath(argv[2]);
	bool WantLayers = false, WantComposite = true;
	long Only = -1;                    // --only N: just this layer, nothing else decoded (the viewer's full-size layer)
	std::uint32_t Max = 2048, LayerMax = 1024;
	for( int i = 3; i < argc; i++ )
	{
		if( !std::strcmp(argv[i], "--layers") ) WantLayers = true;
		else if( !std::strcmp(argv[i], "--no-composite") ) WantComposite = false;
		else if( !std::strcmp(argv[i], "--layer-max") && i + 1 < argc ) LayerMax = std::max(64, std::atoi(argv[++i]));
		else if( !std::strcmp(argv[i], "--max") && i + 1 < argc ) Max = std::max(64, std::atoi(argv[++i]));
		else if( !std::strcmp(argv[i], "--only") && i + 1 < argc ) { Only = std::atol(argv[++i]); WantLayers = true; WantComposite = false; }
	}
	// experiments (not used by the app): how clipping takes the base's opacity, folders isolated or not
	const bool ClipWithBaseOpacity = std::getenv("SAI_CLIP_BASE_OPACITY") != nullptr;
	const bool PassThroughFolders = std::getenv("SAI_PASS_THROUGH") != nullptr;
	sai::Document Doc(In);
	if( !Doc.IsOpen() )
	{
		std::printf("cannot open %s as a SAI 1 document\n", NarrowPath(In).c_str());
		return 1;
	}
	const auto [CW, CH] = Doc.GetCanvasSize();
	if( !CW || !CH || std::uint64_t(CW) * CH > 400'000'000ull )
	{
		std::printf("unusual canvas size %ux%u\n", CW, CH);
		return 1;
	}
	fs::create_directories(OutDir);

	Grid G;
	G.S = std::max(1.0, double(std::max(CW, CH)) / Max);
	G.W = std::max<std::uint32_t>(1, std::uint32_t(CW / G.S));
	G.H = std::max<std::uint32_t>(1, std::uint32_t(CH / G.S));
	if( WantComposite )
	{
		G.Cnt.assign(std::size_t(G.W) * G.H, 0.0f);
		std::vector<float> ColCnt(G.W, 0.0f), RowCnt(G.H, 0.0f);
		for( std::uint32_t x = 0; x < CW; x++ ) ColCnt[std::min(G.W - 1, std::uint32_t(x / G.S))] += 1;
		for( std::uint32_t y = 0; y < CH; y++ ) RowCnt[std::min(G.H - 1, std::uint32_t(y / G.S))] += 1;
		for( std::uint32_t y = 0; y < G.H; y++ )
			for( std::uint32_t x = 0; x < G.W; x++ ) G.Cnt[std::size_t(y) * G.W + x] = ColCnt[x] * RowCnt[y];
	}
	const std::size_t GN = std::size_t(G.W) * G.H;

	std::vector<LayerInfo> Layers;
	std::map<std::uint32_t, std::size_t> ById;
	std::map<std::uint32_t, std::uint32_t> BlendOf;
	int Skipped = 0, Linework = 0, Masks = 0, Used = 0;
	std::map<std::uint32_t, int> ModesUsed;

	// layer masks, by the layer or folder they belong to
	std::map<std::uint32_t, std::vector<float>> MaskOf;
	if( WantComposite )
		Doc.IterateSubLayerFiles([&](sai::VirtualFileEntry& F) {
			const sai::LayerHeader H = F.Read<sai::LayerHeader>();
			std::uint32_t Tag = 0, TagSize = 0, Owner = 0, Flags = 1;
			while( F.Read<std::uint32_t>(Tag) && Tag )
			{
				F.Read<std::uint32_t>(TagSize);
				if( Tag == sai::Tag("plid") ) F.Read<std::uint32_t>(Owner);
				else if( Tag == sai::Tag("lmfl") ) F.Read<std::uint32_t>(Flags);
				else F.Seek(F.Tell() + TagSize);
			}
			if( static_cast<sai::LayerType>(H.Type) != sai::LayerType::Mask ) return true;
			// a disabled mask ("lmfl" bit 0 off) changes nothing
			if( !Owner || !(Flags & 1) || !H.Visible ) return true;
			std::vector<std::byte> Data(F.GetSize() > F.Tell() ? F.GetSize() - F.Tell() : 0);
			Data.resize(F.Read(std::span(Data)));
			MaskOf[Owner] = ReadMask(H, Data, H.Bounds.X - 8, H.Bounds.Y - 8, G, CW, CH);
			return true;
		});

	std::vector<Level> Stack(1);
	if( WantComposite ) Stack[0].buf.assign(GN * 4, 0.0f);

	// a finished folder goes into the folder below it
	auto Close = [&]() {
		Level L = std::move(Stack.back());
		Stack.pop_back();
		Level& P = Stack.back();
		if( !WantComposite ) return;
		if( L.blend == Tag4("pass") )
		{
			// a pass-through folder was stacked straight on top of what's below it: it replaces that
			if( L.visible ) P.buf = std::move(L.buf);
			return;
		}
		if( auto M = MaskOf.find(L.id); M != MaskOf.end() ) ApplyMask(L.buf, M->second);
		const bool Show = L.visible && (!L.clipping || (P.hasBase && P.baseVisible));
		if( Show )
		{
			BlendInto(P.buf, L.buf, L.blend, L.opacity, L.clipping ? &P.base : nullptr);
			++ModesUsed[L.blend];
		}
		if( !L.clipping )
		{
			P.base = AlphaOf(L.buf);
			if( ClipWithBaseOpacity ) for( auto& a : P.base ) a *= L.opacity;
			P.hasBase = true;
			P.baseVisible = L.visible;
		}
	};

	Doc.IterateLayerFiles([&](sai::VirtualFileEntry& F) {
		const sai::LayerHeader H = F.Read<sai::LayerHeader>();
		LayerInfo L;
		L.id = H.Identifier;
		L.type = H.Type;
		L.visible = H.Visible != 0;
		L.clipping = H.Clipping != 0;
		L.opacity = std::clamp(H.Opacity / 100.0f, 0.0f, 1.0f); // SAI stores 0..100
		// SAI 1 stores layer positions 8 px off (measured against SAI's own export: every layer lines up after it)
		L.x = H.Bounds.X - 8; L.y = H.Bounds.Y - 8; L.w = H.Bounds.Width; L.h = H.Bounds.Height;
		std::uint32_t Tag = 0, TagSize = 0;
		while( F.Read<std::uint32_t>(Tag) && Tag )
		{
			F.Read<std::uint32_t>(TagSize);
			if( Tag == sai::Tag("name") )
			{
				std::array<char, 256> N{};
				F.Read(std::as_writable_bytes(std::span(N)));
				L.name.assign(N.data(), strnlen(N.data(), N.size()));
			}
			else if( Tag == sai::Tag("pfid") )
				F.Read<std::uint32_t>(L.parent);
			else
				F.Seek(F.Tell() + TagSize);
		}
		BlendOf[L.id] = H.Blending;
		// close the folders this entry is not inside of (entries come bottom to top, each folder before its contents)
		if( WantComposite )
			while( Stack.size() > 1 && Stack.back().id != L.parent ) Close();
		const auto Type = static_cast<sai::LayerType>(H.Type);
		if( Type == sai::LayerType::Set )
		{
			if( WantComposite )
			{
				if( PassThroughFolders || H.Blending == Tag4("pass") )
				{
					// pass-through: its contents go straight into the folder below; only visibility applies
					Level Lv;
					Lv.id = L.id; Lv.visible = L.visible; Lv.blend = Tag4("pass");
					Lv.buf = Stack.back().buf;                  // continue on top of what's below
					Lv.opacity = L.opacity;
					Stack.push_back(std::move(Lv));
				}
				else
				{
					Level Lv;
					Lv.id = L.id; Lv.visible = L.visible; Lv.clipping = L.clipping; Lv.opacity = L.opacity;
					Lv.blend = H.Blending;
					Lv.buf.assign(GN * 4, 0.0f);
					Stack.push_back(std::move(Lv));
				}
			}
		}
		else if( Type == sai::LayerType::Layer )
		{
			const bool Skip = Only >= 0 && long(Layers.size()) != Only;
			std::vector<std::byte> Data(Skip ? 0 : (F.GetSize() > F.Tell() ? F.GetSize() - F.Tell() : 0));
			if( !Skip ) Data.resize(F.Read(std::span(Data)));
			L.pixels = Skip ? nullptr : ReadRaster(H, Data);
			L.raster = L.pixels != nullptr;
			if( L.raster && WantLayers )
				WriteLayer(L, OutDir, Layers.size(), LayerMax);
			if( L.raster && WantComposite )
			{
				// visible = its own switch and every folder it is in
				bool Inside = true;
				for( const Level& Lv : Stack ) Inside = Inside && Lv.visible;
				Level& P = Stack.back();
				const bool Show = Inside && L.visible && (!L.clipping || (P.hasBase && P.baseVisible));
				const bool NeedBase = !L.clipping;
				if( Show || NeedBase )
				{
					auto Px = ToGrid(L, G, CW, CH);
					if( auto M = MaskOf.find(L.id); M != MaskOf.end() ) ApplyMask(Px, M->second);
					if( Show )
					{
						BlendInto(P.buf, Px, H.Blending, L.opacity, L.clipping ? &P.base : nullptr);
						++ModesUsed[H.Blending];
						++Used;
					}
					if( NeedBase )
					{
						P.base = AlphaOf(Px);
						if( ClipWithBaseOpacity ) for( auto& a : P.base ) a *= L.opacity;
						P.hasBase = true;
						P.baseVisible = L.visible;
					}
				}
			}
			L.pixels.reset();
		}
		else if( Type == sai::LayerType::Linework && WantComposite )
		{
			// vector strokes: drawn into an output-sized picture, then stacked like a paint layer
			std::vector<std::byte> Data(F.GetSize() > F.Tell() ? F.GetSize() - F.Tell() : 0);
			Data.resize(F.Read(std::span(Data)));
			bool Inside = true;
			for( const Level& Lv : Stack ) Inside = Inside && Lv.visible;
			Level& P = Stack.back();
			const bool Show = Inside && L.visible && (!L.clipping || (P.hasBase && P.baseVisible));
			std::vector<float> Px(GN * 4, 0.0f);
			DrawLinework(Data, G, Px);
			if( auto M = MaskOf.find(L.id); M != MaskOf.end() ) ApplyMask(Px, M->second);
			if( Show )
			{
				BlendInto(P.buf, Px, H.Blending, L.opacity, L.clipping ? &P.base : nullptr);
				++ModesUsed[H.Blending];
				++Used;
			}
			if( !L.clipping )
			{
				P.base = AlphaOf(Px);
				if( ClipWithBaseOpacity ) for( auto& a : P.base ) a *= L.opacity;
				P.hasBase = true;
				P.baseVisible = L.visible;
			}
		}
		else
		{
			++Skipped;
			// only the ones that would show count: a hidden linework layer doesn't change the picture
			bool Inside = L.visible;
			for( const Level& Lv : Stack ) Inside = Inside && Lv.visible;
			if( Inside && Type == sai::LayerType::Linework ) ++Linework;
			if( Inside && Type == sai::LayerType::Mask ) ++Masks;     // (masks normally come from /sublayers)
		}
		ById[L.id] = Layers.size();
		Layers.push_back(std::move(L));
		return true;
	});
	if( WantComposite )
		while( Stack.size() > 1 ) Close();

	// effective visibility/opacity through parent folders (for the manifest)
	auto Effective = [&](const LayerInfo& L, bool& Vis) {
		float Op = L.opacity;
		Vis = L.visible;
		std::uint32_t P = L.parent;
		for( int guard = 0; P && guard < 64; guard++ )
		{
			auto it = ById.find(P);
			if( it == ById.end() ) break;
			const LayerInfo& S = Layers[it->second];
			Vis = Vis && S.visible;
			Op *= S.opacity;
			P = S.parent;
		}
		return Op;
	};

	std::uint32_t OW = 0, OH = 0;
	if( WantComposite )
	{
		OW = G.W; OH = G.H;
		std::vector<std::uint8_t> Out(GN * 4);
		const auto& C = Stack[0].buf;
		for( std::size_t i = 0; i < GN; i++ )
		{
			const float a = C[i * 4 + 3];
			for( int k = 0; k < 3; k++ )
				Out[i * 4 + k] = a > 1e-6f ? std::uint8_t(std::clamp(C[i * 4 + k] / a * 255.0f + 0.5f, 0.0f, 255.0f)) : 0;
			Out[i * 4 + 3] = std::uint8_t(std::clamp(a * 255.0f + 0.5f, 0.0f, 255.0f));
		}
		stbi_write_tga(NarrowPath(OutDir / "composite.tga").c_str(), OW, OH, 4, Out.data());
	}

	// ---- manifest (+ individual layers)
	std::string Modes;
	for( auto& [m, n] : ModesUsed )
	{
		char b[5] = {char(m >> 24), char(m >> 16), char(m >> 8), char(m), 0};
		Modes += std::string(Modes.empty() ? "" : ",") + "\"" + JsonEscape(b) + "\":" + std::to_string(n);
	}
	std::string J = "{\"canvas\":[" + std::to_string(CW) + "," + std::to_string(CH) + "],\"composite\":[" +
	                std::to_string(OW) + "," + std::to_string(OH) + "],\"layers_used\":" + std::to_string(Used) +
	                ",\"skipped_layers\":" + std::to_string(Skipped) + ",\"linework_layers\":" + std::to_string(Linework) +
	                ",\"mask_layers\":" + std::to_string(Masks) + ",\"blend_modes\":{" + Modes + "},\"layers\":[";
	int n = 0;
	for( std::size_t i = 0; i < Layers.size(); i++ )
	{
		const LayerInfo& L = Layers[i];
		if( !L.raster ) continue;
		const std::string File = L.file;
		bool Vis = true;
		const float Op = Effective(L, Vis);
		J += std::string(n++ ? "," : "") + "{\"index\":" + std::to_string(i) + ",\"name\":\"" + JsonEscape(L.name) +
		     "\",\"visible\":" + (Vis ? "true" : "false") + ",\"opacity\":" + std::to_string(Op) +
		     ",\"clipping\":" + (L.clipping ? "true" : "false") + ",\"x\":" + std::to_string(L.x) +
		     ",\"y\":" + std::to_string(L.y) + ",\"w\":" + std::to_string(L.w) + ",\"h\":" + std::to_string(L.h) +
		     ",\"painted\":[" + std::to_string(L.tx) + "," + std::to_string(L.ty) + "," + std::to_string(L.tw) + "," +
		     std::to_string(L.th) + "],\"file\":\"" + File + "\"}";
	}
	J += "]}";
	if( FILE* M = std::fopen(NarrowPath(OutDir / "manifest.json").c_str(), "wb") )
	{
		std::fwrite(J.data(), 1, J.size(), M);
		std::fclose(M);
	}
	return 0;
}
