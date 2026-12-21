<div align="center">
<h2>상권 분석 기반 창업 적합도 웹서비스 📍</h2>
<b>"이곳에서, 시작해도 괜찮을까요?"</b><br><br>
창업을 준비하는 사람이 막연한 감 대신 데이터로 자리를 확인할 수 있도록 돕는 서비스, StartFit입니다!<br>
희망 지역과 업종만 입력하면 서울시 상권 데이터와 AI 예측 모델이 그 자리의 매출 가능성과 위험 요소를 점수로 보여주고,
나에게 맞는 지원사업과 사업계획서 검토까지 한 번에 이어집니다. 🚀
<br><br>
<sub>이 레포는 StartFit의 <b>백엔드(API 서버 · 예측 모델 · 기획서 분석)</b>입니다. 화면은 <a href="https://github.com/Avengers-team2/frontapp">frontapp</a>에서 확인할 수 있어요.</sub>
</div>

<br>

![StartFit 메인](https://raw.githubusercontent.com/Avengers-team2/frontapp/main/docs/images/home%20%C2%B7%20%EB%A9%94%EC%9D%B8%201%201.png)

## 목차
- [개요](#개요)
- [서비스 설명](#서비스-설명)
- [주요 기능](#주요-기능)
- [기술 스택](#기술-스택)
- [API 구성](#api-구성)
- [폴더 구조](#폴더-구조)
- [레포지토리](#레포지토리)
- [팀원 소개](#팀원-소개)
- [실행 방법](#실행-방법)

## 개요
- 프로젝트 이름: StartFit 🏪
- 프로젝트 기간: 2026.09 - 2026.12
- 개발 형태: 웹 서비스 (팀 프로젝트)
- 소속: 코리아AI 아카데미 「랭체인을 활용한 AI 영상객체탐지분석 플랫폼 구축과정」 2조
- 멤버: 팀 어벤져스 (한혜진, 오슬기, 이상아, 김희수)
- 데이터 출처: 소상공인시장진흥공단, 서울시 상권분석서비스, 한국부동산원 (데이터 기준일 2026.10)

## 서비스 설명
창업을 앞둔 사람들은 "이 동네에 이 가게를 열어도 될까?"라는 질문에 대부분 주변 이야기나 감에 의존해 답을 내립니다.
StartFit은 공공 상권 데이터를 바탕으로 그 질문에 숫자로 답해 주기 위해 만들었습니다.

- 조건만 넣으면 끝! ✍️<br>
희망 지역, 업종, 창업 예산, 매장 규모, 운영 시간, 타깃 고객층 6가지만 고르면 분석이 시작됩니다. 입력 진행률이 실시간으로 표시되어 무엇을 더 채워야 하는지 바로 알 수 있습니다.
- 점수로 한눈에 보는 상권 📊<br>
매출 잠재력, 예산 대비 비용, 경쟁 환경, 고객층 적합성, 시간대 적합성, 상권 안정성 6개 항목을 100점 기준으로 평가하고 종합 점수를 보여줍니다. 가장 좋은 항목과 고려해야 할 항목도 함께 짚어줍니다.
- AI가 예측하는 매출 🤖<br>
학습한 AI 예측 모델이 선택한 상권·업종의 다음 3개월 매출을 예측하고, 같은 조건의 실제 매출과 나란히 비교해 보여줍니다.
- 분석에서 끝나지 않는 연결 🔗<br>
분석 결과에 맞는 지원사업을 바로 찾아볼 수 있고, 사업계획서를 올리면 저장해 둔 상권 분석 결과와 대조해 매출·임대료·경쟁 가정이 현실적인지 검토해 줍니다.

## 주요 기능

- 상권 분석

|조건 입력|분석 결과 (지도)|분석 리포트 전체|
|:---:|:---:|:---:|
|<img src="https://raw.githubusercontent.com/Avengers-team2/frontapp/main/docs/images/analysis%20%C2%B7%20%EC%A1%B0%EA%B1%B4%20%EC%9E%85%EB%A0%A5.jpg" width="280">|<img src="https://raw.githubusercontent.com/Avengers-team2/frontapp/main/docs/images/analysis%20%C2%B7%20%EA%B2%B0%EA%B3%BC%20%C2%B7%20%EC%83%81%EA%B6%8C%20%EB%B6%84%EC%84%9D%20%EB%A6%AC%ED%8F%AC%ED%8A%B8%201.png" width="280">|<img src="https://raw.githubusercontent.com/Avengers-team2/frontapp/main/docs/images/analysis%20%C2%B7%20%EA%B2%B0%EA%B3%BC%20%C2%B7%20%EC%83%81%EA%B6%8C%20%EB%B6%84%EC%84%9D%20%EB%A6%AC%ED%8F%AC%ED%8A%B8%20%ED%8C%A8%EB%84%90%20%EC%A0%84%EC%B2%B4%20%EC%8A%A4%ED%81%AC%EB%A1%A4.png" width="280">|
|희망 지역 · 업종(대/중/소분류) · 예산 · 매장 규모 · 운영 시간 · 타깃 고객층 입력, 최대 3개 분석 동시 비교|지도 위에 선택 상권 영역과 동일 업종 점포 표시, 종합 점수와 예측 매출 요약|항목별 점수 레이더 차트, 연령·성별 손님 비중, 매출 추이, 유사 상권, 위험 요인과 개선 방향|

- 지원사업 매칭

|지원사업 목록|
|:---:|
|<img src="https://raw.githubusercontent.com/Avengers-team2/frontapp/main/docs/images/support%20%C2%B7%20%EC%A7%80%EC%9B%90%EC%82%AC%EC%97%85%20%EB%AA%A9%EB%A1%9D%201.png" width="600">|
|키워드·카테고리 검색, 내 분석 결과에 맞는 지원사업 필터, 관심 사업 즐겨찾기|

- 기획서 AI 분석

|기획서 업로드 · 상권 연결|검토 결과|
|:---:|:---:|
|<img src="https://raw.githubusercontent.com/Avengers-team2/frontapp/main/docs/images/report-job%20%C2%B7%20%EC%83%81%EA%B6%8C%20%EB%B6%84%EC%84%9D%20%EC%97%B0%EA%B2%B0%20%EB%A6%AC%EC%8A%A4%ED%8A%B8%ED%98%95%201.png" width="400">|<img src="https://raw.githubusercontent.com/Avengers-team2/frontapp/main/docs/images/report_export%20%C2%B7%20%EA%B2%B0%EA%B3%BC%20%C2%B7%20%EC%83%81%EA%B6%8C%20%EC%97%B0%EA%B2%B0%20%C2%B7%20%EA%B2%80%ED%86%A0%20%EB%B3%B4%EA%B3%A0%EC%84%9C%20%ED%83%AD.png" width="400">|
|PDF · DOCX 사업계획서 업로드 후 저장된 상권 분석 결과와 연결|AI 심사위원 관점의 6개 항목 평가, 보완할 점과 재무 수치 점검, 검토 보고서 PDF 다운로드|

## 기술 스택

|구분|사용 기술|
|---|---|
|Frontend|Next.js 16, React 19, TypeScript, Tailwind CSS, shadcn/ui|
|상태 관리 · 폼|TanStack Query, Zustand, React Hook Form|
|Backend|Python 3.12, FastAPI, SQLAlchemy, Uvicorn|
|Database · Cache|PostgreSQL, Redis|
|Storage|AWS S3|
|인증|JWT, bcrypt, 소셜 로그인|
|AI · Data|PyTorch, XGBoost, scikit-learn, pandas, Shapely|
|LLM · 문서 분석|LangChain, Google Gemini, KLUE RoBERTa(문단 분류), pypdf, python-docx, EasyOCR|
|협업|GitHub, Figma|

## API 구성

|구분|라우터|설명|
|---|---|---|
|인증 · 회원|`auth_api`, `user_api`|회원가입 · 로그인(JWT, 소셜 로그인), 토큰 재발급, 내 정보|
|상권 분석|`analysis_api`|조건 입력 → 항목별 점수 · 종합 점수 · 예상 매출 계산, 분석 결과 저장|
|기획서 AI 분석|`report_api`|사업계획서(PDF · DOCX) 업로드, 상권 분석 결과와 대조 검토, 검토 보고서 생성|
|지원사업|`support_api`, `bookmark_api`, `notification_api`|지원사업 목록 · 검색 · 추천, 즐겨찾기, 마감 · 신규 공고 알림|
|커뮤니티|`post_api`, `post_report_api`|게시판 글 · 댓글, 신고|
|고객지원|`notice_api`, `inquiry_api`|공지사항, 1:1 문의|
|결제 · 구독|`payment_api`, `subscription_api`|결제, 구독 관리|
|파일|`s3_api`|AWS S3 파일 업로드|
|관리자|`admin_*_api`|관리자 인증, 공지 · 문의 · 게시글 · 결제 · 제재 · 로그 관리|

## 폴더 구조

```
backapp
├── src
│   ├── main.py              # FastAPI 앱 실행 · 라우터 등록
│   ├── app
│   │   ├── api              # 라우터 (엔드포인트)
│   │   ├── service          # 비즈니스 로직
│   │   ├── repository       # DB 접근
│   │   ├── model            # SQLAlchemy 모델
│   │   ├── schema           # Pydantic 요청 · 응답 스키마
│   │   ├── infrastructure   # PostgreSQL · Redis · S3 · 외부 API 연결
│   │   ├── security         # 인증 · CORS · 보안 헤더
│   │   ├── llm_prompt       # 기획서 검토용 LLM 프롬프트
│   │   ├── data             # 상권 · 지원사업 데이터
│   │   └── util
│   ├── scripts              # 상권 경계 GeoJSON 생성 등
│   └── tests
├── .env.example             # 환경 변수 예시
└── environment_memo.txt     # conda 환경 설정
```

## 레포지토리

|레포|설명|
|---|---|
|[frontapp](https://github.com/Avengers-team2/frontapp)|웹 프론트엔드 (Next.js)|
|[backapp](https://github.com/Avengers-team2/backapp)|API 서버 · 예측 모델 · 기획서 분석 (FastAPI)|
|[mobileapp](https://github.com/Avengers-team2/mobileapp)|모바일 앱|

## 팀원 소개

|한혜진|오슬기|이상아|김희수|
|:---:|:---:|:---:|:---:|
|팀장|부팀장|팀원|팀원|
|상권 분석 · 매출 예측 모델<br>메인 · 공통 컴포넌트<br>로그인 · 회원가입|지원사업 매칭 서비스<br/>상권 분석 · 매출 예측 모델|AI 모델 학습<br>부가 기능 보완<br/>게시판,마이페이지,관리자 페이지| 기획서 AI 분석 서비스<br/>서비스소개 페이지|

## 실행 방법

```bash
# 1. conda 환경 만들기 (환경 이름: startfit)
conda env create -f environment_memo.txt
conda activate startfit

# 2. 환경 변수 설정 (.env.example 을 복사해서 값 채우기)
cp .env.example .env

# 3. 서버 실행
cd src
uvicorn main:app --reload
```

서버가 켜지면 [http://localhost:8000/docs](http://localhost:8000/docs) 에서 API 문서(Swagger)를 확인할 수 있습니다.<br>
PostgreSQL과 Redis가 먼저 실행되어 있어야 하며, 실제 키 값은 깃에 올리지 않습니다.
