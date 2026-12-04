import html
import re
from datetime import date, datetime

from app.enum.support_enum import CategoryGroupEnum

REGION_ALIASES: dict[str, list[str]] = {
    "서울": ["서울", "서울특별시", "서울시"],
    "부산": ["부산", "부산광역시"],
    "대구": ["대구", "대구광역시"],
    "인천": ["인천", "인천광역시"],
    "광주": ["광주", "광주광역시"],
    "대전": ["대전", "대전광역시"],
    "울산": ["울산", "울산광역시"],
    "세종": ["세종", "세종특별자치시"],
    "경기": ["경기", "경기도"],
    "강원": ["강원", "강원도", "강원특별자치도"],
    "충북": ["충북", "충청북도"],
    "충남": ["충남", "충청남도"],
    "전북": ["전북", "전라북도", "전북특별자치도"],
    "전남": ["전남", "전라남도"],
    "경북": ["경북", "경상북도"],
    "경남": ["경남", "경상남도"],
    "제주": ["제주", "제주도", "제주특별자치도"],
}
_ALIAS_TO_REGION = {alias: region for region, aliases in REGION_ALIASES.items() for alias in aliases}
_ALIAS_TO_REGION["전남광주"] = "전남"
NATIONWIDE = "전국"


_CATEGORY_TO_GROUP: dict[str, CategoryGroupEnum] = {
    "정책자금": CategoryGroupEnum.FUNDING,
    "금융": CategoryGroupEnum.FUNDING,
    "사업화": CategoryGroupEnum.BUSINESS,
    "창업": CategoryGroupEnum.BUSINESS,
    "멘토링컨설팅교육": CategoryGroupEnum.EDUCATION,
    "창업교육": CategoryGroupEnum.EDUCATION,
    "경영": CategoryGroupEnum.EDUCATION,
    "시설공간보육": CategoryGroupEnum.FACILITY,
    "행사네트워크": CategoryGroupEnum.EVENT,
    "글로벌": CategoryGroupEnum.MARKET,
    "판로해외진출": CategoryGroupEnum.MARKET,
    "수출": CategoryGroupEnum.MARKET,
    "내수": CategoryGroupEnum.MARKET,
    "기술": CategoryGroupEnum.TECH_HR,
    "인력": CategoryGroupEnum.TECH_HR,
}

def to_category_group(category: str | None) -> CategoryGroupEnum:
    if not category:
        return CategoryGroupEnum.ETC
    key = re.sub(r"[\sㆍ·,/]+", "", category)
    return _CATEGORY_TO_GROUP.get(key, CategoryGroupEnum.ETC)


def split_csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [v.strip() for v in value.split(",") if v.strip()]


def strip_html(value: str | None) -> str | None:
    if not value:
        return None
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", value)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip() or None


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    digits = re.sub(r"\D", "", value.strip())
    if len(digits) != 8:
        return None
    try:
        return datetime.strptime(digits, "%Y%m%d").date()
    except ValueError:
        return None


def parse_period(value: str | None) -> tuple[date | None, date | None]:
    if not value or "~" not in value:
        return None, None
    start, _, end = value.partition("~")
    return parse_date(start), parse_date(end)


def to_regions(*values: str | None) -> list[str]:
    found: set[str] = set()
    for value in values:
        if not value:
            continue
        if NATIONWIDE in value:
            return [NATIONWIDE]
        for token in re.split(r"[,\s\[\]()·/]+", value):
            region = _ALIAS_TO_REGION.get(token)
            if region:
                found.add(region)
                if token == "전남광주":
                    found.add("광주")
    if len(found) >= 15:
        return [NATIONWIDE]
    order = list(REGION_ALIASES)
    return sorted(found, key=order.index)


def clip(value: str | None, length: int) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value[:length] if value else None
