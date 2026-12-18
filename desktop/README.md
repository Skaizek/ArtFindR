# ArtFindR for Windows (desktop app)

The same ArtFindR as the Docker image, as a normal Windows program: no Docker, no `.env`, no mounts. You install it,
open it, and choose your drawings folders in **Settings → Library → Add folders**.

```
 ArtFindR.exe (Electron window)
      │ starts, and stops when you close the window
      ▼
 Python server (ships with the app) ── http://127.0.0.1:47800, this computer only
      │ reads your drawings folders (never writes to them)
      ▼
 %LOCALAPPDATA%\ArtFindR\cache      index, thumbnails, descriptions, characters
 %LOCALAPPDATA%\ArtFindR\logs       artfindr.log (File → Open log)
```

Ollama runs separately, as before: install it from ollama.com and pull the models (see the main README). The app
uses `http://127.0.0.1:11434` unless you change it in Settings, so Ollama can also stay on another PC.

## Using it

**First start** opens a setup screen before anything is read: choose your drawings folders, check the
connection to Ollama (it lists missing models with the `ollama pull` command), choose whether new drawings are
described automatically and whether layers are indexed, and where the app keeps its data. Everything can be changed
later in Settings.

- **Settings → Library → Add folders** opens Windows' folder picker. Pick several folders at once (Ctrl+click),
  a whole drive, or a network share (`\\truenas\Art`). Each folder is scanned right away.
- A folder inside one that is already in the library is skipped; adding a parent folder replaces the folders inside it.
- **Removing** a folder (bin icon) takes its drawings out of the index, with their descriptions and tags. Nothing in
  the folder is touched.
- **Unplugged drive or sleeping NAS**: its drawings stay searchable and a banner says it's not reachable. Nothing
  is removed until you remove the folder yourself.
- Every path in a drawing's details has two extra buttons: **open in its program** (Photoshop, SAI, Clip Studio…)
  and **show in Explorer**.
- **File → Change cache folder…** puts the cache on another drive (it can grow to several GB on a big library).
- Indexing runs at *below normal* priority, so drawing in Photoshop or SAI stays smooth while it works.
- Closing the window stops ArtFindR. Indexing and AI describing continue where they stopped next time.

### Moving from the Docker / TrueNAS app

Your descriptions, tags, characters and ✓/✕ answers can come along:

1. Copy everything in the Docker app's cache folder (e.g. `./cache` next to `docker-compose.yml`) to a new folder,
   e.g. `D:\ArtFindR-cache`.
2. Start the desktop app, **File → Change cache folder…**, choose that folder.
3. **Settings → Library → Add folders**: add the same drawings folders.

The first scan recognises every drawing in its new place (same content, new path) and keeps everything you made.
Don't add folders before choosing the cache: an empty cache has nothing to keep.

## Building it on your PC with nothing installed (easiest)

Double-click **`desktop\BUILD-AND-INSTALL.cmd`**. It needs only Windows 10/11 and internet: no Docker, Node.js,
Python or git. It downloads portable copies of what it needs into `desktop\.build` (about 1 GB; delete the folder
afterwards if you like), builds everything, and installs ArtFindR to `%LOCALAPPDATA%\Programs\ArtFindR` with Start
menu and desktop shortcuts. The first run takes 10–20 minutes; running it again updates the app.

1. Python 3.12 for Windows (python.org's embeddable package) and the app's packages (pip, Windows wheels).
2. A portable GCC ([WinLibs](https://winlibs.com)) compiles the PSD/SAI/SAI 2/GIMP readers from the same pinned
   sources as the Docker image (the openpsd patch is applied by `win\apply_patch.py`, so git isn't needed).
   If a reader can't be built, the script says so at the end and the app uses its fallbacks for those files.
3. Electron's own Windows release becomes `ArtFindR.exe` (icon set with rcedit), with the app inside it.

Options: `-NoInstall` (build only, into `desktop\.build\app`), `-SkipReaders`, `-Uninstall` (keeps your cache).
To pass them: `powershell -ExecutionPolicy Bypass -File desktop\build-windows.ps1 -Uninstall`.
The installed app isn't listed under Windows' *Installed apps*; remove it with `-Uninstall`.

### An installer to give to other people

Double-click **`desktop\MAKE-INSTALLER.cmd`** (same build, nothing installed on your PC). In `desktop\dist` you get:

- **`ArtFindR-Setup-0.7.2a.exe`**: a normal installer (NSIS, downloaded by the script). Installs for that user without
  admin rights, adds Start menu and desktop shortcuts, and appears in Windows' *Installed apps* with an uninstaller.
  Uninstalling keeps their cache (descriptions, tags, characters).
- **`ArtFindR-0.7.2a-portable.zip`**: unzip anywhere (also a USB stick) and start `ArtFindR.exe`.

Either one is roughly 250–350 MB. The person needs Windows 10/11 64-bit, and Ollama with the models for the AI
features (picture and file-name search work without it). The files aren't code-signed, so Windows may show
*Windows protected your PC*: **More info → Run anyway**. Signing needs a code-signing certificate.
Bump `"version"` in `desktop\package.json` before making a new release.

## Building a setup .exe with Docker + Node.js (alternative)

You need **Docker Desktop** (running) and **Node.js 20+**. From the project folder:

```powershell
powershell -ExecutionPolicy Bypass -File desktop\build.ps1
```

Result: `desktop\dist\ArtFindR-Setup-0.7.2a.exe`. It installs for the current user (no admin rights), with Start menu and
desktop shortcuts. The first build takes ~10–15 minutes (downloads and compiles); `-SkipRuntime` reuses the runtime
when only the app's own files changed.

What the two steps do:

1. **`desktop/runtime.Dockerfile`** (in Docker, on Linux) makes `desktop\runtime\`:
   - `python\`: Windows Python 3.12 (python.org's embeddable package) with the app's packages as Windows wheels
     (`requirements-desktop.txt`, resolved for Windows by `uv`).
   - `tools\`: the PSD/PSB, SAI, SAI 2 and GIMP readers cross-compiled for Windows with MinGW-w64, at the same
     pinned versions as the Docker image, plus clip_to_psd. `win\utf8.h` / `utf8.c` make them open files in
     folders with non-English names (e.g. `D:\Rysunki\Łódź`), which plain Windows C programs can't.
2. **electron-builder** packs the window (`main.js`, `preload.js`, `splash.html`), `server.py`, the `app\` folder and
   the runtime into an NSIS installer.

Without Docker or Node on your PC: push the project to GitHub and run **Actions → Desktop app (Windows) → Run
workflow** (`.github/workflows/desktop.yml`). It builds the same installer and attaches it to the run.

### Working on the app

After building the runtime once (`build.ps1 -NoInstaller`), start it from the project folder without installing:

```powershell
cd desktop
npm install
npm start
```

It uses `..\app` directly, so changes to the Python code or the page need only a restart (**File → Restart server**,
or Ctrl+R for page-only changes). Without `desktop\runtime` it falls back to the `python` on your PATH (set
`ARTFINDR_PYTHON` to choose one); the PSD/SAI/GIMP readers are then missing, so those files use the slower fallbacks.

## What changed in the app for this

The Python app runs unchanged in Docker. With `ARTFINDR_DESKTOP=1` (set by the desktop app):

- the drawings folders come from **Settings → Library** (`app/library.py`) instead of `/drawings`; API
  `GET /api/library`, `POST /api/library/add`, `POST /api/library/remove`;
- paths are real Windows paths, stored with `/` and shown with `\`, so `HOST_PATH_MAP` isn't needed;
- reader programs are found as `.exe` and run without console windows;
- a folder that isn't reachable keeps its drawings instead of removing them from the index.
