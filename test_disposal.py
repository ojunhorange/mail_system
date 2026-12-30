"""폐기 단계 판정 확인: python test_disposal.py"""
from datetime import date
from main import disposal_state

CUTOFF = "2026-06-30"

def state(received, notified, today):
    return disposal_state(received, notified, date.fromisoformat(today), CUTOFF)

assert state("2026-07-01", None, "2026-12-30") == (None, None)                # 6개월 안 지남
assert state("2026-06-30", None, "2026-12-30") == ("예약", "2027-01-06")       # 안내 전
assert state("2026-06-30", "2026-12-30", "2026-12-30") == ("대기", "2027-01-06")
assert state("2026-06-30", "2026-12-30", "2027-01-06")[0] == "대기"            # 기한 당일까지는 수령 가능
assert state("2026-06-30", "2026-12-30", "2027-01-07")[0] == "폐기"
print("ok")
