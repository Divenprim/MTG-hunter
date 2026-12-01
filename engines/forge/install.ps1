param([switch]$Force)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$PackRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent (Split-Path -Parent $PackRoot)
$BridgeRoot = Join-Path $RepoRoot "engine-bridges\forge"
$RuntimeTarget = Join-Path $PackRoot "runtime"
$ForgeTarget = Join-Path $PackRoot "forge"
$BridgeTarget = Join-Path $PackRoot "mtgh-forge-bridge.jar"

$JdkUrl = "https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.21.1%2B2/OpenJDK17U-jdk_x64_windows_hotspot_17.0.21.1_2.zip"
$JdkSha256 = "eafba0944f777abdc74d5aad16049c9b5a1275b6ce99e2939ba9f7f3e6f08c87"
$ForgeUrl = "https://github.com/Card-Forge/forge/releases/download/forge-2.0.16/forge-installer-2.0.16.tar.bz2"
$ForgeSha256 = "feb1338c2f4a8c62e9289b6270caa7fcc38f2441d5ec4d7cff237c2c1a3b15d0"

function Get-ArchiveSha256([string]$Path) {
    $Algorithm = [System.Security.Cryptography.SHA256]::Create()
    try {
        $Stream = [System.IO.File]::OpenRead($Path)
        try {
            return [System.BitConverter]::ToString($Algorithm.ComputeHash($Stream)).Replace("-", "").ToLowerInvariant()
        } finally {
            $Stream.Dispose()
        }
    } finally {
        $Algorithm.Dispose()
    }
}

$Lock = [System.IO.File]::Open((Join-Path $PackRoot ".install.lock"), 'OpenOrCreate', 'ReadWrite', 'None')
$Staging = Join-Path $PackRoot (".install-" + [guid]::NewGuid().ToString("N"))
$Targets = @($RuntimeTarget, $ForgeTarget, $BridgeTarget)
$KeepStaging = $false
try {
    foreach ($Target in $Targets) {
        if ((Test-Path -LiteralPath $Target) -and -not $Force) {
            throw "Simulation Pack already exists. Use -Force to replace it."
        }
    }
    New-Item -ItemType Directory -Path $Staging | Out-Null
    $JdkArchive = Join-Path $Staging "jdk.zip"
    $ForgeArchive = Join-Path $Staging "forge.tar.bz2"
    Write-Output "MTGH_FORGE_STEP java"
    Write-Host "Downloading portable Java 17..."
    Invoke-WebRequest -UseBasicParsing -Uri $JdkUrl -OutFile $JdkArchive -TimeoutSec 600
    Write-Output "MTGH_FORGE_STEP forge"
    Write-Host "Downloading Forge 2.0.16..."
    Invoke-WebRequest -UseBasicParsing -Uri $ForgeUrl -OutFile $ForgeArchive -TimeoutSec 600

    Write-Output "MTGH_FORGE_STEP verify"
    if ((Get-ArchiveSha256 $JdkArchive) -ne $JdkSha256) { throw "Java archive checksum mismatch" }
    if ((Get-ArchiveSha256 $ForgeArchive) -ne $ForgeSha256) { throw "Forge archive checksum mismatch" }

    $JdkExtract = Join-Path $Staging "jdk"
    $ForgeExtract = Join-Path $Staging "forge"
    Write-Output "MTGH_FORGE_STEP extract"
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($JdkArchive, $JdkExtract)
    New-Item -ItemType Directory -Path $ForgeExtract | Out-Null
    & (Join-Path $env:SystemRoot "System32\tar.exe") -xf $ForgeArchive -C $ForgeExtract
    if ($LASTEXITCODE -ne 0) { throw "Unable to extract Forge archive with Windows tar" }

    $JdkHome = Get-ChildItem $JdkExtract -Directory | Select-Object -First 1
    if (-not $JdkHome -or -not (Test-Path (Join-Path $JdkHome.FullName "bin\java.exe"))) { throw "Portable Java layout is invalid" }
    $ForgeJar = Get-ChildItem $ForgeExtract -Filter "forge-gui-desktop-*-jar-with-dependencies.jar" | Select-Object -First 1
    if (-not $ForgeJar) { throw "Forge desktop jar is missing from the release" }

    Write-Output "MTGH_FORGE_STEP build"
    $StagedBridge = Join-Path $Staging "mtgh-forge-bridge.jar"
    & (Join-Path $BridgeRoot "build.ps1") -JavaHome $JdkHome.FullName -Output $StagedBridge -ForgeJar $ForgeJar.FullName

    Write-Output "MTGH_FORGE_STEP activate"
    $Backups = @{}
    $Activated = @{}
    $Sources = @($JdkHome.FullName, $ForgeExtract, $StagedBridge)
    try {
        for ($i = 0; $i -lt $Targets.Count; $i++) {
            $Target = $Targets[$i]
            if (Test-Path -LiteralPath $Target) {
                $Backup = Join-Path $Staging ("backup-" + $i)
                Move-Item -LiteralPath $Target -Destination $Backup
                $Backups[$Target] = $Backup
            }
            Move-Item -LiteralPath $Sources[$i] -Destination $Target
            $Activated[$Target] = $Sources[$i]
        }
    } catch {
        $KeepStaging = $true
        foreach ($Target in $Targets) {
            if ($Activated.ContainsKey($Target)) {
                Move-Item -LiteralPath $Target -Destination $Activated[$Target]
            }
            if ($Backups.ContainsKey($Target)) {
                Move-Item -LiteralPath $Backups[$Target] -Destination $Target
            }
        }
        $KeepStaging = $false
        throw
    }
    Write-Host "Forge Simulation Pack installed in $PackRoot"
    Write-Host "No system Java or PATH changes were made."
} finally {
    try {
        if (-not $KeepStaging -and (Test-Path -LiteralPath $Staging)) {
            $StagingDir = Get-Item -LiteralPath $Staging
            if ($StagingDir.Parent.FullName -eq $PackRoot -and
                $StagingDir.Name -match '^\.install-[0-9a-f]{32}$' -and
                -not ($StagingDir.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) {
                Remove-Item -LiteralPath $StagingDir.FullName -Recurse -Force
            }
        }
    } catch {
        Write-Warning "Temporary installer files could not be removed."
    } finally {
        $Lock.Dispose()
    }
}
