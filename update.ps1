# Uppdaterar i ordningen: säkerhetskopia, Git, beroenden, migrering, kontroll.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Run { param([string]$Exe, [string[]]$Arguments) & $Exe @Arguments; if ($LASTEXITCODE -ne 0) { throw "Kommandot misslyckades: $Exe $Arguments" } }
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw 'Programmet är inte installerat. Kör install.cmd först.' }
if (git status --porcelain --untracked-files=no) { throw 'Det finns lokala ändringar i programmappen. Uppdateringen avbröts.' }
$before = git rev-parse HEAD
try {
    Run $python @('-m', 'accountant', '--backup')
    Run 'git' @('pull', '--ff-only')
    & (Join-Path $PSScriptRoot 'install.ps1')    # den nyss hämtade versionen: beroenden, migrering, kontroll
    Write-Host 'Uppdateringen är klar.'
} catch {
    Write-Host "Uppdateringen avbröts. Tidigare version: $before. Databaskopian ligger i mappen backups."
    throw
}
