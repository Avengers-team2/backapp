import asyncio
import logging
import os
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

from app.util.support_util import parse_date, parse_period, split_csv, strip_html, to_regions

load_dotenv(Path(__file__).resolve().parents[4] / ".env")

DATA_GO_KR_API_KEY = os.getenv("DATA_GO_KR_API_KEY", "")
SUPPORT_EXTRA_API_KEY = os.getenv("SUPPORT_EXTRA_API_KEY") or DATA_GO_KR_API_KEY

log = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)

KSTARTUP_URL = "https://apis.data.go.kr/B552735/kisedKstartupService01/getAnnouncementInformation01"
MSS_URL = "https://apis.data.go.kr/1421000/mssBizService_v2/getbizList_v2"
BIZINFO_URL = "https://apis.data.go.kr/1421000/bizinfo/pblancBsnsService"
GOV24_URL = "https://api.odcloud.kr/api/gov24/v3/serviceList"
FANFAN_URL = "https://apis.data.go.kr/B555280/sprtBizInfos1/getSprtBizInfos1"
MSS_PAGE_SIZE = 100
MSS_MAX_PAGES = 20

Row = dict[str, Any]


class CollectError(Exception):
    pass


def _row(**fields: Any) -> Row:
    base: Row = {
        "summary": None, "organization": None, "category": None,
        "targets": [], "career": [], "regions": [],
        "start_date": None, "end_date": None, "period_text": None,
        "detail_url": None, "apply_url": None, "nationwide": False,
    }
    base.update(fields)
    base["title"] = base["title"] or "(제목 없음)"
    return base


def _with_scheme(url: str) -> str:
    url = url.strip()
    if url.startswith(("http://", "https://")):
        return url
    if url.startswith("ttps://"):
        return "h" + url
    return "https://" + url


async def fetch_kstartup(client: httpx.AsyncClient) -> list[Row]:
    items: list[dict] = []
    page = 1
    while True:
        res = await client.get(KSTARTUP_URL, params={
            "serviceKey": DATA_GO_KR_API_KEY,
            "page": page, "perPage": 100, "returnType": "json",
            "cond[rcrt_prgs_yn::EQ]": "Y",
        })
        data = _json_or_raise(res, "kstartup")
        batch = data.get("data") or []
        items.extend(batch)
        if not batch or len(items) >= data.get("matchCount", 0):
            break
        page += 1
    return [_normalize_kstartup(i) for i in items]


def _normalize_kstartup(i: dict) -> Row:
    apply_url = i.get("biz_aply_url") or i.get("aply_mthd_onli_rcpt_istc")
    return _row(
        source="kstartup",
        source_id=str(i["pbanc_sn"]),
        title=i.get("biz_pbanc_nm") or i.get("intg_pbanc_biz_nm"),
        summary=strip_html(i.get("pbanc_ctnt")),
        organization=i.get("pbanc_ntrp_nm"),
        category=i.get("supt_biz_clsfc"),
        targets=split_csv(i.get("aply_trgt")),
        career=split_csv(i.get("biz_enyy")),
        regions=to_regions(i.get("supt_regin")),
        nationwide=to_regions(i.get("supt_regin")) == ["전국"],
        start_date=parse_date(i.get("pbanc_rcpt_bgng_dt")),
        end_date=parse_date(i.get("pbanc_rcpt_end_dt")),
        detail_url=i.get("detl_pg_url"),
        apply_url=_with_scheme(apply_url) if apply_url and "." in apply_url else None,
    )


async def fetch_mss(client: httpx.AsyncClient) -> list[Row]:
    today = date.today()
    rows: list[Row] = []
    for page in range(1, MSS_MAX_PAGES + 1):
        res = await client.get(MSS_URL, params={
            "serviceKey": SUPPORT_EXTRA_API_KEY,
            "pageNo": page, "numOfRows": MSS_PAGE_SIZE,
        })
        items = _xml_items_or_raise(res, "mss")
        open_rows = [r for r in (_normalize_mss(i) for i in items) if r["end_date"] and r["end_date"] >= today]
        rows.extend(open_rows)
        if len(items) < MSS_PAGE_SIZE or not open_rows:
            break
    return rows


def _normalize_mss(item: ET.Element) -> Row:
    raw = {child.tag: (child.text or "").strip() for child in item}
    return _row(
        source="mss",
        source_id=raw["itemId"],
        title=raw.get("title"),
        summary=strip_html(raw.get("dataContents")),
        organization="중소벤처기업부",
        nationwide=True,
        start_date=parse_date(raw.get("applicationStartDate")),
        end_date=parse_date(raw.get("applicationEndDate")),
        detail_url=raw.get("viewUrl"),
    )


async def fetch_bizinfo(client: httpx.AsyncClient) -> list[Row]:
    items: list[dict] = []
    page = 1
    while True:
        res = await client.get(BIZINFO_URL, params={
            "serviceKey": DATA_GO_KR_API_KEY,
            "dataType": "json", "pageNo": page, "numOfRows": 500,
        })
        body = _json_or_raise(res, "bizinfo")["response"]["body"]
        batch = (body.get("items") or {}).get("item") or []
        if isinstance(batch, dict):
            batch = [batch]
        items.extend(batch)
        if not batch or len(items) >= int(body.get("totalCount", 0)):
            break
        page += 1
    return [_normalize_bizinfo(i) for i in items]


def _normalize_bizinfo(i: dict) -> Row:
    period = i.get("reqstBeginEndDe")
    start, end = parse_period(period)
    title = i.get("pblancNm")
    return _row(
        source="bizinfo",
        source_id=i["pblancId"],
        title=title,
        summary=strip_html(i.get("bsnsSumryCn")),
        organization=i.get("jrsdInsttNm"),
        category=i.get("pldirSportRealmLclasCodeNm"),
        targets=split_csv(i.get("trgetNm")),
        regions=to_regions(i.get("hashtags"), i.get("jrsdInsttNm"), (title or "")[:10]) or ["전국"],
        start_date=start,
        end_date=end,
        period_text=None if end else period,
        detail_url=i.get("pblancUrl"),
        apply_url=i.get("rceptEngnHmpgUrl"),
    )


async def fetch_gov24(client: httpx.AsyncClient) -> list[Row]:
    items: list[dict] = []
    page = 1
    while True:
        res = await client.get(GOV24_URL, params={
            "serviceKey": SUPPORT_EXTRA_API_KEY,
            "page": page, "perPage": 500, "returnType": "JSON",
            "cond[사용자구분::LIKE]": "소상공인",
        })
        data = _json_or_raise(res, "gov24")
        batch = data.get("data") or []
        items.extend(batch)
        if not batch or len(items) >= data.get("matchCount", data.get("totalCount", 0)):
            break
        page += 1
    return [_normalize_gov24(i) for i in items]


def _normalize_gov24(i: dict) -> Row:
    period = i.get("신청기한")
    start, end = parse_period(period)
    organization = i.get("소관기관명")
    return _row(
        source="gov24",
        source_id=str(i["서비스ID"]),
        title=i.get("서비스명"),
        summary=strip_html(i.get("서비스목적요약") or i.get("지원내용")),
        organization=organization,
        category=i.get("서비스분야"),
        targets=split_csv(i.get("사용자구분")),
        regions=to_regions(organization) or ["전국"],
        nationwide=i.get("소관기관유형") == "중앙행정기관",
        start_date=start,
        end_date=end,
        period_text=None if end else period,
        detail_url=i.get("상세조회URL"),
    )


async def fetch_fanfan(client: httpx.AsyncClient) -> list[Row]:
    this_year = date.today().year
    rows: list[Row] = []
    for year in (this_year, this_year + 1):
        items: list[dict] = []
        page = 1
        while True:
            res = await client.get(FANFAN_URL, params={
                "serviceKey": SUPPORT_EXTRA_API_KEY,
                "pageNo": page, "numOfRows": 100, "sprtBizYr": year,
            })
            data = _json_or_raise(res, "fanfan")
            batch = data.get("item") or []
            if isinstance(batch, dict):
                batch = [batch]
            items.extend(batch)
            if not batch or len(items) >= int(data.get("totalCount", 0)):
                break
            page += 1
        rows.extend(_normalize_fanfan(i) for i in items)
    return rows


def _normalize_fanfan(i: dict) -> Row:
    return _row(
        source="fanfan",
        source_id=str(i["sprtBizCd"]),
        title=i.get("sprtBizNm"),
        summary=strip_html(i.get("sprtBizPurpose")),
        organization=i.get("operInstNm"),
        category=i.get("sprtBizTyNm"),
        targets=split_csv(i.get("sprtBizTrgtNm")),
        regions=to_regions(i.get("sprtBizCtpvNm")) or ["전국"],
        nationwide="전국" in (i.get("sprtBizCtpvNm") or ""),
        start_date=parse_date(i.get("rcritBgngYmd")),
        end_date=parse_date(i.get("rcritEndYmd")),
        detail_url=i.get("sprtBizUrl"),
    )


def _json_or_raise(res: httpx.Response, name: str) -> dict:
    res.encoding = "utf-8"
    if res.status_code != 200:
        raise CollectError(f"[{name}] HTTP {res.status_code}: {res.text[:300]}")
    try:
        data = res.json()
    except ValueError:
        raise CollectError(f"[{name}] JSON 아님: {res.text[:300]}") from None
    header = (data.get("response") or {}).get("header")
    if header and header.get("resultCode") not in ("00", "03"):
        raise CollectError(f"[{name}] API 오류 {header}")
    if "resultCode" in data and data["resultCode"] not in ("00", "03"):
        raise CollectError(f"[{name}] API 오류 {data.get('resultCode')} {data.get('resultMsg')}")
    return data


def _xml_items_or_raise(res: httpx.Response, name: str) -> list[ET.Element]:
    if res.status_code != 200:
        raise CollectError(f"[{name}] HTTP {res.status_code}: {res.text[:300]}")
    try:
        root = ET.fromstring(res.content)
    except ET.ParseError:
        raise CollectError(f"[{name}] XML 파싱 실패: {res.text[:300]}") from None
    if root.findtext("header/resultCode") not in ("00", "03"):
        raise CollectError(f"[{name}] API 오류: {res.text[:300]}")
    return root.findall("body/items/item")


COLLECTORS = {
    "kstartup": fetch_kstartup,
    "mss": fetch_mss,
    "bizinfo": fetch_bizinfo,
    "gov24": fetch_gov24,
    "fanfan": fetch_fanfan,
}


async def collect_all() -> dict[str, list[Row]]:
    if not DATA_GO_KR_API_KEY:
        raise CollectError("DATA_GO_KR_API_KEY 가 backapp/.env 에 없습니다.")

    results: dict[str, list[Row]] = {}
    async with httpx.AsyncClient(timeout=60) as client:
        outcomes = await asyncio.gather(*(fetch(client) for fetch in COLLECTORS.values()), return_exceptions=True)
    for name, outcome in zip(COLLECTORS, outcomes):
        if isinstance(outcome, (CollectError, httpx.HTTPError)):
            log.error("[%s] 수집 실패: %s", name, outcome)
        elif isinstance(outcome, BaseException):
            raise outcome
        else:
            results[name] = outcome
            log.info("[%s] %d건 수집", name, len(outcome))
    return results
