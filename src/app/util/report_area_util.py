import logging
import re
import sys
from dataclasses import dataclass, field

from app.util.trdar_util import load_trdar_list


# uvicorn은 자기 로거만 설정하므로, 앱 로거의 INFO는 기본(root=WARNING)으로는 터미널에 안 보인다.
# 이 로거에만 핸들러를 붙여 uvicorn 터미널(stderr)에 INFO가 나오게 한다. (여러 번 불려도 한 번만 붙음)
def ensure_log_output(logger: logging.Logger) -> logging.Logger:
    if not any(getattr(h, "_report_handler", False) for h in logger.handlers):
        handler = logging.StreamHandler(sys.stderr)
        handler._report_handler = True
        handler.setFormatter(logging.Formatter("%(levelname)s:     [%(name)s] %(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False   # root에도 핸들러가 있을 때 두 번 찍히지 않게
    return logger


log = ensure_log_output(logging.getLogger(__name__))

UNKNOWN = "확인 불가"

# "○○구 ○○동" / "○○구" / "○○동" 패턴
REGION_RE = re.compile(r"(?:([가-힣]{1,5}구)\s*)?([가-힣]+\d*동)|([가-힣]{1,5}구)")


def _squash(text: str) -> str:
    return "".join(text.split())


# 상권 CSV에 있는 구·동 이름 (파일이 없으면 빈 집합 → 정규식 결과를 그대로 사용)
def _known_names() -> tuple[set[str], set[str]]:
    areas = load_trdar_list()
    return {a["gu"] for a in areas if a["gu"]}, {a["dong"] for a in areas if a["dong"]}


# 기획서가 위치를 밝힐 때 쓰는 말. 이 말로 시작하는 줄(또는 "위치:" 처럼 쓴 줄)의 지역을 가장 먼저 믿는다.
REGION_LABELS = ["창업 예정지", "예정지", "소재지", "위치", "주소", "입지", "사업장", "점포 위치"]
# 사람 이름·연락처를 적는 줄. 이 줄에서는 지역을 뽑지 않는다 ("대표자 홍길동" 의 "길동" 같은 이름 오인 방지)
PERSON_LABELS = ["대표자", "대표", "성명", "이름", "신청인", "신청자", "작성자", "담당자", "팀장", "팀원", "연락처", "이메일"]
_LINE_HEAD_RE = re.compile(r"^[\s◾•·▪■□○●◦※\-\*\d.)]*")
_HANGUL_RE = re.compile(r"[가-힣]")


def _line_starts_with(line: str, labels: list[str]) -> bool:
    head = _squash(_LINE_HEAD_RE.sub("", line))
    return any(head.startswith(_squash(label)) for label in labels)


def _line_has_label(line: str, labels: list[str]) -> bool:
    """줄 맨 앞에 라벨이 있거나, "위치:" 처럼 라벨 뒤에 콜론을 쓴 줄."""
    if _line_starts_with(line, labels):
        return True
    return any(re.search(re.escape(label).replace(r"\ ", r"\s*") + r"\s*[:：]", line) for label in labels)


# 줄에서 지역 후보를 앞에서부터 모두 뽑는다: (구, 동, 구와 동이 함께 적혔는지)
#  - 구 이름은 "서울시마포구" 처럼 앞에 글자가 붙어도 CSV의 구 이름으로 잘라 낸다.
#  - 동 이름은 한 낱말 전체가 동 이름일 때만 인정한다 ("홍길동"의 "길동", "이삼성동"의 "삼성동" 제외).
#    숫자는 무시하고 비교한다 (CSV의 "망원1동" ↔ 기획서의 "망원동"). 값은 기획서에 적힌 그대로.
def _region_candidates(line: str, gus: set[str], dongs: set[str]) -> list[tuple[str, str, bool]]:
    found = []
    for m in REGION_RE.finditer(line):
        gu = _resolve_gu(m.group(1) or m.group(3), gus)
        dong_token = m.group(2)
        together = bool(gu and m.group(1) and dong_token)   # "연구 활동"처럼 구가 아닌 낱말 뒤의 동은 제외
        dong = None
        if dong_token:
            if together:
                dong = dong_token   # "마포구 망원동"처럼 구 바로 뒤에 붙은 동은 CSV에 없어도(예: 망원1동) 인정
            elif _is_known_dong(dong_token, dongs) and not _HANGUL_RE.match(line[m.start() - 1:m.start()] or " "):
                dong = dong_token
        if gu or dong:
            found.append((gu or "", dong or "", together))
    return found


def _resolve_gu(token: str | None, known: set[str]) -> str | None:
    if not token:
        return None
    if not known:
        return token
    found = [k for k in known if len(k) >= 2 and token.endswith(k)]
    return max(found, key=len) if found else None


def _is_known_dong(token: str, known: set[str]) -> bool:
    if not known:
        return True
    key = re.sub(r"\d+", "", token)
    return any(len(k) >= 2 and re.sub(r"\d+", "", k) == key for k in known)


# 기획서에서 지역 찾기 → "종로구 누하동" / "마포구" / "망원동" (없으면 None). 우선순위:
#  (a) "창업 예정지·소재지·위치·주소·입지" 라벨이 붙은 줄의 지역
#  (b) "○○구 ○○동" 처럼 구와 동이 함께 나온 표현
#  (c) 그 밖에 가장 먼저 나오는 동 이름·구 이름
# 대표자·성명 같은 줄은 건너뛴다.
def find_plan_region(text: str) -> str | None:
    gus, dongs = _known_names()
    lines = [ln for ln in (text or "").splitlines() if ln.strip() and not _line_starts_with(ln, PERSON_LABELS)]

    def pick(cands):
        gu, dong, _ = cands[0]
        return " ".join(p for p in (gu, dong) if p)

    for line in lines:   # (a)
        if _line_has_label(line, REGION_LABELS):
            cands = _region_candidates(line, gus, dongs)
            if cands:
                return pick(sorted(cands, key=lambda c: not c[2]))   # 같은 줄에 구+동이 있으면 그것 먼저
    all_cands = [c for line in lines for c in _region_candidates(line, gus, dongs)]
    together = [c for c in all_cands if c[2]]
    if together:   # (b)
        return pick(together)
    return pick(all_cands) if all_cands else None   # (c)


# 상권 분석 업종 분류(industry_map_util)에 없을 수 있는 자주 쓰는 업종
COMMON_INDUSTRIES = [
    "커피 전문점", "스터디 카페", "스터디카페", "카페", "베이커리", "제과점", "음식점", "편의점",
    "독서실", "치킨", "분식", "주점", "미용실", "세탁소", "헬스장", "학원",
]

# 업종 분류 묶음: 같은 묶음의 이름은 "같은 분류"로 본다. (상권 분석 쪽 분류표는 코드뿐이라 이름 묶음은 여기서 관리)
# "스터디 카페"처럼 "카페"를 품은 이름이 있어서, 비교할 때는 긴 이름부터 본다.
INDUSTRY_GROUPS: dict[str, list[str]] = {
    "카페": ["카페", "커피 전문점", "커피숍", "커피", "디저트 카페"],
    "스터디 카페": ["스터디 카페", "스터디카페", "독서실"],
    "베이커리": ["베이커리", "제과점", "빵집"],
    "중식": ["중식", "중식음식점", "중국집", "중화요리"],
    "일식": ["일식", "일식음식점", "라멘", "돈카츠", "초밥"],
    "한식": ["한식", "한식음식점"],
    "양식": ["양식", "양식음식점"],
}
_GROUP_MEMBERS = sorted(
    ((_squash(m), key) for key, members in INDUSTRY_GROUPS.items() for m in members),
    key=lambda t: len(t[0]), reverse=True,
)


# 업종 이름 → 분류 키. 묶음에 없으면 상권 분석 업종 코드(있으면) → 이름 그대로.
def industry_class(name: str, code: str | None = None) -> str:
    sq = _squash(name)
    for member, key in _GROUP_MEMBERS:   # 긴 이름 먼저
        if sq == member:
            return f"분류:{key}"
    for member, key in _GROUP_MEMBERS:
        if member in sq:
            return f"분류:{key}"
    if code is None:
        try:
            from app.util.industry_map_util import _MAP   # 읽기 전용 재사용
            code = next((c for k, c in _MAP.items() if k[2] and _squash(k[2]) == sq), None)
        except Exception:
            code = None
    return f"코드:{code}" if code else f"이름:{sq}"


# 기획서가 업종을 밝힐 때 쓰는 말 (이 말이 든 줄을 먼저 본다)
INDUSTRY_LABELS = ["창업 아이템", "사업 분야", "업종", "아이템", "업태"]
HEAD_CHARS = 1000   # 업종 문장을 못 찾았을 때 보는 기획서 앞부분 글자 수


# 업종 후보 이름: 상권 분석 업종 분류(매핑 파일) + 자주 쓰는 업종 + 이번 분석의 업종. 긴 이름이 먼저 비교되도록 정렬.
def _industry_names(extra: str = "") -> list[str]:
    names = set(COMMON_INDUSTRIES) | {m for ms in INDUSTRY_GROUPS.values() for m in ms}
    if extra:
        names.add(extra)
    try:
        from app.util.industry_map_util import _MAP
        names |= {name for key in _MAP for name in key[1:] if name}
    except Exception:
        pass
    return sorted(names, key=lambda n: len(_squash(n)), reverse=True)


# text에서 가장 앞에 나오는 업종 키워드 (같은 자리에서는 긴 키워드 우선: "스터디 카페" > "카페")
def _first_industry(text: str, names: list[str]) -> str | None:
    squashed = _squash(text)
    best: tuple[int, str] | None = None
    for name in names:   # 긴 것부터라서 같은 idx면 먼저 잡은 긴 키워드가 유지된다
        idx = squashed.find(_squash(name))
        if idx >= 0 and (best is None or idx < best[0]):
            best = (idx, name)
    return best[1] if best else None


# 기획서 업종: ① "업종/아이템…"을 밝히는 줄 → ② 파일 이름 + 앞 1,000자. (못 찾으면 "확인 불가")
def find_plan_industry(text: str, analysis_industry: str = "", file_name: str = "") -> str:
    names = _industry_names(analysis_industry)

    for line in text.splitlines():
        if any(label in line for label in INDUSTRY_LABELS):
            found = _first_industry(line, names)
            if found:
                log.info("[기획서 업종] 업종 문장에서 발견: %s (문장: %s)", found, line.strip()[:80])
                return found

    found = _first_industry(f"{file_name}\n{text[:HEAD_CHARS]}", names)
    if found:
        log.info("[기획서 업종] 업종 문장 없음 → 파일 이름·앞 %d자에서 발견: %s", HEAD_CHARS, found)
        return found
    log.info("[기획서 업종] 찾지 못함")
    return UNKNOWN


# 상권 이름에서 기획서와 대조할 이름들: "서촌(경복궁역)" → ["서촌", "경복궁역"], "역삼역 4번" → ["역삼역"]
#  (두 글자 이상 한글 이름만. 번호·"출구" 같은 말은 제외)
_PLACE_STOPWORDS = {"출구", "번출구", "사거리", "입구"}


def place_tokens(place: str) -> list[str]:
    tokens = re.findall(r"[가-힣]{2,}", place or "")
    return [t for t in dict.fromkeys(tokens) if t not in _PLACE_STOPWORDS]


def _dong_key(dong: str) -> str:
    return re.sub(r"\d+가?\d*", "", _squash(dong))   # 망원1동 ↔ 망원동, 성수1가2동 ↔ 성수동은 같은 동으로 본다


@dataclass
class AreaJudgment:
    decision: str                    # "막기" | "안내" | "통과"
    mismatch: dict | None = None     # 막기일 때만 (409 data, snake_case)
    notices: list[str] = field(default_factory=list)   # 진행하면서 알릴 문구
    # 아래는 상권 비교(필수 조건 행)용으로 덧붙인 값
    plan_region: str = ""            # 기획서에서 찾은 지역 (못 찾으면 빈 문자열)
    plan_industry: str = ""          # 기획서에서 찾은 업종 (못 찾으면 빈 문자열)
    region_mismatch: bool = False
    industry_mismatch: bool = False
    region_note: str = ""            # 지역을 '일치'로 본 근거 (행에 표시. 예: 행정동은 달라도 같은 구에서 상권명이 기획서에 있음)


# 기획서와 연결한 상권 분석을 비교한다.
#  - 동이 다르거나 업종 분류가 다르면 "막기" (force=True면 막지 않고 진행)
#  - 세부 상권이 기획서에 없음 / 같은 분류의 다른 업종 이름 / 기획서에서 동·업종을 못 찾음 → 안내 문구를 달고 진행
def judge_area(
    text: str,
    *,
    analysis_gu: str,
    analysis_dong: str,
    analysis_place: str,
    analysis_industry: str,
    analysis_industry_code: str | None = None,
    file_name: str = "",
    force: bool = False,
) -> AreaJudgment:
    analysis_region = " ".join(p for p in (analysis_gu, analysis_dong) if p)
    analysis_class = industry_class(analysis_industry, analysis_industry_code)

    plan_region = find_plan_region(text)
    plan_gu = next((t for t in (plan_region or "").split() if t.endswith("구")), "")
    plan_dong = next((t for t in (plan_region or "").split() if t.endswith("동")), "")
    plan_industry = find_plan_industry(text, analysis_industry, file_name)
    plan_class = industry_class(plan_industry) if plan_industry != UNKNOWN else None

    reasons: list[str] = []
    notices: list[str] = []
    region_mismatch = industry_mismatch = False
    region_note = ""

    # ── 지역 (동) ──
    squashed_text = _squash(text)
    seen_places = [t for t in place_tokens(analysis_place) if _squash(t) in squashed_text]
    same_gu = bool(plan_gu and analysis_gu and plan_gu == analysis_gu)
    if not plan_dong:
        notices.append("기획서에서 지역을 찾지 못해, 연결한 상권 분석 기준으로 검토해요.")
        reasons.append("기획서에서 동을 찾지 못함")
    elif _dong_key(plan_dong) != _dong_key(analysis_dong):
        if same_gu and seen_places:
            # 상권 분석은 행정동, 기획서는 법정동으로 적는 일이 흔하다 (예: 사직동 ↔ 누하동). 같은 구이고 상권·역 이름이 기획서에 있으면 같은 곳으로 본다.
            names = "·".join(f"'{t}'" for t in seen_places[:2])
            region_note = f"같은 {plan_gu}, 기획서에 상권·역 이름 {names}이 있어 같은 상권으로 봄 (기획서 {plan_dong} ↔ 상권 {analysis_dong})"
            reasons.append(f"동 이름은 다르지만 같은 구이고 상권명 {names}이 기획서에 있음")
        else:
            region_mismatch = True
            reasons.append(f"동 불일치(기획서={plan_dong}, 분석={analysis_dong})")
    elif plan_gu and analysis_gu and plan_gu != analysis_gu:
        region_mismatch = True   # 이름이 같은 다른 구의 동
        reasons.append(f"구 불일치(기획서={plan_gu}, 분석={analysis_gu})")
    elif analysis_place and _squash(analysis_place) not in squashed_text:
        notices.append(f"같은 {analysis_dong}이지만, 기획서와 다른 세부 상권({analysis_place}) 기준으로 검토해요.")
        reasons.append(f"같은 동, 세부 상권({analysis_place})이 기획서에 없음")

    # ── 업종 (분류) ──
    if plan_class is None:
        notices.append("기획서에서 업종을 찾지 못해, 연결한 상권 분석 기준으로 검토해요.")
        reasons.append("기획서에서 업종을 찾지 못함")
    elif plan_class != analysis_class:
        industry_mismatch = True
        reasons.append(f"업종 분류 불일치(기획서={plan_industry}[{plan_class}], 분석={analysis_industry}[{analysis_class}])")
    elif _squash(plan_industry) != _squash(analysis_industry):
        notices.append(
            f"기획서의 업종({plan_industry})을 연결한 분석의 업종({analysis_industry})과 같은 분류로 보고 검토해요."
        )
        reasons.append(f"이름은 다르지만 같은 분류({plan_class})")

    mismatch = None
    if region_mismatch or industry_mismatch:
        if force:
            decision = "통과"
            reasons.append("force=true라 불일치 판단을 건너뜀")
        else:
            decision = "막기"
            mismatch = {
                "plan_region": plan_region or UNKNOWN,
                "plan_industry": plan_industry,
                "analysis_region": analysis_region,
                "analysis_industry": analysis_industry,
                "region_mismatch": region_mismatch,
                "industry_mismatch": industry_mismatch,
            }
            notices = []   # 막을 때는 안내 문구가 필요 없다
    else:
        decision = "안내" if notices else "통과"

    log.info(
        "[상권 판단] 기획서 동=%s 업종=%s / 분석 동=%s 업종=%s 분류=%s / 결과=%s force=%s / 이유: %s",
        plan_region or UNKNOWN, plan_industry, analysis_region, analysis_industry, analysis_class,
        decision, force, "; ".join(reasons) or "동·업종 모두 일치",
    )
    return AreaJudgment(
        decision, mismatch, notices,
        plan_region=plan_region or "",
        plan_industry="" if plan_industry == UNKNOWN else plan_industry,
        region_mismatch=region_mismatch,
        industry_mismatch=industry_mismatch,
        region_note=region_note,
    )
