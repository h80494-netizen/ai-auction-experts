# -*- coding: utf-8 -*-
"""
브이월드(vworld.kr) / 국가공간정보포털에서 무료 다운로드한
1) 연속지적도 SHP/GPKG (LSMD_CONT_LDREG)
2) 토지소유정보 CSV (AL_D160_* : PNU + 소유구분코드 '01'/'개인')
파일을 data/미불용지/ 폴더에서 읽어 PNU 조인 후
지목이 '도·천·구'이고 소유자가 '개인(01)'인 필지만 초고속으로 map_data.db(unpaid_land_parcels)에 일괄 적재하는 스크립트.

사용법:
  python backend/scripts/import_unpaid_land_bulk.py --dir data/미불용지
"""
import argparse
import csv
import glob
import json
import os
import sqlite3
import sys
from datetime import datetime

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
PROJECT_ROOT = os.path.abspath(os.path.join(BACKEND_DIR, ".."))
DB_PATH = os.path.join(BACKEND_DIR, "data", "map_data.db")

if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
from sync_unpaid_land_vworld import ensure_tables, parse_addr_parts


def load_personal_owner_csvs(folder: str):
    """data/미불용지/*.csv 에서 소유구분이 '01' 또는 '개인'인 PNU 맵을 생성."""
    owners = {}
    csv_files = glob.glob(os.path.join(folder, "**", "*.csv"), recursive=True)
    for fp in csv_files:
        for enc in ("utf-8-sig", "cp949", "euc-kr"):
            try:
                with open(fp, "r", encoding=enc, errors="strict") as f:
                    reader = csv.DictReader(f)
                    cols = reader.fieldnames or []
                    pnu_col = next((c for c in cols if "PNU" in c.upper() or "고유번호" in c), None)
                    own_col = next((c for c in cols if "소유구분" in c or "POSESN" in c.upper() or c.upper() in ("OWN_GBN", "A24")), None)
                    if not pnu_col or not own_col:
                        break
                    jimok_col = next((c for c in cols if "지목" in c or "LNDCGR" in c.upper()), None)
                    area_col = next((c for c in cols if "면적" in c or "LNDPCL" in c.upper()), None)
                    addr_col = next((c for c in cols if "소재지" in c or "법정동명" in c or "ADDR" in c.upper()), None)
                    cnt = 0
                    for row in reader:
                        ov = str(row.get(own_col) or "").strip()
                        if ov not in ("01", "1", "개인"):
                            continue
                        pnu = str(row.get(pnu_col) or "").strip()
                        if len(pnu) < 15:
                            continue
                        area_v = 0.0
                        if area_col:
                            try:
                                area_v = float(str(row.get(area_col) or "0").replace(",", ""))
                            except Exception:
                                area_v = 0.0
                        owners[pnu] = {
                            "posesn_code": "01",
                            "posesn_name": "개인",
                            "jimok_name": str(row.get(jimok_col) or "").strip() if jimok_col else "",
                            "area_sqm": area_sqm if (area_sqm := round(area_v, 2)) else 0.0,
                            "addr": str(row.get(addr_col) or "").strip() if addr_col else "",
                        }
                        cnt += 1
                    print(f"[CSV] {os.path.basename(fp)}: 개인 소유 PNU {cnt:,}건 로드")
                break
            except UnicodeDecodeError:
                continue
    return owners


def import_bulk(folder: str):
    if not os.path.isdir(folder):
        print(f"[안내] 폴더가 없습니다: {folder} (브이월드 연속지적도 SHP + 토지소유정보 CSV를 넣고 실행하세요)")
        return
    owners = load_personal_owner_csvs(folder)
    if not owners:
        print("[안내] 토지소유정보 CSV(개인 소유 PNU)가 발견되지 않았습니다.")
        return

    try:
        import geopandas as gpd
    except ImportError:
        print("[ERROR] geopandas 패키지가 필요합니다 (pip install geopandas).")
        return

    shp_files = glob.glob(os.path.join(folder, "**", "*.shp"), recursive=True) + glob.glob(os.path.join(folder, "**", "*.gpkg"), recursive=True)
    if not shp_files:
        print("[안내] 연속지적도 SHP/GPKG 파일이 발견되지 않았습니다.")
        return

    conn = sqlite3.connect(DB_PATH, timeout=20)
    ensure_tables(conn)
    cur = conn.cursor()
    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    jimok_fb = {"도": "도로", "천": "하천", "구": "구거"}
    total_inserted = 0

    for sf in shp_files:
        print(f"[SHP] 읽는 중: {os.path.basename(sf)}")
        gdf = gpd.read_file(sf)
        if gdf.crs and gdf.crs.to_epsg() != 4326:
            gdf = gdf.to_crs(epsg=4326)
        cols = list(gdf.columns)
        pnu_col = next((c for c in cols if "PNU" in c.upper()), None)
        jibun_col = next((c for c in cols if "JIBUN" in c.upper() or "지번" in c), None)
        if not pnu_col or not jibun_col:
            print(f"  [스킵] PNU/JIBUN 컬럼 없음: {cols[:10]}")
            continue
        batch = []
        for _, row in gdf.iterrows():
            pnu = str(row.get(pnu_col) or "").strip()
            jibun = str(row.get(jibun_col) or "").strip()
            if not pnu or pnu not in owners or not jibun or not jibun.endswith(("도", "천", "구")):
                continue
            geom = row.geometry
            if geom is None or geom.is_empty:
                continue
            c = geom.centroid
            ow = owners[pnu]
            addr = ow.get("addr") or ""
            sido, sigungu, dong = parse_addr_parts(addr)
            jc = jibun[-1]
            area_sqm = ow.get("area_sqm") or 0.0
            area_py = round(area_sqm / 3.305785, 2) if area_sqm > 0 else 0.0
            batch.append((
                pnu, sido, sigungu, dong, addr, jibun, jc,
                ow.get("jimok_name") or jimok_fb.get(jc, jc),
                "01", "개인", area_sqm, area_py, 0, 0,
                round(float(c.y), 7), round(float(c.x), 7),
                json.dumps(geom.__geo_interface__, ensure_ascii=False), now_iso,
            ))
            if len(batch) >= 2000:
                cur.executemany(
                    """INSERT OR REPLACE INTO unpaid_land_parcels
                    (pnu, sido, sigungu, dong, addr, jibun, jimok_char, jimok_name,
                     posesn_code, posesn_name, area_sqm, area_py, jiga, share_cnt, lat, lng, geojson, updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    batch,
                )
                conn.commit()
                total_inserted += len(batch)
                batch.clear()
        if batch:
            cur.executemany(
                """INSERT OR REPLACE INTO unpaid_land_parcels
                (pnu, sido, sigungu, dong, addr, jibun, jimok_char, jimok_name,
                 posesn_code, posesn_name, area_sqm, area_py, jiga, share_cnt, lat, lng, geojson, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                batch,
            )
            conn.commit()
            total_inserted += len(batch)

    db_cnt = cur.execute("SELECT COUNT(*) FROM unpaid_land_parcels").fetchone()[0]
    conn.close()
    print(f"[완료] 일괄 적재 {total_inserted:,}필지 / DB 총 누적 {db_cnt:,}필지")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(PROJECT_ROOT, "data", "미불용지"))
    args = ap.parse_args()
    import_bulk(args.dir)
