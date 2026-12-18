# ---- stage 1: build the PaintTool SAI preview extractors from libsai (MIT, github.com/Wunkolo/libsai)
FROM python:3.12-slim AS sai-tools
ARG LIBSAI_COMMIT=f07ee8878e184eeeded79a5a2ef808bc51a3a7f7
RUN apt-get update && apt-get install -y --no-install-recommends g++ cmake make git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN git init /libsai && cd /libsai \
    && git remote add origin https://github.com/Wunkolo/libsai \
    && git fetch --depth 1 origin "$LIBSAI_COMMIT" && git checkout FETCH_HEAD \
    && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
         -DCMAKE_EXE_LINKER_FLAGS="-static-libstdc++ -static-libgcc" \
    && cmake --build build --target Thumbnail-Sai1 Thumbnail-Sai2 -j"$(nproc)" \
    && mkdir -p /out && cp build/Thumbnail-Sai1 build/Thumbnail-Sai2 LICENSE /out/
# our layer compositor (sai/sai_layers.cpp) on top of libsai
COPY sai/sai_layers.cpp /libsai/
COPY sai/sai2_layers.cpp /libsai/
RUN cd /libsai && g++ -std=c++20 -O2 -Iinclude -Isamples sai_layers.cpp source/*.cpp \
        -static-libstdc++ -static-libgcc -o /out/sai-layers \
    && g++ -std=c++20 -O2 -DNDEBUG -Iinclude -Isamples sai2_layers.cpp source/sai2.cpp \
        -static-libstdc++ -static-libgcc -o /out/sai2-layers

# Photoshop PSD/PSB layer reader for big files (openpsd, MIT, github.com/warrengalyen/openpsd), pinned, with our
# small patch (psd/openpsd-artfindr.patch): layer pixels are read from the file one layer at a time
ARG OPENPSD_COMMIT=2151a8b92fe6a7cd98cea4f9ec50a7e5df4fb921
RUN apt-get update && apt-get install -y --no-install-recommends zlib1g-dev pkg-config && rm -rf /var/lib/apt/lists/*
COPY psd/ /psd-src/
RUN git init /openpsd && cd /openpsd \
    && git remote add origin https://github.com/warrengalyen/openpsd \
    && GIT_LFS_SKIP_SMUDGE=1 git fetch --depth 1 origin "$OPENPSD_COMMIT" && GIT_LFS_SKIP_SMUDGE=1 git checkout FETCH_HEAD \
    && git apply /psd-src/openpsd-artfindr.patch \
    && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTS=OFF -DBUILD_SHARED_LIBS=OFF \
    && cmake --build build --target openpsd -j"$(nproc)" \
    && gcc -O2 -std=c17 -D_GNU_SOURCE -DPSD_ENABLE_ZIP -Iinclude -Isrc -I/libsai/samples \
         /psd-src/psd_layers.c build/libopenpsd.a -Wl,-Bstatic -lz -Wl,-Bdynamic -lm -static-libgcc -o /out/psd-layers \
    && mkdir -p /out/psd && cp LICENSE /out/psd/LICENSE-openpsd

# GIMP .xcf reader (ours: xcf/xcf_layers.c, written from GIMP's XCF specification)
COPY xcf/ /xcf-src/
RUN gcc -O2 -std=c17 -D_GNU_SOURCE -I/libsai/samples /xcf-src/xcf_layers.c \
        -Wl,-Bstatic -lz -Wl,-Bdynamic -lm -static-libgcc -o /out/xcf-layers

# Clip Studio layer exporter (MIT, github.com/dobrokot/clip_to_psd), pinned
ARG CLIP_TO_PSD_COMMIT=e8db68c768f52ec91ba7530820f52537261cbad0
RUN git init /clip && cd /clip \
    && git remote add origin https://github.com/dobrokot/clip_to_psd \
    && git fetch --depth 1 origin "$CLIP_TO_PSD_COMMIT" && git checkout FETCH_HEAD \
    && mkdir -p /out/clip && cp clip_to_psd.py LICENSE /out/clip/

# ---- stage 2: the app
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# libgl/glib are needed by OpenCV; libgomp by psd-tools' numeric deps
RUN apt-get update && apt-get install -y --no-install-recommends \
        libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY --from=sai-tools /out/ /opt/libsai/
ENV SAI_TOOLS_DIR=/opt/libsai
COPY --from=sai-tools /out/clip/ /opt/clip/
COPY --from=sai-tools /out/psd-layers /opt/psd/psd-layers
COPY --from=sai-tools /out/psd/LICENSE-openpsd /opt/psd/
ENV PSD_TOOL=/opt/psd/psd-layers
COPY --from=sai-tools /out/xcf-layers /opt/xcf/xcf-layers
ENV XCF_TOOL=/opt/xcf/xcf-layers
ENV CLIP_TOOL=/opt/clip/clip_to_psd.py

# version shown in the app (bottom of the side menu); set with  --build-arg APP_VERSION=0.7.2a
ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION
LABEL org.opencontainers.image.version=$APP_VERSION

# ---- settings: every one can be changed with an environment variable (shown on Docker Hub and by `docker inspect`)
ENV OLLAMA_URL=http://host.docker.internal:11434 \
    VISION_MODEL=qwen3.5:4b \
    EMBED_MODEL=qwen3-embedding:0.6b \
    IMAGE_EMBED_MODEL=embeddinggemma-2:440m-q8_0-text-vision \
    EMBED_ON_CPU=true \
    LLM_IMAGE_SIZE=640 \
    OLLAMA_TIMEOUT=300 \
    OLLAMA_KEEP_ALIVE=10m \
    OLLAMA_NUM_CTX=4096 \
    HOST_PATH_MAP= \
    INDEX_PSD_LAYERS=true \
    AUTO_CAPTION=false \
    RESCAN_MINUTES=30 \
    INDEX_WORKERS=0 \
    AI_PARALLEL=1 \
    BIG_FILE_MB=400 \
    SCAN_ON_START=true \
    EXCLUDE_DIRS=".git,@eaDir,\$RECYCLE.BIN,.Trash,node_modules" \
    THUMB_SIZE=320 \
    MEMORY_CACHE_ITEMS=256 \
    ORB_FEATURES=400 \
    MAX_LAYERS_PER_PSD=1000 \
    DRAWINGS_ROOT=/drawings \
    CACHE_DIR=/cache

LABEL org.opencontainers.image.title="ArtFindR" \
      org.opencontainers.image.description="Google-Images-style search for your own drawings (PSD, SAI, SAI 2, Clip Studio) with Ollama. Mount drawings read-only at /drawings, cache at /cache, web UI on port 8000."

# /drawings = your art (mount read-only), /cache = the app's index and thumbnails
VOLUME ["/drawings", "/cache"]

# run as an unprivileged user; it only needs to READ /drawings and WRITE /cache
RUN useradd -u 1000 -m drawer
USER drawer

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/status',timeout=4)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
