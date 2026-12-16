"""'Build everything': one pass over the whole library instead of one scan per character.

Phase 1  characters: write descriptions for characters that have references but no description yet
Phase 2  drawings:   for every drawing, once: describe it (if needed) and check it against your characters
Phase 3  references: fill each character's automatic references from the drawings that were found

Everything is saved as it goes (descriptions, yes/no answers), so stopping and starting again resumes
where it left off and never repeats finished work.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

import numpy as np
from PIL import Image

from . import characters, imaging, indexer, looks, ollama, prefs
from .db import db

log = logging.getLogger("batch")

_lock = threading.Lock()
status: dict[str, Any] = {"state": "idle"}

BEST_DEFAULT = 300

MODES = {
    "best": "Check each character's most likely unchecked drawings (fastest; run again to go deeper)",
    "quick": "Only describe the drawings that have no description yet, no character checks",
    "normal": "Also check the 2 characters every drawing looks most like",
    "thorough": "Check every drawing against every character it could show (slowest, finds the most)",
}


def running() -> bool:
    return status.get("state") == "running"


def _char_profiles() -> list[dict[str, Any]]:
    """Per character: colour palette of the references + embedding of the description (for ranking)."""
    out = []
    for c in db.q("SELECT id, name, description FROM characters"):
        refs = characters.refs(c["id"])
        if not refs:
            continue
        hists = []
        for r in refs:
            p = characters.ref_path(c["id"], r["id"])
            if p.exists():
                hists.append(np.frombuffer(imaging.color_hist(Image.open(p).convert("RGB")), dtype=np.float32))
        emb = shape_emb = None
        if c["description"]:
            try:
                v = ollama.embed([c["description"], characters.shape_text(c["description"]) or c["description"]])
                if v is not None:
                    emb, shape_emb = v[0], v[1]
            except ollama.OllamaError:
                emb = None
        out.append({"id": c["id"], "name": c["name"], "description": c["description"] or "",
                    "hists": hists, "emb": emb, "shape_emb": shape_emb, "looks": looks.character_scores(c["id"])})
    return out


def _skipped_by_looks(res: dict[str, Any] | None) -> set[int]:
    """Drawings that look least like a character (bottom 'likeness_skip' %): not checked for it."""
    if res is None:
        return set()
    under = set(res["ids"][res["rank"] < looks.skip_share()].tolist())
    blank = set(res.get("blank", ()))
    return (under - (res["low"] - blank)) | blank


def _likely(item_id: int, profiles: list[dict[str, Any]], k: int) -> list[dict[str, Any]]:
    r = db.one("SELECT color, embedding FROM items WHERE id=?", (item_id,))
    if r is None:
        return []
    col = np.frombuffer(r["color"], dtype=np.float32) if r["color"] else None
    emb = np.frombuffer(r["embedding"], dtype=np.float32) if r["embedding"] else None
    if looks.blank_item(item_id):
        return []                            # empty preview: nothing to check
    scored = []
    for p in profiles:
        pct = looks.percentile(p["looks"], item_id) if p.get("looks") is not None else None
        if pct is not None and looks.is_sketch(p["looks"], item_id):
            pct = None            # sketch / lineart: colours + description first, the look only helps (below)
            sketch_pct = looks.percentile(p["looks"], item_id)
        else:
            sketch_pct = 0.0
        if pct is not None:
            if pct < looks.skip_share():
                continue                     # looks too different: never worth an AI check
            scored.append((10.0 + pct, p))   # picture likeness ranks above the rough colour/description score
            continue
        s = 0.0
        if sketch_pct:
            # sketch: the look leads, the description (without colour words) only breaks ties
            ref = p.get("shape_emb") if p.get("shape_emb") is not None else p["emb"]
            s += 2.0 * sketch_pct
            if emb is not None and ref is not None and len(ref) == len(emb):
                s += 0.5 * float(emb @ ref)
            scored.append((s, p))
            continue
        else:
            if col is not None and p["hists"]:
                s += max(float(np.minimum(col, h).sum()) for h in p["hists"])
            if emb is not None and p["emb"] is not None and len(p["emb"]) == len(emb):
                s += 1.5 * float(emb @ p["emb"])
        scored.append((s, p))
    scored.sort(key=lambda t: -t[0])
    return [p for _, p in scored[:k]]


_est_cache: dict[str, tuple[float, Any, dict[str, Any]]] = {}


def estimate(mode: str = "normal", per_char: int = BEST_DEFAULT) -> dict[str, Any]:
    """The estimate, remembered for a minute (the page asks every few seconds; nothing it counts changes
    that fast unless a run, Find more or a setting changes it, which the key notices)."""
    key = (db.one("SELECT COUNT(*) n FROM char_checks")["n"], looks.vectors.version, looks.skip_share(),
           db.one("SELECT COUNT(*) n FROM character_refs")["n"], indexer.pending_descriptions())
    ck = f"{mode}:{per_char}"
    hit = _est_cache.get(ck)
    if hit and hit[1] == key and time.time() - hit[0] < 60:
        return hit[2]
    out = _estimate(mode, per_char)
    _est_cache[ck] = (time.time(), key, out)
    return out


def _estimate(mode: str = "normal", per_char: int = BEST_DEFAULT) -> dict[str, Any]:
    """How many AI requests a run would need. Checks that were already made (by you, an earlier run,
    or Find more) are answered from memory, so they don't count."""
    items = db.one("SELECT COUNT(*) n FROM items WHERE layer_name IS NULL")["n"]
    to_describe = indexer.pending_descriptions()
    with_refs = [c["id"] for c in db.q("SELECT id FROM characters") if characters.refs(c["id"])]
    n_chars = len(with_refs)
    checks = 0
    if n_chars and mode == "best":
        # up to `per_char` per character, never more than are left unchecked and not skipped by likeness
        for cid in with_refs:
            answered = db.one("SELECT COUNT(*) n FROM char_checks WHERE char_id=?", (cid,))["n"]
            skipped = len(_skipped_by_looks(looks.character_scores(cid)))
            checks += max(0, min(per_char, items - answered - skipped))
        to_describe = 0                          # this mode doesn't describe drawings
    elif n_chars and mode != "quick":
        # per drawing: how many of the characters (with references) have not been checked yet
        marks = ",".join("?" * n_chars)
        done = {r["item_id"]: r["n"] for r in db.q(
            f"SELECT item_id, COUNT(*) n FROM char_checks WHERE char_id IN ({marks}) GROUP BY item_id", tuple(with_refs))}
        per_item = n_chars if mode == "thorough" else min(2, n_chars)
        skipped: dict[int, int] = {}
        for cid in with_refs:                    # drawings that look too different aren't checked
            for iid in _skipped_by_looks(looks.character_scores(cid)):
                skipped[iid] = skipped.get(iid, 0) + 1
        for r in db.q("SELECT id FROM items WHERE layer_name IS NULL"):
            unchecked = max(0, n_chars - done.get(r["id"], 0) - skipped.get(r["id"], 0))
            checks += min(per_item, unchecked)   # normal: "up to", the 2 likeliest may already be checked
    elif mode == "quick":
        checks = 0                               # describing only: characters come from the checks
    profiles, profile_requests = 0, 0
    for c in db.q("SELECT id FROM characters WHERE description IS NULL OR description=''"):
        n = len(characters.refs(c["id"]))
        if n:
            profiles += 1
            profile_requests += n + (1 if n > 1 else 0)   # one per reference + one to combine them
    requests = to_describe + checks + profile_requests
    return {"items": items, "to_describe": to_describe, "characters": n_chars, "checks": checks,
            "profiles": profiles, "requests": requests, "same_as_thorough": n_chars <= 2,
            "hours_low": round(requests * 3 / 3600, 1), "hours_high": round(requests * 8 / 3600, 1)}


def _run(opts: dict[str, Any]) -> None:
    st = status
    mode = opts.get("mode", "normal")
    try:
        # ---------------- phase 1: character descriptions
        st.update(phase="characters", done=0, total=0)
        todo = [dict(c) for c in db.q("SELECT id, name, aliases FROM characters WHERE description IS NULL OR description=''")
                if characters.refs(c["id"])]
        if todo:
            log.info("Build everything · step 1: writing descriptions for %s", ", ".join(c["name"] for c in todo))
        st["total"] = len(todo)
        for c in todo:
            if st.get("stop"):
                break
            st["current"] = c["name"]
            try:
                prof = characters.build_profile(c["id"])
                characters.save(c["name"], c["aliases"] or "", prof["description"], c["id"])
                st["profiles_written"] = st.get("profiles_written", 0) + 1
            except ollama.OllamaError as e:
                st["errors"] = st.get("errors", 0) + 1
                st["last_error"] = str(e)
            st["done"] += 1

        # ---------------- phase 2a: picture likeness for every drawing (quick), so the checks go where they matter
        if looks.enabled() and mode != "quick" and ollama.status().get("image_embed_model_ready"):
            missing = len(looks.missing(10**9))
            st.update(phase="pictures", done=0, total=missing, current="Comparing pictures", started_phase=time.time())
            if missing:
                log.info("Build everything · step 2: comparing pictures of %d drawings", missing)
            if missing:
                def prog(n: int) -> None:
                    st["done"] = n
                    spent = time.time() - st["started_phase"]
                    st["eta_seconds"] = int(spent / n * (missing - n)) if n else None
                try:
                    looks.embed_missing(lambda: bool(st.get("stop")), prog)
                except ollama.OllamaError as e:   # carry on without it (colours + descriptions only)
                    st["errors"] = st.get("errors", 0) + 1
                    st["last_error"] = "picture likeness: " + str(e)
            if st.get("stop"):
                st["state"] = "stopped"
                return

        if mode == "best":
            _run_best(st, max(10, min(5000, int(opts.get("per_char") or BEST_DEFAULT))))
            indexer.state.bump()
            _finish_refs(st, opts)
            _summary(st)
            return

        # ---------------- phase 2: one pass over every drawing
        profiles = _char_profiles()
        ids = [r["id"] for r in db.q("SELECT id FROM items WHERE layer_name IS NULL ORDER BY id")]   # never layers
        st.update(phase="drawings", done=0, total=len(ids), started_phase=time.time())
        log.info("Build everything · step 3: describing and checking %d drawings", len(ids))
        fails = 0
        found: dict[str, int] = {}
        def one(iid: int) -> dict[str, int]:
            """Everything for one drawing; several drawings run at once with AI_PARALLEL above 1."""
            row = db.one("SELECT i.captioned_at, f.path FROM items i JOIN files f ON f.id=i.file_id WHERE i.id=?", (iid,))
            if row is None:
                return {}
            st["current"] = row["path"].split("/")[-1]
            got = {"described": 0, "checks": 0}
            if row["captioned_at"] is None:
                indexer.caption_item(iid)
                got["described"] = 1
            if mode != "quick" and profiles:
                k = len(profiles) if mode == "thorough" else 2
                for p in _likely(iid, profiles, k):
                    asked = db.one("SELECT 1 FROM char_checks WHERE item_id=? AND char_id=?", (iid, p["id"])) is None
                    if characters.check(p, iid):
                        characters._set_ai_tag(iid, p["name"], True)
                    got["checks"] += int(asked)      # answers from memory cost nothing: don't count them
            return got

        for iid, got, err in ollama.run_parallel(one, ids, lambda: bool(st.get("stop"))):
            if err is None:
                st["described"] = st.get("described", 0) + got.get("described", 0)
                st["checks"] = st.get("checks", 0) + got.get("checks", 0)
                for r in db.q("""SELECT c.name FROM char_checks k JOIN characters c ON c.id=k.char_id
                                 WHERE k.item_id=? AND k.same=1""", (iid,)):
                    found[r["name"]] = found.get(r["name"], 0) + 1
                st["found"] = found
                fails = 0
            elif isinstance(err, ollama.OllamaError):
                fails += 1
                st["errors"] = st.get("errors", 0) + 1
                st["last_error"] = str(err)
                if fails >= 5 * ollama.parallel():
                    raise ollama.OllamaError("Ollama failed 5 times in a row: " + str(err))
                time.sleep(5)
            else:
                log.error("build everything: drawing %s failed: %s", iid, err)
                st["errors"] = st.get("errors", 0) + 1
                st["last_error"] = str(err)
            st["done"] += 1
            spent = time.time() - st["started_phase"]
            st["eta_seconds"] = int(spent / st["done"] * (st["total"] - st["done"])) if st["done"] else None
        indexer.state.bump()

        _finish_refs(st, opts)
        _summary(st)
    except Exception as e:  # noqa: BLE001
        log.exception("build everything failed")
        st.update(state="error", error=str(e))
    finally:
        st["current"] = None
        st["finished"] = time.time()
        indexer.state.bump()


def _run_best(st: dict[str, Any], per_char: int) -> None:
    """Best matches: for every character, its `per_char` most likely drawings that have no answer yet
    (picture likeness first, sketches never skipped), checked in one queue. Running it again goes deeper."""
    pairs: list[tuple[dict[str, Any], int]] = []
    for c in db.q("SELECT id, name, description FROM characters ORDER BY name"):
        if st.get("stop"):
            return
        if not characters.refs(c["id"]):
            continue
        st["current"] = f"Choosing drawings for {c['name']}"
        for iid in characters.candidates(c["id"], per_char):
            pairs.append((dict(c), iid))
    # interleave characters, so stopping early still gives every character its best candidates
    by_char: dict[int, list] = {}
    for p in pairs:
        by_char.setdefault(p[0]["id"], []).append(p)
    # characters take turns in blocks of 20: stopping early still gives every character its best candidates,
    # and within a block every check starts with the same reference pictures, which Ollama can reuse
    queue = []
    BLOCK = 20
    for k in range(0, max((len(v) for v in by_char.values()), default=0), BLOCK):
        for v in by_char.values():
            queue.extend(v[k:k + BLOCK])
    st.update(phase="drawings", done=0, total=len(queue), started_phase=time.time())
    log.info("Build everything · best matches: %d checks (%s)", len(queue),
             ", ".join(f"{v[0][0]['name']} {len(v)}" for v in by_char.values()) or "nothing left")
    found: dict[str, int] = dict(st.get("found") or {})
    fails = 0

    def one(pair):
        c, iid = pair
        r = db.one("SELECT f.path FROM items i JOIN files f ON f.id=i.file_id WHERE i.id=?", (iid,))
        st["current"] = f"{c['name']} · {r['path'].rsplit('/', 1)[-1]}" if r else c["name"]
        ok = characters.check(c, iid)
        if ok:
            characters._set_ai_tag(iid, c["name"], True)
        return ok

    for (c, iid), ok, err in ollama.run_parallel(one, queue, lambda: bool(st.get("stop"))):
        if err is None:
            st["checks"] = st.get("checks", 0) + 1
            if ok:
                found[c["name"]] = found.get(c["name"], 0) + 1
                st["found"] = found
            fails = 0
        elif isinstance(err, ollama.OllamaError):
            fails += 1
            st["errors"] = st.get("errors", 0) + 1
            st["last_error"] = str(err)
            if fails >= 5 * ollama.parallel():
                raise ollama.OllamaError("Ollama failed 5 times in a row: " + str(err))
            time.sleep(5)
        else:
            log.error("best matches: %s / drawing %s failed: %s", c["name"], iid, err)
            st["errors"] = st.get("errors", 0) + 1
            st["last_error"] = str(err)
        st["done"] += 1
        spent = time.time() - st["started_phase"]
        st["eta_seconds"] = int(spent / st["done"] * (st["total"] - st["done"])) if st["done"] else None


def _finish_refs(st: dict[str, Any], opts: dict[str, Any]) -> None:
    # ---------------- phase 3: references from what was found
    if opts.get("fill_refs", True) and not st.get("stop"):
        chars = db.q("SELECT id, name FROM characters")
        st.update(phase="references", done=0, total=len(chars), eta_seconds=None)
        log.info("Build everything · step 4: filling references")
        for c in chars:
            st["current"] = c["name"]
            try:
                st["refs_added"] = st.get("refs_added", 0) + characters.fill_auto_refs(c["id"])["added"]
            except Exception as e:  # noqa: BLE001
                log.info("filling references for %s failed: %s", c["name"], e)
            if prefs.get("auto_profile") and characters.write_missing_profile(c["id"]):
                st["profiles_written"] = st.get("profiles_written", 0) + 1
            st["done"] += 1


def _summary(st: dict[str, Any]) -> None:
    st["state"] = "stopped" if st.get("stop") else "done"
    took = time.time() - st.get("started", time.time())
    log.info("Build everything %s after %s: %d described, %d character checks, found: %s%s%s",
             "stopped" if st.get("stop") else "finished",
             f"{took/3600:.1f} h" if took >= 5400 else f"{took/60:.0f} min",
             st.get("described", 0), st.get("checks", 0),
             ", ".join(f"{k} {v}" for k, v in (st.get("found") or {}).items()) or "nothing new",
             f", {st['refs_added']} references added" if st.get("refs_added") else "",
             f", {st['errors']} errors (last: {st.get('last_error')})" if st.get("errors") else "")


def start(opts: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        if running():
            return status
        if any(s.get("state") == "running" for s in characters.scans.values()):
            raise ValueError("A character scan is running. Wait for it or stop it first.")
        status.clear()
        status.update(state="running", started=time.time(), mode=opts.get("mode", "normal"), phase="starting",
                      done=0, total=0, described=0, checks=0, errors=0, found={})
        try:
            e = estimate(opts.get("mode", "normal"), max(10, min(5000, int(opts.get("per_char") or BEST_DEFAULT))))
            log.info("Build everything started (%s): %d drawings, %d to describe, %d characters, ~%d character checks, "
                     "~%d AI requests", opts.get("mode", "normal"), e["items"], e["to_describe"], e["characters"],
                     e["checks"], e["requests"])
        except Exception:  # noqa: BLE001
            log.info("Build everything started (%s)", opts.get("mode", "normal"))
        threading.Thread(target=_run, args=(opts,), daemon=True, name="build-everything").start()
        return status


def stop() -> None:
    status["stop"] = True
