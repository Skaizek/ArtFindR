// sai2-layers: read a PaintTool SAI 2 (.sai2) file and write
//   <outdir>/preview.tga    the full-size flattened picture SAI 2 stores in the file ("intg"), downscaled
//   <outdir>/layer_<n>.tga  every pixel layer on its own (with --layers), cropped to what's painted on it
//   <outdir>/manifest.json  canvas size + one entry per layer (id, name, opacity, visible, bounds, painted area)
//
// Verified pixel-for-pixel against the independent Rust decoder github.com/mishiki/sai2-parser on a real
// 54-layer file (stored picture and all layers identical).
//
// Only reads the input file. Uses libsai (MIT, github.com/Wunkolo/libsai) for the file table and its
// delta/RLE bit decoder. Two things libsai doesn't do are implemented here:
//   * the flattened "intg" image: same algorithm as libsai's ExtractDpcmToBGRA, but with a row buffer large
//     enough for zero-runs that run past the end of a row (libsai's 256-pixel buffer overflows -> crash)
//   * layer pixels ("lpix"), worked out from real files:
//       u32 'dpcm', u32 strip_size[h]          one strip per 32-pixel row of the layer's block bounds
//       strip = records until the end marker:
//         ff Ax <u16 n> <n bytes>             a compressed 32x32 block (x = block column & 15)
//         ff 5x <4 x u16 B,G,R,A>             a solid-colour 32x32 block
//         ff 0x <u16 k>                       k+1 empty blocks
//         ff ??                               end of strip (2 bytes)
//       block = 1024 values per channel (B,G,R,A, libsai's UnpackDeltaRLE16), rebuilt row by row with
//       the predictor clamp(left + up - upleft, 0, 0x4000) + delta. Colours are premultiplied, 0x4000 = 1.0.
//     The layer's block bounds (x, y, w, h in 32-pixel units) come from its "layr" record.
// SPDX-License-Identifier: MIT

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <string>
#include <vector>

#include <sai2.hpp>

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

template<typename T> static bool Rd(std::span<const std::byte>& b, T& v)
{
	if( b.size() < sizeof(T) ) return false;
	std::memcpy(&v, b.data(), sizeof(T));
	b = b.subspan(sizeof(T));
	return true;
}

static std::uint32_t Tag4(const char* s) { std::uint32_t v; std::memcpy(&v, s, 4); return v; }

struct Layer
{
	std::uint32_t id = 0;
	std::string   name;
	std::uint32_t bx = 0, by = 0, bw = 0, bh = 0; // block bounds (32px units)
	std::uint32_t opacity = 100, visible = 1;
	std::span<const std::byte> pixels;              // lpix blob
	bool          has_bounds = false;
};

// ---------------------------------------------------------------- area-average downscale to 8-bit RGBA
// Src(x, y, out[4]) gives premultiplied RGBA as integers where `One` means 1.0. Integer sums and a precomputed
// column table: several times faster than per-pixel floating point.
template<typename F>
static std::vector<std::uint8_t> Downscale(std::uint32_t W, std::uint32_t H, std::uint32_t Max, std::uint32_t& OW, std::uint32_t& OH, std::uint32_t One, F Src)
{
	const double S = std::max(1.0, double(std::max(W, H)) / Max);
	OW = std::max<std::uint32_t>(1, std::uint32_t(W / S));
	OH = std::max<std::uint32_t>(1, std::uint32_t(H / S));
	std::vector<std::uint32_t> Col(W);
	for( std::uint32_t x = 0; x < W; x++ ) Col[x] = std::min(OW - 1, std::uint32_t(x / S));
	std::vector<std::uint64_t> Acc(std::size_t(OW) * 4);
	std::vector<std::uint32_t> Cnt(OW);
	std::vector<std::uint8_t> Out(std::size_t(OW) * OH * 4, 0);
	std::uint32_t px[4];
	std::uint32_t y = 0;
	for( std::uint32_t oy = 0; oy < OH; oy++ )
	{
		std::fill(Acc.begin(), Acc.end(), 0);
		std::fill(Cnt.begin(), Cnt.end(), 0);
		const std::uint32_t yEnd = (oy + 1 == OH) ? H : std::min(H, std::uint32_t((oy + 1) * S));
		for( ; y < yEnd; y++ )
			for( std::uint32_t x = 0; x < W; x++ )
			{
				Src(x, y, px);
				std::uint64_t* a = &Acc[std::size_t(Col[x]) * 4];
				a[0] += px[0]; a[1] += px[1]; a[2] += px[2]; a[3] += px[3];
				Cnt[Col[x]]++;
			}
		for( std::uint32_t ox = 0; ox < OW; ox++ )
		{
			const std::uint64_t* a = &Acc[std::size_t(ox) * 4];
			std::uint8_t* o = &Out[(std::size_t(oy) * OW + ox) * 4];
			if( !Cnt[ox] || !a[3] ) continue;
			for( int k = 0; k < 3; k++ ) o[k] = std::uint8_t(std::min<std::uint64_t>(255, (a[k] * 255 + a[3] / 2) / a[3]));
			o[3] = std::uint8_t(std::min<std::uint64_t>(255, (a[3] * 255 + (std::uint64_t(Cnt[ox]) * One) / 2) / (std::uint64_t(Cnt[ox]) * One)));
		}
	}
	return Out;
}

// ---------------------------------------------------------------- flattened image ("intg", 8-bit BGRA, 256px tiles)
static std::vector<std::uint32_t> DecodeIntg(const sai2::CanvasHeader& H, std::span<const std::byte> B, bool& ok)
{
	ok = false;
	std::uint32_t Format = 0;
	if( !Rd(B, Format) || Format != Tag4("dpcm") ) return {};
	const std::uint32_t Ch = ((H.CanvasBackgroundFlags & 7) == 0) ? 4 : 3;
	const std::uint32_t T = 256, W = H.Width, Hh = H.Height, TX = (W + T - 1) / T, TY = (Hh + T - 1) / T;
	if( !W || !Hh || std::uint64_t(W) * Hh > 400'000'000ull ) return {};
	std::vector<std::uint32_t> Sizes(std::size_t(TX) * TY);
	for( auto& s : Sizes ) if( !Rd(B, s) ) return {};
	std::vector<std::uint32_t> Img(std::size_t(W) * Hh, 0);
	std::vector<std::int16_t>  Delta((T + 256) * 4);   // room for zero-runs past the row end
	std::vector<std::uint32_t> Zero(T, 0);
	for( std::uint32_t ty = 0; ty < TY; ty++ )
	{
		for( std::uint32_t tx = 0; tx < TX; tx++ )
		{
			const std::uint32_t sz = Sizes[std::size_t(ty) * TX + tx];
			if( B.size() < sz ) return {};
			std::span<const std::byte> Tile = B.first(sz);
			B = B.subspan(sz);
			std::uint16_t Mark;
			if( !Rd(Tile, Mark) ) return {};
			const std::uint32_t bx = tx * T, sx = std::min(T, W - bx), by = ty * T, sy = std::min(T, Hh - by);
			const std::uint32_t* Prev = Zero.data();
			for( std::uint32_t r = 0; r < sy; r++ )
			{
				std::fill(Delta.begin(), Delta.end(), 0);
				const std::size_t Used = sai2::UnpackDeltaRLE16(Tile, Delta, sx, 4, std::uint8_t(Ch));
				if( !Used || Used > Tile.size() ) return {};
				std::uint32_t* Row = &Img[std::size_t(by + r) * W + bx];
				sai2::DeltaUnpackRow16Bpc(Row, Prev, reinterpret_cast<const std::uint64_t*>(Delta.data()), sx);
				Prev = Row;
				Tile = Tile.subspan(Used);
			}
		}
		std::uint16_t RowMark;
		Rd(B, RowMark);
	}
	if( Ch == 3 ) for( auto& p : Img ) p |= 0xFF000000u;
	ok = true;
	return Img;
}

// ---------------------------------------------------------------- one layer ("lpix")
// Returns premultiplied BGRA, 16 bit per channel (0..0x4000), size bw*32 x bh*32. Empty on failure.
static std::vector<std::uint16_t> DecodeLayer(const Layer& L, std::string& Err)
{
	std::span<const std::byte> B = L.pixels;
	std::uint32_t Format = 0;
	if( !Rd(B, Format) || Format != Tag4("dpcm") ) { Err = "not dpcm"; return {}; }
	const std::uint32_t W = L.bw * 32, H = L.bh * 32;
	if( !W || !H || std::uint64_t(W) * H > 300'000'000ull ) { Err = "odd bounds"; return {}; }
	std::vector<std::uint32_t> Sizes(L.bh);
	for( auto& s : Sizes ) if( !Rd(B, s) ) { Err = "short size table"; return {}; }
	std::vector<std::uint16_t> Img(std::size_t(W) * H * 4, 0);
	std::vector<std::int16_t>  Delta((1024 + 256) * 4);
	for( std::uint32_t row = 0; row < L.bh; row++ )
	{
		if( B.size() < Sizes[row] ) { Err = "strip past end"; return {}; }
		std::span<const std::byte> S = B.first(Sizes[row]);
		B = B.subspan(Sizes[row]);
		std::uint32_t col = 0;
		while( S.size() > 2 )
		{
			if( std::to_integer<std::uint8_t>(S[0]) != 0xFF ) { Err = "bad record"; return {}; }
			const std::uint8_t Code = std::to_integer<std::uint8_t>(S[1]);
			S = S.subspan(2);
			const std::uint8_t Kind = Code >> 4;
			if( Kind == 0x0 ) // skip empty blocks
			{
				std::uint16_t k;
				if( !Rd(S, k) ) break;
				col += std::uint32_t(k) + 1;
				continue;
			}
			if( col >= L.bw ) { Err = "column past layer width"; return {}; }
			std::uint16_t* Dst = &Img[(std::size_t(row) * 32 * W + std::size_t(col) * 32) * 4];
			if( Kind == 0x5 ) // solid colour block
			{
				std::uint16_t c[4];
				for( auto& v : c ) if( !Rd(S, v) ) { Err = "short solid block"; return {}; }
				for( int r = 0; r < 32; r++ )
					for( int x = 0; x < 32; x++ )
						std::memcpy(&Dst[(std::size_t(r) * W + x) * 4], c, sizeof c);
				col++;
				continue;
			}
			if( Kind != 0xA ) { Err = "unknown block type " + std::to_string(Kind); return {}; }
			std::uint16_t n;
			if( !Rd(S, n) || S.size() < n ) { Err = "short block"; return {}; }
			std::span<const std::byte> D = S.first(n);
			S = S.subspan(n);
			std::fill(Delta.begin(), Delta.end(), 0);
			if( !sai2::UnpackDeltaRLE16(D, Delta, 1024, 4, 4) ) { col++; continue; }
			for( int r = 0; r < 32; r++ )
			{
				std::array<std::int32_t, 4> Left{}, UpLeft{};
				for( int x = 0; x < 32; x++ )
				{
					std::uint16_t* P = &Dst[(std::size_t(r) * W + x) * 4];
					const std::uint16_t* Up = r ? &Dst[(std::size_t(r - 1) * W + x) * 4] : nullptr;
					for( int k = 0; k < 4; k++ )
					{
						const std::int32_t u = Up ? Up[k] : 0;
						const std::int32_t pred = std::clamp(Left[k] + u - UpLeft[k], 0, 0x4000);
						const std::int32_t v = std::uint16_t(pred + Delta[(r * 32 + x) * 4 + k]); // 16-bit wrap like SAI
						P[k] = std::uint16_t(std::min(v, 0x4000));
						Left[k] = v;
						UpLeft[k] = u;
					}
				}
			}
			col++;
		}
	}
	return Img;
}

static std::string Json(const std::string& S)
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

static std::string Utf16ToUtf8(const std::uint16_t* s, std::size_t n)
{
	std::string o;
	for( std::size_t i = 0; i < n; i++ )
	{
		std::uint32_t c = s[i];
		if( c >= 0xD800 && c < 0xDC00 && i + 1 < n ) { c = 0x10000 + ((c - 0xD800) << 10) + (s[i + 1] - 0xDC00); i++; }
		if( c < 0x80 ) o += char(c);
		else if( c < 0x800 ) { o += char(0xC0 | (c >> 6)); o += char(0x80 | (c & 63)); }
		else if( c < 0x10000 ) { o += char(0xE0 | (c >> 12)); o += char(0x80 | ((c >> 6) & 63)); o += char(0x80 | (c & 63)); }
		else { o += char(0xF0 | (c >> 18)); o += char(0x80 | ((c >> 12) & 63)); o += char(0x80 | ((c >> 6) & 63)); o += char(0x80 | (c & 63)); }
	}
	return o;
}

// "layr" record: 'layr' id ... at +28: block bounds x,y,w,h; at +44: blend tag, opacity, visible; then tagged fields
static void ParseLayr(std::span<const std::byte> B, Layer& L)
{
	if( B.size() < 56 ) return;
	const std::byte* p = B.data();
	std::memcpy(&L.bx, p + 28, 4); std::memcpy(&L.by, p + 32, 4);
	std::memcpy(&L.bw, p + 36, 4); std::memcpy(&L.bh, p + 40, 4);
	std::memcpy(&L.opacity, p + 48, 4); std::memcpy(&L.visible, p + 52, 4);
	L.has_bounds = true;
	// tagged fields: 4-byte tag, u32 size, data
	std::size_t o = 56;
	while( o + 8 <= B.size() )
	{
		std::uint32_t tag, size;
		std::memcpy(&tag, p + o, 4); std::memcpy(&size, p + o + 4, 4);
		if( !tag || o + 8 + size > B.size() ) break;
		if( tag == Tag4("name") && size >= 2 )
		{
			std::uint16_t n;
			std::memcpy(&n, p + o + 8, 2);
			n = std::min<std::uint16_t>(n, std::uint16_t((size - 2) / 2));
			std::vector<std::uint16_t> s(n);
			std::memcpy(s.data(), p + o + 10, n * 2);
			L.name = Utf16ToUtf8(s.data(), n);
		}
		o += 8 + size;
	}
}

int main(int argc, char* argv[])
{
	if( argc < 3 )
	{
		std::puts("usage: sai2-layers <file.sai2> <outdir> [--layers] [--preview] [--max <px>] [--layer-max <px>]");
		return 2;
	}
	const fs::path In = ArgPath(argv[1]), Out = ArgPath(argv[2]);
	bool WantLayers = false, WantPreview = false;
	long Only = -1;                    // --only N: just this layer (the viewer's full-size layer)
	std::uint32_t Max = 1600, LayerMax = 1600;
	for( int i = 3; i < argc; i++ )
	{
		if( !std::strcmp(argv[i], "--layers") ) WantLayers = true;
		else if( !std::strcmp(argv[i], "--preview") ) WantPreview = true;
		else if( !std::strcmp(argv[i], "--max") && i + 1 < argc ) Max = std::max(64, std::atoi(argv[++i]));
		else if( !std::strcmp(argv[i], "--layer-max") && i + 1 < argc ) LayerMax = std::max(64, std::atoi(argv[++i]));
		else if( !std::strcmp(argv[i], "--only") && i + 1 < argc ) { Only = std::atol(argv[++i]); WantLayers = true; }
	}
	std::error_code ec;
	const auto FileSize = fs::file_size(In, ec);
	if( ec ) { std::printf("cannot read %s\n", NarrowPath(In).c_str()); return 1; }
	std::vector<std::byte> Data(FileSize);
	{
		std::ifstream F(In, std::ios::binary);
		F.read(reinterpret_cast<char*>(Data.data()), std::streamsize(FileSize));
		if( !F ) { std::printf("cannot read %s\n", NarrowPath(In).c_str()); return 1; }
	}
	fs::create_directories(Out);

	std::map<std::uint32_t, Layer> Layers;
	std::vector<std::uint32_t> Order;
	sai2::CanvasHeader Header{};
	std::span<const std::byte> Intg;
	const bool IsSai2 = sai2::IterateCanvasData(Data, [&](const sai2::CanvasHeader& H, const sai2::CanvasEntry& E, std::span<const std::byte> B) {
		Header = H;
		const std::uint32_t Type = static_cast<std::uint32_t>(E.Type);
		if( Type == Tag4("intg") ) Intg = B;
		else if( Type == Tag4("layr") )
		{
			Layer& L = Layers[E.LayerID];
			L.id = E.LayerID;
			ParseLayr(B, L);
			Order.push_back(E.LayerID);
		}
		else if( Type == Tag4("lpix") ) { Layers[E.LayerID].id = E.LayerID; Layers[E.LayerID].pixels = B; }
		return true;
	});
	if( !IsSai2 ) { std::printf("not a SAI 2 file\n"); return 1; }

	std::string J = "{\"canvas\":[" + std::to_string(Header.Width) + "," + std::to_string(Header.Height) + "]";

	if( WantPreview && !Intg.empty() )
	{
		bool ok = false;
		auto Img = DecodeIntg(Header, Intg, ok);
		if( ok )
		{
			std::uint32_t OW, OH;
			const auto Small = Downscale(Header.Width, Header.Height, Max, OW, OH, 255 * 255, [&](std::uint32_t x, std::uint32_t y, std::uint32_t* px) {
				const std::uint32_t v = Img[std::size_t(y) * Header.Width + x];
				const std::uint32_t a = v >> 24;      // stored straight; premultiply for averaging
				px[0] = ((v >> 16) & 255) * a; px[1] = ((v >> 8) & 255) * a; px[2] = (v & 255) * a; px[3] = a * 255;
			});
			stbi_write_tga(NarrowPath(Out / "preview.tga").c_str(), OW, OH, 4, Small.data());
			J += ",\"preview\":[" + std::to_string(OW) + "," + std::to_string(OH) + "]";
		}
	}

	J += ",\"layers\":[";
	int n = 0, Failed = 0;
	if( WantLayers )
	{
		for( std::size_t i = 0; i < Order.size(); i++ )
		{
			const Layer& L = Layers[Order[i]];
			if( Only >= 0 && long(i) != Only ) continue;
			if( L.pixels.size() <= 4 || !L.has_bounds ) continue; // nothing painted (SAI stores 4 zero bytes)
			std::string Err;
			auto Img = DecodeLayer(L, Err);
			if( Img.empty() ) { ++Failed; std::fprintf(stderr, "layer %u (%s): %s\n", L.id, L.name.c_str(), Err.c_str()); continue; }
			const std::uint32_t W = L.bw * 32, H = L.bh * 32;
			std::uint32_t x0 = W, y0 = H, x1 = 0, y1 = 0;
			for( std::uint32_t y = 0; y < H; y++ )
				for( std::uint32_t x = 0; x < W; x++ )
					if( Img[(std::size_t(y) * W + x) * 4 + 3] )
					{
						x0 = std::min(x0, x); y0 = std::min(y0, y); x1 = std::max(x1, x); y1 = std::max(y1, y);
					}
			if( x1 < x0 ) continue; // empty layer
			const std::uint32_t TW = x1 - x0 + 1, TH = y1 - y0 + 1;
			std::uint32_t OW, OH;
			const auto Small = Downscale(TW, TH, LayerMax, OW, OH, 0x4000, [&](std::uint32_t x, std::uint32_t y, std::uint32_t* px) {
				const std::uint16_t* p = &Img[(std::size_t(y + y0) * W + (x + x0)) * 4];
				px[0] = p[2]; px[1] = p[1]; px[2] = p[0]; px[3] = p[3]; // BGRA -> RGBA, premultiplied, 0x4000 = 1.0
			});
			const std::string File = "layer_" + std::to_string(i) + ".tga";
			stbi_write_tga(NarrowPath(Out / File).c_str(), OW, OH, 4, Small.data());
			J += std::string(n++ ? "," : "") + "{\"index\":" + std::to_string(i) + ",\"id\":" + std::to_string(L.id) +
			     ",\"name\":\"" + Json(L.name) + "\",\"opacity\":" + std::to_string(L.opacity) +
			     ",\"visible\":" + (L.visible ? "true" : "false") +
			     ",\"x\":" + std::to_string(L.bx * 32) + ",\"y\":" + std::to_string(L.by * 32) +
			     ",\"w\":" + std::to_string(W) + ",\"h\":" + std::to_string(H) +
			     ",\"painted\":[" + std::to_string(x0) + "," + std::to_string(y0) + "," + std::to_string(TW) + "," + std::to_string(TH) +
			     "],\"file\":\"" + File + "\"}";
		}
	}
	J += "],\"failed_layers\":" + std::to_string(Failed) + "}";
	if( FILE* M = std::fopen(NarrowPath(Out / "manifest.json").c_str(), "wb") )
	{
		std::fwrite(J.data(), 1, J.size(), M);
		std::fclose(M);
	}
	return 0;
}
