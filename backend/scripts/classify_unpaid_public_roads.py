#!/usr/bin/env python3
"""
미불용지 탐색(unpaid_land_parcels) 공도(법정도로·도시계획시설 도로·관리도로) vs 사도 초저메모리 스트리밍 판별기.

알고리즘(역방향 스트리밍 공간 조인):
  1) unpaid_land_parcels(약 4.5만 필지) 좌표만 경량 격자(parcel_grid, RAM < 10MB)에 적재
  2) planning_roads / unexecuted_facilities / road_widths / road_segments / road_project_segments / road_cache_segments를
     커서로 1행씩 스트리밍하며, 격자 내 필지가 있을 때만 JSON 파싱 & 정밀 폴리곤/선분 거리(m) 계산!
  -> RAM 25MB 이내, 실행시간 수 초 이내 (저사양 EC2에서도 OOM 제로!)

토지보상법상 미불용지 보상 대상 도로 요건:
  1) 국토계획법상 도시·군계획시설(도로): 대로·중로·소로 결정·고시
  2) 도로법상 법정도로: 고속국도·일반국도·특별시도·광역시도·지방도·시군구도
  3) 국가·지자체 사실상 점유·관리 도로: 현황개통도로·공식 도로명(~대로/~로) 부여 관리도로
  ※ 제외(사도의심): 위 공도·도시계획 근거가 없는 아파트 단지 내 도로, 건축허가용 사도, 맹지 진입로 등
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
import time
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple


GRID_STEP = 0.002  # ~220m spatial hash cell

ROAD_UNEXEC_KEYWORDS = ("도로", "대로", "중로", "소로", "광로", "국도", "지방도", "고속", "보행자전용도로", "교통광장")
LANDUSE_CONFIRMED_URBAN_ROAD = (
    "대로1류", "대로2류", "대로3류", "중로1류", "중로2류", "중로3류",
    "소로1류", "소로2류", "소로3류", "광로1류", "광로2류", "광로3류",
    "도시계획시설(도로)", "도시계획도로", "보행자전용도로", "일반도로", "자동차전용도로",
    "대로(", "중로(", "소로(", "광로(",
)
LANDUSE_CONFIRMED_STATUTORY_ROAD = (
    "고속국도", "일반국도", "지방도", "접도구역", "도로구역", "국가지원지방도",
    "특별시도", "광역시도", "시도", "군도", "구도", "고속도로", "국도(", "도로(",
)
LANDUSE_PRIVATE_CLUES = (
    "공동주택용지", "아파트지구", "주택건설사업", "택지개발지구", "도시개발구역", "지구단위계획구역",
)

ARTERIAL_HIGHWAY_TYPES = {
    "motorway", "trunk", "primary", "secondary", "tertiary",
    "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link",
}


def ensure_unpaid_public_road_columns(conn: sqlite3.Connection) -> None:
    """unpaid_land_parcels 테이블에 공도 판별 컬럼 및 인덱스를 안전하게 추가한다."""
    cur = conn.cursor()
    existing = {r[1] for r in cur.execute("PRAGMA table_info(unpaid_land_parcels)").fetchall()}
    additions = [
        ("road_public_status", "TEXT DEFAULT '미분류'"),
        ("road_public_grade", "TEXT DEFAULT ''"),
        ("road_public_basis", "TEXT DEFAULT ''"),
        ("road_public_score", "INTEGER DEFAULT 0"),
        ("land_use_json", "TEXT DEFAULT ''"),
        ("land_use_checked_at", "TEXT DEFAULT ''"),
    ]
    for col, col_def in additions:
        if col not in existing:
            cur.execute(f"ALTER TABLE unpaid_land_parcels ADD COLUMN {col} {col_def}")
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_unpaid_public_status ON unpaid_land_parcels(road_public_status, jimok_char, lat, lng)"
    )
    conn.commit()


def classify_from_land_use_zones(raw_zones: List[str], urban_facilities: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    V-World 토지이용계획속성(getLandUseAttr = 토지이음) 응답으로부터 공도 여부를 정밀 판정한다.
    """
    urban_hits: List[str] = []
    statutory_hits: List[str] = []
    private_clues: List[str] = []

    seen = set()
    for uf in (urban_facilities or []):
        nm = str(uf.get("name") or "").strip()
        st = str(uf.get("status") or "").strip()
        if not nm:
            continue
        label = f"{nm}({st})" if st and st not in nm else nm
        if any(k in nm for k in ("대로", "중로", "소로", "광로", "도로")):
            if label not in seen:
                seen.add(label)
                urban_hits.append(label)

    for z in (raw_zones or []):
        zn = str(z or "").strip()
        if not zn:
            continue
        if any(k in zn for k in LANDUSE_CONFIRMED_URBAN_ROAD) or (
            ("대로" in zn or "중로" in zn or "소로" in zn or "광로" in zn) and "지역" not in zn
        ):
            if zn not in seen:
                seen.add(zn)
                urban_hits.append(zn)
        elif any(k in zn for k in LANDUSE_CONFIRMED_STATUTORY_ROAD):
            if zn not in seen:
                seen.add(zn)
                statutory_hits.append(zn)
        elif any(k in zn for k in LANDUSE_PRIVATE_CLUES):
            if zn not in private_clues:
                private_clues.append(zn)

    if urban_hits and statutory_hits:
        return {
            "status": "공도확정",
            "grade": "도시계획·법정도로",
            "basis": f"토지이음 확인: {', '.join((urban_hits + statutory_hits)[:4])}",
            "score": 100,
            "urban_hits": urban_hits,
            "statutory_hits": statutory_hits,
            "private_clues": private_clues,
        }
    if urban_hits:
        return {
            "status": "공도확정",
            "grade": "도시계획도로",
            "basis": f"토지이음 도시계획시설: {', '.join(urban_hits[:3])}",
            "score": 95,
            "urban_hits": urban_hits,
            "statutory_hits": statutory_hits,
            "private_clues": private_clues,
        }
    if statutory_hits:
        return {
            "status": "공도확정",
            "grade": "법정도로",
            "basis": f"토지이음 법정도로/구역: {', '.join(statutory_hits[:3])}",
            "score": 95,
            "urban_hits": urban_hits,
            "statutory_hits": statutory_hits,
            "private_clues": private_clues,
        }

    clue_txt = f" ({', '.join(private_clues[:2])} 내 미지정 도로)" if private_clues else ""
    return {
        "status": "사도의심",
        "grade": "사도의심",
        "basis": f"토지이음 도로시설·법정구역 미해당{clue_txt}",
        "score": 10,
        "urban_hits": [],
        "statutory_hits": [],
        "private_clues": private_clues,
    }


def _grid_keys(min_lat: float, max_lat: float, min_lng: float, max_lng: float, pad: float = 0.0002) -> List[Tuple[int, int]]:
    y0 = int(math.floor((min_lat - pad) / GRID_STEP))
    y1 = int(math.floor((max_lat + pad) / GRID_STEP))
    x0 = int(math.floor((min_lng - pad) / GRID_STEP))
    x1 = int(math.floor((max_lng + pad) / GRID_STEP))
    if (y1 - y0) > 50 or (x1 - x0) > 50:
        return []
    out = []
    for gy in range(y0, y1 + 1):
        for gx in range(x0, x1 + 1):
            out.append((gy, gx))
    return out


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


def _dist_point_to_segment_m(lat: float, lng: float, lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    ky = 111320.0
    kx = 111320.0 * math.cos(math.radians(lat))
    dx1, dy1 = (lng1 - lng) * kx, (lat1 - lat) * ky
    dx2, dy2 = (lng2 - lng) * kx, (lat2 - lat) * ky
    vx, vy = dx2 - dx1, dy2 - dy1
    l2 = vx * vx + vy * vy
    if l2 <= 1e-6:
        return math.hypot(dx1, dy1)
    t = max(0.0, min(1.0, -(dx1 * vx + dy1 * vy) / l2))
    return math.hypot(dx1 + t * vx, dy1 + t * vy)


def _dist_point_to_polyline_m(lat: float, lng: float, pts: List[List[float]], lng_first: bool = True) -> float:
    best = 1e9
    if not pts:
        return best
    if len(pts) == 1:
        p = pts[0]
        p_lat, p_lng = (p[1], p[0]) if lng_first else (p[0], p[1])
        ky = 111320.0
        kx = 111320.0 * math.cos(math.radians(lat))
        return math.hypot((p_lng - lng) * kx, (p_lat - lat) * ky)
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        if lng_first:
            y1, x1, y2, x2 = a[1], a[0], b[1], b[0]
        else:
            y1, x1, y2, x2 = a[0], a[1], b[0], b[1]
        d = _dist_point_to_segment_m(lat, lng, y1, x1, y2, x2)
        if d < best:
            best = d
            if best <= 1.0:
                return best
    return best


def _extract_rings_and_lines(geojson_str: str) -> Tuple[List[List[List[float]]], List[List[List[float]]]]:
    rings: List[List[List[float]]] = []
    lines: List[List[List[float]]] = []
    if not geojson_str:
        return rings, lines
    try:
        obj = json.loads(geojson_str)
    except Exception:
        return rings, lines
    if not isinstance(obj, dict):
        return rings, lines
    geom = (obj.get("geometry") or {}) if obj.get("type") == "Feature" else obj
    gtype = geom.get("type")
    coords = geom.get("coordinates")
    if not coords:
        return rings, lines
    if gtype == "Polygon" and isinstance(coords[0], list):
        rings.append(coords[0])
    elif gtype == "MultiPolygon":
        for poly in coords:
            if poly and isinstance(poly[0], list):
                rings.append(poly[0])
    elif gtype == "LineString":
        lines.append(coords)
    elif gtype == "MultiLineString":
        for ln in coords:
            if ln:
                lines.append(ln)
    return rings, lines


def _dist_to_geom_m(lat: float, lng: float, rings: List[List[List[float]]], lines: List[List[List[float]]]) -> Tuple[bool, float]:
    for ring in rings:
        if _point_in_ring(lng, lat, ring):
            return True, 0.0
    best = 1e9
    for ring in rings:
        d = _dist_point_to_polyline_m(lat, lng, ring, lng_first=True)
        if d < best:
            best = d
    for ln in lines:
        d = _dist_point_to_polyline_m(lat, lng, ln, lng_first=True)
        if d < best:
            best = d
    return False, best


def _is_official_public_road_name(name: str) -> bool:
    nm = str(name or "").strip()
    if not nm or "도보" in nm or "산책" in nm or "공원" in nm or "단지" in nm:
        return False
    if re.search(r"(대로|로)(\s*\d*가?)?$", nm):
        return True
    if any(k in nm for k in ("고속도로", "고속국도", "국도", "지방도", "순환도로", "우회도로", "대로")):
        return True
    return False


def run_classification(db_path: str, preserve_land_use_verified: bool = True) -> Dict[str, Any]:
    t0 = time.time()
    conn = sqlite3.connect(db_path, timeout=30)
    conn.execute("PRAGMA busy_timeout=30000;")
    cur = conn.cursor()

    has_tbl = cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='unpaid_land_parcels'").fetchone()
    if not has_tbl:
        conn.close()
        return {"status": "skipped", "message": "unpaid_land_parcels 테이블 없음"}

    ensure_unpaid_public_road_columns(conn)
    tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

    # 1) 경량 필지 인덱스 구축 (좌표 + 상태만 RAM 보관: ~10MB 이내)
    parcels: List[Tuple[str, float, float, str]] = []  # (pnu, lat, lng, jimok_char)
    parcel_grid: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    # idx -> [status, grade, basis, score, locked]
    state: Dict[int, List[Any]] = {}

    rows = cur.execute(
        "SELECT pnu, lat, lng, jimok_char, land_use_checked_at, road_public_status, road_public_grade, road_public_basis, road_public_score "
        "FROM unpaid_land_parcels"
    ).fetchall()

    do_target_cnt = 0
    for pnu, lat, lng, jchar, lu_checked, old_st, old_gr, old_bs, old_sc in rows:
        idx = len(parcels)
        lat_f = float(lat or 0.0)
        lng_f = float(lng or 0.0)
        jc = str(jchar or "도")
        parcels.append((pnu, lat_f, lng_f, jc))

        if preserve_land_use_verified and lu_checked and old_st in ("공도확정", "사도의심"):
            state[idx] = [old_st, old_gr or "", old_bs or "", int(old_sc or 0), True]
            continue

        if jc != "도":
            lbl = "하천" if jc == "천" else ("구거" if jc == "구" else jc)
            state[idx] = ["하천·구거", f"공공용수({lbl})", f"지목 '{lbl}' 개인소유 미불용지 후보", 80, True]
            continue

        state[idx] = [
            "사도의심",
            "사도의심",
            "도시계획시설·법정도로·관리도로 DB 미매칭 (단지내·진입 사도 가능성 — 토지이음 확인 권장)",
            15,
            False,
        ]
        gy = int(math.floor(lat_f / GRID_STEP))
        gx = int(math.floor(lng_f / GRID_STEP))
        parcel_grid[(gy, gx)].append(idx)
        do_target_cnt += 1

    print(f"[공도 판별기] 필지 격자 구축 완료 ({time.time() - t0:.2f}s): 전체 {len(parcels):,}필지 (도 판별대상 {do_target_cnt:,}필지, 셀 {len(parcel_grid):,}개)", flush=True)

    def _upgrade(idx: int, new_status: str, new_grade: str, new_basis: str, new_score: int) -> None:
        st = state[idx]
        if st[4]:
            return
        if new_score > st[3]:
            st[0] = new_status
            st[1] = new_grade
            st[2] = new_basis
            st[3] = new_score
        elif new_score == st[3] and new_basis not in st[2] and len(st[2]) < 70:
            st[2] = f"{st[2]} · {new_basis}"

    def _candidate_parcels_in_bbox(mnla: float, mxla: float, mnln: float, mxln: float, pad: float = 0.00022) -> List[int]:
        cands: List[int] = []
        for k in _grid_keys(mnla, mxla, mnln, mxln, pad=pad):
            lst = parcel_grid.get(k)
            if lst:
                for idx in lst:
                    _, py, px, _ = parcels[idx]
                    if (mnla - pad) <= py <= (mxla + pad) and (mnln - pad) <= px <= (mxln + pad):
                        cands.append(idx)
        return cands

    # 2) 스트리밍 매칭 #1: unexecuted_facilities (장기미집행 도로시설 결정·고시)
    if "unexecuted_facilities" in tables:
        matched = 0
        for nm, gyear, mnla, mxla, mnln, mxln, gj in cur.execute(
            "SELECT name, gosi_year, min_lat, max_lat, min_lng, max_lng, geojson FROM unexecuted_facilities WHERE min_lat IS NOT NULL"
        ):
            nm_s = str(nm or "")
            if not any(k in nm_s for k in ROAD_UNEXEC_KEYWORDS):
                continue
            cands = _candidate_parcels_in_bbox(float(mnla), float(mxla), float(mnln), float(mxln))
            if not cands:
                continue
            rings, lines = _extract_rings_and_lines(gj or "")
            if not rings and not lines:
                continue
            yr_txt = f" {gyear}년 고시" if gyear else ""
            lbl = f"{nm_s}{yr_txt}".strip()
            for idx in cands:
                _, py, px, _ = parcels[idx]
                inside, d = _dist_to_geom_m(py, px, rings, lines)
                if inside or d <= 8.0:
                    _upgrade(idx, "공도확정", "도시계획도로", f"미집행 도시계획도로({lbl})", 98)
                    matched += 1
                elif d <= 16.0:
                    _upgrade(idx, "공도유력", "도시계획도로 인접", f"미집행 도로({lbl}) {d:.0f}m 인접", 75)
        print(f"  [1/6] unexecuted_facilities(도로) 완료 ({time.time() - t0:.2f}s, 확정매칭 {matched:,})", flush=True)

    # 3) 스트리밍 매칭 #2: planning_roads (도시·군계획시설 도로)
    if "planning_roads" in tables:
        matched = 0
        for nm, rcls, mnla, mxla, mnln, mxln, gj in cur.execute(
            "SELECT name, road_class, min_lat, max_lat, min_lng, max_lng, geojson FROM planning_roads WHERE min_lat IS NOT NULL"
        ):
            cands = _candidate_parcels_in_bbox(float(mnla), float(mxla), float(mnln), float(mxln))
            if not cands:
                continue
            rings, lines = _extract_rings_and_lines(gj or "")
            if not rings and not lines:
                continue
            lbl = str(rcls or nm or "도시계획도로")
            for idx in cands:
                _, py, px, _ = parcels[idx]
                inside, d = _dist_to_geom_m(py, px, rings, lines)
                if inside or d <= 8.0:
                    _upgrade(idx, "공도확정", "도시계획도로", f"도시계획시설({lbl})", 96)
                    matched += 1
                elif d <= 16.0:
                    _upgrade(idx, "공도유력", "도시계획도로 인접", f"도시계획시설({lbl}) {d:.0f}m 인접", 72)
        print(f"  [2/6] planning_roads 완료 ({time.time() - t0:.2f}s, 확정매칭 {matched:,})", flush=True)

    # 4) 스트리밍 매칭 #3: road_project_segments (고속·광역도로 노선)
    if "road_project_segments" in tables:
        pcols = {r[1] for r in cur.execute("PRAGMA table_info(road_project_segments)").fetchall()}
        if "coords_json" in pcols:
            nm_col = "name" if "name" in pcols else ("route_name" if "route_name" in pcols else "''")
            matched = 0
            for nm, cj in cur.execute(f"SELECT {nm_col}, coords_json FROM road_project_segments WHERE coords_json IS NOT NULL"):
                try:
                    pts = json.loads(cj)
                except Exception:
                    continue
                if not pts or not isinstance(pts[0], list):
                    continue
                polylines = pts if isinstance(pts[0][0], list) else [pts]
                for pl in polylines:
                    if len(pl) < 2:
                        continue
                    lng_first = bool(pl[0][0] > 90)
                    # 세그먼트 단위 체크
                    for i in range(len(pl) - 1):
                        y1, x1 = (pl[i][1], pl[i][0]) if lng_first else (pl[i][0], pl[i][1])
                        y2, x2 = (pl[i + 1][1], pl[i + 1][0]) if lng_first else (pl[i + 1][0], pl[i + 1][1])
                        cands = _candidate_parcels_in_bbox(min(y1, y2), max(y1, y2), min(x1, x2), max(x1, x2), pad=0.0003)
                        for idx in cands:
                            _, py, px, _ = parcels[idx]
                            d = _dist_point_to_segment_m(py, px, y1, x1, y2, x2)
                            if d <= 22.0:
                                _upgrade(idx, "공도확정", "법정도로", f"고속·광역도로({nm or '고속·광역도로'})", 95)
                                matched += 1
            print(f"  [3/6] road_project_segments 완료 ({time.time() - t0:.2f}s, 확정매칭 {matched:,})", flush=True)

    # 5) 스트리밍 매칭 #4: road_widths (도로명·폭원·현황개통도로)
    if "road_widths" in tables:
        matched = 0
        for rnm, rbt, rgrade, mnla, mxla, mnln, mxln, gj in cur.execute(
            "SELECT road_name, road_bt, road_grade, min_lat, max_lat, min_lng, max_lng, geojson FROM road_widths WHERE min_lat IS NOT NULL"
        ):
            cands = _candidate_parcels_in_bbox(float(mnla), float(mxla), float(mnln), float(mxln))
            if not cands:
                continue
            rings, lines = _extract_rings_and_lines(gj or "")
            if not rings and not lines:
                continue
            rbt_f = float(rbt or 0.0)
            rnm_s = str(rnm or "현황도로")
            rgr_s = str(rgrade or "")
            w_lbl = f"{rnm_s} 폭 {rbt_f:.1f}m" if rbt_f > 0 else rnm_s
            is_major = (rbt_f >= 8.0) or ("간선" in rgr_s) or _is_official_public_road_name(rnm_s)
            for idx in cands:
                _, py, px, _ = parcels[idx]
                inside, d = _dist_to_geom_m(py, px, rings, lines)
                if (inside or d <= 10.0) and is_major:
                    _upgrade(idx, "공도확정", "법정도로", f"현황개통 공도({w_lbl})", 90)
                    matched += 1
                elif inside or d <= 12.0:
                    _upgrade(idx, "공도유력", "지자체 관리도로", f"현황개통도로({w_lbl})", 70)
        print(f"  [4/6] road_widths 완료 ({time.time() - t0:.2f}s, 확정매칭 {matched:,})", flush=True)

    # 6) 스트리밍 매칭 #5: road_segments (서울 법정도로망)
    if "road_segments" in tables:
        matched = 0
        for nm, mnla, mxla, mnln, mxln, cj in cur.execute(
            "SELECT name, min_lat, max_lat, min_lng, max_lng, coords_json FROM road_segments WHERE min_lat IS NOT NULL"
        ):
            cands = _candidate_parcels_in_bbox(float(mnla), float(mxla), float(mnln), float(mxln))
            if not cands:
                continue
            try:
                pts = json.loads(cj) if cj else []
            except Exception:
                continue
            if not pts or not isinstance(pts[0], list):
                continue
            lng_first = bool(pts[0][0] > 90)
            nm_s = str(nm or "시도·구도")
            for idx in cands:
                if state[idx][3] >= 88:
                    continue
                _, py, px, _ = parcels[idx]
                d = _dist_point_to_polyline_m(py, px, pts, lng_first=lng_first)
                if d <= 10.0:
                    _upgrade(idx, "공도확정", "법정도로", f"법정도로망 중첩({nm_s})", 88)
                    matched += 1
                elif d <= 18.0:
                    _upgrade(idx, "공도유력", "지자체 관리도로", f"법정도로망 연접({nm_s}, {d:.0f}m)", 68)
        print(f"  [5/6] road_segments 완료 ({time.time() - t0:.2f}s, 확정매칭 {matched:,})", flush=True)

    # 7) 스트리밍 매칭 #6: road_cache_segments (간선·보조간선·공식 ~대로/~로만, 도보/service/footway 제외!)
    if "road_cache_segments" in tables:
        matched = 0
        for nm, hw, mnla, mxla, mnln, mxln, cj in cur.execute(
            "SELECT name, highway, min_lat, max_lat, min_lng, max_lng, coords_json "
            "FROM road_cache_segments WHERE min_lat IS NOT NULL AND highway IN "
            "('motorway','trunk','primary','secondary','tertiary','motorway_link','trunk_link','primary_link','secondary_link','tertiary_link','unclassified','residential')"
        ):
            nm_s = str(nm or "").strip()
            hw_s = str(hw or "").strip()
            is_arterial = hw_s in ARTERIAL_HIGHWAY_TYPES
            if not is_arterial and not _is_official_public_road_name(nm_s):
                continue
            cands = _candidate_parcels_in_bbox(float(mnla), float(mxla), float(mnln), float(mxln))
            if not cands:
                continue
            try:
                pts = json.loads(cj) if cj else []
            except Exception:
                continue
            if not pts or not isinstance(pts[0], list):
                continue
            lng_first = bool(pts[0][0] > 90)
            for idx in cands:
                if state[idx][3] >= 90:
                    continue
                _, py, px, _ = parcels[idx]
                d = _dist_point_to_polyline_m(py, px, pts, lng_first=lng_first)
                if is_arterial and d <= 15.0:
                    _upgrade(idx, "공도확정", "법정도로", f"간선 법정도로({nm_s or hw_s})", 90)
                    matched += 1
                elif d <= 12.0 and _is_official_public_road_name(nm_s):
                    _upgrade(idx, "공도유력", "지자체 관리도로", f"도로명 관리도로({nm_s})", 66)
        print(f"  [6/6] road_cache_segments(공식도로) 완료 ({time.time() - t0:.2f}s, 확정매칭 {matched:,})", flush=True)

    # 8) 일괄 DB 저장
    counts: Dict[str, int] = defaultdict(int)
    updates = []
    for idx, (pnu, _, _, _) in enumerate(parcels):
        st, gr, bs, sc, locked = state[idx]
        counts[st] += 1
        if not locked or st == "하천·구거":
            updates.append((st, gr, bs, sc, pnu))

    cur.executemany(
        "UPDATE unpaid_land_parcels SET road_public_status=?, road_public_grade=?, road_public_basis=?, road_public_score=? WHERE pnu=?",
        updates,
    )
    conn.commit()
    conn.close()

    elapsed = time.time() - t0
    summary = {
        "status": "ok",
        "total": len(parcels),
        "updated": len(updates),
        "counts": dict(counts),
        "elapsed_sec": round(elapsed, 2),
    }
    print(f"[공도 판별기] 전수 분류 완료 ({elapsed:.2f}s): {summary}", flush=True)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="미불용지 공도 vs 사도 초저메모리 스트리밍 분류기")
    default_db = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "map_data.db")
    parser.add_argument("--db", default=default_db, help="map_data.db 경로")
    parser.add_argument("--force", action="store_true", help="토지이음 확인 완료 필지도 재계산")
    args = parser.parse_args()
    run_classification(args.db, preserve_land_use_verified=(not args.force))


if __name__ == "__main__":
    main()
