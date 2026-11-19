"""Read keyword files the seller downloaded by hand from Seller Central.

Supported: Product Opportunity Explorer search-terms downloads, Brand Analytics Top Search Terms downloads,
and any other list (CSV/XLSX with a keyword column, or a .txt with one keyword per line). Column names are
matched loosely (several Seller Central interface languages), and metadata lines above the header are skipped.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..fsutil import sha256_file
from ..textutil import find_asins, norm_keyword, norm_text

SUPPORTED = {".csv", ".tsv", ".txt", ".xlsx", ".xlsm"}

TERM_HEADERS = {
    "search term", "search terms", "search query", "customer search term", "keyword", "keywords", "keyword phrase",
    "query", "search keyword", "suchbegriff", "suchanfrage", "terme de recherche", "requête de recherche",
    "término de búsqueda", "termino de busqueda", "termine di ricerca", "termo de pesquisa", "zoekterm", "sökterm",
    "wyszukiwane hasło", "arama terimi", "検索キーワード", "検索語句", "検索ワード", "検索用語", "कीवर्ड", "مصطلح البحث",
}
SFR_HINTS = ("search frequency rank", "frequency rank", "häufigkeitsrang", "rang de fréquence", "rango de frecuencia",
             "classifica frequenza", "検索頻度ランク")
VOLUME_HINTS = ("search volume", "search query volume", "suchvolumen", "volume de recherche", "volumen de búsqueda", "volume di ricerca",
                "volume de pesquisa", "zoekvolume", "検索ボリューム")
# Whole words of the column name ("Marke" yes, "Marketplace" or "Produktmerkmal" no); CJK matches anywhere.
BRAND_HINTS = ("brand", "brands", "marke", "marken", "marque", "marques", "marca", "marcas", "merk", "merken", "ブランド")
ASIN_HINTS = ("asin", "asins")
# Number columns that name the brand hold counts, shares and prices, not brand names (Search Query Performance
# Brand View: "Impressions: Brand Count", "Clicks: Brand Share %", "Clicks: Brand Price (Median)").
BRAND_METRIC_WORDS = ("count", "counts", "share", "shares", "price", "prices", "rate", "rates", "median")


def _glued(ch: str) -> bool:
    """A letter of a script that puts spaces between words (Latin, Greek, Cyrillic...). Digits, signs and
    Chinese or Japanese characters (written without spaces) do not make a hint part of a longer word."""
    return ch.isalpha() and ord(ch) < 0x2E80


def _has_word(header: str, hints: tuple[str, ...]) -> bool:
    """True when one of the hints is a whole word of the (normalised) column name, not part of a longer word:
    'marke' is in 'top geklickte marke #1' but not in 'marketplace'; 'asin' is in 'クリック数上位asin #1' and
    'asin1' but not in 'basin'. A CJK hint matches anywhere."""
    for x in hints:
        if any(ord(ch) > 0x2E80 for ch in x):
            if x in header:
                return True
            continue
        i = header.find(x)
        while i >= 0:
            j = i + len(x)
            if (i == 0 or not _glued(header[i - 1])) and (j == len(header) or not _glued(header[j])):
                return True
            i = header.find(x, i + 1)
    return False


@dataclass
class KeywordRow:
    term: str
    norm: str
    source: str              # poe | tst | other
    file: str
    volume: int | None = None
    volume_window: str = ""
    sfr: int | None = None
    brands: list[str] = field(default_factory=list)
    asins: list[str] = field(default_factory=list)
    extra: dict = field(default_factory=dict)


@dataclass
class MergedKeyword:
    norm: str
    term: str
    sources: set[str] = field(default_factory=set)
    volume: int | None = None
    volume_window: str = ""
    sfr: int | None = None
    brands: set[str] = field(default_factory=set)
    asins: set[str] = field(default_factory=set)
    files: set[str] = field(default_factory=set)
    extra: dict = field(default_factory=dict)


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _read_rows(path: Path) -> list[list[str]]:
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True, data_only=True)
        rows: list[list[str]] = []
        try:
            for ws in wb.worksheets:
                for r in ws.iter_rows(values_only=True):
                    rows.append(["" if v is None else str(v).strip() for v in r])
                rows.append([])  # sheet break
        finally:
            wb.close()
        return rows
    text = _decode(path.read_bytes())
    sample = "\n".join(text.splitlines()[:30])
    delim = None
    counts = {d: sample.count(d) for d in (",", ";", "\t", "|")}
    best = max(counts, key=counts.get)
    if counts[best] > 0:
        delim = best
    if delim is None:
        return [[line.strip()] for line in text.splitlines()]
    return [[c.strip() for c in row] for row in csv.reader(io.StringIO(text), delimiter=delim)]


def _is_term_header(cell: str) -> bool:
    return norm_text(cell).strip(" :") in TERM_HEADERS


def _to_int(value: str) -> int | None:
    v = (value or "").strip().lower().replace(" ", "").replace(" ", "")
    if not v or v in ("-", "n/a", "na", "--"):
        return None
    m = re.fullmatch(r"([\d.,]+)\s*([km])?", v)
    if m and m.group(2):
        num = float(m.group(1).replace(",", "."))
        return int(num * (1000 if m.group(2) == "k" else 1_000_000))
    digits = re.sub(r"[^\d]", "", v.split(".")[0] if re.fullmatch(r"\d+\.\d{1,2}", v) else v)
    return int(digits) if digits else None


def _volume_priority(header: str) -> int:
    h = norm_text(header)
    for i, window in enumerate(("360", "180", "90", "30", "7")):
        if window in h:
            return i
    return 9


def _to_pct(value: str) -> float | None:
    v = (value or "").strip().replace("%", "").replace("\u00a0", "").replace(" ", "")
    if not v or v in ("-", "n/a", "na", "--"):
        return None
    if v.count(",") == 1 and "." not in v:
        v = v.replace(",", ".")
    try:
        return float(v.replace(",", ""))
    except ValueError:
        return None


# Extra numbers kept on this PC for scoring (never sent to the AI model, concern C15).
# Each rule: (key, words that must all be in the column name, words that must not be).
_METRIC_RULES = [
    ("imp_total", ("impressions", "total"), ()),
    ("imp_mine", ("impressions",), ("total", "share", "%")),
    ("imp_share", ("impressions", "share"), ()),
    ("clicks_total", ("clicks", "total"), ()),
    ("clicks_mine", ("clicks",), ("total", "share", "%", "rate", "price", "shipping")),
    ("clicks_share", ("clicks", "share"), ()),
    ("purch_total", ("purchases", "total"), ()),
    ("purch_mine", ("purchases",), ("total", "share", "%", "rate", "price", "shipping")),
    ("purch_share", ("purchases", "share"), ()),
    ("growth_pct", ("growth",), ()),
    ("conversion_pct", ("conversion rate",), ()),
]


def _metric_columns(hnorm: list[str]) -> dict[str, int]:
    cols: dict[str, int] = {}
    for key, need, avoid in _METRIC_RULES:
        for i, h in enumerate(hnorm):
            if all(w in h for w in need) and not any(w in h for w in avoid) and key not in cols:
                cols[key] = i
    return cols


def _real_term(n: str) -> bool:
    """A search, not a stray letter or code: at least 2 characters (1 is fine in Chinese/Japanese)."""
    return len(n) >= 2 or bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", n))


_NUMBER = re.compile(r"[<>~≤≥]?\s*[$€£¥₹]?[-+]?\d[\d\s.,'\u00a0\u202f]*(?:%|[kKmM])?\+?")
# What a number column shows when it has no value: neither a number nor a column name.
_NO_VALUE = {"-", "--", "–", "—", "n/a", "na", "#n/a", "?"}


def _no_value(cell: str) -> bool:
    return cell.strip().casefold() in _NO_VALUE


def _is_number(cell: str) -> bool:
    """A count, share or price ('1,234', '40.2%', '$1.20', '12k', '< 100', '10k+'), not a name."""
    return bool(_NUMBER.fullmatch(cell.strip()))


def _words(cell: str) -> set[str]:
    return {w for w in norm_text(cell).split() if len(w) >= 2 and re.search(r"[^\W\d_]", w)}


def _reads_like(cell: str, vals: list[str]) -> bool:
    """The cell reads like the values under it (one more entry of the list, not the column's name): it is one of
    them, or at least half of its words are words of theirs ('water bottle kids' above 'water bottle gym')."""
    n = norm_text(cell)
    if any(norm_text(v) == n for v in vals):
        return True
    words = _words(cell)
    vocab = set().union(*(_words(v) for v in vals)) if vals else set()
    return bool(words) and 2 * len(words & vocab) >= len(words)


def _heading_under_titles(rows: list[list[str]], first: int) -> bool:
    """True when row `first` (the first one with 2 or more filled cells) is the heading of a table under
    report-title lines, so the one-cell lines above it can be skipped. A heading holds no numbers and names the
    columns below it. A search volume, search frequency rank or ASIN column name is never a search term, so it
    marks the heading however many title lines there are. Weaker signs count only under 1-3 one-cell lines, and
    only when no cell is a no-value mark ('-', 'n/a') or reads like an entry of its column: a brand column name,
    or a name above a column of numbers ('-' and 'n/a' left out). Otherwise the one-cell lines may be keywords of
    a list without a heading (a notes or volume column filled only further down, a typed list with a comma in one
    line), and they are read, not dropped: a title line read as a keyword is easier to see and block than a
    keyword that silently goes missing."""
    lead = [r for r in rows[:first] if any(c.strip() for c in r)]
    if not lead:
        return False
    head = [c.strip() for c in rows[first]]
    if any(_is_number(c) for c in head if c):
        return False
    hnorm = [norm_text(c) for c in head]
    if any(h and (any(x in h for x in SFR_HINTS + VOLUME_HINTS) or _has_word(h, ASIN_HINTS)) for h in hnorm):
        return True
    if len(lead) > 3 or any(_no_value(c) for c in head):
        return False
    below = [r for r in rows[first + 1:first + 201] if any(c.strip() for c in r)]
    cols = [[r[i].strip() for r in below if i < len(r) and r[i].strip() and not _no_value(r[i])]
            for i in range(len(head))]
    if any(name and _reads_like(name, vals) for name, vals in zip(head, cols)):
        return False
    if any(h and _has_word(h, BRAND_HINTS) for h in hnorm):
        return True
    for name, vals in zip(head, cols):
        nums = sum(1 for v in vals if _is_number(v))
        if name and nums >= 2 and nums >= 0.8 * len(vals):
            return True
    return False


def _guess_term_column(rows: list[list[str]]) -> tuple[int, int] | None:
    """No known keyword header: pick the column that looks most like search terms (mostly letters,
    1-8 words, usually several). Report-title lines above a table's heading are skipped (_heading_under_titles);
    without such a heading the first line is the header, as before. Returns (header_row_index, column) or None."""
    first = next((i for i, r in enumerate(rows[:40]) if len([c for c in r if c.strip()]) >= 2), 0)
    if first and any(c.strip() for r in rows[:first] for c in r) and not _heading_under_titles(rows, first):
        first = 0
    sample = [r for r in rows[first:first + 200] if any(c.strip() for c in r)]
    if len(sample) < 3:
        return None
    width = max(len(r) for r in sample)
    best, best_score = None, 0.0
    for col in range(width):
        vals = [r[col].strip() for r in sample[1:] if col < len(r) and r[col].strip()]
        if not vals:
            continue
        good = [v for v in vals if re.search(r"[^\W\d_]", v) and 1 <= len(v.split()) <= 8 and not find_asins(v)
                and len(v) <= 80 and _real_term(norm_text(v))]
        multi = sum(1 for v in good if len(v.split()) >= 2)
        score = len(good) / len(sample[1:]) + 0.25 * multi / len(sample[1:])
        if score > best_score:
            best, best_score = col, score
    if best is None or best_score < 0.6:
        return None
    return first, best


def detect(rows: list[list[str]]) -> dict:
    """What the importer will read from a file: header row, keyword column, volume, rank, type."""
    header_idx = None
    for i, row in enumerate(rows[:40]):
        if any(_is_term_header(c) for c in row):
            header_idx = i
            break
    guessed = False
    if header_idx is None:
        single = all(len([c for c in r if c.strip()]) <= 1 for r in rows[:50])
        guess = None if single else _guess_term_column(rows)
        if guess is None:
            return {"header_row": None, "term": 0, "volume": None, "sfr": None, "type": "other", "list": True,
                    "guessed": False}
        header_idx, term_col = guess
        guessed = True
    else:
        term_col = next(i for i, h in enumerate(rows[header_idx]) if _is_term_header(h))
    hnorm = [norm_text(h) for h in rows[header_idx]]
    sfr_col = next((i for i, h in enumerate(hnorm) if any(x in h for x in SFR_HINTS)), None)
    vol_cols = [i for i, h in enumerate(hnorm)
                if any(x in h for x in VOLUME_HINTS) and "growth" not in h and "%" not in h and "wachstum" not in h]
    vol_col = min(vol_cols, key=lambda i: _volume_priority(rows[header_idx][i])) if vol_cols else None
    metric_cols = _metric_columns(hnorm)
    is_sqp = "imp_total" in metric_cols or any("search query volume" in h for h in hnorm)
    kind = "sqp" if is_sqp else "tst" if sfr_col is not None else ("poe" if vol_col is not None else "other")
    return {"header_row": header_idx, "term": term_col, "volume": vol_col, "sfr": sfr_col, "type": kind,
            "list": False, "guessed": guessed}


def inspect_file(path: Path, mapping: dict | None = None) -> dict:
    """For the app's file check: columns with sample values and what the importer will use."""
    rows = _read_rows(Path(path))
    det = {**detect(rows), **(mapping or {})}
    hr = det["header_row"]
    header = rows[hr] if hr is not None and hr < len(rows) else []
    body = [r for r in rows[(hr + 1 if hr is not None else 0):] if any(c.strip() for c in r)]
    cols = []
    for i in range(max([len(header)] + [len(r) for r in body[:20]] + [0])):
        cols.append({"index": i, "name": header[i] if i < len(header) else f"Column {i + 1}",
                     "samples": [r[i] for r in body[:4] if i < len(r)]})
    parsed, _ = parse_file(Path(path), mapping=mapping)
    return {"detected": det, "columns": cols, "rows": len(parsed), "sample_terms": [r.term for r in parsed[:8]],
            "header_rows": [r[:8] for r in rows[:max(0, (hr or 0))][:3]]}


def parse_file(path: Path, source_hint: str = "other", mapping: dict | None = None) -> tuple[list[KeywordRow], set[str]]:
    """Return keyword rows and brand names seen in the file (from Top Search Terms brand columns).
    `mapping` (from the app's file check) overrides which row and columns are read."""
    rows = _read_rows(path)
    out: list[KeywordRow] = []
    brands_seen: set[str] = set()
    det = {**detect(rows), **(mapping or {})}
    header_idx = det["header_row"]

    if header_idx is None:
        # Plain list: one keyword per line (first column, or the column chosen in the file check).
        col = det.get("term") or 0
        for row in rows:
            if len(row) > col and row[col].strip():
                term = row[col].strip()
                n = norm_keyword(term)
                if n and not find_asins(term) and re.search(r"[^\W\d_]", n) and _real_term(n):
                    out.append(KeywordRow(term=term, norm=n, source=source_hint if source_hint not in ("tst", "sqp") else "other",
                                          file=path.name))
        return out, brands_seen

    term_col = det["term"]
    header = rows[header_idx]
    hnorm = [norm_text(h) for h in header]
    sfr_col = det["sfr"]
    vol_col = det["volume"]
    brand_cols = [i for i, h in enumerate(hnorm)
                  if _has_word(h, BRAND_HINTS) and not _has_word(h, BRAND_METRIC_WORDS) and "%" not in h]
    asin_cols = [i for i, h in enumerate(hnorm) if _has_word(h, ASIN_HINTS) and "share" not in h and "count" not in h]
    click_share_cols = [i for i, h in enumerate(hnorm) if "click share" in h and ("#" in h or "product" in h)]
    conv_share_cols = [i for i, h in enumerate(hnorm) if "conversion share" in h]
    metric_cols = _metric_columns(hnorm)
    source = det["type"] if det["type"] != "other" else source_hint
    window = ""
    if vol_col is not None:
        m = re.search(r"(\d+)\s*(day|tag|jour|día|giorn|日)", hnorm[vol_col])
        window = f"{m.group(1)}d" if m else ("sqp" if det["type"] == "sqp" else header[vol_col])

    for row in rows[header_idx + 1:]:
        if len(row) <= term_col:
            continue
        term = row[term_col].strip()
        if not term or _is_term_header(term):
            continue
        n = norm_keyword(term)
        if not n or find_asins(term) or len(n.split()) > 12 or not re.search(r"[^\W\d_]", n) or not _real_term(n):
            continue
        # A brand name has at least one letter: a bare number or price ("32", "$24.99") is never one.
        brands = [row[i].strip() for i in brand_cols if i < len(row) and re.search(r"[^\W\d_]", row[i])]
        asins = [row[i].strip() for i in asin_cols if i < len(row) and row[i].strip() and find_asins(row[i])]
        brands_seen.update(b for b in brands if b not in ("-", "N/A"))
        extra: dict = {}
        shares = [_to_pct(row[i]) for i in click_share_cols if i < len(row)]
        shares = [x for x in shares if x is not None]
        if shares:
            extra["top3_click_share"] = round(sum(shares), 2)
        convs = [_to_pct(row[i]) for i in conv_share_cols if i < len(row)]
        convs = [x for x in convs if x is not None]
        if convs:
            extra["top3_conversion_share"] = round(sum(convs), 2)
        for key, i in metric_cols.items():
            if i < len(row):
                val = _to_pct(row[i]) if key.endswith(("_share", "_pct")) else _to_int(row[i])
                if val is not None:
                    extra[key] = val
        out.append(KeywordRow(
            term=term, norm=n, source=source, file=path.name,
            volume=_to_int(row[vol_col]) if vol_col is not None and vol_col < len(row) else None,
            volume_window=window,
            sfr=_to_int(row[sfr_col]) if sfr_col is not None and sfr_col < len(row) else None,
            brands=brands, asins=asins, extra=extra,
        ))
    return out, brands_seen


def raw_files(raw_dir: Path) -> list[Path]:
    raw_dir = Path(raw_dir)
    if not raw_dir.exists():
        return []
    return sorted(p for p in raw_dir.rglob("*")
                  if p.is_file() and p.suffix.lower() in SUPPORTED and not p.name.startswith((".", "~$"))
                  and p.name.upper() != "README.TXT")


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:  # removed while importing: parse_file reports it
        return 0.0


MAPPINGS_FILE = ".mappings.json"
# What a saved column choice may set. Each entry in raw/.mappings.json also holds "sha256": the file's
# fingerprint when the choice was saved.
MAPPING_FIELDS = ("header_row", "term", "volume", "sfr", "type")


def saved_mapping(entry, path: Path) -> dict | None:
    """The column choice saved for a file, only while the file is the one it was made for (its sha256 is the
    same as when the choice was saved). A changed or re-added file, or an entry without sha256, gets None:
    the file is read automatically."""
    if not isinstance(entry, dict) or not isinstance(entry.get("sha256"), str):
        return None
    try:
        if sha256_file(path) != entry["sha256"].strip().lower():
            return None
    except OSError:
        return None
    return {k: entry[k] for k in MAPPING_FIELDS if k in entry}


def import_all(raw_dir: Path) -> tuple[list[MergedKeyword], set[str], list[dict]]:
    import json as _json

    raw_dir = Path(raw_dir)
    mpath = raw_dir / MAPPINGS_FILE
    try:
        mappings = _json.loads(mpath.read_text(encoding="utf-8")) if mpath.exists() else {}
    except (OSError, ValueError):
        mappings = {}
    if not isinstance(mappings, dict):
        mappings = {}
    merged: dict[str, MergedKeyword] = {}
    brands: set[str] = set()
    info_by_file: dict[str, dict] = {}
    files = raw_files(raw_dir)
    names = {p: str(p.relative_to(raw_dir)).replace("\\", "/") for p in files}
    # Oldest file first, so a newer download (for example next week's Search Query Performance) replaces the
    # numbers of an older one. Same time: by name, so the result never depends on the order the disk lists them.
    for path in sorted(files, key=lambda p: (_mtime(p), names[p])):
        name = names[path]
        hint = {"poe": "poe", "top_search_terms": "tst", "sqp": "sqp"}.get(path.parent.name.lower(), "other")
        mapping = saved_mapping(mappings.get(name), path)
        try:
            rows, seen = parse_file(path, hint, mapping)
        except Exception as exc:  # a broken file must not stop the others
            info_by_file[name] = {"file": name, "rows": 0, "error": str(exc)}
            continue
        brands |= seen
        info_by_file[name] = {"file": name, "rows": len(rows), "type": rows[0].source if rows else hint}
        if mapping is None and name in mappings:
            info_by_file[name]["note"] = ("The columns you chose earlier were for a different copy of this file, "
                                          "so the agent read it automatically.")
        # This file's extra numbers per keyword. Inside one file a search term can appear twice once normalised
        # ("stainless steel" and "stainless-steel"); rows are listed by importance, so the first row keeps its
        # numbers and the weekly count is the largest. Then the whole file replaces older files' numbers.
        file_extra: dict[str, dict] = {}
        for r in rows:
            m = merged.get(r.norm)
            if m is None:
                m = merged[r.norm] = MergedKeyword(norm=r.norm, term=r.term)
            m.sources.add(r.source)
            m.files.add(r.file)
            fx = file_extra.setdefault(r.norm, {})
            if r.source == "sqp":
                # Weekly real search counts: kept apart from POE's 90/360-day volumes (different scales).
                if r.volume is not None:
                    fx["sqp_volume"] = max(r.volume, fx.get("sqp_volume", 0))
            elif r.volume is not None and (m.volume is None or r.volume > m.volume):
                m.volume, m.volume_window = r.volume, r.volume_window
            if r.sfr is not None and (m.sfr is None or r.sfr < m.sfr):
                m.sfr = r.sfr
            m.brands.update(r.brands)
            m.asins.update(r.asins)
            for k, v in r.extra.items():
                fx.setdefault(k, v)
        for norm, fx in file_extra.items():
            # A weekly count and its numbers: the newest file's week replaces older weeks (never the largest).
            merged[norm].extra.update(fx)
    files_info = [info_by_file[names[p]] for p in files]  # in name order, as listed
    return sorted(merged.values(), key=lambda k: k.norm), brands, files_info
