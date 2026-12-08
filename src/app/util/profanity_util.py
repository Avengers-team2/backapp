import re
from functools import lru_cache
from pathlib import Path

# 게시판 욕설 가리기: 금지어 목록(data/profanity_words.txt)에 있는 단어를 글자 수만큼 * 로 바꾼다
WORDS_PATH = Path(__file__).resolve().parents[1] / "data" / "profanity_words.txt"

# 글자 사이에 끼워 넣은 공백·특수문자 (예: "시 발", "시.발")
_GAP = r"[\s\W_]*"


# 금지어 목록을 한 번만 읽어서, 긴 단어부터 검사하는 정규식 하나로 만든다
@lru_cache
def _load_pattern() -> re.Pattern | None:
    if not WORDS_PATH.exists():
        return None

    words = [line.strip() for line in WORDS_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not words:
        return None

    words.sort(key=len, reverse=True)  # "미친새끼" 가 "새끼" 보다 먼저 걸리게
    parts = [_GAP.join(re.escape(ch) for ch in word) for word in words]
    return re.compile("|".join(parts), re.IGNORECASE)


# 욕설 부분만 글자 수만큼 * 로 바꾼 문자열을 돌려준다 (비어 있으면 그대로)
def mask_profanity(text: str | None) -> str | None:
    if not text:
        return text

    pattern = _load_pattern()
    if pattern is None:
        return text

    return pattern.sub(lambda m: "*" * len(m.group()), text)
