"""상권 특성 CSV(latest_quarter_input.csv)를 PostgreSQL 테이블 area_industry_stat 에 넣는다.

실행 (src 폴더에서):
    python -m scripts.import_area_industry_stats

- 테이블이 없으면 만든다.
- 같은 기준 분기의 기존 데이터는 지우고 다시 넣는다. 여러 번 실행해도 중복되지 않는다.
- CSV 원본은 바꾸지 않는다 (읽기만 한다).
"""
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, delete, func, insert, select

from app.infrastructure.postgresql import POSTGRESQL_DATABASE_URL
from app.model.area_industry_stat_model import AreaIndustryStat

CSV_PATH = Path(__file__).resolve().parents[1] / "app" / "data" / "analysis_result" / "latest_quarter_input.csv"
BATCH_SIZE = 2000


def load_rows() -> list[dict]:
    df = pd.read_csv(
        CSV_PATH,
        encoding="utf-8-sig",
        dtype={"상권_코드": str, "서비스_업종_코드": str, "기준분기": str},
    )
    required = ["상권_코드", "서비스_업종_코드", "기준분기", "점포_수", "개업_점포_수", "폐업_점포_수",
                "총_유동인구_수", "환산임대료_전체", "영역_면적"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise SystemExit(f"CSV에 필요한 열이 없습니다: {missing}")
    if df[required].isna().any().any():
        raise SystemExit("CSV에 빈칸이 있습니다. 확인 후 다시 실행하세요.")
    if df.duplicated(["상권_코드", "서비스_업종_코드", "기준분기"]).any():
        raise SystemExit("CSV에 같은 (상권, 업종, 분기) 행이 중복되어 있습니다.")

    return [
        {
            "trdar_cd": r["상권_코드"],
            "industry_code": r["서비스_업종_코드"],
            "base_quarter": r["기준분기"],
            "store_count": int(r["점포_수"]),
            "open_store_count": int(r["개업_점포_수"]),
            "close_store_count": int(r["폐업_점포_수"]),
            "floating_population": float(r["총_유동인구_수"]),
            "rent": int(r["환산임대료_전체"]),
            "area_m2": int(r["영역_면적"]),
        }
        for r in df.to_dict("records")
    ]


def main() -> None:
    # 비동기 주소(asyncpg)를 동기 드라이버(psycopg)로 바꿔서 쓴다. 같은 DB다.
    engine = create_engine(POSTGRESQL_DATABASE_URL.replace("postgresql+asyncpg", "postgresql+psycopg"))
    AreaIndustryStat.__table__.create(engine, checkfirst=True)

    rows = load_rows()
    quarters = sorted({r["base_quarter"] for r in rows})

    with engine.begin() as conn:
        conn.execute(delete(AreaIndustryStat).where(AreaIndustryStat.base_quarter.in_(quarters)))
        for i in range(0, len(rows), BATCH_SIZE):
            conn.execute(insert(AreaIndustryStat), rows[i:i + BATCH_SIZE])
        total = conn.execute(select(func.count()).select_from(AreaIndustryStat)).scalar()

    engine.dispose()
    print(f"입력한 행: {len(rows)}, 기준 분기: {quarters}, 테이블 전체 행 수: {total}")


if __name__ == "__main__":
    main()
