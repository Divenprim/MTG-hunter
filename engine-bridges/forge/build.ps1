param(
    [string]$JavaHome = $env:JAVA_HOME,
    [string]$Output = "",
    [string]$ForgeJar = ""
)

$ErrorActionPreference = "Stop"
$BridgeRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent (Split-Path -Parent $BridgeRoot)
if (-not $Output) { $Output = Join-Path $RepoRoot "engines\forge\mtgh-forge-bridge.jar" }

$Javac = if ($JavaHome) { Join-Path $JavaHome "bin\javac.exe" } else { "javac" }
$Jar = if ($JavaHome) { Join-Path $JavaHome "bin\jar.exe" } else { "jar" }
$Build = Join-Path $BridgeRoot "build"
$Classes = Join-Path $Build "classes"
if (Test-Path -LiteralPath $Classes) {
    Remove-Item -LiteralPath $Classes -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $Classes | Out-Null

$Sources = Get-ChildItem (Join-Path $BridgeRoot "src\main\java") -Recurse -Filter *.java | ForEach-Object FullName
$CompileArgs = @("-source", "17", "-target", "17", "-encoding", "UTF-8", "-d", $Classes)
if ($ForgeJar) {
    $Sources += Get-ChildItem (Join-Path $BridgeRoot "src\forge\java") -Recurse -Filter *.java | ForEach-Object FullName
    $CompileArgs += @("-cp", $ForgeJar)
}
# -source/-target avoids a javac ct.sym close failure seen on some locked-down
# Windows hosts while still producing Java 17 bytecode.
& $Javac @CompileArgs $Sources
if ($LASTEXITCODE -ne 0) { throw "javac failed with exit code $LASTEXITCODE" }

$Manifest = Join-Path $Build "MANIFEST.MF"
Set-Content -LiteralPath $Manifest -Encoding ascii -Value "Main-Class: mtgh.forgebridge.Main`r`n"
$OutputDir = Split-Path -Parent $Output
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
& $Jar --create --file $Output --manifest $Manifest -C $Classes .
if ($LASTEXITCODE -ne 0) { throw "jar failed with exit code $LASTEXITCODE" }
Write-Host "Built $Output"
