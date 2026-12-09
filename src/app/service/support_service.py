import asyncio
import json
import logging
import re
import tempfile
import time
from datetime import date, datetime
from enum import Enum
from pathlib import Path

from fastapi import Depends, HTTPException, status

from app.infrastructure.external.public_data_api import CollectError, collect_all
from app.repository.analysis_input_repository import AnalysisInputRepository, get_analysis_input_repository
from app.repository.user_repository import UserRepository, get_user_repository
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
    "양식": ["양식당", "레스토랑"],
    "분식": ["분식"],
    "카페·디저트": ["카페", "커피", "디저트", "베이커리"],
    "주점": ["주점", "술집"],
    "패스트푸드": ["패스트푸드", "버거", "치킨", "피자"],
    "편의점·마트": ["편의점", "마트", "슈퍼"],
    "식료품": ["식료품", "식품", "농산물", "수산물", "정육"],
    "의류·잡화": ["패션", "의류", "잡화", "신발", "가방"],
    "뷰티·건강": ["뷰티", "화장품", "코스메틱", "약국"],
    "생활·취미": ["문구점", "문방구", "서점", "완구", "꽃", "반려"],
    "가전·디지털": ["가전", "전자제품"],
    "가구·인테리어": ["가구점", "인테리어"],
    "자동차·운송": ["자동차", "자전거"],
    "미용": ["미용", "헤어", "네일", "뷰티"],
    "세탁": ["세탁"],
    "교육": ["학원", "교습"],
    "운동·레저": ["헬스장", "스포츠", "레저"],
    "오락": ["오락", "게임", "노래방"],
    "의료": ["병원", "의원"],
    "자동차": ["자동차", "정비"],
    "숙박": ["숙박", "관광", "게스트하우스"],
}

GENERIC_WORDS = {
    "전문점", "서비스", "생활", "취미", "교육", "건강", "운동", "레저", "용품", "수리", "관리",
    "양식", "문구", "디지털", "가구", "의료",
}
INDUSTRY_EXCLUDE_WORDS = ("수출", "해외", "농식품")
MATCH_INDUSTRY = "업종 관련"
MATCH_LOCAL = "우리 동네"

SMALL_BIZ_WORDS = ["소상공인", "자영업", "골목", "상권", "전통시장", "상점가"]


class SearchScope(str, Enum):
    ALL = "all"
    TITLE = "title"
    ORGANIZATION = "organization"


class BusinessStage(str, Enum):
    ALL = "all"
    PREPARING = "preparing"
    OPERATING = "operating"


YOUTH_MAX_AGE = 39
MIDDLE_MIN_AGE = 40
MIDDLE_WORDS = ["중장년", "신중년", "시니어"]
AGE_PATTERN = re.compile(r"(\d{2})\s*세\s*(이상|이하|미만|초과)")

PREPARING_WORDS = ["예비", "일반인", "대학생", "청소년"]
OPERATING_WORDS = [
    "소상공인", "중소기업", "소기업", "중기업", "일반기업", "창업벤처", "1인 창조기업",
    "기창업", "자영업", "재창업", "재기", "년미만",
]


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


def _match_keyword(row: dict, keyword: str, scopes: list[SearchScope]) -> bool:
    if not keyword:
        return True
    if not scopes or SearchScope.ALL in scopes:
        fields = [row["title"], row["organization"], row["summary"], row["category"]]
    else:
        fields = []
        if SearchScope.TITLE in scopes:
            fields.append(row["title"])
        if SearchScope.ORGANIZATION in scopes:
            fields.append(row["organization"])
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


GU_BY_CODE: dict[str, str] = {
    "11110": "종로구", "11140": "중구", "11170": "용산구", "11200": "성동구", "11215": "광진구",
    "11230": "동대문구", "11260": "중랑구", "11290": "성북구", "11305": "강북구", "11320": "도봉구",
    "11350": "노원구", "11380": "은평구", "11410": "서대문구", "11440": "마포구", "11470": "양천구",
    "11500": "강서구", "11530": "구로구", "11545": "금천구", "11560": "영등포구", "11590": "동작구",
    "11620": "관악구", "11650": "서초구", "11680": "강남구", "11710": "송파구", "11740": "강동구",
}


def _in_gu(row: dict, gu: str | None) -> bool:
    if not gu:
        return False
    organization = row["organization"] or ""
    return gu in row["title"] or gu in organization or (gu != "중구" and gu[:-1] in organization)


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


def _match_stage(row: dict, stage: BusinessStage) -> bool:
    if stage == BusinessStage.ALL:
        return True
    text = normalize(" ".join([row["title"], *row["targets"], *row["career"]]))
    preparing = any(normalize(w) in text for w in PREPARING_WORDS)
    operating = any(normalize(w) in text for w in OPERATING_WORDS)
    if not preparing and not operating:
        return True
    return preparing if stage == BusinessStage.PREPARING else operating


def _age_range(row: dict) -> tuple[int, int]:
    text = " ".join([row["title"], *row["targets"]])
    youth = "청년" in text
    middle = any(w in text for w in MIDDLE_WORDS)
    low, high = 0, 200
    if youth and not middle:
        high = YOUTH_MAX_AGE
    if middle and not youth:
        low = MIDDLE_MIN_AGE
    for number, kind in AGE_PATTERN.findall(text):
        n = int(number)
        if kind == "이상":
            low = max(low, n)
        elif kind == "초과":
            low = max(low, n + 1)
        elif kind == "이하":
            high = min(high, n)
        else:
            high = min(high, n - 1)
    return (low, high) if low <= high else (0, 200)


def _match_age(row: dict, age: int | None) -> bool:
    if age is None:
        return True
    low, high = _age_range(row)
    return low <= age <= high


def _to_birth(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) < 8:
        return None
    try:
        return date(int(digits[:4]), int(digits[4:6]), int(digits[6:8]))
    except ValueError:
        return None


def _has_word(text: str, word: str) -> bool:
    return re.search(rf"(?<![가-힣a-z0-9]){re.escape(word)}", text) is not None


def _other_gu_only(row: dict, gu: str | None) -> bool:
    if not gu or gu in row["title"]:
        return False
    return any(other != gu and other in row["title"] for other in SEOUL_GU)


def _score(row: dict, status_words: list[str], specific_words: list[str], large_words: list[str]) -> tuple[int, bool]:
    title = row["title"].lower()
    text = " ".join(filter(None, [row["title"], row["summary"]])).lower()
    conditions = normalize(" ".join(row["targets"] + row["career"]))
    excluded = any(w in title for w in INDUSTRY_EXCLUDE_WORDS)
    hit = not excluded and (
        any(_has_word(text, w) for w in specific_words) or any(_has_word(title, w) for w in large_words)
    )
    text = normalize(text)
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
        match_reasons=row.get("_reasons", []),
    )


class SupportService:
    def __init__(self, input_repo: AnalysisInputRepository, user_repo: UserRepository):
        self.input_repo = input_repo
        self.user_repo = user_repo

    async def _age_of(self, user_id: int | None) -> int | None:
        if user_id is None:
            return None
        user = await self.user_repo.find_user_by_id(user_id)
        birth = _to_birth(user.user_birth) if user else None
        if birth is None:
            return None
        today = date.today()
        return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))

    async def search(
            self, keyword: str, scopes: list[SearchScope], input_id: int | None, user_id: int | None,
            stage: BusinessStage = BusinessStage.ALL,
    ) -> list[SupportProgramDTO]:
        try:
            rows = await load_programs()
        except CollectError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))

        today = date.today()
        word = normalize(keyword)
        age = await self._age_of(user_id)
        rows = [
            r for r in rows
            if (r["end_date"] is None or r["end_date"] >= today)
            and _match_keyword(r, word, scopes)
            and _in_seoul(r)
            and _match_stage(r, stage)
            and _match_age(r, age)
        ]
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
            if len(w.strip()) >= 2 and normalize(w) not in GENERIC_WORDS
        ]
        specific_words += MID_WORDS.get(normalize(mid), [])
        large_words = LARGE_WORDS.get(large or "", [])

        gu = await self._gu_of(analysis)

        scored = []
        for r in rows:
            if _other_gu_only(r, gu):
                continue
            score, hit = _score(r, status_words, specific_words, large_words)
            local = _in_gu(r, gu)
            if hit or local:
                reasons = [label for label, ok in ((MATCH_INDUSTRY, hit), (MATCH_LOCAL, local)) if ok]
                scored.append(({**r, "_reasons": reasons}, score + (3 if local else 0)))
        scored.sort(key=lambda item: (-item[1], _deadline_key(item[0])))
        return [{**r, "_matched": True} for r, _ in scored]

    async def _gu_of(self, analysis) -> str | None:
        if not analysis.input_trdar_cd:
            return None
        dong_code = await self.input_repo.get_dong_code(str(analysis.input_trdar_cd))
        return GU_BY_CODE.get(str(dong_code)[:5]) if dong_code else None


def get_support_service(
        input_repository: AnalysisInputRepository = Depends(get_analysis_input_repository),
        user_repository: UserRepository = Depends(get_user_repository),
    ):
    return SupportService(input_repository, user_repository)
