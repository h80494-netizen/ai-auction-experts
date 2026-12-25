# -*- coding: utf-8 -*-
"""
중학교 우수학군 (특목고 진학률 10% 이상 중학교 소속 학군) 공식 영역 구축 스크립트
- 입력 1: data/중학교학군/특목고진학률.xlsx (시트: 특목고학군)
- 입력 2: data/중학교학군/중학교학군.xlsx (시트: 학군별지역)
- 입력 3: V-World 공식 중학교 학교군 경계 API (LT_C_DMSCH, 수도권 536개 학군 폴리곤)
- 출력:
  1) backend/data/map_data.db -> middle_schools.special_hs_rate 실데이터 갱신
  2) backend/data/map_data.db -> elite_school_districts 테이블 적재
  3) backend/data/elite_school_districts_10pct.json (AWS 즉시 동기화용 스냅샷)
"""
import os
import re
import sys
import json
import time
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd
import requests

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PROJECT_ROOT = os.path.abspath(os.path.join(BACKEND_DIR, ".."))
DB_PATH = os.path.join(BACKEND_DIR, "data", "map_data.db")
ALT_DB_PATH = os.path.join(PROJECT_ROOT, "data", "map_data.db")
RATE_EXCEL = os.path.join(PROJECT_ROOT, "data", "중학교학군", "특목고진학률.xlsx")
DIST_EXCEL = os.path.join(PROJECT_ROOT, "data", "중학교학군", "중학교학군.xlsx")
SNAPSHOT_PATH = os.path.join(BACKEND_DIR, "data", "elite_school_districts_10pct.json")
VWORLD_KEY = os.environ.get("VWORLD_API_KEY", "8E5DFFF6-C1E4-48F4-83C4-0A49E53D59DE")


def _norm_school(name: str) -> str:
    s = str(name or "").strip()
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"^(서울|인천|경기)", "", s)
    return s


def _norm_dist(name: str) -> str:
    s = str(name or "").strip()
    s = re.sub(r"[\s\-·]+", "", s)
    s = s.replace("학교군", "").replace("중학군", "").replace("학군", "").replace("구역", "")
    return s.lower()


SIDO_BOUNDS = {
    "서울": (37.41, 37.71, 126.76, 127.19),
    "인천": (37.00, 37.82, 124.55, 126.82),
    "경기": (36.85, 38.32, 126.35, 127.88),
}


def _extract_sido(text: str) -> str:
    s = str(text or "").strip()
    if not s:
        return ""
    if any(k in s for k in ("서울특별시", "서울시", "서울교육")) or s.startswith("서울"):
        return "서울"
    if any(k in s for k in ("인천광역시", "인천시", "인천교육")) or s.startswith("인천"):
        return "인천"
    if any(k in s for k in ("경기도", "경기교육")) or s.startswith("경기"):
        return "경기"
    return ""


def _extract_sgg(text: str) -> str:
    s = str(text or "").strip()
    m = re.search(r"(?:서울특별시|서울시|인천광역시|인천시|경기도|서울|인천|경기)\s+([가-힣]+(?:시|군|구))", s)
    if m:
        return m.group(1)
    m2 = re.search(r"([가-힣]{2,5}(?:시|군|구))", s)
    if m2 and not m2.group(1).endswith(("특별시", "광역시")):
        return m2.group(1)
    return ""


def _coord_in_sido(lat: float, lng: float, sido: str) -> bool:
    if not sido or sido not in SIDO_BOUNDS:
        return 33.0 <= lat <= 39.0 and 124.5 <= lng <= 131.0
    la1, la2, ln1, ln2 = SIDO_BOUNDS[sido]
    return la1 <= lat <= la2 and ln1 <= lng <= ln2


def _point_in_ring(lng: float, lat: float, ring: List[List[float]]) -> bool:
    inside = False
    n = len(ring)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (lng < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def point_in_geojson_geom(lng: float, lat: float, geom: Dict[str, Any]) -> bool:
    gtype = geom.get("type")
    coords = geom.get("coordinates") or []
    if gtype == "Polygon":
        if not coords:
            return False
        if not _point_in_ring(lng, lat, coords[0]):
            return False
        for hole in coords[1:]:
            if _point_in_ring(lng, lat, hole):
                return False
        return True
    if gtype == "MultiPolygon":
        for poly in coords:
            if not poly:
                continue
            if _point_in_ring(lng, lat, poly[0]):
                in_hole = any(_point_in_ring(lng, lat, h) for h in poly[1:])
                if not in_hole:
                    return True
    return False


def simplify_coords_precision(obj: Any, decimals: int = 5, stride: int = 1) -> Any:
    """GeoJSON 좌표를 소수점 5자리(~1m 정밀도)로 경량화하고, 매우 긴 링은 과도한 중복 정점을 간소화."""
    if isinstance(obj, list):
        if obj and isinstance(obj[0], (int, float)):
            return [round(float(obj[0]), decimals), round(float(obj[1]), decimals)]
        if obj and isinstance(obj[0], list) and obj[0] and isinstance(obj[0][0], (int, float)):
            # Ring of [lng, lat]
            n = len(obj)
            step = 1
            if n > 400:
                step = 3
            elif n > 180:
                step = 2
            if step == 1:
                return [[round(float(p[0]), decimals), round(float(p[1]), decimals)] for p in obj]
            reduced = [[round(float(obj[i][0]), decimals), round(float(obj[i][1]), decimals)] for i in range(0, n, step)]
            last = [round(float(obj[-1][0]), decimals), round(float(obj[-1][1]), decimals)]
            if reduced[-1] != last:
                reduced.append(last)
            return reduced
        return [simplify_coords_precision(x, decimals, stride) for x in obj]
    return obj


def vworld_geocode_school(name: str, addr: str = "") -> Optional[Tuple[float, float]]:
    sido = _extract_sido(addr) or _extract_sido(name)
    sgg = _extract_sgg(addr)
    queries = []
    if addr:
        queries.append(f"{addr} {name}".strip())
    if sido and sgg:
        queries.append(f"{sido} {sgg} {name}".strip())
    if sido:
        queries.append(f"{sido} {name}".strip())
    if addr:
        queries.append(addr)
    queries.append(name)

    for q in dict.fromkeys(q for q in queries if q):
        try:
            r = requests.get(
                "https://api.vworld.kr/req/search",
                params={
                    "service": "search", "request": "search", "version": "2.0",
                    "crs": "EPSG:4326", "size": "5", "page": "1",
                    "query": q, "type": "place", "format": "json",
                    "key": VWORLD_KEY,
                },
                headers={"Referer": "https://ai-auction-experts.cloud"},
                timeout=6,
            ).json()
            items = r.get("response", {}).get("result", {}).get("items") or []
            for it in items:
                pt = it.get("point") or {}
                item_addr = (it.get("address") or {}).get("road") or (it.get("address") or {}).get("parcel") or ""
                if sido and item_addr and _extract_sido(item_addr) and _extract_sido(item_addr) != sido:
                    continue
                if pt.get("x") and pt.get("y"):
                    lat, lng = float(pt["y"]), float(pt["x"])
                    if _coord_in_sido(lat, lng, sido):
                        return round(lat, 6), round(lng, 6)
        except Exception:
            pass
        time.sleep(0.05)
    return None


def fetch_vworld_middle_school_districts() -> List[Dict[str, Any]]:
    """V-World LT_C_DMSCH (공식 중학교 학교군 경계) 수도권 전체 페이징 조회."""
    features: List[Dict[str, Any]] = []
    seen_ids = set()
    for page in range(1, 15):
        r = requests.get(
            "https://api.vworld.kr/req/data",
            params={
                "service": "data",
                "request": "GetFeature",
                "data": "LT_C_DMSCH",
                "key": VWORLD_KEY,
                "domain": "ai-auction-experts.cloud",
                "geomFilter": "BOX(126.30,36.85,127.95,38.32)",
                "size": "100",
                "page": str(page),
                "format": "json",
            },
            headers={"Referer": "https://ai-auction-experts.cloud"},
            timeout=15,
        ).json()
        resp = r.get("response") or {}
        if resp.get("status") != "OK":
            break
        batch = resp.get("result", {}).get("featureCollection", {}).get("features") or []
        if not batch:
            break
        for f in batch:
            props = f.get("properties") or {}
            fid = str(props.get("hakgudo_id") or props.get("objectid") or "")
            if fid and fid in seen_ids:
                continue
            seen_ids.add(fid)
            features.append(f)
        cur_p = int(resp.get("page", {}).get("current", page) or page)
        tot_p = int(resp.get("page", {}).get("total", page) or page)
        if cur_p >= tot_p:
            break
        time.sleep(0.1)
    print(f"[VWorld LT_C_DMSCH] Fetched {len(features)} official middle school district polygons.")
    return features


def parse_excel_school_to_district() -> Dict[Tuple[str, str], str]:
    """중학교학군.xlsx (학군별지역 시트)에서 (시도, 중학교명) -> 공식 학군명 매핑 추출."""
    mapping: Dict[Tuple[str, str], str] = {}
    if not os.path.exists(DIST_EXCEL):
        return mapping
    df = pd.read_excel(DIST_EXCEL, sheet_name="학군별지역")
    for _, row in df.iterrows():
        region = str(row.iloc[0] or "").strip()
        group = str(row.iloc[1] or "").strip()
        if not group or group == "nan" or group == "학교 군별":
            continue
        sido = _extract_sido(region)
        if not sido:
            sido = "서울" if region == "서울" else ("인천" if region == "인천" else "경기")
        for ci in (2, 3, 4):
            val = str(row.iloc[ci] or "").strip()
            if not val or val == "nan":
                continue
            for tok in re.split(r"[\s,/\n]+", val):
                tok = re.sub(r"\([^)]*\)", "", tok).strip()
                if len(tok) < 2 or tok in ("남", "공학", "여"):
                    continue
                if not tok.endswith("중") and not tok.endswith("중학교"):
                    mapping[(sido, tok + "중학교")] = group
                    mapping[(sido, tok + "중")] = group
                mapping[(sido, tok)] = group
    return mapping


def run_build():
    # 1. 특목고진학률.xlsx 로드
    df_raw = pd.read_excel(RATE_EXCEL, sheet_name="특목고학군")
    headers = [str(h).strip() for h in df_raw.iloc[0]]
    df_r = df_raw.iloc[1:].copy()
    df_r.columns = headers
    df_r["비율_num"] = pd.to_numeric(df_r["비율"], errors="coerce")

    rate_records: List[Dict[str, Any]] = []
    rate_by_sido_norm: Dict[Tuple[str, str], float] = {}
    rate_by_sido_sgg_norm: Dict[Tuple[str, str, str], float] = {}
    elite_10_schools: List[Dict[str, Any]] = []

    for _, row in df_r.iterrows():
        nm = str(row.get("학교명") or "").strip()
        rv = row.get("비율_num")
        if not nm or nm == "nan" or pd.isna(rv):
            continue
        pct = round(float(rv) * 100.0 if float(rv) <= 1.0 else float(rv), 2)
        addr = str(row.get("주소") or "").strip()
        if addr == "nan":
            addr = ""
        sido = _extract_sido(addr) or _extract_sido(nm)
        sgg = _extract_sgg(addr)
        nk = _norm_school(nm)
        rate_records.append({"name": nm, "norm": nk, "sido": sido, "sgg": sgg, "rate": pct, "address": addr})
        if sido:
            rate_by_sido_norm[(sido, nk)] = pct
            if sgg:
                rate_by_sido_sgg_norm[(sido, sgg, nk)] = pct
        if pct >= 10.0:
            elite_10_schools.append({
                "name": nm,
                "norm": nk,
                "sido": sido,
                "sgg": sgg,
                "rate": pct,
                "address": addr,
            })

    print(f"[Excel] Total schools with rates={len(rate_records)}, >=10% elite middle schools={len(elite_10_schools)}")

    # 2. DB middle_schools.special_hs_rate 시·도 교차검증 갱신 + 오좌표 중복행 정리 + 10%↑ 학교 좌표 매칭
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # 기존 오좌표 행(주소 시도와 좌표 시도가 불일치하는 중복 삽입행 등) 정리
    all_ms = [dict(r) for r in cur.execute("SELECT id, name, address, lat, lng FROM middle_schools").fetchall()]
    bad_ids = []
    for r in all_ms:
        r_sido = _extract_sido(r["address"] or "") or _extract_sido(r["name"] or "")
        if r["lat"] and r["lng"] and r_sido and not _coord_in_sido(float(r["lat"]), float(r["lng"]), r_sido):
            bad_ids.append(r["id"])
    if bad_ids:
        cur.executemany("DELETE FROM middle_schools WHERE id = ?", [(i,) for i in bad_ids])
        print(f"[DB middle_schools] Removed {len(bad_ids)} cross-sido corrupted rows (e.g. wrong coords).")

    # 기존 진학률 초기화 후 (시도, 시군구, 학교명) 기준으로만 정확 매칭
    cur.execute("UPDATE middle_schools SET special_hs_rate = 0 WHERE special_hs_rate > 0")
    ms_rows = [dict(r) for r in cur.execute("SELECT id, name, address, lat, lng FROM middle_schools").fetchall()]
    db_candidates_by_sido_norm: Dict[Tuple[str, str], List[Tuple[float, float, str, str]]] = {}
    updated_ms = 0
    for r in ms_rows:
        nm = str(r["name"] or "").strip()
        addr = str(r["address"] or "").strip()
        nk = _norm_school(nm)
        r_sido = _extract_sido(addr) or _extract_sido(nm)
        r_sgg = _extract_sgg(addr)
        if r["lat"] and r["lng"] and r_sido and _coord_in_sido(float(r["lat"]), float(r["lng"]), r_sido):
            db_candidates_by_sido_norm.setdefault((r_sido, nk), []).append((float(r["lat"]), float(r["lng"]), addr, r_sgg))

        pct = None
        if r_sido and r_sgg:
            pct = rate_by_sido_sgg_norm.get((r_sido, r_sgg, nk))
        if pct is None and r_sido:
            pct = rate_by_sido_norm.get((r_sido, nk))
        if pct is not None:
            cur.execute("UPDATE middle_schools SET special_hs_rate = ? WHERE id = ?", (pct, r["id"]))
            updated_ms += 1

    # 10%↑ 중학교 좌표 매칭 (반드시 같은 시·도 + 가능하면 같은 시군구 우선; 없으면 V-World 시·도 검증 지오코딩)
    geocoded = 0
    for sc in elite_10_schools:
        cands = db_candidates_by_sido_norm.get((sc["sido"], sc["norm"]), [])
        hit = None
        if cands:
            if sc["sgg"]:
                for c in cands:
                    if c[3] == sc["sgg"] or sc["sgg"] in c[2]:
                        hit = c
                        break
            if hit is None:
                hit = cands[0]
        if hit:
            sc["lat"], sc["lng"] = hit[0], hit[1]
            if not sc["address"]:
                sc["address"] = hit[2]
        else:
            gc = vworld_geocode_school(sc["name"], sc["address"])
            if gc:
                sc["lat"], sc["lng"] = gc[0], gc[1]
                geocoded += 1
                cur.execute(
                    "INSERT INTO middle_schools (name, address, lat, lng, special_hs_rate) VALUES (?, ?, ?, ?, ?)",
                    (sc["name"], sc["address"], gc[0], gc[1], sc["rate"]),
                )
            else:
                sc["lat"], sc["lng"] = None, None

    conn.commit()
    with_coords = sum(1 for s in elite_10_schools if s["lat"] is not None)
    print(f"[DB middle_schools] Updated rates={updated_ms}, geocoded missing 10%+={geocoded}, 10%+ with coords={with_coords}/{len(elite_10_schools)}")

    # 3. V-World LT_C_DMSCH 공식 중학교 학교군 경계 수집 + 10%↑ 중학교 시·도 교차검증 매칭
    dmsch_feats = fetch_vworld_middle_school_districts()
    excel_sch_to_dist = parse_excel_school_to_district()

    # 각 공식 학군 폴리곤에 속하는 10%↑ 중학교 집계
    matched_districts: Dict[str, Dict[str, Any]] = {}

    for f in dmsch_feats:
        props = f.get("properties") or {}
        geom = f.get("geometry") or {}
        d_id = str(props.get("hakgudo_id") or props.get("objectid") or "")
        d_nm = str(props.get("hakgudo_nm") or "").strip()
        d_norm = _norm_dist(d_nm)
        sd_cd = str(props.get("sd_cd") or "")
        edu_up = str(props.get("edu_up_nm") or "").strip()
        edu_nm = str(props.get("edu_nm") or "").strip()
        dist_sido = _extract_sido(edu_up) or _extract_sido(edu_nm)

        schools_in_dist: List[Dict[str, Any]] = []
        seen_s = set()
        for sc in elite_10_schools:
            # 시·도 교차 오염 원천 차단 (서울 학교는 서울 학군만, 경기 학교는 경기 학군만, 인천은 인천만)
            if dist_sido and sc["sido"] and dist_sido != sc["sido"]:
                continue

            in_poly = False
            if sc["lat"] is not None and sc["lng"] is not None:
                in_poly = point_in_geojson_geom(sc["lng"], sc["lat"], geom)

            # 엑셀 학군명 보조 매칭도 반드시 동일 시·도 내에서만 허용
            ex_dist = (
                excel_sch_to_dist.get((sc["sido"], sc["name"]))
                or excel_sch_to_dist.get((sc["sido"], sc["norm"]))
                or excel_sch_to_dist.get((sc["sido"], sc["norm"].replace("중학교", "")))
            )
            name_match = bool(ex_dist and d_norm and _norm_dist(ex_dist) == d_norm)

            if (in_poly or name_match) and sc["name"] not in seen_s:
                seen_s.add(sc["name"])
                schools_in_dist.append({
                    "name": sc["name"],
                    "rate": sc["rate"],
                    "address": sc["address"],
                    "lat": sc["lat"],
                    "lng": sc["lng"],
                })

        if not schools_in_dist:
            continue

        schools_in_dist.sort(key=lambda x: x["rate"], reverse=True)
        max_rate = schools_in_dist[0]["rate"]
        avg_rate = round(sum(x["rate"] for x in schools_in_dist) / len(schools_in_dist), 2)
        tier = 30 if max_rate >= 30.0 else (20 if max_rate >= 20.0 else 10)

        # 경량화된 GeoJSON geometry
        clean_geom = {
            "type": geom.get("type"),
            "coordinates": simplify_coords_precision(geom.get("coordinates"), decimals=5),
        }

        matched_districts[d_id] = {
            "district_id": d_id,
            "district_name": d_nm,
            "edu_up_nm": edu_up,
            "edu_nm": edu_nm,
            "sd_cd": sd_cd,
            "max_rate": max_rate,
            "avg_rate": avg_rate,
            "elite_count": len(schools_in_dist),
            "tier": tier,
            "schools": schools_in_dist,
            "geometry": clean_geom,
        }

    records = sorted(matched_districts.values(), key=lambda x: (-x["max_rate"], -x["elite_count"], x["district_name"]))
    print(f"[MATCHED ELITE DISTRICTS] Total={len(records)} | 30%+={sum(1 for r in records if r['tier']==30)}, 20~30%={sum(1 for r in records if r['tier']==20)}, 10~20%={sum(1 for r in records if r['tier']==10)}")
    for r in records[:10]:
        print(f"  - {r['district_name']} ({r['edu_nm']}): max={r['max_rate']}%, count={r['elite_count']}, top={[s['name'] for s in r['schools'][:3]]}")

    # 4. DB 테이블 elite_school_districts 저장 + 스냅샷 저장 (시·도 포함 매칭용 메타데이터 포함)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    snapshot_obj = {
        "updated_at": now_str,
        "districts": records,
        "middle_school_rate_entries": [
            {
                "name": r["name"],
                "address": r["address"],
                "sido": _extract_sido(r["address"] or "") or _extract_sido(r["name"] or ""),
                "rate": float(r["special_hs_rate"]),
            }
            for r in cur.execute("SELECT name, address, special_hs_rate FROM middle_schools WHERE special_hs_rate > 0").fetchall()
        ],
        "extra_middle_schools": [
            {
                "name": s["name"],
                "address": s["address"],
                "sido": s["sido"],
                "lat": s["lat"],
                "lng": s["lng"],
                "special_hs_rate": s["rate"],
            }
            for s in elite_10_schools if s["lat"] is not None
        ],
    }
    conn.close()

    with open(SNAPSHOT_PATH, "w", encoding="utf-8") as f:
        json.dump(snapshot_obj, f, ensure_ascii=False)
    print(f"[SNAPSHOT] Saved {SNAPSHOT_PATH} ({os.path.getsize(SNAPSHOT_PATH)/1024:.1f} KB)")

    apply_elite_districts_snapshot(DB_PATH, snapshot_obj)
    if os.path.exists(ALT_DB_PATH):
        apply_elite_districts_snapshot(ALT_DB_PATH, snapshot_obj)


def apply_elite_districts_snapshot(db_path: str, snapshot_obj: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if not os.path.exists(db_path):
        return {"status": "skipped"}
    if snapshot_obj is None:
        with open(SNAPSHOT_PATH, "r", encoding="utf-8") as f:
            snapshot_obj = json.load(f)

    conn = sqlite3.connect(db_path, timeout=30)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS elite_school_districts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            district_id TEXT UNIQUE,
            district_name TEXT NOT NULL,
            edu_up_nm TEXT DEFAULT '',
            edu_nm TEXT DEFAULT '',
            sd_cd TEXT DEFAULT '',
            max_rate REAL DEFAULT 0,
            avg_rate REAL DEFAULT 0,
            elite_count INTEGER DEFAULT 0,
            tier INTEGER DEFAULT 10,
            schools_json TEXT DEFAULT '[]',
            geometry_json TEXT NOT NULL,
            updated_at TEXT DEFAULT ''
        )
    """)
    cur.execute("DELETE FROM elite_school_districts")
    now_str = snapshot_obj.get("updated_at") or datetime.now().strftime("%Y-%m-%d %H:%M")

    for rec in snapshot_obj.get("districts", []):
        cur.execute(
            """
            INSERT INTO elite_school_districts (
                district_id, district_name, edu_up_nm, edu_nm, sd_cd,
                max_rate, avg_rate, elite_count, tier, schools_json, geometry_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rec["district_id"], rec["district_name"], rec["edu_up_nm"], rec["edu_nm"], rec["sd_cd"],
                float(rec["max_rate"]), float(rec["avg_rate"]), int(rec["elite_count"]), int(rec["tier"]),
                json.dumps(rec["schools"], ensure_ascii=False),
                json.dumps(rec["geometry"]),
                now_str,
            ),
        )

    # middle_schools 오좌표 중복행 정리 + 시·도 일치 기반 special_hs_rate 동기화
    all_ms = cur.execute("SELECT id, name, address, lat, lng FROM middle_schools").fetchall()
    bad_ids = []
    for mid, mnm, maddr, mlat, mlng in all_ms:
        msido = _extract_sido(maddr or "") or _extract_sido(mnm or "")
        if mlat and mlng and msido and not _coord_in_sido(float(mlat), float(mlng), msido):
            bad_ids.append((mid,))
    if bad_ids:
        cur.executemany("DELETE FROM middle_schools WHERE id = ?", bad_ids)

    cur.execute("UPDATE middle_schools SET special_hs_rate = 0 WHERE special_hs_rate > 0")
    updated_rates = 0
    rate_entries = snapshot_obj.get("middle_school_rate_entries") or []
    if rate_entries:
        rate_by_sido_norm: Dict[Tuple[str, str], float] = {}
        for ent in rate_entries:
            esido = ent.get("sido") or _extract_sido(ent.get("address") or "") or _extract_sido(ent.get("name") or "")
            enk = _norm_school(ent.get("name") or "")
            if esido and enk:
                rate_by_sido_norm[(esido, enk)] = float(ent["rate"])
        for mid, mnm, maddr, mlat, mlng in cur.execute("SELECT id, name, address, lat, lng FROM middle_schools").fetchall():
            msido = _extract_sido(maddr or "") or _extract_sido(mnm or "")
            mnk = _norm_school(mnm or "")
            pct = rate_by_sido_norm.get((msido, mnk))
            if pct is not None:
                cur.execute("UPDATE middle_schools SET special_hs_rate = ? WHERE id = ?", (pct, mid))
                updated_rates += 1
    else:
        rates = snapshot_obj.get("middle_school_rates") or {}
        for nm, pct in rates.items():
            cur.execute("UPDATE middle_schools SET special_hs_rate = ? WHERE name = ?", (float(pct), nm))
            updated_rates += cur.rowcount

    inserted_extra = 0
    existing_sido_norms = {
        (_extract_sido(maddr or "") or _extract_sido(mnm or ""), _norm_school(mnm or ""))
        for mnm, maddr in cur.execute("SELECT name, address FROM middle_schools").fetchall()
    }
    for sc in snapshot_obj.get("extra_middle_schools") or []:
        if not sc.get("name") or sc.get("lat") is None or sc.get("lng") is None:
            continue
        ssido = sc.get("sido") or _extract_sido(sc.get("address") or "") or _extract_sido(sc.get("name") or "")
        snk = _norm_school(sc["name"])
        if (ssido, snk) not in existing_sido_norms:
            cur.execute(
                "INSERT INTO middle_schools (name, address, lat, lng, special_hs_rate) VALUES (?, ?, ?, ?, ?)",
                (sc["name"], sc.get("address") or "", float(sc["lat"]), float(sc["lng"]), float(sc.get("special_hs_rate") or 0)),
            )
            existing_sido_norms.add((ssido, snk))
            inserted_extra += 1

    conn.commit()
    cnt = cur.execute("SELECT COUNT(*) FROM elite_school_districts").fetchone()[0]
    conn.close()
    return {
        "elite_districts": cnt,
        "removed_bad_coord_schools": len(bad_ids),
        "updated_middle_school_rates": updated_rates,
        "inserted_extra_schools": inserted_extra,
    }


if __name__ == "__main__":
    if "--apply-snapshot" in sys.argv:
        print("[APPLY ELITE SNAPSHOT]", apply_elite_districts_snapshot(DB_PATH))
    else:
        run_build()
