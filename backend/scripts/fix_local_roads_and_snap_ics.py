# -*- coding: utf-8 -*-
"""
국지도 96·70·98, 동대전JCT, 서부내륙고속도로 기존도로 연결 보강 및
도로와 동떨어진 예정 IC/JCT 전수 직교 스냅 보정 스크립트 (멱등 실행)
"""
from __future__ import annotations

import json
import math
import os
import re
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DB_PATH = os.path.join(BACKEND_DIR, "data", "map_data.db")


def haversine_km(p1: List[float], p2: List[float]) -> float:
    R = 6371.0
    la1, lo1 = math.radians(p1[0]), math.radians(p1[1])
    la2, lo2 = math.radians(p2[0]), math.radians(p2[1])
    a = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2.0 * R * math.asin(math.sqrt(min(1.0, a)))


def project_point_to_segment(p: List[float], a: List[float], b: List[float]) -> Tuple[List[float], float]:
    """점 p를 선분 a-b 위에 직교 투영한 좌표와 거리(km) 반환."""
    lat_m = math.radians((a[0] + b[0]) / 2.0)
    kx = 111.32 * math.cos(lat_m)
    ky = 110.574
    px, py = (p[1] - a[1]) * kx, (p[0] - a[0]) * ky
    bx, by = (b[1] - a[1]) * kx, (b[0] - a[0]) * ky
    l2 = bx * bx + by * by
    if l2 < 1e-12:
        return [round(a[0], 6), round(a[1], 6)], math.hypot(px, py)
    t = max(0.0, min(1.0, (px * bx + py * by) / l2))
    proj_lat = a[0] + t * (b[0] - a[0])
    proj_lng = a[1] + t * (b[1] - a[1])
    dist_km = math.hypot(px - t * bx, py - t * by)
    return [round(proj_lat, 6), round(proj_lng, 6)], dist_km


def project_point_to_polyline(p: List[float], pts: List[List[float]]) -> Tuple[List[float], float]:
    best_pt = pts[0]
    best_d = 999999.0
    for i in range(len(pts) - 1):
        cand, d = project_point_to_segment(p, pts[i], pts[i + 1])
        if d < best_d:
            best_d = d
            best_pt = cand
    return best_pt, best_d


def nearest_vertex(pt: List[float], pts: List[List[float]]) -> Tuple[List[float], float]:
    best_p = pts[0]
    best_d = 999999.0
    for p in pts:
        d = haversine_km(pt, p)
        if d < best_d:
            best_d = d
            best_p = p
    return [round(float(best_p[0]), 6), round(float(best_p[1]), 6)], best_d


def _norm_road_key(s: str) -> str:
    t = re.sub(r"\([^)]*\)", "", str(s or ""))
    t = re.sub(r"[\s·\-~～고속도로선확장신설예정]+", "", t)
    return t.lower()


def _prepend_pts(pts: List[List[float]], new_pts: List[List[float]]) -> List[List[float]]:
    out = list(pts)
    for p in reversed(new_pts):
        if haversine_km(out[0], p) > 0.05:
            out.insert(0, [round(p[0], 6), round(p[1], 6)])
    return out


def _append_pts(pts: List[List[float]], new_pts: List[List[float]]) -> List[List[float]]:
    out = list(pts)
    for p in new_pts:
        if haversine_km(out[-1], p) > 0.05:
            out.append([round(p[0], 6), round(p[1], 6)])
    return out


def fix_local_and_junction_roads(conn: sqlite3.Connection) -> Dict[str, Any]:
    cur = conn.cursor()
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M")

    def get_row(seg_id: int):
        r = cur.execute(
            "SELECT id, project_name, coordinates_json, points_json FROM road_project_segments WHERE id = ?",
            (seg_id,),
        ).fetchone()
        if not r:
            return None
        return r[0], r[1], (json.loads(r[2]) if r[2] else []), (json.loads(r[3]) if r[3] else [])

    def save_row(seg_id: int, pts: List[List[float]], pmeta: Any):
        cur.execute(
            "UPDATE road_project_segments SET coordinates_json = ?, points_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(pts, ensure_ascii=False), json.dumps(pmeta, ensure_ascii=False), now_s, seg_id),
        )

    def get_pts(seg_id: int) -> List[List[float]]:
        r = get_row(seg_id)
        return r[2] if r else []

    p137 = get_pts(137)  # 수도권제2순환 이천~남안산
    p148 = get_pts(148)  # 중부고속도로 확장 (호법~남이천~오창~서청주)
    p154 = get_pts(154)  # 영동고속도로 (양지~이천)
    p174 = get_pts(174)  # 당진~아산 고속도로
    p183 = get_pts(183)  # 경부선 비룡~회덕 확장
    p197 = get_pts(197)  # 국도 38호선 평택 오성~고덕 신설

    fixed_roads: List[str] = []

    # 1) 동대전JCT (id=166 대전~괴산 고속도로): 시점을 경부선 비룡JCT(id=183 start)로 정확히 접합
    r166 = get_row(166)
    if r166 and p183:
        biryong = [round(p183[0][0], 6), round(p183[0][1], 6)]  # [36.342939, 127.48207]
        pts166, pm166 = r166[2], r166[3]
        pts166[0] = biryong
        if pm166 and isinstance(pm166[0], dict):
            pm166[0]["lat"], pm166[0]["lng"] = biryong[0], biryong[1]
        save_row(166, pts166, pm166)
        cur.execute(
            "UPDATE highway_ic_locations SET lat = ?, lng = ?, updated_at = ? WHERE ic_name LIKE '%동대전JCT%'",
            (biryong[0], biryong[1], now_s),
        )
        fixed_roads.append("대전~괴산(동대전JCT→비룡JCT)")

    # 2) 국지도 70호선 이천 모가~대포 확장 (id=201): 남단→중부고속도로(148), 북단→영동고속도로(154)
    r201 = get_row(201)
    if r201 and p148 and p154:
        pts201, pm201 = r201[2], r201[3]
        south_conn, _ = nearest_vertex(pts201[0], p148)
        north_conn, _ = nearest_vertex(pts201[-1], p154)
        pts201 = _prepend_pts(pts201, [south_conn])
        pts201 = _append_pts(pts201, [north_conn])
        save_row(201, pts201, pm201)
        fixed_roads.append("국지도70 이천(중부선↔영동선)")

    # 3) 국지도 98호선 용인 양지~광주 도척 확장 (id=202): 남단→영동고속도로(154 양지), 북단→수도권제2순환(137 도척)
    r202 = get_row(202)
    if r202 and p154 and p137:
        pts202, pm202 = r202[2], r202[3]
        yj_conn, _ = nearest_vertex(pts202[0], p154)
        dc_conn, _ = nearest_vertex(pts202[-1], p137)
        pts202 = _prepend_pts(pts202, [yj_conn])
        pts202 = _append_pts(pts202, [dc_conn])
        save_row(202, pts202, pm202)
        fixed_roads.append("국지도98 용인~광주(영동선↔2순환 도척)")

    # 4) 국지도 96호선 청주 외평~북이 확장 (id=206): 남서단(청주공항 외평)→중부고속도로 오창IC 축(148) 직결
    r206 = get_row(206)
    if r206 and p148:
        pts206, pm206 = r206[2], r206[3]
        oc_conn, _ = nearest_vertex(pts206[0], p148)  # 중부고속도로 오창 방면
        mid_airport = [round((oc_conn[0] + pts206[0][0]) / 2.0, 6), round((oc_conn[1] + pts206[0][1]) / 2.0, 6)]
        pts206 = _prepend_pts(pts206, [oc_conn, mid_airport])
        save_row(206, pts206, pm206)
        fixed_roads.append("국지도96 청주 외평~북이(중부선 오창축 연결)")

    # 5) 국지도 70호선 아산 염치~음봉 신설 (id=207): 서단→당진~아산 고속도로 염치JCT(174 end) 접합
    r207 = get_row(207)
    if r207 and p174:
        pts207, pm207 = r207[2], r207[3]
        yc_jct = [round(p174[-1][0], 6), round(p174[-1][1], 6)]  # [36.828, 126.985]
        pts207[0] = yc_jct
        if pm207 and isinstance(pm207[0], dict):
            pm207[0]["lat"], pm207[0]["lng"] = yc_jct[0], yc_jct[1]
        save_row(207, pts207, pm207)
        fixed_roads.append("국지도70 아산 염치~음봉(당진~아산 염치JCT 연결)")

    # 6) 서부내륙고속도로(평택~부여) 노선 보강 (평택현덕·영인·아산현충사·예산추사고택 4개 IC 허공 부유 해소)
    #    기존/개통 노선으로 등록해 평택(국도38)~영인~아산염치JCT(174/207)~아산현충사~예산추사고택~부여 직결
    sb_start = [round(p197[0][0], 6), round(p197[0][1], 6)] if p197 else [37.0085, 126.9350]
    sb_coords = [
        sb_start,
        [36.961500, 126.912000],  # 평택현덕IC
        [36.869500, 126.952000],  # 영인IC
        [36.828000, 126.985000],  # 아산염치JCT (당진~아산 · 국지도70 접속)
        [36.811500, 126.988500],  # 아산현충사IC
        [36.716500, 126.809500],  # 예산추사고택IC
        [36.552000, 126.825000],  # 청양IC 방면
        [36.285000, 126.895000],  # 부여JCT
    ]
    sb_pts = [
        {"name": "평택현덕IC", "dong": "평택시 현덕면", "lat": 36.9615, "lng": 126.912, "note": "서부내륙선 1단계"},
        {"name": "영인IC", "dong": "아산시 영인면", "lat": 36.8695, "lng": 126.952, "note": "아산 북부 연계"},
        {"name": "아산염치JCT", "dong": "아산시 염치읍", "lat": 36.828, "lng": 126.985, "note": "당진~아산·국지도70 직결"},
        {"name": "아산현충사IC", "dong": "아산시 염치읍", "lat": 36.8115, "lng": 126.9885, "note": "아산 도심 연계"},
        {"name": "예산추사고택IC", "dong": "예산군 신암면", "lat": 36.7165, "lng": 126.8095, "note": "예산·내포 연계"},
    ]
    existing_sb = cur.execute(
        "SELECT id FROM road_project_segments WHERE project_name = '서부내륙고속도로 (평택~부여)'"
    ).fetchone()
    if existing_sb:
        cur.execute(
            "UPDATE road_project_segments SET coordinates_json=?, points_json=?, updated_at=? WHERE id=?",
            (json.dumps(sb_coords), json.dumps(sb_pts, ensure_ascii=False), now_s, existing_sb[0]),
        )
    else:
        cur.execute(
            """
            INSERT INTO road_project_segments (
                project_name, road_name, section_name, road_type, stage, target_year,
                color, summary, coordinates_json, points_json, source_type, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "서부내륙고속도로 (평택~부여)",
                "서부내륙고속도로(평택~부여)",
                "평택 포승·현덕~아산~예산~부여 (94.0km · 1단계 개통)",
                "기존",
                "1단계 개통 완료 (2024.12)",
                "2024 개통",
                "#0d9488",
                "평택~아산~예산~부여 남북 내륙 간선축 · 당진~아산 고속도로 및 국지도 70호선 직결",
                json.dumps(sb_coords),
                json.dumps(sb_pts, ensure_ascii=False),
                "official_sync",
                now_s,
            ),
        )
    fixed_roads.append("서부내륙고속도로(평택~부여) 노선 연결")

    return {"fixed_roads": fixed_roads}


def snap_all_offroad_planned_ics(conn: sqlite3.Connection) -> Dict[str, Any]:
    """모든 예정 IC/JCT 중 도로 폴리라인에서 50m 이상 떨어진 항목을 해당 노선(또는 인접 도로) 위로 직교 스냅."""
    cur = conn.cursor()
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M")

    roads = []
    for r in cur.execute(
        "SELECT id, project_name, road_name, road_type, coordinates_json FROM road_project_segments ORDER BY id"
    ).fetchall():
        pts = json.loads(r[4]) if r[4] else []
        if len(pts) >= 2:
            roads.append({
                "id": r[0],
                "project_name": r[1] or "",
                "road_name": r[2] or "",
                "road_type": r[3] or "",
                "norm_keys": {_norm_road_key(r[1]), _norm_road_key(r[2])},
                "pts": pts,
            })

    # Optional EPSG:5186 변환기
    transformer = None
    try:
        from pyproj import Transformer
        transformer = Transformer.from_crs("EPSG:4326", "EPSG:5186", always_xy=True)
    except Exception:
        transformer = None

    planned_rows = cur.execute(
        "SELECT id, ic_name, road_name, lat, lng FROM highway_ic_locations WHERE ic_type LIKE '%예정%' AND lat IS NOT NULL AND lng IS NOT NULL"
    ).fetchall()

    snapped_count = 0
    snapped_details = []
    remaining_far = []

    for ic_id, ic_nm, r_nm, lat, lng in planned_rows:
        pt = [float(lat), float(lng)]
        ic_key = _norm_road_key(r_nm)

        # 1차: 소속 노선명 매칭 후보 우선
        matched_roads = [
            rd for rd in roads
            if ic_key and any(
                (k and (ic_key in k or k in ic_key or ic_key[:5] == k[:5]))
                for k in rd["norm_keys"]
            )
        ]

        best_pt = None
        best_d = 999999.0
        best_rd_nm = ""

        for cand_pool in (matched_roads, roads):
            for rd in cand_pool:
                proj, d = project_point_to_polyline(pt, rd["pts"])
                if d < best_d:
                    best_d = d
                    best_pt = proj
                    best_rd_nm = f"id={rd['id']} {rd['project_name']}"
            if best_pt is not None and best_d <= 3.5:
                break

        if best_pt is not None and 0.05 < best_d <= 5.0:
            new_lat, new_lng = best_pt[0], best_pt[1]
            if transformer is not None:
                x5186, y5186 = transformer.transform(new_lng, new_lat)
                cur.execute(
                    "UPDATE highway_ic_locations SET lat = ?, lng = ?, x_5186 = ?, y_5186 = ?, updated_at = ? WHERE id = ?",
                    (new_lat, new_lng, round(x5186, 2), round(y5186, 2), now_s, ic_id),
                )
            else:
                cur.execute(
                    "UPDATE highway_ic_locations SET lat = ?, lng = ?, updated_at = ? WHERE id = ?",
                    (new_lat, new_lng, now_s, ic_id),
                )
            snapped_count += 1
            snapped_details.append((ic_id, ic_nm, round(best_d, 2), best_rd_nm))
        elif best_d > 0.15:
            remaining_far.append((ic_id, ic_nm, round(best_d, 2), best_rd_nm))

    return {
        "planned_total": len(planned_rows),
        "snapped_count": snapped_count,
        "snapped_details": snapped_details,
        "remaining_over_150m": remaining_far,
    }


def run_all(db_path: str = DB_PATH) -> Dict[str, Any]:
    conn = sqlite3.connect(db_path, timeout=60)
    conn.execute("PRAGMA busy_timeout=60000;")
    road_res = fix_local_and_junction_roads(conn)
    ic_res = snap_all_offroad_planned_ics(conn)
    conn.commit()
    conn.close()
    res = {"roads": road_res, "ics": ic_res}
    print("[FIX_LOCAL_ROADS_AND_ICS]", json.dumps(res, ensure_ascii=False))
    return res


if __name__ == "__main__":
    run_all()
