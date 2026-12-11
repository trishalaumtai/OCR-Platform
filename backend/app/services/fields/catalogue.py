"""The document categories of the "Extract key information" goal and the fields each one looks for.

Keys are stable (stored with jobs and used by the frontend's translations); labels are given in
English and Bahasa Melayu so exports can be written in either. Custom fields are added by the user
(``custom:1``, ``custom:2``...) and carry the user's own label.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Kind = Literal[
    "text", "name", "organisation", "date", "amount", "currency", "reference", "phone", "email",
    "address", "id_number", "percentage",
]
Category = Literal[
    "general", "invoice", "receipt", "purchase_order", "financial", "application_form", "government_form", "custom",
]
CATEGORIES: tuple[str, ...] = (
    "general", "invoice", "receipt", "purchase_order", "financial", "application_form", "government_form", "custom",
)
DEFAULT_CATEGORY = "general"
MAX_CUSTOM_FIELDS = 20
MAX_CUSTOM_LABEL = 60
LINE_ITEM_CATEGORIES = frozenset({"invoice", "receipt", "purchase_order"})


@dataclass(frozen=True)
class FieldDef:
    key: str
    kind: Kind
    en: str
    ms: str
    multiple: bool = False


def _f(key: str, kind: Kind, en: str, ms: str, multiple: bool = False) -> FieldDef:
    return FieldDef(key, kind, en, ms, multiple)


# Every built-in field, once. Categories below list keys in display order.
FIELDS: dict[str, FieldDef] = {
    d.key: d
    for d in (
        # Lists found anywhere (general documents).
        _f("names", "name", "Names", "Nama", True),
        _f("organisations", "organisation", "Organisations", "Organisasi", True),
        _f("dates", "date", "Dates", "Tarikh", True),
        _f("reference_numbers", "reference", "Reference numbers", "Nombor rujukan", True),
        _f("addresses", "address", "Addresses", "Alamat", True),
        _f("monetary_amounts", "amount", "Monetary amounts", "Jumlah wang", True),
        _f("emails", "email", "Email addresses", "Alamat e-mel", True),
        _f("phone_numbers", "phone", "Phone numbers", "Nombor telefon", True),
        # Invoices, receipts, purchase orders.
        _f("invoice_number", "reference", "Invoice number", "Nombor invois"),
        _f("invoice_date", "date", "Invoice date", "Tarikh invois"),
        _f("due_date", "date", "Due date", "Tarikh akhir bayaran"),
        _f("supplier_name", "organisation", "Supplier name", "Nama pembekal"),
        _f("customer_name", "name", "Customer name", "Nama pelanggan"),
        _f("subtotal", "amount", "Subtotal", "Jumlah kecil"),
        _f("tax", "amount", "Tax", "Cukai"),
        _f("total_amount", "amount", "Total amount", "Jumlah keseluruhan"),
        _f("currency", "currency", "Currency", "Mata wang"),
        _f("merchant", "organisation", "Merchant", "Peniaga"),
        _f("date", "date", "Date", "Tarikh"),
        _f("receipt_number", "reference", "Receipt number", "Nombor resit"),
        _f("payment_method", "text", "Payment method", "Kaedah pembayaran"),
        _f("po_number", "reference", "Purchase order number", "Nombor pesanan belian"),
        _f("po_date", "date", "Order date", "Tarikh pesanan"),
        _f("buyer_name", "organisation", "Buyer", "Pembeli"),
        _f("delivery_date", "date", "Delivery date", "Tarikh penghantaran"),
        # Financial documents (statements).
        _f("account_name", "name", "Account name", "Nama akaun"),
        _f("account_number", "reference", "Account number", "Nombor akaun"),
        _f("statement_period", "text", "Statement period", "Tempoh penyata"),
        _f("statement_date", "date", "Statement date", "Tarikh penyata"),
        _f("opening_balance", "amount", "Opening balance", "Baki awal"),
        _f("closing_balance", "amount", "Closing balance", "Baki akhir"),
        # Forms.
        _f("applicant_name", "name", "Name", "Nama"),
        _f("id_number", "id_number", "Identity card number", "Nombor kad pengenalan"),
        _f("address", "address", "Address", "Alamat"),
        _f("contact_number", "phone", "Contact number", "Nombor telefon"),
        _f("email", "email", "Email address", "Alamat e-mel"),
        _f("reference_number", "reference", "Reference number", "Nombor rujukan"),
        _f("application_date", "date", "Application date", "Tarikh permohonan"),
        _f("relevant_dates", "date", "Other dates", "Tarikh lain", True),
        _f("selected_answers", "text", "Selected answers", "Jawapan yang dipilih", True),
    )
}

CATEGORY_FIELDS: dict[str, tuple[str, ...]] = {
    "general": (
        "names", "organisations", "dates", "reference_numbers", "addresses", "monetary_amounts", "emails",
        "phone_numbers",
    ),
    "invoice": (
        "invoice_number", "invoice_date", "due_date", "supplier_name", "customer_name", "subtotal", "tax",
        "total_amount", "currency",
    ),
    "receipt": ("merchant", "date", "receipt_number", "subtotal", "tax", "total_amount", "currency", "payment_method"),
    "purchase_order": (
        "po_number", "po_date", "buyer_name", "supplier_name", "delivery_date", "subtotal", "tax", "total_amount",
        "currency",
    ),
    "financial": (
        "account_name", "account_number", "statement_period", "statement_date", "opening_balance",
        "closing_balance", "currency", "monetary_amounts",
    ),
    "application_form": (
        "applicant_name", "address", "contact_number", "email", "reference_number", "application_date",
        "relevant_dates", "selected_answers",
    ),
    "government_form": (
        "applicant_name", "id_number", "address", "contact_number", "email", "reference_number",
        "application_date", "relevant_dates",
    ),
    "custom": (),
}

CATEGORY_LABELS: dict[str, dict[str, str]] = {
    "general": {"en": "General document", "ms": "Dokumen am"},
    "invoice": {"en": "Invoice", "ms": "Invois"},
    "receipt": {"en": "Receipt", "ms": "Resit"},
    "purchase_order": {"en": "Purchase order", "ms": "Pesanan belian"},
    "financial": {"en": "Financial document", "ms": "Dokumen kewangan"},
    "application_form": {"en": "Application form", "ms": "Borang permohonan"},
    "government_form": {"en": "Government form", "ms": "Borang kerajaan"},
    "custom": {"en": "Only my own fields", "ms": "Medan saya sendiri sahaja"},
}

# Line-item columns, in order, with their labels.
LINE_ITEM_COLUMNS: tuple[str, ...] = ("description", "quantity", "unit_price", "amount")
LINE_ITEM_LABELS: dict[str, dict[str, str]] = {
    "description": {"en": "Description", "ms": "Keterangan"},
    "quantity": {"en": "Quantity", "ms": "Kuantiti"},
    "unit_price": {"en": "Unit price", "ms": "Harga seunit"},
    "amount": {"en": "Amount", "ms": "Amaun"},
}


def custom_key(position: int) -> str:
    """``custom:1`` for the first custom field (1-based)."""
    return f"custom:{position}"


def clean_custom_fields(labels: list[str] | None) -> list[str]:
    """Trimmed, non-empty, unique (case-insensitive) labels, in the given order.

    Raises ValueError when there are more than MAX_CUSTOM_FIELDS or one is longer than
    MAX_CUSTOM_LABEL characters (the routes turn it into 422 invalid_request).
    """
    out: list[str] = []
    seen: set[str] = set()
    for raw in labels or []:
        label = " ".join(str(raw).split())
        if not label:
            continue
        if len(label) > MAX_CUSTOM_LABEL:
            raise ValueError(f"A custom field name can have at most {MAX_CUSTOM_LABEL} characters.")
        if label.casefold() in seen:
            continue
        seen.add(label.casefold())
        out.append(label)
    if len(out) > MAX_CUSTOM_FIELDS:
        raise ValueError(f"At most {MAX_CUSTOM_FIELDS} custom fields can be requested.")
    return out


def field_label(key: str, language: str = "en", custom_label: str | None = None) -> str:
    """The display label of a field in ``language`` ("en" or "ms"); a custom field's own label."""
    if key.startswith("custom:"):
        return custom_label or key
    definition = FIELDS.get(key)
    if definition is None:
        return key
    return definition.ms if language == "ms" else definition.en
