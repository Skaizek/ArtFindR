// sai-layers: read a PaintTool SAI 1 (.sai) document with libsai and write
//   <outdir>/composite.tga   all visible raster layers stacked with "Normal" blending
//   <outdir>/layer_<n>.tga   every raster layer on its own (with --layers), hidden ones too
//   <outdir>/manifest.json   canvas size + one entry per layer
//
// Only reads the input file. Approximations (by design, kept simple):
//   * every blend mode is treated as Normal
//   * linework (vector) layers can't be decoded by libsai yet and are skipped
//   * masks are ignored; folders apply their visibility and opacity to their children
//   * clipping layers are clipped to the alpha of the layer below them
//
// With --no-composite --layers it streams: each layer is written as soon as it's decoded, so files with
// hundreds of layers don't need hundreds of canvas-sized buffers.
//
// Raster decoding (RLE tiles) follows libsai's samples/Document.cpp by Wunkolo (MIT).
// SPDX-License-Identifier: MIT

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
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

static std::unique_ptr<std::uint32_t[]> ReadRaster(const sai::LayerHeader& H, sai::VirtualFileEntry& F)
{
	constexpr std::size_t T = 32;
	const std::size_t TX = H.Bounds.Width / T, TY = H.Bounds.Height / T;
	if( !TX || !TY || TX * TY > 1u << 22 ) return nullptr;
	std::vector<std::byte> TileMap(TX * TY);
	F.Read(std::span(TileMap));
	auto Img = std::make_unique<std::uint32_t[]>(std::size_t(H.Bounds.Width) * H.Bounds.Height);
	std::array<std::byte, 0x1000> Comp{}, Decomp{};
	for( std::size_t ty = 0; ty < TY; ++ty )
		for( std::size_t tx = 0; tx < TX; ++tx )
		{
			if( !std::to_integer<std::uint8_t>(TileMap[tx + ty * TX]) ) continue;
			Decomp.fill(std::byte{0});
			std::uint8_t Ch = 0;
			std::uint16_t Size = 0;
			while( F.Read<std::uint16_t>(Size) == sizeof(std::uint16_t) )
			{
				if( Size > Comp.size() || F.Read(std::span(Comp).first(Size)) != Size ) return Img;
				RLEDecompressStride(Decomp.data(), Comp.data(), Size, 4, 0x1000 / 4, Ch);
				if( ++Ch >= 4 )
				{
					for( int i = 0; i < 4; i++ )
					{
						std::uint16_t Skip = F.Read<std::uint16_t>();
						F.Seek(F.Tell() + Skip);
					}
					break;
				}
			}
			const auto* Src = reinterpret_cast<const std::uint32_t*>(Decomp.data());
			for( std::size_t i = 0; i < T * T; i++ )
				Img[(tx * T + i % T) + (ty * T + i / T) * H.Bounds.Width] = Src[i];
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
	stbi_write_tga((OutDir / L.file).string().c_str(), LW, LH, 4, Small.data());
}

int main(int argc, char* argv[])
{
	if( argc < 3 )
	{
		std::puts("usage: sai-layers <file.sai> <outdir> [--layers] [--no-composite] [--max <px>] [--layer-max <px>]");
		return 2;
	}
	const fs::path In = argv[1], OutDir = argv[2];
	bool WantLayers = false, WantComposite = true;
	std::uint32_t Max = 2048, LayerMax = 1024;
	for( int i = 3; i < argc; i++ )
	{
		if( !std::strcmp(argv[i], "--layers") ) WantLayers = true;
		else if( !std::strcmp(argv[i], "--no-composite") ) WantComposite = false;
		else if( !std::strcmp(argv[i], "--layer-max") && i + 1 < argc ) LayerMax = std::max(64, std::atoi(argv[++i]));
		else if( !std::strcmp(argv[i], "--max") && i + 1 < argc ) Max = std::max(64, std::atoi(argv[++i]));
	}
	sai::Document Doc(In);
	if( !Doc.IsOpen() )
	{
		std::printf("cannot open %s as a SAI 1 document\n", In.string().c_str());
		return 1;
	}
	const auto [CW, CH] = Doc.GetCanvasSize();
	if( !CW || !CH || std::uint64_t(CW) * CH > 400'000'000ull )
	{
		std::printf("unusual canvas size %ux%u\n", CW, CH);
		return 1;
	}
	fs::create_directories(OutDir);

	// ---- read every layer (laytbl order = bottom to top)
	std::vector<LayerInfo> Layers;
	std::map<std::uint32_t, std::size_t> ById;
	int Skipped = 0;
	Doc.IterateLayerFiles([&](sai::VirtualFileEntry& F) {
		const sai::LayerHeader H = F.Read<sai::LayerHeader>();
		LayerInfo L;
		L.id = H.Identifier;
		L.type = H.Type;
		L.visible = H.Visible != 0;
		L.clipping = H.Clipping != 0;
		L.opacity = std::clamp(H.Opacity / 100.0f, 0.0f, 1.0f); // SAI stores 0..100
		L.x = H.Bounds.X; L.y = H.Bounds.Y; L.w = H.Bounds.Width; L.h = H.Bounds.Height;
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
		if( static_cast<sai::LayerType>(H.Type) == sai::LayerType::Layer )
		{
			L.pixels = ReadRaster(H, F);
			L.raster = L.pixels != nullptr;
			if( L.raster && WantLayers )
				WriteLayer(L, OutDir, Layers.size(), LayerMax);
			if( !WantComposite )
				L.pixels.reset(); // sketchbooks can have hundreds of canvas-sized layers: don't keep them
		}
		else if( static_cast<sai::LayerType>(H.Type) != sai::LayerType::Set )
			++Skipped; // linework, masks, ...
		ById[L.id] = Layers.size();
		Layers.push_back(std::move(L));
		return true;
	});

	// effective visibility/opacity through parent folders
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

	// ---- composite (premultiplied, float) onto a transparent canvas
	std::vector<float> Canvas(WantComposite ? std::size_t(CW) * CH * 4 : 0, 0.0f);
	std::vector<float> BaseAlpha(WantComposite ? std::size_t(CW) * CH : 0, 0.0f); // alpha of the last non-clipping layer
	int Used = 0;
	for( const LayerInfo& L : Layers )
	{
		if( !WantComposite || !L.pixels ) continue;
		bool Vis = true;
		const float Op = Effective(L, Vis);
		if( !L.clipping )
			std::fill(BaseAlpha.begin(), BaseAlpha.end(), 0.0f);
		for( std::uint32_t ly = 0; ly < L.h; ly++ )
		{
			const std::int64_t cy = std::int64_t(L.y) + ly;
			if( cy < 0 || cy >= CH ) continue;
			for( std::uint32_t lx = 0; lx < L.w; lx++ )
			{
				const std::int64_t cx = std::int64_t(L.x) + lx;
				if( cx < 0 || cx >= CW ) continue;
				const std::uint32_t px = L.pixels[std::size_t(ly) * L.w + lx];
				float a = (px >> 24) / 255.0f;
				const std::size_t ci = std::size_t(cy) * CW + std::size_t(cx);
				if( !L.clipping ) BaseAlpha[ci] = Vis ? a * Op : 0.0f;
				if( !Vis || a <= 0.0f ) continue;
				float k = Op;
				if( L.clipping ) k *= BaseAlpha[ci] > 0.0f ? std::min(1.0f, BaseAlpha[ci] / std::max(1e-6f, Op)) : 0.0f;
				if( k <= 0.0f ) continue;
				const float r = ((px >> 16) & 0xFF) / 255.0f * k, g = ((px >> 8) & 0xFF) / 255.0f * k,
				            b = (px & 0xFF) / 255.0f * k;
				a *= k;
				float* d = &Canvas[ci * 4];
				d[0] = r + d[0] * (1 - a);
				d[1] = g + d[1] * (1 - a);
				d[2] = b + d[2] * (1 - a);
				d[3] = a + d[3] * (1 - a);
			}
		}
		if( Vis ) ++Used;
	}
	std::uint32_t OW = 0, OH = 0;
	if( WantComposite )
	{
		const auto Comp = Downscale(Canvas, CW, CH, OW, OH, Max);
		stbi_write_tga((OutDir / "composite.tga").string().c_str(), OW, OH, 4, Comp.data());
	}

	// ---- manifest (+ individual layers)
	std::string J = "{\"canvas\":[" + std::to_string(CW) + "," + std::to_string(CH) + "],\"composite\":[" +
	                std::to_string(OW) + "," + std::to_string(OH) + "],\"layers_used\":" + std::to_string(Used) +
	                ",\"skipped_layers\":" + std::to_string(Skipped) + ",\"layers\":[";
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
	if( FILE* M = std::fopen((OutDir / "manifest.json").string().c_str(), "wb") )
	{
		std::fwrite(J.data(), 1, J.size(), M);
		std::fclose(M);
	}
	return 0;
}
