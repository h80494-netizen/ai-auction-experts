# -*- coding: utf-8 -*-
"""
수도권(서울·경기·인천) 초등학교·중학교·고등학교 주소·좌표 통합 수집, 엑셀 마스터 생성 및 DB 적재 스크립트
- 목적: 학교 반경 200m 교육환경보호구역(절대보호구역 50m + 상대보호구역 200m) 내 인허가 제한 업종 판별
- 출력:
  1) data/중학교학군/수도권_초중고_학교_위치주소_마스터.xlsx (전체_초중고 / 초등학교 / 중학교 / 고등학교 시트)
  2) backend/data/map_data.db -> schools 테이블 (인덱스 포함)
  3) backend/data/metro_schools_2026.json (AWS 즉시 동기화용 스냅샷)
"""
import os
import re
import sys
import json
import math
import time
import sqlite3
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple
import requests
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PROJECT_ROOT = os.path.abspath(os.path.join(BACKEND_DIR, ".."))
DB_PATH = os.path.join(BACKEND_DIR, "data", "map_data.db")
ALT_DB_PATH = os.path.join(PROJECT_ROOT, "data", "map_data.db")
EXCEL_OUT = os.path.join(PROJECT_ROOT, "data", "중학교학군", "수도권_초중고_학교_위치주소_마스터.xlsx")
SNAPSHOT_PATH = os.path.join(BACKEND_DIR, "data", "metro_schools_2026.json")
VWORLD_KEY = os.environ.get("VWORLD_API_KEY", "8E5DFFF6-C1E4-48F4-83C4-0A49E53D59DE")

# 수도권(서울 25구 + 인천 10군구 + 경기 시·구 세분화) 전체 목록
METRO_REGIONS: List[Tuple[str, str]] = [
    # 서울특별시 (25구)
    ("서울특별시", "강남구"), ("서울특별시", "강동구"), ("서울특별시", "강북구"), ("서울특별시", "강서구"),
    ("서울특별시", "관악구"), ("서울특별시", "광진구"), ("서울특별시", "구로구"), ("서울특별시", "금천구"),
    ("서울특별시", "노원구"), ("서울특별시", "도봉구"), ("서울특별시", "동대문구"), ("서울특별시", "동작구"),
    ("서울특별시", "마포구"), ("서울특별시", "서대문구"), ("서울특별시", "서초구"), ("서울특별시", "성동구"),
    ("서울특별시", "성북구"), ("서울특별시", "송파구"), ("서울특별시", "양천구"), ("서울특별시", "영등포구"),
    ("서울특별시", "용산구"), ("서울특별시", "은평구"), ("서울특별시", "종로구"), ("서울특별시", "중구"),
    ("서울특별시", "중랑구"),
    # 인천광역시 (10군구)
    ("인천광역시", "강화군"), ("인천광역시", "계양구"), ("인천광역시", "남동구"), ("인천광역시", "동구"),
    ("인천광역시", "미추홀구"), ("인천광역시", "부평구"), ("인천광역시", "서구"), ("인천광역시", "연수구"),
    ("인천광역시", "옹진군"), ("인천광역시", "중구"),
    # 경기도 (시·구 세분화 42개 권역)
    ("경기도", "수원시 장안구"), ("경기도", "수원시 권선구"), ("경기도", "수원시 팔달구"), ("경기도", "수원시 영통구"),
    ("경기도", "성남시 수정구"), ("경기도", "성남시 중원구"), ("경기도", "성남시 분당구"),
    ("경기도", "용인시 처인구"), ("경기도", "용인시 기흥구"), ("경기도", "용인시 수지구"),
    ("경기도", "고양시 덕양구"), ("경기도", "고양시 일산동구"), ("경기도", "고양시 일산서구"),
    ("경기도", "안산시 상록구"), ("경기도", "안산시 단원구"),
    ("경기도", "안양시 만안구"), ("경기도", "안양시 동안구"),
    ("경기도", "부천시"), ("경기도", "화성시"), ("경기도", "남양주시"), ("경기도", "평택시"),
    ("경기도", "시흥시"), ("경기도", "파주시"), ("경기도", "김포시"), ("경기도", "의정부시"),
    ("경기도", "광주시"), ("경기도", "광명시"), ("경기도", "하남시"), ("경기도", "군포시"),
    ("경기도", "오산시"), ("경기도", "이천시"), ("경기도", "안성시"), ("경기도", "구리시"),
    ("경기도", "의왕시"), ("경기도", "포천시"), ("경기도", "양주시"), ("경기도", "여주시"),
    ("경기도", "양평군"), ("경기도", "동두천시"), ("경기도", "과천시"), ("경기도", "가평군"),
    ("경기도", "연천군"),
]

BAD_TITLE_WORDS = (
    "유치원", "어린이집", "정류장", "버스", "주차장", "정문", "후문", "서문", "동문", "남문", "북문",
    "체육관", "강당", "운동장", "도서관", "기숙사", "급식", "별관", "신관", "본관", "관사", "사택",
    "사거리", "삼거리", "교차로", "앞", "입구", "역", "아파트", "빌라", "상가", "학원", "문구",
    "편의점", "카페", "식당", "교회", "성당", "병원", "약국", "공원", "풋살", "수영장", "놀이터",
    "방송통신", "부설", "평생", "야학", "신축", "예정지", "구내", "매점", "쉼터", "건널목", "육교",
)

BAD_CAT_WORDS = ("교통", "정류장", "음식", "숙박", "쇼핑", "주차", "주거", "아파트", "부동산", "병원", "의료", "종교", "금융")


def _clean_title(title: str) -> str:
    t = str(title or "").strip()
    t = re.sub(r"\s+", "", t)
    return t


def _is_valid_school_item(title: str, category: str, level: str) -> bool:
    t = _clean_title(title)
    if not t or len(t) < 4 or len(t) > 28:
        return False
    if any(w in t for w in BAD_TITLE_WORDS):
        return False
    cat = str(category or "")
    if any(w in cat for w in BAD_CAT_WORDS):
        return False
    # 괄호 안 부속 표기 제거 후 학교급 접미사 검증
    base = re.sub(r"\([^)]*\)", "", t)
    if level == "초등학교":
        return bool(re.match(r"^[가-힣A-Za-z0-9·]+초등학교$", base))
    if level == "중학교":
        return bool(re.match(r"^[가-힣A-Za-z0-9·]+중학교$", base))
    if level == "고등학교":
        return bool(re.match(r"^[가-힣A-Za-z0-9·]+고등학교$", base))
    return False


def _norm_school_name(name: str) -> str:
    s = _clean_title(name)
    s = re.sub(r"\([^)]*\)", "", s)
    s = re.sub(r"^(서울|인천|경기)", "", s)
    return s


def _fetch_vworld_schools_for_region(sido: str, sgg: str, level: str) -> List[Dict[str, Any]]:
    query = f"{sgg} {level}"
    out: List[Dict[str, Any]] = []
    sido_short = sido[:2]  # 서울, 인천, 경기
    sgg_first = sgg.split()[0]

    for page in range(1, 5):
        try:
            r = requests.get(
                "https://api.vworld.kr/req/search",
                params={
                    "service": "search",
                    "request": "search",
                    "version": "2.0",
                    "crs": "EPSG:4326",
                    "size": "100",
                    "page": str(page),
                    "query": query,
                    "type": "place",
                    "format": "json",
                    "key": VWORLD_KEY,
                },
                headers={"Referer": "https://ai-auction-experts.cloud"},
                timeout=8,
            )
            if r.status_code != 200:
                break
            resp = r.json().get("response") or {}
            if resp.get("status") != "OK":
                break
            items = resp.get("result", {}).get("items") or []
            if not items:
                break
            for it in items:
                title = str(it.get("title") or "").strip()
                cat = str(it.get("category") or "").strip()
                if not _is_valid_school_item(title, cat, level):
                    continue
                addr_obj = it.get("address") or {}
                road_addr = str(addr_obj.get("road") or "").strip()
                parcel_addr = str(addr_obj.get("parcel") or "").strip()
                full_addr = road_addr or parcel_addr
                # 수도권(서울/인천/경기) 외 타 지역 오탐 차단
                if full_addr and not (full_addr.startswith("서울") or full_addr.startswith("인천") or full_addr.startswith("경기")):
                    continue
                pt = it.get("point") or {}
                if not pt.get("x") or not pt.get("y"):
                    continue
                lat = round(float(pt["y"]), 6)
                lng = round(float(pt["x"]), 6)
                if not (36.85 <= lat <= 38.35 and 126.25 <= lng <= 127.95):
                    continue
                # 시도/시군구 파싱
                a_tokens = full_addr.split()
                r_sido = a_tokens[0] if len(a_tokens) >= 1 else sido
                r_sgg = a_tokens[1] if len(a_tokens) >= 2 else sgg_first
                out.append({
                    "school_level": level,
                    "name": _clean_title(title),
                    "sido": r_sido,
                    "sgg": r_sgg,
                    "road_address": road_addr,
                    "parcel_address": parcel_addr,
                    "address": road_addr or parcel_addr,
                    "lat": lat,
                    "lng": lng,
                    "special_hs_rate": 0.0,
                })
            cur_p = int(resp.get("page", {}).get("current", page) or page)
            tot_p = int(resp.get("page", {}).get("total", page) or page)
            if cur_p >= tot_p or len(items) < 100:
                break
        except Exception:
            break
    return out


def write_schools_excel(schools: List[Dict[str, Any]], excel_path: str = EXCEL_OUT) -> str:
    os.makedirs(os.path.dirname(excel_path), exist_ok=True)
    wb = openpyxl.Workbook()

    title_font = Font(name="맑은 고딕", size=12, bold=True, color="FFFFFF")
    title_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    hdr_font = Font(name="맑은 고딕", size=10, bold=True, color="FFFFFF")
    hdr_fill = PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid")
    body_font = Font(name="맑은 고딕", size=9.5)
    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    level_fills = {
        "초등학교": PatternFill(start_color="F0FDF4", end_color="F0FDF4", fill_type="solid"),
        "중학교": PatternFill(start_color="FFF1F2", end_color="FFF1F2", fill_type="solid"),
        "고등학교": PatternFill(start_color="EFF6FF", end_color="EFF6FF", fill_type="solid"),
    }

    headers = ["학교급", "학교명", "시도", "시군구", "도로명주소", "지번주소", "위도", "경도", "특목고진학률(%)", "교육환경보호구역"]
    widths = [11, 24, 14, 14, 38, 34, 12, 13, 14, 22]

    def _populate_sheet(ws, title_text: str, rows: List[Dict[str, Any]]):
        ws.merge_cells("A1:J1")
        ws["A1"] = title_text
        ws["A1"].font = title_font
        ws["A1"].fill = title_fill
        ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[1].height = 25

        ws.append(headers)
        for ci in range(1, len(headers) + 1):
            c = ws.cell(row=2, column=ci)
            c.font = hdr_font
            c.fill = hdr_fill
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = border
        ws.row_dimensions[2].height = 21

        for s in rows:
            lv = s["school_level"]
            rf = level_fills.get(lv)
            rate_val = float(s.get("special_hs_rate") or 0.0)
            ws.append([
                lv,
                s["name"],
                s.get("sido", ""),
                s.get("sgg", ""),
                s.get("road_address", ""),
                s.get("parcel_address", ""),
                round(float(s["lat"]), 6),
                round(float(s["lng"]), 6),
                rate_val if lv == "중학교" and rate_val > 0 else "",
                "절대50m · 상대200m",
            ])
            rn = ws.max_row
            for ci in range(1, len(headers) + 1):
                c = ws.cell(row=rn, column=ci)
                c.font = body_font
                if rf:
                    c.fill = rf
                c.border = border
                if ci in (1, 7, 8, 9, 10):
                    c.alignment = Alignment(horizontal="center", vertical="center")

        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
        ws.freeze_panes = "A3"

    ws_all = wb.active
    ws_all.title = "전체_초중고"
    _populate_sheet(ws_all, f"수도권(서울·경기·인천) 초·중·고등학교 위치·주소 마스터 (총 {len(schools):,}개교 · 교육환경보호구역 200m 판별용)", schools)

    for lv in ("초등학교", "중학교", "고등학교"):
        sub = [s for s in schools if s["school_level"] == lv]
        ws = wb.create_sheet(title=lv)
        _populate_sheet(ws, f"수도권 {lv} 위치·주소 마스터 ({len(sub):,}개교)", sub)

    try:
        wb.save(excel_path)
        return excel_path
    except PermissionError:
        alt = excel_path.replace(".xlsx", "_최신.xlsx")
        wb.save(alt)
        return alt


def apply_schools_snapshot(db_path: str, snapshot_obj: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if not os.path.exists(db_path):
        return {"status": "skipped"}
    if snapshot_obj is None:
        with open(SNAPSHOT_PATH, "r", encoding="utf-8") as f:
            snapshot_obj = json.load(f)

    conn = sqlite3.connect(db_path, timeout=30)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS schools (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            school_level TEXT NOT NULL,
            name TEXT NOT NULL,
            sido TEXT DEFAULT '',
            sgg TEXT DEFAULT '',
            road_address TEXT DEFAULT '',
            parcel_address TEXT DEFAULT '',
            address TEXT DEFAULT '',
            lat REAL NOT NULL,
            lng REAL NOT NULL,
            special_hs_rate REAL DEFAULT 0.0
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_schools_level_lat_lng ON schools(school_level, lat, lng)")
    cur.execute("DELETE FROM schools")

    rows = snapshot_obj.get("schools") or []
    cur.executemany(
        """
        INSERT INTO schools (school_level, name, sido, sgg, road_address, parcel_address, address, lat, lng, special_hs_rate)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                s["school_level"], s["name"], s.get("sido", ""), s.get("sgg", ""),
                s.get("road_address", ""), s.get("parcel_address", ""), s.get("address", ""),
                float(s["lat"]), float(s["lng"]), float(s.get("special_hs_rate") or 0.0),
            )
            for s in rows
        ],
    )
    conn.commit()
    counts = dict(cur.execute("SELECT school_level, COUNT(*) FROM schools GROUP BY school_level").fetchall())
    conn.close()
    return {"total": sum(counts.values()), "by_level": counts}


def run_build():
    # 1. 기존 DB middle_schools (특목고진학률 포함) 시드 로드
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    db_middles = [dict(r) for r in conn.execute("SELECT name, address, lat, lng, special_hs_rate FROM middle_schools").fetchall()]
    conn.close()

    ms_rate_map: Dict[str, float] = {}
    all_raw: List[Dict[str, Any]] = []
    for m in db_middles:
        nm = _clean_title(m["name"])
        if not nm or not m["lat"] or not m["lng"]:
            continue
        addr = str(m["address"] or "").strip()
        toks = addr.split()
        sido = toks[0] if len(toks) >= 1 else ""
        sgg = toks[1] if len(toks) >= 2 else ""
        rate = float(m["special_hs_rate"] or 0.0)
        if rate > 0:
            ms_rate_map[_norm_school_name(nm)] = rate
        all_raw.append({
            "school_level": "중학교",
            "name": nm,
            "sido": sido,
            "sgg": sgg,
            "road_address": "",
            "parcel_address": addr,
            "address": addr,
            "lat": round(float(m["lat"]), 6),
            "lng": round(float(m["lng"]), 6),
            "special_hs_rate": rate,
        })

    # 2. V-World Place Search 병렬 조회 (수도권 77개 권역 × 초·중·고)
    tasks = [(sido, sgg, lv) for sido, sgg in METRO_REGIONS for lv in ("초등학교", "중학교", "고등학교")]
    print(f"[VWorld] Querying {len(tasks)} region x level tasks with 8 threads...")
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(_fetch_vworld_schools_for_region, sd, sg, lv) for sd, sg, lv in tasks]
        for fut in as_completed(futs):
            try:
                all_raw.extend(fut.result())
            except Exception:
                pass
    print(f"[VWorld] Raw collected: {len(all_raw)} items in {time.time()-t0:.1f}s")

    # 3. 중복 제거 (학교급 + 정규화 학교명 + 근접 거리 1.5km 기준) 및 주소·진학률 병합
    dedup: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for item in all_raw:
        lv = item["school_level"]
        nk = _norm_school_name(item["name"])
        if lv == "중학교" and item["special_hs_rate"] <= 0 and nk in ms_rate_map:
            item["special_hs_rate"] = ms_rate_map[nk]
        key = (lv, nk)
        bucket = dedup.setdefault(key, [])
        merged = False
        for ex_it in bucket:
            if abs(ex_it["lat"] - item["lat"]) < 0.015 and abs(ex_it["lng"] - item["lng"]) < 0.018:
                # 도로명·지번 주소 및 진학률 보강 병합
                if not ex_it["road_address"] and item["road_address"]:
                    ex_it["road_address"] = item["road_address"]
                if not ex_it["parcel_address"] and item["parcel_address"]:
                    ex_it["parcel_address"] = item["parcel_address"]
                if ex_it["road_address"]:
                    ex_it["address"] = ex_it["road_address"]
                elif not ex_it["address"] and item["address"]:
                    ex_it["address"] = item["address"]
                if item["special_hs_rate"] > ex_it["special_hs_rate"]:
                    ex_it["special_hs_rate"] = item["special_hs_rate"]
                # 서울/인천/경기 정식 시군구 보강
                if len(item["sido"]) > len(ex_it["sido"]):
                    ex_it["sido"] = item["sido"]
                if not ex_it["sgg"] and item["sgg"]:
                    ex_it["sgg"] = item["sgg"]
                # 정식 명칭(예: 서울풍성초등학교) 우선
                if len(item["name"]) > len(ex_it["name"]) and not "(" in item["name"]:
                    ex_it["name"] = item["name"]
                merged = True
                break
        if not merged:
            bucket.append(item)

    final_schools = [it for bucket in dedup.values() for it in bucket]
    level_order = {"초등학교": 0, "중학교": 1, "고등학교": 2}
    final_schools.sort(key=lambda x: (level_order.get(x["school_level"], 9), x["sido"], x["sgg"], x["name"]))

    cnt_by_lv = {}
    for s in final_schools:
        cnt_by_lv[s["school_level"]] = cnt_by_lv.get(s["school_level"], 0) + 1
    print(f"[DEDUP FINAL] Total={len(final_schools)} | {cnt_by_lv}")

    # 4. 엑셀 파일 저장
    saved_excel = write_schools_excel(final_schools, EXCEL_OUT)
    print(f"[EXCEL] Saved {saved_excel} ({os.path.getsize(saved_excel)/1024:.1f} KB)")

    # 5. 스냅샷 JSON 저장 + DB 적재
    snap = {"updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"), "schools": final_schools}
    with open(SNAPSHOT_PATH, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False)
    print(f"[SNAPSHOT] Saved {SNAPSHOT_PATH} ({os.path.getsize(SNAPSHOT_PATH)/1024:.1f} KB)")

    print("[PRIMARY DB]", apply_schools_snapshot(DB_PATH, snap))
    if os.path.exists(ALT_DB_PATH):
        print("[ALT DB]", apply_schools_snapshot(ALT_DB_PATH, snap))


if __name__ == "__main__":
    if "--apply-snapshot" in sys.argv:
        print("[APPLY SCHOOLS SNAPSHOT]", apply_schools_snapshot(DB_PATH))
    else:
        run_build()
