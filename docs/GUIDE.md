# ArtFindR — full guide

The short overview is in the [README](../README.md). This guide has all the details.

A private, local "Google Images" for your own art folder. Runs in Docker and talks to Ollama.

> Personal project, shared as-is under the [MIT license](../LICENSE). Issues and pull requests are welcome; no
> guarantees. Builds on libsai, openpsd and clip_to_psd: see [THIRD_PARTY.md](../THIRD_PARTY.md).

- **Search by words:** "MyOC holding a carrot", "My OC flying", "dragon at night", "wip comic page"
- **Search by picture:** paste a screenshot (Ctrl+V), drag a file in, or click 📷. The app finds the
  file the drawing lives in, even if the screenshot is cropped, resized or has Discord/Twitter UI around it.
- **Every result shows where the files are:** the path to the **.psd** (or .kra/.procreate…), plus the
  exported **.jpg/.png** copies of the same drawing. One click copies the path so you can paste it into
  Explorer/Finder or Photoshop's *Open* dialog.

## Your files stay untouched

- The drawings folder is mounted **read-only** (`:ro`) and the container's own filesystem is read-only.
  The app cannot change, move or delete anything in it, even if it had a bug.
- The app only writes to its own cache folder (**`CACHE_DIR`**, default `./cache`): a SQLite database, small thumbnails (320 px) and
  previews (640 px). Delete `./cache` at any time to start over.
- The model only ever sees the small previews, which are also kept in RAM (LRU) to feed it quickly.

## Install

You need **Docker** (Docker Desktop on Windows/macOS) and **Ollama** on a computer with a GPU (it can be a different
computer; set `OLLAMA_HOST=0.0.0.0` there so the app can reach it). Pull the models on the Ollama computer:
```bash
ollama pull qwen3.5:4b                               # describes your drawings and checks characters (fits a 4 GB GPU)
ollama pull qwen3-embedding:0.6b                     # "meaning" search (optional but recommended)
ollama pull embeddinggemma-2:440m-q8_0-text-vision   # picture likeness for finding characters
```

Then pick one of the two ways:

### Option A: the ready-made image from Docker Hub (easiest)

The image is published as [`skaizek/artfindr`](https://hub.docker.com/r/skaizek/artfindr):
```bash
docker run -d --name artfindr -p 8765:8000 \
  -v /path/to/your/art:/drawings/art:ro \
  -v /path/to/artfindr-cache:/cache \
  -e OLLAMA_URL=http://192.168.1.50:11434 \
  -e HOST_PATH_MAP_ART='/drawings/art=D:\Art' \
  skaizek/artfindr:<version>
```
Use a tag listed on the [Docker Hub tags page](https://hub.docker.com/r/skaizek/artfindr/tags). Open
**http://localhost:8765**. On TrueNAS, use the same image in a Custom App (see *TrueNAS SCALE* below).

### Option B: build it yourself

```bash
git clone https://github.com/Skaizek/ArtFindR.git
cd ArtFindR
cp .env.example .env          # then set DRAWINGS_DIR to your art folder, e.g. DRAWINGS_DIR=D:/Art, and OLLAMA_URL
docker compose up -d --build
```
Open **http://localhost:8000**. To build an image for another machine (e.g. a NAS), see
*Docker Hub (build on your PC, install on TrueNAS)* below.

Indexing happens in the background: every file gets thumbnails and fingerprints (fast, so picture search and
file-name search work almost right away). **AI descriptions are manual by default**: press **Describe all now**
(Index page or the banner) when you're ready, or turn on *Describe new drawings automatically* on the Settings page.
The bar at the top shows progress.

### Which model for which GPU
| GPU VRAM | `VISION_MODEL` | Notes |
|---|---|---|
| 4 GB and up (GTX 970, 1050 Ti…) | `qwen3.5:4b` (default) | describes and checks characters; fits a 4 GB GPU with 4096 context |
| 4 GB, want max speed | `qwen3.5:2b` | faster, but much worse descriptions (it copies details that aren't in the drawing) and more wrong character matches |

The embedding model runs on the CPU (`EMBED_ON_CPU=true`), so it never pushes the vision model out of VRAM.
GTX 900-series cards need NVIDIA driver 570 or newer for Ollama. If Ollama doesn't use the GPU, update the
driver. On Windows, Ollama's Vulkan backend is a fallback.
Watch the speed with `ollama ps` (it shows "100% GPU" when the model fits).

## TrueNAS SCALE

The app runs well on the NAS: it's light, and your drawings are already there. Ollama with your
**GTX 970 should stay on your PC**, because TrueNAS 25.10+ ships NVIDIA drivers that no longer support
pre-Turing cards (GTX 900/1000 series). The app sends the small previews over your network to Ollama on the PC.

**1. On your PC (Windows):** let Ollama accept connections from the network. Set the user environment variable
`OLLAMA_HOST=0.0.0.0`, restart Ollama, and allow port 11434 in Windows Firewall for your private network.
Give the PC a fixed IP address (a DHCP reservation in your router).
No PC on? Indexing pauses and continues later. Picture search and filename search still work.

**2. On TrueNAS:** create datasets (or folders), e.g.
- `/mnt/tank/apps/artfindr/src`: copy the project files here (unzip via SMB or `scp`)
- `/mnt/tank/apps/artfindr/cache`: the app's cache. Give the **apps** user (568) *Modify* permission
- your drawings dataset, e.g. `/mnt/tank/Art`: the **apps** user needs *Read* permission only

**3. Build the image** once in *System → Shell* (run again after updating the project files):
```bash
sudo docker build -t artfindr:local /mnt/tank/apps/artfindr/src
```

**4. Install:** *Apps → Discover Apps → ⋮ → Install via YAML*. Paste `truenas/artfindr.yaml` after
changing the 5 lines marked `<-- CHANGE`:
- `source:` of the drawings → your art dataset (mounted **read-only**)
- `source:` of the cache → your cache folder
- `OLLAMA_URL` → `http://<your-PC-IP>:11434`
- `HOST_PATH_MAP` → how your PC reaches the share, e.g. `/drawings=\\truenas\Art` (keep the single quotes).
  Results then show `\\truenas\Art\OCs\Mira\flying.psd`, which you can paste straight into Photoshop's *Open* dialog.

Open `http://<truenas-ip>:8765`.

### Sketches, lineart and photos of your screen

Picture search divides out the paper/background colour and uneven light before it looks for matching points, on
both sides: a phone photo of a sketch on a grey canvas matches the clean lineart on white in the file, and a faint
20 % sketch layer has the same strong lines as inked lineart. In tests with simulated phone photos of lineart and
sketch layers, 12 of 12 were found as exact matches (before: 4 of 12). Each match is double-checked by laying
the screenshot over the drawing: if the lines don't coincide (lookalike strokes), it isn't called a match.

PSD layers inside groups (folders), hidden layers and low-opacity layers are indexed too, each at full strength,
and every group as a whole. The viewer lists all indexed layers of a file (*N layers indexed · show*), so you can
check that the layer you're looking for is there.

After updating, every file is read once more in the background (*Updating picture search · N files left*). Search
keeps working meanwhile, and tags, descriptions and character answers are kept.

### Faster AI on a big graphics card

*Settings → AI requests at the same time* (default from `AI_PARALLEL`): with a 10 GB+ card (e.g. RTX 3080) set it to
3–4, and start Ollama with `OLLAMA_NUM_PARALLEL=4` (Windows: a system environment variable, then restart Ollama).
Describing, *Build everything* and *Find more* then work on several drawings at once: roughly 1.5–2.5× faster.
Keep 1 on 4 GB cards (GTX 970): more requests at once run out of GPU memory there. The setting applies within a few
seconds, so you can switch `OLLAMA_URL` between computers and change it to match.

### Big libraries (10 000+ files)

- **Searching never touches your drawings**: it uses the index in the cache folder, kept in memory. Your drawings
  can stay on HDDs; they're only read when a file is new or changed. An SSD for the cache helps a little (faster
  start and thumbnails); ZFS's RAM cache and an L2ARC already cover most of that.
- **Text search** stays fast at any size (SQLite full-text index + one small vector per drawing).
- **Picture search** compares the screenshot with every drawing and layer. Above ~3000 drawings/layers it switches
  to two passes: a quick pass on each drawing's 120 strongest points, then a full comparison of the best 400.
  Tested on 6 120 drawings/layers: 4.6 s → 1.1 s per search with the same results. It uses all CPU cores.
- **RAM**: about 20 KB per drawing and 12 KB per layer (20 000 files + 30 000 layers ≈ 1 GB).
- **Indexing uses several CPU cores** (`INDEX_WORKERS`, automatic = cores − 1, max 4): 2 workers read files 2.2× faster
  than 1 in tests.
- **PSD/PSB files are read one layer at a time** with `psd-layers`, built on
  [openpsd](https://github.com/warrengalyen/openpsd) (MIT, built into the image at a fixed version with a small
  patch in `psd/`): the file stays on disk and only the layer being read is in memory. A 1.7 GB, 40-layer test
  file (10 000 × 8 000) needed 250 MB. Files it can't read (e.g. 16/32-bit layers) fall back to psd-tools.
- **Layered files are indexed one picture at a time**, so a sketchbook with hundreds of layers never has all of
  them in memory.
- **Huge projects** (≥ `BIG_FILE_MB`, 400 MB by default) are read alone, with all the memory. A file whose reader
  crashes (usually out of memory) while others are being read is retried alone; only if it crashes alone too is it
  listed as unreadable. Big PSDs use Photoshop's saved merged image and small group previews; layer exports go to the
  cache disk, not memory.
- **First indexing** of 20 000 files takes a few hours (mostly reading big PSD/SAI files); AI descriptions take
  longer and only run when you ask (or turn on automatic describing).

### More than one drawings folder

Mount each folder **inside** `/drawings`, each with its own name, all read-only:
`/mnt/tank/Art` → `/drawings/Art`, `/mnt/tank/Sketches` → `/drawings/Sketches`. Don't mount two folders on the same
path: the second one would hide the first. Show each one with its own share: one variable per folder, named `HOST_PATH_MAP_` + anything
(`HOST_PATH_MAP_ART=/drawings/Art=\\truenas\Art`, `HOST_PATH_MAP_SKETCHES=/drawings/Sketches=\\truenas\Archive\Sketches`),
or all in one `HOST_PATH_MAP`, separated by `;`.
Moving an existing folder to a new mount path keeps its descriptions, tags and character answers: files that
disappear from one path and reappear with the same content elsewhere are recognised as moved.

### Docker Hub (build on your PC, install on TrueNAS)

Build on the PC (Docker Desktop, needs internet for the build), from the project folder:
```
docker login
docker build --platform linux/amd64 --build-arg APP_VERSION=0.5.9 -t <your-dockerhub-name>/artfindr:0.5.9 .
docker push <your-dockerhub-name>/artfindr:0.5.9
```
Then put `image: <your-dockerhub-name>/artfindr:0.5.9` in `truenas/artfindr.yaml`. To update later, build
and push `:0.6.0`, then *Apps → artfindr → Edit* and change the tag. The cache and all your tags/characters stay.
The image holds only the app, no drawings or settings, so a public Docker Hub repository is fine.

Prefer the command line? The normal `docker-compose.yml` works on TrueNAS too. Set the host folders in `.env`:
```
DRAWINGS_DIR=/mnt/tank/Art
CACHE_DIR=/mnt/tank/apps/artfindr/cache
SHOW_PATHS_AS=\\truenas\Art
OLLAMA_URL=http://192.168.1.50:11434
UID=568
GID=568
```

### Ollama on Linux
On Linux, Ollama listens only on 127.0.0.1 by default, so the container can't reach it. Start it with
`OLLAMA_HOST=0.0.0.0` (e.g. `sudo systemctl edit ollama` → `Environment="OLLAMA_HOST=0.0.0.0"`),
or run Ollama in Docker instead: `docker compose --profile ollama up -d`, set `OLLAMA_URL=http://ollama:11434`
in `.env`, then `docker exec artfindr-ollama ollama pull qwen3.5:4b` (and the embedding model).
Remove the `deploy:` block from that service if you have no NVIDIA GPU.

### Using ArtFindR without AI
Don't want local AI, or no graphics card for it? Turn off **Use local AI features** in Settings → Ollama and AI (the
desktop app also asks on its first start, and Docker users can set `AI_FEATURES=false`). ArtFindR then sends nothing
to Ollama, and you don't need to install it.

| Still works | Needs AI |
|---|---|
| Picture search: a screenshot or crop finds the drawing, and the layer it's on | New AI descriptions, search by meaning |
| Search by file name, folder and your own tags (and descriptions the AI already wrote) | Find more, Build everything, checking new drawings for your characters |
| Previews of PSD, Clip Studio, SAI, GIMP and other layered files | Describe from images (character descriptions) |
| Your characters and references: tag drawings with *Characters in this drawing*, answer ✓/✕ | AI double-check of results, "similar content" for picture search |

Turning AI off deletes nothing: descriptions, found characters and picture likeness stay, and when you turn it on again
it continues where it stopped.

## Teach it your OCs (important)

A small model has never seen your characters, so add them on the **My characters** tab, or just type a name into
**Characters in this drawing** on any drawing: a new name appears on My characters automatically
(with a ⚠ until it has a description).

1. **References.** Upload images (character sheet, turnaround…), or press **Use as reference…** on any drawing.
   **Fill from found drawings** copies confirmed drawings of the character into the references automatically,
   up to the limit on the Settings page (default 5). References you add yourself take the automatic places
   (limit 5, you add 2: 3 automatic) and have no limit. Removing an automatic one keeps it from coming back.
   With *Add found drawings to references automatically* (Settings, on by default) this happens by itself after
   **Find more** / **Build everything** and whenever you confirm a drawing, and *Write character descriptions
   automatically* writes the description of a character that has none (⚠).
   ★ marks the **main reference**: drawings are compared side by side against it, so pick a clear full-body one.
2. **Describe from images** lets the AI write the description from the references (one image at a time),
   then combines them. Fix the text if needed and **Save**. *Hints for the AI* help with details it keeps missing.
3. **Find more** looks for one character in your drawings. There's no need to re-describe drawings when you add a character.

### Picture likeness (finds characters faster and more reliably)
Pull the small picture model once on the Ollama computer: `ollama pull embeddinggemma-2:440m-q8_0-text-vision` (needs a recent Ollama that accepts
images in `/api/embed`). ArtFindR then turns every drawing's preview into one vector in the background (one quick
request per 8 drawings, only while the AI isn't describing; *Index → Picture likeness* shows progress) and does the
same for each character's references. Nothing is re-read from your drawing files and nothing you made is lost.

- **Find more** checks the drawings that *look* most like the character first, instead of ranking by colours and
  descriptions only, so characters drawn in unusual light or with thin descriptions aren't missed.
- **Build everything** first compares the pictures (phase *Compare pictures*), then checks each drawing only for the
  characters it looks most like (Normal) or could show (Thorough).
- **Settings → Skip drawings that look least like a character** (default 50 %): drawings in the bottom part of a
  character's look-alike list are never sent to the AI for that character, and an AI "I see Mira here" on such a
  drawing isn't believed. That removes many wrong guesses and halves the work. Lower it if a character drawn in
  very different styles is missed.
- **Empty pages** (blank comic pages, or previews that came out empty) are never checked for characters, never
  shown as "maybe" and never become references. White drawings on transparency (sprite parts, white lineart) are now
  put on dark grey instead of white paper, so they no longer vanish; files that had an empty preview are read once
  more. AI "yes" answers that were given on empty previews are taken back (yours stay).
- **"Maybe …?"** under a character search mixes picture likeness with the descriptions, so drawings that look
  like the character show up even when their description misses it. Drawings already answered "no" (by you or the
  AI) are left out, so the list only holds open questions for your ✓/✕.
- **Sketches and lineart**: every reference is also compared in black and white (only for drawings without colour; coloured drawings are compared with the coloured references only, so a blue and a red dragon of the same shape don't look alike), drawings
  with almost no colour (pencil, lineart, greyscale, phone photos of sketches) are never skipped, and for them the
  look leads, with the AI description as a tie-breaker. That description score compares the sketch's description
  with the character's description **without its colour words** ("black and white striped fur" → "striped fur"),
  ranked against other sketches only. (An earlier rule, "the better of look or description", ranked fewer of the
  confirmed sketches high in a test on a real library, once SAI 1 files had full-size pictures.) Sketches are
  described without colours, focusing on body features (ear size, horn shape, wings, tail, markings, accessories).
- It measures "looks alike", not "is the same character" (someone else's black-and-blue dragon looks alike too), so
  it never tags a drawing by itself: the AI's side-by-side check and your ✓/✕ still decide.
- After it has finished the first time, press **Check again** on characters that had many misses.

### Big library? Use "Build everything" (Index page)
After adding all your characters (with at least one reference each), press **Build everything** once instead of
running *Find more* per character. It's one pass:

1. writes descriptions for characters that have references but no description,
2. goes through every drawing **once**: describes it (if needed) and checks it against your characters right away,
   while its preview is in memory,
3. fills each character's automatic references from what was found (optional).

Modes:
- **Best matches** (recommended once drawings are described): for each character, its N most likely drawings that
  have no answer yet (picture likeness first, sketches never skipped; N on the card, default 300), all in one queue.
  16 characters × 300 = 4 800 checks instead of ~30 000 for Normal. It doesn't describe drawings. Run it again to
  check the next N.
- **Describe only**: describes the drawings that have no description yet and checks no characters.
- **Normal**: also the 2 characters every drawing looks most like.
- **Thorough**: every character a drawing could show (slowest).

**New and changed drawings are checked automatically** (*Settings → Check new and changed drawings for my
characters*, on by default): once a new drawing has its picture vector, the app picks the (up to) 2 characters it looks
most like (only if it's in that character's top 20 % by likeness, sketches top 50 %) and asks the AI about them,
without telling it which one is expected. Found → tagged, unsure → "Maybe …?", otherwise nothing. The log shows
`new drawing x.png: checked Mira, Ember -> Mira`.

**Forget AI finds** on a character card takes back everything the AI decided was that character (yes answers, the
tags it added, automatic references from those drawings) and keeps your own ✓/✕, tags and references, and drawings
with the name in the file or folder name.

Each check shows the AI the character's ★ main reference and the next two as separate pictures, then the drawing,
with the drawing's own AI description as a hint. The character's permanent features are written once by the AI
from those references (shown in the character's edit window, remade when the references change) instead of the AI
re-describing them in every check. Every check gives a real probability (read from Ollama's token probabilities):
from *Settings → Probability needed for "found"* (default 90 %) the drawing is tagged; 50 % up to that it's
**unsure** and shown first under "Maybe …?" with its percentage. In tests on 12 real characters this found 58 of 66
real matches at 50 % (49 at 90 %, with 3 wrong of 70), against 47 / 33 for one combined picture, ~25 % faster.
When the drawing already has a description, the AI answers straight away instead of first describing the drawing
again: in a test on a real library just as many were found at 90 % (52 vs 50 of 71) in 2.2 s per check instead of
3.5 s. A drawing without a description yet gets the longer question, where describing first keeps wrong "yes"
answers down. *Settings → Model for character checks* can use a bigger model than the describing one, e.g.
`qwen3.5:4b` (fits a 4 GB card). For checks with the longer question the log shows what the AI saw.

How recognition works (and why it's careful):
- Describing a drawing doesn't involve your characters: the describing model never sees the character list, so
  it can't copy their features into unrelated drawings (small models did: one character's "jester outfit" ended
  up in thousands of descriptions, and their colours in pencil sketches). Drawings with almost no colour are
  also described without colours. Characters are found only by picture likeness and the side-by-side check.
  Put a clear **full-body** reference first (★), because the check always shows it.
- **Find in my drawings** (on the character card) checks the ~150 most likely drawings (similar colours and
  description) the same way and tags the matches. Run it again to check the next batch. You don't need
  to re-describe everything.
- Searching a character's name shows **confirmed** drawings (tagged by you, confirmed by the AI, or with the name
  in the file/folder name). Below that, a **Maybe …?** section has ✓ / ✕ buttons. Every answer is stored and
  the AI never overrides it. In the viewer, ✕ on a character chip removes a wrong tag.
- Changing reference images makes the AI re-check drawings it rejected before.
- The character card counts **✓ yes / ✕ no / not checked yet**. Every drawing is checked once per character,
  **Check again** forgets the AI's "no" answers
  (its yeses and all of yours are kept) without starting anything; the next Find more / Build everything checks
  those drawings again. Useful after you change the references, the description or the check model.
  Each decision is logged: `docker logs artfindr | grep "check Mira"` shows the AI's yes/no and confidence.

Also:
- While describing your drawings, the model gets every character's description and tags the ones it recognises.
- When you search "MyOC holding a carrot", the name is recognised (also "my oc", "my_oc"), drawings tagged
  with that character go to the top, and the description helps the meaning search.
- Reference images are downscaled copies stored in the cache folder (`cache/characters/`), never in your art folder.
- The model will still miss some drawings. Open a drawing and type the character into *Characters in this drawing*.
  Your own tags are always searchable and the AI never overwrites them.
- Folder and file names are searchable too, so a folder like `OCs/Mira/` helps a lot.

## Search tips

- **Only layered files** shows only PSD/PSB/KRA/ORA/Procreate results.
- **AI double-check** has the vision model look at the top 12 text results and re-rank them (slower, often better).
- **image: also find similar content**: for picture search, the model also describes your screenshot and
  shows drawings with similar content, e.g. other drawings of the same character.
- Picture search labels: **exact** = this is the drawing (or a crop of it), **likely** = strong partial match,
  **similar** = looks alike.
- Layers of PSD/SAI files are indexed for picture search (Settings → Index layers): a sketch hidden on one layer is
  found, and the result shows the file with *in layer “…”*.

## Supported files
`.psd .psb .clip .lip .sai .sai2 .png .jpg .jpeg .webp .bmp .gif .tif .tiff .kra .ora .procreate`

- **Photoshop .psd/.psb**: the full merged image, plus layers if `INDEX_PSD_LAYERS=true`.
- **GIMP .xcf**: read with `xcf-layers`, our own reader written from GIMP's XCF specification (`xcf/`). Every
  GIMP version (1.x to 3.x), every precision (8/16/32-bit, float, linear), RLE/zlib tiles, layer groups, layer and
  group masks; one layer at a time. XCF files store no merged picture, so the whole picture is the visible layers
  put together by ArtFindR (normal blending; other blend modes are approximated). On GIMP's own test files the
  result matched GIMP's renders pixel for pixel in 9 of 10; a 102 MB file took 9 s and 140 MB of memory.
- **Clip Studio .clip (and old .lip)**: the file is shown/described by the canvas preview Clip Studio stores inside
  it. With *Index layers* on, every layer is read for picture search by our low-memory reader (`app/clipreader.py`,
  following the file structure worked out by [clip_to_psd](https://github.com/dobrokot/clip_to_psd), MIT): one layer
  and one 256-pixel block at a time, shrunk to search size straight away. On a real 54-layer 4000×6000 file:
  5 s and 130 MB (clip_to_psd, still used as a fallback: 19 s and several GB on big canvases).
- **Krita / OpenRaster / Procreate**: read from the flattened preview stored inside the file.
- **PaintTool SAI .sai / .sai2**: read with [libsai](https://github.com/Wunkolo/libsai) (MIT, built into the Docker
  image at a fixed version) plus two small readers of ours in `sai/`:
  - **SAI 1 (.sai)**: SAI 1 only stores a tiny thumbnail (~150 px), so the picture is **rebuilt from the layers** the
    way SAI stacks them (`sai_layers.cpp`): folders composited on their own, clipping groups, opacity, hidden
    layers, layer masks, and the blend modes Normal, Multiply, Screen, Overlay, Luminosity, Shade, Lumi & Shade and
    Binary Color. Checked against SAI's own export of a 57-layer drawing with nested folders, Multiply and Overlay:
    average difference 0.2/255 (only hairline edges differ); the same drawing with a mask on a folder: 0.17/255.
    SAI 1 stores layer positions 8 px off; the rebuild corrects that. Masks live in the file's `sublayers`, which
    libsai lists but doesn't decode: same tiles as paint layers, two channels forming a 16-bit value per pixel
    (16384 = shown). Linework (vector) layers store only pen strokes (points with position, pressure and a
    smooth/corner flag, plus pen size and colour per stroke); they're drawn the way SAI draws them: a curve through
    the points, thickness = size / 2 x pressure changing linearly between points, soft round dots stamped densely
    along it (hard sides, soft ends). Checked against SAI's export of a test file with pen sizes 3-180, seven
    colours, pressure tapers and corners (average difference 1/255), and of the 57-layer drawing with its lineart
    as a vector layer (1.1/255; only line edges differ). Every
    painted layer is also indexed for picture search. Each layer is read in one go (libsai's own seeking re-walks
    the file for every jump, which took minutes on big layers) and shrunk before blending, so memory stays low.
  - **SAI 2 (.sai2)**: the file is shown/described by the **full-size flattened picture SAI 2 stores in it** (not a
    rebuild). libsai's decoder for it crashed on real files (a row buffer too small for zero-runs); fixed in
    `sai2_layers.cpp`. Layers are indexed too: libsai doesn't decode SAI 2 layer pixels at all, so the format was worked
    out from real files (32×32 blocks in 32-pixel strips: compressed / solid-colour / skip records, 14-bit
    premultiplied colour; details at the top of `sai2_layers.cpp`). Verified on a real 54-layer file against the
    independent Rust decoder [mishiki/sai2-parser](https://github.com/mishiki/sai2-parser): stored picture and every
    layer pixel-for-pixel identical.
  - Files with hundreds of layers are read one layer at a time (memory stays around 200–400 MB).
  - Check a file by hand: `docker exec artfindr /opt/libsai/sai2-layers "/drawings/path/file.sai2" /tmp/x --layers --preview`
    (for .sai: `/opt/libsai/sai-layers ... /tmp/x --layers`; `composite.tga` is the rebuilt picture), then look at `/tmp/x`.

### Layers (PSD, PSB, SAI, SAI 2, Clip Studio, GIMP)
*Settings → Index layers* (on by default). Made for sketchbook files where every layer is its own drawing:
- Each painted layer (cropped to what's drawn on it) gets fingerprints for **picture search**. Paste a screenshot of a
  sketch that only exists on one layer and you get the **file**, marked *in layer “Layer 6”*. The viewer lists up to
  three layers that contain the picture, with a thumbnail of each. Click one to see the whole layer.
- Layers are **never shown as separate results**, **never described by the AI**, and **never used for character
  checks**. Those always use the file's preview.
- Tiny scraps (under ~48×48 px) and completely flat fills (paper-colour backgrounds) are skipped. Thin lineart and
  faint pencil layers are kept. Layer names are searchable as text too.
- Files whose date changed but whose content didn't (e.g. copied over again from a backup) are recognised by a
  quick content fingerprint and are **not** re-read.
- When a file changes (you add a page to a sketchbook), its layers are re-read, while the file's AI description, your tags and ✓/✕
  answers are kept. If the preview itself changed, it is described again.
- Clip Studio vector layers are included when the file has pixel data for them (newer Clip Studio versions sometimes don't save it).

## Measuring the character check

`tools/check_benchmark.py` measures how well character finding works on *your* characters, read-only, inside the
running container: `docker exec -i -e PARALLEL=4 <container> python - < tools/check_benchmark.py`. It uses your ✓
answers and file names as the answer key and prints found / wrong yes at 50 % and 90 % probability.

## Settings page

Grouped into **General**, **Ollama and AI models**, **Library** and **My characters** (each can be folded away; the
page remembers which are open). The Ollama address, the describing / check / text embedding / picture models (with "run on
CPU" for text embeddings), the AI preview size, the rescan interval and the number of files read at the same time can
be changed there without touching the TrueNAS app settings: a value saved on the page wins over the environment
variable below, and clearing a text field goes back to it. Changes apply at once (worker processes restart by
themselves when they're idle).

**Library → Preview size for layered files** (default 0 = off): drawing details normally show PSD, Clip Studio,
SAI, SAI 2, GIMP, Krita and other files the browser can't open at the small AI preview size. Enter e.g. 1280 and press
**Apply and build previews**: those files are re-read once and also get a preview of that size (WebP in the cache,
about 0.1–0.5 MB each at 2048 px), shown in drawing details. Progress shows in the bottom-left panel and on the Index
page. JPG, PNG, WebP and GIF are always shown from the original file. The AI keeps using its own
preview, so descriptions and character finds don't change. Clip Studio files only store a preview of about
1000–1500 px, so they can't be shown bigger than that; SAI 1 files get the full-size rebuild described above.

**Sorting**: the button on the right of the results line sorts the Library (date modified, newest first, by default)
and text searches (best match by default) by name, date modified or date created, ascending or descending. Each keeps
its own choice. "Date created" is when the file was created on the drawings disk (ZFS, ext4, btrfs and XFS record
it; otherwise the date modified is used); for files synced or copied to a NAS that's when the copy arrived there.
Searching a character's name gives three parts: the drawings that are that character (sortable), **Maybe …?** (AI
picks that weren't certain enough, with their percentage, most likely first) and, folded behind **Show**, other
drawings that may include the character but haven't been checked by the AI yet (most likely first).

**Exclude folders** (the button next to the search bar): one section per mapped folder (`HOST_PATH_MAP_...`), each
with its folders as a tree. Ticked folders and everything inside them are left out of everything: not indexed, not
described, not searched, not compared with your characters. **Save** applies it (Cancel throws the changes away):
the next scan skips those folders and **sets their drawings aside**: everything the index knows about them (AI
descriptions, tags, ✓/✕ answers, AI checks, picture-likeness vectors, thumbnails and previews) is moved into separate
`parked_*` tables and `thumbs/parked/` in the cache, which nothing else reads. Unticking a folder moves it all back
within seconds on the next scan, with no re-reading or re-describing. A file that changed while it was set aside is
read again as usual; one that was deleted meanwhile is dropped. Reference pictures you took from excluded folders
stay (they're stored as copies).
Ticking a folder ticks (and greys out) everything inside it; a folder you ticked on its own before stays ticked when
you untick its parent. **Settings → Library → Excluded folders** lists the excluded folders, only the top ones.

**Library → Default preview**: *Fill preview* (default) shows every drawing as big as the space allows, small ones
scaled up too; *Original size* shows it pixel for pixel, scrolling if it's bigger. The buttons under the picture in
drawing details switch between the two at any time.

## Settings (`.env`)

| Variable | Default | What it does |
|---|---|---|
| `DRAWINGS_DIR` | – | Your art folder on the host (read-only mount) |
| `CACHE_DIR` | `./cache` | Host folder for the app's database + thumbnails (writable) |
| `AI_PARALLEL` | `1` | AI requests sent to Ollama at the same time (also in Settings). 1 for 4 GB GPUs, 3–4 for 10 GB+; set `OLLAMA_NUM_PARALLEL` on the Ollama computer at least as high |
| `INDEX_WORKERS` | `0` | Files read at the same time. `0` = automatic: CPU cores − 1, at most 4. Each needs up to ~1 GB RAM for big PSD/SAI files |
| `BIG_FILE_MB` | `400` | Files at least this big are read alone, with all the memory (other workers wait) |
| `FAST_PICTURE_SEARCH_FROM` | `1000000` | Number of stored image points above which picture search uses two passes |
| `PICTURE_SEARCH_QUICK_POINTS` | `250` | How many of the screenshot's points the quick first pass compares (more = slower, rarely better) |
| `SEARCH_OLLAMA_WAIT` | `6` | Seconds a word search waits for Ollama's meaning vector before searching by words only (Ollama busy) |
| `SHOW_PATHS_AS` | = `DRAWINGS_DIR` | How paths are shown in the UI, e.g. `\\truenas\Art` for an SMB share |
| `VISION_MODEL` | `qwen3.5:4b` | Any Ollama model with image input |
| `EMBED_MODEL` | `qwen3-embedding:0.6b` | Text embedding model. Empty = keyword search only |
| `IMAGE_EMBED_MODEL` | `embeddinggemma-2:440m-q8_0-text-vision` | Picture model for finding characters (see *Picture likeness*). Empty = off |
| `LLM_IMAGE_SIZE` | `640` | Size of the preview the model sees (smaller = faster, less VRAM) |
| `EMBED_ON_CPU` | `true` | Run the small embedding model on the CPU |
| `INDEX_PSD_LAYERS` | `true` | Default for *Settings → Index layers* (PSD/PSB/SAI layers, picture search only) |
| `RESCAN_MINUTES` | `30` | Auto-detect new/changed/deleted files |
| `ORB_FEATURES` | `400` | Feature points per drawing for picture search (more = more robust, slower) |
| `MEMORY_CACHE_ITEMS` | `256` | How many previews to keep in RAM |
| `OLLAMA_NUM_CTX` | `4096` | Context size for the vision model |
| `AI_FEATURES` | `true` | `false` = use ArtFindR without AI: nothing is sent to Ollama. Picture search, file names, tags and characters still work (switch in Settings → Ollama and AI) |
| `AUTO_CAPTION` | `false` | Default for *Describe new drawings automatically* (changeable on the Settings page) |

### Several art folders
Mount each one under `/drawings` in `docker-compose.yml` and extend the path map so the paths are shown correctly:
```yaml
    volumes:
      - D:/Art:/drawings/art:ro
      - E:/OldArt:/drawings/old:ro
    environment:
      HOST_PATH_MAP: /drawings/art=D:/Art;/drawings/old=E:/OldArt
```

## How it works

```
 your art folder (read-only)          ./cache (the app's own)
        │                                  ▲
        ▼                                  │ thumbnails, previews, index.sqlite
  indexer thread ── open PSD/JPG/KRA… ─────┤
        │  fingerprints: dHash, pHash, color histogram, ORB keypoints
        ▼
  AI thread ── 640px preview ──► Ollama qwen3.5:4b ──► description + tags
                                 Ollama embedding (CPU) ► vector
  text search  = keywords (SQLite FTS5) + meaning (vectors) + OC names, merged
  image search = ORB keypoint voting over all drawings → geometric check (RANSAC) + hashes
```

Picture search runs without the AI, so it works even before the captions are done.
It compares against every drawing; with ~10,000 drawings, expect a few seconds per search.

## Troubleshooting

**"The ArtFindR server is not responding" / slow viewer while the AI is describing (fixed in this version).**
The app now reads the database on separate connections, counts progress from small indexes, and
reloads its search data in the background only when drawings change (new descriptions are patched in
without a reload). The first start after updating builds two new indexes once — on a big library on
an HDD this can take a minute or two before the page loads. The search data for ~120k pictures takes
about 4–5 GB of RAM; while drawings are being indexed, a background reload briefly needs roughly
twice that, so give the app at least 10 GB if your library is that size.
- **"unexpected EOF" / "model crashed"**: Ollama's model process died, usually because the GPU ran out of memory.
  The app sends only one image request at a time and retries with a smaller image, so a crash now and then is
  harmless. If it happens a lot, set `OLLAMA_NUM_PARALLEL=1` on the Ollama server, use `LLM_IMAGE_SIZE=512`,
  or try `qwen3.5:0.8b`.
- **"Ollama not reachable"**: check `OLLAMA_URL`. On Linux, see above (`OLLAMA_HOST=0.0.0.0`).
- **A PSD shows as unreadable**: very unusual PSD features can fail. Saving with *Maximize compatibility*
  turned on always works.
- **Permission errors on `./cache` (Linux)**: set `UID`/`GID` in `.env` to your `id -u` / `id -g`.
- **Logs** (`docker logs artfindr`, or *Apps → ArtFindR → Logs* on TrueNAS) show what the app is doing in plain lines:
  start-up settings, Ollama connected / unreachable / model missing, every file read (with layers and time), every
  drawing described, every character check (`check Mira · sketch_12.clip: YES (97%)`), searches,
  your actions (tags, references, ✓/✕, settings changes), Build everything / Find more start, steps and summary,
  and a progress line every 5 minutes while something long runs. Failed requests are logged as `ERROR`, refused
  ones and slow ones (over 3 s) as `WARNING`. The page's own polling (`GET /api/status`…) is no longer logged.
  `LOG_REQUESTS=all` brings back every request line, `PROGRESS_MINUTES` and `SLOW_REQUEST_SECONDS` change the
  intervals. Find problems quickly with `docker logs artfindr 2>&1 | grep -E "WARNING|ERROR"`.
- **Start over**: `docker compose down`, delete the contents of your cache folder, `docker compose up -d`.
- Logs: `docker compose logs -f artfindr`.
