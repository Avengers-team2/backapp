import asyncio
import json
import logging
import tempfile
import time
from datetime import date
from enum import Enum
from pathlib import Path

from fastapi import Depends, HTTPException, status

from app.infrastructure.external.public_data_api import CollectError, collect_all
from app.repository.analysis_input_repository import AnalysisInputRepository, get_analysis_input_repository
from app.schema.support_schema import SupportProgramDTO
from app.util.industry_map_util import label_by_code
from app.util.support_util import normalize, to_category_group

log = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 6 * 60 * 60
CACHE_FILE = Path(tempfile.gettempdir()) / "startfit_support_programs.json"
DATE_FIELDS = ("start_date", "end_date")
SUMMARY_LENGTH = 120

STATUS_WORDS: dict[str, list[str]] = {
    "창업 예정": ["예비"],
    "예비 창업자": ["예비"],
    "운영 중": ["소상공인", "기창업", "운영"],
    "폐업 예정": ["재기", "재창업", "폐업"],
    "가게 이전": ["이전", "확장"],
}


LARGE_WORDS: dict[str, list[str]] = {
    "외식업": ["외식", "음식", "식품", "요식", "푸드", "식당", "먹거리"],
    "도소매업": ["유통", "판로", "커머스", "쇼핑", "도소매"],
    "서비스업": ["서비스업"],
}

MID_WORDS: dict[str, list[str]] = {
    "한식": ["한식", "음식점"],
    "중식": ["중식"],
    "일식": ["일식"],
    "양식": ["양식"],
    "분식": ["분식"],
    "카페·디저트": ["카페", "커피", "디저트", "베이커리"],
    "주점": ["주점", "술집"],
    "패스트푸드": ["패스트푸드", "버거", "치킨", "피자"],
    "편의점·마트": ["편의점", "마트", "슈퍼"],
    "식료품": ["식료품", "식품", "농산물", "수산물", "정육"],
    "의류·잡화": ["패션", "의류", "잡화", "신발", "가방"],
    "뷰티·건강": ["뷰티", "화장품", "코스메틱", "약국"],
    "생활·취미": ["문구", "서점", "완구", "꽃", "반려"],
    "가전·디지털": ["가전", "전자제품"],
    "가구·인테리어": ["가구", "인테리어"],
    "자동차·운송": ["자동차", "자전거"],
    "미용": ["미용", "헤어", "네일", "뷰티"],
    "세탁": ["세탁"],
    "교육": ["학원", "교습"],
    "운동·레저": ["운동", "헬스", "스포츠", "레저"],
    "오락": ["오락", "게임", "노래방"],
    "의료": ["의료", "병원", "의원"],
    "자동차": ["자동차", "정비"],
    "숙박": ["숙박", "관광", "게스트하우스"],
}

SMALL_BIZ_WORDS = ["소상공인", "자영업", "골목", "상권", "전통시장", "상점가"]


class SearchScope(str, Enum):
    ALL = "all"
    TITLE = "title"
    ORGANIZATION = "organization"


_rows: list[dict] = []
_fetched_at = 0.0
_lock = asyncio.Lock()
_refreshing: asyncio.Task | None = None


def _save_cache(rows: list[dict]) -> None:
    data = [{**r, **{f: r[f].isoformat() if r[f] else None for f in DATE_FIELDS}} for r in rows]
    try:
        CACHE_FILE.write_text(json.dumps({"saved_at": time.time(), "rows": data}, ensure_ascii=False), encoding="utf-8")
    except OSError as e:
        log.warning("지원사업 캐시 파일 저장 실패: %s", e)


def _load_cache() -> tuple[list[dict], float]:
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], 0.0
    rows = [{**r, **{f: date.fromisoformat(r[f]) if r[f] else None for f in DATE_FIELDS}} for r in data["rows"]]
    return rows, time.time() - data["saved_at"]


async def _refresh() -> None:
    global _rows, _fetched_at
    results = await collect_all()
    for row in _rows:
        if row["source"] not in results:
            results.setdefault(f"{row['source']}:previous", []).append(row)
    rows: list[dict] = []
    seen: set[str] = set()
    for source_rows in results.values():
        for row in source_rows:
            key = normalize(row["title"])
            if key not in seen:
                seen.add(key)
                rows.append(row)
    if rows:
        _rows = rows
        _fetched_at = time.monotonic()
        _save_cache(rows)
        log.info("지원사업 공고 %d건 로드", len(rows))


async def load_programs() -> list[dict]:
    global _rows, _fetched_at, _refreshing
    if _rows:
        if time.monotonic() - _fetched_at >= CACHE_TTL_SECONDS and (_refreshing is None or _refreshing.done()):
            _refreshing = asyncio.create_task(_refresh())
        return _rows
    async with _lock:
        if not _rows:
            cached, age = _load_cache()
            if cached:
                _rows = cached
                _fetched_at = time.monotonic() - age
                log.info("지원사업 캐시 파일에서 %d건 로드 (%.0f분 전 저장)", len(cached), age / 60)
                if age >= CACHE_TTL_SECONDS:
                    _refreshing = asyncio.create_task(_refresh())
                return _rows
            await _refresh()
        if not _rows:
            raise CollectError("지원사업 공고를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.")
        return _rows


async def preload_programs() -> None:
    try:
        await load_programs()
    except CollectError:
        pass


def _match_keyword(row: dict, keyword: str, scope: SearchScope) -> bool:
    if not keyword:
        return True
    if scope == SearchScope.TITLE:
        fields = [row["title"]]
    elif scope == SearchScope.ORGANIZATION:
        fields = [row["organization"]]
    else:
        fields = [row["title"], row["organization"], row["summary"], row["category"]]
    return any(keyword in normalize(f) for f in fields)


SEOUL_GU = [
    "종로구", "중구", "용산구", "성동구", "광진구", "동대문구", "중랑구", "성북구", "강북구", "도봉구",
    "노원구", "은평구", "서대문구", "마포구", "양천구", "강서구", "구로구", "금천구", "영등포구", "동작구",
    "관악구", "서초구", "강남구", "송파구", "강동구",
]

OTHER_REGIONS = [
    "부산", "대구", "인천", "광주", "대전", "울산", "세종",
    "경기", "강원", "충북", "충남", "충청", "전북", "전남", "전라",
    "경북", "경남", "경상", "제주",
    "수원", "성남", "고양", "용인", "부천", "안산", "안양", "화성", "평택", "시흥",
    "김포", "파주", "의정부", "하남", "과천", "광명", "남양주", "춘천", "원주", "강릉",
    "청주", "천안", "아산", "전주", "군산", "여수", "순천", "목포", "포항", "구미",
    "경주", "안동", "창원", "김해", "진주", "거제",
]


def _in_seoul(row: dict) -> bool:
    title = row["title"]
    organization = row["organization"] or ""
    if any(name in title for name in OTHER_REGIONS):
        return False
    if row.get("nationwide"):
        return True
    if "서울" in row["regions"] or "서울" in title or "서울" in organization:
        return True
    return any(gu in title or (gu != "중구" and gu[:-1] in organization) for gu in SEOUL_GU)


def _score(row: dict, status_words: list[str], specific_words: list[str], large_words: list[str]) -> tuple[int, bool]:
    title = normalize(row["title"])
    text = normalize(" ".join(filter(None, [row["title"], row["summary"]])))
    conditions = normalize(" ".join(row["targets"] + row["career"]))
    hit = any(w in text for w in specific_words) or any(w in title for w in large_words)
    score = 4 if hit else 0
    if any(w in text for w in SMALL_BIZ_WORDS):
        score += 2
    if any(w in conditions or w in text for w in status_words):
        score += 1
    return score, hit


def _industry_names(analysis) -> tuple[str | None, str | None, str | None]:
    if analysis.input_industry_large and analysis.input_industry_mid:
        return analysis.input_industry_large, analysis.input_industry_mid, analysis.input_industry_small
    parts = (label_by_code(analysis.input_industry_small) or "").split(" > ")
    parts += [""] * (3 - len(parts))
    return parts[0] or None, parts[1] or None, parts[2] or None


def _deadline_key(row: dict) -> tuple[bool, date]:
    end = row["end_date"]
    return (end is None, end or date.max)


def _tags(row: dict) -> list[str]:
    tags: list[str] = []
    for value in [*row["targets"], *row["career"], *row["regions"]]:
        if value not in tags and len(value) <= 10:
            tags.append(value)
        if len(tags) == 3:
            break
    return tags


def _to_dto(row: dict) -> SupportProgramDTO:
    return SupportProgramDTO(
        source=row["source"],
        source_id=row["source_id"],
        title=row["title"],
        organization=row["organization"],
        category=row["category"],
        category_group=to_category_group(row["category"]),
        summary=row["summary"][:SUMMARY_LENGTH] if row["summary"] else None,
        start_date=row["start_date"],
        end_date=row["end_date"],
        period_text=row["period_text"],
        tags=_tags(row),
        regions=row["regions"],
        detail_url=row["detail_url"] or row["apply_url"],
        matched=row.get("_matched", False),
    )


class SupportService:
    def __init__(self, input_repo: AnalysisInputRepository):
        self.input_repo = input_repo

    async def search(self, keyword: str, scope: SearchScope, input_id: int | None, user_id: int | None) -> list[SupportProgramDTO]:
        try:
            rows = await load_programs()
        except CollectError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))

        today = date.today()
        word = normalize(keyword)
        rows = [r for r in rows if (r["end_date"] is None or r["end_date"] >= today) and _match_keyword(r, word, scope) and _in_seoul(r)]
        rows.sort(key=_deadline_key)

        if input_id is not None:
            rows = await self._filter_by_analysis(rows, input_id, user_id)

        return [_to_dto(r) for r in rows]

    async def _filter_by_analysis(self, rows: list[dict], input_id: int, user_id: int | None) -> list[dict]:
        if user_id is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "로그인이 필요합니다.")
        analysis = await self.input_repo.get_input(input_id, user_id)
        if analysis is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "분석 조건을 찾을 수 없습니다.")

        status_words = STATUS_WORDS.get(analysis.input_use_purpose or "", [])
        large, mid, small = _industry_names(analysis)
        specific_words = [
            normalize(w)
            for value in (mid, small)
            if value
            for w in value.replace("·", " ").split()
            if len(w.strip()) >= 2
        ]
        specific_words += MID_WORDS.get(normalize(mid), [])
        large_words = LARGE_WORDS.get(large or "", [])

        scored = [(r, *_score(r, status_words, specific_words, large_words)) for r in rows]
        scored.sort(key=lambda item: (-item[1], _deadline_key(item[0])))
        return [{**r, "_matched": True} for r, _, hit in scored if hit]


def get_support_service(
        input_repository: AnalysisInputRepository = Depends(get_analysis_input_repository)
    ):
    return SupportService(input_repository)
