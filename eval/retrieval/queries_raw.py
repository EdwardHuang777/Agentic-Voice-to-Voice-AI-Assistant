"""Raw query list for the golden set (Part E). `build_golden_set.py` pools candidates and has an LLM judge label them.

Each row: (category, query, filters dict). category in discovery | constraints | brand | comparison |
not_in_catalog | asr_style.
"""
QUERIES = [
    # plain discovery
    ("discovery", "wooden puzzle for toddlers", {}),
    ("discovery", "building blocks for a preschooler", {}),
    ("discovery", "stuffed animal plush bear", {}),
    ("discovery", "board game for family night", {}),
    ("discovery", "art supplies for kids crayons markers", {}),
    ("discovery", "toy cars and trucks", {}),
    ("discovery", "baby rattle or teether for a newborn", {}),
    ("discovery", "doll house with furniture", {}),
    ("discovery", "science kit for kids", {}),
    ("discovery", "musical instrument toy for kids", {}),
    ("discovery", "pretend play kitchen set", {}),
    ("discovery", "card game for teenagers", {}),
    # constraint-heavy
    ("constraints", "eco-friendly wooden toy for a 3 year old", {"max_price": 25, "child_age_years": 3}),
    ("constraints", "puzzle for a 4 year old", {"max_price": 15, "child_age_years": 4}),
    ("constraints", "educational toy for a 5 year old", {"max_price": 30, "child_age_years": 5}),
    ("constraints", "gift for a 2 year old", {"max_price": 20, "child_age_years": 2}),
    ("constraints", "wooden blocks", {"max_price": 40, "child_age_years": 3}),
    ("constraints", "stacking toy for an infant", {"max_price": 15, "child_age_years": 1}),
    ("constraints", "strategy board game for a 10 year old", {"max_price": 35, "child_age_years": 10}),
    ("constraints", "plush toy", {"max_price": 12, "child_age_years": 3}),
    ("constraints", "craft kit for a 7 year old", {"max_price": 25, "child_age_years": 7}),
    ("constraints", "non-toxic art set for toddlers", {"max_price": 20, "child_age_years": 2}),
    ("constraints", "outdoor toy for a 6 year old", {"max_price": 30, "child_age_years": 6}),
    ("constraints", "baby gift under ten dollars", {"max_price": 10}),
    # brand
    ("brand", "Melissa & Doug wooden puzzle", {"brand": "Melissa"}),
    ("brand", "Melissa & Doug toys for a 3 year old", {"brand": "Melissa", "child_age_years": 3}),
    ("brand", "LEGO building set", {"brand": "LEGO"}),
    ("brand", "Crayola art set", {"brand": "Crayola"}),
    ("brand", "Fisher-Price toy for a baby", {"brand": "Fisher"}),
    ("brand", "Hasbro board game", {"brand": "Hasbro"}),
    ("brand", "Playmobil figures", {"brand": "Playmobil"}),
    ("brand", "Schleich animal figures", {"brand": "Schleich"}),
    # comparison style
    ("comparison", "compare wooden puzzles and jigsaw puzzles for a 4 year old", {"child_age_years": 4}),
    ("comparison", "cheapest building blocks set", {}),
    ("comparison", "best value educational toy for toddlers", {"child_age_years": 2}),
    ("comparison", "plush toy versus a wooden toy for a baby", {"child_age_years": 1}),
    # not in catalog
    ("not_in_catalog", "stainless steel cleaner", {}),
    ("not_in_catalog", "laptop charger usb c", {}),
    ("not_in_catalog", "protein powder for athletes", {}),
    ("not_in_catalog", "mens running shoes size 10", {}),
    ("not_in_catalog", "organic baby food puree", {}),
    ("not_in_catalog", "electric toothbrush", {}),
    # ASR / spelling noise
    ("asr_style", "recommend a wooden toy for a three year old under twenty five dollars", {"max_price": 25, "child_age_years": 3}),
    ("asr_style", "melissa and doug puzzel for my daughter", {}),
    ("asr_style", "crayola crayons for a toddler", {}),
    ("asr_style", "a lego set for a seven year old under fifty dollars", {"max_price": 50, "child_age_years": 7}),
    ("asr_style", "stuffed animals for a baby that are safe", {}),
    ("asr_style", "something to keep a five year old busy on a long car ride", {"child_age_years": 5}),
    ("asr_style", "birthday present for a four year old girl", {"child_age_years": 4}),
    ("asr_style", "toy that teaches counting and numbers", {}),
    ("asr_style", "jigsaw puzzel with big peices", {}),
]
