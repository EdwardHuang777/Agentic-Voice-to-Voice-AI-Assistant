"""Raw Amazon CSV (+ Amazon Reviews 2023 enrichment) -> products.parquet + reviews.parquet. Owner: A (wwang0731).

Run:  python -m voice_commerce.data.preprocess [--slice kids|all]        (or `make data`)
      Run `make enrich` first to add ratings / brand / review snippets; without it those stay null.

Output contract (products.parquet): one row per product, these columns at minimum
(see data/README.md for the source of each and docs/data_and_indexing.md for the cleaning rules):

    doc_id            str    'amz-' + Uniq Id[:12]          (unique, the private citation id)
    sku               str    ASIN from Product Url /dp/<ASIN>
    title             str
    brand             str?   see brand_source; null if unknown (never invented)
    brand_source      str?   'amazon2023' | 'spec' | 'title' | 'vocab' | null
    category          str?   full path, ' > ' separated
    category_top      str?   first level, e.g. 'Toys & Games'
    category_leaf     str?   last level
    price             float? parsed Selling Price (single value; range -> its minimum); null if unparseable
    price_min/max     float? for ranges like '$15.99 - $44.99'
    price_display     str?   cleaned price string ('$12.79', '$15.99 - $44.99')
    size_oz           float? stated content size in ounces ('8 oz', '4 x 5 oz' -> 20, lb/g/ml converted);
                             NOT shipping/item weight
    price_per_oz      float? price / size_oz   (INSTRUCTION.md: normalize units, e.g. price per ounce)
    unit_count        float? pieces/count parsed from the title ('10Piece', '24-count', 'pack of 3')
    price_per_piece   float? price / unit_count
    rating            float? Amazon Reviews 2023 average_rating (joined on ASIN); null when no match
    rating_count      int?   Amazon Reviews 2023 rating_number
    rating_source     str?   'amazon-reviews-2023' | null
    rating_match      str?   'parent_asin' (our ASIN is the 2023 product) | 'child_asin' (our ASIN is a variant of it;
                             Amazon shares one rating across all variants of a product family)
    review_count_kept int    review snippets for this product in reviews.parquet
    ingredients       str?   null unless an ingredient list is stated in the text
    materials         list[str]  lexicon matches: wood, bamboo, plastic, silicone, cotton, BPA-free, non-toxic...
    age_min_years     float? from 'Manufacturer recommended age' ('3yearsandup' -> 3, '36months-15years' -> 3)
    age_max_years     float? (99 = "and up")
    age_range         str?   human readable, e.g. '3 years and up'
    features          list[str]  About Product bullets, boilerplate removed
    tech_details      str    Technical Details (cleaned)
    shipping_weight_lb float?
    model_number      str?
    product_url       str
    image_url         str?   first URL of the Image field
    is_amazon_seller  bool
    embed_text        str    title + brand + category leaf + top features + age + materials + top review snippets

reviews.parquet (INSTRUCTION.md "reviews.parquet — Optional"): product_id (= doc_id), sku, stars, summary,
snippet, helpful_vote, verified_purchase, source. Up to settings.enrich_max_reviews per product.
"""
from __future__ import annotations

import argparse
import re
import sys
import time

import pandas as pd
from rapidfuzz import fuzz

from voice_commerce.config import settings

BOILERPLATE = "make sure this fits by entering your model number."
KIDS_TOPS = {"Toys & Games", "Baby Products"}
TITLE_MATCH_MIN = 40   # token_set_ratio between 2020 and 2023 titles; below this the ASIN join is rejected
_MONEY = r"(\d[\d,]*\.\d{2})"


def _num(s: str) -> float:
    return float(s.replace(",", ""))


# ── price ─────────────────────────────────────────────────────────────────────────────────────
def parse_price(raw) -> dict:
    """'$12.79' | '$15.99 - $44.99' | '$6.94 $ 6 . 94' | '$ 19 99 $39.95 #css…' | 'Total price:' | NaN."""
    out = {"price": None, "price_min": None, "price_max": None, "price_display": None}
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return out
    s = str(raw).strip()
    if m := re.match(rf"^\$\s*{_MONEY}\s*-\s*\$\s*{_MONEY}", s):
        lo, hi = _num(m.group(1)), _num(m.group(2))
        out.update(price=lo, price_min=lo, price_max=hi, price_display=f"${lo:,.2f} - ${hi:,.2f}")
        return out
    # Amazon "deal" markup: selling price rendered as '$ 19 99', followed by the list price and CSS.
    if m := re.match(r"^\$\s*(\d[\d,]*)\s+(\d{2})\b", s):
        p = _num(m.group(1)) + int(m.group(2)) / 100
    elif m := re.search(rf"\$\s*{_MONEY}", s):
        p = _num(m.group(1))
    else:
        return out
    out.update(price=p, price_display=f"${p:,.2f}")
    return out


# ── spec / age / weight ───────────────────────────────────────────────────────────────────────
def parse_spec(raw) -> dict[str, str]:
    """'ShippingWeight:13.4ounces|ASIN:B0…' -> {'shippingweight': '13.4ounces', 'asin': 'B0…'}."""
    if not isinstance(raw, str):
        return {}
    out = {}
    for part in raw.split("|"):
        if ":" in part:
            k, v = part.split(":", 1)
            out.setdefault(re.sub(r"\s+", "", k).lower(), v.strip())
    return out


_AGE_RE = re.compile(r"^(\d+(?:\.\d+)?)(months?|years?)?(?:-(\d+(?:\.\d+)?)(months?|years?))?(andup)?$")


def _fmt_years(x: float) -> str:
    return f"{x:g}"


def parse_age(raw) -> tuple[float | None, float | None, str | None]:
    """'3yearsandup' -> (3, 99, '3 years and up'); '36months-15years' -> (3, 15, '3-15 years')."""
    if not isinstance(raw, str):
        return None, None, None
    m = _AGE_RE.match(raw.strip().lower().replace(" ", ""))
    if not m:
        return None, None, None
    a, ua, b, ub, andup = m.groups()
    ua = ua or ub or "years"
    lo = float(a) / (12 if ua.startswith("month") else 1)
    if b is not None:
        hi = float(b) / (12 if (ub or "years").startswith("month") else 1)
        return round(lo, 2), round(hi, 2), f"{_fmt_years(round(lo, 1))}-{_fmt_years(round(hi, 1))} years"
    if andup:
        if lo == 0:
            return 0.0, 99.0, "all ages (0 months and up)"
        if ua.startswith("month") and lo < 2:
            return round(lo, 2), 99.0, f"{int(a)} months and up"
        return round(lo, 2), 99.0, f"{_fmt_years(round(lo, 1))} years and up"
    return None, None, None


def parse_weight_lb(raw) -> float | None:
    """'10.7 pounds' / '12.8 ounces' / '13.4ounces(View…)' -> pounds."""
    if not isinstance(raw, str):
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(pounds?|lbs?|ounces?|oz)", raw.lower())
    if not m:
        return None
    v = float(m.group(1))
    return round(v / 16, 3) if m.group(2).startswith(("ounce", "oz")) else v


# ── text fields ───────────────────────────────────────────────────────────────────────────────
def split_features(raw) -> list[str]:
    if not isinstance(raw, str):
        return []
    seen, out = set(), []
    for b in raw.split(" | "):
        b = re.sub(r"\s+", " ", b).strip(" |")
        if not b or b.lower() == BOILERPLATE or b.lower() in seen:
            continue
        seen.add(b.lower())
        out.append(b)
    return out


def clean_tech(raw) -> str:
    if not isinstance(raw, str):
        return ""
    s = re.sub(r"show up to \d+ reviews by default.*", "", raw, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", s).strip()


def first_image(raw) -> str | None:
    if not isinstance(raw, str):
        return None
    url = raw.split("|")[0].strip()
    return url if url.startswith("http") and "transparent-pixel" not in url else None


# Order matters for display only; matching is by regex on lowercase text.
MATERIALS = {
    "organic cotton": r"organic cotton",
    "wood": r"\b(?:wood|wooden|hardwood)\b",
    "bamboo": r"\bbamboo\b",
    "plastic": r"\bplastic\b",
    "silicone": r"\bsilicone\b",
    "cotton": r"\bcotton\b",
    "plush": r"\bplush\b",
    "polyester": r"\bpolyester\b",
    "metal": r"\b(?:metal|stainless steel|die-?cast)\b",
    "felt": r"\bfelt\b",
    "cardboard": r"\b(?:cardboard|paperboard)\b",
    "BPA-free": r"\bbpa[\s-]?free\b",
    "non-toxic": r"\bnon[\s-]?toxic\b",
    "phthalate-free": r"\bphthalate[\s-]?free\b",
    "lead-free": r"\blead[\s-]?free\b",
    "sustainable": r"\bsustainabl[ey]\b",
    "recycled": r"\brecycled\b",
    "eco-friendly": r"\beco[\s-]?friendly\b",
    "water-based paint": r"\bwater[\s-]?based (?:paint|ink)s?\b",
}
_MATERIALS_RE = {k: re.compile(v) for k, v in MATERIALS.items()}


def extract_materials(text: str) -> list[str]:
    t = text.lower()
    found = [k for k, rx in _MATERIALS_RE.items() if rx.search(t)]
    if "organic cotton" in found and "cotton" in found:
        found.remove("cotton")
    return found


def extract_ingredients(text: str) -> str | None:
    m = re.search(r"\bingredients?\s*[:\-]\s*([^|.]{10,300})", text, flags=re.IGNORECASE)
    return m.group(1).strip() if m else None


# ── unit normalization ────────────────────────────────────────────────────────────────────────
_SIZE_UNIT = r"(fl\.?\s?oz|oz\.?|ounces?|lbs?\.?|pounds?|g|grams?|kg|ml|l|liters?|litres?)"
_QTY = r"(\d+\s+\d/\d+|\d/\d+|\d+(?:\.\d+)?|\.\d+)"   # '3 1/3', '1/2', '8', '.22'
_SIZE_RE = re.compile(r"(?<![\w./])" + _QTY + rf"\s*-?\s*{_SIZE_UNIT}(?![a-z])", re.IGNORECASE)
_MULTI_RE = re.compile(rf"(\d+)\s*(?:x|×|pack of|-pack|pk)\s*(\d+(?:\.\d+)?)\s*-?\s*{_SIZE_UNIT}(?![a-z])", re.IGNORECASE)
_TO_OZ = {"oz": 1.0, "lb": 16.0, "g": 1 / 28.3495, "kg": 35.274, "ml": 1 / 29.5735, "l": 33.814}


def _qty(s: str) -> float:
    s = s.strip()
    if "/" in s:
        whole, _, frac = s.rpartition(" ")
        n, d = frac.split("/")
        return (float(whole) if whole else 0.0) + float(n) / float(d)
    return float(s)


def _unit_key(u: str) -> str:
    u = u.lower().replace(".", "").replace(" ", "")
    if u.startswith(("floz", "oz", "ounce")):
        return "oz"
    if u.startswith(("lb", "pound")):
        return "lb"
    if u in {"g", "gram", "grams"}:
        return "g"
    if u == "kg":
        return "kg"
    if u == "ml":
        return "ml"
    return "l"


_CONTAINER_RE = re.compile(r"\b(?:cups?|mugs?|bottles?|tumblers?|glasses|sippy|pitchers?|bowls?|jars?)\b", re.IGNORECASE)
_WEIGHT_WORDS = re.compile(r"\b(?:weigh|weighs|weight|weighing|holds up to|capacity)\b", re.IGNORECASE)


_CONSUMABLE_RE = re.compile(
    r"\b(?:paints?|primer|dough|putty|slime|clay|glue|bubbles?|glitter|ink|sand|soap|lotion|shampoo|wash|"
    r"spray|lubricant|wax|chalk|frosting|candy|snacks?|formula|cream|oil|balm|powder|baking soda)\b", re.IGNORECASE)
MAX_SIZE_OZ = 160.0   # 10 lb: anything bigger in a toy catalog is a weight or load rating, not a content size


def size_text(title: str, features: list[str]) -> str | None:
    """Text to search for a content size, only for consumables (paint, dough, slime, glue, bubbles…), where
    price per ounce is a meaningful comparison. Containers (cups, bottles…) state capacity: no size.
    Feature bullets about weight/capacity are skipped."""
    if _CONTAINER_RE.search(title):
        return None
    if not _CONSUMABLE_RE.search(title):
        return None   # durable toys: an 'oz'/'g'/'lb' in the title is a model number, weight or rating
    return " | ".join([title, *[f for f in features[:3] if not _WEIGHT_WORDS.search(f)]])


def extract_size_oz(text: str | None) -> float | None:
    """Stated content size in ounces. Callers pass title/features only, never shipping or item weight."""
    if not text:
        return None
    if m := _MULTI_RE.search(text):
        v = int(m.group(1)) * float(m.group(2)) * _TO_OZ[_unit_key(m.group(3))]
        return round(v, 3) if 0 < v <= MAX_SIZE_OZ else None
    if m := _SIZE_RE.search(text):
        v = _qty(m.group(1)) * _TO_OZ[_unit_key(m.group(2))]
        return round(v, 3) if 0 < v <= MAX_SIZE_OZ else None
    return None


_COUNT_RES = [
    re.compile(r"\b(?:pack|set|box|bag) of (\d[\d,]*)\b", re.IGNORECASE),
    re.compile(r"(\d[\d,]*)\s*-?\s*(?:pcs?|pieces?|count|ct|pack|pk)\b", re.IGNORECASE),
]


def extract_unit_count(title: str) -> float | None:
    for rx in _COUNT_RES:
        if m := rx.search(title):
            n = _num(m.group(1))
            if n >= 2:
                return n
    return None


# ── brand ─────────────────────────────────────────────────────────────────────────────────────
def _nospace(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def brand_from_spec(spec_manufacturer: str | None, title: str) -> str | None:
    """Spec values lost their spaces ('JayFrancoandSons,Inc.'). Recover the spaced form from the title if possible."""
    if not spec_manufacturer:
        return None
    target = _nospace(spec_manufacturer)
    words = title.split()
    for n in range(min(6, len(words)), 0, -1):
        cand = " ".join(words[:n]).strip(" -–,:")
        if _nospace(cand) and target.startswith(_nospace(cand)) and len(_nospace(cand)) >= 0.6 * len(target):
            return cand
    # Re-insert spaces at camelCase boundaries: 'CreativeConverting' -> 'Creative Converting'.
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", spec_manufacturer)


_NOT_BRAND = {"statue", "figure", "action", "limited", "edition", "collectible", "bust", "print", "art", "artist"}


def brand_from_title(title: str) -> str | None:
    """'Terra by Battat - 4 Dinosaur Toys' -> 'Battat'. Rejects artist credits ('by Bob Kane Figure')."""
    m = re.search(r"\bby ([A-Z][\w&'.-]*(?: [A-Z][\w&'.-]*){0,2})(?=\s*(?:$|[-–—,(|:;]))", title)
    if not m or any(w.lower() in _NOT_BRAND for w in m.group(1).split()):
        return None
    return m.group(1).strip()


# ── category / slice ─────────────────────────────────────────────────────────────────────────
def split_category(raw) -> tuple[str | None, str | None, str | None]:
    if not isinstance(raw, str) or not raw.strip():
        return None, None, None
    parts = [p.strip() for p in raw.split("|") if p.strip()]
    return " > ".join(parts), parts[0], parts[-1]


# ── enrichment join ───────────────────────────────────────────────────────────────────────────
def load_enrichment() -> tuple[pd.DataFrame | None, pd.DataFrame | None]:
    d = settings.enrich_dir
    if not (d / "links.parquet").exists():
        print(f"(no enrichment at {d}: run `make enrich` to add ratings/brand/reviews; continuing without)")
        return None, None
    links = pd.read_parquet(d / "links.parquet").merge(pd.read_parquet(d / "meta.parquet"), on="parent_asin", how="inner")
    reviews = pd.read_parquet(d / "reviews_raw.parquet")
    return links, reviews


# ── main build ────────────────────────────────────────────────────────────────────────────────
def clean_frame(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for r in df.itertuples(index=False):
        title = re.sub(r"\s+", " ", str(r.title)).strip() if isinstance(r.title, str) else ""
        spec = parse_spec(r.spec)
        feats = split_features(r.about)
        cat, top, leaf = split_category(r.category)
        age_min, age_max, age_range = parse_age(spec.get("manufacturerrecommendedage"))
        text = " | ".join([title, *feats])
        price = parse_price(r.price)
        size_oz = extract_size_oz(size_text(title, feats))
        unit_count = extract_unit_count(title)
        brand, src = None, None
        if b := brand_from_spec(spec.get("manufacturer"), title):
            brand, src = b, "spec"
        elif b := brand_from_title(title):
            brand, src = b, "title"
        m = re.search(r"/dp/([A-Z0-9]{10})", str(r.url))
        rows.append({
            "doc_id": "amz-" + str(r.uid)[:12],
            "sku": m.group(1) if m else None,
            "title": title,
            "brand": brand,
            "brand_source": src,
            "category": cat,
            "category_top": top,
            "category_leaf": leaf,
            **price,
            "size_oz": size_oz,
            "price_per_oz": round(price["price"] / size_oz, 4) if price["price"] and size_oz else None,
            "unit_count": unit_count,
            "price_per_piece": round(price["price"] / unit_count, 4) if price["price"] and unit_count else None,
            "rating": None,
            "rating_count": None,
            "rating_source": None,
            "rating_match": None,
            "ingredients": extract_ingredients(text),
            "materials": extract_materials(text),
            "age_min_years": age_min,
            "age_max_years": age_max,
            "age_range": age_range,
            "features": feats,
            "tech_details": clean_tech(r.tech),
            "shipping_weight_lb": parse_weight_lb(r.ship_w if isinstance(r.ship_w, str) else spec.get("shippingweight")),
            "model_number": r.model if isinstance(r.model, str) else spec.get("itemmodelnumber"),
            "product_url": r.url,
            "image_url": first_image(r.image),
            "is_amazon_seller": str(r.seller).upper() == "Y",
        })
    return pd.DataFrame(rows)


def add_brand_vocab(products: pd.DataFrame) -> None:
    """Step 3 of the brand rule: a title that starts with a brand already known from spec/2023 data."""
    vocab = sorted({b for b in products["brand"].dropna() if len(b) >= 3}, key=len, reverse=True)
    missing = products["brand"].isna()
    for i in products.index[missing]:
        t = products.at[i, "title"]
        for b in vocab:
            if t.lower().startswith(b.lower() + " ") or t.lower().startswith(b.lower() + " -"):
                products.at[i, "brand"], products.at[i, "brand_source"] = b, "vocab"
                break


def apply_enrichment(products: pd.DataFrame, links: pd.DataFrame, reviews: pd.DataFrame) -> pd.DataFrame:
    e = links.drop_duplicates("sku").set_index("sku")
    hit = products["sku"].isin(e.index)
    sims = pd.Series(0.0, index=products.index)
    for i in products.index[hit]:
        sims[i] = fuzz.token_set_ratio(products.at[i, "title"].lower(), str(e.at[products.at[i, "sku"], "title_2023"]).lower())
    ok = hit & (sims >= TITLE_MATCH_MIN)
    print(f"Enrichment: {hit.sum():,} ASIN matches, {(hit & ~ok).sum():,} rejected by title check (<{TITLE_MATCH_MIN}), "
          f"{ok.sum():,} applied")
    for i in products.index[ok]:
        row = e.loc[products.at[i, "sku"]]
        if pd.notna(row["average_rating"]):
            products.at[i, "rating"] = float(row["average_rating"])
            products.at[i, "rating_count"] = int(row["rating_number"]) if pd.notna(row["rating_number"]) else None
            products.at[i, "rating_source"] = "amazon-reviews-2023"
            products.at[i, "rating_match"] = row["match_method"]
        b = row["brand_2023"] or row["store"]
        if isinstance(b, str) and b.strip() and b.strip().lower() not in {"unknown", "generic", "n/a"}:
            products.at[i, "brand"], products.at[i, "brand_source"] = b.strip(), "amazon2023"
        if products.at[i, "age_min_years"] is None or pd.isna(products.at[i, "age_min_years"]):
            lo, hi, rng = parse_age(str(row["age_2023"]).replace(" ", "") if isinstance(row["age_2023"], str) else None)
            if lo is not None:
                products.at[i, "age_min_years"], products.at[i, "age_max_years"], products.at[i, "age_range"] = lo, hi, rng
    products["enriched"] = ok
    return products


def build_reviews(products: pd.DataFrame, reviews: pd.DataFrame | None) -> pd.DataFrame:
    cols = ["product_id", "sku", "stars", "summary", "snippet", "helpful_vote", "verified_purchase", "source"]
    if reviews is None or reviews.empty:
        return pd.DataFrame(columns=cols)
    keep = products.loc[products["enriched"], ["doc_id", "sku"]]
    r = reviews.merge(keep, on="sku", how="inner")
    r = r.rename(columns={"doc_id": "product_id", "review_title": "summary", "text": "snippet"})
    r = r.sort_values(["product_id", "helpful_vote"], ascending=[True, False])
    return r.groupby("product_id").head(settings.enrich_max_reviews)[cols].reset_index(drop=True)


def make_embed_text(p: pd.Series, review_snips: list[str]) -> str:
    parts = [p["title"]]
    if p["brand"]:
        parts.append(f"Brand: {p['brand']}")
    if p["category_leaf"]:
        parts.append(f"Category: {p['category_leaf']}")
    words, feats = 0, []
    for f in p["features"][:8]:
        n = len(f.split())
        if words + n > 250:
            break
        feats.append(f)
        words += n
    parts += feats
    if p["age_range"]:
        parts.append(f"Age: {p['age_range']}")
    if p["materials"]:
        parts.append("Materials: " + ", ".join(p["materials"]))
    for s in review_snips[:2]:
        parts.append("Review: " + " ".join(s.split()[:60]))
    return "\n".join(parts)


RAW_COLS = {
    "Uniq Id": "uid", "Product Name": "title", "Category": "category", "Selling Price": "price",
    "About Product": "about", "Product Specification": "spec", "Technical Details": "tech",
    "Shipping Weight": "ship_w", "Model Number": "model", "Image": "image", "Product Url": "url",
    "Is Amazon Seller": "seller",
}


def build_products(slice_: str = "kids") -> pd.DataFrame:
    t0 = time.time()
    if not settings.raw_csv.exists():
        sys.exit(f"Raw CSV not found: {settings.raw_csv}")
    raw = pd.read_csv(settings.raw_csv, usecols=list(RAW_COLS)).rename(columns=RAW_COLS)
    print(f"Raw rows: {len(raw):,}")
    products = clean_frame(raw)
    products = products[products["title"].str.len() > 0]

    if slice_ == "kids":
        kids = products["category_top"].isin(KIDS_TOPS) | (products["category_top"].isna() & products["age_min_years"].notna())
        products = products[kids]
    print(f"After slice '{slice_}': {len(products):,}")
    before = len(products)
    products = products.drop_duplicates(subset=["title", "price"]).reset_index(drop=True)
    print(f"Dropped {before - len(products)} duplicate (title, price) rows")
    dup_sku = products["sku"].duplicated(keep=False)
    if dup_sku.any():
        print(f"Note: {dup_sku.sum()} rows share an ASIN (kept both): {sorted(products.loc[dup_sku, 'sku'].unique())}")

    products["enriched"] = False
    links, reviews = load_enrichment()
    if links is not None:
        products = apply_enrichment(products, links, reviews)
    add_brand_vocab(products)
    rev = build_reviews(products, reviews)
    snips = rev.groupby("product_id")["snippet"].apply(list).to_dict()
    products["review_count_kept"] = products["doc_id"].map(lambda d: len(snips.get(d, []))).astype(int)
    products["embed_text"] = [make_embed_text(p, snips.get(p["doc_id"], [])) for _, p in products.iterrows()]
    products = products.drop(columns=["enriched"])
    products["rating_count"] = products["rating_count"].astype("Int64")

    assert products["doc_id"].is_unique, "doc_id must be unique"
    settings.products_path.parent.mkdir(parents=True, exist_ok=True)
    products.to_parquet(settings.products_path, index=False)
    rev.to_parquet(settings.reviews_path, index=False)

    n = len(products)
    cov = lambda c: f"{products[c].notna().sum():,} ({products[c].notna().mean():.0%})"
    print(f"\nWrote {settings.products_path.relative_to(settings.products_path.parents[2])}: {n:,} products")
    for c in ["price", "age_min_years", "brand", "rating", "size_oz", "price_per_oz", "unit_count", "ingredients"]:
        print(f"  {c:<16} {cov(c)}")
    print(f"  brand_source     {products['brand_source'].value_counts(dropna=False).to_dict()}")
    print(f"  materials        {(products['materials'].str.len() > 0).sum():,} rows with ≥1")
    print(f"Wrote {settings.reviews_path.name}: {len(rev):,} review snippets for {rev['product_id'].nunique():,} products")
    print(f"Done in {time.time() - t0:.1f}s")
    return products


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--slice", choices=["kids", "all"], default="kids")
    build_products(ap.parse_args().slice)
