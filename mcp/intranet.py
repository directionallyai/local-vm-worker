"""A fictional company's internal HTTP service, reachable only from inside lvx guests (like a service behind a VPN).

Company: Fernhollow Supply (fictional), a wholesaler of workshop supplies. Served at http://intranet/ (10.20.0.10:80)
by the lvx server process itself; it never listens on a host port.

  GET /                      index (text)
  GET /customers             JSON list
  GET /customers/<id>        JSON
  GET /orders?customer=<id>&month=YYYY-MM    JSON list (both filters optional)
  GET /products              JSON price list (list price per unit, EUR)
  GET /pricing/rules         text: how Fernhollow prices an order (volume tiers, customer discounts, VAT)
"""
import json
import os
import random
import urllib.parse

INTRANET_IP = "10.20.0.10"
INTRANET_NAMES = ("intranet", "intranet.fernhollow.internal")

CUSTOMERS = [
    {"id": "C101", "name": "Nordwind Werkstatt GmbH", "country": "DE", "tier": "gold", "vat_id": "DE-FAKE-101"},
    {"id": "C102", "name": "Kowal & Synowie", "country": "PL", "tier": "silver", "vat_id": "PL-FAKE-102"},
    {"id": "C103", "name": "Lindqvist Snickeri AB", "country": "SE", "tier": "standard", "vat_id": "SE-FAKE-103"},
    {"id": "C104", "name": "Atelier Brunel", "country": "FR", "tier": "silver", "vat_id": "FR-FAKE-104"},
    {"id": "C105", "name": "Van Dijk Bouwmaterialen", "country": "NL", "tier": "gold", "vat_id": "NL-FAKE-105"},
    {"id": "C106", "name": "Harbour Joinery Ltd", "country": "IE", "tier": "standard", "vat_id": "IE-FAKE-106"},
]
PRODUCTS = [
    {"sku": "FH-SCR-4x40", "name": "Wood screws 4x40, box of 500", "list_price": 18.40},
    {"sku": "FH-GLU-1L", "name": "PVA wood glue, 1 L", "list_price": 9.75},
    {"sku": "FH-SND-120", "name": "Sanding discs P120, pack of 50", "list_price": 22.10},
    {"sku": "FH-CLM-300", "name": "F-clamp 300 mm", "list_price": 14.90},
    {"sku": "FH-OIL-750", "name": "Hardwax oil, 750 ml", "list_price": 31.50},
    {"sku": "FH-BIT-SET", "name": "Drill bit set, 13 pcs", "list_price": 27.00},
]
RULES = """Fernhollow Supply - order pricing rules (internal, rev. 2026-10)

1. Start from the list price per unit (GET /products).
2. Volume discount per order line, by quantity of that line:
     1-49 units: 0%    50-199: 6%    200-499: 11%    500+: 15%
3. Customer tier discount on the order subtotal after step 2:
     standard: 0%    silver: 3%    gold: 5%
4. Orders shipping to DE get free shipping; all other countries pay a flat EUR 45.00 shipping charge
   (added after discounts, before VAT).
5. VAT: customers with a VAT id outside NL are invoiced reverse-charge (0% VAT).
   NL customers pay 21% VAT on goods and shipping.
6. Round each line to cents after the volume discount; round the final total to cents.
"""
MONTHS = ["2026-08", "2026-09", "2026-10", "2026-11"]


SCALE = int(os.environ.get("LVX_ORDER_SCALE", "0") or 0)  # >0: about this many orders per month (volume experiments)


def _orders():
    rng = random.Random(20261216)
    orders, n = [], 5000
    for month in MONTHS:
        for customer in CUSTOMERS:
            for _ in range(rng.choice([0, 1, 1, 2]) if not SCALE else max(1, round(SCALE / len(CUSTOMERS) * rng.uniform(0.6, 1.4)))):
                n += 1
                lines = [{"sku": p["sku"], "quantity": rng.choice([10, 25, 40, 60, 120, 250, 520])}
                         for p in rng.sample(PRODUCTS, rng.randint(1, 3))]
                orders.append({"id": f"O{n}", "customer": customer["id"], "date": f"{month}-{rng.randint(1, 28):02d}",
                               "lines": lines, "status": "delivered" if month != "2026-11" else "shipped"})
    return orders


ORDERS = _orders()


def respond(path):
    """(status, content_type, body) for a GET path."""
    url = urllib.parse.urlsplit(path)
    q = dict(urllib.parse.parse_qsl(url.query))
    p = url.path.rstrip("/") or "/"
    if p == "/":
        return 200, "text/plain", ("Fernhollow Supply intranet\n\n/customers  /customers/<id>  "
                                   "/orders?customer=<id>&month=YYYY-MM  /products  /pricing/rules\n")
    if p == "/customers":
        return 200, "application/json", json.dumps(CUSTOMERS, indent=1)
    if p.startswith("/customers/"):
        c = next((c for c in CUSTOMERS if c["id"] == p.split("/")[-1]), None)
        return (200, "application/json", json.dumps(c, indent=1)) if c else (404, "text/plain", "no such customer\n")
    if p == "/orders":
        rows = [o for o in ORDERS if (not q.get("customer") or o["customer"] == q["customer"])
                and (not q.get("month") or o["date"].startswith(q["month"]))]
        return 200, "application/json", json.dumps(rows, indent=1)
    if p == "/products":
        return 200, "application/json", json.dumps(PRODUCTS, indent=1)
    if p == "/pricing/rules":
        return 200, "text/plain", RULES
    return 404, "text/plain", "not found\n"


def price(customer_id, lines):
    """Reference implementation of RULES, for grading. lines: [(sku, qty)] -> total EUR."""
    c = next(c for c in CUSTOMERS if c["id"] == customer_id)
    lp = {p["sku"]: p["list_price"] for p in PRODUCTS}
    sub = 0.0
    for sku, qty in lines:
        vol = 0.15 if qty >= 500 else 0.11 if qty >= 200 else 0.06 if qty >= 50 else 0.0
        sub += round(lp[sku] * qty * (1 - vol), 2)
    sub *= 1 - {"standard": 0, "silver": 0.03, "gold": 0.05}[c["tier"]]
    total = sub + (0 if c["country"] == "DE" else 45.0)
    if c["country"] == "NL":
        total *= 1.21
    return round(total, 2)
