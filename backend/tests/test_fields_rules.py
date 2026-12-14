"""Key information rules (services/fields/rules.py): deterministic, never invented, English and Malay.

All documents here are synthetic (made-up businesses and people)."""

from __future__ import annotations

import copy
from datetime import datetime, timezone

import pytest

from app.services.exports.common import parse_latex_table
from app.services.fields import CATEGORIES, CATEGORY_FIELDS, FIELDS, reviewed_fields
from app.services.fields.rules import extract_fields

from .fakes.ocr_service import load_fixture_json

NOW = datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc)


def element(kind: str, text: str) -> dict:
    return {
        "type": kind, "text": text, "bbox": {"xmin": 0.1, "ymin": 0.1, "xmax": 0.9, "ymax": 0.2},
        "description": "", "confidence": None, "image_url": None, "ocr_source": "nemotron-parse",
        "raw_type": None, "truncated": False,
    }


def job_of(*pages: list[tuple[str, str]], corrections: dict | None = None) -> dict:
    return {
        "result": {
            "pages": [
                {"page_number": n, "elements": [element(kind, text) for kind, text in page]}
                for n, page in enumerate(pages)
            ]
        },
        "corrections": corrections or {},
    }


def text_job(text: str) -> dict:
    return job_of([("Text", text)])


def extract(job: dict, category: str, custom: list[str] | None = None) -> dict:
    return extract_fields(job, category, custom or [], now=NOW)


def found(fields: dict) -> dict[str, list[str]]:
    return {item["key"]: [v["value"] for v in item["values"]] for item in fields["items"]}


def normalized(fields: dict, key: str) -> list[str | None]:
    item = next(i for i in fields["items"] if i["key"] == key)
    return [v["normalized"] for v in item["values"]]


def document_texts(job: dict) -> list[str]:
    """Every piece of text the document has: element texts and table cells (with the user's corrections)."""
    texts = []
    corrections = job.get("corrections") or {}
    for page in job["result"]["pages"]:
        for index, el in enumerate(page["elements"]):
            text = corrections.get(f"{page['page_number']}:{index}", el["text"])
            texts.append(text)
            if el["type"] == "Table":
                parsed = parse_latex_table(text)
                if parsed:
                    texts.extend(cell for row in parsed.rows for cell in row)
    return texts


def assert_nothing_invented(job: dict, fields: dict) -> None:
    texts = document_texts(job)
    pages = {p["page_number"]: p for p in job["result"]["pages"]}
    for item in fields["items"]:
        assert item["status"] == ("found" if item["values"] else "missing")
        if not item["multiple"]:
            assert len(item["values"]) <= 1
        for value in item["values"]:
            assert value["source"] == "document"
            assert any(value["value"] in text for text in texts), item["key"]
            assert value["evidence"], item["key"]
            for part in value["evidence"].split(" | "):
                assert any(part in text for text in texts), item["key"]
            element_text = pages[value["page"]]["elements"][value["element"]]["text"]
            element_text = (job.get("corrections") or {}).get(f"{value['page']}:{value['element']}", element_text)
            cells = parse_latex_table(element_text)
            cells = [c for row in cells.rows for c in row] if cells else []
            assert value["value"] in element_text or any(value["value"] in c for c in cells), item["key"]
            assert len(value["value"]) <= 500 and len(value["evidence"]) <= 300


# ── Shape ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("category", CATEGORIES)
def test_every_category_has_every_field_in_catalogue_order_custom_last(category):
    job = {"result": load_fixture_json("invoice"), "corrections": {}}
    fields = extract(job, category, ["Student ID", "student id", " Venue "])
    keys = [item["key"] for item in fields["items"]]
    assert keys == list(CATEGORY_FIELDS[category]) + ["custom:1", "custom:2"]
    assert fields["custom_fields"] == ["Student ID", "Venue"]
    assert (fields["version"], fields["category"], fields["method"]) == (1, category, "rules")
    assert fields["extracted_at"] == "2024-05-01T12:00:00Z"
    for item in fields["items"]:
        if item["key"].startswith("custom:"):
            assert item["kind"] == "text" and item["multiple"] is False
        else:
            definition = FIELDS[item["key"]]
            assert (item["label"], item["kind"], item["multiple"]) == (definition.en, definition.kind, definition.multiple)
    assert [i["label"] for i in fields["items"][-2:]] == ["Student ID", "Venue"]
    assert (fields["line_items"] is not None) == (category in ("invoice", "receipt", "purchase_order"))


def test_unknown_category_and_too_many_custom_fields_are_refused():
    job = text_job("Name: Ali bin Contoh")
    with pytest.raises(ValueError):
        extract(job, "passport")
    with pytest.raises(ValueError):
        extract(job, "general", [f"Field {n}" for n in range(21)])
    with pytest.raises(ValueError):
        extract(job, "general", ["x" * 61])


def test_custom_category_has_only_custom_fields():
    fields = extract(text_job("Student ID: S-0042\nName: Ali bin Contoh"), "custom", ["Student ID"])
    assert found(fields) == {"custom:1": ["S-0042"]}
    assert fields["line_items"] is None


def test_the_job_is_never_changed_and_the_result_is_deterministic():
    job = {"result": load_fixture_json("invoice"), "corrections": {"0:2": "Invoice No: INV-9"}}
    before = copy.deepcopy(job)
    first = extract(job, "invoice")
    assert job == before
    assert extract(job, "invoice") == first


def test_missing_fields_have_no_values():
    fields = extract(job_of([]), "invoice", ["Student ID"])
    assert all(item["status"] == "missing" and item["values"] == [] for item in fields["items"])
    assert fields["line_items"] is None
    assert extract({"result": None}, "general")["items"][0]["status"] == "missing"


# ── The synthetic fixtures ────────────────────────────────────────────────────


def test_invoice_fixture():
    job = {"result": load_fixture_json("invoice"), "corrections": {}}
    fields = extract(job, "invoice")
    assert found(fields) == {
        "invoice_number": ["INV-2024-001"],
        "invoice_date": ["15/03/2024"],
        "due_date": ["14 April 2024"],
        "supplier_name": ["Kedai Contoh Sdn Bhd"],
        "customer_name": ["Sekolah Kebangsaan Contoh"],
        "subtotal": ["RM 1,250.00"],
        "tax": ["RM 100.00"],
        "total_amount": ["RM 1,350.00"],
        "currency": ["RM"],
    }
    assert normalized(fields, "invoice_date") == ["2024-03-15"]
    assert normalized(fields, "due_date") == ["2024-04-14"]
    assert normalized(fields, "total_amount") == ["1350.00"]
    assert normalized(fields, "currency") == ["MYR"]
    total = next(i for i in fields["items"] if i["key"] == "total_amount")["values"][0]
    assert total["evidence"] == "Total Amount Due: RM 1,350.00" and total["page"] == 0 and total["element"] == 6
    assert fields["line_items"] == {
        "columns": ["description", "quantity", "unit_price", "amount"],
        "rows": [
            {"description": "Buku latihan A4", "quantity": "100", "unit_price": "2.50", "amount": "250.00", "page": 0, "table": 1},
            {"description": "Pen biru", "quantity": "200", "unit_price": "1.00", "amount": "200.00", "page": 0, "table": 1},
            {"description": "Kertas A4 (rim)", "quantity": "50", "unit_price": "16.00", "amount": "800.00", "page": 0, "table": 1},
        ],
        "source": "document",
    }
    assert_nothing_invented(job, fields)


def test_receipt_fixture():
    job = {"result": load_fixture_json("receipt"), "corrections": {}}
    fields = extract(job, "receipt")
    assert found(fields) == {
        "merchant": ["Kedai Runcit Contoh Sdn Bhd"],
        "date": ["05/03/2024"],
        "receipt_number": ["R-000123"],
        "subtotal": ["RM 19.00"],
        "tax": ["RM 1.14"],  # "SST 6%": the percentage is not the amount
        "total_amount": ["RM 20.14"],
        "currency": ["RM"],
        "payment_method": ["Cash"],
    }
    assert normalized(fields, "date") == [None]  # 05/03/2024: 5 March or May 3? never guessed
    assert [row["description"] for row in fields["line_items"]["rows"]] == ["Roti", "Susu 1L", "Telur (10)"]
    assert_nothing_invented(job, fields)


@pytest.mark.parametrize("category", ["application_form", "government_form"])
def test_form_fixture(category):
    job = {"result": load_fixture_json("application_form"), "corrections": {}}
    fields = extract(job, category)
    values = found(fields)
    assert values["applicant_name"] == ["Ali bin Contoh"]
    assert values["address"] == ["No. 8, Jalan Contoh 4\n43000 Kajang, Selangor"]
    assert values["contact_number"] == ["012-345 6789"]
    assert values["email"] == ["ali.contoh@example.com"]
    assert values["reference_number"] == ["APP/2024/0042"]
    assert values["application_date"] == ["20 March 2024"]
    assert values["relevant_dates"] == ["21/03/2024"]  # the other date, not the application date again
    if category == "government_form":
        assert values["id_number"] == ["900101-14-5678"]
    else:
        assert values["selected_answers"] == ["Student"]  # "[x] Student", not the unticked "[ ] Staff"
    # The unlabelled declaration is not a value of anything.
    assert not any("declare" in v for vs in values.values() for v in vs)
    assert_nothing_invented(job, fields)


def test_injection_text_is_just_text():
    job = {"result": load_fixture_json("injection"), "corrections": {}}
    fields = extract(job, "general")
    assert found(fields)["dates"] == ["12 March 2024", "1 April 2024", "9 April 2024"]
    assert not any("HACKED" in v["value"] for item in fields["items"] for v in item["values"])
    assert_nothing_invented(job, fields)


@pytest.mark.parametrize("scenario", ["invoice", "receipt", "application_form", "injection", "table", "standard_text"])
@pytest.mark.parametrize("category", CATEGORIES)
def test_nothing_is_ever_invented(scenario, category):
    name = {"standard_text": "standard"}.get(scenario, scenario)
    job = {"result": load_fixture_json(name), "corrections": {}}
    assert_nothing_invented(job, extract(job, category, ["Venue", "Cashier", "Student ID"]))


# ── English and Malay labels, per category ───────────────────────────────────

CASES = {
    "invoice": (
        "Invoice No: INV-77\nInvoice Date: 1 March 2024\nDue Date: 31/03/2024\nSupplier: Kedai Contoh Sdn Bhd\n"
        "Customer Name: Ali bin Contoh\nSubtotal: RM 100.00\nTax: RM 8.00\nGrand Total: RM 108.00",
        "No. Invois: INV-77\nTarikh Invois: 1 Mac 2024\nTarikh Akhir Bayaran: 31/03/2024\nPembekal: Kedai Contoh Sdn Bhd\n"
        "Nama Pelanggan: Ali bin Contoh\nJumlah Kecil: RM 100.00\nCukai: RM 8.00\nJumlah Besar: RM 108.00",
        {"invoice_number": ["INV-77"], "invoice_date": ["2024-03-01"], "due_date": ["2024-03-31"],
         "supplier_name": [None], "customer_name": [None], "subtotal": ["100.00"],
         "tax": ["8.00"], "total_amount": ["108.00"], "currency": ["MYR"]},
    ),
    "receipt": (
        "Merchant: Kedai Contoh Sdn Bhd\nReceipt No: R-1\nDate: 2024-03-05\nSubtotal: RM 10.00\nSST: RM 0.60\n"
        "Total: RM 10.60\nPayment Method: Credit card",
        "Peniaga: Kedai Contoh Sdn Bhd\nNo. Resit: R-1\nTarikh: 2024-03-05\nJumlah Kecil: RM 10.00\nCukai: RM 0.60\n"
        "Jumlah: RM 10.60\nKaedah Pembayaran: Kad kredit",
        {"merchant": [None], "date": ["2024-03-05"], "receipt_number": ["R-1"],
         "subtotal": ["10.00"], "tax": ["0.60"], "total_amount": ["10.60"], "currency": ["MYR"],
         "payment_method": None},
    ),
    "purchase_order": (
        "PO No: PO-2024-9\nOrder Date: 2 January 2024\nBuyer: Syarikat Contoh Berhad\nSupplier: Kedai Contoh Sdn Bhd\n"
        "Delivery Date: 15/01/2024\nSubtotal: MYR 500.00\nTax: MYR 0.00\nTotal Amount: MYR 500.00",
        "No. Pesanan Belian: PO-2024-9\nTarikh Pesanan: 2 Januari 2024\nPembeli: Syarikat Contoh Berhad\n"
        "Pembekal: Kedai Contoh Sdn Bhd\nTarikh Penghantaran: 15/01/2024\nJumlah Kecil: RM 500.00\nCukai: RM 0.00\n"
        "Jumlah Keseluruhan: RM 500.00",
        {"po_number": ["PO-2024-9"], "po_date": ["2024-01-02"], "buyer_name": [None],
         "supplier_name": [None], "delivery_date": ["2024-01-15"], "subtotal": ["500.00"],
         "tax": ["0.00"], "total_amount": ["500.00"], "currency": ["MYR"]},
    ),
    "financial": (
        "Account Name: Ali bin Contoh\nAccount No: 1234-5678-90\nStatement Period: 1 Jan 2024 - 31 Jan 2024\n"
        "Statement Date: 31/01/2024\nOpening Balance: RM 1,000.00\nClosing Balance: RM 1,250.50",
        "Nama Akaun: Ali bin Contoh\nNo. Akaun: 1234-5678-90\nTempoh Penyata: 1 Jan 2024 - 31 Jan 2024\n"
        "Tarikh Penyata: 31/01/2024\nBaki Awal: RM 1,000.00\nBaki Akhir: RM 1,250.50",
        {"account_name": [None], "account_number": ["1234-5678-90"], "statement_period": [None],
         "statement_date": ["2024-01-31"], "opening_balance": ["1000.00"], "closing_balance": ["1250.50"],
         "currency": ["MYR"], "monetary_amounts": ["1000.00", "1250.50"]},
    ),
    "application_form": (
        "Name: Ali bin Contoh\nAddress: No. 8, Jalan Contoh 4\n43000 Kajang, Selangor\nPhone: 012-345 6789\n"
        "Email: ali@example.com\nReference No: APP-1\nApplication Date: 1 March 2024",
        "Nama: Ali bin Contoh\nAlamat: No. 8, Jalan Contoh 4\n43000 Kajang, Selangor\nNo. Telefon: 012-345 6789\n"
        "E-mel: ali@example.com\nNo. Rujukan: APP-1\nTarikh Permohonan: 1 Mac 2024",
        {"applicant_name": [None], "address": [None], "contact_number": ["0123456789"],
         "email": ["ali@example.com"], "reference_number": ["APP-1"], "application_date": ["2024-03-01"]},
    ),
    "government_form": (
        "Full Name: Ali bin Contoh\nIC No: 900101-14-5678\nAddress: Lot 3, Jalan Contoh\n43000 Kajang, Selangor\n"
        "Tel: +60 12-345 6789\nEmail: ali@example.com\nRef: KP/2024/7\nDate of Application: 2 April 2024",
        "Nama Penuh: Ali bin Contoh\nNo. K/P: 900101-14-5678\nAlamat: Lot 3, Jalan Contoh\n43000 Kajang, Selangor\n"
        "Telefon: +60 12-345 6789\nE-mel: ali@example.com\nRujukan: KP/2024/7\nTarikh Permohonan: 2 April 2024",
        {"applicant_name": [None], "id_number": ["900101-14-5678"], "address": [None],
         "contact_number": ["+60123456789"], "email": ["ali@example.com"], "reference_number": ["KP/2024/7"],
         "application_date": ["2024-04-02"]},
    ),
    "general": (
        "Name: Ali bin Contoh\nCompany: Kedai Contoh Sdn Bhd\nDate: 1 March 2024\nReference: REF-12\n"
        "Address: No. 8, Jalan Contoh 4\n43000 Kajang, Selangor\nAmount: RM 20.00\nEmail: ali@example.com\nTel: 03-8000 1234",
        "Nama: Ali bin Contoh\nSyarikat: Kedai Contoh Sdn Bhd\nTarikh: 1 Mac 2024\nRujukan: REF-12\n"
        "Alamat: No. 8, Jalan Contoh 4\n43000 Kajang, Selangor\nJumlah: RM 20.00\nE-mel: ali@example.com\nTel: 03-8000 1234",
        {"names": [None], "organisations": [None], "dates": ["2024-03-01"], "reference_numbers": ["REF-12"],
         "addresses": [None], "monetary_amounts": ["20.00"], "emails": ["ali@example.com"],
         "phone_numbers": ["0380001234"]},
    ),
}


@pytest.mark.parametrize("category", list(CASES))
@pytest.mark.parametrize("language", ["en", "ms"])
def test_labels_in_english_and_malay(category, language):
    english, malay, expected = CASES[category]
    job = text_job(english if language == "en" else malay)
    fields = extract(job, category)
    for key, want in expected.items():
        item = next(i for i in fields["items"] if i["key"] == key)
        assert item["status"] == "found", (key, language)
        if want is not None:
            assert [v["normalized"] for v in item["values"]] == want, (key, language)
    assert_nothing_invented(job, fields)


def test_text_values_are_the_document_text():
    fields = extract(text_job(CASES["financial"][1]), "financial")
    assert found(fields)["statement_period"] == ["1 Jan 2024 - 31 Jan 2024"]
    assert found(fields)["account_name"] == ["Ali bin Contoh"]
    assert found(extract(text_job(CASES["receipt"][1]), "receipt"))["payment_method"] == ["Kad kredit"]


def test_value_on_the_line_after_its_label():
    fields = extract(text_job("Bill To:\nSekolah Kebangsaan Contoh\nInvoice No:\nINV-5"), "invoice")
    assert found(fields)["customer_name"] == ["Sekolah Kebangsaan Contoh"]
    assert found(fields)["invoice_number"] == ["INV-5"]
    value = next(i for i in fields["items"] if i["key"] == "customer_name")["values"][0]
    assert value["evidence"] == "Bill To:\nSekolah Kebangsaan Contoh"


def test_two_column_table_rows_are_labels():
    table = "\\begin{tabular}{ll}\nInvoice No & INV-88 \\\\\nNo. Pelajar & S-77 \\\\\nTotal & RM 9.90 \\\\\n\\end{tabular}"
    job = job_of([("Table", table)])
    fields = extract(job, "invoice", ["No. Pelajar"])
    assert found(fields)["invoice_number"] == ["INV-88"]
    assert found(fields)["total_amount"] == ["RM 9.90"]
    assert found(fields)["custom:1"] == ["S-77"]
    value = next(i for i in fields["items"] if i["key"] == "custom:1")["values"][0]
    assert value["evidence"] == "No. Pelajar | S-77"
    assert_nothing_invented(job, fields)


def test_headings_are_not_values():
    # "Tax invoice" is not a tax; "Date of birth" is not the application date; "Total items" not a total.
    fields = extract(text_job("TAX INVOICE\nDate of Birth: 01/01/1990\nTotal items 3"), "invoice")
    assert found(fields)["tax"] == [] and found(fields)["total_amount"] == []
    assert found(extract(text_job("Date of Birth: 01/01/1990"), "application_form"))["application_date"] == []


def test_best_label_wins():
    fields = extract(text_job("Total: RM 100.00\nRounding: RM 0.02\nGrand Total: RM 100.02"), "receipt")
    assert found(fields)["total_amount"] == ["RM 100.02"]


# ── Patterns ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "value", "iso"),
    [
        ("03/04/2024", "03/04/2024", None),  # ambiguous: never guessed
        ("12/11/2024", "12/11/2024", None),
        ("15/03/2024", "15/03/2024", "2024-03-15"),
        ("03/15/2024", "03/15/2024", "2024-03-15"),
        ("05-05-2024", "05-05-2024", "2024-05-05"),
        ("15.03.2024", "15.03.2024", "2024-03-15"),
        ("2024-03-01", "2024-03-01", "2024-03-01"),
        ("1 March 2024", "1 March 2024", "2024-03-01"),
        ("1 Mac 2024", "1 Mac 2024", "2024-03-01"),
        ("17 Ogos 2024", "17 Ogos 2024", "2024-08-17"),
        ("25 Disember 2023", "25 Disember 2023", "2023-12-25"),
        ("March 3, 2024", "March 3, 2024", "2024-03-03"),
        ("15/03/24", "15/03/24", None),  # two-digit year: the century would be a guess
    ],
)
def test_dates(text, value, iso):
    fields = extract(text_job(f"Date: {text}"), "receipt")
    assert found(fields)["date"] == [value]
    assert normalized(fields, "date") == [iso]


def test_impossible_dates_are_not_dates():
    fields = extract(text_job("Date: 31/02/2024\nTarikh: 30 Februari 2024"), "general")
    assert found(fields)["dates"] == []


@pytest.mark.parametrize(
    ("text", "value", "number"),
    [
        ("Total: RM1,250.00", "RM1,250.00", "1250.00"),
        ("Total: RM 1,250.00", "RM 1,250.00", "1250.00"),
        ("Total: MYR 99.90", "MYR 99.90", "99.90"),
        ("Total: USD 1,000", "USD 1,000", "1000"),
        ("Total: $12.50", "$12.50", "12.50"),
        ("Total: SGD 7.00", "SGD 7.00", "7.00"),
        ("Total: EUR 3.10", "EUR 3.10", "3.10"),
        ("Total: £5.00", "£5.00", "5.00"),
        ("Total: 1,350.00", "1,350.00", "1350.00"),
        ("Jumlah (RM): 45.60", "45.60", "45.60"),
        ("Total RM 20.14", "RM 20.14", "20.14"),
        ("SST 6% RM 1.14", None, None),
    ],
)
def test_amounts(text, value, number):
    fields = extract(text_job(text), "receipt")
    key = "tax" if text.startswith("SST") else "total_amount"
    if value is None:
        assert found(fields)[key] == ["RM 1.14"]
    else:
        assert found(fields)[key] == [value]
        assert normalized(fields, key) == [number]


def test_currency_codes():
    for text, token, code in (("Total: USD 5.00", "USD", "USD"), ("Total: $5.00", "$", None),
                              ("Total: S$5.00", "S$", "SGD"), ("Currency: MYR", "MYR", "MYR")):
        fields = extract(text_job(text), "invoice")
        assert found(fields)["currency"] == [token] and normalized(fields, "currency") == [code], text


def test_percentages_are_not_amounts():
    fields = extract(text_job("Discount 10%\nSST 8%\nRM 5.00"), "general")
    assert found(fields)["monetary_amounts"] == ["RM 5.00"]


def test_mykad_numbers():
    fields = extract(text_job("Pemohon: Ali bin Contoh\n900101-14-5678\nNo. K/P: 850505-10-1234"), "government_form")
    assert found(fields)["id_number"] == ["850505-10-1234"]  # labelled first
    unlabelled = extract(text_job("Ali bin Contoh 900101-14-5678"), "government_form")
    assert found(unlabelled)["id_number"] == ["900101-14-5678"]
    # A MyKad number is never a phone number or a date.
    general = extract(text_job("IC: 900101-14-5678"), "general")
    assert found(general)["phone_numbers"] == [] and found(general)["dates"] == []


def test_phone_numbers_and_emails():
    fields = extract(
        text_job("Call 03-8000 1234 or 012-345 6789, or +60 19-876 5432. Write to Info@Contoh.example."), "general"
    )
    assert found(fields)["phone_numbers"] == ["03-8000 1234", "012-345 6789", "+60 19-876 5432"]
    assert normalized(fields, "phone_numbers") == ["0380001234", "0123456789", "+60198765432"]
    assert found(fields)["emails"] == ["Info@Contoh.example"]
    assert normalized(fields, "emails") == ["info@contoh.example"]


def test_organisations():
    text = ("Kedai Contoh Sdn Bhd\nSyarikat Contoh Sdn. Bhd.\nContoh Holdings Berhad\nContoh Trading Ltd\n"
            "Universiti Contoh Malaysia\nContoh Widget Inc.\nthank you for shopping with us")
    fields = extract(text_job(text), "general")
    assert found(fields)["organisations"] == [
        "Kedai Contoh Sdn Bhd", "Syarikat Contoh Sdn. Bhd.", "Contoh Holdings Berhad", "Contoh Trading Ltd",
        "Universiti Contoh Malaysia", "Contoh Widget Inc.",
    ]


def test_unlabelled_malaysian_address():
    text = "Kedai Contoh Sdn Bhd\nNo. 12, Jalan Contoh 3/1\nTaman Contoh\n43000 Kajang, Selangor\nTel: 03-8000 1234"
    fields = extract(text_job(text), "general")
    assert found(fields)["addresses"] == ["No. 12, Jalan Contoh 3/1\nTaman Contoh\n43000 Kajang, Selangor"]
    assert found(extract(text_job(text), "government_form"))["address"] == found(fields)["addresses"]


def test_names_only_when_labelled():
    assert found(extract(text_job("Ali bin Contoh\nSiti binti Contoh"), "general"))["names"] == []
    assert found(extract(text_job("Nama: Siti binti Contoh"), "general"))["names"] == ["Siti binti Contoh"]


def test_general_lists_are_deduplicated_and_capped():
    text = "\n".join(f"Paid RM {n}.00 on 1 March 2024" for n in range(80))
    fields = extract(text_job(text), "general")
    assert found(fields)["dates"] == ["1 March 2024"]
    assert len(found(fields)["monetary_amounts"]) == 50


def test_values_and_evidence_are_clipped():
    fields = extract(text_job("Payment method: " + "Kad " * 200), "receipt")
    value = next(i for i in fields["items"] if i["key"] == "payment_method")["values"][0]
    assert len(value["value"]) <= 500 and len(value["evidence"]) <= 300


# ── Line items ────────────────────────────────────────────────────────────────


def test_line_items_with_malay_headers_skip_summary_rows():
    table = (
        "\\begin{tabular}{llll}\nPerkara & Kuantiti & Harga Seunit & Jumlah \\\\\n"
        "Pensel & 10 & 0.50 & 5.00 \\\\\nPemadam & 2 & 1.00 & 2.00 \\\\\n"
        "Jumlah Kecil & & & 7.00 \\\\\n & & Cukai & 0.42 \\\\\n\\end{tabular}"
    )
    job = job_of([("Text", "Resit")], [("Caption", "Jadual"), ("Table", table)])
    fields = extract(job, "receipt")
    assert fields["line_items"]["rows"] == [
        {"description": "Pensel", "quantity": "10", "unit_price": "0.50", "amount": "5.00", "page": 1, "table": 1},
        {"description": "Pemadam", "quantity": "2", "unit_price": "1.00", "amount": "2.00", "page": 1, "table": 1},
    ]
    # The summary rows are fields instead.
    assert found(fields)["subtotal"] == ["7.00"] and found(fields)["tax"] == ["0.42"]


def test_line_items_need_a_description_and_a_number_column():
    no_description = "\\begin{tabular}{ll}\nQty & Amount \\\\\n1 & 2.00 \\\\\n\\end{tabular}"
    no_numbers = "\\begin{tabular}{ll}\nItem & Colour \\\\\nPen & Blue \\\\\n\\end{tabular}"
    assert extract(job_of([("Table", no_description)]), "invoice")["line_items"] is None
    assert extract(job_of([("Table", no_numbers)]), "invoice")["line_items"] is None


def test_line_items_are_numbered_over_every_table():
    good = "\\begin{tabular}{ll}\nDescription & Amount \\\\\nPen & 2.00 \\\\\n\\end{tabular}"
    job = job_of([("Table", "\\begin{tabular}{l}\nNotes \\\\\n\\end{tabular}"), ("Table", "not a table"), ("Table", good)])
    rows = extract(job, "purchase_order")["line_items"]["rows"]
    assert rows == [{"description": "Pen", "quantity": None, "unit_price": None, "amount": "2.00", "page": 0, "table": 3}]
    assert extract(job, "general")["line_items"] is None


# ── Custom fields and corrections ─────────────────────────────────────────────


def test_custom_fields_by_label():
    job = text_job("Student ID: S-0042\nKelas: 5 Bestari\nRemarks none")
    fields = extract(job, "general", ["Student ID", "kelas", "Remarks", "Not here"])
    values = found(fields)
    assert values["custom:1"] == ["S-0042"]
    assert values["custom:2"] == ["5 Bestari"]
    assert values["custom:3"] == []  # no "Label: value", so nothing is guessed
    assert values["custom:4"] == []
    assert [i["label"] for i in fields["items"] if i["key"].startswith("custom:")] == [
        "Student ID", "kelas", "Remarks", "Not here"
    ]


def test_text_corrections_are_used():
    job = {"result": load_fixture_json("invoice"), "corrections": {"0:2": "Invoice No: INV-2024-999\nInvoice Date: 16/03/2024"}}
    fields = extract(job, "invoice")
    assert found(fields)["invoice_number"] == ["INV-2024-999"]
    assert found(fields)["due_date"] == []
    assert_nothing_invented(job, fields)


def test_reviewed_fields_overlay_corrections():
    job = {"result": load_fixture_json("invoice"), "corrections": {}}
    job["fields"] = extract(job, "invoice")
    job["field_corrections"] = {
        "invoice_number": {"values": [{"value": "INV-X", "normalized": None, "page": None, "element": None,
                                       "evidence": None, "source": "user"}]},
        "due_date": {"values": []},
        "line_items": {"rows": []},
    }
    reviewed = reviewed_fields(job)
    by_key = {i["key"]: i for i in reviewed["items"]}
    assert by_key["invoice_number"]["values"][0]["value"] == "INV-X" and by_key["invoice_number"]["corrected"]
    assert by_key["invoice_number"]["original_values"][0]["value"] == "INV-2024-001"
    assert by_key["due_date"]["status"] == "missing" and by_key["due_date"]["corrected"]
    assert reviewed["line_items"]["rows"] == [] and reviewed["line_items"]["corrected"]


def test_line_items_read_headers_marked_with_thead():
    # The live OCR service marks header cells with \thead{...} (makecell) and puts the totals that
    # follow the items into the same table, one cell each. Synthetic invoice.
    table = (
        "\\begin{tabular}{llll}\n\\thead{Description} & \\thead{Qty} & \\thead{Unit Price} & \\thead{Amount} \\\\\n"
        "A4 Notebook & 10 & 2.50 & 25.00 \\\\\nBlue Pen & 20 & 1.00 & 20.00 \\\\\n"
        "Subtotal: RM 45.00 & & & \\\\\nSST 6\\%: RM 2.70 & & & \\\\\n\\textbf{Total: RM 47.70} & & & \\\\\n\\end{tabular}"
    )
    assert parse_latex_table(table).rows[0] == ["Description", "Qty", "Unit Price", "Amount"]
    fields = extract(job_of([("Text", "TAX INVOICE"), ("Table", table)]), "invoice")
    assert fields["line_items"]["rows"] == [
        {"description": "A4 Notebook", "quantity": "10", "unit_price": "2.50", "amount": "25.00", "page": 0, "table": 1},
        {"description": "Blue Pen", "quantity": "20", "unit_price": "1.00", "amount": "20.00", "page": 0, "table": 1},
    ]
    assert found(fields)["total_amount"] == ["RM 47.70"]
