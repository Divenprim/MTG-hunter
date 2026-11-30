param([switch]$Force)

$ErrorActionPreference = "Stop"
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

if ((Test-Path $RuntimeTarget) -or (Test-Path $ForgeTarget) -or (Test-Path $BridgeTarget)) {
    if (-not $Force) {
        throw "Simulation Pack already exists. Use -Force to replace it."
    }
}

$Staging = Join-Path ([System.IO.Path]::GetTempPath()) ("mtgh-forge-install-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $Staging | Out-Null
try {
    $JdkArchive = Join-Path $Staging "jdk.zip"
    $ForgeArchive = Join-Path $Staging "forge.tar.bz2"
    Write-Host "Downloading portable Java 17..."
    Invoke-WebRequest -Uri $JdkUrl -OutFile $JdkArchive
    Write-Host "Downloading Forge 2.0.16..."
    Invoke-WebRequest -Uri $ForgeUrl -OutFile $ForgeArchive

    if ((Get-FileHash -Algorithm SHA256 $JdkArchive).Hash.ToLowerInvariant() -ne $JdkSha256) { throw "Java archive checksum mismatch" }
    if ((Get-FileHash -Algorithm SHA256 $ForgeArchive).Hash.ToLowerInvariant() -ne $ForgeSha256) { throw "Forge archive checksum mismatch" }

    $JdkExtract = Join-Path $Staging "jdk"
    $ForgeExtract = Join-Path $Staging "forge"
    Expand-Archive -LiteralPath $JdkArchive -DestinationPath $JdkExtract
    New-Item -ItemType Directory -Path $ForgeExtract | Out-Null
    & tar -xf $ForgeArchive -C $ForgeExtract
    if ($LASTEXITCODE -ne 0) { throw "Unable to extract Forge archive with Windows tar" }

    $JdkHome = Get-ChildItem $JdkExtract -Directory | Select-Object -First 1
    if (-not $JdkHome -or -not (Test-Path (Join-Path $JdkHome.FullName "bin\java.exe"))) { throw "Portable Java layout is invalid" }
    $ForgeJar = Get-ChildItem $ForgeExtract -Filter "forge-gui-desktop-*-jar-with-dependencies.jar" | Select-Object -First 1
    if (-not $ForgeJar) { throw "Forge desktop jar is missing from the release" }

    & (Join-Path $BridgeRoot "build.ps1") -JavaHome $JdkHome.FullName -Output (Join-Path $Staging "mtgh-forge-bridge.jar") -ForgeJar $ForgeJar.FullName

    if ($Force) {
        foreach ($Target in @($RuntimeTarget, $ForgeTarget, $BridgeTarget)) {
            if (Test-Path -LiteralPath $Target) { Remove-Item -LiteralPath $Target -Recurse -Force }
        }
    }
    Move-Item -LiteralPath $JdkHome.FullName -Destination $RuntimeTarget
    Move-Item -LiteralPath $ForgeExtract -Destination $ForgeTarget
    Move-Item -LiteralPath (Join-Path $Staging "mtgh-forge-bridge.jar") -Destination $BridgeTarget
    Write-Host "Forge Simulation Pack installed in $PackRoot"
    Write-Host "No system Java or PATH changes were made."
} finally {
    if (Test-Path -LiteralPath $Staging) {
        try { Remove-Item -LiteralPath $Staging -Recurse -Force }
        catch { Write-Warning "Simulation Pack is installed, but temporary files could not be removed: $($_.Exception.Message)" }
    }
}
