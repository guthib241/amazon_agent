import os

from amazon_agent.keywords.importers import import_all, parse_file

SQP_HEADER = ("Search Query,Search Query Score,Search Query Volume,Impressions: Total Count,Impressions: ASIN Count,"
              "Impressions: ASIN Share %,Clicks: Total Count,Clicks: Click Rate %,Clicks: ASIN Count,"
              "Clicks: ASIN Share %,Purchases: Total Count,Purchases: ASIN Count,Purchases: ASIN Share %")


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------- E1: brand and ASIN columns by whole word
def test_marketplace_column_is_not_a_brand(tmp_path):
    p = _write(tmp_path / "poe.csv", "Search Term,Search Volume (90 days),Marketplace\n"
                                     "steel water bottle,12000,amazon.com\n"
                                     "insulated water bottle,9000,amazon.de\n")
    rows, brands = parse_file(p)
    assert brands == set()
    assert all(r.brands == [] for r in rows)
    assert rows[0].volume == 12000


def test_words_that_only_contain_a_brand_hint_are_not_brands(tmp_path):
    p = _write(tmp_path / "list.csv", "Suchbegriff,Market Share,Produktmerkmal,Merkmal,Brandneu\n"
                                      "trinkflasche edelstahl,12%,Isoliert,Auslaufsicher,ja\n")
    rows, brands = parse_file(p)
    assert brands == set()
    assert rows[0].brands == []


def test_brand_columns_in_several_languages_still_count(tmp_path):
    header = ("Search Term,Top Clicked Brand #1,Top Clicked Brands #2,Marke,Top-geklickte Marke #1,Marken,"
              "Marque,Marques,Marca,Marcas,Merk,Merken,ブランド名")
    values = ["insulated water bottle"] + [f"Brand{i}" for i in range(12)]
    p = _write(tmp_path / "tst.csv", header + "\n" + ",".join(values) + "\n")
    rows, brands = parse_file(p)
    assert brands == {f"Brand{i}" for i in range(12)}
    assert rows[0].brands == [f"Brand{i}" for i in range(12)]


def test_asin_column_by_whole_word(tmp_path):
    p = _write(tmp_path / "tst.csv", "Search Term,Basin Code,Increasing Since,Top Clicked Product #1: ASIN\n"
                                     "insulated water bottle,B0BASIN001,B0INCREAS1,B0EXAMPL01\n")
    rows, _ = parse_file(p)
    assert rows[0].asins == ["B0EXAMPL01"]


# ---------------------------------------------------------------- E2: newest file's numbers win
def _sqp(path, volume, imp_total, imp_mine, clicks_mine, purch_mine, mtime):
    _write(path, f"{SQP_HEADER}\ninsulated water bottle,1,{volume},{imp_total},{imp_mine},2.5,21000,4.4,"
                 f"{clicks_mine},3.33,2100,{purch_mine},2.86\n")
    os.utime(path, (mtime, mtime))


def test_newest_sqp_week_wins_even_when_its_name_sorts_first(tmp_path):
    raw = tmp_path / "raw"
    # The newer download has the name that sorts first, so name order would pick the old week.
    _sqp(raw / "sqp" / "b_week45.csv", 52000, 480000, 12000, 700, 60, mtime=1_700_000_000)
    _sqp(raw / "sqp" / "a_week46.csv", 30000, 300000, 15000, 900, 80, mtime=1_700_600_000)
    merged, _, info = import_all(raw)
    m = {k.norm: k for k in merged}["insulated water bottle"]
    assert m.extra["sqp_volume"] == 30000            # newest weekly count, not the largest of the weeks
    assert m.extra["imp_total"] == 300000 and m.extra["imp_mine"] == 15000
    assert m.extra["clicks_mine"] == 900 and m.extra["purch_mine"] == 80
    assert [f["file"] for f in info] == ["sqp/a_week46.csv", "sqp/b_week45.csv"]   # listed by name

    # Swap the times: now the other file is the newest one and its numbers win.
    os.utime(raw / "sqp" / "b_week45.csv", (1_700_900_000, 1_700_900_000))
    merged, _, info2 = import_all(raw)
    m = {k.norm: k for k in merged}["insulated water bottle"]
    assert m.extra["sqp_volume"] == 52000 and m.extra["purch_mine"] == 60
    assert info2 == info


def test_sqp_api_weekly_files_newest_week_wins(tmp_path):
    raw = tmp_path / "raw"
    _sqp(raw / "sqp" / "sqp_api_B0EXAMPLE9_2026-11-01_2026-11-07.csv", 40000, 400000, 10000, 500, 40,
         mtime=1_700_000_000)
    _sqp(raw / "sqp" / "sqp_api_B0EXAMPLE9_2026-11-08_2026-11-14.csv", 45000, 410000, 11000, 650, 55,
         mtime=1_700_600_000)
    merged, _, _ = import_all(raw)
    m = {k.norm: k for k in merged}["insulated water bottle"]
    assert m.extra["sqp_volume"] == 45000 and m.extra["clicks_mine"] == 650 and m.extra["purch_mine"] == 55


def test_same_time_files_are_ordered_by_name(tmp_path):
    raw = tmp_path / "raw"
    _sqp(raw / "sqp" / "week_a.csv", 40000, 400000, 10000, 500, 40, mtime=1_700_000_000)
    _sqp(raw / "sqp" / "week_b.csv", 45000, 410000, 11000, 650, 55, mtime=1_700_000_000)
    for _ in range(2):  # same answer every time
        merged, _, _ = import_all(raw)
        m = {k.norm: k for k in merged}["insulated water bottle"]
        assert m.extra["sqp_volume"] == 45000 and m.extra["purch_mine"] == 55


def test_poe_volume_still_keeps_the_largest(tmp_path):
    raw = tmp_path / "raw"
    old = _write(raw / "poe" / "old.csv", "Search Term,Search Volume (Past 90 days)\ninsulated water bottle,90000\n")
    new = _write(raw / "poe" / "new.csv", "Search Term,Search Volume (Past 90 days)\ninsulated water bottle,70000\n")
    os.utime(old, (1_700_000_000, 1_700_000_000))
    os.utime(new, (1_700_600_000, 1_700_600_000))
    merged, _, _ = import_all(raw)
    assert {k.norm: k for k in merged}["insulated water bottle"].volume == 90000


def test_unreadable_file_is_reported_with_forward_slashes(tmp_path):
    raw = tmp_path / "raw"
    _write(raw / "poe" / "good.csv", "Search Term,Search Volume (Past 90 days)\ninsulated water bottle,90000\n")
    (raw / "sqp").mkdir(parents=True)
    (raw / "sqp" / "broken.xlsx").write_bytes(b"this is not a spreadsheet")
    merged, _, info = import_all(raw)
    assert [k.norm for k in merged] == ["insulated water bottle"]
    assert [f["file"] for f in info] == ["poe/good.csv", "sqp/broken.xlsx"]
    bad = info[1]
    assert bad["rows"] == 0 and bad["error"] and "\\" not in bad["file"]


# ---------------------------------------------------------------- review: one file's own duplicates
SQP_API_HEADER = ("Search Query,Search Query Score,Search Query Volume,Impressions: Total Count,Impressions: ASIN Count,"
                  "Clicks: Total Count,Clicks: ASIN Count,Cart Adds: Total Count,Cart Adds: ASIN Count,"
                  "Purchases: Total Count,Purchases: ASIN Count")


def test_same_search_twice_in_one_file_keeps_the_main_row(tmp_path):
    raw = tmp_path / "raw"
    # Inside one week, the hyphen and full-width-space spellings merge with the main search; they come later
    # (less important) and must not replace its numbers.
    _write(raw / "sqp" / "sqp_api_B0EXAMPLE9_2026-11-08_2026-11-14.csv",
           SQP_API_HEADER + "\n"
           "stainless steel water bottle,1,52000,480000,12000,21000,700,5200,160,2100,60\n"
           "stainless-steel water bottle,240,300,2900,0,110,0,20,0,9,0\n"
           "水筒 ステンレス,2,8000,60000,3000,3000,90,400,12,200,7\n"
           "水筒　ステンレス,180,800,6000,0,300,0,40,0,20,0\n")
    merged, _, _ = import_all(raw)
    m = {k.norm: k for k in merged}
    steel = m["stainless steel water bottle"]
    assert steel.extra["sqp_volume"] == 52000
    assert steel.extra["imp_mine"] == 12000 and steel.extra["clicks_mine"] == 700 and steel.extra["purch_mine"] == 60
    jp = m["水筒 ステンレス"]
    assert jp.extra["sqp_volume"] == 8000 and jp.extra["purch_mine"] == 7


def test_newer_week_replaces_the_main_row_of_the_older_week(tmp_path):
    raw = tmp_path / "raw"
    old = _write(raw / "sqp" / "sqp_api_B0EXAMPLE9_2026-11-01_2026-11-07.csv",
                 SQP_API_HEADER + "\nstainless steel water bottle,1,50000,470000,11000,20000,650,5000,150,2000,55\n")
    new = _write(raw / "sqp" / "sqp_api_B0EXAMPLE9_2026-11-08_2026-11-14.csv",
                 SQP_API_HEADER + "\n"
                 "stainless steel water bottle,1,52000,480000,12000,21000,700,5200,160,2100,60\n"
                 "stainless-steel water bottle,240,300,2900,0,110,0,20,0,9,0\n")
    os.utime(old, (1_700_000_000, 1_700_000_000))
    os.utime(new, (1_700_600_000, 1_700_600_000))
    merged, _, _ = import_all(raw)
    m = {k.norm: k for k in merged}["stainless steel water bottle"]
    assert m.extra["sqp_volume"] == 52000 and m.extra["clicks_mine"] == 700 and m.extra["purch_mine"] == 60


# ---------------------------------------------------------------- review: number columns that name the brand
BRAND_VIEW = (
    'Brand=["Trailo"],Reporting Range=["Weekly"],Select week=["Week 46 | 2026-11-08 - 2026-11-14"]\n'
    "Search Query,Search Query Score,Search Query Volume,Impressions: Total Count,Impressions: Brand Count,"
    "Impressions: Brand Share %,Clicks: Total Count,Clicks: Click Rate %,Clicks: Brand Count,Clicks: Brand Share %,"
    "Clicks: Brand Price (Median),Cart Adds: Total Count,Cart Adds: Brand Count,Cart Adds: Brand Price (Median),"
    "Purchases: Total Count,Purchases: Brand Count,Purchases: Brand Share %,Purchases: Brand Price (Median)\n"
    "insulated water bottle,1,52000,480000,12000,2.5,21000,4.4,700,3.33,$24.99,5200,160,$24.99,2100,32,1.52,$23.50\n"
    "water bottle 32 oz,2,30000,300000,9000,3,15000,5,500,3.33,$19.99,3000,90,$19.99,1500,40,2.67,$19.99\n"
)


def test_sqp_brand_view_numbers_are_not_brands(tmp_path):
    p = _write(tmp_path / "sqp" / "brand_view.csv", BRAND_VIEW)
    rows, brands = parse_file(p, "sqp")
    assert brands == set()
    assert all(r.brands == [] for r in rows)
    assert rows[0].source == "sqp" and rows[0].volume == 52000
    assert rows[0].extra["imp_mine"] == 12000 and rows[0].extra["purch_mine"] == 32   # numbers still read
    merged, seen, _ = import_all(tmp_path)
    assert seen == set() and all(not k.brands for k in merged)


def test_brand_cell_without_a_letter_is_not_a_brand(tmp_path):
    # Whatever the column is called, "32", "-" or a price is never a brand name.
    p = _write(tmp_path / "tst.csv", "Search Term,Top Clicked Brand #1,Top Clicked Brand #2,Marke\n"
                                     "water bottle 32 oz,Hydroflask,32,-\n"
                                     "steel bottle,3M,24.99 €,Okko\n")
    rows, brands = parse_file(p)
    assert brands == {"Hydroflask", "3M", "Okko"}
    assert rows[0].brands == ["Hydroflask"] and rows[1].brands == ["3M", "Okko"]


# ---------------------------------------------------------------- review: ASIN written next to Japanese text
def test_asin_column_next_to_japanese_text(tmp_path):
    p = _write(tmp_path / "tst.csv", "検索頻度ランク,検索用語,クリック数上位ブランド #1,クリック数上位ASIN #1,親ASIN\n"
                                     "15,水筒 ステンレス,サーモス,B0EXAMPL01,B0EXAMPL02\n")
    rows, brands = parse_file(p)
    assert rows[0].source == "tst" and rows[0].sfr == 15
    assert rows[0].asins == ["B0EXAMPL01", "B0EXAMPL02"]
    assert brands == {"サーモス"}


def test_hint_next_to_a_digit_still_counts(tmp_path):
    p = _write(tmp_path / "tst.csv", "Search Term,Brand1,ASIN1,Basin2\n"
                                     "insulated water bottle,Hydroflask,B0EXAMPL01,B0BASIN001\n")
    rows, brands = parse_file(p)
    assert brands == {"Hydroflask"}
    assert rows[0].asins == ["B0EXAMPL01"]
