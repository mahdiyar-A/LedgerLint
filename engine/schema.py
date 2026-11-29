"""Canonical record types, fields and header aliases (data contracts)."""
from __future__ import annotations

RECORD_TYPES = ["account", "journal_line", "trial_balance", "bank", "party", "bill", "ignore"]

RECORD_LABELS = {
    "account": "Chart of accounts",
    "journal_line": "General ledger / journal lines",
    "trial_balance": "Trial balance",
    "bank": "Bank transactions (evidence)",
    "party": "Customers / vendors (evidence)",
    "bill": "Bills / invoices (evidence)",
    "ignore": "Not used (excluded with reason)",
}

# field -> (kind, aliases). kind in text|id|date|amount|bool|enum
FIELDS: dict[str, dict[str, tuple[str, list[str]]]] = {
    "account": {
        "account_id": ("id", ["account id", "account number", "account no", "acct", "acct #", "acct no", "acct number", "gl account", "gl code", "account code", "number", "code", "no", "acct id"]),
        "name": ("text", ["account name", "name", "acct title", "account title", "title", "description", "account description", "acct name"]),
        "category": ("enum", ["type", "account type", "class", "category", "classification", "acct type", "group", "account class"]),
        "subtype": ("text", ["subtype", "sub type", "sub class", "subclass", "detail type", "sub category", "subcategory", "detail", "account subtype", "account sub type", "account detail type"]),
        "parent_id": ("id", ["parent", "parent account", "parent id", "parent acct", "parent number", "rollup", "parent code"]),
        "active": ("bool", ["active", "is active", "status", "enabled"]),
        "normal_balance": ("enum", ["normal balance", "normal side", "balance side", "dr cr", "natural balance"]),
    },
    "journal_line": {
        "journal_id": ("id", ["journal id", "journal no", "journal number", "journal", "entry", "entry id", "entry no", "je", "je no", "je #", "doc no", "document no", "doc number", "transaction id", "txn id", "voucher", "reference no", "ref no", "batch"]),
        "line_id": ("id", ["line id", "line no", "line", "line number", "seq", "sequence", "row id", "entry line"]),
        "date": ("date", ["date", "posting date", "post date", "post dt", "journal date", "txn date", "transaction date", "gl date", "entry date", "doc date"]),
        "account_id": ("id", ["account", "account id", "account number", "acct", "acct no", "gl ref", "gl account", "gl code", "account code", "gl", "acct #"]),
        "debit": ("amount", ["debit", "debits", "dr", "dr amt", "debit amount", "dr amount", "debit cad"]),
        "credit": ("amount", ["credit", "credits", "cr", "cr amt", "credit amount", "cr amount", "credit cad"]),
        "amount": ("amount", ["amount", "amt", "net amount", "value", "signed amount"]),
        "description": ("text", ["description", "memo", "narration", "details", "line description", "comment", "text", "particulars"]),
        "party": ("text", ["party", "name", "vendor", "customer", "payee", "counterparty", "supplier", "contact"]),
        "currency": ("text", ["currency", "ccy", "curr"]),
        # informational columns that real GL exports carry; mapping them keeps them out of the wrong field
        "account_name": ("text", ["account name", "account title", "account description", "acct name", "gl account name"]),
        "reference": ("text", ["reference", "ref", "source document", "doc ref", "cheque no", "check no", "num"]),
        "source": ("text", ["source", "source type", "origin", "module", "transaction type", "txn type"]),
        "entry_type": ("enum", ["entry type", "journal type", "je type", "adjusting", "entry class"]),
    },
    "trial_balance": {
        "account_id": ("id", ["account", "account id", "account number", "acct", "acct no", "gl account", "gl code", "account code", "code", "acct #"]),
        "account_name": ("text", ["account name", "name", "description", "account title", "title"]),
        "opening": ("amount", ["opening", "opening balance", "beginning balance", "begin bal", "opening bal", "start balance"]),
        "closing": ("amount", ["balance", "closing", "closing balance", "ending balance", "ending bal", "end balance", "net balance", "ytd balance"]),
        "debit_balance": ("amount", ["debit", "debits", "dr", "debit balance", "dr balance"]),
        "credit_balance": ("amount", ["credit", "credits", "cr", "credit balance", "cr balance"]),
    },
    "bank": {
        "bank_txn_id": ("id", ["transaction id", "txn id", "id", "bank ref", "fitid", "reference id"]),
        "date": ("date", ["date", "transaction date", "posted date", "posting date", "value date", "txn date"]),
        "amount": ("amount", ["amount", "amt", "net amount", "transaction amount"]),
        "withdrawal": ("amount", ["withdrawal", "withdrawals", "debit", "money out", "paid out", "payment"]),
        "deposit": ("amount", ["deposit", "deposits", "credit", "money in", "paid in", "receipt"]),
        "description": ("text", ["description", "memo", "details", "narrative", "payee", "transaction description"]),
        "reference": ("text", ["reference", "ref", "cheque no", "check no", "cheque", "check number"]),
    },
    "party": {
        "party_id": ("id", ["id", "vendor id", "customer id", "supplier id", "party id", "contact id", "code", "vendor no", "customer no"]),
        "name": ("text", ["name", "vendor name", "customer name", "supplier name", "display name", "company", "company name"]),
        "party_type": ("enum", ["type", "party type", "contact type", "role"]),
    },
    "bill": {
        "doc_id": ("id", ["bill no", "bill number", "invoice no", "invoice number", "invoice", "bill id", "doc no", "document no", "number", "ref"]),
        "party": ("text", ["vendor", "supplier", "customer", "party", "name", "payee"]),
        "date": ("date", ["date", "bill date", "invoice date", "doc date", "issue date"]),
        "due_date": ("date", ["due date", "due"]),
        "total": ("amount", ["total", "amount", "total amount", "invoice total", "bill total", "gross"]),
        "status_doc": ("text", ["status", "state", "payment status"]),
        "description": ("text", ["description", "memo", "details"]),
    },
}

# Required fields; tuples express "one of these groups must be fully mapped".
REQUIRED: dict[str, list] = {
    "account": [["account_id"], ["name"], ["category"]],
    "journal_line": [["journal_id"], ["date"], ["account_id"], [("debit", "credit"), ("amount",)]],
    "trial_balance": [["account_id"], [("closing",), ("debit_balance", "credit_balance")]],
    "bank": [["date"], [("amount",), ("withdrawal", "deposit")]],
    "party": [["party_id"], ["name"]],
    "bill": [["doc_id"], ["party"], ["date"], ["total"]],
    "ignore": [],
}

# Account category normalization (source "type/class" value -> canonical category).
CATEGORY_ALIASES = {
    "Asset": ["asset", "assets", "current asset", "fixed asset", "bank", "cash", "receivable", "accounts receivable", "inventory", "other current asset", "prepaid", "a"],
    "Liability": ["liability", "liabilities", "current liability", "payable", "accounts payable", "credit card", "loan", "long term liability", "l"],
    "Equity": ["equity", "owner's equity", "owners equity", "capital", "retained earnings", "shareholder equity", "e"],
    "Revenue": ["revenue", "income", "sales", "other income", "r", "i"],
    "Expense": ["expense", "expenses", "cost of goods sold", "cogs", "cost of sales", "operating expense", "other expense", "x"],
}
CATEGORIES = list(CATEGORY_ALIASES)
NORMAL_BALANCE = {"Asset": "debit", "Expense": "debit", "Liability": "credit", "Equity": "credit", "Revenue": "credit"}


def normalize_category(raw: str | None) -> str | None:
    if raw is None:
        return None
    s = str(raw).strip().lower()
    if not s:
        return None
    for cat, aliases in CATEGORY_ALIASES.items():
        if s == cat.lower() or s in aliases:
            return cat
    for cat, aliases in CATEGORY_ALIASES.items():
        for a in aliases:
            if len(a) > 2 and a in s:
                return cat
    return None


def field_kind(record_type: str, field: str) -> str:
    return FIELDS.get(record_type, {}).get(field, ("text", []))[0]


def required_ok(record_type: str, mapped_fields: set[str]) -> tuple[bool, list[str]]:
    missing = []
    for req in REQUIRED.get(record_type, []):
        if all(isinstance(x, str) for x in req):
            for f in req:
                if f not in mapped_fields:
                    missing.append(f)
        else:
            if not any(all(f in mapped_fields for f in grp) for grp in req):
                missing.append(" or ".join("+".join(g) for g in req))
    return (not missing), missing
