@rem Startar update.ps1 vid dubbelklick. Allt star pa en rad, eftersom git pull kan byta ut filen under tiden.
@powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0update.ps1" & pause
