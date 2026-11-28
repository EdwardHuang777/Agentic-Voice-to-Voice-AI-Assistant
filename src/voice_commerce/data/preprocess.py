"""Raw Amazon CSV -> data/processed/products.parquet. Owner: A.

Run:  python -m voice_commerce.data.preprocess

Output contract (products.parquet): one row per product, these columns at minimum
(see data/README.md for the source of each and handoff/handoff_A.md for the cleaning rules):

    doc_id            str    'amz-' + Uniq Id[:12]          (unique, the private citation id)
    sku               str    ASIN from Product Url /dp/<ASIN>
    title             str
    brand             str?   Manufacturer from Product Specification, else derived; null if unknown
    brand_source      str?   'spec' | 'title' | 'llm' | null
    category          str?   full path, ' > ' separated
    category_top      str?   first level, e.g. 'Toys & Games'
    price             float? parsed Selling Price (single value); null if unparseable
    price_min/max     float? for ranges like '$15.99 - $44.99'
    price_display     str?   original string, cleaned of CSS junk
    size_oz           float? stated content size in ounces ('8 oz', '4-pack x 5 oz' -> 20, lb/g/ml converted);
                             NOT shipping/item weight
    price_per_oz      float? price / size_oz   (INSTRUCTION.md: normalize units, e.g. price per ounce)
    unit_count        float? pieces/count parsed from title ('10Piece', '24-count', 'pack of 3')
    price_per_piece   float? price / unit_count
    rating            float? always null in this dataset (column kept for the target schema)
    ingredients       str?   null unless extractable (column kept for the target schema)
    materials         list[str]  lexicon matches: wood, bamboo, plastic, silicone, cotton, BPA-free, non-toxic...
    age_min_years     float? from 'Manufacturer recommended age' ('3yearsandup' -> 3, '36months-15years' -> 3)
    age_max_years     float?
    age_range         str?   human readable, e.g. '3 years and up'
    features          str    About Product, boilerplate removed ('Make sure this fits ...')
    tech_details      str    Technical Details (cleaned)
    shipping_weight_lb float?
    model_number      str?
    product_url       str
    image_url         str?   first URL of the Image field
    is_amazon_seller  bool
    embed_text        str    Title + Features (+ selected details): exactly what gets embedded
"""
from __future__ import annotations


def build_products():
    raise NotImplementedError("TODO(A)")


if __name__ == "__main__":
    build_products()
