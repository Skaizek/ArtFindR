# syntax=docker/dockerfile:1
# Everything the Windows desktop app needs besides Electron, built on Linux (Docker Desktop is enough):
#   python/   Windows Python (embeddable package from python.org) + ArtFindR's packages as Windows wheels
#   tools/    the PSD / SAI / SAI 2 / GIMP readers, cross-compiled for 64-bit Windows with MinGW-w64,
#             and clip_to_psd (Clip Studio fallback)
#
# From the project folder (desktop\build.ps1 does this for you):
#   docker build -f desktop/runtime.Dockerfile --output type=local,dest=desktop/runtime .
#
# The library versions are pinned to the same commits as the Docker image (../Dockerfile).

# ------------------------------------------------------------------ readers for Windows
FROM debian:bookworm AS tools
RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc-mingw-w64-x86-64-posix g++-mingw-w64-x86-64-posix binutils-mingw-w64-x86-64 libz-mingw-w64-dev \
        cmake make git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
ENV CC=x86_64-w64-mingw32-gcc-posix \
    CXX=x86_64-w64-mingw32-g++-posix \
    TC=/w/mingw-toolchain.cmake
# utf8.h/utf8.c: UTF-8 file names on Windows (folders like "Rysunki\Łódź"); force-included into every reader
COPY desktop/win/ /w/
RUN $CC -O2 -c /w/utf8.c -o /w/utf8.o
ENV WINFLAGS="-include /w/utf8.h -D__USE_MINGW_ANSI_STDIO=1" \
    WINLINK="/w/utf8.o -static -static-libgcc -static-libstdc++"

# libsai (MIT, github.com/Wunkolo/libsai): SAI thumbnails + our layer readers (sai/*.cpp)
ARG LIBSAI_COMMIT=f07ee8878e184eeeded79a5a2ef808bc51a3a7f7
RUN git init /libsai && cd /libsai \
    && git remote add origin https://github.com/Wunkolo/libsai \
    && git fetch --depth 1 origin "$LIBSAI_COMMIT" && git checkout FETCH_HEAD \
    && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_TOOLCHAIN_FILE=$TC \
         -DCMAKE_EXE_LINKER_FLAGS="-static -static-libgcc -static-libstdc++" \
    && cmake --build build --target Thumbnail-Sai1 Thumbnail-Sai2 -j"$(nproc)" \
    && mkdir -p /out/tools/sai \
    && cp build/Thumbnail-Sai1.exe build/Thumbnail-Sai2.exe /out/tools/sai/ && cp LICENSE /out/tools/sai/LICENSE-libsai
COPY sai/sai_layers.cpp sai/sai2_layers.cpp /libsai/
RUN cd /libsai \
    && $CXX -std=c++20 -O2 $WINFLAGS -Iinclude -Isamples sai_layers.cpp source/*.cpp $WINLINK -o /out/tools/sai/sai-layers.exe \
    && $CXX -std=c++20 -O2 -DNDEBUG $WINFLAGS -Iinclude -Isamples sai2_layers.cpp source/sai2.cpp $WINLINK -o /out/tools/sai/sai2-layers.exe

# openpsd (MIT, github.com/warrengalyen/openpsd) with our patch: PSD/PSB layers one at a time
ARG OPENPSD_COMMIT=2151a8b92fe6a7cd98cea4f9ec50a7e5df4fb921
COPY psd/ /psd-src/
RUN git init /openpsd && cd /openpsd \
    && git remote add origin https://github.com/warrengalyen/openpsd \
    && GIT_LFS_SKIP_SMUDGE=1 git fetch --depth 1 origin "$OPENPSD_COMMIT" && GIT_LFS_SKIP_SMUDGE=1 git checkout FETCH_HEAD \
    && git apply /psd-src/openpsd-artfindr.patch \
    && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTS=OFF -DBUILD_SHARED_LIBS=OFF -DCMAKE_TOOLCHAIN_FILE=$TC \
    && cmake --build build --target openpsd -j"$(nproc)" \
    && mkdir -p /out/tools/psd \
    && $CC -O2 -std=gnu17 -D_GNU_SOURCE -D_FILE_OFFSET_BITS=64 -DPSD_ENABLE_ZIP $WINFLAGS -Iinclude -Isrc -I/libsai/samples \
         /psd-src/psd_layers.c build/libopenpsd.a $WINLINK -lz -lm -o /out/tools/psd/psd-layers.exe \
    && cp LICENSE /out/tools/psd/LICENSE-openpsd

# GIMP .xcf reader (ours)
COPY xcf/ /xcf-src/
RUN mkdir -p /out/tools/xcf \
    && $CC -O2 -std=gnu17 -D_GNU_SOURCE -D_FILE_OFFSET_BITS=64 $WINFLAGS -I/libsai/samples /xcf-src/xcf_layers.c \
         $WINLINK -lz -lm -o /out/tools/xcf/xcf-layers.exe

# clip_to_psd (MIT, github.com/dobrokot/clip_to_psd): Clip Studio fallback, run by the bundled Python
ARG CLIP_TO_PSD_COMMIT=e8db68c768f52ec91ba7530820f52537261cbad0
RUN git init /clip && cd /clip \
    && git remote add origin https://github.com/dobrokot/clip_to_psd \
    && git fetch --depth 1 origin "$CLIP_TO_PSD_COMMIT" && git checkout FETCH_HEAD \
    && mkdir -p /out/tools/clip && cp clip_to_psd.py /out/tools/clip/ && cp LICENSE /out/tools/clip/LICENSE-clip_to_psd

# ------------------------------------------------------------------ Windows Python + packages
FROM python:3.12-slim-bookworm AS python
# 3.12.10 is the last 3.12 release with Windows downloads; the Docker image runs 3.12 too
ARG PY_VERSION=3.12.10
ARG PY_TAG=312
RUN apt-get update && apt-get install -y --no-install-recommends curl unzip ca-certificates \
    && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir uv
RUN mkdir -p /out/python \
    && curl -fsSL "https://www.python.org/ftp/python/${PY_VERSION}/python-${PY_VERSION}-embed-amd64.zip" -o /tmp/py.zip \
    && unzip -q /tmp/py.zip -d /out/python \
    && printf 'python%s.zip\r\n.\r\nLib\\site-packages\r\nimport site\r\n' "$PY_TAG" > "/out/python/python${PY_TAG}._pth"
COPY desktop/requirements-desktop.txt /tmp/requirements.txt
# uv resolves for Windows (markers and wheels), so this works on Linux
RUN uv pip install --no-cache --target /out/python/Lib/site-packages \
        --python-platform x86_64-pc-windows-msvc --python-version 3.12 --only-binary :all: \
        -r /tmp/requirements.txt \
    && find /out/python -name "__pycache__" -type d -prune -exec rm -rf {} +

# ------------------------------------------------------------------ result: desktop/runtime
FROM scratch
COPY --from=tools /out/ /
COPY --from=python /out/ /
