# Installerar eller reparerar Accountant App på Windows. Kan köras hur många gånger som helst.
# Dubbelklicka på install.cmd, eller kör: powershell -ExecutionPolicy Bypass -File install.ps1
# Datorns egen Python används aldrig: uv hämtar en egen till .tools, med rätt version för beroendena.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'    # förloppsvisningen gör hämtningen mycket långsam i PowerShell 5
Set-Location $PSScriptRoot
function Run { param([string]$Exe, [string[]]$Arguments) & $Exe @Arguments; if ($LASTEXITCODE -ne 0) { throw "Kommandot misslyckades: $Exe $Arguments" } }

# Samma versioner står i install.sh.
$uvVersion = '0.14.0'
$uvHash = '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f'
$pythonVersion = '3.12.16'

$tools = Join-Path $PSScriptRoot '.tools'
$uv = Join-Path $tools "uv-$uvVersion\uv.exe"
$env:UV_PYTHON_INSTALL_DIR = Join-Path $tools 'python'
$env:UV_CACHE_DIR = Join-Path $tools 'cache'
$env:UV_LINK_MODE = 'copy'                  # hårda länkar fungerar inte i OneDrive-mappar
$env:UV_NO_CONFIG = '1'

if (-not (Test-Path $uv)) {
    Write-Host 'Hämtar installationsverktyget ...'
    New-Item -ItemType Directory -Force $tools | Out-Null
    $zip = Join-Path $tools 'uv.zip'
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing -OutFile $zip "https://github.com/astral-sh/uv/releases/download/$uvVersion/uv-x86_64-pc-windows-msvc.zip"
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $uvHash) { Remove-Item $zip; throw 'Den hämtade filen är skadad. Försök igen.' }
    Expand-Archive $zip (Split-Path $uv) -Force
    Remove-Item $zip
}

# En miljö som saknas, är trasig eller har fel Python-version byggs om.
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$usable = $false
if (Test-Path $python) {
    try { & $python -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))'; $usable = $LASTEXITCODE -eq 0 } catch { }
}
if (-not $usable) {
    $id = "cpython-$pythonVersion-windows-x86_64-none"
    Run $uv @('python', 'install', $id, '--no-bin', '--no-registry')
    Run $uv @('venv', '--clear', '--force', '--no-project', '--managed-python', '--python', $id, '.venv')
}
Run $uv @('pip', 'install', '--python', $python, '--only-binary', ':all:', '--require-hashes', '-r', 'requirements.lock')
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
if (Test-Path $env:UV_CACHE_DIR) { Remove-Item -Recurse -Force $env:UV_CACHE_DIR -ErrorAction SilentlyContinue }
Write-Host 'Klart. Starta programmet från skrivbordet eller Start-menyn.'
