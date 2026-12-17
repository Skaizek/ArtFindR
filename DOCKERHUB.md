# ArtFindR

**A private "Google Images" for your own art folder.** Type *"Mira flying at night"* or paste a screenshot, and
ArtFindR shows which file the drawing lives in, including the exact **layer** of a .psd, .sai, .sai2, .clip or .xcf.
It also learns your **original characters** and finds them across your whole library.

Source code, issues and full documentation: **[github.com/Skaizek/ArtFindR](https://github.com/Skaizek/ArtFindR)**

Everything runs on your own hardware with [Ollama](https://ollama.com). Nothing is uploaded anywhere, and your
drawings are **never modified**: mount them read-only.

## Features

- **Search by words:** "dragon at night", "sketch of a hand", "comic page with Mira". Keywords and meaning search
  over AI descriptions, your tags, and file and folder names.
- **Search by picture:** paste (Ctrl+V), drop or upload a screenshot, a cropped part or a phone photo of a sketch.
  It finds the source file even if the picture only exists on a hidden layer, and labels each result **exact**,
  **likely** or **similar**.
- **Layered files read one layer at a time,** with low memory use:
  - PSD/PSB with our openpsd-based reader;
  - SAI and SAI 2 (built on libsai, plus our own SAI 2 layer decoder);
  - Clip Studio, with our own block-wise reader;
  - GIMP XCF, with our own reader.
- **My characters:** add a few reference pictures per OC.
  - The AI compares drawings with them and finds the character, with a real probability for each answer.
  - Confident finds are tagged. Uncertain ones wait under **"Maybe …?"** for your ✓/✕, and your answers are final.
  - **Picture likeness** picks which drawings are worth checking, so a 20,000-drawing library takes about an hour
    on a 10 GB GPU, not days.
  - New and changed drawings are checked automatically.
- **Results show your own paths:** `C:\Art\OCs\Mira\flying.psd` or `\\nas\Art\…`, one click to copy, plus all
  exported copies of the same drawing (.png, .jpg…).
- **Big libraries:** tested with 120,000+ drawings and layers. Search stays fast on HDDs, and huge projects are
  read without running out of memory.
- **Material Design 3 web UI** with light and dark themes. Most settings, including the Ollama address and all models,
  can be changed on the Settings page while the app runs.

## Quick start

```
docker run -d --name artfindr -p 8765:8000 \
  -v /path/to/your/art:/drawings/art:ro \
  -v /path/to/artfindr-cache:/cache \
  -e OLLAMA_URL=http://192.168.1.50:11434 \
  -e HOST_PATH_MAP_ART='/drawings/art=C:\Art' \
  skaizek/artfindr:<version>        # e.g. the tag you pushed
```

Then open `http://<host>:8765`.

**On the Ollama computer,** pull the models once:
```
ollama pull qwen3.5:4b                                # describes drawings and checks characters
ollama pull qwen3-embedding:0.6b                      # meaning search
ollama pull embeddinggemma-2:440m-q8_0-text-vision    # picture likeness
```
Ollama must accept connections from the network: set `OLLAMA_HOST=0.0.0.0` on that computer. A recent Ollama is
needed for picture embeddings and token probabilities.

## Recommended models

`qwen3.5:4b` (the default) does both describing and character checks, and fits a 4 GB GPU (e.g. GTX 970) with 4096
context. On a 10 GB+ GPU (e.g. RTX 3080) set *AI requests at the same time* to 4–8.

In tests on real characters, `qwen3.5:4b` found far more real matches with far fewer wrong ones than `qwen3.5:2b`,
and `qwen3.5:2b` often copied details into descriptions that weren't in the drawing.
`gemma4:e2b` said "yes" to almost everything and isn't suitable for checks.

## Volumes

| Path | What to mount |
|---|---|
| `/drawings/<name>` | One or more drawings folders, each under its own name, **read-only** (`:ro`). Searched recursively. |
| `/cache` | The app's own folder: database, thumbnails, previews, character references, settings. Must be writable. An SSD helps but isn't required. |

## Port

| Container port | |
|---|---|
| `8000` | Web UI |

## Environment variables

Everything is optional. Values marked ⚙ can also be changed on the **Settings page**; a value saved there wins.

| Variable | Default | What it does |
|---|---|---|
| `OLLAMA_URL` ⚙ | `http://host.docker.internal:11434` | Address of your Ollama server |
| `VISION_MODEL` ⚙ | `qwen3.5:4b` | Model that describes drawings (and checks characters, unless set separately) |
| `EMBED_MODEL` ⚙ | `qwen3-embedding:0.6b` | Text embedding model for meaning search. Empty = keyword search only |
| `EMBED_ON_CPU` ⚙ | `true` | Run text embeddings on the CPU, so they don't take VRAM |
| `IMAGE_EMBED_MODEL` ⚙ | `embeddinggemma-2:440m-q8_0-text-vision` | Picture likeness for character finding. Empty = off |
| `AI_PARALLEL` ⚙ | `1` | AI requests at the same time. 1 for 4 GB GPUs, 4–8 for 10 GB+. Set `OLLAMA_NUM_PARALLEL` on the Ollama computer at least as high |
| `LLM_IMAGE_SIZE` ⚙ | `640` | Size of the previews the AI sees |
| `RESCAN_MINUTES` ⚙ | `30` | How often to look for new or changed files (0 = only on request) |
| `INDEX_WORKERS` ⚙ | `0` | Files read at the same time. `0` = automatic (CPU cores − 1, at most 4); each needs up to ~1 GB RAM for big files |
| `HOST_PATH_MAP_<NAME>` | *(empty)* | How paths are shown, one variable per folder, e.g. `HOST_PATH_MAP_ART=/drawings/art=C:\Art`. Or all in one `HOST_PATH_MAP`, separated by `;` |
| `INDEX_PSD_LAYERS` | `true` | Default for *Index layers* (PSD, SAI, SAI 2, Clip Studio, GIMP) |
| `AI_FEATURES` | `true` | `false` = use ArtFindR without AI: nothing is sent to Ollama (switch in Settings → Ollama and AI) |
| `AUTO_CAPTION` | `false` | Default for *Describe new drawings automatically* |
| `BIG_FILE_MB` | `400` | Files at least this big are read alone, with all the memory |
| `OLLAMA_NUM_CTX` | `4096` | Context size for the AI models |
| `OLLAMA_TIMEOUT` | `300` | Seconds to wait for one Ollama answer |
| `OLLAMA_KEEP_ALIVE` | `10m` | How long Ollama keeps a model loaded |
| `SCAN_ON_START` | `true` | Scan the folders when the app starts |
| `EXCLUDE_DIRS` | `.git,@eaDir,$RECYCLE.BIN,.Trash,node_modules` | Folder names to skip |
| `LOG_REQUESTS` | *(empty)* | `all` = log every web request (normally only actions, searches, errors and slow requests) |
| `PROGRESS_MINUTES` | `5` | How often long-running work logs a progress line |

## TrueNAS SCALE

*Apps → Discover Apps → Custom App*:
- **Image:** `skaizek/artfindr`, tag of your choice.
- **Port:** `8000` → e.g. `8765`.
- **Storage:**
  - `/cache` as an ixVolume or a Host Path (writable);
  - each drawings dataset as a Host Path under `/drawings/<name>`, with **Read Only** ticked.
- **Environment Variables:** `OLLAMA_URL` (or set it later on the Settings page), plus one `HOST_PATH_MAP_<NAME>`
  per drawings folder.

The logs (*Apps → ArtFindR → Logs*) show in plain lines what the app is doing: files read, drawings described,
character checks with their probability, and progress.

## Supported files

PSD, PSB, SAI, SAI 2, Clip Studio (.clip, .lip), GIMP (.xcf), Krita (.kra), OpenRaster (.ora), Procreate, PNG, JPG,
WEBP, BMP, GIF, TIFF.

## Privacy and safety

- Drawings are mounted read-only and never written to.
- The app only writes to `/cache`.
- All AI runs on your own Ollama; nothing leaves your network.

---
ArtFindR is MIT-licensed. It builds on libsai, openpsd and clip_to_psd (all MIT), credited in
[THIRD_PARTY.md](https://github.com/Skaizek/ArtFindR/blob/main/THIRD_PARTY.md).
