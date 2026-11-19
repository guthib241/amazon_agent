"""Wave 3, misc: keyword rows above the first two-cell row, column choices tied to the file's sha256,
joiners left by removed emoji, junctions in the data folder, and a relative data folder in .env."""

import hashlib
import json
import os
import stat
import time

from conftest import CARD

from amazon_agent import fsutil
from amazon_agent.config import load_settings
from amazon_agent.keywords.importers import _read_rows, detect, import_all, parse_file
from amazon_agent.listing.autofix import autofix
from amazon_agent.stores import find_store

KWS = [f"water bottle {w}" for w in ("steel", "insulated", "kids", "gym", "hiking", "metal", "glass", "sports",
                                      "large", "small", "pink", "blue", "black", "white", "with straw")]


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _terms(path):
    return [r.term for r in parse_file(path)[0]]


# ---------------------------------------------------------------- importers-3: no keyword rows dropped as "titles"
def test_typed_list_with_one_comma_keeps_the_lines_above_it(tmp_path):
    lines = KWS[:8] + ["water bottle, 1 litre"] + KWS[8:]
    got = _terms(_write(tmp_path / "typed.txt", "\n".join(lines) + "\n"))
    # As before v0.5 the first line is read as the heading; every keyword line after it is kept.
    assert set(KWS[1:]) <= set(got), sorted(set(KWS) - set(got))


def test_list_with_a_notes_or_volume_column_filled_only_further_down(tmp_path):
    notes = "".join(f"{k},\n" for k in KWS[:10]) + "".join(f"{k},check\n" for k in KWS[10:])
    volumes = "".join(f"{k},\n" for k in KWS[:2]) + "".join(f"{k},{100 - i}\n" for i, k in enumerate(KWS[2:]))
    for name, text in (("notes.csv", notes), ("volumes.csv", volumes)):
        p = _write(tmp_path / name, text)
        assert set(KWS[1:]) <= set(_terms(p)), name
        assert detect(_read_rows(p))["header_row"] == 0, name


def test_few_keyword_lines_above_a_two_cell_row_are_kept(tmp_path):
    # 2 one-cell lines, then a line with a comma: the comma line holds no heading, so nothing above it is a title.
    p = _write(tmp_path / "short.txt", "yoga mat\nexercise mat\nyoga mat, thick\npilates mat\ngym mat\nfloor mat\n")
    assert {"exercise mat", "yoga mat", "pilates mat", "gym mat", "floor mat"} <= set(_terms(p))


def test_report_title_lines_above_a_table_are_still_skipped(tmp_path):
    body = "".join(f"{i},{k},{900 - i}\n" for i, k in enumerate(KWS))
    for name, text in (("one_title.csv", "Report for week 46\nA,B,C\n" + body),
                       ("three_titles.csv", "Keyword research\nExported 12 Nov\n\nMarket: US\nRank,Phrase,Est. traffic\n"
                        + body)):
        p = _write(tmp_path / name, text)
        det = detect(_read_rows(p))
        assert det["guessed"] and det["term"] == 1, (name, det)
        assert _terms(p) == KWS, name
    # a known column name marks the heading even when no column holds numbers; the brand column is then read
    p = _write(tmp_path / "brands.csv", "My competitor list\nPhrase,Brand\nhydro flask bottle,Hydro Flask\n"
                                        "stanley cup,Stanley\nyeti bottle,Yeti\n")
    rows, brands = parse_file(p)
    assert [r.term for r in rows] == ["hydro flask bottle", "stanley cup", "yeti bottle"]
    assert brands == {"Hydro Flask", "Stanley", "Yeti"}


def test_volume_column_under_a_title_is_found(tmp_path):
    p = _write(tmp_path / "titled.csv", "Keyword ideas Nov 2026\nPhrase,Search Volume\ninsulated water bottle,1200\n"
                                        "steel water bottle,800\nkids water bottle,300\n")
    by = {r.term: r.volume for r in parse_file(p)[0]}
    assert by == {"insulated water bottle": 1200, "steel water bottle": 800, "kids water bottle": 300}


def test_volume_rank_or_asin_heading_under_four_or_more_title_lines(tmp_path):
    # A search volume, rank or ASIN column name is never a search term: it marks the heading however many
    # report-title lines come before it, so the volume and brand columns are read and no title becomes a keyword.
    titles = "Keyword research - Trailo bottle\nMarketplace: amazon.de\nDate: 2026-11-12\nSource: own research\n\n"
    body = "".join(f"{k},{900 - i},Trailo\n" for i, k in enumerate(KWS[:6]))
    p = _write(tmp_path / "own.csv", titles + "Phrase,Search Volume,Brand\n" + body)
    rows, brands = parse_file(p)
    assert [(r.term, r.volume) for r in rows] == [(k, 900 - i) for i, k in enumerate(KWS[:6])]
    assert brands == {"Trailo"} and detect(_read_rows(p))["type"] == "poe"
    for heading, col in (("Phrase,Search Frequency Rank", "sfr"), ("Phrase,Top ASIN", "asins")):
        body = "".join(f"{k},{i + 1 if col == 'sfr' else f'B0{i:08d}'}\n" for i, k in enumerate(KWS[:6]))
        p = _write(tmp_path / f"{col}.csv", "Keyword report\nMarketplace US\nWeek 46\nGenerated 12 Nov\n"
                   + heading + "\n" + body)
        rows = parse_file(p)[0]
        assert [r.term for r in rows] == KWS[:6], heading
        if col == "sfr":
            assert rows[0].sfr == 1
        else:
            assert rows[0].asins == ["B000000000"]


def test_a_no_value_mark_or_word_in_a_volume_column_is_not_a_heading(tmp_path):
    # 'water bottle kids,-' is a keyword whose volume is unknown, not the heading of a table under two titles.
    for mark in ("-", "n/a", "N/A", "?", "--", "new", "tbd"):
        text = f"{KWS[0]},\n{KWS[1]},\n{KWS[2]},{mark}\n" + "".join(f"{k},{1000 - i}\n" for i, k in enumerate(KWS[3:]))
        p = _write(tmp_path / "own.csv", text)
        assert set(KWS[1:]) <= set(_terms(p)), mark
        assert detect(_read_rows(p))["header_row"] == 0, mark


def test_a_brand_word_in_a_typed_line_is_not_a_heading(tmp_path):
    p = _write(tmp_path / "typed.txt", "insulated water bottle\nsteel water bottle\nbest water bottle brands, top\n"
                                       + "".join(f"{k}\n" for k in KWS))
    assert {"steel water bottle", "best water bottle brands"} | set(KWS) <= set(_terms(p))


def test_titled_table_with_gaps_or_ranges_in_the_number_column(tmp_path):
    # '-' cells and '< 100' or '10k+' values still make a column of numbers, so the title lines are skipped.
    cells = {"dash": lambda i: str(900 - i) if i % 3 == 0 else "-", "range": lambda i: "< 100" if i % 2 else "10k+"}
    for name, cell in cells.items():
        body = "".join(f"{k},{cell(i)}\n" for i, k in enumerate(KWS))
        p = _write(tmp_path / f"{name}.csv", "Keyword research\nExported 12 Nov\nPhrase,Est. traffic\n" + body)
        assert _terms(p) == KWS, name


# ---------------------------------------------------------------- importers-2 / W-3: column choice tied to the file
ODD = "Report for week 46\nA,B,C\nx,insulated water bottle,1200\ny,steel water bottle,800\n"


def _odd(tmp_path):
    raw = tmp_path / "raw"
    f = _write(raw / "other" / "odd.csv", ODD)
    return raw, f


def _save(raw, entry):
    (raw / ".mappings.json").write_text(json.dumps({"other/odd.csv": entry}), encoding="utf-8")


def _volumes(raw):
    merged, _, info = import_all(raw)
    return {m.norm: m.volume for m in merged}, info


def test_column_choice_applies_while_the_file_is_unchanged(tmp_path):
    raw, f = _odd(tmp_path)
    digest = hashlib.sha256(f.read_bytes()).hexdigest()
    _save(raw, {"header_row": 1, "term": 1, "volume": 2, "sfr": None, "sha256": digest})
    vols, info = _volumes(raw)
    assert vols["insulated water bottle"] == 1200 and "note" not in info[0]


def test_column_choice_without_or_with_a_wrong_fingerprint_is_ignored(tmp_path):
    raw, f = _odd(tmp_path)
    for entry in ({"header_row": 1, "term": 1, "volume": 2},                        # saved before fingerprints
                  {"header_row": 1, "term": 1, "volume": 2, "sha256": "0" * 64},
                  {"header_row": 1, "term": 1, "volume": 2, "sha256": None}):
        _save(raw, entry)
        vols, info = _volumes(raw)
        assert vols["insulated water bottle"] is None, entry       # read automatically: no volume heading
        assert info[0]["rows"] == 2 and "different copy" in info[0]["note"]


def test_a_new_file_under_the_same_name_is_read_automatically(tmp_path):
    raw, f = _odd(tmp_path)
    _save(raw, {"header_row": 1, "term": 1, "volume": 2, "sha256": hashlib.sha256(f.read_bytes()).hexdigest()})
    f.write_text("Search Term,Search Volume\nsteel bottle,500\ngym bottle,300\nkids bottle,200\n", encoding="utf-8")
    vols, info = _volumes(raw)
    assert vols == {"steel bottle": 500, "gym bottle": 300, "kids bottle": 200}
    assert info[0]["type"] == "poe"


def test_a_damaged_mappings_file_does_not_stop_the_import(tmp_path):
    raw, f = _odd(tmp_path)
    for text in ("[1, 2]", "not json", '{"other/odd.csv": "x"}'):
        (raw / ".mappings.json").write_text(text, encoding="utf-8")
        merged, _, info = import_all(raw)
        assert {m.norm for m in merged} == {"insulated water bottle", "steel water bottle"}
        assert not info[0].get("error")


# ---------------------------------------------------------------- autofix: joiners of removed emoji
UK = find_store("amazon.co.uk")
LISTING_UK = {
    "title": "Trailo Insulated Water Bottle 750 ml, Stainless Steel, Leak-Proof Lid",
    "item_highlights": "",
    "bullets": ["Keeps drinks cold for 24 hours", "Leak-proof lid", "Fits most car cup holders", "18/8 stainless steel",
                "Sage green or black"],
    "description": "Insulated stainless steel water bottle for hikers and commuters.",
    "backend": "flask thermos hydration trekking camping",
}


def test_removed_family_emoji_leaves_no_joiners_anywhere():
    family = "\U0001F468‍\U0001F469‍\U0001F467"
    bad = dict(LISTING_UK, title=f"Trailo Family {family} Bottle 750 ml insulated",
               bullets=[f"Family {family} bottle"] + LISTING_UK["bullets"][1:],
               item_highlights=f"Family {family} bottle")
    fixed, _ = autofix(bad, CARD, UK, [])
    assert fixed["title"] == "Trailo Family Bottle 750 ml insulated"
    assert fixed["bullets"][0] == "Family bottle" and fixed["item_highlights"] == "Family bottle"


# ---------------------------------------------------------------- fsutil: links and junctions are never entered
def _old_temp(folder):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / ".1a2b3c4d.tmp"
    p.write_bytes(b"x")
    old = time.time() - 3 * 86400
    os.utime(p, (old, old))
    return p


class _FakeStat:
    def __init__(self, attrs, tag):
        self.st_mode = stat.S_IFDIR | 0o755
        self.st_file_attributes = attrs
        self.st_reparse_tag = tag


def test_junction_check_works_without_os_path_isjunction(monkeypatch, tmp_path):
    real_lstat = os.lstat
    tags = {"junction": 0xA0000003, "symlink": 0xA000000C, "onedrive": 0x9000601A}
    fake = {str(tmp_path / name): _FakeStat(0x10 | 0x400, tag) for name, tag in tags.items()}
    fake[str(tmp_path / "plain")] = _FakeStat(0x10, 0)
    monkeypatch.setattr(os, "lstat", lambda p, *a, **k: fake.get(str(p)) or real_lstat(p, *a, **k))
    monkeypatch.delattr(os.path, "isjunction", raising=False)          # as on Python 3.11
    assert fsutil._is_link(str(tmp_path / "junction")) and fsutil._is_link(str(tmp_path / "symlink"))
    assert not fsutil._is_link(str(tmp_path / "onedrive")) and not fsutil._is_link(str(tmp_path / "plain"))
    inside = _old_temp(tmp_path / "junction")
    cloud = _old_temp(tmp_path / "onedrive")
    assert fsutil.remove_stale_temp_files(tmp_path) == 1
    assert inside.exists() and not cloud.exists()


def test_symlinked_folder_is_not_entered(tmp_path):
    outside = tmp_path / "outside"
    kept = _old_temp(outside)
    root = tmp_path / "data"
    gone = _old_temp(root / "products")
    try:
        os.symlink(outside, root / "link", target_is_directory=True)
    except (OSError, NotImplementedError):
        return                                   # no right to make links here (Windows without developer mode)
    assert fsutil.remove_stale_temp_files(root) == 1
    assert kept.exists() and not gone.exists()


# ---------------------------------------------------------------- config: relative data folder in .env
def test_relative_data_dir_is_inside_the_agent_folder(monkeypatch, tmp_path):
    root = tmp_path / "agent"
    elsewhere = tmp_path / "elsewhere"
    root.mkdir()
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)                      # agent.bat started from another folder
    monkeypatch.setenv("AMAZON_AGENT_DATA_DIR", "mydata")
    s = load_settings(root=root, env_file=root / "no.env")
    assert s.data_dir == root / "mydata"
    monkeypatch.setenv("AMAZON_AGENT_DATA_DIR", str(tmp_path / "abs"))
    assert load_settings(root=root, env_file=root / "no.env").data_dir == tmp_path / "abs"
    monkeypatch.delenv("AMAZON_AGENT_DATA_DIR")
    assert load_settings(root=root, env_file=root / "no.env").data_dir == root / "data"
    # an explicit data_dir is used as passed
    assert str(load_settings(root=root, env_file=root / "no.env", data_dir="rel").data_dir) == "rel"


def test_relative_data_dir_from_the_env_file(monkeypatch, tmp_path):
    root = tmp_path / "agent"
    root.mkdir()
    (root / ".env").write_text("AMAZON_AGENT_DATA_DIR=store/data\n", encoding="utf-8")
    monkeypatch.setenv("AMAZON_AGENT_DATA_DIR", "")          # so the value .env sets is removed after the test
    monkeypatch.delenv("AMAZON_AGENT_DATA_DIR")
    monkeypatch.chdir(tmp_path)
    s = load_settings(root=root)
    assert s.data_dir == root / "store" / "data"


def test_a_column_choice_for_another_copy_of_the_file_is_told_in_the_feed(settings, ledger):
    """[W-3] A saved column choice whose sha256 doesn't match the file is ignored, and the seller is told."""
    from amazon_agent.llm import LLM
    from amazon_agent.pipeline import run_all
    from amazon_agent.product.card import save_card
    from fakes import FakeTransport

    pdir = settings.products_dir / "x"
    save_card(pdir, CARD)
    raw = pdir / "raw"
    f = _write(raw / "other" / "odd.csv", "Report\nA,B,C\nx,insulated water bottle,1200\ny,steel water bottle,800\n")
    old = {"header_row": 1, "term": 1, "volume": 2, "sfr": None, "sha256": hashlib.sha256(b"older copy").hexdigest()}
    _write(raw / ".mappings.json", json.dumps({"other/odd.csv": old}))
    run_all(settings, ledger, LLM(settings, ledger, transport=FakeTransport()))
    warns = [r for r in ledger.activity_tail() if r["kind"] == "warn" and "odd.csv" in r["text"]]
    assert warns and "Columns chosen earlier" in warns[0]["text"], [r["text"] for r in ledger.activity_tail()]
    assert f.exists()
