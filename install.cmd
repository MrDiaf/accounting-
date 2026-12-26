@rem Startar install.ps1 vid dubbelklick. Allt star pa en rad, eftersom git pull kan byta ut filen under tiden.
@powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" & pause
