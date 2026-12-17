"""Settings you change in the web UI (Settings page). Stored in the cache database."""
from __future__ import annotations

import json
import os
from typing import Any

from .config import settings
from .db import db

db.x("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

DEFAULTS: dict[str, Any] = {
    # local AI (Ollama) on/off. Off: no requests to Ollama at all; descriptions, tags and character answers the AI
    # made earlier stay and are still searched; they are just not added to or redone
    "ai_enabled": settings.ai_features,
    # describe new drawings with the AI as soon as they're indexed (off = only when you ask)
    "auto_describe": settings.auto_caption,
    # how many confirmed drawings are copied into a character's references automatically
    "auto_ref_limit": 5,
    # index the layers of PSD/PSB/SAI files, only for picture search (never described or shown on their own)
    "index_layers": settings.index_psd_layers,
    # after Find more / Build everything / your ✓: copy found drawings into the automatic references
    "auto_fill_refs": True,
    # characters without a description get one written from their references automatically
    "auto_profile": True,
    # AI requests sent to Ollama at the same time: 1 for small GPUs, 3-4 for big ones (Ollama needs
    # OLLAMA_NUM_PARALLEL at least as high)
    "ai_parallel": max(1, min(8, settings.ai_parallel)),
    # picture likeness: drawings in the bottom N % by look-alike score for a character are not sent to the AI
    # for that character (0 = check everything the modes ask for)
    "likeness_skip": 50,
    # an AI "yes, same character" counts only with at least this confidence (0-10)
    "min_confidence": 8,
    # model for character checks ("" = the vision model). qwen3.5:4b was clearly better than 2b in tests
    "check_model": "",
    # pixels per side of the side-by-side picture (512: tested best balance; 768 slightly better, slower)
    "check_size": 512,
    "view_size": 0,              # Library: bigger viewer picture for layered files (px, 0 = off)
    "view_default": "fill",      # Library: how drawing details show a picture: "fill" or "original"
    # a character check counts as FOUND at this probability (%); 50 % up to this = unsure (shown in Maybe)
    "found_probability": 90,
    # new and changed drawings are checked for the characters they look most like
    "auto_check_new": True,
}

# Settings that start from the environment (TrueNAS app settings / .env) but can be changed on the Settings page.
# A value saved on the page wins over the environment variable; clearing it ("") goes back to the variable.
ENV_PREFS: dict[str, tuple[str, str]] = {      # pref key -> (settings attribute, environment variable)
    "ollama_url": ("ollama_url", "OLLAMA_URL"),
    "vision_model": ("vision_model", "VISION_MODEL"),
    "embed_model": ("embed_model", "EMBED_MODEL"),
    "embed_on_cpu": ("embed_on_cpu", "EMBED_ON_CPU"),
    "image_embed_model": ("image_embed_model", "IMAGE_EMBED_MODEL"),
    "llm_image_size": ("llm_image_size", "LLM_IMAGE_SIZE"),
    "rescan_minutes": ("rescan_minutes", "RESCAN_MINUTES"),
    "index_workers": ("index_workers", "INDEX_WORKERS"),
}
_ENV_DEFAULTS = {k: getattr(settings, a) for k, (a, _) in ENV_PREFS.items()}
DEFAULTS.update(_ENV_DEFAULTS)


def apply_env_prefs() -> None:
    """Put the Settings-page values into the running configuration (and the environment, so newly started
    indexing processes get them too)."""
    for k, (attr, env) in ENV_PREFS.items():
        v = get(k)
        setattr(settings, attr, v)
        os.environ[env] = ("true" if v else "false") if isinstance(v, bool) else str(v)


def get(key: str) -> Any:
    r = db.one("SELECT value FROM app_settings WHERE key=?", (key,))
    if r is None:
        return DEFAULTS[key]
    try:
        return json.loads(r["value"])
    except ValueError:
        return DEFAULTS[key]


def all_prefs() -> dict[str, Any]:
    return {k: get(k) for k in DEFAULTS}


def update(values: dict[str, Any]) -> dict[str, Any]:
    for k, v in values.items():
        if k not in DEFAULTS:
            continue
        if k == "check_model":
            v = str(v or "").strip()[:100]
        elif k == "ollama_url":
            v = str(v or "").strip().rstrip("/")
            if not v:
                db.x("DELETE FROM app_settings WHERE key=?", (k,))
                continue
            if not v.startswith(("http://", "https://")):
                v = "http://" + v
            if v.count(":") < 2:                 # no port given: Ollama's default
                v += ":11434"
        elif k in ("vision_model", "embed_model", "image_embed_model"):
            v = str(v if v is not None else "").strip()[:100]
            if k == "vision_model" and not v:
                db.x("DELETE FROM app_settings WHERE key=?", (k,))
                continue
        elif k == "llm_image_size":
            v = max(256, min(1536, int(v)))
        elif k == "rescan_minutes":
            v = max(0, min(10080, int(v)))
        elif k == "index_workers":
            v = max(0, min(16, int(v)))
        elif isinstance(DEFAULTS[k], bool):
            v = bool(v)
        elif k == "ai_parallel":
            v = max(1, min(8, int(v)))
        elif k == "likeness_skip":
            v = max(0, min(90, int(v)))
        elif k == "found_probability":
            v = max(50, min(99, int(v)))
        elif k == "view_default":
            v = "original" if str(v) == "original" else "fill"
        elif k == "view_size":
            v = 0 if int(v) <= 0 else max(512, min(8192, int(v)))
        elif k == "check_size":
            v = max(256, min(1024, int(v)))
        elif k == "min_confidence":
            v = max(1, min(10, int(v)))
        elif isinstance(DEFAULTS[k], int):
            v = max(0, min(50, int(v)))
        db.x("INSERT INTO app_settings(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
             (k, json.dumps(v)))
    apply_env_prefs()
    return all_prefs()


apply_env_prefs()      # values saved on the Settings page win over the environment from the start
