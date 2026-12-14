"""Deterministic key-information extraction (no model): labels, patterns and line-item tables.

``extract_fields(job, category, custom_fields)`` reads the job's reviewed OCR result (the user's text
corrections applied, via ``exports.common.reviewed_result``) and returns the stored ``job["fields"]``
shape (Priority 1 contract §1.2). It is a pure function: no I/O, no model, nothing logged.

Nothing is ever invented. Every value is a piece of document text, with the page, element and the
line (or table row) it came from. A field that is not found is ``status: "missing"`` with no values.
Normalised forms are only given when they are certain: an ambiguous date such as 03/04/2024 keeps
``normalized: null``.

How values are found:
- label/value lines: "Label: value", "Label value" at the start of a line (only for kinds whose value
  can be recognised, such as dates and amounts), and table rows with two filled cells (label, value).
  Labels are matched case-insensitively against English and Malay synonyms (``SYNONYMS``).
- patterns: dates, amounts with a currency, e-mail addresses, phone numbers, MyKad numbers,
  organisation names (company suffixes, universities...), Malaysian addresses (postcode + state).
- line items: a table whose header has a description column and at least one numeric column.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Iterable, Mapping

from ..exports.common import element_text, parse_latex_table, reviewed_result
from .catalogue import (
    CATEGORIES,
    CATEGORY_FIELDS,
    FIELDS,
    LINE_ITEM_CATEGORIES,
    LINE_ITEM_COLUMNS,
    clean_custom_fields,
    custom_key,
)
from .forms import checkboxes as find_checkboxes
from .forms import form_fields as find_form_fields
from .model import MAX_EVIDENCE_CHARS, MAX_VALUE_CHARS, MAX_VALUES

VERSION = 1
MAX_LINE_ITEM_ROWS = 500
# Categories whose key information includes every labelled line of the form (forms.form_fields).
FORM_FIELD_CATEGORIES = frozenset({"application_form", "government_form", "general"})

# ── Label synonyms (English and Malay), best first ─────────────────────────────

SYNONYMS: dict[str, tuple[str, ...]] = {
    "names": ("full name", "name", "nama penuh", "nama"),
    "organisations": (
        "company name", "company", "organisation", "organization", "nama syarikat", "syarikat", "organisasi",
    ),
    "addresses": ("address", "alamat"),
    "reference_numbers": ("reference no", "reference number", "reference", "ref no", "ref", "no. rujukan",
                          "nombor rujukan", "rujukan"),
    "emails": ("email address", "email", "e-mail", "alamat e-mel", "e-mel", "emel"),
    "phone_numbers": ("phone", "telephone", "tel", "mobile", "no. telefon", "nombor telefon", "telefon"),
    "invoice_number": (
        "invoice no", "invoice number", "invoice #", "invoice num", "inv no", "no. invois", "nombor invois",
        "no invois",
    ),
    "invoice_date": ("invoice date", "date of invoice", "tarikh invois", "date", "tarikh"),
    "due_date": ("payment due date", "due date", "payment due", "tarikh akhir bayaran", "tarikh akhir pembayaran",
                 "tarikh akhir", "due"),
    "supplier_name": ("supplier name", "supplier", "vendor", "seller", "sold by", "nama pembekal", "pembekal",
                      "penjual"),
    "customer_name": ("customer name", "customer", "bill to", "billed to", "sold to", "client", "nama pelanggan",
                      "pelanggan", "bil kepada", "kepada"),
    "subtotal": ("subtotal", "sub total", "sub-total", "jumlah kecil", "jumlah sebelum cukai"),
    "tax": ("sales and service tax", "service tax", "sales tax", "tax amount", "tax", "sst", "gst",
            "cukai perkhidmatan", "cukai jualan", "cukai"),
    "total_amount": (
        "grand total", "total amount due", "total amount", "total due", "amount due", "total payable",
        "jumlah besar", "jumlah perlu dibayar", "jumlah keseluruhan", "jumlah bayaran", "total", "jumlah",
    ),
    "currency": ("currency", "mata wang"),
    "merchant": ("merchant", "store", "shop name", "peniaga"),
    "date": ("transaction date", "date/time", "date", "tarikh transaksi", "tarikh"),
    "receipt_number": ("receipt no", "receipt number", "receipt #", "no. resit", "nombor resit", "no resit",
                       "bill no", "transaction no", "trans no", "no. transaksi", "no. bil"),
    "payment_method": ("payment method", "payment mode", "paid by", "kaedah pembayaran", "cara bayaran",
                       "cara pembayaran"),
    "po_number": ("purchase order no", "purchase order number", "po no", "po number", "p.o. no", "po #",
                  "order no", "order number", "no. pesanan belian", "nombor pesanan belian", "no. pesanan",
                  "nombor pesanan"),
    "po_date": ("order date", "po date", "purchase order date", "tarikh pesanan", "date", "tarikh"),
    "buyer_name": ("buyer", "purchaser", "ordered by", "pembeli"),
    "delivery_date": ("delivery date", "deliver by", "tarikh penghantaran", "tarikh hantar"),
    "account_name": ("account name", "account holder", "nama akaun", "pemegang akaun", "name", "nama"),
    "account_number": ("account no", "account number", "acc no", "a/c no", "no. akaun", "nombor akaun", "no akaun"),
    "statement_period": ("statement period", "period", "tempoh penyata", "tempoh"),
    "statement_date": ("statement date", "tarikh penyata", "date", "tarikh"),
    "opening_balance": ("opening balance", "balance b/f", "balance brought forward", "baki awal",
                        "baki permulaan", "baki dibawa ke hadapan"),
    "closing_balance": ("closing balance", "ending balance", "balance c/f", "baki akhir", "baki penutup"),
    "applicant_name": ("applicant name", "full name", "name of applicant", "name", "nama pemohon", "nama penuh",
                       "nama", "applicant", "pemohon"),
    "id_number": ("identity card number", "identity card no", "ic number", "ic no", "i/c no", "nric no", "nric",
                  "mykad no", "mykad", "no. kad pengenalan", "nombor kad pengenalan", "no. k/p", "no. kp", "no kp",
                  "kad pengenalan"),
    "address": ("home address", "mailing address", "address", "alamat rumah", "alamat surat-menyurat",
                "alamat tetap", "alamat"),
    "contact_number": ("contact number", "contact no", "phone number", "phone no", "phone", "telephone", "tel no",
                       "tel", "mobile no", "mobile", "h/p", "no. telefon", "nombor telefon", "no. tel", "telefon"),
    "email": ("email address", "email", "e-mail", "alamat e-mel", "e-mel", "emel"),
    "reference_number": ("reference no", "reference number", "ref no", "reference", "ref", "application no",
                         "file no", "no. rujukan", "nombor rujukan", "rujukan", "no. permohonan", "no. fail"),
    "application_date": ("application date", "date of application", "tarikh permohonan", "date", "tarikh"),
}

# In the general category every list also takes the labelled values of fields of its kind.
GENERAL_LIST_OF_KIND = {
    "name": "names",
    "organisation": "organisations",
    "date": "dates",
    "reference": "reference_numbers",
    "address": "addresses",
    "amount": "monetary_amounts",
    "email": "emails",
    "phone": "phone_numbers",
}

# Fields that may fall back to a pattern found anywhere when no label names them.
_ORGANISATION_FALLBACK = {"supplier_name", "merchant", "buyer_name"}
_FIRST_PATTERN_FALLBACK = {
    "date": "date",
    "contact_number": "phone",
    "email": "email",
    "id_number": "id_number",
    "address": "address",
}

# ── Patterns ──────────────────────────────────────────────────────────────────

_MONTHS = {
    "january": 1, "januari": 1, "jan": 1,
    "february": 2, "februari": 2, "feb": 2,
    "march": 3, "mac": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5, "mei": 5,
    "june": 6, "jun": 6,
    "july": 7, "julai": 7, "jul": 7,
    "august": 8, "ogos": 8, "aug": 8, "ogo": 8,
    "september": 9, "sept": 9, "sep": 9,
    "october": 10, "oktober": 10, "oct": 10, "okt": 10,
    "november": 11, "nov": 11,
    "december": 12, "disember": 12, "dec": 12, "dis": 12,
}
_MONTH = "(?:" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?"
_DATE_PATTERNS = (
    ("iso", re.compile(r"(?<![\d/.\-])(\d{4})-(\d{1,2})-(\d{1,2})(?![\d/\-])")),
    ("numeric", re.compile(r"(?<![\d/.\-])(\d{1,2})([/.\-])(\d{1,2})\2(\d{4}|\d{2})(?![\d/\-]|\.\d)")),
    ("day_month", re.compile(r"(?<![\w])(\d{1,2})(?:st|nd|rd|th)?\s+(" + _MONTH + r")\s*,?\s+(\d{4})(?!\d)", re.I)),
    ("month_day", re.compile(r"(?<![\w])(" + _MONTH + r")\s+(\d{1,2})(?:st|nd|rd|th)?\s*,?\s+(\d{4})(?!\d)", re.I)),
)

_CURRENCIES = {"rm": "MYR", "myr": "MYR", "usd": "USD", "us$": "USD", "sgd": "SGD", "s$": "SGD", "eur": "EUR",
               "€": "EUR", "£": "GBP", "gbp": "GBP", "$": None}
_CURRENCY = r"(?:US\$|S\$|RM|MYR|USD|SGD|EUR|GBP|€|£|\$)"
_NUMBER = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?"
_AMOUNT_WITH_CURRENCY = re.compile(
    r"(?<![A-Za-z])(" + _CURRENCY + r")\s?(" + _NUMBER + r")(?![\d,]*\d)(?!\.\d)(?!\s*%)", re.I
)
_AMOUNT_CURRENCY_AFTER = re.compile(
    r"(?<![\w.,])(" + _NUMBER + r")\s?(MYR|USD|SGD|EUR|GBP|RM)(?![A-Za-z])", re.I
)
_BARE_DECIMAL = re.compile(r"(?<![\w.,/\-])(-?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2})(?![\d%/])(?!\s*%)")
_BARE_NUMBER = re.compile(r"(?<![\w.,/\-])(" + _NUMBER + r")(?![\d%/])(?!\s*%)")

_EMAIL = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?![\w-])")
_MYKAD = re.compile(r"(?<!\d)\d{6}-\d{2}-\d{4}(?!\d)")
_PHONE = re.compile(
    r"(?<![\w+])(?:"
    r"\+\d{1,3}[\s-]?\(?\d{1,4}\)?(?:[\s-]?\d{2,4}){2,4}"  # international
    r"|0\d{1,2}[\s-]?\d{3,4}[\s-]?\d{4}"  # Malaysian mobile (01x) and landline (0x)
    r")(?!\d)"
)
_REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-/._#]*")

_ORG_SUFFIX = (
    r"Sdn\.?\s*Bhd\.?|Berhad|Bhd\.?|Ltd\.?|Limited|Inc\.?|LLC|PLC|Corporation|Corp\.?|Co\.\s*Ltd\.?|"
    r"Enterprise|Trading|Holdings"
)
_ORG_BY_SUFFIX = re.compile(
    # "Contoh Holdings Berhad": once a suffix is found, the suffixes right after it belong to the name.
    r"(?<![\w&])((?:[A-Z0-9][\w&'.\-]*\s+){1,7}?(?:" + _ORG_SUFFIX + r")(?:\s+(?:" + _ORG_SUFFIX + r"))*)(?![\w])"
)
_ORG_BY_PREFIX = re.compile(
    r"(?<![\w])((?:Universiti|University|Kolej|College|Sekolah|School|Jabatan|Department|Kementerian|Ministry|"
    r"Majlis|Lembaga|Institut|Institute|Hospital|Bank)(?:\s+(?:[A-Z][\w&'\-]*|of|dan|and|the)){1,7})"
)
_STATES = (
    r"Johor|Kedah|Kelantan|Melaka|Malacca|Negeri Sembilan|Pahang|Perak|Perlis|Pulau Pinang|Penang|Sabah|Sarawak|"
    r"Selangor|Terengganu|Kuala Lumpur|Putrajaya|Labuan|Wilayah Persekutuan"
)
_POSTCODE_STATE = re.compile(r"(?<!\d)\d{5}(?!\d)[^\n]{0,60}?(?:" + _STATES + r")", re.I)
_ADDRESS_LINE = re.compile(
    r"^\s*(?:No\.?\s*\d|\d|Lot\b|Unit\b|Blok\b|Block\b|Tingkat\b|Level\b|Aras\b)|"
    r"\b(?:Jalan|Jln\.?|Lorong|Lrg\.?|Taman|Tmn\.?|Persiaran|Lebuh|Lebuhraya|Kampung|Kg\.?|Street|St\.|Road|Rd\.|"
    r"Avenue|Ave\.|Bandar|Seksyen|Section)\b",
    re.I,
)
_PAYMENT_METHODS = re.compile(
    r"^\s*(cash|tunai|credit card|debit card|kad kredit|kad debit|visa|mastercard|master card|amex|e-wallet|"
    r"ewallet|touch ?'?n ?go|tng|grabpay|boost|duitnow(?: qr)?|fpx|online banking|perbankan dalam talian|"
    r"cheque|cek|bank transfer|pindahan bank)(?![\w])",
    re.I,
)
_LEADING_NUMBERING = re.compile(r"^\s*(?:(?:\d{1,2}|[a-z])[.)]\s+|[•\-–*]\s+)", re.I)
_COLON = re.compile(r"^\s*(?:\([^)]{0,30}\))?\s*[:：]\s*")
_QUALIFIER = re.compile(r"^\s*\([^)]{0,30}\)\s*")

# Line-item table headers, best first.
_LINE_ITEM_HEADERS: dict[str, tuple[str, ...]] = {
    "amount": ("line total", "amount", "amaun", "jumlah harga", "jumlah", "total", "subtotal"),
    "unit_price": ("unit price", "price per unit", "u/price", "harga seunit", "harga unit", "harga/unit", "rate",
                   "unit cost", "price", "harga"),
    "quantity": ("quantity", "qty", "kuantiti", "kuantiti/unit", "bil. unit", "units"),
    "description": ("description", "keterangan", "butiran", "perkara", "particulars", "product", "produk", "items",
                    "item", "barang"),
}
_LINE_ITEM_MATCH_ORDER = ("amount", "unit_price", "quantity", "description")
_SUMMARY_ROW = re.compile(
    r"^\s*(?:sub\s*-?\s*total|grand total|total|jumlah|tax|sst|gst|cukai|discount|diskaun|rounding|"
    r"pembundaran|amount due|balance)\b",
    re.I,
)


# ── Document text as lines ────────────────────────────────────────────────────


@dataclass
class _Line:
    page: int
    element: int
    text: str  # what labels and patterns are matched against
    evidence: str  # what is shown as the source (a line of text, a table cell or a table row)
    labelled_row: bool = False  # a two-cell table row ("label: value" made from the cells)
    next: "_Line | None" = None  # the next line of the same text element


@dataclass
class _Document:
    lines: list[_Line]
    tables: list[tuple[int, int, list[list[str]], int]]  # (page, number, rows, header rows)


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _read_document(job: Mapping[str, Any], result: Mapping[str, Any] | None = None) -> _Document:
    result = reviewed_result(job) if result is None else result
    lines: list[_Line] = []
    tables: list[tuple[int, int, list[list[str]], int]] = []
    table_number = 0
    for page in result.get("pages") or []:
        page_number = page.get("page_number") if isinstance(page.get("page_number"), int) else 0
        for index, element in enumerate(page.get("elements") or []):
            kind = element.get("type")
            if kind in ("Picture", "Formula"):
                continue  # descriptions are generated, not document text; formulas hold no fields
            text = element_text(element)
            if kind == "Table":
                table_number += 1  # numbered over every Table element, like the exports
                parsed = parse_latex_table(text) if text.strip() else None
                if parsed is None:
                    continue
                rows = [[cell.strip() for cell in row] for row in parsed.rows]
                tables.append((page_number, table_number, rows, parsed.header_rows()))
                for row in rows:
                    filled = [cell for cell in row if cell]
                    if len(filled) == 2:
                        lines.append(_Line(page_number, index, f"{filled[0]}: {filled[1]}",
                                           f"{filled[0]} | {filled[1]}", labelled_row=True))
                    for cell in filled:
                        lines.append(_Line(page_number, index, cell, cell))
                continue
            previous: _Line | None = None
            for raw in text.split("\n"):
                stripped = raw.strip()
                if not stripped:
                    continue
                line = _Line(page_number, index, stripped, stripped)
                if previous is not None:
                    previous.next = line
                previous = line
                lines.append(line)
    return _Document(lines, tables)


# ── Values ────────────────────────────────────────────────────────────────────


def _value(line: _Line, text: str, normalized: str | None) -> dict:
    return {
        "value": _clip(text, MAX_VALUE_CHARS),
        "normalized": None if normalized is None else _clip(normalized, MAX_VALUE_CHARS),
        "page": line.page,
        "element": line.element,
        "evidence": _clip(line.evidence, MAX_EVIDENCE_CHARS) or None,
        "source": "document",
    }


def _iso(year: int, month: int, day: int) -> str | None:
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _find_dates(text: str) -> list[tuple[int, int, str, str | None]]:
    """(start, end, text, ISO date or None when ambiguous) for every date in ``text``."""
    found: list[tuple[int, int, str, str | None]] = []
    taken: list[tuple[int, int]] = []
    for kind, pattern in _DATE_PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span()
            if any(start < b and a < end for a, b in taken):
                continue
            normalized: str | None = None
            valid = True
            if kind == "iso":
                normalized = _iso(int(match.group(1)), int(match.group(2)), int(match.group(3)))
                valid = normalized is not None
            elif kind == "numeric":
                first, second, year_text = int(match.group(1)), int(match.group(3)), match.group(4)
                if not (1 <= first <= 31 and 1 <= second <= 31) or (first > 12 and second > 12):
                    valid = False
                elif len(year_text) == 4:
                    year = int(year_text)
                    if first > 12:  # 15/03/2024: day/month
                        normalized = _iso(year, second, first)
                    elif second > 12:  # 03/15/2024: month/day
                        normalized = _iso(year, first, second)
                    elif first == second:  # 05/05/2024 reads the same both ways
                        normalized = _iso(year, first, first)
                    else:  # 03/04/2024: either could be the month; never guessed
                        normalized = None
                    if (first > 12 or second > 12 or first == second) and normalized is None:
                        valid = False  # 31/02/2024 is not a date
                # a two-digit year stays text only: its century would be a guess
            else:
                if kind == "day_month":
                    day, month_name, year = int(match.group(1)), match.group(2), int(match.group(3))
                else:
                    month_name, day, year = match.group(1), int(match.group(2)), int(match.group(3))
                month = _MONTHS.get(month_name.rstrip(".").casefold())
                normalized = _iso(year, month, day) if month else None
                valid = normalized is not None
            if valid:
                taken.append((start, end))
                found.append((start, end, match.group(0), normalized))
    return sorted(found)


def find_dates(text: str) -> list[tuple[int, int, str, str | None]]:
    """Public view of the date detector (used by document comparison): (start, end, text, ISO date
    or None when ambiguous) for every date in ``text``."""
    return _find_dates(text)


def _plain_decimal(number: str) -> str:
    return number.replace(",", "")


def _find_amounts(text: str, *, bare: bool = False) -> list[tuple[int, int, str, str, str | None]]:
    """(start, end, text, plain decimal, currency token) for amounts with a currency; with ``bare``
    also plain numbers with two decimals (e.g. in a "Total: 1,250.00" line)."""
    found: list[tuple[int, int, str, str, str | None]] = []
    for match in _AMOUNT_WITH_CURRENCY.finditer(text):
        found.append((match.start(), match.end(), match.group(0), _plain_decimal(match.group(2)), match.group(1)))
    for match in _AMOUNT_CURRENCY_AFTER.finditer(text):
        if not any(match.start() < b and a < match.end() for a, b, *_ in found):
            found.append((match.start(), match.end(), match.group(0), _plain_decimal(match.group(1)), match.group(2)))
    if bare:
        dates = [(a, b) for a, b, *_ in _find_dates(text)]
        for match in _BARE_DECIMAL.finditer(text):
            span = match.span(1)
            if any(span[0] < b and a < span[1] for a, b in dates + [(f[0], f[1]) for f in found]):
                continue
            found.append((span[0], span[1], match.group(1), _plain_decimal(match.group(1)), None))
    return sorted(found)


def _find_phones(text: str) -> list[tuple[int, int, str, str]]:
    blocked = [m.span() for m in _MYKAD.finditer(text)] + [(a, b) for a, b, *_ in _find_dates(text)]
    blocked += [m.span() for m in _EMAIL.finditer(text)]
    found = []
    for match in _PHONE.finditer(text):
        start, end = match.span()
        if any(start < b and a < end for a, b in blocked):
            continue
        digits = re.sub(r"\D", "", match.group(0))
        if not 9 <= len(digits) <= 15:
            continue
        normalized = ("+" if match.group(0).startswith("+") else "") + digits
        found.append((start, end, match.group(0), normalized))
    return found


def _find_organisations(text: str) -> list[str]:
    names: list[str] = []
    for pattern in (_ORG_BY_SUFFIX, _ORG_BY_PREFIX):
        for match in pattern.finditer(text):
            name = re.sub(r"(?:\s+(?:of|dan|and|the))+$", "", match.group(1).strip(" ,;:"))
            if len(name.split()) < 2:
                continue
            if not any(name in other or other in name for other in names):
                names.append(name)
    return names


def _currency_code(token: str | None) -> str | None:
    if not token:
        return None
    return _CURRENCIES.get(token.casefold())


# ── Label matching ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Label:
    key: str
    kind: str
    pattern: re.Pattern
    length: int
    priority: int  # position in the field's synonym list (0 = best)


def _label_pattern(synonym: str) -> re.Pattern:
    words = [re.escape(word) for word in synonym.split()]
    body = r"\s*".join(words)
    # A label ends at a word boundary ("Total" is not the start of "Totally").
    tail = r"(?![\w])" if synonym[-1].isalnum() else ""
    return re.compile(r"^" + body + tail, re.I)


def _labels_for(keys: Iterable[str], custom: list[str]) -> list[_Label]:
    labels: list[_Label] = []
    for key in keys:
        definition = FIELDS[key]
        for priority, synonym in enumerate(SYNONYMS.get(key, ())):
            labels.append(_Label(key, definition.kind, _label_pattern(synonym), len(synonym), priority))
    for position, text in enumerate(custom, start=1):
        labels.append(_Label(custom_key(position), "custom", _label_pattern(text), len(text), 0))
    return labels


@dataclass
class _Candidate:
    value: dict
    priority: int
    order: int


def _value_from(line: _Line, kind: str, rest: str, colon: bool) -> tuple[str, str | None] | None:
    """The value a labelled line gives for a field of ``kind`` (its text, normalised form), or None.

    Without a colon ("Total RM 10.00") only values that can be recognised are taken, so a heading
    such as "Tax invoice" or "Date of birth" never becomes a value."""
    rest = rest.strip()
    if not rest:
        return None
    if kind == "date":
        dates = _find_dates(rest)
        if not dates or (not colon and dates[0][0] != 0):
            return None
        return dates[0][2], dates[0][3]
    if kind == "amount":
        amounts = _find_amounts(rest, bare=True)
        if not colon:
            amounts = [a for a in amounts if a[4] is not None or a[0] == 0]
        if not amounts:
            if colon:
                match = _BARE_NUMBER.match(rest)
                if match:
                    return match.group(1), _plain_decimal(match.group(1))
            return None
        return amounts[0][2], amounts[0][3]
    if kind == "email":
        match = _EMAIL.search(rest)
        return (match.group(0), match.group(0).casefold()) if match else None
    if kind == "phone":
        phones = _find_phones(rest)
        return (phones[0][2], phones[0][3]) if phones else None
    if kind == "id_number":
        match = _MYKAD.search(rest)
        if match:
            return match.group(0), match.group(0)
        if colon:
            token = _REFERENCE.match(rest)
            if token and re.search(r"\d", token.group(0)):
                return token.group(0).rstrip("."), token.group(0).rstrip(".")
        return None
    if kind == "reference":
        token = _REFERENCE.match(rest.lstrip("#:. "))
        if not token:
            return None
        text = token.group(0).rstrip(".,")
        if not re.search(r"\d", text):
            return None
        return text, text
    if kind == "currency":
        match = re.match(_CURRENCY + r"(?![A-Za-z])", rest, re.I)
        if not match:
            return None
        return match.group(0), _currency_code(match.group(0))
    # text, name, organisation, address and custom fields: anything after a colon
    if not colon:
        return None
    return rest, None


def _address_continuation(line: _Line, first: str) -> str:
    """An address written over several lines: the labelled line, then following address-like
    lines of the same element, up to and including the one with the postcode."""
    parts = [first]
    if _POSTCODE_STATE.search(first):
        return first
    current = line.next
    while current is not None and len(parts) < 5:
        if _COLON.search(current.text) or ":" in current.text:
            break
        if not (_ADDRESS_LINE.search(current.text) or _POSTCODE_STATE.search(current.text)):
            break
        parts.append(current.text)
        if _POSTCODE_STATE.search(current.text):
            break
        current = current.next
    return "\n".join(parts)


def _labelled_values(doc: _Document, labels: list[_Label]) -> dict[str, list[_Candidate]]:
    """Every labelled value in the document, per field key, in document order."""
    out: dict[str, list[_Candidate]] = {}
    for order, line in enumerate(doc.lines):
        text = _LEADING_NUMBERING.sub("", line.text, count=1)
        matches = [(label, label.pattern.match(text)) for label in labels]
        matches = [(label, match) for label, match in matches if match]
        if not matches:
            continue
        builtin = [(label, match) for label, match in matches if label.kind != "custom"]
        custom = [(label, match) for label, match in matches if label.kind == "custom"]
        chosen: list[tuple[_Label, re.Match]] = []
        if builtin:
            longest = max(label.length for label, _ in builtin)
            chosen += [(label, match) for label, match in builtin if label.length == longest]
        chosen += custom
        for label, match in chosen:
            rest = text[match.end():]
            colon_match = _COLON.match(rest)
            colon = colon_match is not None
            if colon:
                rest = rest[colon_match.end():]
            else:
                rest = _QUALIFIER.sub("", rest, count=1).lstrip("-–#. ")
            evidence_line = line
            if colon and not rest.strip() and line.next is not None and not line.labelled_row:
                # "Bill to:" with the value on the next line.
                if ":" not in line.next.text and label.kind not in ("amount",):
                    evidence_line = _Line(line.page, line.element, line.next.text,
                                          f"{line.evidence}\n{line.next.evidence}", next=line.next.next)
                    rest = line.next.text
            kind = "text" if label.kind == "custom" else label.kind
            found = _value_from(evidence_line, kind, rest, colon)
            if found is None:
                continue
            value_text, normalized = found
            if kind == "address":
                value_text = _address_continuation(evidence_line, value_text)
                if value_text != found[0]:
                    evidence_line = _Line(line.page, line.element, value_text,
                                          (line.evidence if evidence_line is line else evidence_line.evidence)
                                          + value_text[len(found[0]):])
            value = _value(evidence_line, value_text, normalized)
            out.setdefault(label.key, []).append(_Candidate(value, label.priority, order))
    return out


# ── Pattern detections (anywhere in the document) ─────────────────────────────


def _detect(doc: _Document) -> dict[str, list[dict]]:
    """Values found by pattern alone, per pattern kind, in document order (duplicates included)."""
    out: dict[str, list[dict]] = {k: [] for k in ("date", "amount", "email", "phone", "id_number",
                                                   "organisation", "address", "payment")}
    for line in doc.lines:
        if line.labelled_row:
            continue  # its cells are lines of their own
        text = line.text
        for _a, _b, found, normalized in _find_dates(text):
            out["date"].append(_value(line, found, normalized))
        for _a, _b, found, number, _currency in _find_amounts(text):
            out["amount"].append(_value(line, found, number))
        for match in _EMAIL.finditer(text):
            out["email"].append(_value(line, match.group(0), match.group(0).casefold()))
        for _a, _b, found, normalized in _find_phones(text):
            out["phone"].append(_value(line, found, normalized))
        for match in _MYKAD.finditer(text):
            out["id_number"].append(_value(line, match.group(0), match.group(0)))
        for name in _find_organisations(text):
            out["organisation"].append(_value(line, name, None))
        if _POSTCODE_STATE.search(text):
            out["address"].append(_address_lines_before(line, doc))
        payment = _PAYMENT_METHODS.match(text)
        if payment:
            out["payment"].append(_value(line, payment.group(1), None))
    return out


def _address_lines_before(line: _Line, doc: _Document) -> dict:
    """The postcode line and the address lines just before it in the same element."""
    same = [other for other in doc.lines if other.page == line.page and other.element == line.element
            and not other.labelled_row]
    position = next(i for i, other in enumerate(same) if other is line)
    parts = [line.text]
    i = position - 1
    while i >= 0 and len(parts) < 4:
        text = same[i].text
        if ":" in text or not _ADDRESS_LINE.search(text):
            break
        parts.insert(0, text)
        i -= 1
    joined = "\n".join(parts)
    return _value(_Line(line.page, line.element, joined, joined), joined, None)


# ── Line items ────────────────────────────────────────────────────────────────


def _header_column(cell: str, key: str) -> int | None:
    text = " ".join(cell.casefold().split())
    text = re.sub(r"\(.*?\)", "", text).strip(" .:")
    for priority, synonym in enumerate(_LINE_ITEM_HEADERS[key]):
        if text == synonym or re.match(re.escape(synonym) + r"(?![\w])", text):
            return priority
    return None


def _line_items(doc: _Document) -> dict | None:
    rows_out: list[dict] = []
    for page, number, rows, header_rows in doc.tables:
        if len(rows) <= header_rows:
            continue
        header = [" ".join(rows[r][c] for r in range(header_rows) if rows[r][c]) for c in range(len(rows[0]))]
        columns: dict[str, int] = {}
        for key in _LINE_ITEM_MATCH_ORDER:
            best: tuple[int, int] | None = None
            for c, cell in enumerate(header):
                if c in columns.values():
                    continue
                priority = _header_column(cell, key)
                if priority is not None and (best is None or priority < best[0]):
                    best = (priority, c)
            if best is not None:
                columns[key] = best[1]
        if "description" not in columns or not ({"quantity", "unit_price", "amount"} & columns.keys()):
            continue
        for row in rows[header_rows:]:
            if not any(row):
                continue
            description = row[columns["description"]]
            if not description or _SUMMARY_ROW.match(description):
                continue  # subtotal, tax and total rows are fields, not items
            entry: dict = {}
            for key in LINE_ITEM_COLUMNS:
                index = columns.get(key)
                cell = row[index] if index is not None and index < len(row) else ""
                entry[key] = _clip(cell, MAX_VALUE_CHARS) if cell else None
            entry["page"] = page
            entry["table"] = number
            rows_out.append(entry)
            if len(rows_out) >= MAX_LINE_ITEM_ROWS:
                break
    if not rows_out:
        return None
    return {"columns": list(LINE_ITEM_COLUMNS), "rows": rows_out, "source": "document"}


# ── Putting it together ───────────────────────────────────────────────────────


def _dedupe(values: Iterable[dict], limit: int = MAX_VALUES, *, contained: bool = False) -> list[dict]:
    """Each value once (by its normalised form or text, ignoring case and spacing). With
    ``contained`` a value that is part of a longer one from the same element (one line of a whole
    address) is dropped too."""
    out: list[dict] = []
    seen: set[str] = set()
    for value in values:
        key = " ".join((value.get("normalized") or value["value"]).casefold().split())
        if key in seen:
            continue
        place = (value["page"], value["element"])
        text = value["value"]
        if not contained:
            seen.add(key)
            out.append(value)
            if len(out) >= limit:
                break
            continue
        if any((v["page"], v["element"]) == place and text in v["value"] for v in out):
            continue
        longer = [i for i, v in enumerate(out) if (v["page"], v["element"]) == place and v["value"] in text]
        if longer:
            out[longer[0]] = value
            for i in reversed(longer[1:]):
                del out[i]
            seen.add(key)
            continue
        seen.add(key)
        out.append(value)
        if len(out) >= limit:
            break
    return out


def _best(candidates: list[_Candidate]) -> dict | None:
    if not candidates:
        return None
    return min(candidates, key=lambda c: (c.priority, c.order)).value


def _in_document_order(values: Iterable[dict]) -> list[dict]:
    return sorted(values, key=lambda v: (v["page"] if v["page"] is not None else 0,
                                         v["element"] if v["element"] is not None else 0))


def _item(key: str, label: str, kind: str, multiple: bool, values: list[dict]) -> dict:
    values = values[:MAX_VALUES] if multiple else values[:1]
    return {
        "key": key,
        "label": label,
        "kind": kind,
        "multiple": multiple,
        "status": "found" if values else "missing",
        "values": values,
    }


def _general_lists(doc: _Document, detected: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """The general category's lists: pattern detections plus labelled values of every field kind."""
    keys = [key for key in FIELDS if FIELDS[key].kind in GENERAL_LIST_OF_KIND]
    labelled = _labelled_values(doc, _labels_for(keys, []))
    lists: dict[str, list[dict]] = {name: [] for name in GENERAL_LIST_OF_KIND.values()}
    for key, candidates in labelled.items():
        target = GENERAL_LIST_OF_KIND.get(FIELDS[key].kind)
        if target:
            lists[target].extend(c.value for c in candidates)
    lists["dates"].extend(detected["date"])
    lists["monetary_amounts"].extend(detected["amount"])
    lists["emails"].extend(detected["email"])
    lists["phone_numbers"].extend(detected["phone"])
    lists["organisations"].extend(detected["organisation"])
    lists["addresses"].extend(detected["address"])
    return {
        name: _dedupe(_in_document_order(values), contained=name in ("addresses", "organisations"))
        for name, values in lists.items()
    }


def extract_fields(
    job: Mapping[str, Any], category: str, custom_fields: list[str] | None, *, now: datetime | None = None
) -> dict:
    """The key information of a finished job (the stored ``job["fields"]`` shape).

    Raises ValueError for an unknown category or invalid custom fields (the routes validate first)."""
    if category not in CATEGORIES:
        raise ValueError("unknown category")
    custom = clean_custom_fields(custom_fields)
    result = reviewed_result(job)
    doc = _read_document(job, result)
    detected = _detect(doc)
    boxes = find_checkboxes(result)
    keys = CATEGORY_FIELDS[category]

    items: list[dict] = []
    if category == "general":
        lists = _general_lists(doc, detected)
        for key in keys:
            definition = FIELDS[key]
            items.append(_item(key, definition.en, definition.kind, True, lists.get(key, [])))
    else:
        labelled = _labelled_values(doc, _labels_for(keys, []))
        used: set[tuple] = set()
        chosen: dict[str, list[dict]] = {}
        for key in keys:
            definition = FIELDS[key]
            if definition.multiple:
                continue
            value = _best(labelled.get(key, []))
            if value is None:
                value = _fallback(key, detected)
            chosen[key] = [value] if value else []
            if value:
                used.add((value["page"], value["element"], value["value"]))
        if "currency" in keys and not chosen.get("currency"):
            chosen["currency"] = _currency_from_amounts(doc, chosen)
        for key in keys:
            definition = FIELDS[key]
            if definition.multiple:
                if definition.kind == "date":
                    values = [v for v in detected["date"] if (v["page"], v["element"], v["value"]) not in used]
                elif definition.kind == "amount":
                    values = detected["amount"]
                elif key == "selected_answers":
                    values = _selected_answers(boxes)
                else:
                    values = []
                items.append(_item(key, definition.en, definition.kind, True, _dedupe(values)))
            else:
                items.append(_item(key, definition.en, definition.kind, False, chosen.get(key, [])))

    if custom:
        labelled_custom = _labelled_values(doc, _labels_for((), custom))
        for position, label in enumerate(custom, start=1):
            key = custom_key(position)
            value = _best(labelled_custom.get(key, []))
            items.append(_item(key, label, "text", False, [value] if value else []))

    moment = now or datetime.now(timezone.utc)
    return {
        "version": VERSION,
        "category": category,
        "custom_fields": custom,
        "extracted_at": moment.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "method": "rules",
        "items": items,
        "line_items": _line_items(doc) if category in LINE_ITEM_CATEGORIES else None,
        # Priority 2 (additive; older stored fields have neither key, which reads as null).
        "form_fields": find_form_fields(result) if category in FORM_FIELD_CATEGORIES else None,
        "checkboxes": boxes or None,
    }


def _selected_answers(boxes: list[dict]) -> list[dict]:
    """The labels of the ticked checkboxes ("[x] Student" -> "Student"), as read from the text."""
    values = []
    for box in boxes:
        if box["checked"]:
            line = _Line(box["page"], box["element"], box["evidence"], box["evidence"])
            values.append(_value(line, box["label"], None))
    return values


def _fallback(key: str, detected: dict[str, list[dict]]) -> dict | None:
    """A value found by pattern alone, for fields whose label is often left out."""
    if key in _ORGANISATION_FALLBACK:
        return detected["organisation"][0] if detected["organisation"] else None
    if key == "payment_method":
        return detected["payment"][0] if detected["payment"] else None
    kind = _FIRST_PATTERN_FALLBACK.get(key)
    if kind and detected.get(kind):
        return detected[kind][0]
    return None


def _currency_from_amounts(doc: _Document, chosen: Mapping[str, list[dict]]) -> list[dict]:
    """The currency written with the total (or else with the first amount that has one)."""
    preferred = [v for key in ("total_amount", "closing_balance", "subtotal") for v in chosen.get(key, [])]
    for value in preferred:
        for _a, _b, _text, _number, token in _find_amounts(value["value"]):
            if token:
                line = _Line(value["page"], value["element"], value["evidence"] or "", value["evidence"] or "")
                return [_value(line, token, _currency_code(token))]
    for line in doc.lines:
        if line.labelled_row:
            continue
        for _a, _b, _text, _number, token in _find_amounts(line.text):
            if token:
                return [_value(line, token, _currency_code(token))]
    return []
