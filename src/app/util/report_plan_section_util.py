import json
import re
from functools import lru_cache
from pathlib import Path

# 기획서 글을 번호 제목("3-2. 방문객 추정", "6장 위험 관리")별 섹션으로 나누고,
# 설정 파일(data/report_ai/basis_section_map.json)에 적힌 항목별 섹션·패턴으로 '있음/없음'을 판정한다.
#  - "없음" 판정 전에 매핑된 섹션의 전문(표 행 포함)을 먼저 읽고, 그다음 기획서 전체를 읽는다.
#  - 판정 결과에는 확인한 섹션 이름을 함께 돌려줘서 "3-2, 2-3 확인 결과 없음"처럼 보여 줄 수 있다.

MAP_PATH = Path(__file__).resolve().parent.parent / "data" / "report_ai" / "basis_section_map.json"
HEADING_RE = re.compile(r"^(\d+(?:-\d+)*)[.)]\s*(\S.{0,38})$|^(\d+)\s*장[.\s]\s*(\S.{0,30})$")


@lru_cache(maxsize=1)
def load_section_map() -> dict:
    try:
        data = json.loads(MAP_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)}


def split_sections(text: str) -> list[dict]:
    """[{num, title, body}] 번호 제목 기준. 제목 줄 다음부터 다음 번호 제목 전까지가 body (표 행 포함)."""
    sections: list[dict] = []
    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        m = HEADING_RE.match(line) if line and not line.endswith(("다.", "다")) else None
        if m:
            num = m.group(1) or m.group(3)
            sections.append({"num": num, "title": (m.group(2) or m.group(4)).strip(), "body": []})
        elif sections and line:
            sections[-1]["body"].append(line)
    return [{**s, "body": "\n".join(s["body"])} for s in sections]


def _mapped_sections(text: str, keywords: list[str]) -> list[dict]:
    pattern = "|".join(keywords) if keywords else None
    if not pattern:
        return []
    return [s for s in split_sections(text) if re.search(pattern, s["title"])]


def _passes(rule: dict, body: str) -> bool:
    all_of, any_of = rule.get("all_of") or [], rule.get("any_of") or []
    if all_of and not all(re.search(p, body) for p in all_of):
        return False
    if any_of and not any(re.search(p, body) for p in any_of):
        return False
    return bool(all_of or any_of)


def mapped_check(name: str, text: str) -> tuple[bool | None, str]:
    """(있음 여부, 확인한 곳). 매핑이 없는 항목은 (None, "")  → 기존 규칙만 쓴다.
    확인한 곳: 매핑된 섹션 번호("3-2, 2-3"), 해당 섹션이 없으면 "기획서 전체"."""
    rule = load_section_map().get(name)
    if not rule:
        return None, ""
    sections = _mapped_sections(text, rule.get("section_keywords") or [])
    for s in sections:
        if _passes(rule, s["body"]):
            return True, ""
    if _passes(rule, text):   # 섹션 제목이 달라도 기획서 어디엔가 있으면 있음
        return True, ""
    nums = list(dict.fromkeys(s["num"] for s in sections))
    nums = [n for n in nums if not any(o.startswith(n + "-") for o in nums)]   # 하위 섹션(3-2)이 있으면 상위(3)는 따로 보여 주지 않는다
    return False, ", ".join(nums) if nums else "기획서 전체"


def find_sections(text: str, title_pattern: str) -> list[dict]:
    """제목이 title_pattern 에 맞는 섹션 목록 (하위 섹션이 있으면 상위는 뺀다). [{num, title, body}]"""
    found = [s for s in split_sections(text) if re.search(title_pattern, s["title"]) and s["body"].strip()]
    nums = [s["num"] for s in found]
    return [s for s in found if not any(o.startswith(s["num"] + "-") for o in nums)]


def sections_text(sections: list[dict]) -> str:
    return "\n".join(s["body"] for s in sections)


def sections_label(sections: list[dict]) -> str | None:
    nums = list(dict.fromkeys(s["num"] for s in sections))
    return ", ".join(nums) if nums else None
