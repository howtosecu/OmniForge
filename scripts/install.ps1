# OmniForge Automated 1-Line Installer for Windows
# Official repository: https://github.com/howtosecu/OmniForge

$ErrorActionPreference = "Stop"

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "     OmniForge Autonomous Web Runtime Windows Installer   " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

$Edition = if ($env:EDITION) { $env:EDITION.ToLower() } else { "phantom" }
$AllowedEditions = @("agentic", "phantom", "sovereign")
if ($AllowedEditions -notcontains $Edition) {
    Write-Warning "[!] Unknown EDITION '$Edition', defaulting to 'phantom'."
    $Edition = "phantom"
}

$InstallDir = Join-Path $env:LOCALAPPDATA "OmniForge"

Write-Host "[+] Target edition: $Edition" -ForegroundColor Yellow
Write-Host "[+] Querying latest release metadata from howtosecu/OmniForge..." -ForegroundColor Yellow

try {
    $ReleaseInfo = Invoke-RestMethod -Uri "https://api.github.com/repos/howtosecu/OmniForge/releases/latest"
    $Asset = $ReleaseInfo.assets | Where-Object { $_.name -like "*omniforge-$Edition-*windows*.zip" } | Select-Object -First 1
    if (-not $Asset) {
        $Asset = $ReleaseInfo.assets | Where-Object { $_.name -like "*windows*.zip" } | Select-Object -First 1
    }
    if (-not $Asset) {
        $Asset = $ReleaseInfo.assets | Where-Object { $_.name -like "*omniforge*.zip" } | Select-Object -First 1
    }
    if (-not $Asset) {
        Write-Warning "[-] No compiled Windows release asset found yet on GitHub Releases."
        return
    }
    $DownloadUrl = $Asset.browser_download_url
} catch {
    Write-Warning "[-] Could not retrieve release metadata. Please ensure an official release has been published."
    return
}

$TempZip = Join-Path $env:TEMP "omniforge-windows.zip"
Write-Host "[+] Downloading OmniForge package ($($Asset.name)) from $DownloadUrl..." -ForegroundColor Yellow
Invoke-WebRequest -Uri $DownloadUrl -OutFile $TempZip

Write-Host "[+] Installing to $InstallDir..." -ForegroundColor Yellow
if (Test-Path $InstallDir) {
    Remove-Item -Path $InstallDir -Recurse -Force
}
New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
Expand-Archive -Path $TempZip -DestinationPath $InstallDir -Force
Remove-Item -Path $TempZip -Force

# Flatten nested archive root directory if present (e.g. omniforge-agentic-...-windows-x86_64\)
$TopEntries = Get-ChildItem -Path $InstallDir -Force
if ($TopEntries.Count -eq 1 -and $TopEntries[0].PSIsContainer) {
    $NestedDir = $TopEntries[0].FullName
    Get-ChildItem -Path $NestedDir -Force | Move-Item -Destination $InstallDir -Force
    Remove-Item -Path $NestedDir -Recurse -Force
}

# Resolve omniforge.exe (rename chrome.exe if needed, or locate nested executable)
$OmniForgeExe = Join-Path $InstallDir "omniforge.exe"
$ChromeExe = Join-Path $InstallDir "chrome.exe"
if ((Test-Path $ChromeExe) -and (-not (Test-Path $OmniForgeExe))) {
    Rename-Item -Path $ChromeExe -NewName "omniforge.exe"
}
if (-not (Test-Path $OmniForgeExe)) {
    $FoundExe = Get-ChildItem -Path $InstallDir -Recurse -Include "omniforge.exe", "chrome.exe" -File | Select-Object -First 1
    if ($FoundExe) {
        if ($FoundExe.Name -eq "chrome.exe") {
            $TargetExe = Join-Path $FoundExe.DirectoryName "omniforge.exe"
            Rename-Item -Path $FoundExe.FullName -NewName "omniforge.exe"
            $OmniForgeExe = $TargetExe
        } else {
            $OmniForgeExe = $FoundExe.FullName
        }
    }
}

Write-Host "[✔] OmniForge successfully installed at: $InstallDir" -ForegroundColor Green
Write-Host "[*] Executable path: $OmniForgeExe" -ForegroundColor Cyan
