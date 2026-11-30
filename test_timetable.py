"""현재 시각 표시 로직 확인: python test_timetable.py"""
import timetable

ROOMS = {"건물": {"1층": {
    "A(101)": {"capa": 10, "room_no": "101", "reservations": [{"resvStTm": "10:00", "resvEdTm": "11:30", "resvTitle": "수업"}]},
    "B(102)": {"capa": 5, "room_no": "102", "reservations": []},
}}}

def free_count(now_min):
    return timetable.visualize(ROOMS, "2026-01-01", now_min).count("지금 비어 있음")

assert free_count(10 * 60 + 30) == 1            # 101 사용 중, 102만 빈 방
assert free_count(11 * 60 + 30) == 2            # 종료 시각 정각엔 끝난 것으로 봄
assert free_count(10 * 60) == 1                 # 시작 시각 정각엔 사용 중
html = timetable.visualize(ROOMS, "2026-01-01", 10 * 60 + 30)
assert "class='now-line'" in html and ">10:30<" in html
for outside in (None, 8 * 60 + 59, 23 * 60):   # 오늘이 아니거나 09–23시 밖이면 표시 없음
    html = timetable.visualize(ROOMS, "2026-01-01", outside)
    assert "class='now-line'" not in html and "지금 비어 있음" not in html
print("ok")
