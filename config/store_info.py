"""The app's and the shop's names, address and phone for Python code (the invoice, the API, the tools).
They are written once, in `frontend/branding/brand.json` (see the README there); this module only reads them."""

import json
from pathlib import Path

BRAND_FILE = Path(__file__).resolve().parent.parent / "frontend" / "branding" / "brand.json"
_brand = json.loads(BRAND_FILE.read_text(encoding="utf-8"))

# What the tools and the API call the app (plain English: a Windows console shows Persian badly).
APP_TITLE: str = _brand["appNameEnglish"]

# The invoice.
STORE_NAME: str = _brand["shopName"]
STORE_ADDRESS: str = _brand["address"]
STORE_PHONE: str = _brand["phone"]
LOGO_PATH: str = _brand["invoiceLogo"]
FOOTER_PATH: str = _brand["invoiceFooter"]
