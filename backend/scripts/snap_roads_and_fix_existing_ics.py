# -*- coding: utf-8 -*-
"""
1) V-World Place Search API로 전국 주요 기존 고속도로 IC/JCT 실측 좌표 정밀 보정 및 누락 기존 IC 보강
2) 확장예정(27건) 및 기존(8건) 도로사업 노선의 지점(IC/JCT) 좌표 보정 + OSRM 실제 고속도로/국도 곡선 선형 스냅
3) 결과를 로컬 DB(backend/data/map_data.db, data/map_data.db), 마스터 엑셀, 그리고
   AWS 동기화용 스냅샷(backend/data/road_snapped_geoms_2026.json)에 저장
"""
import os
import re
import sys
import json
import math
import time
import sqlite3
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple
import requests

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PROJECT_ROOT = os.path.abspath(os.path.join(BACKEND_DIR, ".."))
sys.path.insert(0, BACKEND_DIR)

from highway_ic_manager import wgs84_to_epsg5186, ensure_highway_ic_table
from road_project_manager import DB_PATH, MASTER_EXCEL_PATH, write_master_excel, save_segments_to_db

SNAPSHOT_PATH = os.path.join(BACKEND_DIR, "data", "road_snapped_geoms_2026.json")
VWORLD_KEY = os.environ.get("VWORLD_API_KEY", "8E5DFFF6-C1E4-48F4-83C4-0A49E53D59DE")


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


_VWORLD_CACHE: Dict[str, Optional[Tuple[float, float, str, str]]] = {}


def vworld_lookup_ic(name: str, ref_lat: float, ref_lng: float, max_dist_km: float = 8.0) -> Optional[Tuple[float, float, str, str]]:
    """
    V-World Place Search API로 IC/JCT/분기점/나들목 실측 좌표 조회.
    ref_lat, ref_lng 기준 max_dist_km 이내에서 가장 정확한 IC/JCT/분기점/영업소 매칭 반환.
    """
    base = re.sub(r"\([^)]*\)", "", str(name or "")).strip()
    if not base:
        return None

    queries = []
    if base.endswith("JCT"):
        stem = base[:-3]
        queries.extend([f"{stem}분기점", f"{stem}JC", base])
    elif base.endswith("JC"):
        stem = base[:-2]
        queries.extend([f"{stem}분기점", base])
    elif base.endswith("IC"):
        stem = base[:-2]
        queries.extend([base, f"{stem}나들목", f"{stem}IC교차로"])
    else:
        queries.append(base)

    best: Optional[Tuple[float, float, float, str, str]] = None  # (score, lat, lng, title, addr)
    for q in queries:
        cache_key = f"{q}@{round(ref_lat, 2)},{round(ref_lng, 2)}"
        if cache_key in _VWORLD_CACHE:
            cached = _VWORLD_CACHE[cache_key]
            if cached:
                return cached
            continue
        try:
            resp = requests.get(
                "https://api.vworld.kr/req/search",
                params={
                    "service": "search",
                    "request": "search",
                    "version": "2.0",
                    "crs": "EPSG:4326",
                    "size": "8",
                    "page": "1",
                    "query": q,
                    "type": "place",
                    "format": "json",
                    "key": VWORLD_KEY,
                },
                headers={"Referer": "https://ai-auction-experts.cloud"},
                timeout=6,
            )
            if resp.status_code != 200:
                continue
            items = resp.json().get("response", {}).get("result", {}).get("items", []) or []
            for it in items:
                title = str(it.get("title") or "").strip()
                cat = str(it.get("category") or "").strip()
                pt = it.get("point") or {}
                if not pt.get("x") or not pt.get("y"):
                    continue
                lat = float(pt["y"])
                lng = float(pt["x"])
                d = haversine_km(ref_lat, ref_lng, lat, lng)
                if d > max_dist_km:
                    continue
                # 버스정류장/주차장/식당/주유소 등 제외 우선순위 점수
                t_low = title.lower()
                is_bad = any(b in title for b in ("주차장", "주유소", "식당", "모텔", "호텔", "카페", "편의점", "마트", "아파트", "빌라", "부동산", "공인중개", "학교", "병원", "교회", "휴게소", "미정차", "버스", "정류장"))
                is_exact_ic = (
                    title == q
                    or title.replace(" ", "") == base
                    or ("분기점" in title and ("JCT" in base or "JC" in base))
                    or ("나들목" in title and "IC" in base)
                    or ("IC" in title and not is_bad)
                    or ("JC" in title and not is_bad)
                    or ("영업소" in title and not is_bad)
                )
                if is_bad and not ("영업소" in title or "미정차" in title):
                    continue
                # 낮은 점수일수록 우수
                penalty = 0.0
                if title.replace(" ", "") in (q, base, base.replace("JCT", "분기점"), base.replace("IC", "나들목")):
                    penalty -= 5.0
                elif is_exact_ic:
                    penalty -= 2.0
                if "교통" in cat or "도로" in cat or "IC" in cat or "JC" in cat:
                    penalty -= 1.5
                if "버스" in title or "정류장" in title or "미정차" in title:
                    penalty += 3.0
                score = d + penalty
                addr = str((it.get("address") or {}).get("parcel") or (it.get("address") or {}).get("road") or "").strip()
                if best is None or score < best[0]:
                    best = (score, round(lat, 6), round(lng, 6), title, addr)
            if best and best[0] < 1.5:
                res = (best[1], best[2], best[3], best[4])
                _VWORLD_CACHE[cache_key] = res
                return res
        except Exception:
            continue
        time.sleep(0.05)

    if best:
        return (best[1], best[2], best[3], best[4])
    return None


def osrm_snap_route(points: List[Dict[str, Any]]) -> Optional[List[List[float]]]:
    """
    OSRM public driving router로 기존 고속도로/국도 실제 도로 선형(곡선 정점) 추출.
    """
    if len(points) < 2:
        return None
    coords_str = ";".join(f"{float(p['lng']):.6f},{float(p['lat']):.6f}" for p in points)
    url = f"https://router.project-osrm.org/route/v1/driving/{coords_str}"
    try:
        r = requests.get(
            url,
            params={
                "overview": "simplified",
                "geometries": "geojson",
                "continue_straight": "true",
            },
            timeout=12,
        )
        if r.status_code != 200:
            return None
        jd = r.json()
        routes = jd.get("routes") or []
        if not routes:
            return None
        geom_coords = routes[0].get("geometry", {}).get("coordinates") or []
        if len(geom_coords) < 2:
            return None
        # GeoJSON [lng, lat] -> Leaflet [lat, lng]
        snapped = [[round(float(c[1]), 6), round(float(c[0]), 6)] for c in geom_coords]
        # 이상 우회 검증: 직선 합계 대비 2.6배 초과 시 우회 오류로 간주해 스킵
        straight_km = sum(
            haversine_km(float(points[i]["lat"]), float(points[i]["lng"]), float(points[i + 1]["lat"]), float(points[i + 1]["lng"]))
            for i in range(len(points) - 1)
        )
        route_km = float(routes[0].get("distance") or 0) / 1000.0
        if straight_km > 1.0 and route_km > straight_km * 2.6 + 8.0:
            return None
        return snapped
    except Exception:
        return None


# 누락된 전국 핵심 기존 고속도로 IC/JCT (여주·중부내륙·영동·경부·중부·중앙·남해선 등)
EXTRA_EXISTING_ICS = [
    # 여주·이천·중부내륙선·영동선
    ("여주JCT", "여주분기점", "영동고속도로·중부내륙고속도로", "경기 여주시 가남읍 본두리", 37.232848, 127.586649),
    ("남여주IC", "남여주나들목", "중부내륙고속도로", "경기 여주시 상거동", 37.252794, 127.588056),
    ("서여주IC", "서여주나들목", "중부내륙고속도로", "경기 여주시 세종대왕면", 37.3115, 127.5515),
    ("북여주IC", "북여주나들목", "중부내륙고속도로", "경기 여주시 흥천면", 37.3585, 127.5150),
    ("감곡IC", "감곡나들목", "중부내륙고속도로", "충북 음성군 감곡면", 37.1280, 127.6480),
    ("충주JCT", "충주분기점", "중부내륙고속도로·평택제천선", "충북 충주시 노은면", 37.0350, 127.8480),
    ("충주IC", "충주나들목", "중부내륙고속도로", "충북 충주시 대소원면", 36.9750, 127.8550),
    ("괴산IC", "괴산나들목", "중부내륙고속도로", "충북 괴산군 장연면", 36.8420, 127.9550),
    ("연풍IC", "연풍나들목", "중부내륙고속도로", "충북 괴산군 연풍면", 36.7980, 127.9920),
    ("문경새재IC", "문경새재나들목", "중부내륙고속도로", "경북 문경시 마성면", 36.6880, 128.1150),
    ("점촌함창IC", "점촌함창나들목", "중부내륙고속도로", "경북 문경시 영순면", 36.5720, 128.1850),
    ("북상주IC", "북상주나들목", "중부내륙고속도로", "경북 상주시 사벌국면", 36.4620, 128.1980),
    ("낙동JCT", "낙동분기점", "중부내륙고속도로·당진영덕선", "경북 상주시 낙동면", 36.3750, 128.2680),
    ("선산IC", "선산나들목", "중부내륙고속도로", "경북 구미시 선산읍", 36.2480, 128.2580),
    ("김천JCT", "김천분기점", "경부고속도로·중부내륙선", "경북 김천시 아포읍", 36.1350, 128.1880),
    ("현풍JCT", "현풍분기점", "중부내륙고속도로·중부내륙지선", "대구 달성군 현풍읍", 35.6950, 128.4450),
    ("창녕JCT", "창녕분기점", "중부내륙고속도로·함양울산선", "경남 창녕군 대지면", 35.5520, 128.4780),
    ("영산IC", "영산나들목", "중부내륙고속도로", "경남 창녕군 영산면", 35.4480, 128.5180),
    ("칠원JCT", "칠원분기점", "남해고속도로·중부내륙선", "경남 함안군 칠원읍", 35.2920, 128.4980),
    # 경부선·중부선·중앙선·남해선 확장구간 기존 IC/JCT
    ("안성JCT", "안성분기점", "경부고속도로·평택제천선", "경기 안성시 원곡면", 37.0285, 127.1362),
    ("남사진위IC", "남사진위나들목", "경부고속도로", "경기 평택시 진위면", 37.1065, 127.0975),
    ("천안JCT", "천안분기점", "경부고속도로·논산천안선", "충남 천안시 동남구 목천읍", 36.7740, 127.1850),
    ("옥산JCT", "옥산분기점", "경부고속도로·당진청주선", "충북 청주시 흥덕구 옥산면", 36.6850, 127.3450),
    ("청주IC", "청주나들목", "경부고속도로", "충북 청주시 흥덕구 강내면", 36.6320, 127.3850),
    ("남이JCT", "남이분기점", "경부고속도로·중부고속도로", "충북 청주시 서원구 남이면", 36.5780, 127.4200),
    ("서청주IC", "서청주나들목", "중부고속도로", "충북 청주시 흥덕구 지동동", 36.6525, 127.4195),
    ("증평IC", "증평나들목", "중부고속도로", "충북 청주시 청원구 오창읍", 36.7480, 127.5050),
    ("진천IC", "진천나들목", "중부고속도로", "충북 진천군 진천읍", 36.8580, 127.4750),
    ("대소JCT", "대소분기점", "중부고속도로·평택제천선", "충북 음성군 대소면", 36.9685, 127.4620),
    ("일죽IC", "일죽나들목", "중부고속도로", "경기 안성시 일죽면", 37.0895, 127.4755),
    ("남이천IC", "남이천나들목", "중부고속도로", "경기 이천시 모가면", 37.1680, 127.4485),
    ("회덕JCT", "회덕분기점", "경부고속도로·호남지선", "대전 대덕구 신대동", 36.3930, 127.4340),
    ("대전IC", "대전나들목", "경부고속도로", "대전 대덕구 비래동", 36.3610, 127.4480),
    ("비룡JCT", "비룡분기점", "경부고속도로·통영대전선", "대전 동구 비룡동", 36.3220, 127.4750),
    ("왜관IC", "왜관나들목", "경부고속도로", "경북 칠곡군 왜관읍", 35.9980, 128.4150),
    ("칠곡물류IC", "칠곡물류나들목", "경부고속도로", "경북 칠곡군 지천면", 35.9580, 128.4880),
    ("북대구IC", "북대구나들목", "경부고속도로", "대구 북구 서변동", 35.9150, 128.5980),
    ("동대구JCT", "동대구분기점", "경부고속도로·중앙선", "대구 동구 율암동", 35.8850, 128.6980),
    ("양산IC", "양산나들목", "경부고속도로", "경남 양산시 유산동", 35.3450, 129.0480),
    ("통도사IC", "통도사나들목", "경부고속도로", "경남 양산시 하북면", 35.4850, 129.0950),
    ("진례JCT", "진례분기점", "남해고속도로·남해제3지선", "경남 김해시 진례면", 35.2680, 128.7250),
    ("진례IC", "진례나들목", "남해고속도로", "경남 김해시 진례면", 35.2580, 128.7680),
    ("동명동호JCT", "동명동호분기점", "중앙고속도로·대구외곽순환선", "경북 칠곡군 동명면", 35.9650, 128.5550),
    ("가산IC", "가산나들목", "중앙고속도로", "경북 칠곡군 가산면", 36.0780, 128.5620),
    ("군위JCT", "군위분기점", "중앙고속도로·상주영천선", "대구 군위군 효령면", 36.2250, 128.5750),
    ("문막IC", "문막나들목", "영동고속도로", "강원 원주시 문막읍", 37.3180, 127.8250),
    ("만종JCT", "만종분기점", "영동고속도로·중앙고속도로", "강원 원주시 호저면", 37.3520, 127.8820),
]


def _norm_ic_key(s: str) -> str:
    s = re.sub(r"\([^)]*\)", "", str(s or "")).strip()
    s = re.sub(r"\s+", "", s).lower()
    s = s.replace("분기점", "jct").replace("나들목", "ic")
    return s


def run_build_and_apply():
    ensure_highway_ic_table()
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    # ------------------------------------------------------------------
    # STEP A: 기존 IC (ic_type='기존') 누락 보강 + V-World 실측 좌표 정밀 보정
    # ------------------------------------------------------------------
    existing_rows = [dict(r) for r in cur.execute("SELECT * FROM highway_ic_locations WHERE ic_type='기존' ORDER BY id").fetchall()]
    existing_norm_map = {}
    for r in existing_rows:
        existing_norm_map[_norm_ic_key(r["ic_name"])] = r

    added_existing = 0
    for ic_name, tent_name, road_name, dong_name, ref_lat, ref_lng in EXTRA_EXISTING_ICS:
        nk = _norm_ic_key(ic_name)
        if nk in existing_norm_map:
            continue
        # V-World 실측 조회
        vw = vworld_lookup_ic(ic_name, ref_lat, ref_lng, max_dist_km=12.0)
        lat_f, lng_f = (vw[0], vw[1]) if vw else (ref_lat, ref_lng)
        x5, y5 = wgs84_to_epsg5186(lat_f, lng_f)
        cur.execute(
            """
            INSERT INTO highway_ic_locations (
                ic_name, tentative_name, road_name, ic_type, stage_detail,
                dong_name, sta_info, completion_year, lat, lng, x_5186, y_5186,
                ramp_geojson, notes, source, updated_at
            ) VALUES (?, ?, ?, '기존', '운영중', ?, '', '운영중', ?, ?, ?, ?, '', 'V-World 실측 보강', 'vworld_existing_sync', ?)
            """,
            (ic_name, tent_name, road_name, dong_name, lat_f, lng_f, x5, y5, now_str),
        )
        new_id = cur.lastrowid
        existing_norm_map[nk] = {"id": new_id, "ic_name": ic_name, "lat": lat_f, "lng": lng_f, "dong_name": dong_name, "road_name": road_name}
        added_existing += 1

    conn.commit()
    print(f"[STEP A-1] Added missing existing ICs: {added_existing}")

    # 기존 IC 전체 좌표 V-World 검증/보정 (150m~8km 오차 시 자동 보정)
    all_existing = [dict(r) for r in cur.execute("SELECT * FROM highway_ic_locations WHERE ic_type='기존' ORDER BY id").fetchall()]
    corrected_ics = 0
    ic_coord_lookup: Dict[str, Tuple[float, float]] = {}

    for r in all_existing:
        nm = str(r["ic_name"]).strip()
        old_lat, old_lng = float(r["lat"]), float(r["lng"])
        vw = vworld_lookup_ic(nm, old_lat, old_lng, max_dist_km=6.5)
        final_lat, final_lng = old_lat, old_lng
        if vw:
            d_km = haversine_km(old_lat, old_lng, vw[0], vw[1])
            if 0.12 <= d_km <= 6.5:
                final_lat, final_lng = vw[0], vw[1]
                x5, y5 = wgs84_to_epsg5186(final_lat, final_lng)
                cur.execute(
                    "UPDATE highway_ic_locations SET lat=?, lng=?, x_5186=?, y_5186=?, updated_at=? WHERE id=?",
                    (final_lat, final_lng, x5, y5, now_str, r["id"]),
                )
                corrected_ics += 1
                print(f"  [IC FIX] {nm}: ({old_lat:.5f},{old_lng:.5f}) -> ({final_lat:.5f},{final_lng:.5f}) [{d_km:.2f}km, {vw[2]}]")
        ic_coord_lookup[_norm_ic_key(nm)] = (final_lat, final_lng)

    conn.commit()
    print(f"[STEP A-2] Corrected existing IC coords via V-World: {corrected_ics} / {len(all_existing)}")

    # ------------------------------------------------------------------
    # STEP B: 확장예정(27건) & 기존(8건) 도로 노선 좌표 보정 + OSRM 실제 도로 선형 스냅
    # ------------------------------------------------------------------
    segs = [dict(r) for r in cur.execute("SELECT * FROM road_project_segments ORDER BY id").fetchall()]
    snapped_count = 0
    snapshot_roads = []

    for seg in segs:
        rtype = seg["road_type"] or "예정"
        pts = json.loads(seg.get("points_json") or "[]")
        coords = json.loads(seg.get("coordinates_json") or "[]")

        # 확장예정 & 기존 노선은 실제 도로 위를 따라가야 하므로 지점 좌표 보정 + OSRM 실제 도로 곡선 스냅!
        if rtype in ("확장예정", "기존") and len(pts) >= 2:
            for p in pts:
                pn = str(p.get("name") or "").strip()
                nk = _norm_ic_key(pn)
                if nk in ic_coord_lookup:
                    ilat, ilng = ic_coord_lookup[nk]
                    if haversine_km(float(p["lat"]), float(p["lng"]), ilat, ilng) <= 12.0:
                        p["lat"], p["lng"] = ilat, ilng
                else:
                    # IC/JCT 명칭이면 V-World 단건 보정 시도
                    if any(k in pn for k in ("IC", "JCT", "JC", "분기점", "나들목")):
                        vw = vworld_lookup_ic(pn, float(p["lat"]), float(p["lng"]), max_dist_km=6.0)
                        if vw:
                            p["lat"], p["lng"] = vw[0], vw[1]

            snapped = osrm_snap_route(pts)
            if snapped and len(snapped) >= 2:
                coords = snapped
                snapped_count += 1
                print(f"  [SNAP OK] ({rtype}) {seg['road_name']} -> {len(coords)} road vertices")
            else:
                coords = [[float(p["lat"]), float(p["lng"])] for p in pts]
                print(f"  [SNAP FALLBACK] ({rtype}) {seg['road_name']} -> {len(coords)} pts")

            cur.execute(
                "UPDATE road_project_segments SET coordinates_json=?, points_json=?, updated_at=? WHERE id=?",
                (json.dumps(coords), json.dumps(pts, ensure_ascii=False), now_str, seg["id"]),
            )
            seg["coordinates_json"] = json.dumps(coords)
            seg["points_json"] = json.dumps(pts, ensure_ascii=False)
            time.sleep(0.15)

        snapshot_roads.append({
            "project_name": seg["project_name"],
            "road_name": seg["road_name"],
            "road_type": rtype,
            "coordinates": json.loads(seg["coordinates_json"]),
            "points": json.loads(seg["points_json"]),
        })

    conn.commit()
    print(f"[STEP B] OSRM road geometry snapped: {snapped_count} segments")

    # 최신 기존 IC 목록 스냅샷 저장 (AWS 즉시 동기화용)
    final_existing_ics = [
        {
            "ic_name": r["ic_name"],
            "tentative_name": r["tentative_name"],
            "road_name": r["road_name"],
            "ic_type": r["ic_type"],
            "stage_detail": r["stage_detail"],
            "dong_name": r["dong_name"],
            "completion_year": r["completion_year"],
            "lat": float(r["lat"]),
            "lng": float(r["lng"]),
            "x_5186": float(r["x_5186"]),
            "y_5186": float(r["y_5186"]),
            "notes": r["notes"] or "",
            "source": r["source"] or "vworld_existing_sync",
        }
        for r in cur.execute("SELECT * FROM highway_ic_locations WHERE ic_type='기존' ORDER BY id").fetchall()
    ]
    conn.close()

    snapshot_obj = {
        "updated_at": now_str,
        "roads": snapshot_roads,
        "existing_ics": final_existing_ics,
    }
    with open(SNAPSHOT_PATH, "w", encoding="utf-8") as f:
        json.dump(snapshot_obj, f, ensure_ascii=False)
    print(f"[SNAPSHOT] Saved {SNAPSHOT_PATH} ({os.path.getsize(SNAPSHOT_PATH)/1024:.1f} KB, roads={len(snapshot_roads)}, existing_ics={len(final_existing_ics)})")

    # 보조 DB(data/map_data.db) 및 마스터 엑셀 동기화
    apply_snapshot_to_db(os.path.join(PROJECT_ROOT, "data", "map_data.db"), snapshot_obj)
    conn2 = sqlite3.connect(DB_PATH)
    conn2.row_factory = sqlite3.Row
    excel_rows = [
        {
            "project_name": r["project_name"],
            "road_name": r["road_name"],
            "section_name": r["section_name"],
            "road_type": r["road_type"],
            "stage": r["stage"],
            "target_year": r["target_year"],
            "color": r["color"],
            "summary": r["summary"],
            "points": json.loads(r["points_json"]),
        }
        for r in conn2.execute("SELECT * FROM road_project_segments ORDER BY id").fetchall()
    ]
    conn2.close()
    write_master_excel(excel_rows, MASTER_EXCEL_PATH)
    print("[OK] Master Excel & alt DB synced.")


def apply_snapshot_to_db(db_path: str, snapshot_obj: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """AWS 실서버 또는 보조 DB에 검증 완료된 스냅샷(실제 도로 선형 + 보정 기존 IC)을 초고속 반영."""
    if not os.path.exists(db_path):
        return {"status": "skipped", "reason": "db_not_found"}
    if snapshot_obj is None:
        with open(SNAPSHOT_PATH, "r", encoding="utf-8") as f:
            snapshot_obj = json.load(f)

    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    now_str = snapshot_obj.get("updated_at") or datetime.now().strftime("%Y-%m-%d %H:%M")

    # 1) road_project_segments 선형 & 지점 좌표 업데이트
    updated_roads = 0
    for rd in snapshot_obj.get("roads", []):
        cur.execute(
            """
            UPDATE road_project_segments
               SET coordinates_json=?, points_json=?, updated_at=?
             WHERE project_name=? AND road_name=? AND road_type=?
            """,
            (
                json.dumps(rd["coordinates"]),
                json.dumps(rd["points"], ensure_ascii=False),
                now_str,
                rd["project_name"],
                rd["road_name"],
                rd["road_type"],
            ),
        )
        updated_roads += cur.rowcount

    # 2) highway_ic_locations (기존 IC) 좌표 보정 및 누락 추가
    updated_ics = 0
    inserted_ics = 0
    has_ic_tbl = cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='highway_ic_locations'").fetchone()
    if has_ic_tbl:
        cur_rows = [dict(r) for r in cur.execute("SELECT id, ic_name FROM highway_ic_locations WHERE ic_type='기존'").fetchall()]
        norm_to_id = {_norm_ic_key(r["ic_name"]): r["id"] for r in cur_rows}
        for ic in snapshot_obj.get("existing_ics", []):
            nk = _norm_ic_key(ic["ic_name"])
            if nk in norm_to_id:
                cur.execute(
                    "UPDATE highway_ic_locations SET lat=?, lng=?, x_5186=?, y_5186=?, updated_at=? WHERE id=?",
                    (ic["lat"], ic["lng"], ic["x_5186"], ic["y_5186"], now_str, norm_to_id[nk]),
                )
                updated_ics += 1
            else:
                cur.execute(
                    """
                    INSERT INTO highway_ic_locations (
                        ic_name, tentative_name, road_name, ic_type, stage_detail,
                        dong_name, sta_info, completion_year, lat, lng, x_5186, y_5186,
                        ramp_geojson, notes, source, updated_at
                    ) VALUES (?, ?, ?, '기존', ?, ?, '', ?, ?, ?, ?, ?, '', ?, ?, ?)
                    """,
                    (
                        ic["ic_name"], ic["tentative_name"], ic["road_name"],
                        ic["stage_detail"], ic["dong_name"], ic["completion_year"],
                        ic["lat"], ic["lng"], ic["x_5186"], ic["y_5186"],
                        ic["notes"], ic["source"], now_str,
                    ),
                )
                inserted_ics += 1

    # 3) subway_lines 복복선·3복선 스냅 반영
    updated_subways = 0
    has_sub_tbl = cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='subway_lines'").fetchone()
    if has_sub_tbl:
        for sb in snapshot_obj.get("subway_snaps", []):
            cur.execute(
                "UPDATE subway_lines SET coordinates_json=? WHERE line=? AND status LIKE '%예정%'",
                (json.dumps(sb["coordinates"]), sb["line"]),
            )
            updated_subways += cur.rowcount

    conn.commit()
    conn.close()
    return {
        "updated_roads": updated_roads,
        "updated_existing_ics": updated_ics,
        "inserted_existing_ics": inserted_ics,
        "updated_subways": updated_subways,
    }


if __name__ == "__main__":
    if "--apply-snapshot" in sys.argv:
        res = apply_snapshot_to_db(DB_PATH)
        print("[APPLY SNAPSHOT]", res)
    else:
        run_build_and_apply()
