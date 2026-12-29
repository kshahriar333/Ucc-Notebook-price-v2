import re
from dataclasses import dataclass, asdict
from typing import Optional

def normalize(value):
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())

def first(patterns, text):
    for pattern in patterns:
        m=re.search(pattern,text,re.I)
        if m: return re.sub(r"\s+"," ",m.group(1)).strip()
    return None

def first_in(patterns, *texts):
    """First match, preferring earlier texts (the product title beats the
    page body, where cross-sell/upgrade text can mention other specs)."""
    for text in texts:
        value=first(patterns,text or "")
        if value: return value
    return None

@dataclass
class LaptopIdentity:
    brand: Optional[str]=None
    series: Optional[str]=None
    model: Optional[str]=None
    processor: Optional[str]=None
    ram_gb: Optional[int]=None
    ram_type: Optional[str]=None
    storage_gb: Optional[int]=None
    storage_type: Optional[str]=None
    sku: Optional[str]=None
    def to_dict(self): return asdict(self)

# Acer manufacturer part numbers are dotted, e.g. UN.35MSI.02B / NH.QX9SI.001.
DOTTED_SKU_RE=re.compile(r"\b([A-Z]{2}\.[A-Z0-9]{2,12}\.[A-Z0-9]{2,12})\b",re.I)
LABELED_SKU_RE=re.compile(
    r"\b(SKU|MPN|PART\s*(?:NO\.?|NUMBER|#)(?:\s*/\s*MPN)?|PRODUCT\s*CODE)"
    r"\s*[:#\-]?\s*([A-Z0-9][A-Z0-9._/\-]{3,})",re.I)

def extract_sku(text):
    """Manufacturer SKU/MPN only.

    Retailers such as Star Tech print an internal numeric "Product Code"
    (e.g. 52660) on every page. Treating that as the SKU made every Star
    Tech candidate "conflict" with the UCC Acer part number, so spec
    matching never ran. A dotted Acer part number anywhere on the page
    wins; a labelled value is accepted only when it looks like a
    manufacturer code (letters and digits), and a "Product Code" label is
    trusted only for the dotted manufacturer form."""
    text=str(text or "")
    m=DOTTED_SKU_RE.search(text)
    if m: return m.group(1).strip(".")
    for label,value in LABELED_SKU_RE.findall(text):
        value=value.strip(".")
        if value.isdigit():
            continue  # retailer-internal numeric code, not a manufacturer SKU
        if re.sub(r"\s+"," ",label).upper()=="PRODUCT CODE":
            continue  # only the dotted form above is trusted for this label
        if re.search(r"[A-Za-z]",value) and re.search(r"\d",value):
            return value
    return None

SERIES_PATTERNS=[
  r"\b(ASPIRE\s+LITE)\b",
  r"\b(ASPIRE\s*[A-Z]?\s*\d{1,2})\b",
  r"\b(NITRO\s*(?:V\s*)?\d{1,2})\b",
  r"\b(SWIFT\s*(?:GO|EDGE|X|PRO)?\s*\d{1,2})\b",
  r"\b(TRAVEL\s*LITE)\b",
  r"\b(TRAVELMATE\s*[A-Z]?\s*\d{1,2})\b",
  r"\b(EXTENSA\s*\d{1,2})\b",
  r"\b(PREDATOR\s*(?:HELIOS|TRITON)\s*(?:NEO\s*)?\d{1,2}S?)\b",
  r"\b(CHROMEBOOK\s*\d{1,2})\b"]
# Acer models are hyphenated: A324-53, A715-79G, AS15-42, TL14-52M,
# PHN16S-71. Variant suffixes (-C3, -i3, -R5, -V2) are not part of the
# base model, so only the first hyphen segment pair is captured. The
# trailing lookahead keeps CPU names such as i5-1335U out.
MODEL_PATTERNS=[r"\b([A-Z]{1,4}\d{2,3}[A-Z]?-\d{2,3}[A-Z]?\d?)(?![A-Z0-9])"]
CPU_PATTERNS=[
  r"\b(INTEL\s+CORE\s+ULTRA\s+[3579]\s+\d{3,5}[A-Z]{0,2})\b",
  r"\b(CORE\s+ULTRA\s+[3579]\s+\d{3,5}[A-Z]{0,2})\b",
  r"\b(INTEL\s+CORE\s+i[3579][ -]?\d{3,5}[A-Z]{0,2})\b",
  r"\b(CORE\s+i[3579][ -]?\d{3,5}[A-Z]{0,2})\b",
  r"\b(INTEL\s+CORE\s+[3579][ -]\d{3,5}[A-Z]{0,2})\b",
  r"\b(CORE\s+[3579][ -]\d{3,5}[A-Z]{0,2})\b",
  r"\b(INTEL\s+PROCESSOR\s+N\d{2,3})\b",
  r"\b(AMD\s+RYZEN\s+[3579]\s+\d{4,5}[A-Z]{0,2})\b",
  r"\b(RYZEN\s+[3579]\s+\d{4,5}[A-Z]{0,2})\b"]
# Spec-table format splits the CPU: "Processor Model Core 3 / Generation 100U".
CPU_SPLIT_PATTERNS=[
  (r"\bCORE\s+ULTRA\s+([3579])\b[^.]{0,40}?\bGENERATION\s+(\d{3,5}[A-Z]{0,2})\b","CORE ULTRA {} {}"),
  (r"\bCORE\s+I([3579])\b[^.]{0,40}?\bGENERATION\s+(\d{3,5}[A-Z]{0,2})\b","CORE I{}-{}"),
  (r"\bCORE\s+([3579])\b[^.]{0,40}?\bGENERATION\s+(\d{3,5}[A-Z]{0,2})\b","CORE {} {}"),
  (r"\bRYZEN\s+([3579])\b[^.]{0,40}?\bGENERATION\s+(\d{4,5}[A-Z]{0,2})\b","RYZEN {} {}")]

def _clean_body(u):
    # Upgrade/maximum capacities are not the installed spec:
    # "Storage Upgrade Expandable up to 1TB", "Max RAM Capacity Up to 32GB".
    u=re.sub(r"\b(?:STORAGE\s+UPGRADE|EXPANDABLE|UPGRADABLE|EXPANSION|MAX(?:IMUM)?\s+RAM\s+CAPACITY|UP\s+TO)\b[^.;]{0,50}"," ",u)
    return u

def _extract_ram(title_u, body_u):
    patterns=[r"\b(\d{1,3})\s*GB\s*(?:\(\d+\s*[x*]\s*\d+\)\s*)?(?:RAM\s*(?:TYPE\s*)?|MEMORY\s*)?(DDR[345]|LPDDR[345X]?)\b",
              r"\b(\d{1,3})\s*GB\s*(?:RAM|MEMORY)\b",
              r"\bRAM\s*(\d{1,3})\s*GB\b"]
    for text in (title_u,body_u):
        for pattern in patterns:
            m=re.search(pattern,text)
            if m:
                rtype=m.group(2) if m.lastindex and m.lastindex>=2 else None
                if not rtype:
                    tm=re.search(r"\bRAM\s+TYPE\s*(?:DUAL[- ]CHANNEL\s*)?(DDR[345]|LPDDR[345X]?)\b",body_u)
                    rtype=tm.group(1) if tm else None
                return int(m.group(1)),rtype
    return None,None

def _extract_storage(title_u, body_u):
    # "512GB PCIe Gen3 NVMe SSD", "256GB Gen4 NVMe", "512GB NVMe SSD",
    # and title shorthand without the unit: "512 PCIe NVMe".
    gb=r"\b(\d{3,4})\s*GB\s*(?:PCIE\s*)?(?:GEN\s*\d\s*)?(?:M\.2\s*)?(NVME|SSD|HDD)\b"
    tb=r"\b([12])\s*TB\s*(?:PCIE\s*)?(?:GEN\s*\d\s*)?(?:M\.2\s*)?(NVME|SSD|HDD)\b"
    bare=r"\b(256|512|1024)\s+(?:PCIE\s*)?(?:GEN\s*\d\s*)?(NVME)\b"
    for text in (title_u,body_u):
        m=re.search(gb,text)
        if m: return int(m.group(1)),("HDD" if m.group(2)=="HDD" else "SSD")
        m=re.search(tb,text)
        if m: return int(m.group(1))*1024,("HDD" if m.group(2)=="HDD" else "SSD")
        m=re.search(bare,text)
        if m: return int(m.group(1)),"SSD"
    # Spec-table format: "Storage Type PCIe Gen3 NVMe SSD /
    # Storage Capacity 512GB" (capacity after the type).
    cap=re.search(r"\bSTORAGE\s+CAPACITY\s*(\d{3,4})\s*GB\b",body_u)
    cap_tb=re.search(r"\bSTORAGE\s+CAPACITY\s*([12])\s*TB\b",body_u)
    typ=re.search(r"\bSTORAGE\s+TYPE\s+[^;]{0,40}?\b(NVME|SSD|HDD)\b",body_u)
    if (cap or cap_tb) and typ:
        size=int(cap.group(1)) if cap else int(cap_tb.group(1))*1024
        return size,("HDD" if typ.group(1)=="HDD" else "SSD")
    return None,None

def extract_identity(title, page_text):
    title_u=re.sub(r"\s+"," ",str(title or "")).strip().upper()
    body_u=_clean_body(re.sub(r"\s+"," ",str(page_text or "")).strip().upper())
    text=f"{title or ''} {page_text or ''}"
    brand="Acer" if re.search(r"\bACER\b",title_u+" "+body_u) else None
    series=first_in(SERIES_PATTERNS,title_u,body_u)
    model=first_in(MODEL_PATTERNS,title_u,body_u)
    cpu=first_in(CPU_PATTERNS,title_u,body_u)
    if not cpu:
        for pattern,template in CPU_SPLIT_PATTERNS:
            m=re.search(pattern,body_u)
            if m:
                cpu=template.format(m.group(1),m.group(2)); break
    if not cpu:
        m=re.search(r"\b(I[3579]-\d{3,5}[A-Z]{0,2})\b",body_u)
        if m: cpu="CORE "+m.group(1)
    if cpu: cpu=re.sub(r"\s+"," ",cpu).replace("INTEL ","").replace("AMD ","")
    ram,rtype=_extract_ram(title_u,body_u)
    storage,stype=_extract_storage(title_u,body_u)
    sku=extract_sku(text)
    return LaptopIdentity(brand,series,model,cpu,ram,rtype,storage,stype,sku)

def _sku_is_model(sku, other):
    """Some pages print the model where a part number belongs (UCC lists
    A715-79G as the SKU). That is a model, not a conflicting SKU."""
    return bool(sku) and normalize(sku)==normalize(other.model)

def compare_laptops(a,b):
    sa,sb=normalize(a.sku),normalize(b.sku)
    if sa and sb and not _sku_is_model(a.sku,b) and not _sku_is_model(b.sku,a):
      return {"matched":sa==sb,"method":"EXACT_SKU" if sa==sb else "SKU_CONFLICT","reasons":["SKU exact" if sa==sb else "SKU differs"]}
    required=("brand","series","processor","ram_gb","storage_gb","storage_type")
    missing=[k for k in required if getattr(a,k) in (None,"") or getattr(b,k) in (None,"")]
    if missing: return {"matched":False,"method":"INSUFFICIENT_SPECS","reasons":["Missing: "+", ".join(missing)]}
    diffs=[]
    for k in required:
      x,y=getattr(a,k),getattr(b,k)
      if normalize(x)!=normalize(y): diffs.append(f"{k}: {x} != {y}")
    if a.ram_type and b.ram_type and a.ram_type!=b.ram_type: diffs.append(f"ram_type: {a.ram_type} != {b.ram_type}")
    if a.model and b.model and normalize(a.model)!=normalize(b.model): diffs.append(f"model: {a.model} != {b.model}")
    if diffs: return {"matched":False,"method":"SPEC_CONFLICT","reasons":diffs}
    return {"matched":True,"method":"SPEC_MATCH","reasons":["Acer series/model, processor, RAM and storage match"]}
