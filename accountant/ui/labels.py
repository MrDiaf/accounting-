"""Texter för koder i kärnan. Svenska är källspråk; tr() översätter vid visning."""
from .i18n import mark as _

DOC_TYPES = {"receipt": _("Kvitto"), "invoice": _("Leverantörsfaktura"), "sales_invoice": _("Kundfaktura"), "z_report": _("Z-rapport")}
CATEGORIES = {"purchase": _("Inköp"), "food_sales": _("Matförsäljning"), "service_sales": _("Klippning och städning"),
              "resale": _("Vidarefakturering"), "fee": _("Arvode")}
STATUS = {"waiting": _("Väntar"), "review": _("Granskas"), "ready": _("Klar för godkännande"), "approved": _("Godkänd"),
          "rejected": _("Avvisad"), "error": _("Fel")}
FIELDS = {
    "supplier": _("Företag"), "orgno": _("Organisationsnummer"), "doc_date": _("Dokumentdatum"), "due_date": _("Förfallodatum"),
    "total": _("Totalbelopp"), "net": _("Exklusive moms"), "vat": _("Moms"), "vat_rates": _("Moms per sats"), "discount": _("Rabatt"),
    "payment_method": _("Betalningsmetod"), "currency": _("Valuta"), "ocr_ref": _("OCR-referens"), "doc_no": _("Dokumentnummer"),
    "groups": _("Varugrupper"), "transactions": _("Antal transaktioner"), "returns": _("Returer"), "sales_type": _("Försäljningstyp"),
    "journal": _("Kontering"), "doc_type": _("Dokumenttyp"), "category": _("Flik i Excel"), "status": _("Status"),
}
PAYMENTS = {"card": _("Kort"), "cash": _("Kontant"), "swish": "Swish", "bankgiro": "Bankgiro", "plusgiro": "Plusgiro", "autogiro": "Autogiro"}
ISSUES = {
    "sum_mismatch": _("Beloppet exklusive moms plus momsen stämmer inte med totalen."),
    "rate_mismatch": _("Momsbeloppet stämmer inte med momssatsen."),
    "rates_sum_mismatch": _("Momsen per sats stämmer inte med den totala momsen."),
    "vat_too_high": _("Momsen är högre än 25 procent."),
    "vat_no_rate": _("Momsen motsvarar ingen enskild momssats. Kontrollera om underlaget har flera satser."),
    "discount_as_vat": _("Rabatten verkar ha lästs in som moms. Kontrollera raden Varav moms."),
    "date_implausible": _("Datumet är orimligt."), "date_old": _("Datumet är mer än två år gammalt. Kontrollera årtalet."), "due_before_date": _("Förfallodatumet ligger före dokumentdatumet."),
    "orgno_invalid": _("Organisationsnumret har fel kontrollsiffra."),
    "foreign_currency": _("Beloppen är i utländsk valuta och räknas inte om till kronor."),
    "missing": _("Uppgift saknas:"), "journal_empty": _("Konteringen saknar belopp."),
    "journal_unbalanced": _("Debet och kredit balanserar inte."), "account_missing": _("En konteringsrad saknar konto."),
    "negative_amount": _("Konteringen har ett negativt belopp. Byt sida i stället."),
    "journal_total_differs": _("Konteringens summa skiljer sig från totalbeloppet."),
    "voucher_year_locked": _("Verifikationsnumret hör till ett annat räkenskapsår. Datumet kan inte flyttas dit."),
}
SOURCES = {
    "rule": _("Regel"), "supplier": _("Leverantörens standardkonto"), "template": _("Ingen regel matchade. Konteringsmallen för dokumenttypen används."),
    "conflict": _("Flera regler matchar lika bra. Välj vilken som ska användas."),
}
REASONS = {"only": _("enda träffen"), "priority": _("högst prioritet"), "conditions": _("flest uppfyllda villkor"), "manual": _("vald av dig")}
CONDITIONS = {"supplier": _("Leverantör"), "doc_type": _("Dokumenttyp"), "keyword": _("Nyckelord"), "min_amount": _("Lägsta belopp"),
              "max_amount": _("Högsta belopp"), "vat_rate": _("Momssats"), "orgno": _("Organisationsnummer")}
ROLES = {"total": _("Totalbelopp"), "net": _("Exklusive moms"), "vat": _("Moms"),
         "net25": _("Netto 25 %"), "vat25": _("Moms 25 %"), "net12": _("Netto 12 %"), "vat12": _("Moms 12 %"),
         "net6": _("Netto 6 %"), "vat6": _("Moms 6 %"), "net0": _("Netto 0 %")}
METHODS = {"ocr": "OCR", "text": _("Textutvinning"), "cells": _("Excel-celler"), "mixed": _("Text och OCR"), "manual": _("Manuell"),
           "timeout": _("Avläsningen tog för lång tid"), "cancelled": _("Avläsningen avbröts"), "failed": _("Avläsningen misslyckades")}
HISTORY = {"user": _("Du"), "ocr": _("Ny avläsning"), "restore": _("Återställning"), "group": _("Gemensamt godkännande"), "automatic": _("Automatiskt")}
