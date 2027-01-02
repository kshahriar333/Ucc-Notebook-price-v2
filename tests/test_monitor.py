import unittest
import os
import sys
from datetime import datetime
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import monitor

SKU = "UN.35MSI.02B"

def page(price=77500, sku=SKU):
    return f"""<html><head><meta property="product:price:amount" content="{price}"></head>
    <body><h1>Acer Aspire 15 AS15-42-R5</h1><p>Part No: {sku}</p></body></html>"""

class FakeResponse:
    def __init__(self, text, status=200):
        self.text, self.status_code = text, status

class FakeSession:
    def __init__(self, pages):
        self.pages = pages
    def get(self, url, headers=None, timeout=None):
        if url not in self.pages:
            return FakeResponse("Just a moment...", 403)
        return FakeResponse(self.pages[url])

class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.urls = {"UCC":"ucc", "Ryans":"ryans", "Star Tech":"star", "Techland":"tech"}
        self.product = [{"id":SKU, "name":"Acer Aspire 15", "sku":SKU, "urls":self.urls}]
        self.now = datetime(2026,11,25,14,0)
        self.pages = {url:page() for url in self.urls.values()}

    def test_sku_and_price_parse(self):
        r = monitor.check_site("Ryans","ryans",monitor.norm(SKU),FakeSession(self.pages))
        self.assertEqual(r["price"],77500)
        self.assertEqual(r["sku_status"],"VERIFIED")

    def test_wrong_sku_never_compares_price(self):
        pages=dict(self.pages); pages["star"]=page(57900,"UN.35MSI.00M")
        r=monitor.check_site("Star Tech","star",monitor.norm(SKU),FakeSession(pages))
        self.assertEqual(r["status"],"SKU_MISMATCH")
        self.assertIsNone(r["price"])

    def test_unverified_sku_never_compares_price(self):
        pages=dict(self.pages); pages["star"]="<html><h1>Acer Aspire 15</h1><p>Price ৳77,500</p></html>"
        r=monitor.check_site("Star Tech","star",monitor.norm(SKU),FakeSession(pages))
        self.assertEqual(r["status"],"SKU_UNVERIFIED")
        self.assertIsNone(r["price"])

    def test_price_drop_alert(self):
        first,_=monitor.run(self.product,{},FakeSession(self.pages),self.now,sleep=0)
        self.assertTrue(first and "Monitoring started" in first[0])
        changed=dict(self.pages); changed["star"]=page(74500)
        alerts,_=monitor.run(self.product,monitor.run(self.product,{},FakeSession(self.pages),self.now,sleep=0)[1],FakeSession(changed),self.now,sleep=0)
        self.assertTrue(any("Star Tech price DOWN" in msg for msg in alerts))

    def test_missing_competitor_is_explicit(self):
        p=[{"id":SKU,"name":"Acer Aspire 15","sku":SKU,
            "urls":{"UCC":"ucc","Ryans":"ryans","Star Tech":"","Techland":"tech"}}]
        msgs,_=monitor.run(p,{},FakeSession(self.pages),self.now,sleep=0)
        self.assertTrue(any("same-SKU product page not found" in msg for msg in msgs))


class ReviewFixTests(unittest.TestCase):
    def setUp(self):
        self.urls = {"UCC":"ucc", "Ryans":"ryans", "Star Tech":"star", "Techland":"tech"}
        self.product = [{"id":SKU, "name":"Acer Aspire 15 AS15-42", "sku":SKU, "urls":self.urls}]
        self.now = datetime(2026,12,28,18,0)
        self.pages = {url:page() for url in self.urls.values()}

    def test_degenerate_heading_price_not_recorded(self):
        pages=dict(self.pages)
        pages["ucc"]=f'<html><body><h1>Acer</h1><p>Part No: {SKU}</p><p>৳279,900</p></body></html>'
        r=monitor.check_site("UCC","ucc",monitor.norm(SKU),FakeSession(pages))
        self.assertEqual(r["status"],"UNVERIFIED_NAME")
        self.assertIsNone(r["price"])

    def test_degenerate_catalogue_name_not_recorded(self):
        p=[dict(self.product[0], name="Acer")]
        _,state=monitor.run(p,{},FakeSession(self.pages),self.now,sleep=0)
        self.assertEqual(state[SKU]["UCC"]["status"],"UNVERIFIED_NAME")
        self.assertNotIn("price",state[SKU]["UCC"])

    def test_suspect_price_jump_not_recorded(self):
        _,state=monitor.run(self.product,{},FakeSession(self.pages),self.now,sleep=0)
        changed=dict(self.pages); changed["ucc"]=page(279900)
        msgs,state2=monitor.run(self.product,state,FakeSession(changed),self.now,sleep=0)
        self.assertEqual(state2[SKU]["UCC"]["price"],77500)
        self.assertEqual(state2[SKU]["UCC"]["status"],"SUSPECT_PRICE")
        self.assertTrue(any("parsing error" in m for m in msgs))

    def test_category_block_reported_once_and_fails_not_inflated(self):
        products=[dict(self.product[0], id=f"P{i}", sku=SKU,
                       urls={"UCC":"ucc","Ryans":"","Star Tech":"star","Techland":"tech"},
                       site_errors={"Ryans":"Category unavailable: HTTP 403"}) for i in range(3)]
        msgs,state=monitor.run(products,{},FakeSession(self.pages),self.now,sleep=0)
        block_msgs=[m for m in msgs if "category page unavailable" in m]
        self.assertEqual(len(block_msgs),1)
        msgs2,state2=monitor.run(products,state,FakeSession(self.pages),self.now,sleep=0)
        self.assertEqual([m for m in msgs2 if "category page unavailable" in m],[])
        for i in range(3):
            self.assertEqual(state2[f"P{i}"]["Ryans"].get("fails",0),0)
            self.assertEqual(state2[f"P{i}"]["Star Tech"].get("fails",0),0)

    def test_no_match_fails_not_inflated(self):
        p=[dict(self.product[0], urls={"UCC":"ucc","Ryans":"","Star Tech":"","Techland":"tech"})]
        _,state=monitor.run(p,{},FakeSession(self.pages),self.now,sleep=0)
        _,state=monitor.run(p,state,FakeSession(self.pages),self.now,sleep=0)
        self.assertEqual(state[SKU]["Ryans"].get("fails",0),0)

    def test_stale_price_labelled_not_current(self):
        lines=monitor.now_lines(self.urls,{"UCC":{"status":"OK","price":77500},
            "Ryans":{"status":"BLOCKED","price":75990,"last_seen":"2026-12-01"}})
        self.assertIn("stale last known",lines)
        self.assertIn("not current",lines)
        self.assertIn("2026-12-01",lines)

    def test_load_json_corrupt_returns_default(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w",suffix=".json",delete=False) as f:
            f.write("{not json"); path=f.name
        self.assertEqual(monitor.load_json(path,{}),{})

    def test_price_history_appended_only_on_change_and_legacy_kept(self):
        history={SKU:{"ucc":70000,"retailers":{}}}
        _,state=monitor.run(self.product,{},FakeSession(self.pages),self.now,sleep=0)
        self.assertTrue(monitor.update_price_history(history,self.product,state,self.now))
        self.assertEqual(history[SKU]["legacy"]["ucc"],70000)
        self.assertEqual(history[SKU]["entries"][-1]["prices"]["UCC"],77500)
        self.assertFalse(monitor.update_price_history(history,self.product,state,self.now))
        self.assertEqual(len(history[SKU]["entries"]),1)


class KnownUrlMonitorTests(unittest.TestCase):
    def test_known_url_star_tech_page_price_read(self):
        identity = {"brand": "Acer", "series": "ASPIRE 15", "model": "AS15-42",
                    "processor": "RYZEN 5 7430U", "ram_gb": 16, "ram_type": "DDR4",
                    "storage_gb": 512, "storage_type": "SSD", "sku": SKU}
        html = """<html><head><meta property="product:price:amount" content="76900"></head>
        <body><h1>Acer Aspire 15 AS15-42-R5 Ryzen 5 7430U 15.6 FHD Laptop</h1>
        <p>Product Code: 31245</p><p>RAM 16GB RAM Type DDR4
        Storage Type PCIe Gen3 NVMe SSD Storage Capacity 512GB</p></body></html>"""
        r = monitor.check_site("Star Tech", "star", monitor.norm(SKU),
                               FakeSession({"star": html}), identity, "KNOWN_URL")
        self.assertEqual(r["status"], "OK")
        self.assertEqual(r["price"], 76900)
    def test_known_url_wrong_spec_price_not_compared(self):
        identity = {"brand": "Acer", "series": "ASPIRE 15", "model": "AS15-42",
                    "processor": "RYZEN 5 7430U", "ram_gb": 16, "ram_type": "DDR4",
                    "storage_gb": 512, "storage_type": "SSD", "sku": SKU}
        html = """<html><body><h1>Acer Aspire 15 AS15-42-R5 Ryzen 5 7430U Laptop</h1>
        <p>Product Code: 31245</p><p>RAM 8GB RAM Type DDR4
        Storage 512GB PCIe Gen3 NVMe SSD</p><p>৳69,900</p></body></html>"""
        r = monitor.check_site("Star Tech", "star", monitor.norm(SKU),
                               FakeSession({"star": html}), identity, "KNOWN_URL")
        self.assertEqual(r["status"], "SPEC_MISMATCH")
        self.assertIsNone(r["price"])

class StarTechSellingPriceTests(unittest.TestCase):
    """Star Tech meta/OG price is the regular price; the displayed
    selling price in the price block must win (2026-12-29 examples:
    A325-53-i3 meta 72500 vs displayed 70000)."""
    def star_page(self, meta, body, sku="UN.34YSI.025"):
        return (f'<html><head><meta property="product:price:amount" '
                f'content="{meta}"></head><body>'
                f'<h1>Acer Aspire 3 A325-53-i3 Core i3 Laptop</h1>{body}'
                f'<p>Product Code: 52663</p><p>Part No: {sku}</p>'
                f'</body></html>')

    def check(self, html, site="Star Tech", sku="UN.34YSI.025"):
        return monitor.check_site(site, "star", monitor.norm(sku),
                                  FakeSession({"star": html}))

    def test_discounted_displayed_price_beats_meta(self):
        html = self.star_page(72500, "<p>70,000৳ 72,500৳</p><p>Save: 2,500৳</p>")
        r = self.check(html)
        self.assertEqual(r["status"], "OK")
        self.assertEqual(r["price"], 70000)

    def test_labelled_special_price_beats_meta(self):
        html = self.star_page(
            115000,
            "<p>Regular Price: 115,000৳</p><p>Special Price: 112,500৳</p>"
            "<p>Save: 2,500৳</p>", sku="A715-79G")
        r = self.check(html, sku="A715-79G")
        self.assertEqual(r["price"], 112500)

    def test_no_discount_meta_equals_displayed(self):
        html = self.star_page(76900, "<p>76,900৳</p>", sku=SKU)
        r = self.check(html, sku=SKU)
        self.assertEqual(r["price"], 76900)

    def test_emi_and_save_amounts_never_picked(self):
        html = self.star_page(
            72500,
            "<p>Save: 2,500৳</p><p>EMI starts at 6,042৳/month</p>"
            "<p>Price: 70,000৳</p><p>Regular Price: 72,500৳</p>"
            "<p>Gift: 1000 Tk Star Tech Gift Voucher</p>")
        r = self.check(html)
        self.assertEqual(r["price"], 70000)

    def test_price_new_selector_beats_meta(self):
        html = self.star_page(
            85900,
            '<p><span class="price-new">84,900৳</span> '
            '<span class="price-old">85,900৳</span></p>')
        r = self.check(html)
        self.assertEqual(r["price"], 84900)

    def test_implausibly_low_amount_falls_back_to_meta(self):
        # A stray low amount (accessory/related item) far below the
        # regular price must not replace it.
        html = self.star_page(72500, "<p>30,000৳</p><p>72,500৳</p>")
        r = self.check(html)
        self.assertEqual(r["price"], 72500)

    def test_other_sites_keep_meta_first(self):
        html = self.star_page(72500, "<p>70,000৳ 72,500৳</p>")
        r = self.check(html, site="Techland")
        self.assertEqual(r["price"], 72500)

if __name__=="__main__":
    unittest.main()
