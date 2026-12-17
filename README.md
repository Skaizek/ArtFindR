# ArtFindR

**A private "Google Images" for your own art folder.** Type *"Mira flying at night"* or paste a screenshot, and
ArtFindR shows which file the drawing lives in, down to the **layer** of a .psd, .sai, .sai2, .clip or .xcf. It also
learns your **original characters** and finds them across your whole library.

Runs on your own hardware with [Ollama](https://ollama.com). Nothing leaves your network, and your drawings are
mounted **read-only**: the app never changes them.

![Drawings](docs/screenshots/1-drawings.png)

> Personal project, shared as-is under the [MIT license](LICENSE). Issues and pull requests are welcome; no
> guarantees. Builds on libsai, openpsd and clip_to_psd: see [THIRD_PARTY.md](THIRD_PARTY.md).
> The pictures in the screenshots are generated demo art.

## Features

- **Search by words:** keywords and meaning search over AI descriptions, your tags and file and folder names.
- **Search by picture:** paste, drop or upload a screenshot, a crop or a phone photo of a sketch. It finds the
  source file, even when the picture only exists on a hidden layer, and labels results *exact*, *likely* or *similar*.
- **Layered files read layer by layer, with little memory:** PSD/PSB, PaintTool SAI and SAI 2, Clip Studio, GIMP.
- **Your characters:** a few reference pictures per character are enough. The AI checks drawings against them and
  gives a real probability; confident finds are tagged, uncertain ones wait in **"Maybe …?"** for your ✓/✕.
- **Your own paths in results** (`D:\Art\OCs\Mira\flying.psd`, `\\nas\Art\…`), one click to copy, plus every exported
  copy of the same drawing.
- **Built for big libraries:** tested with 120,000+ drawings and layers, on HDDs too.

| Search by words, with "Maybe" suggestions | Search by picture: a photo of an old sketch… |
|---|---|
| ![Text search](docs/screenshots/2-search-words.png) | ![Picture search](docs/screenshots/3-search-picture.png) |

| …found on a hidden layer of a PSD | Your characters |
|---|---|
| ![Found in a layer](docs/screenshots/4-found-in-layer.png) | ![Characters](docs/screenshots/5-characters.png) |

## Install

You need **Docker** and **Ollama** (on the same or another computer with a GPU; set `OLLAMA_HOST=0.0.0.0` there).
Pull the models on the Ollama computer:
```bash
ollama pull qwen3.5:4b                               # describes your drawings and checks characters
ollama pull qwen3-embedding:0.6b                     # meaning search
ollama pull embeddinggemma-2:440m-q8_0-text-vision   # picture likeness for finding characters
```

**Option A: the ready-made image** from Docker Hub, [`skaizek/artfindr`](https://hub.docker.com/r/skaizek/artfindr):
```bash
docker run -d --name artfindr -p 8765:8000 \
  -v /path/to/your/art:/drawings/art:ro \
  -v /path/to/artfindr-cache:/cache \
  -e OLLAMA_URL=http://192.168.1.50:11434 \
  -e HOST_PATH_MAP_ART='/drawings/art=D:\Art' \
  skaizek/artfindr:latest
```

**Option B: build it yourself:**
```bash
git clone https://github.com/Skaizek/ArtFindR.git && cd ArtFindR
cp .env.example .env          # set DRAWINGS_DIR and OLLAMA_URL
docker compose up -d --build
```

Then open the web page (port 8765 for A, 8000 for B). Indexing starts by itself; AI descriptions start when you press
**Describe all now** or turn on automatic describing in Settings. **TrueNAS SCALE:** use the image in a Custom App,
see the [guide](docs/GUIDE.md#truenas-scale).

**Option C: Windows desktop app** (no Docker): build the installer once with `desktop\build.ps1` (or the GitHub
Actions workflow), install it, open ArtFindR and add your folders under **Settings → Library → Add folders**. Ollama
is installed separately, as above. See [desktop/README.md](desktop/README.md), also for moving your Docker cache over.

## Characters

Add a character on **My characters** with 2–3 clear reference pictures, then run **Build everything → Best matches**
(Index page) or **Find more** on the character. New and changed drawings are checked automatically.

Each check shows the AI three references and the drawing, reads a real probability from the model, and sorts the
result: **found** from 90 % (adjustable), **unsure** from 50 % (shown in "Maybe …?" with its percentage), otherwise
no. Your ✓/✕ answers are always final. `tools/check_benchmark.py` measures how well it works on your own characters.

`qwen3.5:4b` does both describing and checks, and fits a 4 GB GPU (e.g. GTX 970). On a 10 GB+ GPU (e.g. RTX 3080)
set *AI requests at the same time* to 4–8. Smaller models such as `qwen3.5:2b` are faster but describe much worse
and make many more wrong character matches.

## Settings

Most settings live on the **Settings** page, grouped and foldable: Ollama address, the models, AI requests at the
same time, picture sizes, rescan interval, character thresholds. Values set there win over environment variables.

![Settings](docs/screenshots/6-settings.png)

The main environment variables (all optional; see the [guide](docs/GUIDE.md) for the full list):

| Variable | Default | |
|---|---|---|
| `OLLAMA_URL` | `http://host.docker.internal:11434` | Your Ollama server (also in Settings) |
| `HOST_PATH_MAP_<NAME>` | | How paths are shown, e.g. `/drawings/art=D:\Art`, one per folder |
| `VISION_MODEL`, `EMBED_MODEL`, `IMAGE_EMBED_MODEL` | see above | Models (also in Settings) |
| `AI_PARALLEL` | `1` | AI requests at the same time (also in Settings) |
| `AI_FEATURES` | `true` | `false` = no AI at all, no Ollama needed (also in Settings) |

**No AI?** Turn off **Use local AI features** (Settings → Ollama and AI, or the desktop app's first-start screen). Nothing is sent to Ollama; picture search, file-name and tag search, previews and your own characters keep working, and anything the AI already made is kept for when you turn it back on.

## Supported files

PSD, PSB, SAI, SAI 2, Clip Studio (.clip, .lip), GIMP (.xcf), Krita (.kra), OpenRaster (.ora), Procreate, PNG, JPG,
WEBP, BMP, GIF, TIFF.

## More

The **[full guide](docs/GUIDE.md)** covers TrueNAS setup, several drawing folders, big libraries, how picture search
and character finding work, every setting, the logs and troubleshooting.
