param([string]$JavaHome = $env:JAVA_HOME)

$ErrorActionPreference = "Stop"
$BridgeRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent (Split-Path -Parent $BridgeRoot)
$Java = Join-Path $JavaHome "bin\java.exe"
$Javac = Join-Path $JavaHome "bin\javac.exe"
$Jar = Join-Path $JavaHome "bin\jar.exe"
$Build = Join-Path $BridgeRoot "build\test"
$Classes = Join-Path $Build "classes"
New-Item -ItemType Directory -Force -Path $Classes | Out-Null
$Bridge = Join-Path $Build "mtgh-forge-bridge.jar"

& (Join-Path $BridgeRoot "build.ps1") -JavaHome $JavaHome -Output $Bridge
& $Javac -source 17 -target 17 -encoding UTF-8 -d $Classes (Join-Path $BridgeRoot "src\test\java\mtgh\forgebridge\FakeForge.java")
if ($LASTEXITCODE -ne 0) { throw "fixture compilation failed" }
$FixtureManifest = Join-Path $Build "MANIFEST.MF"
Set-Content -LiteralPath $FixtureManifest -Encoding ascii -Value "Main-Class: mtgh.forgebridge.FakeForge`r`n"
$Fixture = Join-Path $Build "forge-9.9.9.jar"
& $Jar --create --file $Fixture --manifest $FixtureManifest -C $Classes .
if ($LASTEXITCODE -ne 0) { throw "fixture jar failed" }

$Request = @{
    protocol = 1
    method = "simulate"
    deck = @{
        name = "Candidate"
        format = "pauper"
        cards = @(@{ name = "Forest"; quantity = 60; section = "main" })
        forge_dck = "[metadata]`nName=Candidate`n`n[Main]`n60 Forest`n"
        export_warnings = @()
    }
    request = @{ games = 3; seed = 42; mulligan = "london" }
} | ConvertTo-Json -Depth 8 -Compress

$PreviousForge = $env:MTGH_FORGE_JAR
try {
    $env:MTGH_FORGE_JAR = $Fixture
    $Response = $Request | & $Java -jar $Bridge request | ConvertFrom-Json
} finally {
    $env:MTGH_FORGE_JAR = $PreviousForge
}

if ($Response.protocol -ne 1) { throw "wrong protocol" }
if ($Response.engine_version -ne "forge-9.9.9") { throw "wrong engine version" }
if ($Response.result.games_completed -ne 3) { throw "wrong completed game count" }
if ($Response.result.wins -ne 1 -or $Response.result.losses -ne 1 -or $Response.result.draws -ne 1) { throw "wrong result totals" }
if ($Response.result.win_rate -ne 33.33) { throw "wrong win rate" }
if ($Response.result.game_type -ne "Constructed") { throw "Pauper must map to Forge Constructed" }
if ($Response.result.median_win_turn -ne 4) { throw "wrong median winning turn" }
if ($Response.result.wins_by_turn.'4' -ne 33.33) { throw "wrong cumulative turn win rate" }
if ($Response.result.win_rate_ci95.lower -ge $Response.result.win_rate_ci95.upper) { throw "invalid confidence interval" }
if ($Response.coverage.supported_pct -ne 100) { throw "wrong coverage" }
Write-Host "Forge Bridge protocol test passed"
