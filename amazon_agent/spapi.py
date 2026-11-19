"""Amazon Selling Partner API, read-only (phase 3 foundation).

Only reads: your marketplaces, and Brand Analytics Search Query Performance reports. It never changes a
listing, price or anything else on Amazon. Off until you add your private-developer keys in Settings.

Rules followed (docs/compliance_rules.md, CLAUDE.md):
- every request carries a user agent with Agent/amazon_agent (Amazon Agent Policy);
- throttling (HTTP 429) is respected with waiting, never worked around;
- the data stays on this PC; only keyword text may later reach the AI model (concern C15).

Report format: developer-docs.amazon.com/sp-api/docs/report-type-values-analytics (checked 19 Nov 2026):
GET_BRAND_ANALYTICS_SEARCH_QUERY_PERFORMANCE_REPORT, JSON, dataByAsin -> searchQueryData / impressionData /
clickData / cartAddData / purchaseData; reportPeriod WEEK needs a Sunday start and a Saturday end.
"""

from __future__ import annotations

import gzip
import json
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from . import __version__, keystore
from .fsutil import atomic_write_csv, atomic_write_json

REGION_HOSTS = {"na": "sellingpartnerapi-na.amazon.com", "eu": "sellingpartnerapi-eu.amazon.com",
                "fe": "sellingpartnerapi-fe.amazon.com"}
LWA_HOST = "api.amazon.com"
# Report files are downloaded from Amazon's own storage buckets (tortuga-prod-na / -eu / -fe); only these exact
# hosts are opened in the sandbox. No wildcards on purpose: anyone can create an S3 bucket called
# "tortuga-prod-<anything>" (even with dots in its name), so a pattern would let the worker reach strangers' buckets.
DOC_HOSTS = (
    "tortuga-prod-na.s3-external-1.amazonaws.com", "tortuga-prod-na.s3.amazonaws.com",
    "tortuga-prod-na.s3.us-east-1.amazonaws.com",
    "tortuga-prod-eu.s3-eu-west-1.amazonaws.com", "tortuga-prod-eu.s3.eu-west-1.amazonaws.com",
    "tortuga-prod-fe.s3-us-west-2.amazonaws.com", "tortuga-prod-fe.s3.us-west-2.amazonaws.com",
)
USER_AGENT = f"amazon_agent/{__version__} (Language=Python; Agent/amazon_agent)"
SECRET_NAMES = ("spapi_client_id", "spapi_client_secret", "spapi_refresh_token")
SQP = "GET_BRAND_ANALYTICS_SEARCH_QUERY_PERFORMANCE_REPORT"
SQP_HEADER = ["Search Query", "Search Query Score", "Search Query Volume", "Impressions: Total Count",
              "Impressions: ASIN Count", "Clicks: Total Count", "Clicks: ASIN Count", "Cart Adds: Total Count",
              "Cart Adds: ASIN Count", "Purchases: Total Count", "Purchases: ASIN Count"]


class SpApiError(Exception):
    pass


class SpApiAuthError(SpApiError):
    pass


@dataclass(frozen=True)
class Credentials:
    client_id: str
    client_secret: str
    refresh_token: str
    region: str


def load_credentials(region: str) -> Credentials | None:
    vals = [keystore.get_secret(n) for n in SECRET_NAMES]
    if not all(vals) or region not in REGION_HOSTS:
        return None
    return Credentials(*vals, region=region)


def save_credentials(client_id: str, client_secret: str, refresh_token: str) -> None:
    for name, val in zip(SECRET_NAMES, (client_id, client_secret, refresh_token)):
        if not (val or "").strip():
            raise ValueError("All three Amazon keys are needed.")
        keystore.set_secret(name, val.strip())


def delete_credentials() -> None:
    for name in SECRET_NAMES:
        keystore.delete_secret(name)


def sandbox_hosts(region: str) -> set[str]:
    """Hosts the worker may reach when the Amazon connection is set up (nothing extra otherwise)."""
    return {LWA_HOST, REGION_HOSTS[region], *DOC_HOSTS} if region in REGION_HOSTS else set()


def last_full_week(today: date | None = None) -> tuple[date, date]:
    """The most recent complete Sunday-to-Saturday week."""
    today = today or date.today()
    last_saturday = today - timedelta(days=(today.weekday() + 2) % 7 or 7)
    return last_saturday - timedelta(days=6), last_saturday


class SpApiClient:
    def __init__(self, creds: Credentials, http=None, sleep=time.sleep, max_retries: int = 5):
        import httpx

        self.creds = creds
        self.host = REGION_HOSTS[creds.region]
        self.http = http or httpx.Client(timeout=60)
        self._sleep = sleep
        self._token: tuple[str, float] | None = None
        self.max_retries = max_retries

    # ---------------- auth (Login with Amazon)
    def access_token(self) -> str:
        if self._token and time.time() < self._token[1] - 60:
            return self._token[0]
        r = self.http.post(f"https://{LWA_HOST}/auth/o2/token", data={
            "grant_type": "refresh_token", "refresh_token": self.creds.refresh_token,
            "client_id": self.creds.client_id, "client_secret": self.creds.client_secret,
        }, headers={"user-agent": USER_AGENT})
        if r.status_code != 200:
            raise SpApiAuthError(f"Amazon didn't accept the keys (HTTP {r.status_code}). Check them in Settings.")
        body = r.json()
        self._token = (body["access_token"], time.time() + int(body.get("expires_in", 3600)))
        return self._token[0]

    # ---------------- requests with polite retries
    def request(self, method: str, path: str, params: dict | None = None, body: dict | None = None) -> dict:
        delay = 2.0
        for attempt in range(self.max_retries + 1):
            r = self.http.request(method, f"https://{self.host}{path}", params=params, json=body, headers={
                "x-amz-access-token": self.access_token(), "user-agent": USER_AGENT,
                "content-type": "application/json", "accept": "application/json"})
            if r.status_code in (200, 202):
                return r.json() if r.content else {}
            if r.status_code in (401, 403):
                raise SpApiAuthError(f"Amazon refused access (HTTP {r.status_code}). The app may lack the "
                                     "Brand Analytics role, or the keys are wrong.")
            if r.status_code == 429 or r.status_code >= 500:
                if attempt == self.max_retries:
                    break
                self._sleep(delay)
                delay = min(delay * 2, 60)
                continue
            raise SpApiError(f"Amazon returned HTTP {r.status_code}: {r.text[:300]}")
        raise SpApiError("Amazon is busy (too many requests). The agent will try again on the next run.")

    def marketplaces(self) -> list[dict]:
        data = self.request("GET", "/sellers/v1/marketplaceParticipations")
        out = []
        for item in data.get("payload", []):
            m = item.get("marketplace", {})
            out.append({"id": m.get("id"), "name": m.get("name"), "country": m.get("countryCode"),
                        "domain": m.get("domainName"),
                        "active": (item.get("participation") or {}).get("isParticipating", False)})
        return out

    # ---------------- reports
    def create_report(self, report_type: str, marketplace_id: str, start: date, end: date, options: dict) -> str:
        data = self.request("POST", "/reports/2021-06-30/reports", body={
            "reportType": report_type, "marketplaceIds": [marketplace_id], "reportOptions": options,
            "dataStartTime": start.isoformat(), "dataEndTime": end.isoformat()})
        return data["reportId"]

    def wait_report(self, report_id: str, max_wait_s: float = 1800, poll_s: float = 30) -> str:
        waited = 0.0
        while True:
            rep = self.request("GET", f"/reports/2021-06-30/reports/{report_id}")
            status = rep.get("processingStatus")
            if status == "DONE":
                return rep["reportDocumentId"]
            if status in ("CANCELLED", "FATAL"):
                raise SpApiError(f"Amazon couldn't make the report ({status}). Often this means there is no "
                                 "data for that week yet.")
            if waited >= max_wait_s:
                raise SpApiError("Amazon is still preparing the report. The next run picks it up.")
            self._sleep(poll_s)
            waited += poll_s

    def download_document(self, document_id: str) -> bytes:
        doc = self.request("GET", f"/reports/2021-06-30/documents/{document_id}")
        r = self.http.get(doc["url"], headers={"user-agent": USER_AGENT})
        if r.status_code != 200:
            raise SpApiError(f"Couldn't download the report file (HTTP {r.status_code}).")
        data = r.content
        if (doc.get("compressionAlgorithm") or "").upper() == "GZIP":
            data = gzip.decompress(data)
        return data


def sqp_rows(report: dict) -> list[list]:
    """Turn the SQP JSON into rows the keyword importer already understands."""
    rows = []
    for d in report.get("dataByAsin", []):
        q = d.get("searchQueryData") or {}
        imp, clk = d.get("impressionData") or {}, d.get("clickData") or {}
        cart, pur = d.get("cartAddData") or {}, d.get("purchaseData") or {}
        if not q.get("searchQuery"):
            continue
        rows.append([q.get("searchQuery"), q.get("searchQueryScore"), q.get("searchQueryVolume"),
                     imp.get("totalQueryImpressionCount"), imp.get("asinImpressionCount"),
                     clk.get("totalClickCount"), clk.get("asinClickCount"),
                     cart.get("totalCartAddCount"), cart.get("asinCartAddCount"),
                     pur.get("totalPurchaseCount"), pur.get("asinPurchaseCount")])
    return rows


def fetch_sqp(client: SpApiClient, marketplace_id: str, asin: str, product_dir: Path,
              week: tuple[date, date] | None = None) -> tuple[Path, int]:
    """Download last week's Search Query Performance for one ASIN into the product's raw/sqp folder."""
    start, end = week or last_full_week()
    rid = client.create_report(SQP, marketplace_id, start, end, {"reportPeriod": "WEEK", "asin": asin})
    doc_id = client.wait_report(rid)
    report = json.loads(client.download_document(doc_id).decode("utf-8"))
    raw_dir = Path(product_dir) / "raw" / "sqp"
    atomic_write_json(Path(product_dir) / "reports" / "sqp_api" / f"sqp_{asin}_{start}.json", report)
    rows = sqp_rows(report)
    out = raw_dir / f"sqp_api_{asin}_{start}_{end}.csv"
    atomic_write_csv(out, SQP_HEADER, rows)
    return out, len(rows)
