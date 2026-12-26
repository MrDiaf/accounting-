# Accountant App – kravspecifikation 0.1

## 1. Funktioner och arbetsflöde

Målet är att förenkla redovisningskonsultens arbete från mottaget underlag till granskad kontering och Excel-export. Första versionen ska fungera lokalt för ett företag. Datorn där programmet utvecklas är inte den dator där det ska användas.

### Beslut för första versionen

#### 1.1 – Avläsning och konteringsförslag (B)

Programmet ska läsa av bokföringsunderlag och föreslå konton och belopp för debet och kredit. Den första versionen omfattar inte hela redovisningsprocessen eller inlämning av deklarationer.

#### 1.2 – Granskning före kontering (A med korrigering)

Hon ska kunna börja med ett underlag utan handskriven kontering. Hon ska kunna jämföra de avlästa uppgifterna med originalet, rätta OCR-fel och ändra konteringsförslaget.

#### 1.3 – Granskningsläge (D)

| Läge | Hantering |
| --- | --- |
| Manuell (standard) | Hon granskar och godkänner varje underlag individuellt. |
| Assisterad | Hon granskar osäkra underlag individuellt och kan godkänna övriga tillsammans. |
| Automatisk | Programmet godkänner underlag som uppfyller kontrollkraven och lämnar undantagen till henne. |

Hon ska kunna rätta även godkända underlag. Hur gruppgodkännande ska fungera med beslutet i 1.13 återstår att precisera.

#### 1.4 – Spara regler efter korrigeringar (D, standard B)

Som standard frågar programmet om en korrigerad kontering ska sparas som regel för framtida förslag. Hon kan också välja att aldrig spara regler från korrigeringar eller att spara dem automatiskt. Sparade regler ska kunna granskas, ändras och raderas.

#### 1.5 – Ett företag (A)

Första versionen hanterar ett företag. Stöd för flera företag och automatisk kundidentifiering kan läggas till senare.

#### 1.6 – Enkel företagsprofil (B)

Profilen innehåller företagsnamn, organisationsnummer, räkenskapsår, Excel-fil och kontoplan.

#### 1.7 – Lokal databas med Excel-export (C)

Programmet sparar uppgifterna i en lokal databas. Hon ska kunna exportera dem till Excel när hon vill. Ändringar i Excel synkroniseras inte automatiskt tillbaka till databasen.

#### 1.8 – Mallbaserad Excel-export (C)

Två färdiga mallar ska följa med så att hon kan börja utan att konfigurera en egen mall.

- **Mall A** följer hennes befintliga arbetsbok i `preferred output/รายการลงบัญชี 2026.xlsx` med samma flikar, kolumner, språk, formler och formatering.
- **Mall B** har en standardiserad struktur för sammanställning, inköp, försäljning, moms, verifikationer och kontoplan.

Hon ska även kunna lägga till egna mallar och välja vilka uppgifter som hamnar i respektive arbetsblad och kolumn.

#### 1.9 – Lokalt dokumentarkiv (D, standard B)

Programmet kopierar som standard underlagen till ett lokalt arkiv och sorterar dem efter år, månad och dokumenttyp. Hon kan ändra lagringsplats, mappstruktur och filnamn. Originalet bevaras oförändrat och varje registrering länkas till sitt underlag.

#### 1.10 – Dubblettkontroll (A)

Programmet jämför filernas kontrollsummor för att identifiera identiska filer även om filnamnen skiljer sig. Olika fotografier av samma kvitto identifieras inte som dubbletter i första versionen.

#### 1.11 – Versionshantering (C)

Programmet bevarar det ursprungliga OCR-resultatet och sparar datum, tid, tidigare värde och nytt värde vid ändringar. Hon ska kunna jämföra och återställa tidigare versioner.

#### 1.12 – Säkerhetskopiering (D, standard B)

Automatisk lokal säkerhetskopiering är standard. Kopiorna ska omfatta databasen, originaldokumenten, inställningarna, konteringsreglerna och mallarna.

Hon ska kunna starta en kopiering manuellt, ändra schema, välja lagringsplats och ange hur många kopior som ska behållas. Programmet ska stödja lösenordskryptering, automatisk kontroll av kopiorna och återställning direkt i programmet.

#### 1.13 – Ett dokument i taget (A)

Behandlingen av ett underlag ska avslutas innan nästa påbörjas. Vid manuell granskning godkänner eller avvisar hon det aktuella underlaget först. Ingen bakgrundskö eller parallell OCR-behandling ingår i första versionen.

#### 1.14 – Filformat (D)

| Typ | Format |
| --- | --- |
| Bilder och skannade underlag | JPG, JPEG, PNG, WebP, HEIC, TIFF, BMP |
| PDF | En eller flera sidor |
| Word | DOC, DOCX |
| Excel | XLS, XLSX |

#### 1.15 – Manuell sidindelning (B)

För flersidiga filer väljer hon före avläsningen vilka sidor som hör till respektive underlag. Varje underlag behandlas sedan separat.

#### 1.16 – Språk (C)

Gränssnitt och dokumentavläsning ska stödja svenska, engelska och thailändska. Fler språk och separata språkval för export kan tillkomma senare.

#### 1.17 – Uppgifter från kvitton och fakturor (B)

Programmet ska läsa av följande uppgifter när de finns på underlaget.

| Område | Uppgifter |
| --- | --- |
| Företag | Företagsnamn och organisationsnummer |
| Datum | Dokumentdatum och förfallodatum |
| Belopp | Totalbelopp, belopp exklusive moms och rabatter |
| Moms | Totalt momsbelopp och fördelning per momssats |
| Betalning | Betalningsmetod, valuta och OCR-referens |
| Identifiering | Fakturanummer eller kvittonummer |

Avläsning och kontering av enskilda varurader ingår inte i första versionen.

#### 1.18 – Uppgifter från Z-rapporter (B)

Programmet ska läsa av datum, Z-rapportnummer, försäljning inklusive och exklusive moms, total moms, fördelning per momssats, försäljning per varugrupp, antal transaktioner, rabatter och returer när uppgifterna finns. Separat kontering per betalningsmetod kan tillkomma senare.

#### 1.19 – Regelbaserad kontering (A)

Programmet ska vara resurssnålt och minimera användningen av språkmodeller vid lokal drift. Konteringsförslag ska bygga på regler utan språkmodell. När programmet kommer ihåg en korrigering sparar det en regel enligt 1.4.

#### 1.20 – Grafisk redigering av regler (C)

Hon ska kunna skapa, redigera, aktivera, inaktivera och radera regler utan att programmera. En regel kan kombinera villkor för leverantör, dokumenttyp, nyckelord, beloppsintervall, momssats och organisationsnummer. Regeln anger vilka konton som ska föreslås för exempelvis kostnad, moms och motkonto.

#### 1.21 – Motstridiga regler (D)

När flera regler matchar samma underlag ska programmet välja i följande ordning.

1. Använd manuellt angiven prioritet.
2. Vid lika prioritet, välj regeln med flest matchande villkor.
3. Om konflikten kvarstår får hon välja manuellt.

Hon ska kunna se vilka regler som matchade och varför en viss regel valdes.

### Öppna frågor inom punkt 1

- **1.22** – Vad ska programmet göra när ingen konteringsregel matchar? Inget alternativ är valt.
- **1.3 och 1.13** – Ska flera färdigbehandlade underlag kunna vänta på gemensamt godkännande i assisterat läge trots att bara ett dokument behandlas åt gången?

### Tekniska förslag som ännu inte är beslutade

SQLite för den lokala databasen och SHA-256 för filkontroll har föreslagits. Även mall A som förvald exportmall och daglig säkerhetskopiering med 30 sparade kopior är förslag.

## 2. Plattformar

### 2.1 – Lokal skrivbordsapplikation (A)

Programmet byggs i Python med PySide6 (Qt 6). Det körs lokalt i ett eget fönster med direkt åtkomst till lokala filer och OCR-motorn.

### 2.2 – Installation via Git (B)

Utvecklaren klonar Git-repot på måldatorn och kör installationsskriptet. Skriptet hämtar en egen Python till `.tools`, skapar en virtuell miljö i `.venv`, installerar låsta beroenden från `requirements.lock`, förbereder konfiguration och databas samt skapar en skrivbordsgenväg. Slutanvändaren ska kunna starta programmet utan terminal.

På Windows kan slutanvändaren i stället köra installationsguiden `AccountantApp-Setup.exe`, som innehåller allt och inte behöver Git.

| Funktion | Ubuntu | Windows |
| --- | --- | --- |
| Installation | `install.sh` | `install.ps1` |
| Start | `start.sh` | `start.ps1` |
| Uppdatering | `update.sh` | `update.ps1` |

### 2.3 – Uppdateringar via Git (B)

Utvecklaren väljer när uppdateringsskriptet ska köras. Skriptet utför följande steg i ordning.

1. Säkerhetskopiera databasen.
2. Hämta uppdateringar från Git.
3. Uppdatera Python-beroenden.
4. Genomföra eventuella databasmigreringar.
5. Kontrollera att installationen fungerar.

### 2.4 – Konfigurerbar lagring (D)

Användardata lagras separat från Git-repot. Standardmappen är `%LOCALAPPDATA%\AccountantApp\` på Windows och `~/.local/share/AccountantApp/` på Ubuntu. Det ska gå att välja separata lagringsplatser för databas, originaldokument, säkerhetskopior, Excel-exporter, OCR-modeller och loggfiler.

### 2.5 – Operativsystem (A)

Första versionen ska stödjas och testas på Windows 11 och Ubuntu 24.04 LTS.

### 2.6 – Loggning och diagnostik (D)

Programmet ska logga fel, krascher, installationer, uppdateringar, OCR-fel, behandlingstider och databasfel. Loggfiler roteras automatiskt. Lagringstid och loggnivå (DEBUG, INFO, WARNING eller ERROR) ska kunna ändras. Felsökningsläge ska kunna aktiveras vid behov.

Diagnostiken ska kontrollera installerade beroenden, CPU, GPU, RAM, diskutrymme och databasens integritet. Slutanvändaren ska kunna exportera en diagnostikrapport för felsökning. Känsliga bokföringsuppgifter, dokumentinnehåll och inloggningsuppgifter ska uteslutas från loggar och rapporter även i felsökningsläge.

### 2.7 – Separata miljöprofiler med skyddsmekanismer (C)

| Inställning | Utveckling | Produktion |
| --- | --- | --- |
| Databas | Testdatabas | Produktionsdatabas |
| Dokument | Exempeldata | Verkliga underlag |
| Förvald loggnivå | DEBUG | INFO |
| Gmail | Testkonto | Produktionskonto |
| Felsökningsverktyg | Aktiverade | Avaktiverade som standard |

Miljöerna ska ha separata konfigurationsfiler. Utvecklingsläget ska synas tydligt i gränssnittet och hindra åtkomst till produktionsdatabasen. Testdata och inställningar i utvecklingsmiljön ska kunna återställas utan att påverka produktionen. Känsliga uppgifter och användardata ska hållas utanför Git.

## 3. OCR

### 3.1 – Preliminära uppgifter om produktionsdatorn

Planera för CPU-drift utan dedikerad GPU eller eget grafikminne. Processormodellen är okänd. Datorn uppskattas ha 8 GB RAM och cirka 300 GB ledigt lagringsutrymme. Uppgifterna behöver bekräftas på plats.

### 3.2 – Val av OCR-motor (B)

Testa DeepSeek OCR först. Uppgiften om modellstorleken 3,4B behöver verifieras. Om modellen inte fungerar tillräckligt bra på produktionsdatorn ska en lättare lokal OCR-motor användas. Reservmotorn är ännu inte vald.

### 3.3 – Behandlingstid (D)

Ett dokument ska ta högst 60 sekunder att behandla. Programmet ska visa att behandlingen pågår och ge möjlighet att avbryta den.

### 3.4 – Laddning vid programstart (A)

Den valda OCR-modellen laddas när programmet startar och ligger kvar i arbetsminnet tills programmet stängs.

### 3.5 – Automatisk nedladdning vid installation (A)

Installationsskriptet laddar ner modellen och sparar den lokalt utanför Git-repot enligt 2.4. Efter installationen ska OCR fungera utan internetanslutning.

### 3.6 – Automatisk och manuell bildbehandling (D, standard C)

Programmet använder OpenCV på en arbetskopia. Originalbilden bevaras oförändrad.

- Som standard anpassar programmet rotation, kontrast och storlek, minskar brus och skuggor, beskär dokumentet samt korrigerar perspektiv och lutning.
- Hon kan själv beskära, rotera, justera kontrast och ljusstyrka, korrigera perspektiv och markera ett område för avläsning. Efter en justering kan hon köra OCR igen.

### 3.7 – Färgmarkering och automatiska kontroller (C)

Granskningsvyn markerar hög säkerhet med grönt, osäker avläsning med gult och mycket osäkra eller saknade uppgifter med rött.

Programmet ska kontrollera följande.

- Stämmer summan av beloppet exklusive moms och momsbeloppet med totalen inklusive moms?
- Stämmer momsbeloppen med respektive angiven momssats?
- Har datumen giltigt format och är de rimliga?
- Är organisationsnumret giltigt till format och kontrollsiffra?
- Balanserar debet och kredit?
- Finns tecken på att rabatten har lästs in som moms, exempelvis när ett annat belopp står på raden ”Varav moms”?

### Återstår att verifiera

Testa de nio exempelbilderna på produktionsdatorn. Mät behandlingstid och minnesförbrukning med modellen kvar i minnet. Kontrollera avläsningskvaliteten på svenska, engelska och thailändska med kompletterande underlag vid behov. Verifiera om motorn ger tillförlitliga säkerhetsvärden per fält. Om sådana saknas ska regelbaserade kontroller användas för att flagga avvikelser. En godkänd rimlighetskontroll räcker inte ensam för att visa hög avläsningssäkerhet.

## 4. Gmail

### 4.1 – Dedikerat Gmail-konto (B)

Gmail är en valfri importkanal. Om hon ansluter Gmail används ett separat konto enbart för bokföringsunderlag. Gmail tar emot mejl även när programmet är stängt. Integrationen kräver ingen egen applikationsserver.

### 4.2 – Konfigurerbar hämtning (D, standard B)

Som standard hämtar programmet nya mejl vid start. Hon kan också hämta manuellt, aktivera automatisk hämtning med valfritt tidsintervall medan programmet är öppet och tillfälligt pausa hämtningen. Även när flera underlag hämtas behandlas ett dokument i taget enligt 1.13.

### 4.3 – Bilagor, bilder och meddelandetext (C)

Programmet importerar bilagor i formaten enligt 1.14 och inbäddade bilder. Det ska försöka filtrera bort signaturbilder och logotyper. Varje dokument kopplas till ursprungsmejlet med avsändare, ämnesrad, datum, tid och meddelandetext så att hon kan läsa kundens kommentarer direkt i programmet.

### 4.4 – Automatiska etiketter i Gmail (C)

Programmet uppdaterar mejlets etiketter utifrån hur behandlingen av underlagen går. Inga mejl raderas automatiskt.

| Etikett | När den används |
| --- | --- |
| `Bokföring/Importerad` | Underlagen har hämtats. |
| `Bokföring/Väntar på granskning` | Underlag behöver granskas. |
| `Bokföring/Godkänd` | Samtliga underlag i mejlet är godkända. |
| `Bokföring/Fel` | Ett eller flera underlag har problem. |

### 4.5 – Ingen utgående e-post (A)

Programmet får hämta mejl och uppdatera etiketter men ska aldrig skicka mejl. Hon sköter all kommunikation med kunden separat i Gmail.

### 4.6 – Granskning av okända avsändare (C)

Underlag från godkända avsändare importeras automatiskt. Okända avsändare visas i en separat granskningslista. Hon kan godkänna avsändaren permanent, godkänna ett enskilt mejl eller avvisa avsändaren. Bilagorna behandlas först efter godkännande.

### 4.7 – Endast nya mejl vid första anslutningen (A)

Programmet ska bara importera mejl som kommit in efter installationen. Om Gmail ansluts senare ska den första hämtningen även omfatta mejl som kommit in mellan installationen och anslutningen. Äldre mejl lämnas orörda.

## 5. Dokumentimport och manuell registrering

### 5.1 – Inmatningsmetoder i första versionen (A, B, C, D, E och H)

| Val | Metod | Användning |
| --- | --- | --- |
| A | Gmail | Hämta underlag enligt punkt 4. |
| B | Filväljare | Öppna en lokal PDF, bild eller annan fil som stöds enligt 1.14. |
| C | Dra och släpp | Dra en fil från datorn till programfönstret. |
| D | Urklipp | Klistra in en bild med Ctrl+V. |
| E | Skanner | Skanna ett pappersunderlag direkt från en ansluten skanner. |
| H | Manuell registrering | Skriv in uppgifter från ett papper eller komplettera en misslyckad avläsning utan att behöva köra OCR. |

Alla lokala metoder ska fungera utan ett konfigurerat Gmail-konto. Hon ska kunna registrera ett pappersunderlag manuellt även om det saknas en digital kopia. När en originalfil finns ska den bevaras och kopplas till registreringen enligt 1.9. Samma konteringsregler, granskning och Excel-export ska vara tillgängliga oavsett inmatningsmetod.

Webbkamera, mobilkamera via lokalt nätverk och automatisk mappbevakning ingår inte i första versionen.

### 5.2 – Automatiskt metodval med manuell kontroll (C)

Programmet väljer avläsningsmetod utifrån innehållet, oavsett hur underlaget kom in.

| Underlag | Förvald metod |
| --- | --- |
| Fotografier, bilder och skannade PDF-sidor utan läsbar text | OCR |
| PDF-sidor med läsbar text och Word-dokument | Direkt textutvinning |
| Excel-dokument | Direkt avläsning av celler |
| Manuell registrering | Ingen OCR |

Hon kan starta OCR om den direkta avläsningen ger fel eller ofullständigt resultat, hoppa över OCR, markera ett område för avläsning eller köra avläsningen igen. Metodvalet påverkar inte när modellen laddas enligt 3.4.

### 5.3 – Förifyllda konteringsmallar vid manuell registrering (C)

När hon väljer underlagstyp fyller programmet i kontona från motsvarande konteringsmall. Konteringsrutan följer pappersunderlagens utformning med debet till vänster och kredit till höger. Båda sidor har kolumner för konto och belopp samt plats för flera rader.

Hon fyller i beloppen och kan ändra de föreslagna kontona. Programmet beräknar återstående belopp när de kan bestämmas entydigt, summerar debet och kredit och visar differensen. Hon kan registrera direkt från ett pappersunderlag utan att skanna det eller använda OCR.

### 5.4 – Utskrift och PDF-export (D)

Hon ska kunna skriva ut eller spara följande som PDF.

- Tomma konteringsmallar med förtryckta konton och plats för handskrivna belopp.
- Färdigifyllda konteringar med konton och belopp.
- En kopia av ett digitalt kvitto eller en faktura tillsammans med konteringsrutan. Originalfilen lämnas oförändrad.
- Separata konteringsrutor som kan fästas på fysiska underlag utan att underlagen först behöver skannas.

Utskrift och PDF-export är valfria. Hon kan slutföra registreringen helt digitalt.
