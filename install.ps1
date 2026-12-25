# Installerar Accountant App på Windows 11.
#   powershell -ExecutionPolicy Bypass -File install.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Run { param([string]$Exe, [string[]]$Arguments) & $Exe @Arguments; if ($LASTEXITCODE -ne 0) { throw "Kommandot misslyckades: $Exe $Arguments" } }

if (-not (Test-Path '.venv\Scripts\python.exe')) {
    if (Get-Command py -ErrorAction SilentlyContinue) { Run 'py' @('-3', '-m', 'venv', '.venv') }
    elseif (Get-Command python -ErrorAction SilentlyContinue) { Run 'python' @('-m', 'venv', '.venv') }
    else { throw 'Python 3.12 eller nyare krävs. Installera från python.org.' }
}
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
& $python -c 'import sys; sys.exit(sys.version_info < (3, 12))'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 eller nyare krävs.' }
Run $python @('-m', 'pip', 'install', '--upgrade', 'pip', '-q')
Run $python @('-m', 'pip', 'install', '-r', 'requirements.txt')
Run $python @('-m', 'accountant', '--init')
Run $python @('-m', 'accountant', '--check')

$shell = New-Object -ComObject WScript.Shell
foreach ($folder in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    $link = $shell.CreateShortcut((Join-Path $folder 'Accountant App.lnk'))
    $link.TargetPath = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
    $link.Arguments = '-m accountant'
    $link.WorkingDirectory = $PSScriptRoot
    $link.Save()
}
Write-Host 'Klart. Starta programmet från skrivbordet eller Start-menyn.'
