import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import catalog


class AcerCatalogueTests(unittest.TestCase):
    def test_extracts_acer_title_and_part_number(self):
        html = """
        <html><head><title>Acer Aspire 15</title></head>
        <body><h1>Acer Aspire 15 AS15-42</h1>
        <div>Part No: UN.35MSI.02B</div></body></html>
        """
        title, sku, is_acer = catalog.extract_identity(html, "https://ucc.com.bd/acer-aspire")
        self.assertIn("Acer", title)
        self.assertEqual(sku, "UN.35MSI.02B")
        self.assertTrue(is_acer)

    def test_excludes_non_acer_products(self):
        html = """
        <html><head><title>MSI Z590 Motherboard</title></head>
        <body><h1>MSI Z590</h1><div>Part No: 7D11-001R</div></body></html>
        """
        title, sku, is_acer = catalog.extract_identity(html, "https://ucc.com.bd/msi-z590")
        self.assertFalse(is_acer)

    def test_category_listing_keeps_only_same_host_product_links(self):
        html = """
        <div class="product-thumb">
          <a href="/acer-aspire-15">Acer Aspire 15</a>
          <a href="https://example.com/not-ours">External</a>
        </div>
        <a href="/category/other">Category</a>
        """
        links = catalog.listing_links(html, "https://www.ryans.com/category/all-laptop-acer", "ryans.com")
        self.assertEqual(links, {"https://www.ryans.com/acer-aspire-15"})

    def test_competitor_category_filters_non_acer_product_urls(self):
        html = """
        <div class="product-thumb">
          <a href="/acer-aspire-5-a515">Acer Aspire 5</a>
          <a href="/hp-15s-laptop">HP 15s</a>
          <a href="/product-123">Generic product without brand</a>
        </div>
        """
        links = catalog.listing_links(
            html, "https://www.startech.com.bd/acer-laptop",
            "startech.com.bd", require_acer=True
        )
        self.assertEqual(links, {"https://www.startech.com.bd/acer-aspire-5-a515"})

    def test_page_url_preserves_category_query(self):
        url = catalog.page_url("https://example.com/category?sort=price", 2)
        self.assertIn("sort=price", url)
        self.assertIn("page=2", url)



class CategoryPageExclusionTests(unittest.TestCase):
    def test_brand_and_category_pages_are_not_products(self):
        self.assertFalse(catalog.is_product_path("https://www.ucc.com.bd/acer","ucc.com.bd"))
        self.assertFalse(catalog.is_product_path(
            "https://www.ucc.com.bd/business-and-productivity-laptops","ucc.com.bd"))
        self.assertTrue(catalog.is_product_path(
            "https://www.ucc.com.bd/acer-aspire-15-as15-42-laptop","ucc.com.bd"))

    def test_degenerate_h1_falls_back_to_title(self):
        html="""<html><head><title>Acer Aspire 3 A325-53 Laptop</title></head>
        <body><h1>Acer</h1><div>Part No: UN.34YSI.024</div></body></html>"""
        title,sku,is_acer=catalog.extract_identity(html,"https://ucc.com.bd/x")
        self.assertIn("Aspire 3",title)
        self.assertEqual(sku,"UN.34YSI.024")


STAR_R5_HTML = """<html><head><title>Acer Aspire 15 AS15-42-R5</title></head><body>
<h1>Acer Aspire 15 AS15-42-R5 Ryzen 5 7430U 15.6 FHD Laptop with Backlit</h1>
<div>Product Code: 31245 Brand: Acer</div>
<div>Processor Model Ryzen 5 7430U RAM 16GB RAM Type DDR4
Storage Type PCIe Gen3 NVMe SSD Storage Capacity 512GB</div></body></html>"""

def ucc_r5_reference():
    from spec_matcher import extract_identity as extract_laptop_identity
    identity = extract_laptop_identity(
        "Acer Aspire 15 AS15-42-R5 Ryzen 5 7430U 16GB DDR4 512GB NVMe SSD",
        "Part No: UN.35MSI.02B")
    return {"id": "UN35MSI02B", "name": "Acer Aspire 15 AS15-42-R5",
            "sku": "UN.35MSI.02B", "identity": identity.to_dict()}

class FakeResponse:
    def __init__(self, text): self.text = text
    def raise_for_status(self): pass

class FakeSession:
    def __init__(self, pages): self.pages = pages; self.requested = []
    def get(self, url, headers=None, timeout=None):
        self.requested.append(url)
        return FakeResponse(self.pages[url])

class StarTechCatalogueTests(unittest.TestCase):
    def test_numeric_product_code_not_extracted_as_sku(self):
        title, sku, is_acer = catalog.extract_identity(
            STAR_R5_HTML, "https://www.startech.com.bd/acer-aspire-15-as15-42-r5")
        self.assertIsNone(sku)
        self.assertTrue(is_acer)
    def test_dotted_part_number_wins_over_product_code(self):
        html = STAR_R5_HTML.replace("</body>", "<div>MPN: UN.35MSI.02B</div></body>")
        _title, sku, _is_acer = catalog.extract_identity(html, "https://example.com/x")
        self.assertEqual(sku, "UN.35MSI.02B")
    def test_star_tech_record_spec_matches(self):
        from spec_matcher import extract_identity as extract_laptop_identity
        from monitor import visible_text
        identity = extract_laptop_identity(
            "Acer Aspire 15 AS15-42-R5 Ryzen 5 7430U 15.6 FHD Laptop with Backlit",
            visible_text(STAR_R5_HTML))
        index = {"Star Tech": [{"name": "Acer Aspire 15", "sku": None,
                                "identity": identity.to_dict(),
                                "url": "https://www.startech.com.bd/acer-aspire-15-as15-42-r5"}]}
        url, method = catalog.find_verified_match(
            FakeSession({}), "Star Tech", ucc_r5_reference(), index)
        self.assertEqual(method, "SPEC_MATCH")
        self.assertIn("startech", url)
    def test_known_url_fallback_verified(self):
        known = catalog.KNOWN_URLS["UN35MSI02B"]["Star Tech"]
        session = FakeSession({known: STAR_R5_HTML})
        url, method = catalog.find_verified_match(
            session, "Star Tech", ucc_r5_reference(), {"Star Tech": []})
        self.assertEqual((url, method), (known, "KNOWN_URL"))
    def test_known_url_rejected_when_specs_differ(self):
        known = catalog.KNOWN_URLS["UN35MSI02B"]["Star Tech"]
        wrong = STAR_R5_HTML.replace("RAM 16GB", "RAM 8GB")
        session = FakeSession({known: wrong})
        url, method = catalog.find_verified_match(
            session, "Star Tech", ucc_r5_reference(), {"Star Tech": []})
        self.assertEqual((url, method), ("", "NO_MATCH"))
    def test_known_url_skipped_when_category_blocked(self):
        session = FakeSession({})
        url, method = catalog.find_verified_match(
            session, "Ryans", ucc_r5_reference(), {"Ryans": []},
            allow_known_url=False)
        self.assertEqual((url, method), ("", "NO_MATCH"))
        self.assertEqual(session.requested, [])

if __name__=="__main__":
    unittest.main()
