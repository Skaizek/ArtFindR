"""Runtime configuration, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def posix(path: str) -> str:
    """D:\\Art\\x.psd -> D:/Art/x.psd. Paths are stored and compared with forward slashes on every system."""
    return str(path).replace("\\", "/") if os.name == "nt" else str(path)


def _path_map(raw: str) -> list[tuple[str, str]]:
    """HOST_PATH_MAP="/drawings/art=D:\\Art;/drawings/old=E:\\Old" -> [(container, host)]"""
    out = []
    for part in raw.split(";"):
        if "=" in part:
            c, h = part.split("=", 1)
            out.append((c.strip().rstrip("/"), h.strip()))
    # longest container prefix first
    out.sort(key=lambda t: len(t[0]), reverse=True)
    return out


@dataclass
class Settings:
    # Desktop app (Electron): the drawings folders are chosen in Settings → Library instead of mounted at /drawings
    desktop: bool = _bool("ARTFINDR_DESKTOP", False)
    drawings_root: Path = Path(os.getenv("DRAWINGS_ROOT", "/drawings"))
    cache_dir: Path = Path(os.getenv("CACHE_DIR", "/cache"))

    ollama_url: str = os.getenv("OLLAMA_URL", "http://host.docker.internal:11434").rstrip("/")
    vision_model: str = os.getenv("VISION_MODEL", "qwen3.5:4b")
    embed_model: str = os.getenv("EMBED_MODEL", "qwen3-embedding:0.6b")
    # picture likeness for character finding: one vector per drawing preview, compared with the references.
    # Empty = off (characters are then ranked by colours and descriptions only).
    image_embed_model: str = os.getenv("IMAGE_EMBED_MODEL", "embeddinggemma-2:440m-q8_0-text-vision")
    ollama_timeout: int = _int("OLLAMA_TIMEOUT", 300)
    ollama_keep_alive: str = os.getenv("OLLAMA_KEEP_ALIVE", "10m")
    ollama_num_ctx: int = _int("OLLAMA_NUM_CTX", 4096)
    # Run the (tiny) embedding model on the CPU so it never pushes the vision model out of VRAM
    embed_on_cpu: bool = _bool("EMBED_ON_CPU", True)

    # Image sent to the LLM (longest side, px). Small = fast + fits small models.
    llm_image_size: int = _int("LLM_IMAGE_SIZE", 640)
    # Small grid thumbnails written to the cache folder for the WebUI
    # (a preview at LLM_IMAGE_SIZE is cached there too).
    thumb_size: int = _int("THUMB_SIZE", 320)
    # How many downscaled LLM images to keep in RAM (LRU).
    memory_cache_items: int = _int("MEMORY_CACHE_ITEMS", 256)

    orb_features: int = _int("ORB_FEATURES", 400)
    index_psd_layers: bool = _bool("INDEX_PSD_LAYERS", True)   # default for the Settings toggle
    psd_layer_min_fraction: float = float(os.getenv("PSD_LAYER_MIN_FRACTION", "0.0005"))
    max_layers_per_psd: int = _int("MAX_LAYERS_PER_PSD", 1000)

    auto_caption: bool = _bool("AUTO_CAPTION", False)  # default for the Settings page toggle
    # AI features (Ollama) on/off: default for the switch in Settings → Ollama and AI. Off: picture search, file
    # names, your tags and characters only; nothing is sent to Ollama and earlier AI results are kept
    ai_features: bool = _bool("AI_FEATURES", True)
    rescan_minutes: int = _int("RESCAN_MINUTES", 30)
    index_workers: int = _int("INDEX_WORKERS", 0)
    ai_parallel: int = _int("AI_PARALLEL", 1)       # AI requests at the same time (default for the Settings page)
    big_file_mb: int = _int("BIG_FILE_MB", 400)     # files this big are read alone, with all the memory   # files read at the same time; 0 = automatic (CPU cores - 1, max 4)
    scan_on_start: bool = _bool("SCAN_ON_START", True)

    extensions: tuple[str, ...] = tuple(
        e.strip().lower()
        for e in os.getenv(
            "EXTENSIONS",
            ".psd,.psb,.clip,.lip,.sai,.sai2,.xcf,.png,.jpg,.jpeg,.webp,.bmp,.gif,.tif,.tiff,.kra,.ora,.procreate",
        ).split(",")
        if e.strip()
    )
    exclude_dirs: tuple[str, ...] = tuple(
        d.strip()
        for d in os.getenv("EXCLUDE_DIRS", ".git,@eaDir,$RECYCLE.BIN,.Trash,node_modules").split(",")
        if d.strip()
    )
    host_path_map: list[tuple[str, str]] = field(
        # HOST_PATH_MAP, plus any HOST_PATH_MAP_<anything> (one variable per mounted folder)
        default_factory=lambda: _path_map(";".join(v for k, v in sorted(os.environ.items())
                                                   if k == "HOST_PATH_MAP" or k.startswith("HOST_PATH_MAP_")))
    )

    @property
    def db_path(self) -> Path:
        return self.cache_dir / "index.sqlite"

    @property
    def thumbs_dir(self) -> Path:
        return self.cache_dir / "thumbs"

    def to_host_path(self, container_path: str) -> str:
        """Translate /drawings/foo/bar.psd into the path as seen on your computer."""
        if self.desktop:          # real paths already: only show them the Windows way
            return container_path.replace("/", "\\") if os.name == "nt" else container_path
        for c, h in self.host_path_map:
            if container_path == c or container_path.startswith(c + "/"):
                rest = container_path[len(c):].lstrip("/")
                windows = "\\" in h or (len(h) > 1 and h[1] == ":")
                sep = "\\" if windows else "/"
                base = h.replace("/", "\\") if windows else h
                if not rest:
                    return base
                return base.rstrip("\\/") + sep + rest.replace("/", sep)
        return container_path


settings = Settings()
