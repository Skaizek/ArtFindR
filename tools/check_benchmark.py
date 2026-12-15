"""ArtFindR: measure the character check on YOUR characters and drawings. Read-only, nothing is changed.

Run inside the ArtFindR container:
    docker exec -i -e PARALLEL=4 <container> python - < tools/check_benchmark.py

Answer key: drawings you marked ✓ for a character and drawings with its name in the file or folder name = "yes";
drawings belonging to another character = "no". "sep" is what the app does; the others are alternatives that were
compared while developing it.
Options: -e MODEL=qwen3.5:4b  -e PER_SIDE=5  -e HARD_ANSWERS=/cache/hard.json

Sets: A = random pairs from the answer key, B = the hard drawings in HARD_ANSWERS (optional).

  base      3 references + the drawing in ONE combined picture (the winner of test 6)
  A  sep    the 3 references and the drawing as SEPARATE pictures, references first, plus a short description of the
            character made ONCE per character, so the AI only describes the drawing. Checks are grouped by character,
            so Ollama can reuse its work on the references (same start of every check of that character).
  B  2nd    only for checks where "base" was unsure (10-90 %): 2 more variants (other references, bigger pictures)
            + "sep", and the average of all 4 probabilities decides
  C  vec    "base" probability combined with picture likeness (no extra AI requests)
"""
import base64
import io
import json
import math
import os
import random
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.getenv("ARTFINDR_DIR", "/srv"))
from PIL import Image, ImageDraw  # noqa: E402

from app import characters, imaging  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import db  # noqa: E402
from app.indexer import get_llm_image  # noqa: E402

MODEL = os.getenv("MODEL", "qwen3.5:4b")
RUNS = [r.strip().lower() for r in os.getenv("RUNS", "ref1,ref2,ref3,ref4").split(",") if r.strip()]
PER_SIDE = int(os.getenv("PER_SIDE", "5"))
PARALLEL = int(os.getenv("PARALLEL", "1"))
SIZE = 512
random.seed(7)

SCHEMA = {"type": "object", "properties": {"left": {"type": "string"}, "right": {"type": "string"},
          "same_character": {"type": "boolean"}, "confidence": {"type": "integer"}},
          "required": ["left", "right", "same_character", "confidence"]}

# Optional: your own answers for hard drawings, as a JSON file inside the container, e.g. /cache/hard.json:
#   {"some_drawing.png": ["Mira"], "other_dragon.jpg": []}
# (file name -> which of your characters are really in it). Without it only the random pairs (set A) are tested.
HARD = {k: set(v) for k, v in json.load(open(os.environ["HARD_ANSWERS"])).items()} if os.getenv("HARD_ANSWERS") else {}

def chat(prompt: str, image: bytes, schema: dict, n: int = 240) -> dict:
    payload = {"model": MODEL, "stream": False, "think": False, "keep_alive": settings.ollama_keep_alive,
               "messages": [{"role": "user", "content": prompt, "images": [base64.b64encode(image).decode()]}],
               "format": schema, "logprobs": True, "top_logprobs": 10,
               "options": {"temperature": 0.0, "num_ctx": settings.ollama_num_ctx, "num_predict": n}}
    req = urllib.request.Request(settings.ollama_url + "/api/chat", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())


def p_true(out: dict, field: str = "same_character") -> float | None:
    """Probability the model gave to `true` (vs `false`) at the token right after "<field>":"""
    lps = out.get("logprobs") or []
    text = ""
    for k, t in enumerate(lps):
        if text.rstrip().endswith(f'"{field}":') and (t.get("token") or "").strip():
            pt = pf = 0.0
            for alt in t.get("top_logprobs") or [t]:
                tok = (alt.get("token") or "").strip().lower()
                if tok.startswith("t"):
                    pt += math.exp(alt["logprob"])
                elif tok.startswith("f"):
                    pf += math.exp(alt["logprob"])
            return pt / (pt + pf) if pt + pf > 0 else None
        text += t.get("token", "")
    return None


def panel(img, size, label):
    p = Image.new("RGB", (size, size + 28), (255, 255, 255))
    im = img.copy()
    im.thumbnail((size - 8, size - 8), Image.Resampling.LANCZOS)
    p.paste(im, ((size - im.width) // 2, 28 + (size - im.height) // 2))
    ImageDraw.Draw(p).text((8, 8), label, fill=(0, 0, 0))
    return p


def caption(iid):
    r = db.one("SELECT caption FROM items WHERE id=?", (iid,))
    return r["caption"] if r else None


def name_of(iid):
    r = db.one("SELECT f.path FROM items i JOIN files f ON f.id=i.file_id WHERE i.id=?", (iid,))
    return r["path"].rsplit("/", 1)[-1] if r else str(iid)


def known_yes(c):
    ids = {r["item_id"] for r in db.q("SELECT item_id FROM char_checks WHERE char_id=? AND source='user' AND same=1", (c["id"],))}
    try:
        ids |= {r[0] for r in db.q("SELECT rowid FROM items_fts WHERE items_fts MATCH ?", (f'path_text:"{c["name"].lower()}"*',))}
    except Exception:  # noqa: BLE001
        pass
    no = {r["item_id"] for r in db.q("SELECT item_id FROM char_checks WHERE char_id=? AND source='user' AND same=0", (c["id"],))}
    layers = {r["id"] for r in db.q("SELECT id FROM items WHERE layer_name IS NOT NULL")}
    return ids - no - layers




def ref_files(cid):
    files = [characters.ref_path(cid, r["id"]) for r in characters.refs(cid)]   # ★ main first
    return [f for f in files if f.exists()]


def picture(cid, drawing_jpeg, n):
    refs = ref_files(cid)[:n]
    if not refs or not drawing_jpeg:
        return None, 0
    k = len(refs)
    out = Image.new("RGB", ((k + 1) * (SIZE + 12), SIZE + 28), (40, 40, 40))
    for j, rf in enumerate(refs):
        out.paste(panel(Image.open(rf).convert("RGB"), SIZE, f"REFERENCE {j + 1}" if k > 1 else "REFERENCE"), (j * (SIZE + 12), 0))
    out.paste(panel(Image.open(io.BytesIO(drawing_jpeg)).convert("RGB"), SIZE, "DRAWING"), (k * (SIZE + 12), 0))
    return imaging.encode_jpeg(out, (k + 1) * (SIZE + 12), quality=88), k


def prompt(name, desc, drawing_desc, k):
    hint = f'\nAn earlier automatic description of the DRAWING (may be inaccurate): "{drawing_desc.strip()[:600]}"\n' if drawing_desc else ""
    if k > 1:
        head = (f'The first {k} pictures in this image (REFERENCE 1-{k}) all show the same original character named "{name}"\n'
                f'({desc or "no description"}), in different poses, views or versions. The last picture (DRAWING, far right) is a different drawing.')
        left, right, who = "the character in the REFERENCE pictures", "the main character in the DRAWING", "the DRAWING"
    else:
        head = (f'The LEFT half of this image is reference art of an original character named "{name}"\n'
                f'({desc or "no description"}). The RIGHT half is a different drawing.')
        left, right, who = "the character on the LEFT", "the main character on the RIGHT", "the RIGHT character"
    return f"""{head}
{hint}
First describe what you see, then decide.
1. "left": {left} in a few words: species, body colours, markings, horns/wings/hair.
2. "right": {right} in the same way (or "none" if there is no character).
3. "same_character": true if {who} is "{name}". Pose, angle, art style, outfit, lighting and
   sketchiness may differ; species, body shape, colour pattern and markings should match.
Answer ONLY JSON: {{{{"left": str, "right": str, "same_character": bool, "confidence": 0-10}}}}"""



DESC_SCHEMA = {"type": "object", "properties": {"features": {"type": "string"}}, "required": ["features"]}
SEP_SCHEMA = {"type": "object", "properties": {"right": {"type": "string"}, "same_character": {"type": "boolean"},
              "confidence": {"type": "integer"}}, "required": ["right", "same_character", "confidence"]}


def chat_images(prompt_text, images, schema, n=240):
    payload = {"model": MODEL, "stream": False, "think": False, "keep_alive": settings.ollama_keep_alive,
               "messages": [{"role": "user", "content": prompt_text, "images": [base64.b64encode(i).decode() for i in images]}],
               "format": schema, "logprobs": True, "top_logprobs": 10,
               "options": {"temperature": 0.0, "num_ctx": settings.ollama_num_ctx, "num_predict": n}}
    req = urllib.request.Request(settings.ollama_url + "/api/chat", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())


def single_jpeg(img, size=SIZE):
    im = img.copy()
    im.thumbnail((size, size), Image.Resampling.LANCZOS)
    return imaging.encode_jpeg(im, size, quality=88)


_ref_jpegs, _ref_desc = {}, {}


def ref_jpegs(cid, n=3, skip=0):
    key = (cid, n, skip)
    if key not in _ref_jpegs:
        _ref_jpegs[key] = [single_jpeg(Image.open(f).convert("RGB")) for f in ref_files(cid)[skip:skip + n]]
    return _ref_jpegs[key]


def ref_description(c):
    if c["id"] not in _ref_desc:
        imgs = ref_jpegs(c["id"])
        out = chat_images(f"""These {len(imgs)} pictures all show the same original character named "{c['name']}" ({c['description'] or ''}).
In one or two sentences, list its permanent visible features: species and body type, body colours and colour pattern,
markings, horns, wings, hair, anything that tells it apart from similar characters. Answer ONLY JSON: {{"features": str}}""",
                          imgs, DESC_SCHEMA, 200)
        _ref_desc[c["id"]] = json.loads(out["message"]["content"]).get("features", "")
    return _ref_desc[c["id"]]


def run_base(c, iid, n=3, skip=0, size=SIZE):
    global SIZE
    refs = ref_files(c["id"])[skip:skip + n] or ref_files(c["id"])[:n]
    dj = get_llm_image(iid)
    if not refs or not dj:
        return None
    k = len(refs)
    out = Image.new("RGB", ((k + 1) * (size + 12), size + 28), (40, 40, 40))
    for j, rf in enumerate(refs):
        out.paste(panel(Image.open(rf).convert("RGB"), size, f"REFERENCE {j + 1}" if k > 1 else "REFERENCE"), (j * (size + 12), 0))
    out.paste(panel(Image.open(io.BytesIO(dj)).convert("RGB"), size, "DRAWING"), (k * (size + 12), 0))
    pic = imaging.encode_jpeg(out, (k + 1) * (size + 12), quality=88)
    t = time.time()
    o = chat(prompt(c["name"], c["description"], caption(iid), k), pic, SCHEMA)
    p = p_true(o)
    return (p if p is not None else float(json.loads(o["message"]["content"]).get("same_character", False))), time.time() - t


def run_sep(c, iid):
    refs = ref_jpegs(c["id"])
    dj = get_llm_image(iid)
    if not refs or not dj:
        return None
    feats = ref_description(c)
    cap = caption(iid)
    hint = f'An earlier automatic description of the DRAWING (may be inaccurate): "{cap.strip()[:600]}"\n' if cap else ""
    text = f"""The first {len(refs)} pictures show the same original character named "{c['name']}" in different poses or versions.
Its permanent features: {feats}
The LAST picture is a different drawing (the DRAWING).
{hint}
1. "right": describe the main character in the DRAWING in a few words: species, body colours, markings, horns/wings/hair
   (or "none" if there is no character).
2. "same_character": true if that character is "{c['name']}". Pose, angle, art style, outfit, lighting and sketchiness
   may differ; species, body shape, colour pattern and markings should match.
Answer ONLY JSON: {{"right": str, "same_character": bool, "confidence": 0-10}}"""
    t = time.time()
    o = chat_images(text, refs + [single_jpeg(Image.open(io.BytesIO(dj)).convert("RGB"))], SEP_SCHEMA, 160)
    p = p_true(o)
    return (p if p is not None else float(json.loads(o["message"]["content"]).get("same_character", False))), time.time() - t


chars = [dict(r) for r in db.q("SELECT id, name, description FROM characters ORDER BY name")]
yes_of = {c["id"]: known_yes(c) for c in chars}
set_a = []
for c in chars:
    if not ref_files(c["id"]) or len(yes_of[c["id"]]) < 3:
        continue
    pos = random.sample(sorted(yes_of[c["id"]]), min(PER_SIDE, len(yes_of[c["id"]])))
    others = sorted(set().union(*(yes_of[o["id"]] for o in chars if o["id"] != c["id"])) - yes_of[c["id"]])
    neg = random.sample(others, min(PER_SIDE, len(others)))
    set_a += [("A", c, i, True) for i in pos] + [("A", c, i, False) for i in neg]
set_b = []
for r in db.q("SELECT item_id, GROUP_CONCAT(char_id) cs FROM char_checks WHERE same=1 GROUP BY item_id HAVING COUNT(*) >= 2"):
    fname = name_of(r["item_id"])
    if fname not in HARD:
        continue
    for cid in {int(x) for x in r["cs"].split(",")}:
        c = next((x for x in chars if x["id"] == cid), None)
        if c and ref_files(cid):
            set_b.append(("B", c, r["item_id"], c["name"] in HARD[fname]))
cases = sorted(set_a + set_b, key=lambda x: x[1]["id"])          # grouped by character (for "sep")
print(f"{len(set_a)} random pairs + {len(set_b)} hard pairs · model {MODEL} · {PARALLEL} at a time\n", flush=True)


def pmap(fn, items):
    with ThreadPoolExecutor(PARALLEL) as ex:
        return list(ex.map(fn, items))


def stats(rows):
    """rows: [(set, truth, prob)] -> text per set"""
    out = []
    for s in ("A", "B"):
        yes_p = [p for ss, t, p in rows if ss == s and t]
        no_p = [p for ss, t, p in rows if ss == s and not t]
        if not yes_p and not no_p:
            continue
        pairs_ = [(a, b) for a in yes_p for b in no_p]
        auc = sum(1.0 if a > b else 0.5 if a == b else 0.0 for a, b in pairs_) / max(1, len(pairs_))
        f50, w50 = sum(p >= .5 for p in yes_p), sum(p >= .5 for p in no_p)
        f90, w90 = sum(p >= .9 for p in yes_p), sum(p >= .9 for p in no_p)
        unsure = sum(.5 <= p < .9 for p in yes_p + no_p)
        out.append(f"{s}: ≥50% found {f50:2}/{len(yes_p)} wrong {w50:2}/{len(no_p)} | ≥90% found {f90:2}/{len(yes_p)} "
                   f"wrong {w90:2}/{len(no_p)} | unsure 50-90%: {unsure:2} | separation {auc:.2f}")
    return out


summary = []

# ---- base
t0 = time.time()
base = pmap(lambda cs: run_base(cs[1], cs[2]), cases)
t_base = time.time() - t0
rows_base = [(cs[0], cs[3], r[0]) for cs, r in zip(cases, base) if r]
print(f"=== base: 3 references in one picture   ({t_base:.0f}s, {sum(r[1] for r in base if r) / max(1, len(rows_base)):.1f}s per check)")
for l in stats(rows_base):
    print("  " + l)
summary.append(("base", stats(rows_base), t_base))
print(flush=True)

# ---- A: separate pictures, character description once, grouped by character
t0 = time.time()
for c in {cs[1]["id"]: cs[1] for cs in cases}.values():
    ref_description(c)
t_desc = time.time() - t0
t0 = time.time()
sep = pmap(lambda cs: run_sep(cs[1], cs[2]), cases)
t_sep = time.time() - t0
rows_sep = [(cs[0], cs[3], r[0]) for cs, r in zip(cases, sep) if r]
print(f"=== A sep: separate pictures, references first   ({t_sep:.0f}s + {t_desc:.0f}s for {len(_ref_desc)} character descriptions, "
      f"{sum(r[1] for r in sep if r) / max(1, len(rows_sep)):.1f}s per check)")
for l in stats(rows_sep):
    print("  " + l)
for c in {cs[1]["id"]: cs[1] for cs in cases}.values():
    print(f"    {c['name']}: {_ref_desc.get(c['id'], '')[:150]}")
summary.append(("A sep", stats(rows_sep), t_sep + t_desc))
print(flush=True)

# ---- B: second look for the unsure middle
mid = [k for k, r in enumerate(base) if r and .1 < r[0] < .9]
t0 = time.time()
v_other = pmap(lambda k: run_base(cases[k][1], cases[k][2], 3, 3), mid)        # other references (4-6), if any
v_big = pmap(lambda k: run_base(cases[k][1], cases[k][2], 3, 0, 768), mid)     # bigger pictures
t_second = time.time() - t0
final = [r[0] if r else None for r in base]
for j, k in enumerate(mid):
    ps = [base[k][0]] + [x[0] for x in (v_other[j], v_big[j], sep[k]) if x]
    final[k] = sum(ps) / len(ps)
rows_b = [(cs[0], cs[3], p) for cs, p in zip(cases, final) if p is not None]
print(f"=== B 2nd look: {len(mid)} unsure checks ({len(mid) * 100 // max(1, len(cases))} %) asked 2 more ways + sep, average decides "
      f"({t_second:.0f}s extra)")
for l in stats(rows_b):
    print("  " + l)
summary.append(("B 2nd", stats(rows_b), t_base + t_second + t_sep))
print(flush=True)

# ---- C: probability + picture likeness
try:
    from app import looks
    lk = {}
    for c in {cs[1]["id"]: cs[1] for cs in cases}.values():
        res = looks.character_scores(c["id"])
        for cs in cases:
            if cs[1]["id"] == c["id"] and res is not None:
                lk[(c["id"], cs[2])] = looks.percentile(res, cs[2])
    print("=== C probability + picture likeness (no extra AI requests)")
    for w in (0.15, 0.3, 0.5):
        rows_c = []
        for cs, r in zip(cases, base):
            if r:
                l = lk.get((cs[1]["id"], cs[2]))
                rows_c.append((cs[0], cs[3], (1 - w) * r[0] + w * (l if l is not None else 0.5)))
        for l in stats(rows_c):
            print(f"  likeness weight {w:.2f}  " + l)
        summary.append((f"C vec {w:.2f}", stats(rows_c), t_base))
except Exception as e:  # noqa: BLE001
    print("  (picture likeness not available:", e, ")")
print()

print("SUMMARY (model " + MODEL + ")")
for name, lines, secs in summary:
    for l in lines:
        print(f"  {name:11} {l}  [{secs:.0f}s]")
print("\nDone. Nothing was changed.")
