# 우편물 관리 시스템 (mail_system)

## 목적 및 사용자

- **목적**: physical world에서의 우편 분배 업무(우편 탐색·분류·관리)를 용이하게 하기 위한 도구.
- **사용자**: 로컬(local)에서만 실행되는 1인 유저 전용 프로그램. 인증/권한 분리, 다중 사용자 동시 접속, 외부 배포는 고려 대상이 아니다. 제안 시 이 전제를 넘어서는 인증 체계·역할 분리 같은 과설계를 제안하지 말 것.

## 스택 & 실행

- FastAPI(0.111.0) + Uvicorn, SQLite3(표준 라이브러리), 프런트엔드는 빌드 도구 없는 순수 HTML/CSS/JS.
- 실행: `pip install -r requirements.txt` → `python -m uvicorn main:app --reload` → `http://localhost:8000`.

## 구조

```
mail_system/
├── main.py                  ← FastAPI 백엔드 전체 (라우트, DB 초기화, 교수 데이터) — 단일 모듈
├── requirements.txt
├── mail.db                   ← SQLite, 서버 첫 실행 시 자동 생성
├── static/
│   ├── index.html            ← 우편물 등록/조회/배분 + 수신인 관리 (탭 UI, 인라인 CSS/JS)
│   └── professors.html       ← 교수 우편함 위치 검색 (별도 페이지, index.html과 코드 공유 없음)
└── extension/                ← Chrome 확장(별도 배포물, mail_system과 코드 공유 없이 fetch로만 연동)
    ├── manifest.json         ← MV3, host_permissions: mail.korea.ac.kr(content script) + localhost:8000(popup fetch)
    ├── popup.html / popup.js ← 팝업 폼(수신인/발신인/종류/크기/위치) — index.html과 같은 디자인 토큰, 같은 person-suggest 자동완성 로직을 이식해 사용
    └── content.js            ← mail.korea.ac.kr 작성 화면(SPA, iframe 에디터)에 제목/본문 자동 채움
```

## 데이터 모델

- `person(id, name, building, unit, org, location_key)` — 수신인 식별은 이름 + `location_key`(정규화된 위치 키)로 한다. `building`+`unit`(건물/호수) 또는 `org`(소속 단체) 중 **정확히 하나**를 채워야 한다 — API(`validate_location`)가 둘 다 비어 있으면 400으로 거부한다. `location_key='unknown'`("위치 미상")은 구버전 DB 마이그레이션에서 생긴 기존 행을 위해서만 남아 있고, 새로 만들어지지는 않는다 (프런트는 이런 행을 "위치 미상"으로 표시). CHECK 제약으로 `building`/`unit`은 항상 같이 있거나 같이 없어야 하고, `building`과 `org`를 동시에 채울 수 없다. `compute_location_key()`가 `addr:건물|호수` / `org:단체명` / `unknown` 형태로 키를 만들고, 우편 등록 시 이 키로 upsert한다.
  - 배경: 실제 우편물에는 건물/호수 대신 소속 연구실·단체명만 적힌 경우가 많아, 예전 스키마(`building`,`unit` 모두 NOT NULL)에서는 사용자가 건물칸에 단체명을, 호수칸에 `"-"` 를 넣는 편법을 쓰고 있었다. 서버는 구버전 DB를 발견하면 `migrate_old_person_schema()`가 이 패턴(`unit=='-'`)을 자동으로 `org`로 변환하며 시작 시 1회 마이그레이션한다.
- `mail(id, person_id → person.id, mail_type CHECK(일반|등기), size CHECK(S|M|L), sender, received_at, created_at)` — 배분 완료 시 행을 DELETE (상태 컬럼 없이 완전 삭제).
- `professor(id, name, box CHECK(6x5|12x5), row, col, UNIQUE(box,row,col))` — 교수 우편함 위치. 원래 `main.py`에 하드코딩된 파이썬 리스트(`PROFESSORS_SEED`, 82명)였으나 DB 테이블로 옮김. `seed_professors()`가 이 테이블이 비어 있을 때(최초 실행)만 `PROFESSORS_SEED`로 1회 채우고, 그 뒤로는 DB가 진실 소스 — `PROFESSORS_SEED` 리스트 자체는 다시 갱신되지 않는다. `init_db()`가 이 시딩 로직을 호출해야 해서, `init_db()` 호출문은 `PROFESSORS_SEED` 정의(파일 하단)보다 뒤, `main.py` 맨 끝에 있다(함수 정의는 위쪽에 있어도 무방 — 전역 이름은 호출 시점에 해석되므로 문제되는 건 호출 순서뿐).
- FK는 스키마상 선언돼 있으나 `PRAGMA foreign_keys`가 꺼져 있어 SQLite가 강제하지 않음. person 삭제 시 mail을 먼저 지우는 순서를 애플리케이션 코드가 수동으로 보장.

## API

| Method | Path | 설명 |
|---|---|---|
| GET | `/api/mails` | 전체 우편물 (일반/등기 분리, 정렬). 각 행에 `is_stale`(수령일 `received_at` 기준 6개월 경과 여부, 조회 시점에 계산·DB에는 저장 안 함)을 함께 내려주고, 프런트엔드가 이 값으로 해당 행을 반전 색상으로 표시. ⚠ README에는 `?search=` 파라미터가 명세돼 있으나 실제로는 미구현 — 검색은 프런트엔드에서 하이라이트만 함 |
| POST | `/api/mails` | 우편물 등록 (person 없으면 자동 생성) |
| PATCH | `/api/mails/{id}` | 우편물 정보 수정 (이름/위치/종류/크기/발신자/수령일). 위치가 바뀌면 person도 upsert |
| DELETE | `/api/mails/{id}` | 배분 완료 (행 삭제) |
| GET | `/api/persons` | 수신인 목록 + 보유 우편 수 |
| PATCH | `/api/persons/{id}` | 수신인 정보 수정. 동일 (name,building,unit) 존재 시 두 person 병합 |
| DELETE | `/api/persons/{id}` | 수신인 삭제 (소속 mail도 함께 삭제) |
| GET | `/professors`, `/api/professors` | 교수 우편함 위치 페이지/데이터 (DB `professor` 테이블 기준) |
| PATCH | `/api/professors/{id}` | 교수 성함/우편함 위치 수정. 사물함 종류별 행·열 범위와 자리 중복(다른 교수 존재)을 검증 |
| DELETE | `/api/professors/{id}` | 교수 삭제 (자리를 빈 칸으로 되돌림) |

## 알려진 이슈 / 개선 백로그

우선순위 순:

1. ~~우편물 수정 기능 부재~~ — **완료.** `PATCH /api/mails/{id}` 추가 (이름/위치/종류/크기/발신자/수령일 전체 수정 가능, 위치를 바꾸면 `upsert_person`으로 person도 재연결). 프런트엔드에 우편물 수정 모달(건물·호수 ↔ 소속 단체 토글 포함) 추가. API 레벨로 정상 케이스·검증 오류(400)·존재하지 않는 id(404) 모두 확인함.
2. ~~수신인(person) PK 설계 재검토~~ — **완료.** `building`/`unit`/`org`/`location_key` 구조로 재설계함 (위 데이터 모델 참고). 등록·수정 모달에 "건물/호수" ↔ "소속 단체" 토글 추가, upsert·병합 로직을 `location_key` 기준으로 교체. 기존 데모 DB(30명/46건)로 마이그레이션·CHECK 제약·업서트·병합·cascade delete 전부 검증 완료.
3. ~~수정/배부완료 버튼 UX, 등록 폼 잔존값~~ — **완료.**
   - 일반/등기 탭의 행별 액션을 재구성: "수정" 버튼은 평소엔 숨겨두고 해당 행에 마우스를 올리거나 포커스가 있을 때만 노출(`.mail-edit-btn`, `tr:hover`로 제어, 터치 기기는 `@media (hover:none)`으로 항상 노출). "배부완료"는 행별 버튼을 없애고 각 행에 체크박스(`.mail-check`)를 추가해 여러 건을 선택한 뒤 하단 바의 "📮 선택 배부완료" 버튼 한 번으로 일괄 처리하도록 바꿈 (그룹(묶음) 행 체크 시 하위 우편 전체 선택, 일부만 선택되면 부분선택(indeterminate) 표시).
   - 우편물 등록 모달이 이전 입력값(이름/건물/호수/소속단체 등)을 그대로 물고 있던 문제 수정 — `resetAddForm()`을 등록 성공 직후와 모달을 다시 열 때 모두 호출해 항상 빈 폼으로 시작하도록 함.
4. ~~README `?search=` 명세 불일치, 죽은 `#panel-search` UI~~ — **완료.** `static/index.html`에서 어떤 탭 전환 경로로도 표시되지 않던 `#panel-search` 블록(`tbody-search-일반`/`tbody-search-등기`)과 어디서도 읽히지 않던 `searchMode` 변수를 제거함. README API 표에서 미구현 `?search=` 파라미터 항목을 지우고, 검색이 실제로는 프런트엔드 하이라이트로 동작한다는 점과 PATCH `/api/mails/{id}` 존재를 반영. (`MailDelete` 미사용 Pydantic 모델은 이전 작업에서 제거함)
5. ~~교수님 성함 수정 불가~~ — **완료.** `PROFESSORS`(파이썬 하드코딩 리스트)를 `professor` DB 테이블로 옮기고 `PATCH /api/professors/{id}` 추가 (위 데이터 모델·API 참고). `static/professors.html`에 이름 수정 UI 추가: 칸에 마우스를 올리면 뜨는 ✎ 아이콘 클릭 또는 칸 더블클릭 → `prompt()`로 성함 입력받아 PATCH(별도 모달 없이 최소 구현).
   - (이후 정리) 검색 결과의 "✎ 이름 수정" 버튼은 불필요하다는 피드백으로 제거함 — 그리드 칸에서 직접 수정 가능하므로 중복이었음. 대신 삭제 기능을 추가: `renameProfessor()` 프롬프트에서 성함을 비운 채 확인하면(취소가 아니라 빈 문자열로 확인) 확인 대화상자 후 `DELETE /api/professors/{id}`로 삭제되고 자리가 빈 칸("＋")으로 돌아간다. `PATCH`도 `POST`처럼 빈 성함을 400으로 거부하도록 검증을 맞춤.
   - (참고) 클릭해서 자리를 옮기는 "이동 모드" UI도 한 차례 구현했었으나 불필요하다는 피드백으로 제거함 — 백엔드 `PATCH`는 여전히 사물함 범위·자리 중복을 검증하지만(어떤 PATCH든 안전하도록), 프런트엔드에는 위치를 바꾸는 진입점이 없다. 위치를 바꿔야 하면 DB를 직접 수정하거나 추후 다시 논의.
6. ~~우편 도착 안내 메일 발송 → 우편 등록 파이프라인 자동화~~ — **완료.** 처음엔 "메일 수신을 트리거로 삼아 자동 등록"하는 방향(택배사 도착 안내 메일을 파싱하는 등)으로 적어뒀었으나, 실제 의도는 반대 방향이었다: 우편물이 도착하면 행정실 근로장학생이 수신인에게 "우편 도착 안내" 메일을 **보내는** 시점에, 그 입력 한 번으로 (1) 웹메일 작성 화면의 제목/본문도 채우고 (2) mail_system DB에도 동시에 등록되게 하는 것. `extension/` (Chrome 확장, MV3)으로 구현함 — popup에서 수신인/발신인/종류/크기/위치를 입력해 "입력" 버튼을 누르면 `content.js`가 `mail.korea.ac.kr` 작성 화면(SPA, iframe 에디터)의 제목·본문을 채우는 동시에 `popup.js`가 `POST /api/mails`로 DB 등록도 수행. 순서는 "본문 채우기 → 성공 시에만 DB 등록"이다: `content.js`가 제목/본문을 실제로 채운 뒤 `sendResponse({ok})`로 응답하고(리스너가 `return true`로 포트를 열어 둠), popup은 `ok`가 참일 때만 등록한다 — 예전엔 `chrome.runtime.lastError` 유무로 판정했는데 content.js가 응답을 안 보내면 포트가 닫히며 lastError가 항상 세팅돼 웹메일 탭에서도 등록이 전부 막히는 버그가 있었다. popup 폼은 `static/index.html` 등록 모달과 같은 디자인 토큰(색상/둥근 모서리)을 쓰고, 수신인 이름 입력 시 `GET /api/persons` 기반 자동완성(이름 → 건물/호수 또는 소속단체 자동 채움)도 서버 쪽 로직을 이식해 동일하게 제공.
7. ~~6개월 지난 우편 자동 분류~~ — **완료.** 수령일(`received_at`, 등록 시 사용자가 지정한 날짜) 기준 6개월이 지난 우편을 "폐기 대상"으로 표시. `mail_type` 컬럼이나 CHECK 제약은 건드리지 않고, `GET /api/mails`가 호출될 때마다 그 시점 기준으로 계산해서 각 행에 `is_stale` 필드를 함께 내려주는 방식(스키마 변경·백그라운드 스케줄러 없음 — 서버가 켜져서 이 API가 호출될 때만 최신 기준으로 재계산됨).
   - 판정 기준일은 처음엔 등록일(`created_at`)로 만들었다가, 사용자가 등록 시 직접 지정하는 수령일(`received_at`) 기준으로 정정함.
   - 표시 방식도 두 번 바뀌었다: 처음엔 별도 "폐기우편" 탭으로 배타적으로 분리했다가 → 우편을 찾는 건 물리적으로 분류된 일반/등기 칸이므로 그 탭에서도 계속 보이도록 양쪽에 중복 표시하는 것으로 바꿨다가 → 별도 탭을 없애고 일반/등기 탭 안에서 `is_stale`인 행을 색 반전(`tr.stale`)으로 보여줬다가 → 행 반전은 글자 읽기가 불편하고 신규 하이라이트·검색 매치 등 다른 행 상태와 경쟁한다는 이유로 폐지하고, 최종적으로 수령일과 수정 사이에 "폐기" 열을 추가해 해당 행에만 회색조 `폐기` 배지(`.stale-badge`, 종류 배지와 같은 pill 모양)를 표시하는 방식으로 정착함. 그룹으로 묶인 행은 그룹 안에 폐기 대상이 하나라도 있으면 요약 행에도 배지가 붙고, 펼쳤을 때 실제로 해당하는 개별 우편 행에만 배지가 붙는다.
   - 실제 삭제는 자동화하지 않음 — 화면에 반전 표시만 하고, 체크 후 기존 "배부완료" 버튼(하단 바)을 사람이 눌러야 기존 `DELETE /api/mails/{id}`로 삭제된다.

## 작업 시 주의

- 1인 로컬 사용 전제이므로 인증·다중 사용자 동시성·확장성을 이유로 불필요한 복잡도를 넣지 말 것.
- 프런트엔드는 프레임워크/빌드 스텝이 없는 상태를 유지 (React 등 도입 제안 금지, 요청받지 않는 한).
- `uvicorn --reload`(WatchFiles)가 이 환경에서 `main.py` 저장 이벤트를 가끔 놓쳐 구코드가 계속 떠 있는 채로 남는 문제를 이 세션에서 두 번 겪었다. 그래서 개발 서버는 `--reload` 없이 띄우고, `main.py`를 고칠 때마다 프로세스를 직접 종료 후 재시작해서 확인하는 방식으로 전환함. `static/*.html`은 매 요청마다 디스크에서 새로 읽어 응답하므로(`FileResponse`) reload와 무관하게 항상 최신 내용이 나간다.
- 브라우저 캐시로 인한 "새로고침해도 안 바뀜" 혼란을 막기 위해 `/`, `/professors` 응답에 `Cache-Control: no-store`를 붙여둠.
