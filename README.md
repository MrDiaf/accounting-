# Accountant App

Lokalt skrivbordsprogram som läser kvitton, fakturor och Z-rapporter, föreslår kontering med regler och exporterar till Excel.
Ingen språkmodell används. Underlag och bokföring lämnar aldrig datorn.

## Installera

Kräver Python 3.12 eller nyare och Git. Internet behövs vid installation och uppdatering, inte vid användning.

| | Ubuntu 24.04 | Windows 11 (PowerShell) |
|---|---|---|
| Installera | `./install.sh` | `powershell -ExecutionPolicy Bypass -File install.ps1` |
| Starta | genvägen eller `./start.sh` | genvägen eller `start.ps1` |
| Uppdatera | `./update.sh` | `powershell -ExecutionPolicy Bypass -File update.ps1` |

Uppdateringen kopierar databasen, hämtar ny version från Git, installerar beroenden, migrerar databasen och kontrollerar resultatet.
Äldre Word-filer (`.doc`) kräver att LibreOffice är installerat.

## Kom igång

1. **Register → Företag**: fyll i företagets namn, andra namn som förekommer på underlag och organisationsnummer. Utan dem kan köparen tas för leverantör.
2. **Hämta leverantörer och konton från Excel-fil**: välj den befintliga arbetsboken. Kända leverantörer känns igen säkrare.
3. **Öppna fil**, dra in filer eller klistra in en bild med Ctrl+V.
4. Rätta fälten och konteringen, och godkänn med Ctrl+Enter. ✓ är säkert, ? osäkert och ! saknas eller är mycket osäkert.
5. **Exportera till Excel**. Mall A är en ny fil i den befintliga arbetsbokens form. Mall B har en rad per konteringsrad.

Exporten skapar alltid hela året på nytt ur databasen. Ändringar som gjorts för hand i en exporterad fil följer inte med.

## Var uppgifterna finns

Ubuntu: `~/.local/share/AccountantApp`. Windows: `%LOCALAPPDATA%\AccountantApp`. Mapparna kan bytas under **Mer → Inställningar**.
Uppgifterna ligger utanför programmappen och därmed utanför Git. Säkerhetskopior skapas dagligen när programmet är öppet.
De ligger som standard på samma disk; välj gärna en extern disk under **Säkerhetskopior**.

## Utveckling

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -n 3                    # alla tester
.venv/bin/python -m pytest -n 3 -m "not slow"      # utan OCR och LibreOffice
./start.sh --profile development                   # egen databas och röd banderoll
./start.sh --reset-dev                             # töm utvecklingsmiljön
./start.sh --check                                 # kontrollera installationen
```

- `accountant/core`: avläsning, regler, kontroller, databas och säkerhetskopiering, utan beroende av gränssnittet
- `accountant/ocr`: OCR i en egen process, så att en avläsning kan avbrytas
- `accountant/export`: Mall A och Mall B
- `accountant/ui`: gränssnittet, med översättningar i `translations.json`
- `tools/build_template_a.py`: bygger den tomma Mall A ur en ifylld arbetsbok och vägrar spara om privata uppgifter finns kvar

Riktiga underlag hör hemma i `tests/private/`, som Git ignorerar.
