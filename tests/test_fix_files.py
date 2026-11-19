"""Fixes in the file helpers, the Downloads inbox, git ignore rules and the Amazon report hosts."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from amazon_agent import fsutil, inbox, spapi
from amazon_agent.fsutil import AlreadyRunning, SingleInstanceLock

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- F1: unique temp file per write
def test_threads_writing_one_file_never_mix_or_fail(tmp_path):
    target = tmp_path / "state" / "inbox.json"
    n_threads, n_writes = 12, 25
    payloads = [[{"id": f"t{t}", "row": i, "pad": "x" * (500 + 97 * t)} for i in range(40)] for t in range(n_threads)]
    errors, bad_reads = [], []
    start = threading.Barrier(n_threads + 1)
    done = threading.Event()

    def writer(t):
        try:
            start.wait()
            for _ in range(n_writes):
                fsutil.atomic_write_json(target, payloads[t])
        except Exception as exc:  # noqa: BLE001 - any error is a failure here
            errors.append(repr(exc))

    def reader():
        # Reads the way the agent does (fsutil.read_json). On Windows a plain open() during a swap can be refused
        # for a moment (PermissionError); the agent's reader waits that out, so any error here is a failure.
        start.wait()
        while not done.is_set():
            try:
                data = fsutil.read_json(target, None)
            except Exception as exc:  # noqa: BLE001 - any error is a failure here
                bad_reads.append(repr(exc))
                continue
            if data is None:
                continue
            if data not in payloads:
                bad_reads.append("mixed content")

    threads = [threading.Thread(target=writer, args=(t,)) for t in range(n_threads)]
    rd = threading.Thread(target=reader)
    for th in threads + [rd]:
        th.start()
    for th in threads:
        th.join(60)
    done.set()
    rd.join(60)
    assert errors == []
    assert bad_reads == []
    assert json.loads(target.read_text(encoding="utf-8")) in payloads
    assert [p.name for p in target.parent.iterdir()] == ["inbox.json"]  # no temp files left behind


def test_failed_replace_keeps_old_file_and_removes_temp(tmp_path, monkeypatch):
    target = tmp_path / "a.json"
    fsutil.atomic_write_json(target, {"v": 1})

    def boom(tmp, path, attempts=20):
        raise OSError("disk full")

    monkeypatch.setattr(fsutil, "_replace_with_retry", boom)
    with pytest.raises(OSError, match="disk full"):
        fsutil.atomic_write_json(target, {"v": 2})
    assert json.loads(target.read_text(encoding="utf-8")) == {"v": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["a.json"]


def test_failed_write_removes_temp(tmp_path):
    target = tmp_path / "b.bin"
    with pytest.raises(TypeError):
        fsutil.atomic_write_bytes(target, "not bytes")
    assert list(tmp_path.iterdir()) == []


def test_atomic_copy_and_place_file_leave_no_temp(tmp_path, settings):
    src = tmp_path / "dl" / "tst_download.csv"
    src.parent.mkdir()
    src.write_bytes(b"Search Term,Search Frequency Rank\nsteel bottle,12\n" * 50)
    copy = tmp_path / "copy" / "c.csv"
    fsutil.atomic_copy_file(src, copy)
    assert copy.read_bytes() == src.read_bytes()
    assert [p.name for p in copy.parent.iterdir()] == ["c.csv"]
    target = inbox.place_file(settings, src, "bottle", "tst")
    assert target.read_bytes() == src.read_bytes()
    assert inbox.place_file(settings, src, "bottle", "tst") == target  # same file again: no second copy
    assert [p.name for p in target.parent.iterdir()] == ["tst_download.csv"]


def test_temp_name_is_short_and_fixed_whatever_the_target_name(tmp_path, monkeypatch):
    names = []
    real = fsutil._replace_with_retry

    def spy(tmp, target, attempts=20):
        names.append(tmp.name)
        return real(tmp, target, attempts)

    monkeypatch.setattr(fsutil, "_replace_with_retry", spy)
    fsutil.atomic_write_json(tmp_path / "inbox.json", [])
    fsutil.atomic_write_text(tmp_path / ("x" * 120 + ".csv"), "a\n")
    assert len(names) == 2 and names[0] != names[1]
    assert all(n.startswith(".") and n.endswith(".tmp") and len(n) == 13 for n in names)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows path limits make a long target name fail on its own")
def test_long_target_names_still_write_and_copy(tmp_path, settings):
    try:
        name_max = os.pathconf(str(tmp_path), "PC_NAME_MAX")
    except (AttributeError, OSError, ValueError):
        name_max = 255
    # The longest name the old place_file temp (".<name>.tmp") could still handle; the target itself fits.
    long_name = "k" * (name_max - 5 - 4) + ".csv"
    target = tmp_path / "w" / long_name
    fsutil.atomic_write_text(target, "Search Term\nsteel bottle\n")
    assert target.read_text(encoding="utf-8") == "Search Term\nsteel bottle\n"
    assert [p.name for p in target.parent.iterdir()] == [long_name]
    src = tmp_path / "dl" / long_name
    src.parent.mkdir()
    src.write_bytes(b"Search Term,Search Frequency Rank\nsteel bottle,12\n")
    placed = inbox.place_file(settings, src, "bottle", "tst")
    assert placed.name == long_name and placed.read_bytes() == src.read_bytes()
    assert [p.name for p in placed.parent.iterdir()] == [long_name]


# ---------------------------------------------------------------- F2: resolve() and scan() share the inbox files
def _seed_inbox(settings, tmp_path):
    src = tmp_path / "Downloads" / "tst_download.csv"
    src.parent.mkdir(exist_ok=True)
    src.write_bytes(b"Search Term,Search Frequency Rank\nsteel bottle,12\n")
    sha = fsutil.sha256_file(src)
    item = {"id": sha[:16], "sha": sha, "name": src.name, "path": str(src), "kind": "tst",
            "kind_name": inbox.KIND_NAME["tst"], "rows": 1, "candidates": [], "found_at": "2026-11-18 10:00"}
    seen_path, inbox_path = inbox._paths(settings)
    fsutil.atomic_write_json(seen_path, {sha: {"name": src.name, "status": "inbox"}})
    fsutil.atomic_write_json(inbox_path, [item])
    return item


class _Row:
    def __init__(self, term):
        self.source, self.norm = "tst", term


def _fake_reports(monkeypatch, slug_for=lambda name: None, parse_hook=None):
    """scan() without real reports or products: every file has 3 Top Search Terms rows, and slug_for(name)
    picks the product (None = not sure, so the file waits in the inbox). Returns the real place_file."""
    picked = {}

    def parse(path):
        if parse_hook:
            parse_hook(path)
        picked["slug"] = slug_for(path.name)
        return [_Row("steel bottle"), _Row("water bottle"), _Row("bottle 750")], set()

    monkeypatch.setattr(inbox, "parse_file", parse)
    monkeypatch.setattr(inbox, "match_products",
                        lambda rows, head, settings: [{"slug": "bottle", "score": 0.5, "asin": False, "why": ""},
                                                      {"slug": "other", "score": 0.5, "asin": False, "why": ""}])
    monkeypatch.setattr(inbox, "_confident", lambda cands: picked.get("slug"))
    return inbox.place_file


def test_resolve_does_not_wait_for_a_slow_scan_and_the_file_does_not_come_back(tmp_path, settings, ledger,
                                                                                monkeypatch):
    item = _seed_inbox(settings, tmp_path)
    folder = tmp_path / "Downloads"
    (folder / "new_report.csv").write_bytes(b"Search Term,Search Frequency Rank\nsteel flask,3\n")
    in_parse, go, errors, out = threading.Event(), threading.Event(), [], {}

    def slow_parse(path):
        in_parse.set()
        assert go.wait(10)

    _fake_reports(monkeypatch, parse_hook=slow_parse)

    def run_scan():
        try:
            out["counts"] = inbox.scan(settings, ledger, folder)
        except Exception as exc:  # noqa: BLE001
            errors.append(repr(exc))
            in_parse.set()

    th = threading.Thread(target=run_scan)
    th.start()
    try:
        assert in_parse.wait(10)   # the scan holds its lock and is busy reading a big file
        t0 = time.monotonic()
        assert inbox.resolve(settings, ledger, item["id"], "bottle", wait_s=2) == {"ok": True}
        assert time.monotonic() - t0 < 2   # the seller's click didn't wait for the scan
    finally:
        go.set()
        th.join(10)
    assert errors == [] and out["counts"] == {"added": 0, "inbox": 1}
    seen_path, _ = inbox._paths(settings)
    seen = fsutil.read_json(seen_path, {})
    assert seen[item["sha"]]["status"] == "added"                         # the choice was kept
    assert [i["name"] for i in inbox.read_inbox(settings)] == ["new_report.csv"]   # resolved file didn't come back
    assert (settings.products_dir / "bottle" / "raw" / "top_search_terms" / item["name"]).is_file()


def test_resolve_gives_up_with_a_plain_message_when_the_inbox_stays_busy(tmp_path, settings, ledger):
    item = _seed_inbox(settings, tmp_path)
    with inbox._state_lock(settings):
        with pytest.raises(inbox.InboxBusy, match="try again in a moment"):
            inbox.resolve(settings, ledger, item["id"], None, wait_s=0.3)
    assert issubclass(inbox.InboxBusy, AlreadyRunning)
    assert inbox.read_inbox(settings) == [item]   # nothing changed while busy
    assert inbox.resolve(settings, ledger, item["id"], None, wait_s=0.3) == {"ok": True}
    assert inbox.read_inbox(settings) == []


def test_scan_waits_for_a_choice_being_saved_then_keeps_it(tmp_path, settings, ledger, monkeypatch):
    item = _seed_inbox(settings, tmp_path)
    folder = tmp_path / "Downloads"
    (folder / "new_report.csv").write_bytes(b"Search Term,Search Frequency Rank\nsteel flask,3\n")
    _fake_reports(monkeypatch)
    held, release = threading.Event(), threading.Event()

    def busy_resolve():
        # like resolve(): holds the inbox-files lock while it changes them
        with inbox._state_lock(settings):
            held.set()
            release.wait(10)
            inbox_path = inbox._paths(settings)[1]
            fsutil.atomic_write_json(inbox_path, [i for i in inbox.read_inbox(settings) if i["id"] != item["id"]])

    th = threading.Thread(target=busy_resolve)
    th.start()
    assert held.wait(10)
    threading.Timer(0.4, release.set).start()
    assert inbox.scan(settings, ledger, folder) == {"added": 0, "inbox": 1}
    th.join(10)
    assert [i["name"] for i in inbox.read_inbox(settings)] == ["new_report.csv"]


def test_scan_skips_while_another_scan_runs(tmp_path, settings, ledger, monkeypatch):
    folder = tmp_path / "Downloads"
    folder.mkdir()
    (folder / "new_report.csv").write_bytes(b"Search Term,Search Frequency Rank\nsteel flask,3\n")
    _fake_reports(monkeypatch)
    with SingleInstanceLock(settings.state_dir / "watch.lock"):
        assert inbox.scan(settings, ledger, folder) == {"added": 0, "inbox": 0}
    assert inbox.read_inbox(settings) == []
    assert inbox.scan(settings, ledger, folder) == {"added": 0, "inbox": 1}


def test_one_file_that_cant_be_copied_does_not_stop_the_scan(tmp_path, settings, ledger, monkeypatch):
    folder = tmp_path / "Downloads"
    folder.mkdir()
    for name in ("a_report.csv", "b_report.csv"):
        (folder / name).write_bytes(f"Search Term,Search Frequency Rank\n{name},3\n".encode())
    real_place = _fake_reports(monkeypatch, slug_for=lambda name: "bottle")

    def place(settings_, src, slug, kind):
        if src.name == "a_report.csv":
            raise OSError(36, "File name too long")
        return real_place(settings_, src, slug, kind)

    monkeypatch.setattr(inbox, "place_file", place)
    assert inbox.scan(settings, ledger, folder) == {"added": 1, "inbox": 0}
    seen = fsutil.read_json(inbox._paths(settings)[0], {})
    assert [v["name"] for v in seen.values()] == ["b_report.csv"]   # saved; the failed file is tried again
    raw = settings.products_dir / "bottle" / "raw" / "top_search_terms"
    assert sorted(p.name for p in raw.iterdir()) == ["b_report.csv"]
    monkeypatch.setattr(inbox, "place_file", real_place)
    assert inbox.scan(settings, ledger, folder) == {"added": 1, "inbox": 0}
    assert sorted(p.name for p in raw.iterdir()) == ["a_report.csv", "b_report.csv"]


# ---------------------------------------------------------------- F3: seller reports stay off GitHub
def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=30)


def test_seller_reports_are_ignored_by_git():
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    try:
        inside = _git("rev-parse", "--is-inside-work-tree")
    except OSError:
        pytest.skip("git can't run here")
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        pytest.skip("not a git checkout")
    for path in ("data/products/x/reports/sqp_api/a.json", "data/products/x/reports/business/b.csv"):
        assert _git("check-ignore", "-q", "--no-index", path).returncode == 0, path
    assert _git("check-ignore", "-q", "--no-index", "data/products/x/product_card.yaml").returncode == 1


# ---------------------------------------------------------------- F4: only Amazon's own report buckets
def test_report_hosts_are_exact_names():
    assert all("*" not in h and "?" not in h and "[" not in h for h in spapi.DOC_HOSTS)
    assert set(spapi.DOC_HOSTS) <= spapi.sandbox_hosts("na")
    assert all(h.split(".")[0] in ("tortuga-prod-na", "tortuga-prod-eu", "tortuga-prod-fe") for h in spapi.DOC_HOSTS)


def test_sandbox_allows_amazons_report_buckets_and_refuses_lookalikes(tmp_path):
    # The sandbox installs process-wide audit hooks, so it runs in its own Python process.
    # sys.audit raises the same event a real lookup would, without touching the network.
    script = tmp_path / "s.py"
    script.write_text(r'''
import sys
sys.path.insert(0, sys.argv[1])
from amazon_agent import sandbox, spapi
sandbox.install(data_dir=sys.argv[2], extra_hosts=spapi.sandbox_hosts("eu"))
for host in sys.argv[3:]:
    try:
        sys.audit("socket.getaddrinfo", host, 443, 0, 0, 0)
        print(host, "allowed")
    except sandbox.SandboxBlocked:
        print(host, "blocked")
''', encoding="utf-8")
    allowed = ["tortuga-prod-na.s3-external-1.amazonaws.com", "tortuga-prod-eu.s3-eu-west-1.amazonaws.com",
               "tortuga-prod-fe.s3-us-west-2.amazonaws.com", "sellingpartnerapi-eu.amazon.com", "api.amazon.com"]
    blocked = ["tortuga-prod-attacker.s3.amazonaws.com", "evil.com", "tortuga-prod-na.s3x.s3.amazonaws.com",
               "tortuga-prod-eu.s3-eu-west-1.amazonaws.com.evil.com", "tortuga-prod-eu-x.s3-eu-west-1.amazonaws.com",
               "x.tortuga-prod-na.s3-external-1.amazonaws.com", "evil-bucket.s3.amazonaws.com", "www.amazon.co.uk"]
    proc = subprocess.run([sys.executable, str(script), str(ROOT), str(tmp_path), *allowed, *blocked],
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    res = dict(line.split(" ") for line in proc.stdout.strip().splitlines())
    assert {h: res[h] for h in allowed} == {h: "allowed" for h in allowed}
    assert {h: res[h] for h in blocked} == {h: "blocked" for h in blocked}
