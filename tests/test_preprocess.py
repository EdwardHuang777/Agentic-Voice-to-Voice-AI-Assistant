"""Unit tests for A (wwang0731)'s cleaning functions, on the real messy values found in the raw CSV."""
import pytest

from voice_commerce.data.preprocess import (
    brand_from_spec,
    brand_from_title,
    extract_materials,
    extract_size_oz,
    extract_unit_count,
    parse_age,
    parse_price,
    parse_spec,
    parse_weight_lb,
    size_text,
    split_category,
    split_features,
)

CSS_PRICE = ("$ 19 99 $39.95 #listPriceLegalMessageText { margin-left: 4px !important; } "
             "#listPriceLegalMessage .a-icon-popover { display: none !important; } Save $19.96 (50%)")


@pytest.mark.parametrize("raw, price, lo, hi, display", [
    ("$12.79", 12.79, None, None, "$12.79"),
    ("$15.99 - $44.99", 15.99, 15.99, 44.99, "$15.99 - $44.99"),
    ("$6.94 $ 6 . 94", 6.94, None, None, "$6.94"),
    (CSS_PRICE, 19.99, None, None, "$19.99"),          # selling price, not the $39.95 list price
    ("$1,299.00", 1299.0, None, None, "$1,299.00"),
    ("Total price:", None, None, None, None),
    (float("nan"), None, None, None, None),
])
def test_parse_price(raw, price, lo, hi, display):
    out = parse_price(raw)
    assert out["price"] == pytest.approx(price) if price else out["price"] is None
    assert (out["price_min"], out["price_max"], out["price_display"]) == (lo, hi, display)


@pytest.mark.parametrize("raw, lo, hi", [
    ("3yearsandup", 3, 99),
    ("4-12years", 4, 12),
    ("36months-15years", 3, 15),
    ("18months-8years", 1.5, 8),
    ("0monthsandup", 0, 99),
    ("3months-8years", 0.25, 8),
    (None, None, None),
    ("garbage", None, None),
])
def test_parse_age(raw, lo, hi):
    a, b, label = parse_age(raw)
    assert (a, b) == (lo, hi)
    assert (label is None) == (lo is None)


def test_age_labels_readable():
    assert parse_age("3yearsandup")[2] == "3 years and up"
    assert parse_age("36months-15years")[2] == "3-15 years"


def test_parse_spec_normalizes_keys():
    s = parse_spec("ShippingWeight:13.4ounces(View)|Manufacturer recommended age:8yearsandup|ASIN:B076Y2SNHM")
    assert s["shippingweight"].startswith("13.4ounces")
    assert s["manufacturerrecommendedage"] == "8yearsandup"
    assert s["asin"] == "B076Y2SNHM"


def test_parse_weight():
    assert parse_weight_lb("10.7 pounds") == 10.7
    assert parse_weight_lb("12.8 ounces") == pytest.approx(0.8)
    assert parse_weight_lb(None) is None


def test_split_features_drops_boilerplate_and_dupes():
    raw = "Make sure this fits by entering your model number. | Made of wood | Made of wood |  Safe paint "
    assert split_features(raw) == ["Made of wood", "Safe paint"]


def test_split_category():
    assert split_category("Toys & Games | Puzzles | Jigsaw Puzzles") == (
        "Toys & Games > Puzzles > Jigsaw Puzzles", "Toys & Games", "Jigsaw Puzzles")
    assert split_category(None) == (None, None, None)


@pytest.mark.parametrize("title, oz", [
    ("Play-Doh Putty Gemerald Metallic Green Putty for Kids 3 Years & Up, 3.2 oz Tin", 3.2),
    ("Humbrol Acrylic Spray Matt Shade 30 Paint Model Kit, 150ml, Dark Green", 150 / 29.5735),
    ("Crayola Dough, Molding Dough for Kids, 3 lbs., Red", 48),
    ("School Smart 88679 Non Toxic Modeling Dough - 3 1/3 pounds - Orange", 53.333),
    ("Steve Spangler's Water Jelly Crystals Kit Clear Crystals Polymer Clay (100 grams)", 100 / 28.3495),
])
def test_size_oz_consumables(title, oz):
    assert extract_size_oz(size_text(title, [])) == pytest.approx(oz, rel=1e-3)


@pytest.mark.parametrize("title", [
    "Hot Wheels Wild Racer Cups, 9 oz., Party Favor",                       # container capacity
    "Gorilla Playsets 01-3036-G Malibu Playhouse Wooden Playhouse for Kids",  # model number, not grams
    "Redcat Racing HX-3CC 3KG Servo with Clutch",                           # torque rating
])
def test_size_oz_rejects_non_content_sizes(title):
    assert extract_size_oz(size_text(title, ["Weighs 7 lbs"])) is None


@pytest.mark.parametrize("title, n", [
    ("Peppa Pig Shape Sorter Clock Puzzle (12Piece)", 12),
    ("Woodstock- Collage 500 pc Puzzle", 500),
    ("PLUS PLUS - Construction Building Toy - 3,600 Pieces with Storage Tub", 3600),
    ("Creative Converting 8 Count Hot/Cold Cups", 8),
    ("Bubble wands, pack of 3", 3),
    ("Wooden train", None),
])
def test_unit_count(title, n):
    assert extract_unit_count(title) == n


def test_materials():
    m = extract_materials("Wooden blocks, BPA free, non-toxic water based paint, organic cotton bag")
    assert {"wood", "BPA-free", "non-toxic", "water-based paint", "organic cotton"} <= set(m)
    assert "cotton" not in m


def test_brand_rules():
    assert brand_from_spec("AnagramInternational", "Anagram International 3085101 Balloon") == "Anagram International"
    assert brand_from_spec("CreativeConverting", "Happy Birthday Banner") == "Creative Converting"
    assert brand_from_title("Terra by Battat – 4 Dinosaur Toys") == "Battat"
    assert brand_from_title("DC Comics Bombshells Statue by Joëlle Jones Statue") is None
