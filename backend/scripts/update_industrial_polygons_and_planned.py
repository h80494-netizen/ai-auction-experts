import os
import json
import math
import zipfile
import tempfile
import sqlite3
import geopandas as gpd
import shapely
from shapely.geometry import box

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "data", "map_data.db")
ZIP_PATH = os.path.join( os.path.dirname(BASE_DIR), "data", "산업단지", "전국산업단지.zip")
REF_JSON = r"C:\Users\llll\Documents\두인경매\온비드크롤링\weekly_reference_data.json"

# 주요 반도체 클러스터 및 신규 국가·일반·도시첨단 산업단지 예정지역 폴리곤 정의
PLANNED_INDUSTRIAL_CLUSTERS = [
    {
        "name": "[국가산단 예정] 용인 첨단시스템반도체 클러스터 국가산업단지 (이동·남사읍 삼성전자)",
        "min_lat": 37.1371, "max_lat": 37.1654, "min_lng": 127.1797, "max_lng": 127.2269,
        "match_existing_id": 747,
    },
    {
        "name": "[일반산단 조성/예정] 용인 반도체클러스터 일반산업단지 (원삼면 SK하이닉스)",
        "min_lat": 37.1557, "max_lat": 37.1854, "min_lng": 127.3302, "max_lng": 127.3756,
        "match_existing_id": 751,
    },
    {
        "name": "[일반산단 조성/예정] 용인 죽능일반산업단지 (원삼면 SK하이닉스 협력단지)",
        "min_lat": 37.1321, "max_lat": 37.1355, "min_lng": 127.3028, "max_lng": 127.3071,
        "match_existing_id": 724,
    },
    {
        "name": "[소부장 특화단지지정/예정] 안성 동신 일반산업단지 (반도체 소부장 특화단지)",
        "min_lat": 37.0320, "max_lat": 37.0515, "min_lng": 127.2950, "max_lng": 127.3210,
    },
    {
        "name": "[도시첨단 예정] 경기용인 플랫폼시티 도시첨단산업단지 (보정·마북)",
        "min_lat": 37.2895, "max_lat": 37.3035, "min_lng": 127.0920, "max_lng": 127.1105,
        "match_existing_id": 740,
    },
    {
        "name": "[도시첨단 예정] 광명시흥 테크노밸리 도시첨단·일반산업단지",
        "min_lat": 37.4110, "max_lat": 37.4310, "min_lng": 126.8360, "max_lng": 126.8580,
    },
    {
        "name": "[도시첨단 예정] 고양 일산테크노밸리 도시첨단산업단지",
        "min_lat": 37.6580, "max_lat": 37.6730, "min_lng": 126.7260, "max_lng": 126.7450,
    },
    {
        "name": "[도시첨단 예정] 인천 계양테크노밸리 도시첨단산업단지",
        "min_lat": 37.5530, "max_lat": 37.5710, "min_lng": 126.7490, "max_lng": 126.7690,
    },
    {
        "name": "[도시첨단 예정] 성남 제3판교(금토) 테크노밸리 도시첨단산업단지",
        "min_lat": 37.4125, "max_lat": 37.4255, "min_lng": 127.0790, "max_lng": 127.0970,
    },
    {
        "name": "[도시첨단 예정] 남양주 왕숙 도시첨단산업단지",
        "min_lat": 37.6490, "max_lat": 37.6650, "min_lng": 127.1630, "max_lng": 127.1840,
    },
    {
        "name": "[도시첨단 예정] 부천 대장 제1·2 도시첨단산업단지",
        "min_lat": 37.5355, "max_lat": 37.5495, "min_lng": 126.7760, "max_lng": 126.7970,
    },
    {
        "name": "[일반산단 예정] 파주 메디컬클러스터·운정테크노밸리 산업단지",
        "min_lat": 37.7090, "max_lat": 37.7240, "min_lng": 126.7160, "max_lng": 126.7370,
    },
    {
        "name": "[국가산단 예정] 천안 미래모빌리티 국가산업단지 (성환 종축장 부지)",
        "min_lat": 36.9160, "max_lat": 36.9440, "min_lng": 127.1060, "max_lng": 127.1440,
    },
    {
        "name": "[국가산단 예정] 홍성 내포신도시 미래신산업 국가산업단지",
        "min_lat": 36.6660, "max_lat": 36.6870, "min_lng": 126.6860, "max_lng": 126.7140,
    },
    {
        "name": "[국가산단 예정] 강릉 천연물 바이오 국가산업단지",
        "min_lat": 37.7060, "max_lat": 37.7270, "min_lng": 128.8660, "max_lng": 128.8940,
    },
    {
        "name": "[국가산단 예정] 광주 미래차 국가산업단지 (빛그린산단 연계)",
        "min_lat": 35.1660, "max_lat": 35.1910, "min_lng": 126.6610, "max_lng": 126.6940,
    },
]


def main():
    ref_parks = []
    if os.path.exists(REF_JSON):
        with open(REF_JSON, "r", encoding="utf-8") as f:
            ref_parks = json.load(f).get("industrial_parks") or []

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    # industrial_complexes 포인트 목록도 보조 매칭용으로 로드
    db_pts = []
    try:
        for r_nm, r_lat, r_lng in cur.execute("SELECT name, lat, lng FROM industrial_complexes WHERE name IS NOT NULL").fetchall():
            if r_nm and r_lat and r_lng and not str(r_nm).startswith("202"):
                db_pts.append((str(r_nm).strip(), float(r_lat), float(r_lng)))
    except Exception:
        pass

    # 1. 전국산업단지.zip 원본 속성(A8, A9, A6)을 읽어 industrial_polygons의 name 복원
    shp_names = []
    if os.path.exists(ZIP_PATH):
        with tempfile.TemporaryDirectory() as tmp:
            with zipfile.ZipFile(ZIP_PATH, "r") as z:
                z.extractall(tmp)
            shp_files = [os.path.join(tmp, f) for f in os.listdir(tmp) if f.endswith(".shp")]
            if shp_files:
                gdf = gpd.read_file(shp_files[0], encoding="cp949")
                for idx, row in gdf.iterrows():
                    if row.geometry is None or row.geometry.is_empty:
                        continue
                    a8 = str(row.get("A8") or "").strip() if row.get("A8") is not None else ""
                    a9 = str(row.get("A9") or "").strip() if row.get("A9") is not None else ""
                    a6 = str(row.get("A6") or "일반산업단지").strip() if row.get("A6") is not None else "일반산업단지"
                    if a8 in ("None", "nan"):
                        a8 = ""
                    if a9 in ("None", "nan"):
                        a9 = ""
                    best_name = a9 or a8
                    shp_names.append((best_name, a6))

    rows = cur.execute("SELECT id, name, min_lat, max_lat, min_lng, max_lng FROM industrial_polygons ORDER BY id ASC").fetchall()
    print(f"Loaded {len(rows)} existing rows from industrial_polygons (shp_names={len(shp_names)})")

    override_by_id = {
        c["match_existing_id"]: c["name"]
        for c in PLANNED_INDUSTRIAL_CLUSTERS
        if c.get("match_existing_id")
    }

    updated_cnt = 0
    for idx, (pid, old_name, min_lat, max_lat, min_lng, max_lng) in enumerate(rows):
        c_lat = (min_lat + max_lat) / 2.0
        c_lng = (min_lng + max_lng) / 2.0

        if pid in override_by_id:
            new_name = override_by_id[pid]
        else:
            raw_nm, cat_nm = shp_names[idx] if idx < len(shp_names) else ("", "산업단지")
            if raw_nm:
                new_name = f"{raw_nm} ({cat_nm})" if (cat_nm and cat_nm not in raw_nm) else raw_nm
            else:
                # 반경 3km 내 가장 가까운 산단명 매칭
                best_d = 999999.0
                best_p = ""
                for p in ref_parks:
                    d = math.hypot((c_lat - p["lat"]) * 111000, (c_lng - p["lng"]) * 88800)
                    if d < best_d:
                        best_d = d
                        best_p = p["name"]
                if best_d > 3000:
                    for nm_db, la_db, ln_db in db_pts:
                        d = math.hypot((c_lat - la_db) * 111000, (c_lng - ln_db) * 88800)
                        if d < best_d:
                            best_d = d
                            best_p = nm_db
                if best_p and best_d <= 3500:
                    new_name = f"{best_p} ({cat_nm})" if (cat_nm and cat_nm not in best_p) else best_p
                else:
                    new_name = cat_nm or "일반산업단지"

        if new_name != old_name:
            cur.execute("UPDATE industrial_polygons SET name = ? WHERE id = ?", (new_name, pid))
            updated_cnt += 1

    print(f"Updated {updated_cnt} polygon names in industrial_polygons.")

    # 2. 신규 산업단지 예정지역(기존 폴리곤에 없는 예정지) 추가
    added_planned = 0
    for pc in PLANNED_INDUSTRIAL_CLUSTERS:
        if pc.get("match_existing_id"):
            # industrial_complexes 포인트 테이블에도 중심점 추가
            c_lat = (pc["min_lat"] + pc["max_lat"]) / 2.0
            c_lng = (pc["min_lng"] + pc["max_lng"]) / 2.0
            exists_pt = cur.execute("SELECT 1 FROM industrial_complexes WHERE name = ?", (pc["name"],)).fetchone()
            if not exists_pt:
                cur.execute("INSERT INTO industrial_complexes (name, lat, lng) VALUES (?, ?, ?)", (pc["name"], c_lat, c_lng))
            continue

        exists = cur.execute("SELECT id FROM industrial_polygons WHERE name = ?", (pc["name"],)).fetchone()
        if exists:
            continue

        geom = box(pc["min_lng"], pc["min_lat"], pc["max_lng"], pc["max_lat"])
        buf_geom = box(pc["min_lng"] - 0.009, pc["min_lat"] - 0.009, pc["max_lng"] + 0.009, pc["max_lat"] + 0.009)
        geom_json = shapely.to_geojson(geom)
        buf_json = shapely.to_geojson(buf_geom)

        cur.execute(
            """
            INSERT INTO industrial_polygons (name, polygon_geojson, buffer_geojson, min_lat, max_lat, min_lng, max_lng)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (pc["name"], geom_json, buf_json, pc["min_lat"], pc["max_lat"], pc["min_lng"], pc["max_lng"]),
        )
        c_lat = (pc["min_lat"] + pc["max_lat"]) / 2.0
        c_lng = (pc["min_lng"] + pc["max_lng"]) / 2.0
        cur.execute("INSERT INTO industrial_complexes (name, lat, lng) VALUES (?, ?, ?)", (pc["name"], c_lat, c_lng))
        added_planned += 1

    conn.commit()
    conn.close()
    print(f"Added {added_planned} new planned industrial complex polygons.")


if __name__ == "__main__":
    main()
