from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from typing import Optional, Literal
from contextlib import contextmanager
import sqlite3
import os
import time
import calendar
from datetime import date, datetime, timedelta, timezone
import timetable

app = FastAPI(title="우편물 관리 시스템")

# 실행 위치(CWD)와 무관하게 항상 main.py 옆의 DB/정적 파일을 쓴다
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "mail.db")
STATIC_DIR = os.path.join(BASE_DIR, "static")

# ── DB 초기화 ──────────────────────────────────────────────
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row #sqlite3.Row 객체 (dictionary 접근이 가능)
    return conn

@contextmanager
def db():
    conn = get_db()
    try:
        yield conn
    finally:
        conn.close()

PERSON_SCHEMA = """
    CREATE TABLE IF NOT EXISTS person (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        name         TEXT NOT NULL,
        building     TEXT,
        unit         TEXT,
        org          TEXT,
        location_key TEXT NOT NULL,
        CHECK ((building IS NULL) = (unit IS NULL)),
        CHECK (NOT (building IS NOT NULL AND org IS NOT NULL))
    );
    CREATE UNIQUE INDEX IF NOT EXISTS idx_person_identity ON person(name, location_key);
"""

def _norm_loc(v):
    """빈 문자열/공백/'-' 플레이스홀더를 전부 NULL로 취급."""
    v = (v or "").strip()
    return None if v in ("", "-") else v

def compute_location_key(building, unit, org):
    """사람 식별용 정규화 키. 건물+호수 또는 소속 단체 중 있는 쪽으로 만든다.
    'unknown'은 구버전 마이그레이션 행에서만 나올 수 있다 (API는 validate_location에서 거부)."""
    if building and unit:
        return f"addr:{building}|{unit}"
    if org:
        return f"org:{org}"
    return "unknown"

def migrate_old_person_schema(conn):
    """building/unit이 NOT NULL이던 구버전 person 테이블을 새 스키마로 옮긴다.
    구버전 관행: 호수를 모르면 unit='-'를 넣고 building 칸에 소속 단체명을 적었다."""
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(person)")]
    if not cols or "org" in cols:
        return  # 테이블 없음(신규 설치) 또는 이미 신규 스키마

    conn.execute("ALTER TABLE person RENAME TO person_old")
    conn.executescript(PERSON_SCHEMA)

    old_rows = conn.execute("SELECT id, name, building, unit FROM person_old").fetchall()
    for r in old_rows:
        building = _norm_loc(r["building"])
        unit = _norm_loc(r["unit"])
        org = None
        if building and not unit:
            org, building = building, None   # 건물칸에 소속 단체명이 들어있던 경우
        elif unit and not building:
            unit = None                      # 건물 없이 호수만 있는 경우는 버림 (CHECK 위반 방지)
        key = compute_location_key(building, unit, org)
        conn.execute(
            "INSERT INTO person (id, name, building, unit, org, location_key) VALUES (?, ?, ?, ?, ?, ?)",
            (r["id"], r["name"], building, unit, org, key),
        )
    conn.execute("DROP TABLE person_old")

BOX_DIMENSIONS = {"6x5": (5, 6), "12x5": (5, 12)}  # box -> (rows, cols)

def migrate_mail_schema(conn):
    """구버전 mail 테이블에 is_new 컬럼(하이라이트/분류 여부)이 없으면 추가한다.
    기존 행은 전부 1(하이라이트 상태)로 채워져 '분류 완료' 버튼으로 한 번에 해제할 수 있다."""
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(mail)")]
    if cols and "is_new" not in cols:
        conn.execute("ALTER TABLE mail ADD COLUMN is_new INTEGER NOT NULL DEFAULT 1")
    if cols and "notified_at" not in cols:  # 폐기 안내 메일을 보낸 날짜 (NULL = 안내 전)
        conn.execute("ALTER TABLE mail ADD COLUMN notified_at TEXT")

def seed_professors(conn):
    """professor 테이블이 비어 있으면(최초 실행) 하드코딩된 PROFESSORS_SEED로 채운다.
    이후로는 DB가 진실 소스이며 PROFESSORS_SEED는 다시 쓰이지 않는다."""
    count = conn.execute("SELECT COUNT(*) AS c FROM professor").fetchone()["c"]
    if count == 0:
        conn.executemany(
            "INSERT INTO professor (name, box, row, col) VALUES (?, ?, ?, ?)",
            [(p["name"], p["box"], p["row"], p["col"]) for p in PROFESSORS_SEED],
        )

def init_db():
    with db() as conn:
        migrate_old_person_schema(conn)
        migrate_mail_schema(conn)
        conn.executescript(PERSON_SCHEMA)
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS mail (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                person_id   INTEGER NOT NULL REFERENCES person(id),
                mail_type   TEXT NOT NULL CHECK(mail_type IN ('일반', '등기')),
                size        TEXT NOT NULL CHECK(size IN ('S', 'M', 'L')),
                sender      TEXT,
                received_at TEXT NOT NULL,
                created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                is_new      INTEGER NOT NULL DEFAULT 1,
                notified_at TEXT
            );
            CREATE TABLE IF NOT EXISTS professor (
                id   INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                box  TEXT NOT NULL CHECK(box IN ('6x5', '12x5')),
                row  INTEGER NOT NULL,
                col  INTEGER NOT NULL,
                UNIQUE(box, row, col)
            );
        """)
        seed_professors(conn)
        conn.commit()

# PROFESSORS_SEED(파일 하단에 정의됨)가 정의된 뒤에 호출돼야 하므로 init_db() 호출은 파일 맨 끝에 있다.

# ── Pydantic 모델 ──────────────────────────────────────────
# 허용값이 정해진 필드는 Literal로 — 잘못된 값은 DB CHECK 위반(500)이 아니라 요청 파싱 단계에서 422로 거부된다
class MailBody(BaseModel):
    name: str
    building: Optional[str] = None
    unit: Optional[str] = None
    org: Optional[str] = None       # 소속 단체 (건물/호수를 모를 때)
    mail_type: Literal['일반', '등기']
    size: Literal['S', 'M', 'L']
    sender: Optional[str] = None
    received_at: Optional[str] = None  # YYYY-MM-DD (비면 오늘)


class NotifiedBody(BaseModel):
    ids: list[int]
    notified: bool = True   # False면 안내 기록 취소


class PersonBody(BaseModel):
    name: str
    building: Optional[str] = None
    unit: Optional[str] = None
    org: Optional[str] = None


class ProfessorBody(BaseModel):
    name: str
    box: Literal['6x5', '12x5']
    row: int
    col: int


def validate_name(name):
    name = (name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="수신인 이름을 입력해야 합니다")
    return name

def validate_location(building, unit, org):
    """건물+호수 / 소속 단체 중 하나만 채워졌는지 확인하고 정리된 (building, unit, org)를 돌려준다."""
    building = _norm_loc(building)
    unit = _norm_loc(unit)
    org = _norm_loc(org)
    if building and not unit:
        raise HTTPException(status_code=400, detail="건물을 입력했으면 호수도 입력해야 합니다")
    if unit and not building:
        raise HTTPException(status_code=400, detail="호수를 입력했으면 건물도 입력해야 합니다")
    if building and org:
        raise HTTPException(status_code=400, detail="건물/호수와 소속 단체는 동시에 입력할 수 없습니다")
    if not building and not org:
        raise HTTPException(status_code=400, detail="건물/호수 또는 소속 단체 중 하나는 입력해야 합니다")
    return building, unit, org

# ── 폐기우편 판정 ─────────────────────────────────────────
def six_months_cutoff():
    """오늘로부터 6개월 전 날짜(YYYY-MM-DD). 수령일(received_at)이 이 날짜 이하면 폐기 대상.
    말일 근처(예: 8/31 -> 2/28)는 해당 월의 마지막 날로 보정."""
    today = date.today()
    month = today.month - 6
    year = today.year
    if month <= 0:
        month += 12
        year -= 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(today.day, last_day)).isoformat()

DISPOSAL_GRACE = timedelta(days=7)  # 폐기 안내 후 수령을 기다리는 기간

def disposal_state(received_at, notified_at, today, cutoff):
    """(상태, 수령 기한). 상태: None(폐기 대상 아님) / '예약'(안내 전) / '대기'(안내함) / '폐기'(기한 지남).
    메일에 "기한까지 수령"이라고 적으므로 기한 당일은 아직 '대기'다.
    안내 전이면 오늘 안내한다고 볼 때의 기한 — 확장이 메일 본문에 그대로 쓴다."""
    if received_at > cutoff:
        return None, None
    due = (date.fromisoformat(notified_at) if notified_at else today) + DISPOSAL_GRACE
    state = "예약" if not notified_at else "대기" if today <= due else "폐기"
    return state, due.isoformat()

# ── 조회/정렬 헬퍼 ─────────────────────────────────────────
MAIL_SELECT = """
    SELECT m.id, m.person_id, p.name, p.building, p.unit, p.org,
           m.mail_type, m.size, m.sender, m.received_at, m.created_at, m.is_new, m.notified_at
    FROM mail m JOIN person p ON p.id = m.person_id
"""

SIZE_ORDER = {"S": 0, "M": 1, "L": 2}

def sort_key(row):
    return (
        SIZE_ORDER.get(row["size"], 9),
        row["name"],
        row["building"] or row["org"] or "",
        row["unit"] or "",
    )

# ── API 엔드포인트 ─────────────────────────────────────────

@app.get("/api/mails")
def list_mails():
    """전체 우편물 조회 (일반/등기 분리, 정렬 적용).
    수령일(received_at, 사용자가 등록 시 지정한 날짜) 기준으로 6개월이 지난 우편은
    각 행에 폐기 단계(disposal)와 수령 기한(disposal_by)을 함께 내려준다 — 별도 탭으로
    빼지 않고, 우편을 실제로 찾는 물리적 위치인 원래 종류(일반/등기) 탭 안에서 표시하기 위함.
    실제 삭제는 하지 않고 조회 시점에 계산만 하므로, 별도 스케줄러 없이 서버가 켜져서
    이 API가 호출될 때마다 최신 기준으로 다시 계산된다."""
    with db() as conn:
        rows = conn.execute(MAIL_SELECT).fetchall()

    data = [dict(r) for r in rows]
    cutoff = six_months_cutoff()
    for r in data:
        r["disposal"], r["disposal_by"] = disposal_state(r["received_at"], r["notified_at"], date.today(), cutoff)

    return {
        "일반": sorted([r for r in data if r["mail_type"] == "일반"], key=sort_key),
        "등기": sorted([r for r in data if r["mail_type"] == "등기"], key=sort_key),
    }


def upsert_person(conn, name, building, unit, org):
    """(name, location_key) 기준으로 person을 찾거나 만들고 id를 돌려준다."""
    key = compute_location_key(building, unit, org)
    conn.execute("""
        INSERT OR IGNORE INTO person (name, building, unit, org, location_key)
        VALUES (?, ?, ?, ?, ?)
    """, (name, building, unit, org, key))
    person = conn.execute("""
        SELECT id FROM person WHERE name=? AND location_key=?
    """, (name, key)).fetchone()
    return person["id"]


def fetch_mail_row(conn, mail_id):
    return conn.execute(MAIL_SELECT + " WHERE m.id = ?", (mail_id,)).fetchone()


def mail_fields(body: MailBody):
    """등록/수정 공통: 이름·위치 검증 후 (name, building, unit, org, received_at)."""
    name = validate_name(body.name)
    building, unit, org = validate_location(body.building, body.unit, body.org)
    received = body.received_at or date.today().isoformat()
    return name, building, unit, org, received


@app.post("/api/mails")
def create_mail(body: MailBody):
    """우편물 등록. person이 없으면 자동 생성."""
    name, building, unit, org, received = mail_fields(body)

    with db() as conn:
        person_id = upsert_person(conn, name, building, unit, org)
        cursor = conn.execute("""
            INSERT INTO mail (person_id, mail_type, size, sender, received_at)
            VALUES (?, ?, ?, ?, ?)
        """, (person_id, body.mail_type, body.size, body.sender, received))
        conn.commit()  # person 생성과 mail 등록을 한 트랜잭션으로
        return dict(fetch_mail_row(conn, cursor.lastrowid))


@app.patch("/api/mails/{mail_id}")
def update_mail(mail_id: int, body: MailBody):
    """잘못 입력된 우편물 정보 수정. 수신인 정보가 바뀌면 person도 upsert.
    수신인·수령일이 바뀌면 이전 폐기 안내는 무효라 기록(notified_at)을 비운다."""
    name, building, unit, org, received = mail_fields(body)

    with db() as conn:
        if not conn.execute("SELECT id FROM mail WHERE id=?", (mail_id,)).fetchone():
            raise HTTPException(status_code=404, detail="해당 우편물이 없습니다")

        person_id = upsert_person(conn, name, building, unit, org)
        conn.execute("""
            UPDATE mail SET
                notified_at = CASE WHEN person_id=? AND received_at=? THEN notified_at END,
                person_id=?, mail_type=?, size=?, sender=?, received_at=?
            WHERE id=?
        """, (person_id, received, person_id, body.mail_type, body.size, body.sender, received, mail_id))
        conn.commit()
        return dict(fetch_mail_row(conn, mail_id))


@app.delete("/api/mails/{mail_id}")
def delete_mail(mail_id: int):
    """배분 완료 시 해당 우편물 삭제."""
    with db() as conn:
        result = conn.execute("DELETE FROM mail WHERE id=?", (mail_id,))
        conn.commit()
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="해당 우편물이 없습니다")
        return {"ok": True}


@app.post("/api/mails/notified")
def set_notified(body: NotifiedBody):
    """폐기 안내 메일을 보낸 우편에 오늘 날짜를 기록.
    notified=False면 기록 취소 — 같은 메일로 안내한 우편은 한꺼번에 취소한다.
    ponytail: '같은 메일' = 같은 수신인 + 같은 안내일. 하루에 한 사람에게 두 통을 나눠 보내면
    둘 다 취소됨. 구분이 필요해지면 안내마다 고유 번호를 저장할 것."""
    if body.notified:
        sql = "UPDATE mail SET notified_at=? WHERE id=?"
        params = [(date.today().isoformat(), i) for i in body.ids]
    else:
        sql = """UPDATE mail SET notified_at=NULL WHERE (person_id, notified_at) IN
                 (SELECT person_id, notified_at FROM mail WHERE id=?)"""
        params = [(i,) for i in body.ids]
    with db() as conn:
        updated = conn.executemany(sql, params).rowcount if params else 0
        conn.commit()
        if updated <= 0:
            raise HTTPException(status_code=404, detail="해당 우편물이 없습니다")
        return {"ok": True, "updated": updated}


@app.post("/api/mails/clear-highlights")
def clear_highlights():
    """'분류 완료' — 모든 우편물의 하이라이트(is_new)를 일괄 해제."""
    with db() as conn:
        conn.execute("UPDATE mail SET is_new = 0")
        conn.commit()
        return {"ok": True}


@app.get("/api/persons")
def list_persons():
    """등록된 person 전체 목록 (이름 → 건물 → 호수 순 정렬, 보유 우편 수 포함)."""
    with db() as conn:
        rows = conn.execute("""
            SELECT p.id, p.name, p.building, p.unit, p.org,
                   COUNT(m.id) AS mail_count
            FROM person p
            LEFT JOIN mail m ON m.person_id = p.id
            GROUP BY p.id
            ORDER BY p.name, p.building, p.org, p.unit
        """).fetchall()
        return [dict(r) for r in rows]


@app.delete("/api/persons/{person_id}")
def delete_person(person_id: int):
    """person 삭제 (소속 mail도 함께 삭제)."""
    with db() as conn:
        conn.execute("DELETE FROM mail WHERE person_id=?", (person_id,))
        result = conn.execute("DELETE FROM person WHERE id=?", (person_id,))
        conn.commit()
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="해당 수신인이 없습니다")
        return {"ok": True}


@app.patch("/api/persons/{person_id}")
def update_person(person_id: int, body: PersonBody):
    """person 정보 수정. 동일 (name,location_key) person이 이미 있으면 병합."""
    name = validate_name(body.name)
    building, unit, org = validate_location(body.building, body.unit, body.org)
    key = compute_location_key(building, unit, org)

    with db() as conn:
        if not conn.execute("SELECT id FROM person WHERE id=?", (person_id,)).fetchone():
            raise HTTPException(status_code=404, detail="해당 수신인이 없습니다")

        # 동일한 (이름, location_key)를 가진 다른 person이 있으면 병합
        existing = conn.execute("""
            SELECT id FROM person
            WHERE name=? AND location_key=? AND id != ?
        """, (name, key, person_id)).fetchone()

        if existing:
            conn.execute("UPDATE mail SET person_id=? WHERE person_id=?", (existing["id"], person_id))
            conn.execute("DELETE FROM person WHERE id=?", (person_id,))
            conn.commit()
            return {"ok": True, "merged_into": existing["id"]}

        conn.execute("""
            UPDATE person SET name=?, building=?, unit=?, org=?, location_key=? WHERE id=?
        """, (name, building, unit, org, key, person_id))
        conn.commit()
        return {"ok": True, "merged_into": person_id}


PROFESSORS_SEED = [
    # DB의 professor 테이블이 비어 있을 때(최초 실행)만 seed_professors()가 이 데이터를 읽어간다.
    # 서버가 한 번이라도 뜬 뒤에는 DB가 진실 소스이며, 위치 수정은 DB에서만 반영된다(이 리스트는 갱신되지 않음).
    # 6x5 사물함 데이터 (세로 5, 가로 6)
    { "name": "김진규", "box": "6x5", "row": 0, "col": 0 },
    { "name": "양경식", "box": "6x5", "row": 0, "col": 1 },
    { "name": "우승훈", "box": "6x5", "row": 0, "col": 2 },
    { "name": "김동현", "box": "6x5", "row": 0, "col": 3 },
    { "name": "이병준", "box": "6x5", "row": 0, "col": 4 },
    { "name": "장호진", "box": "6x5", "row": 0, "col": 5 },
    { "name": "주창희", "box": "6x5", "row": 1, "col": 0 },
    { "name": "김동선", "box": "6x5", "row": 1, "col": 1 },
    { "name": "윤수식", "box": "6x5", "row": 1, "col": 2 },
    { "name": "정종헌", "box": "6x5", "row": 1, "col": 3 },
    { "name": "Anh Tong", "box": "6x5", "row": 1, "col": 4 },
    { "name": "김찬우", "box": "6x5", "row": 1, "col": 5 },
    { "name": "박보용", "box": "6x5", "row": 2, "col": 0 },
    { "name": "박종혁", "box": "6x5", "row": 2, "col": 1 },
    { "name": "오상은", "box": "6x5", "row": 2, "col": 2 },
    { "name": "이창희", "box": "6x5", "row": 2, "col": 3 },
    { "name": "김세연", "box": "6x5", "row": 2, "col": 4 },
    { "name": "박경문", "box": "6x5", "row": 2, "col": 5 },
    { "name": "박성우", "box": "6x5", "row": 3, "col": 0 },
    { "name": "이승규", "box": "6x5", "row": 3, "col": 1 },
    { "name": "문경식", "box": "6x5", "row": 3, "col": 2 },
    { "name": "전유석", "box": "6x5", "row": 3, "col": 3 },
    { "name": "서승호", "box": "6x5", "row": 3, "col": 4 },
    { "name": "최성준", "box": "6x5", "row": 3, "col": 5 },
    { "name": "박채용", "box": "6x5", "row": 4, "col": 0 },
    { "name": "안가빈", "box": "6x5", "row": 4, "col": 1 },
    { "name": "이정범", "box": "6x5", "row": 4, "col": 2 },
    { "name": "이상민", "box": "6x5", "row": 4, "col": 3 },
    { "name": "정우환", "box": "6x5", "row": 4, "col": 4 },
    { "name": "서현석", "box": "6x5", "row": 4, "col": 5 },

    # 12x5 사물함 데이터 (세로 5, 가로 12)
    { "name": "강재우", "box": "12x5", "row": 0, "col": 0 },
    { "name": "민성기", "box": "12x5", "row": 1, "col": 0 },
    { "name": "강성구", "box": "12x5", "row": 2, "col": 0 },
    { "name": "정연돈", "box": "12x5", "row": 3, "col": 0 },

    { "name": "구건재", "box": "12x5", "row": 0, "col": 1 },
    { "name": "박성빈", "box": "12x5", "row": 1, "col": 1 },
    { "name": "이재훈", "box": "12x5", "row": 2, "col": 1 },
    { "name": "정원기", "box": "12x5", "row": 3, "col": 1 },

    { "name": "강형엽", "box": "12x5", "row": 0, "col": 2 },
    { "name": "백승준", "box": "12x5", "row": 1, "col": 2 },
    { "name": "이주섭", "box": "12x5", "row": 2, "col": 2 },
    { "name": "장부루", "box": "12x5", "row": 3, "col": 2 },

    { "name": "김정현", "box": "12x5", "row": 0, "col": 3 },
    { "name": "서태원", "box": "12x5", "row": 1, "col": 3 },
    { "name": "이희조", "box": "12x5", "row": 2, "col": 3 },
    { "name": "명예교수", "box": "12x5", "row": 4, "col": 3 },

    { "name": "박지혁", "box": "12x5", "row": 0, "col": 4 },
    { "name": "오학주", "box": "12x5", "row": 1, "col": 4 },
    { "name": "인호", "box": "12x5", "row": 2, "col": 4 },
    { "name": "한정현", "box": "12x5", "row": 3, "col": 4 },
    { "name": "산학협력\n중점교수", "box": "12x5", "row": 4, "col": 4 },

    { "name": "곽정호", "box": "12x5", "row": 0, "col": 5 },
    { "name": "유헌창", "box": "12x5", "row": 1, "col": 5 },
    { "name": "임희석", "box": "12x5", "row": 2, "col": 5 },
    { "name": "허준범", "box": "12x5", "row": 3, "col": 5 },
    { "name": "우정관\n207호", "box": "12x5", "row": 4, "col": 5 },

    { "name": "김현철", "box": "12x5", "row": 0, "col": 6 },
    { "name": "유혁", "box": "12x5", "row": 1, "col": 6 },
    { "name": "정성우", "box": "12x5", "row": 2, "col": 6 },
    { "name": "서홍석", "box": "12x5", "row": 3, "col": 6 },
    { "name": "미융관\n207호", "box": "12x5", "row": 4, "col": 6 },

    { "name": "김효곤", "box": "12x5", "row": 0, "col": 7 },
    { "name": "육동석", "box": "12x5", "row": 1, "col": 7 },
    { "name": "정순영", "box": "12x5", "row": 2, "col": 7 },
    { "name": "김영근", "box": "12x5", "row": 3, "col": 7 },
    { "name": "이학별관\n105,6,7호", "box": "12x5", "row": 4, "col": 7 },

    { "name": "김상필", "box": "12x5", "row": 0, "col": 8 },
    { "name": "김상희", "box": "12x5", "row": 1, "col": 8 },
    { "name": "이종환", "box": "12x5", "row": 2, "col": 8 },
    { "name": "김성웅", "box": "12x5", "row": 3, "col": 8 },
    
    { "name": "김동주", "box": "12x5", "row": 0, "col": 9 },
    { "name": "한재호", "box": "12x5", "row": 2, "col": 9 },
    { "name": "박세준", "box": "12x5", "row": 3, "col": 9 },

    { "name": "감태의", "box": "12x5", "row": 0, "col": 10 },
    { "name": "성준경", "box": "12x5", "row": 1, "col": 10 },
    { "name": "이성환", "box": "12x5", "row": 2, "col": 10 },
    { "name": "Christian Wallraven", "box": "12x5", "row": 3, "col": 10 },

    { "name": "석흥일", "box": "12x5", "row": 0, "col": 11 },
    { "name": "이상근", "box": "12x5", "row": 1, "col": 11 },
    { "name": "정원주", "box": "12x5", "row": 2, "col": 11 },
    { "name": "최성준", "box": "12x5", "row": 3, "col": 11 },
    { "name": "오윤배", "box": "12x5", "row": 4, "col": 11 },
]

# ── 정적 파일 & 루트 ───────────────────────────────────────
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

NO_CACHE_HEADERS = {"Cache-Control": "no-store"}

# /static/의 CSS도 HTML처럼 매번 새로 받게 함 — 안 그러면 브라우저가 옛 app.css를 계속 써서 수정이 안 보임
@app.middleware("http")
async def no_cache_static(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    return response

@app.get("/")
def root():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"), headers=NO_CACHE_HEADERS)

@app.get("/professors")
def professors_page():
    return FileResponse(os.path.join(STATIC_DIR, "professors.html"), headers=NO_CACHE_HEADERS)

@app.get("/timetable")
def timetable_page():
    return FileResponse(os.path.join(STATIC_DIR, "timetable.html"), headers=NO_CACHE_HEADERS)

# 강의실 예약 현황 (구 Streamlit timetable 앱 이식). 날짜별 spacek 응답을 1시간 메모리 캐시.
# 일반 def라 스레드풀에서 돌아 — 새 날짜 수집(수 초) 중에도 우편 API는 막히지 않는다.
# ponytail: 캐시가 날짜별로 계속 쌓임 (하루 수 KB, 서버 재시작 시 비워짐). 문제되면 오래된 날짜 정리.
KST = timezone(timedelta(hours=9))
TIMETABLE_TTL = 3600
_timetable_cache = {}  # "YYYY-MM-DD" -> (받은 시각, 데이터)

@app.get("/api/timetable", response_class=HTMLResponse)
def timetable_table(day: str):
    """해당 날짜 시간표 표 HTML 조각. 오늘이면 현재 시각 세로선·지금 빈 방 표시 포함."""
    try:
        date.fromisoformat(day)
    except ValueError:
        raise HTTPException(status_code=400, detail="날짜는 YYYY-MM-DD 형식이어야 합니다")
    hit = _timetable_cache.get(day)
    if not hit or time.time() - hit[0] > TIMETABLE_TTL:
        try:
            hit = (time.time(), timetable.get_data(day))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"예약 데이터를 가져오지 못했습니다: {e}")
        _timetable_cache[day] = hit
    now = datetime.now(KST)
    now_min = now.hour * 60 + now.minute if day == now.date().isoformat() else None
    return HTMLResponse(timetable.visualize(hit[1], day, now_min), headers=NO_CACHE_HEADERS)

PROFESSOR_SELECT = "SELECT id, name, box, row, col FROM professor"


@app.get("/api/professors")
def get_professors():
    with db() as conn:
        rows = conn.execute(PROFESSOR_SELECT + " ORDER BY box, row, col").fetchall()
        return [dict(r) for r in rows]


def validate_professor(conn, body: ProfessorBody, exclude_id=None):
    """성함·사물함 범위·자리 중복 검증. 정리된 성함을 돌려준다."""
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="성함을 입력해야 합니다")
    rows, cols = BOX_DIMENSIONS[body.box]
    if not (0 <= body.row < rows) or not (0 <= body.col < cols):
        raise HTTPException(status_code=400, detail=f"{body.box} 사물함은 행 0~{rows-1}, 열 0~{cols-1} 범위여야 합니다")

    occupant = conn.execute(
        "SELECT name FROM professor WHERE box=? AND row=? AND col=? AND id IS NOT ?",
        (body.box, body.row, body.col, exclude_id),
    ).fetchone()
    if occupant:
        raise HTTPException(status_code=400, detail=f"이미 '{occupant['name']}' 교수님이 있는 자리입니다")
    return name


@app.post("/api/professors")
def create_professor(body: ProfessorBody):
    """빈 칸에 새 교수님을 추가."""
    with db() as conn:
        name = validate_professor(conn, body)
        cursor = conn.execute(
            "INSERT INTO professor (name, box, row, col) VALUES (?, ?, ?, ?)",
            (name, body.box, body.row, body.col),
        )
        conn.commit()
        return dict(conn.execute(PROFESSOR_SELECT + " WHERE id=?", (cursor.lastrowid,)).fetchone())


@app.patch("/api/professors/{professor_id}")
def update_professor(professor_id: int, body: ProfessorBody):
    """교수님 성함/우편함 위치 수정."""
    with db() as conn:
        if not conn.execute("SELECT id FROM professor WHERE id=?", (professor_id,)).fetchone():
            raise HTTPException(status_code=404, detail="해당 교수님이 없습니다")
        name = validate_professor(conn, body, exclude_id=professor_id)
        conn.execute(
            "UPDATE professor SET name=?, box=?, row=?, col=? WHERE id=?",
            (name, body.box, body.row, body.col, professor_id),
        )
        conn.commit()
        return dict(conn.execute(PROFESSOR_SELECT + " WHERE id=?", (professor_id,)).fetchone())


@app.delete("/api/professors/{professor_id}")
def delete_professor(professor_id: int):
    """교수님 삭제 (자리를 비워서 다른 교수님을 다시 배정할 수 있게 함)."""
    with db() as conn:
        result = conn.execute("DELETE FROM professor WHERE id=?", (professor_id,))
        conn.commit()
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="해당 교수님이 없습니다")
        return {"ok": True}


# PROFESSORS_SEED 정의(파일 상단)가 끝난 뒤에 실행돼야 하므로 init_db() 호출은 모듈 맨 끝에 둔다.
init_db()