"""상권 매출 예측 (07c 모델 + 예측표 DB)

- config.py          : 경로, 모델 버전, 점수 기준 (설정값)
- industry_group.py  : 업종 소분류 코드 -> 업종 묶음 (11개)
- repository.py      : 예측표 DB 접근 (SQLite 읽기 전용, 서버 DB로 바꿀 때 이 파일만 바꾼다)
- model.py           : XGBoost 07c 모델 로드 (응답 계산에는 쓰지 않는다)
- service.py         : 조건 정리, 예측 매출 합계, 주변 상권 평균, 응답 만들기
- scoring.py         : 항목별 점수 뼈대 (기준 확정 전까지 None)
"""
