import requests
import json
import sys
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

# 1. 공통 설정
URL_LIST = "https://spacek.korea.ac.kr/user/getUserResvSpaceAllList.do"
URL_TIME = "https://spacek.korea.ac.kr/user/getResvTmBySpaceIdResvDt.do"

TARGET_FACILITIES = {
    "66": {"name": "과학도서관", "floors": ["505"]},
    "84": {"name": "애기능생활관", "floors": ["616"]},
    "93": {"name": "우정정보통신관", "floors": ["691", "693", "697"]},
    "266": {"name": "정운오IT교양관", "floors": ["1310", "1315", "1316"]}
}

def generate_time_slots():
    slots = []
    curr = datetime.strptime("09:00", "%H:%M")
    end = datetime.strptime("23:00", "%H:%M")
    while curr < end:
        slots.append(curr.strftime("%H:%M"))
        curr += timedelta(minutes=30)
    return slots

def fetch_room_reservation(session, room, target_date):
    """개별 호실의 예약 정보를 가져오는 함수 (스레드에서 실행)"""
    space_id = room.get('spaceId')
    space_nm = f"{room.get('spaceNm')}({room.get('spaceNo')})"
    capa = room.get('resvMaxPrsnCnt')
    room_no = room.get('spaceNo')

    try:
        # Session 객체를 사용하여 HTTP 요청
        time_resp = session.post(URL_TIME, data={'spaceId': space_id, 'resvDt': target_date}, timeout=10)
        resv_list = time_resp.json().get('data', []) if time_resp.status_code == 200 else []
    except Exception:
        resv_list = []

    return space_nm, {
        "capa": capa,
        "reservations": resv_list,
        "room_no": room_no
    }

def get_data(target_date):
    all_data = {}
    
    # 1. Session 생성: TCP 연결 재사용으로 속도 향상
    with requests.Session() as session:
        
        for bld_id, info in TARGET_FACILITIES.items():
            all_data[info['name']] = {}

            for floor_id in info['floors']:
                list_data = {
                    'searchResvClsfcLv1Id': '010000', 'searchBldId': bld_id,
                    'searchFloorId': floor_id, 'searchResvDt': target_date, 'infoCollegeYn': 'Y'
                }
                
                resp = session.post(URL_LIST, data=list_data)
                if resp.status_code != 200: continue

                rooms = resp.json().get('data', [])
                if not rooms: continue

                floor_nm = rooms[0].get('floorNm', floor_id)
                all_data[info['name']][floor_nm] = {}

                # 2. 병렬 처리: 최대 10개의 스레드로 각 호실의 예약 정보를 동시에 가져옴
                with ThreadPoolExecutor(max_workers=10) as executor:
                    # session은 스레드 세이프하므로 공유 가능
                    futures = [executor.submit(fetch_room_reservation, session, room, target_date) for room in rooms]
                    
                    for future in futures:
                        space_nm, details = future.result()
                        all_data[info['name']][floor_nm][space_nm] = details
                        
    return all_data

def visualize(data, target_date, now_min=None):
    """now_min: 오늘 0시부터 지난 분(KST). 주어지고 09–23시 안이면 현재 시각 세로선과 '지금 비어 있음' 표시."""
    slots = generate_time_slots()
    show_now = now_min is not None and 9 * 60 <= now_min < 23 * 60
    now_txt = f"{now_min // 60:02d}:{now_min % 60:02d}" if show_now else ""

    def hour_th(s):
        h = int(s[:2])
        tag = ""
        if show_now and now_min // 60 == h:
            tag = f"<span class='now-tag' style='left: {now_min % 60 / 60:.1%}'>{now_txt}</span>"
        return f'<th colspan="2">{h}시{tag}</th>'
    
    # 페이지에 직접 삽입되는 HTML 조각이므로 표 스타일은 .tt 안으로 한정.
    # 색·폰트는 :root 토큰으로만 씀 (값은 ../mail_system/static 의 고려대 브랜드 팔레트).
    html = f"""
        <style>
            /* Hallmark · shape: app screen · genre: modern-minimal · theme: brand · redesign: restyle · option: B (crimson blocks, chosen by user) · signature: kept, the day's room grid · contrast: pass · v2.0.0 */
            /* Hallmark · pre-emit critique: P3 H5 E4 S4 R3 V3 · weakest: R, crimson fills much of the grid; the user picked it over the restrained option for at-a-glance occupancy */
            /* Hallmark · answered F-tables · vertical slot lines kept: a time grid is read by column, horizontal rules alone lose the 30-minute slots */
            :root {{
                --color-crimson: #790030;
                --color-black: #1C211F;
                --color-ivory: #FAEBD7;
                --color-paper: #F7F6F3;
                --color-rule: #E2DED8;
                --color-rule-strong: #C9C3BA;
                --color-ink: #1A1917;
                --color-rule-on-dark: #5E6461;
                --color-surface: #FFFFFF;
                --font-body: 'Pretendard', 'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif;
            }}
            /* 화면 폭에 맞춰 시간 칸이 줄어듦. 900px보다 좁은 화면(모바일)에서만 가로로 넘침 */
            /* separate + 칸마다 오른쪽/아래 테두리: collapse는 테두리가 표 소속이라 헤더 고정 시 틈이 비침 */
            .tt {{ border-collapse: separate; border-spacing: 0; border-top: 1px solid var(--color-rule-strong); border-left: 1px solid var(--color-rule-strong);
                   width: 100%; min-width: 900px; font-family: var(--font-body); table-layout: fixed; }}
            .tt th, .tt td {{ border: 0; border-right: 1px solid var(--color-rule); border-bottom: 1px solid var(--color-rule-strong);
                              text-align: center; height: 44px; font-size: 12px; padding: 0 4px; color: var(--color-ink); background: var(--color-paper); }}
            .tt th {{ background: var(--color-black); color: var(--color-ivory); font-weight: 600; border-right-color: var(--color-rule-on-dark); border-bottom: 0; }}
            .tt .bld-label {{ background: var(--color-ivory); font-weight: 700; font-size: 13px; border-right: 2px solid var(--color-black); }}
            .tt .room-label {{ background: var(--color-ivory); font-weight: 600; font-variant-numeric: tabular-nums; }}
            .tt .occupied {{ background: var(--color-crimson); color: var(--color-ivory); font-weight: 600; border-right: 2px solid var(--color-paper);
                             overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }}
            /* 현재 시각: 세로선 + 헤더의 시각 태그 + 지금 빈 방 */
            .tt-wrap {{ position: relative; min-width: 900px; }}
            .tt th {{ position: relative; }}
            .tt .now-tag {{ position: absolute; bottom: -9px; transform: translateX(-50%); z-index: 3; padding: 1px 6px; border-radius: 4px;
                            font-size: 11px; font-weight: 700; font-variant-numeric: tabular-nums; background: var(--color-crimson); color: var(--color-ivory); }}
            /* ponytail: 230px = 앞 두 열(120+110px) 폭. colgroup 폭을 바꾸면 같이 바꿀 것 */
            .now-line {{ position: absolute; top: 0; bottom: 0; width: 2px; left: calc(230px + (100% - 230px) * var(--frac)); z-index: 1;
                         background: var(--color-black); box-shadow: 0 0 0 1px var(--color-ivory); pointer-events: none; }}
            .tt .room-label.free {{ background: var(--color-surface); box-shadow: inset 4px 0 0 var(--color-crimson); }}
            .tt .room-label small {{ display: block; font-size: 10px; font-weight: 600; color: var(--color-crimson); }}
        </style>
        <div class="tt-wrap">
        <table class="tt">
            <colgroup><col style="width: 120px;"><col style="width: 110px;">{'<col>' * len(slots)}</colgroup>
            <thead>
                <tr>
                    <th>건물명</th>
                    <th>호실 (정원)</th>
                    {''.join(hour_th(s) for s in slots[::2])}
                </tr>
            </thead>
            <tbody>
    """

    for bld_nm, floors in data.items():
        all_rooms_list = []
        for f_nm, rooms in floors.items():
            for s_nm, d in rooms.items():
                display_nm = f"{d['room_no']} ({d['capa']}명)"
                all_rooms_list.append((display_nm, d))
        
        bld_span = len(all_rooms_list)
        for i, (disp, details) in enumerate(all_rooms_list):
            html += "<tr>"
            if i == 0:
                html += f"<td class='bld-label' rowspan='{bld_span}'>{bld_nm}</td>"
            
            # "HH:MM" 문자열은 자릿수가 고정이라 문자열 비교로 시각 비교가 됨
            free = show_now and not any(r['resvStTm'] <= now_txt < r['resvEdTm'] for r in details.get('reservations', []))
            if free:
                html += f"<td class='room-label free'>{disp}<small>지금 비어 있음</small></td>"
            else:
                html += f"<td class='room-label'>{disp}</td>"
            
            row_states = []
            for s in slots:
                title = ""
                s_t = datetime.strptime(s, "%H:%M")
                for r in details.get('reservations', []):
                    rt_st = datetime.strptime(r['resvStTm'], "%H:%M")
                    rt_ed = datetime.strptime(r['resvEdTm'], "%H:%M")
                    if rt_st <= s_t < rt_ed:
                        title = r['resvTitle']
                        break
                row_states.append(title)

            idx = 0
            while idx < len(row_states):
                val = row_states[idx]
                if val == "":
                    html += "<td class='empty'></td>"
                    idx += 1
                else:
                    span = 1
                    for n in range(idx + 1, len(row_states)):
                        if row_states[n] == val: span += 1
                        else: break
                    html += f"<td colspan='{span}' class='occupied' title='{val}'>{val}</td>"
                    idx += span
            html += "</tr>"

    html += "</tbody></table>"
    if show_now:
        html += f"<div class='now-line' style='--frac: {(now_min - 9 * 60) / (14 * 60):.4f}'></div>"
    html += "</div>"
    return html