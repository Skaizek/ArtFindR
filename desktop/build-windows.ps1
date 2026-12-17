# Builds and installs the ArtFindR desktop app on this PC. Needs only Windows 10/11 and internet:
# no Docker, no Node.js, no Python, no git. Nothing is installed system-wide.
#
#   Double-click desktop\BUILD-AND-INSTALL.cmd   (or: powershell -ExecutionPolicy Bypass -File desktop\build-windows.ps1)
#
# What it does (downloads are kept in desktop\.build so a second run is quick; delete that folder to free ~1 GB):
#   1. Python 3.12 for Windows (python.org's embeddable package) + ArtFindR's packages     -> desktop\runtime\python
#   2. a portable GCC (WinLibs MinGW-w64), used here only to compile the PSD/SAI/SAI 2/GIMP readers
#                                                                                           -> desktop\runtime\tools
#   3. Electron (the window), as released by the Electron project, with ArtFindR put inside it
#   4. installs it to %LOCALAPPDATA%\Programs\ArtFindR with Start menu and desktop shortcuts
#
# Options:
#   -SkipReaders   don't build the PSD/SAI/GIMP readers (SAI 1/2 and GIMP files then can't be read; PSDs use psd-tools)
#   -Installer     make files to give to other people, in desktop\dist (nothing is installed on this PC):
#                    ArtFindR-Setup-<version>.exe   a normal installer (also listed in Windows' Installed apps)
#                    ArtFindR-<version>-portable.zip   unzip anywhere and start ArtFindR.exe
#   -NoInstall     build into desktop\.build\ArtFindR only (start ArtFindR.exe there yourself)
#   -Uninstall     remove the installed app and its shortcuts (your cache with descriptions and tags is kept)
param([switch]$SkipReaders, [switch]$NoInstall, [switch]$Installer, [switch]$Uninstall)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"          # makes Invoke-WebRequest many times faster
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Desktop = $PSScriptRoot
$Root = Split-Path $Desktop -Parent
$Work = Join-Path $Desktop ".build"
$Dl = Join-Path $Work "downloads"
$Src = Join-Path $Work "src"
$Runtime = Join-Path $Desktop "runtime"
$Py = Join-Path $Runtime "python"
$Tools = Join-Path $Runtime "tools"
$InstallDir = Join-Path $env:LOCALAPPDATA "Programs\ArtFindR"
$StartMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\ArtFindR.lnk"
$DesktopLink = Join-Path ([Environment]::GetFolderPath("Desktop")) "ArtFindR.lnk"

# same pinned versions as the Docker image (../Dockerfile)
$PY_VERSION = "3.12.10"
$LIBSAI_COMMIT = "f07ee8878e184eeeded79a5a2ef808bc51a3a7f7"
$OPENPSD_COMMIT = "2151a8b92fe6a7cd98cea4f9ec50a7e5df4fb921"
$CLIP_COMMIT = "e8db68c768f52ec91ba7530820f52537261cbad0"
$ZLIB_VERSION = "1.3.1"

function Step($text) { Write-Host ""; Write-Host "== $text" -ForegroundColor Cyan }
function Warn($text) { Write-Host "   ! $text" -ForegroundColor Yellow; $script:Warnings += $text }
$Warnings = @()

function Get-File([string]$Url, [string]$Name) {
    New-Item -ItemType Directory -Force $Dl | Out-Null
    $out = Join-Path $Dl $Name
    if (-not (Test-Path $out)) {
        Write-Host "   downloading $Name"
        Invoke-WebRequest -Uri $Url -OutFile "$out.part" -UseBasicParsing -Headers @{ "User-Agent" = "ArtFindR-build" }
        Move-Item "$out.part" $out -Force
    }
    return $out
}
function Expand-To([string]$Zip, [string]$Dest) {
    New-Item -ItemType Directory -Force $Dest | Out-Null
    tar.exe -xf $Zip -C $Dest                       # Windows' own tar: much faster than Expand-Archive
    if ($LASTEXITCODE -ne 0) { throw "Could not unpack $Zip" }
}
function Run {
    # Run <program> <arguments...>: stops the build if the program fails. No param() block on purpose, so
    # arguments like -O2 or -o are passed through as they are.
    $exe = $args[0]
    $rest = @($args | Select-Object -Skip 1)
    & $exe @rest
    if ($LASTEXITCODE -ne 0) { throw "$([IO.Path]::GetFileName($exe)) failed (exit code $LASTEXITCODE)" }
}
function GitHub-Latest([string]$Repo) {
    Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/latest" -Headers @{ "User-Agent" = "ArtFindR-build" }
}
function GitHub-Source([string]$Repo, [string]$Ref, [string]$Name) {
    # the source of a project at a fixed commit/tag, unpacked to $Src\<Name>
    $dest = Join-Path $Src $Name
    if (-not (Test-Path $dest)) {
        $zip = Get-File "https://github.com/$Repo/archive/$Ref.zip" "$Name.zip"
        $tmp = Join-Path $Src "_unpack"
        if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
        Expand-To $zip $tmp
        Move-Item (Get-ChildItem $tmp -Directory | Select-Object -First 1).FullName $dest
        Remove-Item $tmp -Recurse -Force
    }
    return $dest
}

# ------------------------------------------------------------------------------------------------ uninstall
if ($Uninstall) {
    Get-Process ArtFindR -ErrorAction SilentlyContinue | Stop-Process -Force
    foreach ($p in @($InstallDir, $StartMenu, $DesktopLink)) { if (Test-Path $p) { Remove-Item $p -Recurse -Force } }
    Write-Host "ArtFindR removed. Your cache (index, descriptions, tags) is still in $env:LOCALAPPDATA\ArtFindR." -ForegroundColor Green
    exit 0
}

if (-not (Get-Command tar.exe -ErrorAction SilentlyContinue)) { throw "tar.exe is missing: this needs Windows 10 (1803) or newer." }
New-Item -ItemType Directory -Force $Work, $Src, $Runtime | Out-Null

# ------------------------------------------------------------------------------------------------ 1. Python
Step "1/4  Python $PY_VERSION and ArtFindR's packages"
if (-not (Test-Path "$Py\python.exe")) {
    $zip = Get-File "https://www.python.org/ftp/python/$PY_VERSION/python-$PY_VERSION-embed-amd64.zip" "python-$PY_VERSION-embed-amd64.zip"
    Expand-To $zip $Py
    $tag = ($PY_VERSION -split "\.")[0..1] -join ""
    # let the embedded Python use Lib\site-packages (where pip puts the packages)
    Set-Content -Path "$Py\python$tag._pth" -Value "python$tag.zip`r`n.`r`nLib\site-packages`r`nimport site" -Encoding Ascii
    $getpip = Get-File "https://bootstrap.pypa.io/get-pip.py" "get-pip.py"
    Run "$Py\python.exe" $getpip --no-warn-script-location
}
Run "$Py\python.exe" -m pip install --disable-pip-version-check --no-warn-script-location --only-binary ":all:" `
    -r "$Desktop\requirements-desktop.txt"
Run "$Py\python.exe" -c "import fastapi, uvicorn, numpy, cv2, PIL, psd_tools, sqlite3; c = sqlite3.connect(':memory:'); c.execute('create virtual table t using fts5(x)'); print('   Python packages OK')"

# ------------------------------------------------------------------------------------------------ 2. readers
Step "2/4  PSD / SAI / SAI 2 / GIMP readers"
if ($SkipReaders) {
    Warn "Readers skipped (-SkipReaders): SAI and GIMP files can't be read, big PSDs use the slower psd-tools."
} else {
    $Gcc = Join-Path $Work "mingw64"
    if (-not (Test-Path "$Gcc\bin\gcc.exe")) {
        $rel = GitHub-Latest "brechtsanders/winlibs_mingw"
        $asset = $rel.assets | Where-Object { $_.name -match '^winlibs-x86_64-posix-seh-gcc-.*-mingw-w64ucrt-.*\.zip$' -and $_.name -notmatch 'llvm' } | Select-Object -First 1
        if (-not $asset) { throw "Couldn't find the WinLibs GCC download (github.com/brechtsanders/winlibs_mingw)." }
        $zip = Get-File $asset.browser_download_url $asset.name
        Write-Host "   unpacking GCC (a minute or two)"
        Expand-To $zip $Work                           # makes $Work\mingw64
    }
    $env:PATH = "$Gcc\bin;$env:PATH"
    $Gpp = "$Gcc\bin\g++.exe"; $Cc = "$Gcc\bin\gcc.exe"; $Ar = "$Gcc\bin\ar.exe"
    $Cmake = Get-Command cmake.exe -ErrorAction SilentlyContinue | Where-Object { $_.Source -like "$Gcc*" } | Select-Object -First 1

    # UTF-8 file names (folders like "Rysunki\Lodz"): every reader gets win\utf8.h and the main() in win\utf8.c
    $Obj = Join-Path $Work "obj"; New-Item -ItemType Directory -Force $Obj | Out-Null
    Run $Cc -O2 -c "$Desktop\win\utf8.c" -o "$Obj\utf8.o"
    $WF = @("-include", "$Desktop\win\utf8.h", "-D__USE_MINGW_ANSI_STDIO=1")
    $WL = @("$Obj\utf8.o", "-static", "-static-libgcc", "-static-libstdc++")

    # zlib (for PSD and GIMP files), compiled here
    $Z = GitHub-Source "madler/zlib" "refs/tags/v$ZLIB_VERSION" "zlib-$ZLIB_VERSION"
    if (-not (Test-Path "$Z\libz.a")) {
        $objs = @()
        foreach ($f in "adler32 compress crc32 deflate gzclose gzlib gzread gzwrite infback inffast inflate inftrees trees uncompr zutil".Split(" ")) {
            Run $Cc -O2 -c "$Z\$f.c" -o "$Z\$f.o"; $objs += "$Z\$f.o"
        }
        Run $Ar rcs "$Z\libz.a" @objs
    }

    $Sai = GitHub-Source "Wunkolo/libsai" $LIBSAI_COMMIT "libsai"
    New-Item -ItemType Directory -Force "$Tools\sai", "$Tools\psd", "$Tools\xcf", "$Tools\clip" | Out-Null
    Copy-Item "$Sai\LICENSE" "$Tools\sai\LICENSE-libsai" -Force

    try {
        Write-Host "   SAI 1 reader"
        $libsrc = (Get-ChildItem "$Sai\source\*.cpp").FullName
        Run $Gpp -std=c++20 -O2 @WF "-I$Sai\include" "-I$Sai\samples" "$Root\sai\sai_layers.cpp" @libsrc @WL -o "$Tools\sai\sai-layers.exe"
        Write-Host "   SAI 2 reader"
        Run $Gpp -std=c++20 -O2 -DNDEBUG @WF "-I$Sai\include" "-I$Sai\samples" "$Root\sai\sai2_layers.cpp" "$Sai\source\sai2.cpp" @WL -o "$Tools\sai\sai2-layers.exe"
    } catch { Warn "SAI readers could not be built: $($_.Exception.Message)" }

    # libsai's own thumbnail tools: only a fallback for damaged SAI files, built with CMake if GCC came with it.
    # Built as they are (without win\utf8.h, which CMake's compiler check can't take): fine for most file names.
    if ($Cmake) {
        try {
            Write-Host "   SAI thumbnail tools"
            $b = Join-Path $Sai "build"
            if (Test-Path $b) { Remove-Item $b -Recurse -Force }      # a failed earlier attempt
            $gen = if (Test-Path "$Gcc\bin\ninja.exe") { "Ninja" } else { "MinGW Makefiles" }
            Run $Cmake.Source -S $Sai -B $b -G $gen -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=gcc -DCMAKE_CXX_COMPILER=g++ `
                "-DCMAKE_EXE_LINKER_FLAGS=-static -static-libgcc -static-libstdc++"
            Run $Cmake.Source --build $b --target Thumbnail-Sai1 Thumbnail-Sai2
            Copy-Item "$b\Thumbnail-Sai1.exe", "$b\Thumbnail-Sai2.exe" "$Tools\sai\" -Force
        } catch { Warn "SAI thumbnail tools not built (only used for damaged SAI files): $($_.Exception.Message)" }
    }

    try {
        Write-Host "   PSD/PSB reader"
        $Op = Join-Path $Src "openpsd"
        if (-not (Test-Path "$Op\.artfindr-patched")) {
            if (Test-Path $Op) { Remove-Item $Op -Recurse -Force }
            $Op = GitHub-Source "warrengalyen/openpsd" $OPENPSD_COMMIT "openpsd"
            Run "$Py\python.exe" "$Desktop\win\apply_patch.py" "$Root\psd\openpsd-artfindr.patch" $Op
            Set-Content "$Op\.artfindr-patched" "ok"
        }
        $lib = Join-Path $Op "libopenpsd.a"
        if (-not (Test-Path $lib) -and $Cmake) {
            try {
                $b = Join-Path $Op "build"
                if (Test-Path $b) { Remove-Item $b -Recurse -Force }
                $gen = if (Test-Path "$Gcc\bin\ninja.exe") { "Ninja" } else { "MinGW Makefiles" }
                Run $Cmake.Source -S $Op -B $b -G $gen -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTS=OFF -DBUILD_SHARED_LIBS=OFF `
                    -DCMAKE_C_COMPILER=gcc "-DZLIB_INCLUDE_DIR=$Z" "-DZLIB_LIBRARY=$Z\libz.a"
                Run $Cmake.Source --build $b --target openpsd
                Copy-Item (Get-ChildItem $b -Recurse -Filter "libopenpsd.a" | Select-Object -First 1).FullName $lib
            } catch { Write-Host "   CMake build of openpsd failed, compiling it directly instead" }
        }
        if (-not (Test-Path $lib)) {                     # no CMake (or it failed): compile the library's sources directly
            $objs = @()
            foreach ($c in Get-ChildItem "$Op\src" -Recurse -Filter *.c) {
                $o = Join-Path $Obj ("openpsd_" + $c.BaseName + ".o")
                Run $Cc -O2 -std=gnu17 -DPSD_ENABLE_ZIP "-I$Op\include" "-I$Op\src" "-I$Z" -c $c.FullName -o $o
                $objs += $o
            }
            Run $Ar rcs $lib @objs
        }
        Run $Cc -O2 -std=gnu17 -D_GNU_SOURCE -D_FILE_OFFSET_BITS=64 -DPSD_ENABLE_ZIP @WF "-I$Op\include" "-I$Op\src" "-I$Sai\samples" "-I$Z" `
            "$Root\psd\psd_layers.c" $lib @WL "-L$Z" -lz -lm -o "$Tools\psd\psd-layers.exe"
        Copy-Item "$Op\LICENSE" "$Tools\psd\LICENSE-openpsd" -Force
    } catch { Warn "PSD reader could not be built (PSDs still work through psd-tools, slower for big files): $($_.Exception.Message)" }

    try {
        Write-Host "   GIMP reader"
        Run $Cc -O2 -std=gnu17 -D_GNU_SOURCE -D_FILE_OFFSET_BITS=64 @WF "-I$Sai\samples" "-I$Z" "$Root\xcf\xcf_layers.c" @WL "-L$Z" -lz -lm -o "$Tools\xcf\xcf-layers.exe"
    } catch { Warn "GIMP reader could not be built: $($_.Exception.Message)" }

    try {
        $Clip = GitHub-Source "dobrokot/clip_to_psd" $CLIP_COMMIT "clip_to_psd"
        Copy-Item "$Clip\clip_to_psd.py" "$Tools\clip\" -Force
        Copy-Item "$Clip\LICENSE" "$Tools\clip\LICENSE-clip_to_psd" -Force
    } catch { Warn "clip_to_psd not downloaded (only a fallback for Clip Studio files): $($_.Exception.Message)" }

    # quick check: each reader starts (no arguments = it prints how to use it)
    foreach ($exe in Get-ChildItem $Tools -Recurse -Filter *.exe) {
        $p = Start-Process $exe.FullName -NoNewWindow -Wait -PassThru -RedirectStandardOutput "$Obj\o.txt" -RedirectStandardError "$Obj\e.txt"
        if ($p.ExitCode -lt 0 -or $p.ExitCode -gt 255) { Warn "$($exe.Name) crashed on start (exit $($p.ExitCode))" }
        else { Write-Host "   ok  $($exe.Name)" }
    }
}

# ------------------------------------------------------------------------------------------------ 3. Electron
Step "3/4  Putting the app together"
$rel = GitHub-Latest "electron/electron"
$ever = $rel.tag_name                                # e.g. v45.7.0
$ezip = Get-File "https://github.com/electron/electron/releases/download/$ever/electron-$ever-win32-x64.zip" "electron-$ever-win32-x64.zip"
$rcedit = Get-File "https://github.com/electron/rcedit/releases/latest/download/rcedit-x64.exe" "rcedit-x64.exe"

$App = Join-Path $Work "ArtFindR"
if (Test-Path $App) { Remove-Item $App -Recurse -Force }
Expand-To $ezip $App
Rename-Item "$App\electron.exe" "ArtFindR.exe"
Remove-Item "$App\resources\default_app.asar" -ErrorAction SilentlyContinue
# the window (main.js...) -> resources\app ; the server -> resources\backend ; Python + readers -> resources\runtime
$res = Join-Path $App "resources"
New-Item -ItemType Directory -Force "$res\app\build", "$res\backend" | Out-Null
Copy-Item "$Desktop\main.js", "$Desktop\preload.js", "$Desktop\splash.html", "$Desktop\setup.html", "$Desktop\package.json" "$res\app\"
Copy-Item "$Desktop\build\icon.png" "$res\app\build\"
Copy-Item "$Root\app" "$res\backend\app" -Recurse
Get-ChildItem "$res\backend\app" -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Copy-Item "$Desktop\server.py", "$Root\LICENSE", "$Root\THIRD_PARTY.md" "$res\backend\"
Copy-Item $Runtime "$res\runtime" -Recurse
Get-ChildItem "$res\runtime" -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
# compile the Python files once now, so the app doesn't do it on every start
Write-Host "   precompiling Python files"
& "$res\runtime\python\python.exe" -m compileall -q -j 0 --invalidation-mode unchecked-hash "$res\runtime\python\Lib\site-packages" "$res\backend" | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host "   (a few files couldn't be precompiled; they are compiled when used)" }
$version = (Get-Content "$Desktop\package.json" -Raw | ConvertFrom-Json).version
Run $rcedit "$App\ArtFindR.exe" --set-icon "$Desktop\build\icon.ico" --set-file-version $version --set-product-version $version `
    --set-version-string ProductName ArtFindR --set-version-string FileDescription ArtFindR --set-version-string CompanyName ArtFindR `
    --set-version-string OriginalFilename ArtFindR.exe --set-version-string InternalName ArtFindR
Write-Host "   Electron $ever - app $version"

# ------------------------------------------------------------------------------------------------ 4. install
if ($Installer) {
    Step "4/4  Making the installer and the portable zip"
    $Dist = Join-Path $Desktop "dist"
    New-Item -ItemType Directory -Force $Dist | Out-Null
    $setup = Join-Path $Dist "ArtFindR-Setup-$version.exe"
    $portable = Join-Path $Dist "ArtFindR-$version-portable.zip"
    foreach ($f in @($setup, $portable)) { if (Test-Path $f) { Remove-Item $f -Force } }

    # NSIS makes the installer (nsis.sourceforge.io); a portable copy, like the other tools
    $NSIS_VERSION = "3.10"
    $nsisDir = Join-Path $Work "nsis-$NSIS_VERSION"
    if (-not (Test-Path "$nsisDir\makensis.exe")) {
        $nz = Join-Path $Dl "nsis-$NSIS_VERSION.zip"
        if (-not (Test-Path $nz)) {
            Write-Host "   downloading NSIS $NSIS_VERSION"
            # SourceForge sends download tools straight to a mirror; curl.exe ships with Windows 10/11
            curl.exe -fsSL -o "$nz.part" "https://downloads.sourceforge.net/project/nsis/NSIS%203/$NSIS_VERSION/nsis-$NSIS_VERSION.zip"
            $head = if (Test-Path "$nz.part") { [IO.File]::ReadAllBytes("$nz.part")[0..1] } else { @() }
            if ($LASTEXITCODE -ne 0 -or $head.Count -lt 2 -or $head[0] -ne 0x50 -or $head[1] -ne 0x4B) {
                Remove-Item "$nz.part" -ErrorAction SilentlyContinue
                throw "Could not download NSIS. Download nsis-$NSIS_VERSION.zip from nsis.sourceforge.io yourself, put it in $Dl and run this again."
            }
            Move-Item "$nz.part" $nz -Force
        }
        Expand-To $nz $Work                          # makes $Work\nsis-3.10
    }
    Write-Host "   compressing (a few minutes: the app with Python is ~600 MB before compression)"
    Run "$nsisDir\makensis.exe" /V2 "/DVERSION=$version" "/DAPPDIR=$App" "/DOUTFILE=$setup" "/DICON=$Desktop\build\icon.ico" "$Desktop\win\installer.nsi"

    Write-Host "   portable zip"
    tar.exe -a -cf $portable -C $Work "ArtFindR"
    if ($LASTEXITCODE -ne 0) { Warn "The portable zip could not be made" }

    Write-Host ""
    foreach ($f in @($setup, $portable)) {
        if (Test-Path $f) { Write-Host ("   {0}  ({1:N0} MB)" -f $f, ((Get-Item $f).Length / 1MB)) -ForegroundColor Green }
    }
    Write-Host "Give either file to someone. They need Windows 10/11 (64-bit), and Ollama for the AI features."
    Write-Host "The installer isn't signed: Windows may say 'Windows protected your PC' -> More info -> Run anyway."
} elseif ($NoInstall) {
    Step "Done (not installed)"
    Write-Host "Start it with: $App\ArtFindR.exe" -ForegroundColor Green
} else {
    Step "4/4  Installing to $InstallDir"
    Get-Process ArtFindR -ErrorAction SilentlyContinue | Stop-Process -Force
    Start-Sleep -Milliseconds 500
    if (Test-Path $InstallDir) { Remove-Item $InstallDir -Recurse -Force }
    New-Item -ItemType Directory -Force (Split-Path $InstallDir -Parent) | Out-Null
    Copy-Item $App $InstallDir -Recurse
    $sh = New-Object -ComObject WScript.Shell
    foreach ($lnk in @($StartMenu, $DesktopLink)) {
        $s = $sh.CreateShortcut($lnk)
        $s.TargetPath = "$InstallDir\ArtFindR.exe"
        $s.WorkingDirectory = $InstallDir
        $s.IconLocation = "$InstallDir\ArtFindR.exe,0"
        $s.Description = "Search your drawings"
        $s.Save()
    }
    Write-Host "ArtFindR is installed: Start menu and desktop shortcut 'ArtFindR'." -ForegroundColor Green
    Write-Host "To update later, run this again. To remove: build-windows.ps1 -Uninstall"
}
if ($Warnings.Count) {
    Write-Host ""
    Write-Host "Finished with warnings:" -ForegroundColor Yellow
    $Warnings | ForEach-Object { Write-Host "  - $_" -ForegroundColor Yellow }
}
