Set-Location $PSScriptRoot
Start-Process -FilePath (Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe') -ArgumentList (@('-m', 'accountant') + $args) -WorkingDirectory $PSScriptRoot
