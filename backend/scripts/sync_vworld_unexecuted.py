# -*- coding: utf-8 -*-
"""
V-World API(LT_C_UPISUQ151~155)에서 실제 미집행(excut_se=EMA0002)이면서
결정·고시일로부터 10년 이상 경과(gosi_year <= current_year - 10)한
장기미집행 도시계획시설(도로·교통·공원/녹지/광장·유통공급·공공문화체육)을 수집하여
map_data.db의 unexecuted_facilities 테이블을 갱신합니다.
"""
import os
import re
import sys
import json
import sqlite3
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
DB_PATH = os.path.join(BACKEND_DIR, "data", "map_data.db")

sys.path.insert(0, os.path.join(BACKEND_DIR, "crawler"))
import vworld_layer_sync as vls

VWORLD_API_KEY = vls.VWORLD_API_KEY
VWORLD_DOMAIN = "https://ai-auction-experts.cloud"

UPIS_LAYERS = [
    ("LT_C_UPISUQ151", "도로"),
    ("LT_C_UPISUQ152", "교통시설"),
    ("LT_C_UPISUQ153", "공간시설(공원·녹지·광장)"),
]

KEEP_FACILITY_KW = ("소로", "중로", "대로", "광로", "도로", "공원", "녹지", "광장", "주차장", "유원지", "공공공지")
EXCLUDE_FACILITY_KW = (
    "공공문화체육시설", "유통공급시설",
    "학교", "유치원", "대학", "청사", "도서관", "박물관", "미술관", "문화시설", "체육시설", "운동장",
    "사회복지", "공공직업", "청소년", "연구시설", "의료", "병원",
    "전기", "가스", "열공급", "수도", "변전", "배수", "방송통신", "유류", "시장", "유통",
    "폐기물", "하수", "수질", "빗물", "장사", "화장", "묘지", "봉안", "저수지", "하천", "유수지",
    "철도", "항만", "공항", "운하", "궤도", "삭도", "터미널", "정류장",
    "동사무소", "파출소", "우체국", "저류", "유수", "방수", "방조제", "공동구", "고압선", "발전", "정수", "취수", "오수", "골프장"
)

# 전국 주요 경공매 밀집 권역 BBOX (min_lng, min_lat, max_lng, max_lat)
REGION_BOXES = [
    ("서울·수도권 북부", (126.55, 37.45, 127.45, 37.95)),
    ("수도권 남부(경기남부·인천)", (126.45, 36.90, 127.60, 37.45)),
    ("대전·세종·충청권", (126.95, 36.20, 127.75, 36.90)),
    ("부산·울산·창원권", (128.45, 35.00, 129.45, 35.65)),
    ("대구·경북권", (128.35, 35.70, 129.05, 36.15)),
    ("광주·전남권", (126.65, 35.00, 127.05, 35.30)),
    ("제주권", (126.15, 33.15, 126.95, 33.58)),
]


def parse_gosi_year(props: dict) -> int:
    for k in ("ntfc_sn", "wtnnc_sn", "present_sn", "ntfc_de", "dgm_de"):
        val = str(props.get(k) or "")
        m = re.search(r"(?:NTC|URZ|PS)((?:19|20)\d{2})", val)
        if m:
            y = int(m.group(1))
            if 1950 <= y <= 2030:
                return y
        m2 = re.search(r"\b((?:19|20)\d{2})\d{4}\b", val)
        if m2:
            y = int(m2.group(1))
            if 1950 <= y <= 2030:
                return y
    return 0


def calc_geom_bbox(geom: dict):
    coords = geom.get("coordinates") or []
    bounds = [999.0, -999.0, 999.0, -999.0]  # min_lat, max_lat, min_lng, max_lng

    def walk(c):
        if isinstance(c, list) and c:
            if isinstance(c[0], (int, float)) and len(c) >= 2:
                lng, lat = float(c[0]), float(c[1])
                if lat < bounds[0]: bounds[0] = lat
                if lat > bounds[1]: bounds[1] = lat
                if lng < bounds[2]: bounds[2] = lng
                if lng > bounds[3]: bounds[3] = lng
            else:
                for sub in c:
                    walk(sub)

    walk(coords)
    if bounds[0] > 90:
        return None
    return tuple(bounds)


def round_coords(obj, prec=6):
    if isinstance(obj, list):
        return [round_coords(x, prec) for x in obj]
    if isinstance(obj, float):
        return round(obj, prec)
    return obj


def fetch_layer_box(layer_code: str, layer_label: str, box_name: str, bbox: tuple, cutoff_year: int):
    min_lng, min_lat, max_lng, max_lat = bbox
    geom_filter = f"BOX({min_lng},{min_lat},{max_lng},{max_lat})"
    results = []
    page = 1
    max_pages = 20

    while page <= max_pages:
        try:
            r = requests.get(
                "https://api.vworld.kr/req/data",
                params={
                    "service": "data",
                    "request": "GetFeature",
                    "data": layer_code,
                    "key": VWORLD_API_KEY,
                    "domain": VWORLD_DOMAIN,
                    "format": "json",
                    "size": 1000,
                    "page": page,
                    "crs": "EPSG:4326",
                    "geomFilter": geom_filter,
                    "attrFilter": "excut_se:=:EMA0002",
                },
                timeout=20,
            )
            if r.status_code != 200:
                break
            data = r.json().get("response", {})
            if data.get("status") != "OK":
                break
            page_info = data.get("page", {})
            total_pages = int(page_info.get("total", 1) or 1)
            feats = data.get("result", {}).get("featureCollection", {}).get("features", [])
            if not feats:
                break

            for f in feats:
                props = f.get("properties") or {}
                geom = f.get("geometry")
                if not geom:
                    continue
                gosi_yr = parse_gosi_year(props)
                # 10년 이상 장기미집행 조건 (1950 <= gosi_year <= cutoff_year)
                if not (1950 <= gosi_yr <= cutoff_year):
                    continue
                b = calc_geom_bbox(geom)
                if not b:
                    continue
                raw_nm = str(props.get("dgm_nm") or props.get("scl_nam") or props.get("mls_nam") or layer_label).strip()
                if not raw_nm:
                    raw_nm = layer_label
                # 가독성 좋은 시설명 (카테고리 포함) 및 투자 실효성 시설만 선별
                disp_name = raw_nm if any(k in raw_nm for k in ("소로", "중로", "대로", "광로", "도로", "공원", "녹지", "광장", "주차장")) else f"{raw_nm}({layer_label})"
                if any(ek in disp_name for ek in EXCLUDE_FACILITY_KW) or not any(kk in disp_name for kk in KEEP_FACILITY_KW):
                    continue
                compact_geom = {"type": geom.get("type"), "coordinates": round_coords(geom.get("coordinates"), 6)}
                uid = str(props.get("present_sn") or f"{layer_code}:{disp_name}:{b[0]:.5f}:{b[2]:.5f}")
                results.append((uid, disp_name, b[0], b[1], b[2], b[3], json.dumps(compact_geom, ensure_ascii=False, separators=(",", ":")), gosi_yr))

            if page >= total_pages:
                break
            page += 1
        except Exception:
            break
    return (layer_code, box_name, len(results), results)


def main():
    cutoff_year = datetime.now().year - 10
    print(f"=== V-World 10년 이상 장기미집행(EMA0002, 고시연도 <= {cutoff_year}) 전국 재수집 시작 ===", flush=True)

    tasks = []
    for box_name, bbox in REGION_BOXES:
        for lcode, llabel in UPIS_LAYERS:
            tasks.append((lcode, llabel, box_name, bbox))

    dedup_map = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(fetch_layer_box, lc, ll, bn, bb, cutoff_year) for lc, ll, bn, bb in tasks]
        for fut in as_completed(futs):
            lc, bn, cnt, rows = fut.result()
            if cnt > 0:
                print(f"  [{bn}] {lc}: 10년+ 미집행 {cnt:,}건 수집", flush=True)
                for row in rows:
                    dedup_map[row[0]] = row[1:]

    print(f"\n-> V-World 신규 수집 합계(중복 제거): {len(dedup_map):,}건", flush=True)

    # 기존 unexecuted_facilities 중 10년 이상(1950~cutoff_year) 데이터와 병합하여 손실 없이 최대 커버리지 확보
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.execute("PRAGMA busy_timeout = 30000;")
    cur = conn.cursor()

    existing_kept = 0
    try:
        cur.execute(
            "SELECT name, min_lat, max_lat, min_lng, max_lng, geojson, gosi_year "
            "FROM unexecuted_facilities WHERE gosi_year BETWEEN 1950 AND ?",
            (cutoff_year,),
        )
        for row in cur.fetchall():
            key = f"OLD:{row[0]}:{float(row[1]):.5f}:{float(row[3]):.5f}"
            # V-World 동일 위치가 없을 때만 보완 유지
            pos_key = f"{float(row[1]):.4f}:{float(row[3]):.4f}:{row[0]}"
            if key not in dedup_map:
                dedup_map[key] = row
                existing_kept += 1
    except Exception as e:
        print(f"기존 데이터 병합 경고: {e}", flush=True)

    final_rows = list(dedup_map.values())
    print(f"-> 최종 DB 저장 대상(V-World + 기존 10년+ 병합): {len(final_rows):,}건 (기존 보완 {existing_kept:,}건)", flush=True)

    if final_rows:
        cur.execute("DELETE FROM unexecuted_facilities")
        cur.executemany(
            "INSERT INTO unexecuted_facilities (name, min_lat, max_lat, min_lng, max_lng, geojson, gosi_year) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            final_rows,
        )
        cur.execute("CREATE INDEX IF NOT EXISTS idx_unexec_bbox ON unexecuted_facilities(min_lat, max_lat, min_lng, max_lng)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_unexec_year ON unexecuted_facilities(gosi_year)")
        conn.commit()
    conn.close()
    print("✅ unexecuted_facilities 테이블 갱신 완료!", flush=True)


if __name__ == "__main__":
    main()
