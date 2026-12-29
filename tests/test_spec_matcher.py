import unittest
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from spec_matcher import extract_identity, compare_laptops

class Tests(unittest.TestCase):
 def test_exact_sku(self):
  a=extract_identity("Acer Aspire 5","Part No: UN.35MSI.02B")
  b=extract_identity("Acer Aspire 5","SKU: UN.35MSI.02B")
  self.assertEqual(compare_laptops(a,b)["method"],"EXACT_SKU")
 def test_spec_fallback(self):
  a=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 16GB DDR5 512GB NVMe SSD","")
  b=extract_identity("Acer Aspire 5 A515-58M Intel Core i5-1335U 16GB DDR5 512GB SSD","")
  self.assertTrue(compare_laptops(a,b)["matched"])
  self.assertEqual(compare_laptops(a,b)["method"],"SPEC_MATCH")
 def test_cpu_conflict(self):
  a=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 16GB DDR5 512GB SSD","")
  b=extract_identity("Acer Aspire 5 A515-58M Core i7-1355U 16GB DDR5 512GB SSD","")
  self.assertFalse(compare_laptops(a,b)["matched"])
 def test_ram_conflict(self):
  a=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 16GB DDR5 512GB SSD","")
  b=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 8GB DDR5 512GB SSD","")
  self.assertFalse(compare_laptops(a,b)["matched"])
 def test_storage_conflict(self):
  a=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 16GB DDR5 512GB SSD","")
  b=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 16GB DDR5 1TB SSD","")
  self.assertFalse(compare_laptops(a,b)["matched"])
 def test_intel_core_5_model(self):
  a=extract_identity("Acer Aspire 7 A715-79G Intel Core 5 210H 16GB DDR4 512GB SSD","")
  b=extract_identity("Acer Aspire 7 A715-79G Core 5 210H 16GB DDR4 512GB SSD","")
  self.assertTrue(compare_laptops(a,b)["matched"])
 def test_insufficient_data(self):
  a=extract_identity("Acer Aspire 5","")
  self.assertFalse(compare_laptops(a,a)["matched"])
 def test_different_sku_blocks_fallback(self):
  a=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 16GB DDR5 512GB SSD","Part No: UN.35MSI.02B")
  b=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 16GB DDR5 512GB SSD","Part No: UN.35MSI.03C")
  self.assertFalse(compare_laptops(a,b)["matched"])

class StarTechMatchingTests(unittest.TestCase):
 # Star Tech prints an internal numeric Product Code and a spec table
 # (split CPU, "Storage Type ... / Storage Capacity ..."). None of that
 # may block a strict spec match against the UCC reference.
 def test_numeric_product_code_is_not_a_sku(self):
  a=extract_identity("Acer Aspire 15 AS15-42-R5 Ryzen 5 7430U 16GB DDR4 512GB NVMe SSD","Part No: UN.35MSI.02B")
  b=extract_identity("Acer Aspire 15 AS15-42-R5 Ryzen 5 7430U 15.6 FHD Laptop",
   "Product Code: 31245 Processor Model Ryzen 5 7430U RAM 16GB RAM Type DDR4 "
   "Storage Type PCIe Gen3 NVMe SSD Storage Capacity 512GB")
  self.assertIsNone(b.sku)
  self.assertTrue(compare_laptops(a,b)["matched"])
 def test_dotted_mpn_still_conflicts(self):
  # Predator RTX 5060 (UCC) vs RTX 5070 (Star Tech): different Acer part
  # numbers must keep blocking the match despite identical headline specs.
  a=extract_identity("Acer Predator Helios Neo 16S AI Core Ultra 7 255HX 16GB DDR5 1TB SSD","Part No: NH.QX9SI.001")
  b=extract_identity("Acer Predator Helios Neo 16S AI PHN16S-71 Core Ultra 7 255HX RTX 5070 Laptop",
   "Product Code: 51008 Part Number / MPN NH.QXASI.001 RAM 16GB RAM Type DDR5 "
   "Storage Type PCIe NVMe Gen 4 SSD Storage Capacity 1TB")
  self.assertEqual(b.sku,"NH.QXASI.001")
  self.assertEqual(compare_laptops(a,b)["method"],"SKU_CONFLICT")
 def test_gen_nvme_storage_and_single_letter_model(self):
  a=extract_identity("Acer Aspire 3 A324-53 (UN.34RSI.01X) Intel Core 3 100U 8GB DDR4 RAM 256GB Gen4 NVMe Laptop","")
  b=extract_identity("Acer Aspire 3 A324-53-C3 Core 3 100U 8GB RAM 14 FHD laptop",
   "Product Code: 51004 Processor Model Core 3 Generation 100U RAM 8GB RAM Type DDR4 "
   "Storage Type PCIe NVMe SSD Storage Capacity 256GB")
  self.assertEqual((a.model,a.storage_gb),("A324-53",256))
  self.assertTrue(compare_laptops(a,b)["matched"])
 def test_travellite_series_and_bare_cpu_model(self):
  a=extract_identity("Acer Travellite TL14-52M Intel Core i5-1335U 8GB DDR4 RAM 512GB Gen4 NVMe Laptop","Part No: UN.34GSI.033")
  b=extract_identity("Acer TravelLite TL14-52M Core i5 13th Gen 8GB RAM 512GB Laptop",
   "Product Code: 51007 Processor Model i5-1335U RAM 8GB RAM Type DDR4 "
   "Storage Type PCIe Gen4 M.2 NVMe Storage Capacity 512GB")
  self.assertEqual(a.series,"TRAVELLITE")
  self.assertTrue(compare_laptops(a,b)["matched"])
 def test_model_printed_as_sku_does_not_conflict(self):
  a=extract_identity("Acer Aspire 7 A715-79G Intel Core 5 210H 16GB DDR4 512 PCIe NVMe RTX 3050 Laptop",
   "Part No: A715-79G WiFi 6 AX101 and Bluetooth Storage Upgrade Expandable up to 1TB")
  b=extract_identity("Acer Aspire 7 A715-79G Core 5 210H RTX 3050 Gaming Laptop",
   "Product Code: 52660 MPN: NH.QX7SI.001 Processor Model Core 5-210H RAM 16GB RAM Type DDR4 "
   "Storage Type PCIe Gen 3 NVMe SSD Storage Capacity 512GB")
  self.assertEqual((a.model,a.storage_gb),("A715-79G",512))
  self.assertTrue(compare_laptops(a,b)["matched"])
 def test_wrong_ram_variant_still_rejected(self):
  a=extract_identity("Acer Aspire 15 AS15-42-R7 Ryzen 7 7730U 8GB DDR4 512GB NVMe SSD Laptop","Part No: UN.35MSI.026")
  b=extract_identity("Acer Aspire 15 AS15-42-R7 Ryzen 7 7730U Laptop",
   "Product Code: 51001 RAM 16GB RAM Type DDR4 Storage 512GB PCIe Gen3 NVMe SSD")
  self.assertFalse(compare_laptops(a,b)["matched"])

if __name__=="__main__":
    unittest.main()
