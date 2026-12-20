# -*- coding: utf-8 -*-
"""
V-World 연속지적도(LP_PA_CBND_BUBUN) + 토지임야목록(ned/data/ladfrlList)
서울 포함 수도권 개인소유 미불용지 후보(지목: 도·천·구, 소유구분: 01 개인) 정기 배치 수집기.

특징:
  1) SQLite WAL + unpaid_land_sync_cells 체크포인트로 중단 시 100% 이어받기(Resume) 지원
  2) V-World 502/503 일시 장애 시 지수 백오프 대기 후 자동 재시도 (중단/손상 없음)
  3) --refresh-days N 옵션으로 정기 크론 재실행 시 기존 필지 소유권 변동(국·공유지 전환 시 자동 삭제) 반영

사용법:
  python3 backend/scripts/sync_unpaid_land_vworld.py --scope capital
  python3 backend/scripts/sync_unpaid_land_vworld.py --scope seoul --max-cells 100
  python3 backend/scripts/sync_unpaid_land_vworld.py --scope capital --refresh-days 30
"""
import argparse
import json
import os
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

DB_PATH = os.path.join(BACKEND_DIR, "data", "map_data.db")

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(BACKEND_DIR, ".env"), override=False)
except Exception:
    pass

VWORLD_KEY = (os.environ.get("VWORLD_API_KEY") or "").strip()
VWORLD_DOMAIN = (os.environ.get("VWORLD_DOMAIN") or "ai-auction-experts.cloud").strip()
if not VWORLD_KEY:
    try:
        from vworld_land_service import VWORLD_API_KEY as _K, VWORLD_DOMAIN as _D
        VWORLD_KEY = (_K or "").strip()
        VWORLD_DOMAIN = (_D or VWORLD_DOMAIN).strip()
    except Exception:
        pass

# 우선순위별 수도권 권역 바운딩 박스 (이름, min_lat, max_lat, min_lng, max_lng)
SEOUL_ZONES = [
    ("서울_강남서초송파강동", 37.455, 37.565, 126.980, 127.180),
    ("서울_도심용산성동마포영등포", 37.495, 37.595, 126.875, 127.065),
    ("서울_동북권(노도강성북중랑동대문)", 37.575, 37.695, 127.000, 127.120),
    ("서울_서북권(은평서대문마포)", 37.555, 37.655, 126.865, 126.980),
    ("서울_서남권(강서양천구로금천관악동작)", 37.445, 37.575, 126.785, 126.980),
]

GYEONGGI_INCHEON_ZONES = [
    ("경기_성남분당판교하남", 37.345, 37.565, 127.075, 127.245),
    ("경기_구리남양주왕숙별내", 37.575, 37.695, 127.110, 127.320),
    ("경기_과천안양의왕군포광명", 37.325, 37.485, 126.825, 127.025),
    ("경기_수원용인기흥수지화성동탄", 37.185, 37.350, 126.945, 127.145),
    ("경기_고양일산덕양의정부", 37.610, 37.765, 126.730, 127.105),
    ("경기_부천김포시흥안산", 37.295, 37.655, 126.665, 126.875),
    ("인천_송도연수남동부평계양서구", 37.365, 37.605, 126.605, 126.765),
]

LAT_STEP = 0.014  # 약 1.55km
LNG_STEP = 0.018  # 약 1.60km


def ensure_tables(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA busy_timeout=15000")
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS unpaid_land_parcels (
            pnu TEXT PRIMARY KEY,
            sido TEXT,
            sigungu TEXT,
            dong TEXT,
            addr TEXT,
            jibun TEXT,
            jimok_char TEXT,
            jimok_name TEXT,
            posesn_code TEXT,
            posesn_name TEXT,
            area_sqm REAL,
            area_py REAL,
            jiga INTEGER,
            share_cnt INTEGER,
            lat REAL,
            lng REAL,
            geojson TEXT,
            updated_at TEXT
        )
        """
    )
    cur.execute("CREATE INDEX IF NOT EXISTS idx_unpaid_lat_lng ON unpaid_land_parcels(lat, lng)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_unpaid_jimok_lat_lng ON unpaid_land_parcels(jimok_char, lat, lng)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_unpaid_sigungu ON unpaid_land_parcels(sido, sigungu, dong)")
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS unpaid_land_owner_cache (
            pnu TEXT PRIMARY KEY,
            posesn_code TEXT,
            posesn_name TEXT,
            jimok_name TEXT,
            area_sqm REAL,
            share_cnt INTEGER,
            updated_at TEXT
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS unpaid_land_sync_cells (
            cell_key TEXT PRIMARY KEY,
            region_name TEXT,
            status TEXT,
            scanned_cnt INTEGER DEFAULT 0,
            personal_found INTEGER DEFAULT 0,
            updated_at TEXT
        )
        """
    )
    conn.commit()


def extract_centroid(geom: dict):
    if not isinstance(geom, dict):
        return None, None
    gt = geom.get("type")
    coords = geom.get("coordinates") or []
    ring = None
    if gt == "Polygon" and coords and isinstance(coords[0], list):
        ring = coords[0]
    elif gt == "MultiPolygon" and coords and coords[0] and isinstance(coords[0][0], list):
        ring = coords[0][0]
    elif gt == "Point" and len(coords) >= 2:
        return float(coords[1]), float(coords[0])
    if not ring:
        return None, None
    pts = [p for p in ring if isinstance(p, (list, tuple)) and len(p) >= 2]
    if not pts:
        return None, None
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    return round(sum(float(p[1]) for p in pts) / len(pts), 7), round(sum(float(p[0]) for p in pts) / len(pts), 7)


def parse_addr_parts(addr: str):
    toks = [t for t in str(addr or "").strip().split() if t]
    if not toks:
        return "", "", ""
    sido = toks[0]
    sigungu = toks[1] if len(toks) > 1 else ""
    dong = ""
    if len(toks) > 2:
        if toks[2].endswith("구") and not sigungu.endswith("구"):
            sigungu = f"{sigungu} {toks[2]}"
            dong = toks[3] if len(toks) > 3 else ""
        else:
            dong = toks[2]
    return sido, sigungu, dong


def build_grid_cells(scope: str):
    zones = list(SEOUL_ZONES)
    if scope != "seoul":
        zones.extend(GYEONGGI_INCHEON_ZONES)
    cells = []
    seen = set()
    for region_name, min_lat, max_lat, min_lng, max_lng in zones:
        lat = min_lat
        while lat < max_lat:
            lng = min_lng
            while lng < max_lng:
                y1, y2 = round(lat, 5), round(min(lat + LAT_STEP, max_lat), 5)
                x1, x2 = round(lng, 5), round(min(lng + LNG_STEP, max_lng), 5)
                ck = f"{y1:.4f},{x1:.4f},{y2:.4f},{x2:.4f}"
                if ck not in seen:
                    seen.add(ck)
                    cells.append((ck, region_name, y1, y2, x1, x2))
                lng += LNG_STEP
            lat += LAT_STEP
    return cells


def fetch_cadastral_for_cell(y1, y2, x1, x2, jimoks=("도", "천", "구")):
    all_feats = []
    had_502 = False
    for jc in jimoks:
        bbox_str = f"{x1:.6f},{y1:.6f},{x2:.6f},{y2:.6f}"
        attr_q = urllib.parse.quote(f"jibun:like:%{jc}")
        u = (
            f"https://api.vworld.kr/req/data?service=data&request=GetFeature&data=LP_PA_CBND_BUBUN"
            f"&key={urllib.parse.quote(VWORLD_KEY)}&domain={urllib.parse.quote(VWORLD_DOMAIN)}"
            f"&format=json&size=200&geomFilter=BOX({bbox_str})&attrFilter={attr_q}"
        )
        ok = False
        for att in range(3):
            try:
                rq = urllib.request.Request(u, headers={"Referer": f"https://{VWORLD_DOMAIN}", "User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(rq, timeout=14) as r:
                    dj = json.loads(r.read().decode("utf-8"))
                ro = dj.get("response") or {}
                st = ro.get("status")
                if st == "OK":
                    feats = ((ro.get("result") or {}).get("featureCollection") or {}).get("features") or []
                    all_feats.extend(feats)
                    ok = True
                    break
                if st == "NOT_FOUND":
                    ok = True
                    break
            except Exception as e:
                if "502" in str(e) or "503" in str(e) or "timed out" in str(e).lower():
                    had_502 = True
            time.sleep(1.5 * (att + 1))
        if not ok:
            return None, True
    return all_feats, had_502


def fetch_owner_single(pnu_code: str):
    u = (
        f"https://api.vworld.kr/ned/data/ladfrlList?key={urllib.parse.quote(VWORLD_KEY)}"
        f"&domain={urllib.parse.quote(VWORLD_DOMAIN)}&pnu={pnu_code}&format=json&numOfRows=5&pageNo=1"
    )
    for att in range(3):
        try:
            rq = urllib.request.Request(u, headers={"Referer": f"https://{VWORLD_DOMAIN}", "User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(rq, timeout=10) as r:
                dj = json.loads(r.read().decode("utf-8"))
            items = ((dj.get("ladfrlVOList") or {}).get("ladfrlVOList")) or []
            if items and isinstance(items, list):
                it = items[0]
                return pnu_code, {
                    "pnu": pnu_code,
                    "posesn_code": str(it.get("posesnSeCode") or "").strip(),
                    "posesn_name": str(it.get("posesnSeCodeNm") or "").strip(),
                    "jimok_name": str(it.get("lndcgrCodeNm") or "").strip(),
                    "area_sqm": float(it.get("lndpclAr") or 0),
                    "share_cnt": int(it.get("cnrsPsnCo") or 0) if str(it.get("cnrsPsnCo") or "").isdigit() else 0,
                }
            return pnu_code, None
        except Exception:
            time.sleep(0.8 * (att + 1))
    return pnu_code, None


def run_sync(scope: str = "capital", max_cells: int = 0, refresh_days: int = 30, workers: int = 6):
    if not VWORLD_KEY:
        print("[ERROR] VWORLD_API_KEY not configured!")
        sys.exit(1)

    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    ensure_tables(conn)
    cur = conn.cursor()

    cells = build_grid_cells(scope)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cutoff_str = (datetime.now() - timedelta(days=refresh_days)).strftime("%Y-%m-%d %H:%M:%S")

    # Register all cells in sync_cells table (preserving completed status)
    for ck, rname, *_ in cells:
        cur.execute(
            "INSERT OR IGNORE INTO unpaid_land_sync_cells (cell_key, region_name, status, scanned_cnt, personal_found, updated_at) VALUES (?, ?, 'pending', 0, 0, '')",
            (ck, rname),
        )
    conn.commit()

    # Determine pending or stale cells
    pending = []
    for c in cells:
        ck = c[0]
        row = cur.execute("SELECT status, updated_at FROM unpaid_land_sync_cells WHERE cell_key=?", (ck,)).fetchone()
        if not row or row["status"] != "done" or (row["updated_at"] or "") < cutoff_str:
            pending.append(c)

    print(f"[UnpaidSync] scope={scope} | total_cells={len(cells)} | pending={len(pending)} | workers={workers}")
    if max_cells > 0:
        pending = pending[:max_cells]

    jimok_fallback = {"도": "도로", "천": "하천", "구": "구거"}
    consec_fail = 0
    processed = 0
    total_personal_added = 0

    for ck, rname, y1, y2, x1, x2 in pending:
        feats, had_502 = fetch_cadastral_for_cell(y1, y2, x1, x2)
        if feats is None:
            consec_fail += 1
            wait_sec = min(120, 15 * consec_fail)
            print(f"  [502/ERR] {rname} ({ck}) -> V-World 일시 장애, {wait_sec}초 대기 후 재개 (연속 {consec_fail}회)")
            cur.execute("UPDATE unpaid_land_sync_cells SET status='retry', updated_at=? WHERE cell_key=?", (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), ck))
            conn.commit()
            time.sleep(wait_sec)
            continue

        consec_fail = 0
        cands = []
        seen_pnu = set()
        for ft in feats:
            props = ft.get("properties") or {}
            pnu = str(props.get("pnu") or "").strip()
            jibun = str(props.get("jibun") or "").strip()
            if not pnu or pnu in seen_pnu or not jibun or not jibun.endswith(("도", "천", "구")):
                continue
            geom = ft.get("geometry") or {}
            clat, clng = extract_centroid(geom)
            if clat is None or clng is None:
                continue
            seen_pnu.add(pnu)
            jiga_raw = str(props.get("jiga") or "").strip()
            cands.append({
                "pnu": pnu,
                "jibun": jibun,
                "jimok_char": jibun[-1],
                "addr": str(props.get("addr") or "").strip(),
                "jiga": int(float(jiga_raw)) if jiga_raw.replace(".", "", 1).isdigit() else 0,
                "lat": clat,
                "lng": clng,
                "geojson": geom,
            })

        personal_in_cell = 0
        if cands:
            cache_map = {}
            pnu_list = [c["pnu"] for c in cands]
            ph = ",".join("?" for _ in pnu_list)
            for row in cur.execute(f"SELECT * FROM unpaid_land_owner_cache WHERE pnu IN ({ph}) AND updated_at >= ?", pnu_list + [cutoff_str]).fetchall():
                cache_map[row["pnu"]] = dict(row)

            missing = [p for p in pnu_list if p not in cache_map]
            ts_now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            fetched_owners = []
            if missing:
                # 네트워크 호출 중에는 DB 쓰기 트랜잭션을 절대 열지 않고 메모리로만 먼저 수집
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    for pnu_k, info in ex.map(fetch_owner_single, missing):
                        if info:
                            cache_map[pnu_k] = info
                            fetched_owners.append((pnu_k, info))
            if fetched_owners:
                cur.executemany(
                    """
                    INSERT OR REPLACE INTO unpaid_land_owner_cache
                    (pnu, posesn_code, posesn_name, jimok_name, area_sqm, share_cnt, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (pk, inf["posesn_code"], inf["posesn_name"], inf["jimok_name"], inf["area_sqm"], inf["share_cnt"], ts_now)
                        for pk, inf in fetched_owners
                    ],
                )

            for c in cands:
                ow = cache_map.get(c["pnu"])
                if not ow:
                    continue
                p_code = str(ow.get("posesn_code") or "").strip()
                p_name = str(ow.get("posesn_name") or "").strip()
                if p_code == "01" or p_name == "개인":
                    sido, sigungu, dong = parse_addr_parts(c["addr"])
                    area_sqm = round(float(ow.get("area_sqm") or 0), 2)
                    area_py = round(area_sqm / 3.305785, 2) if area_sqm > 0 else 0.0
                    cur.execute(
                        """
                        INSERT OR REPLACE INTO unpaid_land_parcels
                        (pnu, sido, sigungu, dong, addr, jibun, jimok_char, jimok_name,
                         posesn_code, posesn_name, area_sqm, area_py, jiga, share_cnt, lat, lng, geojson, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            c["pnu"], sido, sigungu, dong, c["addr"], c["jibun"], c["jimok_char"],
                            ow.get("jimok_name") or jimok_fallback.get(c["jimok_char"], c["jimok_char"]),
                            p_code or "01", p_name or "개인", area_sqm, area_py, c["jiga"],
                            int(ow.get("share_cnt") or 0), c["lat"], c["lng"],
                            json.dumps(c["geojson"], ensure_ascii=False), ts_now,
                        ),
                    )
                    personal_in_cell += 1
                else:
                    cur.execute("DELETE FROM unpaid_land_parcels WHERE pnu=?", (c["pnu"],))

        ts_done = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute(
            "UPDATE unpaid_land_sync_cells SET status='done', scanned_cnt=?, personal_found=?, updated_at=? WHERE cell_key=?",
            (len(cands), personal_in_cell, ts_done, ck),
        )
        conn.commit()
        processed += 1
        total_personal_added += personal_in_cell
        if processed % 5 == 0 or personal_in_cell > 0:
            db_cnt = cur.execute("SELECT COUNT(*) FROM unpaid_land_parcels").fetchone()[0]
            print(f"  [{processed}/{len(pending)}] {rname} ({ck}) | 도천구={len(cands)} -> 개인={personal_in_cell} | DB누적={db_cnt}", flush=True)
        time.sleep(0.4)

    db_final = cur.execute("SELECT COUNT(*) FROM unpaid_land_parcels").fetchone()[0]
    conn.close()
    print(f"[UnpaidSync] 완료: 처리셀={processed}, 금회발견={total_personal_added}, DB총누적={db_final}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", choices=["seoul", "capital"], default="capital")
    ap.add_argument("--max-cells", type=int, default=0)
    ap.add_argument("--refresh-days", type=int, default=30)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    run_sync(scope=args.scope, max_cells=args.max_cells, refresh_days=args.refresh_days, workers=args.workers)
