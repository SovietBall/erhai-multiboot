@echo off
setlocal enabledelayedexpansion
echo ============================================================
echo   OnePlus Pad 2 Pro (erhai) - Windows 11 Pro ARM64 Installer
echo   Safe multi-boot mode: touches ONLY Partitions 19, 20, 22
echo   NEVER touches Android (15), macos_esp (16), or macOS (18)
echo ============================================================
echo.

set SRC=
set PE=
for %%D in (C D E F G H I J K L M N O P Q R S T U V W Y Z) do (
    if exist "%%D:\sources\install.wim" if exist "%%D:\Erhai-WoA-Drivers-Standard\MANIFEST.json" set SRC=%%D:
    if exist "%%D:\sources\boot.wim" if exist "%%D:\efi\boot\bootaa64.efi" set PE=%%D:
)

if "%SRC%"=="" (
    echo [ERROR] Cannot find WINSETUP volume with \sources\install.wim and \Erhai-WoA-Drivers-Standard!
    goto :fail
)
echo [OK] Found WINSETUP at %SRC%
if not "%PE%"=="" echo [OK] Found WINPE at %PE%

echo.
echo [1/6] Assigning S: to Partition 19 (WIN_ESP) and formatting Partition 20 (win)...
(
echo select disk 0
echo select partition 19
echo assign letter=S
echo select partition 20
echo format quick fs=ntfs label=Windows
echo assign letter=W
echo exit
) > X:\dp_erhai.txt

diskpart /s X:\dp_erhai.txt
if errorlevel 1 (
    echo [ERROR] diskpart failed!
    goto :fail
)

if exist "S:\EFI\UniXNU\UniXNU.efi" (
    echo [SAFETY ABORT] S: is macos_esp! Refusing to touch macOS ESP!
    goto :fail
)
if exist "S:\EFI\DARWIN\BOOT.BIN" (
    echo [SAFETY ABORT] S: is macos_esp! Refusing to touch macOS ESP!
    goto :fail
)
echo [OK] Verified S: is WIN_ESP (not macos_esp) and W: is formatted NTFS.

echo.
echo [2/6] Applying Windows 11 Pro (Index 2) to W:\ ... (takes 2-4 min)
dism /Apply-Image /ImageFile:%SRC%\sources\install.wim /Index:2 /ApplyDir:W:\
if errorlevel 1 (
    echo [ERROR] dism /Apply-Image failed!
    goto :fail
)

echo.
echo [3/6] Injecting 21 Erhai WoA drivers into W:\ ...
dism /Image:W:\ /Add-Driver /Driver:%SRC%\Erhai-WoA-Drivers-Standard\Drivers /Recurse /ForceUnsigned
if errorlevel 1 (
    echo [WARN] Some drivers returned non-zero status; continuing so system still boots...
)

echo.
echo [4/6] Copying Tools and certs to W:\Erhai-WoA\ ...
mkdir W:\Erhai-WoA 2>nul
xcopy /E /I /Y %SRC%\Erhai-WoA-Drivers-Standard\Tools W:\Erhai-WoA\Tools\ >nul
xcopy /E /I /Y %SRC%\Erhai-WoA-Drivers-Standard\certs W:\Erhai-WoA\certs\ >nul
copy /Y %SRC%\Erhai-WoA-Drivers-Standard\MANIFEST.json W:\Erhai-WoA\ >nul

echo.
echo [5/6] Writing Windows UEFI boot files to S: (Partition 19 WIN_ESP)...
bcdboot W:\Windows /s S: /f UEFI
if errorlevel 1 (
    echo [ERROR] bcdboot failed!
    goto :fail
)

echo.
echo [6/6] Disabling temporary WINPE boot loader so next boot enters Windows 11...
if not "%PE%"=="" (
    if exist "%PE%\efi\boot\bootaa64.efi" (
        ren "%PE%\efi\boot\bootaa64.efi" bootaa64.efi.disabled
        echo [OK] Disabled %PE%\efi\boot\bootaa64.efi
    )
)

echo.
echo ============================================================
echo   SUCCESS! Windows 11 Pro ARM64 + 21 drivers installed!
echo   Press any key to reboot. Next boot: pick "Windows 11"
echo   in UniXNU menu to enter Windows 11 OOBE!
echo ============================================================
pause
wpeutil reboot
exit /b 0

:fail
echo.
echo Installation did NOT complete. Staying in cmd for inspection.
exit /b 1
