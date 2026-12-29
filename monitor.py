#!/usr/bin/env python3
"""
UCC Price Monitor
-----------------
Reads the exact product pages listed in products.json (UCC, Ryans, Star Tech,
Techland), checks the SKU / part number on each page, reads the price, and
sends a Telegram message when something changes.

Run:  python monitor.py            (sends Telegram messages, saves state.json)
      python monitor.py --dry-run  (prints only, saves nothing)
"""
import json
import os
import re
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

BASE = os.path.dirname(os.path.abspath(__file__))
PRODUCTS_FILE = os.getenv("PRODUCTS_FILE", os.path.join(BASE, "products.json"))
STATE_FILE = os.getenv("STATE_FILE", os.path.join(BASE, "state.json"))
HISTORY_FILE = os.getenv("HISTORY_FILE", os.path.join(BASE, "price_history.json"))

SITE_ORDER = ["UCC", "Ryans", "Star Tech", "Techland"]
MIN_PRICE, MAX_PRICE = 5_000, 2_000_000
BIG_JUMP = 0.30  # flag price changes bigger than 30 percent
SUSPECT_JUMP = 1.0  # >100% change vs last verified price: treat as parse error, do not record

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
BLOCK_MARKERS = ("just a moment", "attention required", "cf-chl", "captcha",
                 "access denied", "enable javascript and cookies", "bot detection")

PROBLEM_TEXT = {
    "BLOCKED": "website blocked the bot (bot check)",
    "ERROR": "cannot open the page",
    "NO_PRICE": "price not found on the page",
    "SKU_MISMATCH": "page shows a DIFFERENT SKU",
    "SKU_UNVERIFIED": "SKU could not be confirmed; price not compared",
    "SPEC_MISMATCH": "specification fallback verification failed; price not compared",
    "NO_MATCH": "same-SKU product page not found",
    "UNVERIFIED_NAME": "product name could not be confirmed; price not recorded",
    "SUSPECT_PRICE": "price looks like a parsing error; not recorded",
}


# ------------------------------------------------------------------ helpers
def norm(value):
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def is_degenerate_name(name):
    """True for names like "Acer" that cannot identify a product (usually a
    category/brand page mistaken for a product page)."""
    words = re.findall(r"[A-Za-z0-9]+", str(name or ""))
    return len(words) < 3


def money(n):
    return f"৳{int(n):,}"


def to_int(value):
    try:
        v = int(round(float(str(value).replace(",", "").strip())))
    except (ValueError, TypeError):
        return None
    return v if MIN_PRICE <= v <= MAX_PRICE else None


class FetchError(Exception):
    def __init__(self, kind, msg):
        super().__init__(msg)
        self.kind, self.msg = kind, msg


def looks_blocked(text):
    head = (text or "")[:6000].lower()
    return any(m in head for m in BLOCK_MARKERS)


def fetch(url, session):
    last = FetchError("ERROR", "unknown error")
    for attempt in range(3):
        try:
            r = session.get(url, headers=HEADERS, timeout=(10, 25))
        except requests.RequestException as exc:
            last = FetchError("ERROR", str(exc)[:120])
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code in (403, 429) or (r.status_code == 503 and looks_blocked(r.text)):
            raise FetchError("BLOCKED", f"HTTP {r.status_code}")
        if r.status_code == 404:
            raise FetchError("ERROR", "HTTP 404 (page removed or link changed)")
        if r.status_code >= 400:
            last = FetchError("ERROR", f"HTTP {r.status_code}")
            time.sleep(2 * (attempt + 1))
            continue
        if len(r.text) < 30_000 and looks_blocked(r.text):
            raise FetchError("BLOCKED", "bot check page")
        return r.text
    raise last


# ------------------------------------------------------------------ parsing
AMT_RE = re.compile(r"(?:৳|Tk\s*|BDT)\s*(\d[\d,]+)|(\d[\d,]+)\s*(?:৳|Tk\b|BDT)", re.I)
SKU_RE = re.compile(
    r"\b(?:SKU|MPN|Part\s*(?:No\.?|Number|#)(?:\s*/\s*MPN)?)\s*[:#\-]?\s*"
    r"([A-Za-z0-9](?=[A-Za-z0-9.\-/_]*\d)[A-Za-z0-9.\-/_]{3,})", re.I)
PRICE_SELECTORS = [".price-new", ".special-price", "[itemprop=price]",
                   ".product-price", ".price"]


def visible_text(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["head", "script", "style", "noscript", "template"]):
        tag.decompose()
    return re.sub(r"\s+", " ", soup.get_text(" ", strip=True))


def price_from_meta(soup):
    for tag in soup.select('meta[property="product:price:amount"], '
                           'meta[property="og:price:amount"], meta[itemprop="price"]'):
        v = to_int(tag.get("content"))
        if v:
            return v
    return None


def price_from_jsonld(soup):
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or tag.get_text() or "")
        except ValueError:
            continue
        stack = [data]
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack.extend(d)
            elif isinstance(d, dict):
                for key in ("price", "lowPrice"):
                    v = to_int(d.get(key))
                    if v:
                        return v
                stack.extend(x for x in d.values() if isinstance(x, (dict, list)))
    return None


def price_from_text(text, anchor):
    """First price after the product heading. If an old price is followed
    right away by a lower price, the lower one is the selling price."""
    start = text.find(anchor) if anchor else -1
    start = max(start, 0)
    found = []
    for m in AMT_RE.finditer(text, start):
        v = to_int((m.group(1) or m.group(2)))
        if v:
            found.append((v, m.start(), m.end()))
        if len(found) == 2:
            break
    if not found:
        return None
    if len(found) == 2:
        (v1, _, e1), (v2, s2, _) = found
        if s2 - e1 < 25 and 0.6 * v1 <= v2 < v1:
            return v2
    return found[0][0]


def price_from_selectors(soup):
    for sel in PRICE_SELECTORS:
        for tag in soup.select(sel):
            v = to_int(tag.get("content")) or to_int(re.sub(r"[^\d.]", "", tag.get_text(" ")))
            if v:
                return v
    return None


# Star Tech's meta/OG price is the regular price; the displayed selling
# (cash/special) price in the product price block can be lower, e.g.
# Aspire 3 A325-53-i3 meta ৳72,500 vs displayed ৳70,000 (2026-12-29).
# The price block shows the selling price first, then the regular price,
# with "Save: ..." and EMI amounts nearby that must never be recorded.
SELLING_LABEL_RE = re.compile(
    r"\b(special|cash\s*discount|discount|selling|offer)\s+price\s*[:\-]?\s*"
    r"(?:৳|Tk\.?|BDT)?\s*(\d[\d,]+)", re.I)
PLAIN_PRICE_LABEL_RE = re.compile(
    r"\bprice\s*[:\-]\s*(?:৳|Tk\.?|BDT)?\s*(\d[\d,]+)", re.I)
NON_PRICE_CONTEXT_RE = re.compile(
    r"\b(save|emi|installment|gift|voucher)\b[^0-9]{0,20}$", re.I)


def _plausible_selling(value, meta_price):
    """A selling price close to (but not above) the regular/meta price.
    The 0.6 floor also excludes Save amounts and EMI monthly amounts,
    which are far below the product price."""
    if not value:
        return False
    if meta_price:
        return 0.6 * meta_price <= value <= meta_price
    return True


def _displayed_amounts(window):
    """Currency amounts in the price-block window, excluding amounts
    labelled as savings, EMI/installments or gift vouchers."""
    amounts = []
    for m in AMT_RE.finditer(window):
        value = to_int(m.group(1) or m.group(2))
        if not value:
            continue
        before = window[max(0, m.start() - 40):m.start()]
        after = window[m.end():m.end() + 30].lower()
        if NON_PRICE_CONTEXT_RE.search(before):
            continue
        if re.match(r"\s*(/month|per month|gift|voucher)", after):
            continue
        amounts.append((value, m.start(), m.end()))
    return amounts


def price_from_startech_display(soup, text, h1text, meta_price):
    """Displayed selling price from a Star Tech product page, or None.

    Only the price block after the product heading (up to the
    Specification section) is considered, so related-product prices
    further down the page cannot be picked up."""
    # 1. Explicit selling-price markup, if the theme provides it.
    for sel in (".price-new", ".special-price"):
        for tag in soup.select(sel):
            match = AMT_RE.search(tag.get_text(" ", strip=True))
            value = to_int(match.group(1) or match.group(2)) if match else None
            if _plausible_selling(value, meta_price):
                return value

    start = text.find(h1text) if h1text else -1
    if start < 0:
        return None
    window = text[start:start + 3000]
    spec_at = window.find(" Specification ")
    if spec_at > 0:
        window = window[:spec_at]

    # 2. Explicit "Special Price:"-style labels, then a plain "Price:"
    #    label that is not part of "Regular Price:".
    for match in SELLING_LABEL_RE.finditer(window):
        value = to_int(match.group(2))
        if _plausible_selling(value, meta_price):
            return value
    for match in PLAIN_PRICE_LABEL_RE.finditer(window):
        if re.search(r"\b(regular|special|discount|selling|offer)\s+$",
                     window[max(0, match.start() - 20):match.start()], re.I):
            continue
        value = to_int(match.group(1))
        if _plausible_selling(value, meta_price):
            return value

    # 3. Unlabelled price block: selling price first, regular price
    #    (the meta price) right after it; or regular first, then selling.
    amounts = _displayed_amounts(window)
    if not amounts:
        return None
    first = amounts[0][0]
    if meta_price and first == meta_price:
        if len(amounts) > 1:
            second, second_start, _ = amounts[1]
            if (second_start - amounts[0][2] < 200
                    and second < meta_price
                    and _plausible_selling(second, meta_price)):
                return second
        return meta_price  # no discount displayed
    if _plausible_selling(first, meta_price):
        if meta_price or (len(amounts) > 1 and amounts[1][0] > first
                          and amounts[1][1] - amounts[0][2] < 200):
            return first
    return None


def check_site(site, url, expected_norm, session, expected_identity=None, match_method=None):
    res = {"site": site, "url": url, "status": "OK", "price": None,
           "sku_found": None, "sku_status": "UNVERIFIED", "error": ""}
    try:
        html = fetch(url, session)
    except FetchError as exc:
        res.update(status=exc.kind, error=exc.msg)
        return res

    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.find("h1")
    h1text = re.sub(r"\s+", " ", h1.get_text(" ", strip=True)) if h1 else ""
    text = visible_text(html)
    if is_degenerate_name(h1text):
        res.update(status="UNVERIFIED_NAME",
                   error=f"page heading {h1text!r} does not identify a product")
        return res

    meta_price = price_from_meta(soup)
    if site == "Star Tech":
        # Meta/OG carries the regular price; prefer the displayed
        # selling price when the page shows a lower one.
        price = (price_from_startech_display(soup, text, h1text, meta_price)
                 or meta_price or price_from_jsonld(soup)
                 or price_from_text(text, h1text) or price_from_selectors(soup))
    else:
        price = (meta_price or price_from_jsonld(soup)
                 or price_from_text(text, h1text) or price_from_selectors(soup))
    labeled = [v.strip(".") for v in SKU_RE.findall(text) if not v.strip(".").isdigit()]
    first = labeled[0] if labeled else None
    res["sku_found"] = first

    if expected_norm:
        if first:
            res["sku_status"] = "VERIFIED" if norm(first) == expected_norm else "MISMATCH"
        else:
            res["sku_status"] = "PRESENT" if expected_norm in norm(text) else "UNVERIFIED"

    if match_method in ("SPEC_MATCH", "KNOWN_URL") and expected_identity:
        from spec_matcher import LaptopIdentity, extract_identity, compare_laptops
        candidate = extract_identity(h1text, text)
        reference = LaptopIdentity(**{k: expected_identity.get(k) for k in LaptopIdentity.__dataclass_fields__})
        decision = compare_laptops(reference, candidate)
        # A known-URL page may verify by exact manufacturer SKU even when
        # its spec text is too thin for a full spec fingerprint.
        if (not decision["matched"] and match_method == "KNOWN_URL"
                and res["sku_status"] in ("VERIFIED", "PRESENT")):
            decision = {"matched": True, "method": "KNOWN_URL", "reasons": []}
        if not decision["matched"]:
            res["status"] = "SPEC_MISMATCH"
            res["error"] = "; ".join(decision.get("reasons", []))
            price = None
        else:
            res["sku_status"] = match_method

    if res["status"] == "SPEC_MISMATCH":
        pass
    elif res["sku_status"] == "MISMATCH":
        res["status"] = "SKU_MISMATCH"
        res["error"] = f"page SKU is {first}"
        price = None
    elif expected_norm and res["sku_status"] == "UNVERIFIED":
        res["status"] = "SKU_UNVERIFIED"
        res["error"] = "page did not expose the expected SKU"
        price = None
    elif price is None:
        res["status"] = "NO_PRICE"
    res["price"] = price
    return res


# ------------------------------------------------------------------ messages
def relation(price, ucc_price):
    if ucc_price is None or price is None:
        return ""
    diff = price - ucc_price
    if diff == 0:
        return "✅ same as UCC"
    if diff < 0:
        return f"🔴 {money(-diff)} cheaper than UCC"
    return f"🟢 {money(diff)} higher than UCC"


def now_lines(urls, entries):
    ucc_price = (entries.get("UCC") or {}).get("price")
    lines = []
    for site in SITE_ORDER:
        if site not in urls:
            continue
        e = entries.get(site) or {}
        price, status = e.get("price"), e.get("status", "ERROR")
        if status == "OK" and price:
            tag = "(our price)" if site == "UCC" else relation(price, ucc_price)
            warn = " ⚠️SKU not confirmed" if e.get("sku_status") == "UNVERIFIED" else ""
            lines.append(f"{site}: {money(price)} {tag}{warn}".rstrip())
        else:
            seen = f", last verified {e['last_seen']}" if e.get("last_seen") else ""
            last = f" | stale last known {money(price)}{seen} (not current)" if price else ""
            lines.append(f"{site}: ⚠️ {PROBLEM_TEXT.get(status, status)}{last}")
    return "\n".join(lines)


# ------------------------------------------------------------------ core
def run(products, state, fetch_session, now, force_report=False, sleep=1.5):
    """Returns (messages, new_state). No file or network writes here."""
    first_run = not state
    new_state, messages = {}, []
    category_blocks = {}  # site -> error, reported once per run
    today = now.strftime("%Y-%m-%d")
    stamp = now.strftime("%d %b %Y, %I:%M %p")

    for p in products:
        urls = p["urls"]
        key = p.get("id") or urls["UCC"]
        title = p.get("name") or urls["UCC"]
        expected = norm(p.get("sku")) or None
        display_sku = p.get("sku")

        results = {}
        for site in SITE_ORDER:
            page_url = urls.get(site)
            if not page_url:
                site_error = p.get("site_errors", {}).get(site)
                results[site] = {"site": site, "url": "",
                                 "status": "BLOCKED" if site_error else "NO_MATCH",
                                 "price": None, "sku_found": None,
                                 "sku_status": "UNVERIFIED",
                                 "category_block": bool(site_error),
                                 "error": site_error or "No exact SKU or verified specification match found"}
                continue
            res = check_site(site, page_url, expected, fetch_session,
                             p.get("identity"), p.get("match_methods", {}).get(site))
            results[site] = res
            if site == "UCC" and not expected and res["sku_found"]:
                expected, display_sku = norm(res["sku_found"]), res["sku_found"]
            time.sleep(sleep)

        if is_degenerate_name(title):
            for res in results.values():
                if res["status"] == "OK":
                    res.update(status="UNVERIFIED_NAME", price=None,
                               error=f"catalogue name {title!r} does not identify a product")
        prev_all = state.get(key, {})
        entries, changes, problems, recovered = {}, [], [], []

        for site, res in results.items():
            prev = prev_all.get(site, {})
            e = dict(prev)
            old = prev.get("price")
            if (res["status"] == "OK" and old and res["price"]
                    and abs(res["price"] - old) / old > SUSPECT_JUMP):
                # e.g. a category page price (279900) replacing a laptop price.
                res = dict(res, status="SUSPECT_PRICE", price=None,
                           error=f"parsed {money(res['price'])} vs last verified {money(old)}")
            if res["status"] == "OK":
                new = res["price"]
                if old is not None and old != new:
                    changes.append((site, old, new))
                    e["last_change"] = today
                if prev.get("alerted"):
                    recovered.append(site)
                e.update(price=new, status="OK", fails=0, alerted=False,
                         sku_status=res["sku_status"], last_seen=today)
            elif res.get("category_block") or res["status"] == "NO_MATCH":
                # Site-level absence/block, not a per-product page failure:
                # do not inflate fail counts run after run, and do not send
                # one alert per product (category blocks are summarised once
                # per run below; NO_MATCH is shown in reports).
                e.update(status=res["status"], sku_status=res["sku_status"])
                e.setdefault("fails", 0)
            else:
                fails = prev.get("fails", 0) + 1
                e.update(status=res["status"], fails=fails, sku_status=res["sku_status"])
                limit = 1 if res["status"] in ("SKU_MISMATCH", "UNVERIFIED_NAME", "SUSPECT_PRICE") else 2
                if fails >= limit and not prev.get("alerted"):
                    problems.append((site, res))
                    e["alerted"] = True
            entries[site] = e
        new_state[key] = entries
        for site, res in results.items():
            if res.get("category_block"):
                category_blocks[site] = res["error"]

        # ---- build message for this product
        head = f"{title}\nSKU: {display_sku or 'unknown'}"
        link_sites = []
        parts = []
        for site, old, new in changes:
            diff = new - old
            arrow, word = ("🔻", "DOWN") if diff < 0 else ("🔺", "UP")
            flag = "  ⚠️ big change, please verify" if abs(diff) / old > BIG_JUMP else ""
            parts.append(f"{arrow} {site} price {word}: {money(old)} → {money(new)} "
                         f"({'-' if diff < 0 else '+'}{money(abs(diff))}){flag}")
            link_sites.append(site)
        for site, res in problems:
            extra = f" ({res['error']})" if res["error"] else ""
            parts.append(f"⚠️ {site}: {PROBLEM_TEXT.get(res['status'], res['status'])}{extra}")
            link_sites.append(site)
        for site in recovered:
            parts.append(f"✅ {site} can be read again")

        if parts:
            links = "\n".join(f"{s}: {urls[s]}" for s in link_sites if s in urls)
            messages.append(f"{head}\n\n" + "\n".join(parts) + "\n\nNow:\n"
                            + now_lines(urls, entries) + (f"\n\n{links}" if links else "")
                            + f"\n\n🕒 {stamp}")
        elif first_run or force_report:
            title_line = "✅ Monitoring started" if first_run else "📊 Price report"
            messages.append(f"{title_line}\n{head}\n\n" + now_lines(urls, entries)
                            + f"\n\n🕒 {stamp}")

    # One clear site-level alert when a retailer category becomes blocked
    # (or recovers), instead of a problem alert for every product.
    meta = dict(state.get("_meta", {})) if isinstance(state.get("_meta", {}), dict) else {}
    prev_blocks = meta.get("category_blocks", {}) if isinstance(meta.get("category_blocks", {}), dict) else {}
    for site, error in sorted(category_blocks.items()):
        if prev_blocks.get(site) != error:
            messages.append(f"⚠️ {site}: category page unavailable ({error}). "
                            f"{site} prices cannot be checked until this clears; "
                            f"any older {site} prices are stale, not current.\n\n🕒 {stamp}")
    for site in sorted(set(prev_blocks) - set(category_blocks)):
        messages.append(f"✅ {site}: category page can be read again\n\n🕒 {stamp}")
    meta["category_blocks"] = category_blocks
    new_state["_meta"] = meta
    return messages, new_state


# ------------------------------------------------------------------ io
def send_telegram(text, token, chat_id):
    for i in range(0, len(text), 3900):
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={"chat_id": chat_id, "text": text[i:i + 3900],
                  "disable_web_page_preview": "true"},
            timeout=20)
        r.raise_for_status()
        if not r.json().get("ok"):
            raise RuntimeError(f"Telegram rejected the message: {r.text[:200]}")


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return default
    except (ValueError, UnicodeDecodeError, OSError) as exc:
        print(f"Warning: {path} is unreadable ({exc}); starting from empty data.")
        return default
    if not isinstance(data, type(default)):
        print(f"Warning: {path} has unexpected type {type(data).__name__}; starting from empty data.")
        return default
    return data


def update_price_history(history, products, new_state, now):
    """Append one entry per product when its verified prices change.

    Format: {product_id: {"name":..., "sku":..., "entries":
    [{"date": iso, "prices": {site: price}}]}}. Legacy values (the old
    hand-written dicts) are preserved under "legacy". Only prices with
    status OK in new_state are recorded; stale prices are never re-dated.
    Returns True if history changed."""
    changed = False
    for product in products:
        key = product.get("id")
        if not key:
            continue
        entries_state = new_state.get(key, {})
        prices = {site: e["price"] for site, e in entries_state.items()
                  if isinstance(e, dict) and e.get("status") == "OK" and e.get("price")}
        if not prices:
            continue
        record = history.get(key)
        if not isinstance(record, dict) or "entries" not in record:
            record = {"legacy": record} if record else {}
            record["entries"] = []
            history[key] = record
        record["name"] = product.get("name")
        record["sku"] = product.get("sku")
        last = record["entries"][-1]["prices"] if record["entries"] else None
        if last != prices:
            record["entries"].append({"date": now.isoformat(), "prices": prices})
            changed = True
    return changed


def save_json_atomic(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, path)


def main():
    dry = "--dry-run" in sys.argv
    token, chat_id = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not dry and not (token and chat_id):
        sys.exit("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID. "
                 "Add them as GitHub Secrets, or use --dry-run.")

    from catalog import build_catalog
    products = build_catalog(write_products=not dry)
    if not products:
        sys.exit("UCC catalogue discovery returned no products.")
    state = load_json(STATE_FILE, {})
    force = os.getenv("FORCE_REPORT", "").lower() in ("1", "true", "yes")
    now = datetime.now(ZoneInfo("Asia/Dhaka"))

    with requests.Session() as session:
        messages, new_state = run(products, state, session, now, force_report=force)

    # Send one guaranteed baseline summary after the first successful scan,
    # even if an older state.json already exists from a previous monitor version.
    meta = state.get("_meta", {}) if isinstance(state.get("_meta", {}), dict) else {}
    if not meta.get("baseline_sent") or force:
        rows = []
        for product in products:
            key = product.get("id")
            entries = new_state.get(key, {})
            rows.append(f"{product.get('name', key)} | SKU: {product.get('sku') or 'not listed'}")
            rows.append(now_lines(product.get("urls", {}), entries))
        summary = ("📊 UCC Acer Price Monitor baseline\n"
                   f"Products scanned: {len(products)}\n\n" + "\n\n".join(rows)
                   + f"\n\n🕒 {now.strftime('%d %b %Y, %I:%M %p')}")
        messages.insert(0, summary)
        new_state["_meta"] = {**new_state.get("_meta", {}), **meta,
                              "baseline_sent": True, "baseline_date": now.isoformat()}
    else:
        new_state["_meta"] = {**meta, **new_state.get("_meta", {})}

    for m in messages:
        if dry:
            print(m, "\n" + "-" * 40)
        else:
            send_telegram(m, token, chat_id)   # if this fails, state is NOT saved
    print(f"Done. Messages: {len(messages)}")

    if not dry:
        history = load_json(HISTORY_FILE, {})
        if update_price_history(history, products, new_state, now):
            save_json_atomic(HISTORY_FILE, history)
        if new_state != state:
            save_json_atomic(STATE_FILE, new_state)


if __name__ == "__main__":
    main()
