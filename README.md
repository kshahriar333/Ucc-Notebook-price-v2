# UCC Acer Laptop Price Monitor

This monitor is intentionally limited to **Acer laptops only**.

## Product sources

- UCC source category: https://www.ucc.com.bd/laptops
  - The crawler opens the UCC laptop listing and keeps only product detail pages identified as Acer.
  - Non-Acer products, including motherboard/model pages such as Z590 and Z690, are excluded.
- Ryans Acer category: https://www.ryans.com/category/all-laptop-acer
- Star Tech Acer category: https://www.startech.com.bd/acer-laptop
- Techland Acer category: https://www.techlandbd.com/shop-laptop-computer/brand-laptops/shop-acer-laptop

Competitor products are discovered only from the three Acer category pages above. The monitor does not search the retailers' general laptop catalogues.

## Matching and alerts

1. Read the UCC Acer product title, SKU/MPN/Part Number and current price.
2. Build an index of Acer product pages from each supplied retailer category.
3. Match by exact normalized manufacturer SKU / Part Number first. A retailer's internal numeric "Product Code" (Star Tech prints one on every page) is not a manufacturer SKU and is ignored. If a manufacturer SKU is missing on either side, use a strict Acer specification fallback: series/model, full processor, RAM capacity/type, and storage capacity/type (including PCIe/Gen3/Gen4 NVMe wording and retailer spec-table formats). If both sides show different manufacturer SKUs, reject the match.
4. Missing required specifications or conflicting processor/RAM/storage/model means no price comparison. Each accepted fallback is marked `SPEC_MATCH` and re-verified before reading its price. A small hand-verified URL list (`KNOWN_URLS` in `catalog.py`) is tried last and only accepted after the fetched page re-verifies against the UCC reference; it is skipped for a retailer whose category page is blocked.
5. For Star Tech, record the displayed selling (special/cash) price from the product price block when it is lower than the page's meta/OG price, which carries the regular price; Save/EMI amounts are never recorded as the price. Other retailers keep meta/structured-data price priority.
6. Save previous verified prices in `state.json`.
7. Send Telegram alerts when a verified price changes, a monitored page repeatedly fails, or a page recovers.

The first successful run sends one Telegram baseline summary even if an older `state.json` already exists. Later runs send price-change/recovery alerts rather than repeating the baseline. Unmatched products are reported as not found/unverified; the system does not invent competitor prices.

## Schedule and setup

GitHub Actions runs every 6 hours and also runs after changes are pushed to `main`.

Required repository Actions secrets:
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

Enable **Settings → Actions → General → Workflow permissions → Read and write permissions** so the workflow can save `products.json`, `state.json` and `price_history.json`.

`price_history.json` is appended by the monitor whenever a product's verified (status OK) prices change; older hand-written entries are preserved under each product's `legacy` key. A retailer category block (e.g. Ryans HTTP 403) is reported once per site, not once per product, and stale prices are labelled stale with their last-verified date. Prices that jump more than 100% from the last verified price, or come from a page whose heading does not identify a product, are treated as parsing errors and are not recorded.

## Run locally

```bash
pip install -r requirements.txt
python -m py_compile monitor.py catalog.py
python tests/test_monitor.py
python tests/test_catalog.py
python tests/test_spec_matcher.py
python monitor.py --dry-run
```

The dry run accesses live pages but does not send Telegram messages and does not modify `products.json`, `state.json` or `price_history.json`.

## Coverage notes

A product without a visible UCC SKU, a retailer listing without the same SKU, a blocked retailer page, or a changed site layout remains unverified. Check the Actions logs for exact counts and skipped pages. Retailer category structures and anti-bot protections can change; full coverage cannot be assumed until the live run reports its counts.
