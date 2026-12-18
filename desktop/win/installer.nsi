; ArtFindR installer (NSIS). Built by build-windows.ps1 -Installer:
;   makensis /DVERSION=0.7.2a /DAPPDIR=<folder with ArtFindR.exe> /DOUTFILE=<setup.exe> /DICON=<icon.ico> installer.nsi
; Installs for the current user (no admin rights), like most apps from the web: %LOCALAPPDATA%\Programs\ArtFindR.
; Uninstalling keeps the user's cache (%LOCALAPPDATA%\ArtFindR: index, descriptions, tags, characters).

Unicode true
!include "MUI2.nsh"
!include "FileFunc.nsh"

!define NAME "ArtFindR"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${NAME}"

Name "${NAME}"
Caption "${NAME} ${VERSION} Setup"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\${NAME}"
InstallDirRegKey HKCU "Software\${NAME}" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 64
ManifestDPIAware true
BrandingText "${NAME} ${VERSION}"

!ifndef NUMVERSION
  !define NUMVERSION "${VERSION}"
!endif
VIProductVersion "${NUMVERSION}.0"          ; Windows wants numbers only here ("0.7.2a" -> 0.7.2.0)
VIAddVersionKey "ProductName" "${NAME}"
VIAddVersionKey "FileDescription" "${NAME} Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "${NAME}"

!define MUI_ICON "${ICON}"
!define MUI_UNICON "${ICON}"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "ArtFindR searches your own drawings (PSD, Clip Studio, SAI, Krita, PNG...) by words or by picture, on your computer.$\r$\n$\r$\nIt only reads your drawings folders, it never changes them.$\r$\n$\r$\nFor AI descriptions and finding characters it uses Ollama (ollama.com), installed separately. Picture search and file-name search work without it."
!define MUI_FINISHPAGE_RUN "$INSTDIR\ArtFindR.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Start ArtFindR"
!define MUI_FINISHPAGE_TEXT "Open ArtFindR and choose your drawings folders under Settings > Library > Add folders."

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

; the uninstaller deletes the install folder, so it must always be a folder of its own named ArtFindR
Function .onVerifyInstDir
  ${GetFileName} "$INSTDIR" $0
  StrCmp $0 "${NAME}" +2
    StrCpy $INSTDIR "$INSTDIR\${NAME}"
FunctionEnd

Section "Install"
  nsExec::Exec 'taskkill /IM ArtFindR.exe /F'
  Sleep 800
  ${GetFileName} "$INSTDIR" $0
  StrCmp $0 "${NAME}" +2
    StrCpy $INSTDIR "$INSTDIR\${NAME}"
  RMDir /r "$INSTDIR\resources"           ; files of an older version
  RMDir /r "$INSTDIR\locales"
  SetOutPath "$INSTDIR"
  File /r "${APPDIR}\*.*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateShortCut "$SMPROGRAMS\${NAME}.lnk" "$INSTDIR\ArtFindR.exe"
  CreateShortCut "$DESKTOP\${NAME}.lnk" "$INSTDIR\ArtFindR.exe"

  WriteRegStr HKCU "Software\${NAME}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${NAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "${NAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\ArtFindR.exe"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNINST_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNINST_KEY}" "EstimatedSize" "$0"
SectionEnd

Section "Uninstall"
  nsExec::Exec 'taskkill /IM ArtFindR.exe /F'
  Sleep 800
  Delete "$SMPROGRAMS\${NAME}.lnk"
  Delete "$DESKTOP\${NAME}.lnk"
  ${GetFileName} "$INSTDIR" $0
  StrCmp $0 "${NAME}" 0 +2
    RMDir /r "$INSTDIR"
  DeleteRegKey HKCU "${UNINST_KEY}"
  DeleteRegKey HKCU "Software\${NAME}"
  ; the cache in %LOCALAPPDATA%\ArtFindR (descriptions, tags, characters) is kept on purpose
SectionEnd
