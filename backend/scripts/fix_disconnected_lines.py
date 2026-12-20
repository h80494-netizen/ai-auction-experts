# -*- coding: utf-8 -*-
"""
전 노선 단절 구간(8호선 의정부연장 별내~별내별가람 등) 및
위례과천선 NULL 좌표 5개 + 수도권 연장선/환승역 좌표 어긋남 일괄 정정 스크립트
- 로컬 map_data.db (subways / subway_lines) 정정
- 엑셀(지하철역_예정역포함_5차철도망추가.xlsx) 동기화
- EC2 안전 동기화 패키지(backend/data/disconnected_lines_sync.json) 생성
"""
import json
import os
import sqlite3
import sys
from datetime import datetime
import openpyxl

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
PROJECT_ROOT = os.path.abspath(os.path.join(BACKEND_DIR, ".."))
DB_PATH = os.path.join(BACKEND_DIR, "data", "map_data.db")
EXCEL_PATH = os.path.join(PROJECT_ROOT, "data", "지하철역", "지하철역_예정역포함_5차철도망추가.xlsx")
SYNC_JSON_PATH = os.path.join(BACKEND_DIR, "data", "disconnected_lines_sync.json")

# 정정 대상 노선 마스터: 각 역 = (역명, 주소, 위도, 경도, 상태)
FIXED_LINES = {
    "8호선(의정부연장)": {
        "line_status": "개발 예정 (5차 철도망)",
        "stations": [
            ("별내(8호선연장)", "경기 남양주시 별내동 1005", 37.642200, 127.127265, "개발 예정 (5차·기점연결)"),
            ("별내별가람(8호선연장)", "경기 남양주시 별내동 843", 37.666558, 127.113267, "개발 예정 (5차·환승추정)"),
            ("청학(추정)", "경기 남양주시 별내면 청학리 418", 37.702800, 127.122500, "개발 예정 (5차·추정역)"),
            ("고산(추정)", "경기 의정부시 고산동 550", 37.731500, 127.108600, "개발 예정 (5차·추정역)"),
            ("탑석(8호선연장)", "경기 의정부시 용현동 534", 37.734615, 127.088295, "개발 예정 (5차·환승추정)"),
            ("의정부(8호선연장)", "경기 의정부시 의정부동 168-54", 37.737329, 127.046356, "개발 예정 (5차·종점추정)"),
        ],
        "branches": [],
    },
    "6호선(남양주연장)": {
        "line_status": "개발 예정 (5차 철도망)",
        "stations": [
            ("신내(6호선연장)", "서울 중랑구 신내동 256", 37.612057, 127.109058, "개발 예정 (5차·연장)"),
            ("구리농수산물시장(추정)", "경기 구리시 인창동 289", 37.614500, 127.142200, "개발 예정 (5차·추정역)"),
            ("다산(6호선연장)", "경기 남양주시 다산동 6046", 37.624418, 127.149794, "개발 예정 (5차·환승추정)"),
            ("양정·와부(추정)", "경기 남양주시 이패동 500", 37.606200, 127.204500, "개발 예정 (5차·추정역)"),
            ("마석(6호선연장)", "경기 남양주시 화도읍 마석우리 296", 37.652794, 127.310539, "개발 예정 (5차·종점추정)"),
        ],
        "branches": [],
    },
    "위례과천선": {
        "line_status": "개발 예정 (예정)",
        "stations": [
            ("정부과천청사", "경기 과천시 별양동 1-14", 37.427489, 126.991422, "개발 예정 (예정)"),
            ("문원역(가칭)", "경기 과천시 문원동 일원", 37.423500, 127.001200, "개발 예정 (예정)"),
            ("경마공원", "경기 과천시 과천동 600-1", 37.443605, 127.007924, "개발 예정 (예정)"),
            ("과천주암역(가칭)", "경기 과천시 주암동 일원", 37.456200, 127.024500, "개발 예정 (예정)"),
            ("우면역(가칭)", "서울 서초구 우면동 일원", 37.465500, 127.027800, "개발 예정 (예정)"),
            ("양재시민의숲", "서울 서초구 양재동 240", 37.469973, 127.038327, "개발 예정 (예정)"),
            ("구룡", "서울 강남구 개포동 167-3", 37.487023, 127.059002, "개발 예정 (예정)"),
            ("도곡", "서울 강남구 도곡동 467", 37.490720, 127.054921, "개발 예정 (예정)"),
            ("포이역(가칭)", "서울 강남구 개포동 포이사거리", 37.475500, 127.046200, "개발 예정 (예정)"),
            ("수서", "서울 강남구 수서동 187", 37.488258, 127.100580, "개발 예정 (예정)"),
            ("복정", "서울 송파구 장지동 596-21", 37.470747, 127.126730, "개발 예정 (예정)"),
            ("위례중앙", "서울 송파구 장지동 위례신도시", 37.474786, 127.142215, "개발 예정 (예정)"),
        ],
        "multi_segments": [
            ["정부과천청사", "문원역(가칭)", "경마공원", "과천주암역(가칭)", "우면역(가칭)", "양재시민의숲"],
            ["양재시민의숲", "구룡", "도곡"],
            ["양재시민의숲", "포이역(가칭)", "수서", "복정", "위례중앙"],
        ],
        "branches": [{"name": "양재시민의숲", "lat": 37.469973, "lng": 127.038327}],
    },
    "위례과천선(의왕연장)": {
        "line_status": "개발 예정 (5차 철도망)",
        "stations": [
            ("정부과천청사(의왕연장)", "경기 과천시 별양동 1-14", 37.427489, 126.991422, "개발 예정 (5차·연장)"),
            ("인덕원(위례과천연장)", "경기 안양시 동안구 관양동 1488", 37.401207, 126.976726, "개발 예정 (5차·환승추정)"),
            ("의왕고천·오전(추정)", "경기 의왕시 고천동 280", 37.344800, 126.971500, "개발 예정 (5차·추정역)"),
            ("의왕역(위례과천연장)", "경기 의왕시 삼동 471-8", 37.320583, 126.948566, "개발 예정 (5차·종점추정)"),
        ],
        "branches": [],
    },
    "서울2호선 신정지선(김포연장)": {
        "line_status": "개발 예정 (5차 철도망)",
        "stations": [
            ("까치산(신정지선연장)", "서울 강서구 화곡동 662-5", 37.532540, 126.846261, "개발 예정 (5차·연장)"),
            ("신월사거리(추정)", "서울 양천구 신월동 535", 37.524500, 126.833200, "개발 예정 (5차·추정역)"),
            ("고촌(추정)", "경기 김포시 고촌읍 신곡리 540", 37.601200, 126.770500, "개발 예정 (5차·추정역)"),
            ("풍무(추정)", "경기 김포시 풍무동 720", 37.612200, 126.732500, "개발 예정 (5차·추정역)"),
            ("사우·김포시청(추정)", "경기 김포시 사우동 263", 37.620300, 126.719600, "개발 예정 (5차·종점추정)"),
        ],
        "branches": [],
    },
    "광명시흥선": {
        "line_status": "개발 예정 (5차 철도망)",
        "stations": [
            ("광명스피돔(추정)", "경기 광명시 광명동 780", 37.466500, 126.844200, "개발 예정 (5차·추정역)"),
            ("광명시흥북부(추정)", "경기 광명시 옥길동 310", 37.454000, 126.835500, "개발 예정 (5차·추정역)"),
            ("광명시흥중앙(추정)", "경기 광명시 노온사동 450", 37.434200, 126.840500, "개발 예정 (5차·추정역)"),
            ("광명시흥남부(추정)", "경기 시흥시 과림동 380", 37.419800, 126.838800, "개발 예정 (5차·추정역)"),
            ("시흥시청(광명시흥선)", "경기 시흥시 광석동 271", 37.381405, 126.805994, "개발 예정 (5차·환승추정)"),
        ],
        "branches": [],
    },
    "경기남부광역철도": {
        "line_status": "개발 예정 (5차 철도망)",
        "stations": [
            ("잠실종합운동장(경기남부)", "서울 송파구 잠실동 123", 37.511108, 127.074290, "개발 예정 (5차·기점추정)"),
            ("수서(경기남부)", "서울 강남구 수서동 187", 37.488258, 127.100580, "개발 예정 (5차·환승추정)"),
            ("판교(경기남부)", "경기 성남시 분당구 백현동 535", 37.394795, 127.110990, "개발 예정 (5차·환승추정)"),
            ("신봉·성복(추정)", "경기 용인시 수지구 성복동 150", 37.319200, 127.079000, "개발 예정 (5차·추정역)"),
            ("광교중앙(경기남부)", "경기 수원시 영통구 이의동 1330", 37.288600, 127.051500, "개발 예정 (5차·환승추정)"),
            ("권선·수원남부(추정)", "경기 수원시 권선구 곡반정동 550", 37.243500, 127.028500, "개발 예정 (5차·추정역)"),
            ("봉담(추정)", "경기 화성시 봉담읍 상리 420", 37.218800, 126.949500, "개발 예정 (5차·종점추정)"),
        ],
        "branches": [],
    },
    "인천발 KTX(인천공항연장)": {
        "line_status": "개발 예정 (5차 철도망)",
        "stations": [
            ("인천역(제2공항철도)", "인천 중구 북성동1가 3", 37.478750, 126.617461, "개발 예정 (5차·연장)"),
            ("영종하늘도시(추정)", "인천 중구 중산동 1875", 37.493200, 126.557800, "개발 예정 (5차·추정역)"),
            ("인천공항T1(KTX연장)", "인천 중구 운서동 2851", 37.447841, 126.452570, "개발 예정 (5차·환승추정)"),
            ("인천공항T2(KTX연장)", "인천 중구 운서동 2868", 37.468432, 126.437521, "개발 예정 (5차·종점추정)"),
        ],
        "branches": [],
    },
    "포승평택선-서해선 연결선": {
        "line_status": "개발 예정 (5차 철도망)",
        "stations": [
            ("포승(서해연결)", "경기 평택시 포승읍 만호리 570", 36.968500, 126.854200, "개발 예정 (5차·연결선)"),
            ("안중(서해연결)", "경기 평택시 안중읍 송담리 850", 36.971993, 126.937995, "개발 예정 (5차·환승추정)"),
            ("향남(서해선접속)", "경기 화성시 향남읍 평리 120", 37.122944, 126.912827, "개발 예정 (5차·연결추정)"),
        ],
        "branches": [],
    },
    "경부선-포승평택선 연결선": {
        "line_status": "개발 예정 (5차 철도망)",
        "stations": [
            ("평택(연결선)", "경기 평택시 평택동 185", 36.990742, 127.085200, "개발 예정 (5차·연결선)"),
            ("안중(경부-포승연결)", "경기 평택시 안중읍 송담리 850", 36.971993, 126.937995, "개발 예정 (5차·환승추정)"),
            ("포승(추정)", "경기 평택시 포승읍 만호리 570", 36.968500, 126.854200, "개발 예정 (5차·종점추정)"),
        ],
        "branches": [],
    },
    "고양은평선(일산연장)": {
        "line_status": "개발 예정 (5차 철도망)",
        "stations": [
            ("고양시청(고양은평연장)", "경기 고양시 덕양구 주교동 600", 37.658400, 126.832000, "개발 예정 (5차·연장)"),
            ("식사(추정)", "경기 고양시 일산동구 식사동 1525", 37.674500, 126.813800, "개발 예정 (5차·추정역)"),
            ("풍동(추정)", "경기 고양시 일산동구 풍동 1270", 37.664200, 126.801200, "개발 예정 (5차·추정역)"),
            ("백마(추정)", "경기 고양시 일산동구 마두동 716", 37.658500, 126.794200, "개발 예정 (5차·환승추정)"),
            ("대화(고양은평연장)", "경기 고양시 일산서구 대화동 2221", 37.675845, 126.747352, "개발 예정 (5차·종점추정)"),
        ],
        "branches": [],
    },
}

# GTX-D/F 환승역 미세 좌표 정합 (모란 -> 수인분당 모란, 잠실 -> 8호선 잠실)
GTX_COORD_TWEAKS = [
    ("GTX-D", "모란", 37.430906, 127.129253),
    ("GTX-F", "모란", 37.430906, 127.129253),
    ("GTX-D", "잠실", 37.514912, 127.104081),
]


def build_line_coords(cfg):
    cmap = {s[0]: [s[2], s[3]] for s in cfg["stations"]}
    if "multi_segments" in cfg:
        return [[cmap[n] for n in seg] for seg in cfg["multi_segments"]]
    return [[s[2], s[3]] for s in cfg["stations"]]


def apply_db_and_export():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    sync_stations = []
    sync_lines = []
    target_lines = list(FIXED_LINES.keys())

    for ln, cfg in FIXED_LINES.items():
        cur.execute("DELETE FROM subways WHERE line = ?", (ln,))
        cur.execute("DELETE FROM subway_lines WHERE line = ?", (ln,))
        for name, addr, lat, lng, st in cfg["stations"]:
            cur.execute(
                "INSERT INTO subways (name, line, address, lat, lng, status) VALUES (?, ?, ?, ?, ?, ?)",
                (name, ln, addr, lat, lng, st),
            )
            sync_stations.append({"line": ln, "name": name, "address": addr, "lat": lat, "lng": lng, "status": st})
        coords_json = json.dumps(build_line_coords(cfg), ensure_ascii=False)
        branches_json = json.dumps(cfg.get("branches") or [], ensure_ascii=False)
        cur.execute(
            "INSERT INTO subway_lines (line, status, coordinates_json, branches_json) VALUES (?, ?, ?, ?)",
            (ln, cfg["line_status"], coords_json, branches_json),
        )
        sync_lines.append({"line": ln, "status": cfg["line_status"], "coordinates_json": coords_json, "branches_json": branches_json})

    # Apply GTX-D / GTX-F coordinate tweaks on both subways and subway_lines
    for gtx_ln, st_name, new_lat, new_lng in GTX_COORD_TWEAKS:
        old_row = cur.execute("SELECT lat, lng FROM subways WHERE line=? AND name=?", (gtx_ln, st_name)).fetchone()
        cur.execute("UPDATE subways SET lat=?, lng=? WHERE line=? AND name=?", (new_lat, new_lng, gtx_ln, st_name))
        if old_row:
            old_lat, old_lng = old_row
            for lr_id, cjson in cur.execute("SELECT id, coordinates_json FROM subway_lines WHERE line=?", (gtx_ln,)).fetchall():
                c = json.loads(cjson)
                def _repl(arr):
                    if arr and isinstance(arr[0], list) and arr[0] and isinstance(arr[0][0], list):
                        return [_repl(s) for s in arr]
                    return [[new_lat, new_lng] if (abs(p[0]-old_lat)<1e-4 and abs(p[1]-old_lng)<1e-4) else p for p in arr]
                cur.execute("UPDATE subway_lines SET coordinates_json=? WHERE id=?", (json.dumps(_repl(c), ensure_ascii=False), lr_id))

    conn.commit()
    null_cnt = cur.execute("SELECT COUNT(*) FROM subways WHERE lat IS NULL OR lng IS NULL").fetchone()[0]
    total_st = cur.execute("SELECT COUNT(*) FROM subways").fetchone()[0]
    total_ln = cur.execute("SELECT COUNT(*) FROM subway_lines").fetchone()[0]

    # Collect updated GTX-D/F rows too for EC2 sync
    gtx_tweaked_lines = []
    for gtx_ln in ("GTX-D", "GTX-F"):
        for r in cur.execute("SELECT line, status, coordinates_json, branches_json FROM subway_lines WHERE line=?", (gtx_ln,)).fetchall():
            gtx_tweaked_lines.append({"line": r[0], "status": r[1], "coordinates_json": r[2], "branches_json": r[3]})
    conn.close()

    print(f"[DB] 로컬 정정 완료: null_coords={null_cnt}, total subways={total_st}, total subway_lines={total_ln}")

    payload = {
        "updated_at": datetime.now().isoformat(),
        "target_lines": target_lines,
        "stations": sync_stations,
        "lines": sync_lines,
        "gtx_coord_tweaks": GTX_COORD_TWEAKS,
        "gtx_tweaked_lines": gtx_tweaked_lines,
    }
    with open(SYNC_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"[Sync] EC2 패키지 저장: {SYNC_JSON_PATH}")


def update_excel():
    wb = openpyxl.load_workbook(EXCEL_PATH)
    ws = wb["전국_노선망_종합분석"]
    target_set = set(FIXED_LINES.keys())
    rows_to_del = []
    for r_idx in range(4, ws.max_row + 1):
        ln = str(ws.cell(r_idx, 2).value or "").strip()
        if ln in target_set:
            rows_to_del.append(r_idx)
        elif ln in ("GTX-D", "GTX-F"):
            st_nm = str(ws.cell(r_idx, 3).value or "").strip()
            for g_ln, g_nm, nlat, nlng in GTX_COORD_TWEAKS:
                if ln == g_ln and st_nm == g_nm:
                    ws.cell(r_idx, 5).value = nlat
                    ws.cell(r_idx, 6).value = nlng
    for r_idx in reversed(rows_to_del):
        ws.delete_rows(r_idx, 1)

    added = 0
    for ln, cfg in FIXED_LINES.items():
        region = "수도권 광역·도시철도(예정)" if ln == "위례과천선" else "수도권 5차철도망(신규·연장)"
        for seq, (name, addr, lat, lng, st) in enumerate(cfg["stations"], 1):
            ws.append([region, ln, name, addr, lat, lng, st, "정정반영", "2026-12-09 단절/환승좌표 정정", f"#{seq}"])
            added += 1
    wb.save(EXCEL_PATH)
    print(f"[Excel] 정정 반영 완료: 삭제 {len(rows_to_del)}행 -> 추가 {added}행")


if __name__ == "__main__":
    apply_db_and_export()
    update_excel()
