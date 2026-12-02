"""업종 소분류 코드(CSxxxxxx) -> 업종 묶음 (11개).

예측표 DB 는 업종 묶음 단위로 저장되어 있다. 같은 묶음에 속한 소분류는 같은 예측 결과를 받는다.
목록에 없는 소분류 코드는 지원하지 않는 업종이다 (에러로 응답).
"""


def _codes(start: int, end: int) -> tuple[str, ...]:
    """CS100001 ~ CS100010 처럼 연속된 코드 범위를 만든다"""
    return tuple(f"CS{i:06d}" for i in range(start, end + 1))


GROUPS: dict[str, tuple[str, ...]] = {
    "음식": _codes(100001, 100010),
    "교육": ("CS200001", "CS200002", "CS200003", "CS200005"),
    "보건": ("CS200006", "CS200007", "CS200008"),
    "여가오락": ("CS200016", "CS200017", "CS200019", "CS200024", "CS200037"),
    "생활서비스": ("CS200025", "CS200026", "CS200028", "CS200029", "CS200030", "CS200031", "CS200032"),
    "숙박부동산": ("CS200033", "CS200034", "CS200036"),
    "식료품편의점": ("CS300001", "CS300002", "CS300006", "CS300007", "CS300008", "CS300009", "CS300010"),
    "의류잡화": ("CS300011", "CS300014", "CS300015", "CS300016", "CS300017"),
    "전자건강미용": ("CS300003", "CS300004", "CS300032", "CS300018", "CS300019", "CS300022"),
    "생활취미": ("CS300020", "CS300021", "CS300024", "CS300026", "CS300025", "CS300028", "CS300029", "CS300043"),
    "생활주거": ("CS300031", "CS300033", "CS300035", "CS300036", "CS300027"),
}

_CODE_TO_GROUP: dict[str, str] = {code: group for group, codes in GROUPS.items() for code in codes}


def group_of(industry_code: str) -> str | None:
    """소분류 코드 -> 업종 묶음 이름. 목록에 없으면 None"""
    return _CODE_TO_GROUP.get(industry_code)


def all_codes() -> list[str]:
    """지원하는 소분류 코드 전체 (묶음 순서대로)"""
    return list(_CODE_TO_GROUP.keys())
