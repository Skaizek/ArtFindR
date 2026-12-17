"""Minimal Ollama client (stdlib only) tuned for small vision models such as qwen3.5:4b."""
from __future__ import annotations

import base64
import math
import json
import logging
import io
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any

import numpy as np

from .config import settings

log = logging.getLogger("ollama")


class OllamaError(RuntimeError):
    pass


class AIOff(OllamaError):
    """AI features are turned off: nothing was sent to Ollama."""


OFF_MESSAGE = "AI features are turned off (Settings → Ollama and AI)"
_on_cache = [True, 0.0]


def keep_alive() -> Any:
    """How long Ollama keeps a model loaded. OLLAMA_KEEP_ALIVE is also Ollama's own setting, so on a PC where Ollama
    runs it is often "-1" (forever) or "300": Ollama reads those as numbers, but in a request it only takes a
    number or a text with a unit ("10m"), so plain numbers are sent as numbers (seconds; negative = forever)."""
    v = str(settings.ollama_keep_alive or "").strip()
    if not v:
        return "10m"
    try:
        return int(v)
    except ValueError:
        pass
    try:
        return float(v)
    except ValueError:
        return v


def enabled() -> bool:
    """AI features on (Settings → Ollama and AI)? Re-read every couple of seconds; forget() after a change."""
    now = time.time()
    if now - _on_cache[1] > 2:
        try:
            from . import prefs
            _on_cache[0] = bool(prefs.get("ai_enabled"))
        except Exception:  # noqa: BLE001
            _on_cache[0] = bool(settings.ai_features)
        _on_cache[1] = now
    return _on_cache[0]


def forget() -> None:
    _on_cache[1] = 0.0


def _post(path: str, payload: dict[str, Any], timeout: int | None = None) -> dict[str, Any]:
    if not enabled():
        raise AIOff(OFF_MESSAGE)
    req = urllib.request.Request(
        settings.ollama_url + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout or settings.ollama_timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:500]
        raise OllamaError(f"HTTP {e.code} from Ollama {path}: {body}") from e
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise OllamaError(f"Cannot reach Ollama at {settings.ollama_url}: {e}") from e


def _get(path: str, timeout: int = 5) -> dict[str, Any]:
    if not enabled():
        raise AIOff(OFF_MESSAGE)
    try:
        with urllib.request.urlopen(settings.ollama_url + path, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        raise OllamaError(f"Cannot reach Ollama at {settings.ollama_url}: {e}") from e


def status() -> dict[str, Any]:
    if not enabled():
        return {"disabled": True, "reachable": False, "error": OFF_MESSAGE, "url": settings.ollama_url, "models": [],
                "vision_model": settings.vision_model, "vision_model_ready": False,
                "embed_model": settings.embed_model, "embed_model_ready": False,
                "check_model": check_model(), "check_model_ready": False,
                "image_embed_model": settings.image_embed_model, "image_embed_model_ready": False}
    try:
        tags = _get("/api/tags")
    except OllamaError as e:
        return {"reachable": False, "error": str(e), "url": settings.ollama_url}
    names = [m.get("name", "") for m in tags.get("models", [])]

    def has(model: str) -> bool:
        m = model if ":" in model else model + ":latest"
        return model in names or m in names

    return {
        "reachable": True,
        "url": settings.ollama_url,
        "models": names,
        "vision_model": settings.vision_model,
        "vision_model_ready": has(settings.vision_model),
        "embed_model": settings.embed_model,
        "embed_model_ready": has(settings.embed_model) if settings.embed_model else False,
        "check_model": check_model(),
        "check_model_ready": has(check_model()),
        "image_embed_model": settings.image_embed_model,
        "image_embed_model_ready": has(settings.image_embed_model) if settings.image_embed_model else False,
    }


# ----------------------------------------------------------------------------- chat
# One vision request at a time: on a small GPU (4 GB) two image requests in parallel can run Ollama out of
# memory and crash the model ("unexpected EOF"). Captioning, character scans and searches queue up here.
def parallel() -> int:
    """How many AI requests may run at the same time (Settings page, default AI_PARALLEL). Re-read every few
    seconds, so a change applies without a restart."""
    now = time.time()
    if now - _par_cache[1] > 5:
        try:
            from . import prefs
            _par_cache[0] = max(1, min(8, int(prefs.get("ai_parallel"))))
        except Exception:  # noqa: BLE001
            _par_cache[0] = max(1, min(8, settings.ai_parallel))
        _par_cache[1] = now
    return _par_cache[0]


_par_cache = [1, 0.0]


class _Limiter:
    """Like a lock, but lets `parallel()` requests through at once (1 = one at a time, as on a 4 GB GPU)."""
    def __init__(self) -> None:
        self._cv = threading.Condition()
        self._busy = 0

    def __enter__(self):
        with self._cv:
            while self._busy >= parallel():
                self._cv.wait(timeout=1)
            self._busy += 1
        return self

    def __exit__(self, *exc) -> None:
        with self._cv:
            self._busy -= 1
            self._cv.notify_all()


_vision_lock = _Limiter()


def run_parallel(fn, items, should_stop=lambda: False):
    """Call fn(item) for every item, with up to parallel() calls running at the same time. Yields
    (item, result, error) as they finish, in the calling thread (so counting and saving stay simple)."""
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    items = iter(items)
    if parallel() <= 1:
        for it in items:
            if should_stop():
                return
            try:
                yield it, fn(it), None
            except Exception as e:  # noqa: BLE001
                yield it, None, e
        return
    with ThreadPoolExecutor(8, thread_name_prefix="ai") as pool:
        running: dict = {}
        done_feeding = False
        while True:
            while not done_feeding and len(running) < parallel() and not should_stop():
                it = next(items, _END)
                if it is _END:
                    done_feeding = True
                    break
                running[pool.submit(fn, it)] = it
            if not running:
                return
            finished, _ = wait(list(running), return_when=FIRST_COMPLETED)
            for f in finished:
                it = running.pop(f)
                try:
                    yield it, f.result(), None
                except Exception as e:  # noqa: BLE001
                    yield it, None, e


_END = object()

TRANSIENT = ("unexpected eof", "connection reset", "remote end closed", "timed out", "model runner has unexpectedly stopped",
             "llama runner process", "out of memory", "cuda error", "server busy", "503", "502")


def _is_transient(e: Exception) -> bool:
    m = str(e).lower()
    return any(t in m for t in TRANSIENT)


def _shrink_jpeg(b: bytes, factor: float = 0.7) -> bytes:
    from PIL import Image
    im = Image.open(io.BytesIO(b)).convert("RGB")
    im = im.resize((max(64, int(im.width * factor)), max(64, int(im.height * factor))), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=85)
    return out.getvalue()


def _chat(prompt: str, images: list[bytes] | None = None, schema: dict | None = None,
          temperature: float = 0.2, num_predict: int = 600, model: str | None = None) -> str:
    images = list(images or [])
    last: Exception | None = None
    for attempt in range(3):
        msg: dict[str, Any] = {"role": "user", "content": prompt}
        if images:
            msg["images"] = [base64.b64encode(b).decode() for b in images]
        payload: dict[str, Any] = {
            "model": model or settings.vision_model,
            "messages": [msg],
            "stream": False,
            "think": False,  # qwen3.5 thinks by default; we want fast, short answers
            "keep_alive": keep_alive(),
            "options": {
                "temperature": temperature,
                "num_ctx": settings.ollama_num_ctx,
                "num_predict": num_predict,
            },
        }
        if schema:
            payload["format"] = schema
        try:
            with _vision_lock:
                try:
                    out = _post("/api/chat", payload)
                except OllamaError as e:
                    # very old Ollama versions reject "think"; retry without it
                    if "think" in str(e).lower() and "unexpected" not in str(e).lower():
                        payload.pop("think", None)
                        out = _post("/api/chat", payload)
                    else:
                        raise
            text = (out.get("message") or {}).get("content", "")
            return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
        except OllamaError as e:
            last = e
            if not _is_transient(e) or attempt == 2:
                break
            log.warning("Ollama hiccup (%s); retrying with a smaller image in a moment", str(e)[:120])
            time.sleep(4 + attempt * 4)       # give Ollama time to restart the model
            images = [_shrink_jpeg(b) for b in images]
    if last and _is_transient(last):
        raise OllamaError("Ollama's model crashed while answering (usually the GPU ran out of memory). "
                          f"It was retried 3 times. Details: {str(last)[:200]}")
    raise last or OllamaError("unknown Ollama error")


def _parse_json(text: str) -> dict[str, Any]:
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    # an answer that was cut off (it ran out of room): rescue what's there instead of keeping the raw text
    salvaged = _salvage_json(text)
    if salvaged:
        return salvaged
    return {"description": text[:800], "tags": [], "characters": []}


_NEGATIVE = re.compile(r"^(none|n/?a|nothing|unknown|no|no [^,]*|without [^,]*|not [^,]*|lack(s|ing)? of [^,]*|absence of [^,]*)$")


def is_negative_tag(tag: str) -> bool:
    """Tags about what ISN'T in the picture ("none", "no wings", "without background"): they hurt search, since
    "no wings" contains the word you'd search for when you want wings."""
    return bool(_NEGATIVE.match(tag.strip().lower()))


def _salvage_json(text: str) -> dict[str, Any] | None:
    """Read the fields of an unfinished JSON answer: whole strings, and the last one even if it was cut off."""
    if not text.lstrip().startswith("{"):
        return None
    out: dict[str, Any] = {}
    for key in ("description", "features", "right", "reason"):
        m = re.search(rf'"{key}"\s*:\s*"((?:[^"\\]|\\.)*)("|$)', text, re.S)
        if m:
            val = m.group(1)
            try:
                val = json.loads(f'"{val}"')
            except json.JSONDecodeError:
                val = val.replace('\\n', ' ').replace('\\"', '"')
            if not m.group(2):        # cut off mid-sentence: end at the last full sentence
                cut = max(val.rfind(". "), val.rfind(".\n"))
                val = val[:cut + 1] if cut > 40 else val
            out[key] = val.strip()
    for key in ("tags", "characters"):
        m = re.search(rf'"{key}"\s*:\s*\[(.*?)(\]|$)', text, re.S)
        if m:
            out[key] = [json.loads(f'"{x}"') if "\\" in x else x for x in re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1))]
    return out or None


CAPTION_SCHEMA = {
    "type": "object",
    "properties": {
        "description": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "characters": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["description", "tags", "characters"],
}


def _characters_block(characters: list[dict[str, str]]) -> str:
    if not characters:
        return "Return an empty characters list."
    lines = []
    for c in characters:
        alias = f" (also called: {c['aliases']})" if c.get("aliases") else ""
        lines.append(f"- {c['name']}{alias}: {c.get('description') or 'no description'}")
    return (
        "The artist's own characters (OCs) are listed below. If a figure in the image clearly "
        "matches a description, put that exact name in \"characters\". If unsure, leave it out.\n"
        + "\n".join(lines)
    )


SKETCH_NOTE = ("This drawing has almost no colour (pencil, ink, lineart or greyscale). Do not name any colours "
               "of characters, fur, clothes or objects: describe shapes, proportions, markings and the drawing stage "
               "instead.\n")


def caption_image(jpeg: bytes, characters: list[dict[str, str]] | None = None, path_hint: str = "",
                  sketch: bool = False) -> dict[str, Any]:
    """Describe what is visible. The character list is no longer sent by default: small models copied features
    from it into unrelated drawings (a "jester outfit" in thousands of descriptions, colours in pencil sketches).
    Characters are found by picture likeness and the side-by-side check against your references instead."""
    characters = characters or []
    with_colours = "" if sketch else ", with their colours"
    colour_tags = "" if sketch else "colours, "
    sketch_note = SKETCH_NOTE if sketch else ""
    prompt = f"""You are cataloguing an artist's drawings so they can be found later by search.
Look at the image and answer ONLY with JSON: {{"description": str, "tags": [str], "characters": [str]}}

description: 3-5 plain sentences. Start with the figures: for each one, what kind of creature or person it is and its distinctive body features, described precisely: head and face shape, ears (size and shape, e.g. very large pointed ears), horns, hair or mane, wings, tail, body build, hands or paws, markings and patterns (stripes, spots, swirls), clothing and accessories (collars, scarves, jewellery, bells, emblems){with_colours}. Then what they are DOING (pose, action, e.g. flying, sitting, holding X), the background or setting, and the drawing stage (rough sketch, lineart, flat colours, fully rendered, painting). Mood and style: a few words at most. Describe only what you can see; don't guess names or hidden details, and don't list what's missing ("no ears", "no wings").
tags: 10-25 short lowercase keywords (single words or 2-word phrases): creature type, body features (e.g. large ears, curved horns, bat wings, striped tail), clothing and accessories, {colour_tags}actions, held objects, setting, art stage, composition (portrait, full body, character sheet, comic page...). Only things that ARE in the picture: never tags like "none", "no wings" or "without background".
{sketch_note}{_characters_block(characters)}
File name hint (may be meaningless): {path_hint}"""
    raw = _chat(prompt, [jpeg], CAPTION_SCHEMA, num_predict=1000)
    data = _parse_json(raw)
    if not str(data.get("description") or "").strip():
        # an empty description now and then: ask once more, a little less strictly
        data2 = _parse_json(_chat(prompt, [jpeg], CAPTION_SCHEMA, temperature=0.5, num_predict=1000))
        if str(data2.get("description") or "").strip():
            data = data2
    raw_tags = data.get("tags") or []
    if isinstance(raw_tags, str):          # one text instead of a list: split it, never into letters
        raw_tags = re.split(r"[,;\n]", raw_tags)
    elif not isinstance(raw_tags, list):
        raw_tags = []
    tags = [str(t).strip().strip("-•* ").lower() for t in raw_tags if len(str(t).strip()) > 1]
    tags = [t for t in tags if not is_negative_tag(t)]
    known = {c["name"].lower(): c["name"] for c in characters}
    for c in characters:
        for a in (c.get("aliases") or "").split(","):
            if a.strip():
                known[a.strip().lower()] = c["name"]
    chars = []
    raw_chars = data.get("characters") or []
    if isinstance(raw_chars, str):
        raw_chars = re.split(r"[,;\n]", raw_chars)
    for ch in raw_chars if isinstance(raw_chars, list) else []:
        name = known.get(str(ch).strip().lower())
        if name and name not in chars:
            chars.append(name)
    return {
        "description": str(data.get("description", "")).strip(),
        "tags": list(dict.fromkeys(tags))[:30],
        "characters": chars,
    }


FEATURES_SCHEMA = {
    "type": "object",
    "properties": {"features": {"type": "array", "items": {"type": "string"}}},
    "required": ["features"],
}


def describe_character_ref(jpeg: bytes, name: str, notes: str = "") -> list[str]:
    """Permanent look of a character from one reference image -> short feature phrases."""
    extra = f"\nThe artist adds: {notes.strip()}" if notes.strip() else ""
    prompt = f"""This is a reference image of an original character named "{name}". It may be a character
sheet showing the same character from several angles, or with expressions and outfit details.

List ONLY the character's permanent appearance, so they can be recognised in other drawings:
- what they are (human girl, fox, dragon, robot, ...) and build/size
- skin / fur / scale colours and patterns
- hair: colour, length, style
- eye colour, ears, horns, tail, wings
- main outfit and its colours, accessories (glasses, scarf, jewellery, weapon...)
- unique marks (scars, freckles, tattoos, markings)
Do NOT describe pose, expression, background, text, or art style. Be specific with colours.{extra}
Answer ONLY JSON: {{"features": ["short phrase", ...]}} with 6-15 phrases."""
    data = _parse_json(_chat(prompt, [jpeg], FEATURES_SCHEMA, temperature=0.2, num_predict=600))
    feats = data.get("features") or []
    if not feats and data.get("description"):
        feats = data["description"]
    # the model sometimes answers with one text instead of a list: split it into phrases (iterating over the text
    # itself gave single letters: "a, n, t, h, r, o, p...")
    if isinstance(feats, str):
        feats = re.split(r"[,;\n]|\.\s", feats)
    elif not isinstance(feats, list):
        feats = []
    out: list[str] = []
    for f in feats:
        for part in (re.split(r"[;\n]", f) if isinstance(f, str) else [str(f)]):
            part = part.strip().strip("-•* ").rstrip(".")
            if len(part) > 1:
                out.append(part)
    return out[:20]


PROFILE_SCHEMA = {
    "type": "object",
    "properties": {"description": {"type": "string"}},
    "required": ["description"],
}


def merge_character_profile(name: str, per_image: list[list[str]], notes: str = "") -> str:
    """Text-only call: keep what's consistent across the references, most distinctive first."""
    if len(per_image) == 1 and not notes.strip():
        return ", ".join(per_image[0][:12])
    lists = "\n".join(f"Image {i + 1}: " + "; ".join(f) for i, f in enumerate(per_image))
    extra = f"\nThe artist adds (always keep this): {notes.strip()}" if notes.strip() else ""
    prompt = f"""Below are appearance notes about the same original character "{name}", taken from
{len(per_image)} different reference images.
{lists}{extra}

Write ONE recognition profile: a comma-separated list of the features that are consistent across the
images, most distinctive first. Start with what the character is. Use specific colours. Leave out
anything that only appears once and looks like a pose, expression or background. Max 45 words.
Example style: "small orange fox girl, white-tipped tail, green scarf, round glasses, freckles"
Answer ONLY JSON: {{"description": str}}"""
    data = _parse_json(_chat(prompt, None, PROFILE_SCHEMA, temperature=0.1, num_predict=200))
    desc = str(data.get("description", "")).strip().strip('"')
    if not desc:  # fall back to the features seen most often
        counts: dict[str, int] = {}
        for feats in per_image:
            for f in feats:
                counts[f.lower()] = counts.get(f.lower(), 0) + 1
        desc = ", ".join(sorted(counts, key=lambda k: -counts[k])[:12])
    return desc


VERIFY_SCHEMA = {
    "type": "object",
    # "left"/"right" come BEFORE the answer: describing both first made the check far better in tests on real
    # characters (qwen3.5:4b found 42 of 59 with 1 wrong yes of 60; the bare yes/no question 30 of 59)
    "properties": {"left": {"type": "string"}, "right": {"type": "string"},
                   "same_character": {"type": "boolean"}, "confidence": {"type": "integer"}},
    "required": ["left", "right", "same_character", "confidence"],
}


def _confidence(v) -> int:
    """0-10. Models sometimes answer on a 0-100 scale (85, 95): bring those back to 0-10."""
    try:
        c = float(v)
    except (TypeError, ValueError):
        return 0
    if c > 10:
        c = c / 10
    return max(0, min(10, int(round(c))))


def check_model() -> str:
    """Model for character checks: Settings → 'Model for character checks', or the vision model."""
    try:
        from . import prefs
        m = (prefs.get("check_model") or "").strip()
    except Exception:  # noqa: BLE001
        m = ""
    return m or settings.vision_model


CHECK_SCHEMA = {
    "type": "object",
    "properties": {"right": {"type": "string"}, "same_character": {"type": "boolean"}, "confidence": {"type": "integer"}},
    "required": ["right", "same_character", "confidence"],
}
CHECK_SCHEMA_SHORT = {
    "type": "object",
    "properties": {"same_character": {"type": "boolean"}, "confidence": {"type": "integer"}},
    "required": ["same_character", "confidence"],
}
FEATURES_SCHEMA = {"type": "object", "properties": {"features": {"type": "string"}}, "required": ["features"]}


def _chat_raw(prompt: str, images: list[bytes], schema: dict, num_predict: int, model: str) -> dict[str, Any]:
    """One chat request that also asks for token probabilities (Ollama 0.12.11+; older ones just ignore it)."""
    payload: dict[str, Any] = {
        "model": model, "stream": False, "think": False, "keep_alive": keep_alive(),
        "messages": [{"role": "user", "content": prompt, "images": [base64.b64encode(b).decode() for b in images]}],
        "format": schema, "logprobs": True, "top_logprobs": 10,
        "options": {"temperature": 0.0, "num_ctx": settings.ollama_num_ctx, "num_predict": num_predict},
    }
    last: Exception | None = None
    for attempt in range(3):
        try:
            with _vision_lock:
                return _post("/api/chat", payload)
        except OllamaError as e:
            last = e
            if not _is_transient(e) or attempt == 2:
                break
            log.warning("Ollama hiccup (%s); retrying in a moment", str(e)[:120])
            time.sleep(4 + attempt * 4)
    raise last or OllamaError("unknown Ollama error")


def probability_of_true(out: dict[str, Any], field: str = "same_character") -> float | None:
    """How likely the model found `true` (vs `false`) right where it answered `field`: a real 0..1, unlike the
    confidence it writes (always 8-10). In tests it separated right from wrong answers well (0.94 of 1.0)."""
    text = ""
    for t in out.get("logprobs") or []:
        tok = t.get("token") or ""
        if text.rstrip().endswith(f'"{field}":') and tok.strip():
            pt = pf = 0.0
            for alt in t.get("top_logprobs") or [t]:
                a = (alt.get("token") or "").strip().lower()
                if a.startswith("t"):
                    pt += math.exp(alt["logprob"])
                elif a.startswith("f"):
                    pf += math.exp(alt["logprob"])
            return pt / (pt + pf) if pt + pf > 0 else None
        text += tok
    return None


def character_features(ref_images: list[bytes], name: str, description: str) -> str:
    """The character's permanent visible features in the model's own words, written ONCE from its references and
    then reused in every check (instead of the model re-describing the references each time)."""
    out = _chat_raw(f"""These {len(ref_images)} pictures all show the same original character named "{name}" ({description or ""}).
In one or two sentences, list its permanent visible features: species and body type, body colours and colour pattern,
markings, horns, wings, hair, anything that tells it apart from similar characters. Answer ONLY JSON: {{"features": str}}""",
                    ref_images, FEATURES_SCHEMA, 220, check_model())
    return str(_parse_json((out.get("message") or {}).get("content", "")).get("features") or "").strip()


def verify_character(ref_images: list[bytes], drawing: bytes, name: str, features: str,
                     drawing_description: str | None = None) -> tuple[bool, float, str]:
    """Is the character in the drawing? Returns (same, probability 0..1, what the AI saw in the drawing).

    The references go in as separate pictures FIRST and the drawing LAST, so every check of the same character
    starts identically and Ollama can reuse its work on the references. Tested on 12 real characters against one
    combined picture: found 58 of 66 instead of 47 (49 instead of 33 above 90 %), and ~25 % faster.
    """
    described = bool(drawing_description and drawing_description.strip())
    hint = (f'An earlier automatic description of the DRAWING (may be inaccurate): "{drawing_description.strip()[:600]}"\n'
            if described else "")
    head = f"""The first {len(ref_images)} pictures show the same original character named "{name}" in different poses or versions.
Its permanent features: {features or "see the pictures"}
The LAST picture is a different drawing (the DRAWING).
{hint}"""
    if described:
        # the drawing already has a description: answer straight away, without describing it again. Test 8 on a real
        # library (146 pairs): as many found at >= 90 % (52 vs 50 of 71, wrong 2 vs 1 of 75), 2.2 s instead of 3.5 s.
        # Without a description, describing first matters (it said yes to the wrong character far less), so that
        # case keeps the longer question below.
        prompt = head + f"""
"same_character": true if the main character in the DRAWING is "{name}". Pose, angle, art style, outfit, lighting and
sketchiness may differ; species, body shape, colour pattern and markings should match.
Answer ONLY JSON: {{"same_character": bool, "confidence": 0-10}}"""
        out = _chat_raw(prompt, list(ref_images) + [drawing], CHECK_SCHEMA_SHORT, 60, check_model())
    else:
        prompt = head + f"""
1. "right": describe the main character in the DRAWING in a few words: species, body colours, markings, horns/wings/hair
   (or "none" if there is no character).
2. "same_character": true if that character is "{name}". Pose, angle, art style, outfit, lighting and sketchiness
   may differ; species, body shape, colour pattern and markings should match.
Answer ONLY JSON: {{"right": str, "same_character": bool, "confidence": 0-10}}"""
        out = _chat_raw(prompt, list(ref_images) + [drawing], CHECK_SCHEMA, 160, check_model())
    data = _parse_json((out.get("message") or {}).get("content", ""))
    same = data.get("same_character")
    if isinstance(same, str):
        same = same.strip().lower() in ("true", "yes")
    p = probability_of_true(out)
    if p is None:      # Ollama too old for token probabilities: fall back to the written confidence
        c = _confidence(data.get("confidence", 0)) / 10
        p = c if same else 1 - c
    return bool(same), float(p), str(data.get("right") or "")[:160]


JUDGE_SCHEMA = {
    "type": "object",
    "properties": {"score": {"type": "integer"}, "reason": {"type": "string"}},
    "required": ["score"],
}


def judge_match(jpeg: bytes, query: str) -> int:
    """0-10: how well the picture matches the search text (used for optional AI re-ranking)."""
    prompt = (
        f'Search query: "{query}"\n'
        "Rate from 0 to 10 how well this drawing matches the query (10 = exactly this). "
        'Answer ONLY JSON: {"score": int, "reason": str}'
    )
    data = _parse_json(_chat(prompt, [jpeg], JUDGE_SCHEMA, temperature=0.0, num_predict=80))
    try:
        return max(0, min(10, int(data.get("score", 0))))
    except (TypeError, ValueError):
        return 0


# ----------------------------------------------------------------------------- embeddings
def embed_images(jpegs: list[bytes]) -> np.ndarray:
    """Normalized picture vectors (IMAGE_EMBED_MODEL) for a batch of small JPEGs. Runs on the GPU and takes
    one of the 'AI requests at the same time' slots, so it never piles on top of describing."""
    import base64
    if not settings.image_embed_model:
        raise OllamaError("no IMAGE_EMBED_MODEL set")
    payload: dict[str, Any] = {"model": settings.image_embed_model,
                               "input": [{"image": base64.b64encode(j).decode()} for j in jpegs],
                               "keep_alive": keep_alive()}
    with _vision_lock:
        out = _post("/api/embed", payload, timeout=300)
    vecs = np.asarray(out.get("embeddings") or [], dtype=np.float32)
    if vecs.ndim != 2 or len(vecs) != len(jpegs):
        raise OllamaError("unexpected picture embedding response (does this Ollama version / model accept images "
                          "in /api/embed? Update Ollama, or set IMAGE_EMBED_MODEL to a vision embedding model)")
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-9
    return vecs


def embed(texts: list[str], timeout: float = 120) -> np.ndarray | None:
    """Normalized embeddings, or None when no embedding model is configured/available."""
    if not settings.embed_model or not texts:
        return None
    payload: dict[str, Any] = {"model": settings.embed_model, "input": texts,
                               "keep_alive": keep_alive()}
    if settings.embed_on_cpu:
        payload["options"] = {"num_gpu": 0}
    out = _post("/api/embed", payload, timeout=timeout)
    vecs = np.asarray(out.get("embeddings") or [], dtype=np.float32)
    if vecs.ndim != 2 or len(vecs) != len(texts):
        raise OllamaError("unexpected embedding response")
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-9
    return vecs
