# 우편물 관리 시스템

## 실행 방법

### 1. 패키지 설치
```bash
pip install -r requirements.txt
```

### 2. 서버 실행
```bash
cd mail_system
python -m uvicorn main:app --reload
```

### 3. 브라우저 접속
```
http://localhost:8000
```

---

## 프로젝트 구조

```
mail_system/
├── main.py            ← FastAPI 백엔드 + API
├── requirements.txt   ← 패키지 목록
├── mail.db            ← SQLite DB (서버 첫 실행 시 자동 생성)
└── static/
    └── index.html     ← 프론트엔드 (HTML + CSS + JS)
```

---

## API 명세

| Method | Endpoint | 설명 |
|--------|----------|------|
| GET | `/api/mails` | 전체 우편물 조회 |
| POST | `/api/mails` | 우편물 등록 |
| PATCH | `/api/mails/{id}` | 우편물 정보 수정 |
| DELETE | `/api/mails/{id}` | 배분 완료 (삭제) |

이름 검색은 백엔드 API가 아니라 프런트엔드에서 목록을 그대로 받아 일치하는 행을 하이라이트하는 방식으로 동작한다 (서버에 `?search=` 파라미터가 존재하지 않음). 상세 API 전체 목록·데이터 모델은 `CLAUDE.md` 참고.

---

## 사용 흐름

1. 우편물 수령 후 **[+ 우편물 등록]** 버튼 클릭
2. 정보 입력 후 등록 → 리스트에 🟡 하이라이트로 표시
3. 물리적으로 분류 작업 진행
4. **[✅ 분류 완료]** 버튼 클릭 → 확인 팝업 → 하이라이트 해제
5. 개별 배분 시 각 행의 **[배분 완료]** 버튼 클릭 → 해당 record 삭제
