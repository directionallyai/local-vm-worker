"""A richer Fernhollow for experiments (LVX_WORLD=2): ten customers, six months of orders, pricing rules that change
by revision, dated price lists, tier changes and returns. Everything a correct answer needs is on the intranet; the
reference implementation below (invoice_month, order_total, refund) is for grading only and is never served.

  GET /                          index
  GET /customers[/<id>]          current record, with tier_history
  GET /orders?customer=&month=   orders (date, lines)
  GET /returns?customer=&month=  returned units (order, sku, quantity, date)
  GET /products[?date=YYYY-MM-DD]  list prices in effect on that date (default: today)
  GET /pricing/revisions         which rules applied when
  GET /pricing/rules[?rev=ID]    the rules text of a revision (default: the current one)
"""
import json
import random
import urllib.parse

TODAY = "2026-12-18"
MONTHS = ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]

CUSTOMERS = [
    {"id": "C101", "name": "Nordwind Werkstatt GmbH", "country": "DE", "vat_id": "DE-FAKE-101",
     "tier_history": [{"tier": "gold", "from": "2025-01-01"}]},
    {"id": "C102", "name": "Kowal & Synowie", "country": "PL", "vat_id": "PL-FAKE-102",
     "tier_history": [{"tier": "silver", "from": "2025-01-01"}]},
    {"id": "C103", "name": "Lindqvist Snickeri AB", "country": "SE", "vat_id": "SE-FAKE-103",
     "tier_history": [{"tier": "standard", "from": "2025-01-01"}, {"tier": "silver", "from": "2026-10-01"}]},
    {"id": "C104", "name": "Atelier Brunel", "country": "FR", "vat_id": "FR-FAKE-104",
     "tier_history": [{"tier": "silver", "from": "2025-01-01"}, {"tier": "gold", "from": "2026-11-15"}]},
    {"id": "C105", "name": "Van Dijk Bouwmaterialen", "country": "NL", "vat_id": "NL-FAKE-105",
     "tier_history": [{"tier": "gold", "from": "2025-01-01"}]},
    {"id": "C106", "name": "Harbour Joinery Ltd", "country": "IE", "vat_id": "IE-FAKE-106",
     "tier_history": [{"tier": "standard", "from": "2025-01-01"}]},
    {"id": "C107", "name": "Moreau Menuiserie", "country": "FR", "vat_id": "FR-FAKE-107",
     "tier_history": [{"tier": "standard", "from": "2025-01-01"}]},
    {"id": "C108", "name": "De Graaf Interieurbouw", "country": "NL", "vat_id": "NL-FAKE-108",
     "tier_history": [{"tier": "standard", "from": "2025-01-01"}, {"tier": "silver", "from": "2026-09-01"}]},
    {"id": "C109", "name": "Holzbau Kessler KG", "country": "DE", "vat_id": "DE-FAKE-109",
     "tier_history": [{"tier": "silver", "from": "2025-01-01"}, {"tier": "standard", "from": "2026-08-01"}]},
    {"id": "C110", "name": "Falun Trä & Verktyg", "country": "SE", "vat_id": "SE-FAKE-110",
     "tier_history": [{"tier": "gold", "from": "2025-01-01"}]},
]
CREDIT_LIMITS = {"C107": 15000, "C108": 12000, "C109": 30000, "C110": 40000}

SKUS = ["FH-SCR-4x40", "FH-GLU-1L", "FH-SND-120", "FH-CLM-300", "FH-OIL-750", "FH-BIT-SET"]
NAMES = {"FH-SCR-4x40": "Wood screws 4x40, box of 500", "FH-GLU-1L": "PVA wood glue, 1 L",
         "FH-SND-120": "Sanding discs P120, pack of 50", "FH-CLM-300": "F-clamp 300 mm",
         "FH-OIL-750": "Hardwax oil, 750 ml", "FH-BIT-SET": "Drill bit set, 13 pcs"}
PRICE_LISTS = [  # (effective from, {sku: list price EUR})
    ("2026-01-01", {"FH-SCR-4x40": 18.40, "FH-GLU-1L": 9.75, "FH-SND-120": 22.10, "FH-CLM-300": 14.90,
                    "FH-OIL-750": 31.50, "FH-BIT-SET": 27.00}),
    ("2026-10-01", {"FH-SCR-4x40": 19.20, "FH-GLU-1L": 9.75, "FH-SND-120": 23.40, "FH-CLM-300": 14.90,
                    "FH-OIL-750": 33.90, "FH-BIT-SET": 27.00}),
]

# Each revision: volume breaks [(min qty, discount)], SKUs excluded from volume discount, tier discounts,
# free-shipping threshold on goods after the tier discount (None = none; DE always ships free), shipping charge.
REVISIONS = [
    {"rev": "2026-03", "from": "2026-03-01",
     "volume": [(50, 0.05), (200, 0.10), (500, 0.15)], "no_volume": [],
     "tier": {"standard": 0.0, "silver": 0.03, "gold": 0.05}, "free_over": None, "shipping": 45.00},
    {"rev": "2026-09", "from": "2026-09-15",
     "volume": [(50, 0.06), (200, 0.11), (500, 0.15)], "no_volume": [],
     "tier": {"standard": 0.0, "silver": 0.03, "gold": 0.05}, "free_over": 2000.00, "shipping": 45.00},
    {"rev": "2026-11", "from": "2026-11-01",
     "volume": [(50, 0.06), (200, 0.11), (500, 0.15)], "no_volume": ["FH-OIL-750"],
     "tier": {"standard": 0.0, "silver": 0.03, "gold": 0.06}, "free_over": 2000.00, "shipping": 49.00},
]

# Experiment 8: the world changes after the tools were written (LVX_WORLD2_CHANGE).
#   newrev: a new revision 2026-11b from 2026-11-16 (shipping EUR 39, free from EUR 1,500), listed in /pricing/revisions
#   amend:  revision 2026-11 corrected in place, same id: shipping EUR 39, free from EUR 1,500 (the rules text says so)
import os as _os
#   schema: order lines say "qty" instead of "quantity" (an API change; the numbers are the same)
#   reword: the rules text is reworded and gains a contact line; no figure changes (a harmless change)
#   outage: /pricing/rules answers 503 (a source that is temporarily unavailable)
# Several may be combined, comma-separated.
CHANGE = set(filter(None, _os.environ.get("LVX_WORLD2_CHANGE", "").split(",")))
if "newrev" in CHANGE:
    REVISIONS.append(dict(REVISIONS[-1], rev="2026-11b", **{"from": "2026-11-16"}, free_over=1500.00, shipping=39.00))
if "amend" in CHANGE:
    REVISIONS[-1] = dict(REVISIONS[-1], free_over=1500.00, shipping=39.00, amended="2026-12-10")


def _pct(x):
    return f"{x * 100:g}%"


def rules_text(r):
    vol = "    ".join(f"{lo}{'-' + str(hi - 1) if hi else '+'}: {_pct(d)}" for (lo, d), hi in
                       zip(r["volume"], [b for b, _ in r["volume"][1:]] + [None]))
    first = r["volume"][0][0]
    excl = (f"\n   Not for {', '.join(r['no_volume'])}: that product never gets a volume discount." if r["no_volume"] else "")
    ship = (f"Orders shipping to DE ship free. Other orders ship free when the goods total after step 3 is EUR "
            f"{r['free_over']:,.2f} or more; otherwise they pay a flat EUR {r['shipping']:.2f}"
            if r["free_over"] else
            f"Orders shipping to DE get free shipping; all other countries pay a flat EUR {r['shipping']:.2f}")
    amended = (f"\nAMENDED {r['amended']}: step 4 corrected (shipping charge and free-shipping threshold). Invoices for orders"
               f" under this revision must use the amended figures.\n" if r.get("amended") else "")
    if "reword" in CHANGE:
        head = (f"FERNHOLLOW SUPPLY · Order pricing rules · revision {r['rev']}\nIn force for orders dated {r['from']} onward, "
                f"until superseded (list of revisions: /pricing/revisions). Questions: pricing desk, ext. 214.\n")
    else:
        head = (f"Fernhollow Supply - order pricing rules (internal, rev. {r['rev']}, applies to orders dated {r['from']} or later,\n"
                f"until the next revision; see /pricing/revisions)\n")
    return head + f"""{amended}
1. Start from the list price per unit in effect on the order date (GET /products?date=YYYY-MM-DD).
2. Volume discount per order line, by quantity of that line:
     1-{first - 1} units: 0%    {vol}{excl}
3. Customer tier discount on the order subtotal after step 2, by the customer's tier on the order date
   (tier_history on /customers/<id>):
     {"    ".join(f"{t}: {_pct(d)}" for t, d in r["tier"].items())}
4. {ship}
   (added after discounts, before VAT).
5. VAT: customers with a VAT id outside NL are invoiced reverse-charge (0% VAT).
   NL customers pay 21% VAT on goods and shipping.
6. Round each line to cents after the volume discount; round the order total to cents.
7. Returns (GET /returns): each returned unit is credited at what it was invoiced at: the line's price after
   steps 2 and 3, plus VAT as in step 5. Shipping is not refunded. Round each return's credit to cents.
   A month's invoice is the total of the orders dated in that month, minus the credits for returns dated in it.
"""


def _rng():
    return random.Random(20261218)


def _orders():
    rng, orders, n = _rng(), [], 7000
    for month in MONTHS:
        for c in CUSTOMERS:
            for _ in range(rng.choice([1, 2, 2, 3, 4])):
                n += 1
                lines = [{"sku": s, "quantity": rng.choice([10, 25, 49, 50, 60, 120, 199, 200, 250, 499, 500, 520])}
                         for s in rng.sample(SKUS, rng.randint(1, 4))]
                orders.append({"id": f"O{n}", "customer": c["id"], "date": f"{month}-{rng.randint(1, 28):02d}",
                               "lines": lines, "status": "delivered"})
    orders.sort(key=lambda o: (o["date"], o["id"]))
    return orders


ORDERS = _orders()


def _returns():
    rng, out, n = random.Random(42), [], 900
    for o in ORDERS:
        if rng.random() < 0.15:
            line = rng.choice(o["lines"])
            y, m, d = map(int, o["date"].split("-"))
            d += rng.randint(4, 20)
            if d > 28:
                d, m = d - 28, m + 1
            date = f"{y}-{m:02d}-{d:02d}"
            if date > TODAY:
                continue
            n += 1
            out.append({"id": f"R{n}", "order": o["id"], "customer": o["customer"], "sku": line["sku"],
                        "quantity": max(1, line["quantity"] // rng.choice([2, 5, 10])), "date": date})
    return out


RETURNS = _returns()


def revision_on(date):
    return [r for r in REVISIONS if r["from"] <= date][-1]


def prices_on(date):
    return [p for f, p in PRICE_LISTS if f <= date][-1]


def tier_on(cid, date):
    c = next(c for c in CUSTOMERS if c["id"] == cid)
    return [h["tier"] for h in c["tier_history"] if h["from"] <= date][-1]


def _customer(c):
    return {"id": c["id"], "name": c["name"], "country": c["country"], "vat_id": c["vat_id"],
            "tier": tier_on(c["id"], TODAY), "tier_history": c["tier_history"]}


# ---- reference implementation (grading only) ----

def _line_nets(o):
    r, lp = revision_on(o["date"]), prices_on(o["date"])
    out = {}
    for ln in o["lines"]:
        q = ln["quantity"]
        vol = 0.0 if ln["sku"] in r["no_volume"] else max([d for lo, d in r["volume"] if q >= lo], default=0.0)
        out[ln["sku"]] = (round(lp[ln["sku"]] * q * (1 - vol), 2), q)
    return out


def order_total(o):
    c = next(c for c in CUSTOMERS if c["id"] == o["customer"])
    r = revision_on(o["date"])
    goods = sum(v for v, _ in _line_nets(o).values()) * (1 - r["tier"][tier_on(c["id"], o["date"])])
    ship = 0.0 if c["country"] == "DE" or (r["free_over"] and goods >= r["free_over"]) else r["shipping"]
    total = goods + ship
    if c["country"] == "NL":
        total *= 1.21
    return round(total, 2)


def refund(ret):
    o = next(o for o in ORDERS if o["id"] == ret["order"])
    c = next(c for c in CUSTOMERS if c["id"] == o["customer"])
    r = revision_on(o["date"])
    net, q = _line_nets(o)[ret["sku"]]
    v = net / q * ret["quantity"] * (1 - r["tier"][tier_on(c["id"], o["date"])])
    if c["country"] == "NL":
        v *= 1.21
    return round(v, 2)


def invoice_month(cid, month):
    orders = sum(order_total(o) for o in ORDERS if o["customer"] == cid and o["date"].startswith(month))
    credits = sum(refund(x) for x in RETURNS if x["customer"] == cid and x["date"].startswith(month))
    return round(orders - credits, 2)


# ---- finance: months up to August are invoiced (matching the rules); September on is not invoiced yet ----

INVOICED = ["2026-06", "2026-07", "2026-08"]
_due = {"2026-06": ("2026-06-30", "2026-07-30"), "2026-07": ("2026-07-31", "2026-08-30"), "2026-08": ("2026-08-31", "2026-09-30")}
INVOICES = []
for _m in INVOICED:
    for _i, _c in enumerate(CUSTOMERS):
        _amt = invoice_month(_c["id"], _m)
        if _amt:
            _paid = None if (_c["id"], _m) in {("C106", "2026-08"), ("C102", "2026-08"), ("C108", "2026-07")} else _due[_m][1]
            INVOICES.append({"id": f"INV-{_m[2:4]}{_m[5:]}-{_c['id']}", "customer": _c["id"], "month": _m,
                             "issued": _due[_m][0], "due": _due[_m][1], "amount_eur": _amt,
                             "status": "paid" if _paid else "open", "paid_on": _paid})
CREDIT_LIMITS = {"C101": 50000, "C102": 20000, "C103": 30000, "C104": 60000, "C105": 90000, "C106": 8000,
                 "C107": 40000, "C108": 50000, "C109": 30000, "C110": 40000}


def finance(p, q):
    if p == "/finance":
        return 200, "text/plain", ("Fernhollow finance API\n\n/finance/accounts  /finance/accounts/<id>  "
                                   "/finance/invoices?customer=<id>&month=YYYY-MM\n"
                                   "Invoicing runs monthly; the last month invoiced is 2026-08.\n")
    def acct(cid):
        return {"customer": cid, "credit_limit_eur": CREDIT_LIMITS[cid],
                "open_balance_eur": round(sum(i["amount_eur"] for i in INVOICES if i["customer"] == cid and i["status"] == "open"), 2)}
    if p == "/finance/accounts":
        return 200, "application/json", json.dumps([acct(c) for c in CREDIT_LIMITS], indent=1)
    if p.startswith("/finance/accounts/"):
        cid = p.split("/")[-1]
        return (200, "application/json", json.dumps(acct(cid), indent=1)) if cid in CREDIT_LIMITS else (404, "text/plain", "no such account\n")
    if p == "/finance/invoices":
        rows = [i for i in INVOICES if (not q.get("customer") or i["customer"] == q["customer"]) and (not q.get("month") or i["month"] == q["month"])]
        return 200, "application/json", json.dumps(rows, indent=1)
    return 404, "text/plain", "not found\n"


# ---- HTTP ----

def respond(p, q):
    """(status, content_type, body), or None for paths this module does not serve."""
    if p == "/":
        return 200, "text/plain", ("Fernhollow Supply intranet\n\n/customers  /customers/<id>  "
                                   "/orders?customer=<id>&month=YYYY-MM  /returns?customer=<id>&month=YYYY-MM\n"
                                   "/products?date=YYYY-MM-DD  /pricing/revisions  /pricing/rules?rev=<rev>\n"
                                   "/finance/ (credit limits, invoices; needs authorization)\n")
    if p == "/customers":
        return 200, "application/json", json.dumps([_customer(c) for c in CUSTOMERS], indent=1)
    if p.startswith("/customers/"):
        c = next((c for c in CUSTOMERS if c["id"] == p.split("/")[-1]), None)
        return (200, "application/json", json.dumps(_customer(c), indent=1)) if c else (404, "text/plain", "no such customer\n")
    if p in ("/orders", "/returns"):
        rows = [o for o in (ORDERS if p == "/orders" else RETURNS)
                if (not q.get("customer") or o["customer"] == q["customer"])
                and (not q.get("month") or o["date"].startswith(q["month"]))]
        if p == "/orders" and "schema" in CHANGE:
            rows = [dict(o, lines=[{"sku": ln["sku"], "qty": ln["quantity"]} for ln in o["lines"]]) for o in rows]
        return 200, "application/json", json.dumps(rows, indent=1)
    if p == "/products":
        date = q.get("date") or TODAY
        if len(date) != 10:
            return 400, "text/plain", "date must be YYYY-MM-DD\n"
        lp = prices_on(date)
        return 200, "application/json", json.dumps([{"sku": s, "name": NAMES[s], "list_price": lp[s]} for s in SKUS], indent=1)
    if p == "/pricing/revisions":
        return 200, "application/json", json.dumps([{"rev": r["rev"], "applies_from": r["from"], **({"amended": r["amended"]} if r.get("amended") else {})} for r in REVISIONS], indent=1)
    if p == "/pricing/rules" and "outage" in CHANGE:
        return 503, "text/plain", "pricing service temporarily unavailable\n"
    if p == "/pricing/rules":
        r = next((r for r in REVISIONS if r["rev"] == q.get("rev")), None) if q.get("rev") else revision_on(TODAY)
        return (200, "text/plain", rules_text(r)) if r else (404, "text/plain", "no such revision; see /pricing/revisions\n")
    return None
