import os
from pathlib import Path

import joblib
import numpy as np
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

# 문단 분류: 상아 RoBERTa exp4 단독 사용 (.env PARAGRAPH_MODEL_DIR = exp4 모델 폴더)
# 아래 TF-IDF 함수는 지금 호출하지 않음 (앙상블로 되돌릴 때 사용)


# ─────────────────────────────────────────
# 상아 RoBERTa 모델
# ─────────────────────────────────────────
_tokenizer = None
_model = None

MAX_LENGTH = 128  # 학습 때와 같은 값


def _load():
    global _tokenizer, _model

    if _model is not None:
        return _tokenizer, _model

    model_dir = os.getenv("PARAGRAPH_MODEL_DIR")
    if not model_dir:
        raise RuntimeError("PARAGRAPH_MODEL_DIR가 없습니다")

    _tokenizer = AutoTokenizer.from_pretrained(model_dir)
    _model = AutoModelForSequenceClassification.from_pretrained(model_dir)
    _model.eval()
    return (_tokenizer, _model)


def _roberta_probs(paragraphs: list[str]) -> tuple[list[str], np.ndarray]:
    tokenizer, model = _load()
    inputs = tokenizer(
                paragraphs,
                truncation=True,
                max_length=MAX_LENGTH,
                padding=True,
                return_tensors="pt"
                )
    with torch.no_grad():
        probs = model(**inputs).logits.softmax(dim=1).numpy()

    labels = [model.config.id2label[i] for i in range(probs.shape[1])]
    return labels, probs


# ─────────────────────────────────────────
# 희수 TF-IDF 모델
# ─────────────────────────────────────────
TFIDF_MODEL_PATH = Path(__file__).resolve().parent.parent / "data" / "report_ai" / "tfidf_logreg.joblib"

_tfidf = None


def _load_tfidf():
    global _tfidf

    if _tfidf is not None:
        return _tfidf

    if not TFIDF_MODEL_PATH.exists():
        raise RuntimeError(f"TF-IDF 모델 파일이 없습니다: {TFIDF_MODEL_PATH}")

    _tfidf = joblib.load(TFIDF_MODEL_PATH)
    return _tfidf


def _tfidf_probs(paragraphs: list[str]) -> tuple[list[str], np.ndarray]:
    pipe = _load_tfidf()
    probs = pipe.predict_proba(paragraphs)
    labels = [str(c) for c in pipe.classes_]   # scikit-learn은 라벨을 알파벳순으로 정렬함
    return labels, probs


# ─────────────────────────────────────────
# 예측: RoBERTa exp4 단독
# ─────────────────────────────────────────
def predict_paragraphs(paragraphs: list[str]) -> list[tuple[str, float]]:
    labels, probs = _roberta_probs(paragraphs)
    best_ids = probs.argmax(axis=1)

    results = []
    for row, i in zip(probs, best_ids):
        results.append((labels[i], round(float(row[i]), 4)))

    return results
