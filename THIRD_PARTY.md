# Third-party software

ArtFindR builds on these projects. They are **not copied into this repository**: the Dockerfile downloads them at a
fixed version while building the image (except the small patch and the readers written for ArtFindR, which are ours).

| Project | Used for | License |
|---|---|---|
| [libsai](https://github.com/Wunkolo/libsai) (Wunkolo) | Reading PaintTool SAI / SAI 2 files; our `sai/*.cpp` readers build on it | MIT |
| [openpsd](https://github.com/warrengalyen/openpsd) (Warren Galyen) | Reading PSD/PSB layers one at a time; `psd/openpsd-artfindr.patch` is our change to it | MIT |
| [clip_to_psd](https://github.com/dobrokot/clip_to_psd) (dobrokot) | Fallback Clip Studio reader; our `app/clipreader.py` follows the file structure it worked out | MIT |
| [psd-tools](https://github.com/psd-tools/psd-tools) | Fallback PSD reader | MIT |
| [FastAPI](https://github.com/fastapi/fastapi), [Uvicorn](https://github.com/encode/uvicorn) | Web server | MIT, BSD-3-Clause |
| [NumPy](https://numpy.org), [Pillow](https://python-pillow.org), [OpenCV](https://opencv.org) | Image processing, picture search | BSD-3-Clause, MIT-CMU, Apache-2.0 |

The image keeps the license files of libsai, openpsd and clip_to_psd next to the tools built from them.

## Windows desktop app

The desktop installer and portable zip (built by `desktop\build-windows.ps1` or the GitHub workflow, not stored in
this repository) also contain these programs, each with its own license files included:

| Project | Used for | License |
|---|---|---|
| [Electron](https://www.electronjs.org) (with Chromium) | The app window | MIT; Chromium's licenses in `LICENSES.chromium.html` next to `ArtFindR.exe` |
| [Python](https://www.python.org) (embeddable package) | Runs the ArtFindR server | PSF License (`resources\runtime\python\LICENSE.txt`) |
| Python packages listed in `desktop/requirements-desktop.txt` | As above | Their licenses are kept in their `*.dist-info` folders |
| [MinGW-w64](https://www.mingw-w64.org) / GCC runtime | Builds the file readers for Windows | GCC Runtime Library Exception; winpthreads: MIT |
| [NSIS](https://nsis.sourceforge.io) | The installer | zlib/libpng |

The AI models (Qwen, EmbeddingGemma…) are not part of ArtFindR; they run in your own Ollama under their own licenses.
