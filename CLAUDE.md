# 우편물 관리 시스템 (mail_system)

## 목적 · 전제

- 행정실 근로장학생이 물리 우편물을 탐색·분류·배분하는 일을 돕는 도구.
- **로컬 1인 사용 전용.** 인증·권한·다중 사용자·외부 배포는 고려 대상이 아니며, 이를 이유로 한 과설계를 제안하지 말 것.

## 스택 · 실행

- FastAPI 0.111 + Uvicorn, SQLite3(표준 라이브러리), requests(강의실 예약 수집), 프런트는 빌드 도구 없는 순수 HTML/CSS/JS (프레임워크 도입 금지, 요청받지 않는 한).
- `pip install -r requirements.txt` → `python -m uvicorn main:app` → `http://localhost:8000`
  - `--reload`는 이 환경에서 `main.py` 변경을 가끔 놓치므로 쓰지 않는다. `main.py`를 고치면 프로세스를 직접 재시작.
  - `static/*.html`은 매 요청마다 디스크에서 읽고(`FileResponse`), `/static/` 아래 CSS도 미들웨어가 `Cache-Control: no-store`를 붙여 새로고침만으로 반영된다.

## 구조

```
main.py                 FastAPI 백엔드 전체 (라우트·DB 초기화·교수 시드) — 단일 모듈
mail.db                 SQLite, 첫 실행 시 자동 생성
timetable.py            강의실 예약 수집(spacek API, 병렬)·표 HTML 생성. 구 Streamlit 앱(../timetable/run_all.py)에서 이식
test_timetable.py       현재 시각 표시 로직 확인 (python test_timetable.py)
test_disposal.py        폐기 단계 판정 확인 (python test_disposal.py)
static/app.css          웹 페이지 공용 CSS(상단 바·버튼·입력·탭·장부 표·<dialog>). 첫 줄 Hallmark 스탬프, tokens.css·base.css를 @import
static/tokens.css       디자인 토큰(브랜드 색·역할 색·간격·글자 크기·z). 값만, 규칙 없음
static/base.css         Hallmark scaffold 기본 규칙(리셋·포커스 링·.container·reduced-motion) — 손대지 않음
static/index.html       우편물 등록/조회/배분 + 수신인 관리 (탭 UI, 인라인 CSS/JS)
static/professors.html  교수 우편함 위치 검색·수정 (index.html과 코드 공유 없음)
static/timetable.html   강의실 예약 현황 — 날짜 선택 후 /api/timetable 결과 HTML을 그대로 삽입
extension/              Chrome 확장(MV3). mail_system과는 fetch로만 연동
  popup.html/.js          입력 폼 — tokens.css 값과 index.html의 수신인 자동완성 로직을 복사해 사용 (tokens.css 불러올 수 없음)
  content.js              mail.korea.ac.kr 작성 화면(SPA, iframe 에디터)에 제목/본문 채움
```

## 데이터 모델

- `person(id, name, building, unit, org, location_key)`
  - 위치는 `building`+`unit`(건물/호수) **또는** `org`(소속 단체) 중 정확히 하나. CHECK 제약 + API `validate_location`(둘 다 비면 400).
  - `location_key` = `addr:건물|호수` / `org:단체명` (`compute_location_key`). 수신인 식별·upsert·병합은 이름 + 이 키 기준.
  - `location_key='unknown'`("위치 미상")은 구버전 DB 마이그레이션 잔재로만 존재, 새로 생기지 않음. 시작 시 `migrate_old_person_schema()`가 구버전(`unit=='-'` 편법)을 `org`로 1회 변환.
- `mail(id, person_id, mail_type CHECK(일반|등기), size CHECK(S|M|L), sender, received_at, created_at, is_new, notified_at)` — 배분 완료 = 행 DELETE. `notified_at` = 폐기 안내 메일을 보낸 날짜(NULL = 안내 전), 수신인·수령일을 수정하면 비워짐.
- `professor(id, name, box CHECK(6x5|12x5), row, col, UNIQUE(box,row,col))` — 테이블이 비어 있을 때만 `PROFESSORS_SEED`로 1회 시딩, 이후 DB가 진실 소스. `init_db()` 호출은 `PROFESSORS_SEED` 정의 뒤(`main.py` 맨 끝)에 있어야 함.
- FK는 선언만 되어 있고 `PRAGMA foreign_keys` 꺼져 있음 → person 삭제 시 mail을 먼저 지우는 순서를 코드가 보장.

## API

| Method | Path | 설명 |
|---|---|---|
| GET | `/api/mails` | 전체 우편물. 각 행에 `disposal`(null/예약/대기/폐기)·`disposal_by`(수령 기한) 포함. 조회 시 `disposal_state()`가 계산 |
| POST | `/api/mails/notified` | `{ids, notified}` 폐기 안내 기록(오늘 날짜) / `notified:false`면 취소(같은 수신인·같은 안내일 = 같은 메일로 보고 함께 취소) |
| POST | `/api/mails` | 등록 (person 없으면 upsert) |
| PATCH | `/api/mails/{id}` | 수정 (이름/위치/종류/크기/발신자/수령일). 위치 변경 시 person 재연결 |
| DELETE | `/api/mails/{id}` | 배분 완료 (삭제) |
| GET | `/api/persons` | 수신인 목록 + 보유 우편 수 |
| PATCH | `/api/persons/{id}` | 수정. 같은 이름·위치가 있으면 병합 |
| DELETE | `/api/persons/{id}` | 삭제 (소속 mail도 삭제) |
| GET | `/professors`, `/api/professors` | 교수 우편함 페이지 / 데이터 |
| PATCH | `/api/professors/{id}` | 성함·위치 수정 (사물함 범위·자리 중복 검증, 빈 성함 400) |
| DELETE | `/api/professors/{id}` | 삭제 (빈 칸으로) |
| GET | `/timetable`, `/api/timetable?day=YYYY-MM-DD` | 강의실 예약 현황 페이지 / 표 HTML 조각. 날짜별 1시간 메모리 캐시, 수집 실패 502 |

검색 파라미터는 없음 — 검색은 전부 프런트에서 처리.

## 화면 동작 (현재 상태)

### index.html — 우편물 관리
- 탭: 일반우편 / 등기우편 / 수신인. 탭 옆 건수 배지는 평소 전체 건수, **검색 중엔 이름 일치 건수**(0건이면 흐리게) — 다른 탭에 결과가 있는지 탭을 안 바꿔도 보임.
- 수신인 탭: 행 클릭(또는 Enter) → 수신인 수정 창. 삭제 버튼은 그 창 왼쪽 아래에만 있음(행별 수정/삭제 열 없음).
- 검색(상단 입력창, 디바운스): 우편 탭은 일치 행 **하이라이트**, 수신인 탭은 일치 행만 **필터**. 서버 재요청 없이 캐시(`mailData`, `personData`) 재렌더.
- 우편 행: 같은 수신인은 그룹(묶음) 행으로 접힘. 체크박스로 여러 건 선택 → 하단 바 "배부완료"로 일괄 삭제. "수정" 버튼은 행 hover/focus 시만 노출(터치 기기는 항상).
- 폐기 대상(수령 6개월 경과): "폐기" 열에 3단계 배지(이모지만) — ❗ 폐기 예약(안내 전) → 🚧 대기 중(안내 후 7일, 기한 당일 포함) → 🗑️ 폐기(기한 지남). 단계 이름은 툴팁에, 날짜는 툴팁과 수정 창에만. 그룹 요약 행은 하위의 단계를 모두 표시. 수정 창에서 안내 기록 취소 가능. **삭제는 자동화하지 않음** — 사람이 체크 후 배부완료.
- 등록/수정 창: 네이티브 `<dialog>`(`openModal`/`closeModal` = `showModal()`/`close()`, Esc로 닫힘). "건물/호수 ↔ 소속 단체" 토글, 수신인 이름 자동완성(`GET /api/persons`). 등록 창은 열 때마다 빈 폼.
- 레이아웃: 페이지 머리(제목 · 검색 · "+ 우편물 등록") → 탭 → 장부 표. 하단 검정 바에 배부완료·분류완료. 컨테이너 1200px, 세 탭의 표 모두 같은 폭.
- 표 색: 미분류 = 노랑 바탕 + 호박색 왼쪽 띠, 검색 일치 = 옅은 크림슨 + 크림슨 띠, 크기 칸은 칸 전체 블록(S 아이보리 · M 검정 · L 크림슨).

### professors.html — 교수 우편함
- 입력 즉시 검색(디바운스, 부분일치). 일치 칸은 `--color-accent`(#790030) 배경 + 아이보리 글자로 하이라이트. 빈 칸은 `--color-paper-2`. 칸에 `border-radius` 없음(collapse 격자에서 배경만 둥글게 잘리던 문제).
- 칸 hover 시 ✎(빈 칸은 ＋) 클릭 또는 더블클릭 → `prompt()`로 성함 입력 → PATCH. 성함을 비운 채 확인하면 확인 후 DELETE.
- 위치를 옮기는 UI는 없음(의도적으로 제거). 필요하면 DB 직접 수정.
- 페이지 전체가 스크롤 없이 한 화면에 들어오도록 칸 높이·폭이 창 크기에 맞춰 줄어듦(`--cell-h`, `--cell-w`). 그래서 검색 시 자동 스크롤 없음(사용자 요청으로 제거).

### timetable.html — 강의실 예약 현황
- 날짜 바꾸면 즉시 조회. 새 날짜 첫 조회는 spacek API 수집으로 수 초, 이후 1시간은 캐시.
- 오늘이면 10초마다 표만 다시 받아 현재 시각 세로선·"지금 비어 있음"을 갱신(캐시 사용, 외부 호출 없음).
- 표 스타일·토큰은 `timetable.py`의 `visualize()` 안 `<style>`에 있음(값은 tokens.css와 동일). 시간 헤더 고정(`top: var(--topbar-h)`)과 넓은 컨테이너는 페이지 쪽 CSS.
- `../timetable`(Streamlit 원본)은 그대로 둠 — 이쪽 `timetable.py`가 별도 사본.

### extension/ — 우편 도착 안내 메일 + DB 등록
- 웹메일(mail.korea.ac.kr) 글쓰기 화면에서 팝업에 수신인/발신인/종류/크기/위치 입력 → "입력" 시 `content.js`가 제목·본문을 채우고, **채우기 성공 응답(`sendResponse({ok:true})`)을 받은 경우에만** `POST /api/mails`로 등록. 리스너는 `return true`로 포트를 유지해야 함(안 하면 `lastError`가 항상 세팅돼 등록이 막힘).
- 상단 토글 "폐기 안내": `예약` 단계 우편을 수신인별 목록으로 보여주고, 누르면 그 사람의 해당 우편 전부를 메일 한 통에 채운 뒤 `POST /api/mails/notified`로 기록(등록은 하지 않음). 수령가능시간은 `content.js`의 `operatingTime` 하나를 도착 안내와 공용.
- 실패 메시지 구분: 웹메일 탭 아님 / 작성창(글쓰기) 안 열림 / 서버 등록 실패.
- 종류·위치 토글은 라디오를 시각적으로만 숨겨(`opacity:0`) Tab 진입 → ←/→ 전환 가능. 포커스 링 있음.
- 수정 후 `chrome://extensions`에서 새로고침 필요. 실제 웹메일 동작은 사용자만 확인 가능.

## 사용자가 명시적으로 거부한 것 (다시 제안하지 말 것)

- 폐기 대상 별도 탭, 행 전체 색 반전 표시
- 탭에 빨간 `!`로 "다른 탭에 결과 있음" 표시
- 교수 검색 결과의 별도 "이름 수정" 버튼, 교수 자리 "이동 모드" UI
- Claude in Chrome으로 스크린샷 검증 (확장 제거함)

## 작업 규칙

- **문제 보고·개선 요청은 코드를 고치기 전에 원인과 방향을 먼저 대화로 맞춘다.** 작아 보여도 동일.
- **"가능해?" / "할 수 있어?"는 착수 지시가 아니라 검토 요청이다.** 가능 여부와 방법, 더 나은 대안이 있으면 선택지로 제시(추천 표시)하고 멈춘다. 사용자가 "이걸로 진행해줘"라고 고른 뒤에야 코드 수정을 시작한다.
- **git**: 기능 브랜치·merge 커밋 없음. 수정은 master 워킹 트리에 커밋하지 않은 채 두고, 사용자가 확인·승인하면 커밋 하나로 남긴다. 한 번에 한 단위씩.
  - 커밋 제목 `TYPE/짧은-스코프: 설명` (`FEAT`, `FIX`, `REFACTOR`, `DOCS`, `CHORE`), 본문은 한두 줄 또는 짧은 bullet.
  - 이력의 `Merge ... into master` 커밋들은 초기 브랜치 방식 시기의 것.
- **검증 범위**: Claude는 문법 검사(`node --check`로 인라인 스크립트 추출 검사), 서버 응답 확인, API curl까지. UI 확인은 사용자가 브라우저에서 직접 하고 결과를 알려준다.
- 웹 페이지의 색·radius 등은 `tokens.css`(공용 부품은 `app.css`), 확장 팝업과 `timetable.py`는 같은 값을 복사해 씀 — 토큰을 바꾸면 둘 다 같이 맞출 것.
- 디자인은 Hallmark(`.hallmark/log.json`)로 리디자인됨. CSS 검사: `node ~/.claude/skills/hallmark/scripts/sloplint.mjs static/<page>.html static/app.css static/tokens.css static/base.css --scope app` (페이지마다 app.css를 같이 넘겨야 `/static/` 링크를 따라감).
