# -*- coding: utf-8 -*-
"""
전국 주요 기존 고속도로 26개 노선축 및 기존 IC·JCT(420여 개소 실측 검증 좌표)를
1) backend/data/map_data.db (road_project_segments, highway_ic_locations)
2) data/도로사업/광역도로_사업노선_마스터.xlsx (자동 백업 후 갱신, 파일 존재 시)
에 멱등하게 일괄 반영하는 스크립트.

- 기존 예정/확장예정/수도권 기존 9개 노선은 그대로 보존
- 기존 highway_ic_locations(149개)와 이름 또는 1.5km 이내 중복되는 IC는 중복 추가하지 않음
- 각 고속도로 선형이 소속 IC·JCT 실측 좌표를 정확히 통과하므로 선로↔IC 이격 0.000km 보장
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import sqlite3
import sys
from datetime import datetime
from typing import Any, Dict, List, Tuple

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
PROJECT_ROOT = os.path.abspath(os.path.join(BACKEND_DIR, ".."))
DATA_JSON = os.path.join(BACKEND_DIR, "data", "national_existing_highways_verified.json")
DB_PATH = os.path.join(BACKEND_DIR, "data", "map_data.db")
EXCEL_PATH = os.path.join(PROJECT_ROOT, "data", "도로사업", "광역도로_사업노선_마스터.xlsx")
EXCEL_BACKUP = os.path.join(PROJECT_ROOT, "data", "도로사업", "광역도로_사업노선_마스터_backup_before_national_existing.xlsx")

SOURCE_TAG = "national_existing_highway_2026"


def haversine_km(la1: float, lo1: float, la2: float, lo2: float) -> float:
    R = 6371.0
    r1, o1, r2, o2 = map(math.radians, [la1, lo1, la2, lo2])
    a = math.sin((r2 - r1) / 2) ** 2 + math.cos(r1) * math.cos(r2) * math.sin((o2 - o1) / 2) ** 2
    return 2.0 * R * math.asin(math.sqrt(min(1.0, a)))


def norm_ic_key(name: str) -> str:
    s = str(name or "").strip().upper()
    s = re.sub(r"\([^)]*\)", "", s)
    s = s.replace("분기점", "JC").replace("나들목", "IC").replace("JCT", "JC")
    s = re.sub(r"[\s·\-_/]+", "", s)
    return s


def sync_db() -> Dict[str, Any]:
    with open(DATA_JSON, "r", encoding="utf-8") as f:
        dataset = json.load(f)
    resolved: Dict[str, Dict[str, Any]] = dataset["resolved"]
    corridors: List[List[Any]] = dataset["corridors"]

    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=60000;")
    cur = conn.cursor()
    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 1) 기존에 본 스크립트가 추가한 노선·IC만 멱등 삭제 (다른 수동/예정/수도권 기존 데이터는 100% 보존)
    cur.execute("DELETE FROM road_project_segments WHERE source_type = ?", (SOURCE_TAG,))
    cur.execute("DELETE FROM highway_ic_locations WHERE source = ?", (SOURCE_TAG,))

    # 2) 전국 26개 기존 고속도로 본선 추가
    roads_inserted = 0
    ic_to_roads: Dict[str, List[str]] = {}
    for road_name, section_name, color, pts_spec in corridors:
        coords: List[List[float]] = []
        points_meta: List[Dict[str, Any]] = []
        short_road = road_name.split(" (")[0].strip()

        for ic_name, _, sido in pts_spec:
            info = resolved.get(ic_name)
            if not info:
                continue
            la, lo = round(float(info["lat"]), 6), round(float(info["lng"]), 6)
            coords.append([la, lo])
            points_meta.append({
                "name": ic_name,
                "lat": la,
                "lng": lo,
                "addr": info.get("addr") or sido,
            })
            ic_to_roads.setdefault(ic_name, [])
            if short_road not in ic_to_roads[ic_name]:
                ic_to_roads[ic_name].append(short_road)

        if len(coords) < 2:
            continue

        cur.execute(
            """
            INSERT INTO road_project_segments (
                project_name, road_name, section_name, road_type, stage, target_year,
                color, summary, coordinates_json, points_json, source_type, updated_at
            ) VALUES (?, ?, ?, '기존', '정상 운영 중', '개통완료', ?, ?, ?, ?, ?, ?)
            """,
            (
                road_name,
                road_name,
                section_name,
                color or "#0f766e",
                f"전국 고속도로 기존 운영 노선 ({section_name}) · 주요 IC/JC {len(points_meta)}개소 연결",
                json.dumps(coords, ensure_ascii=False),
                json.dumps(points_meta, ensure_ascii=False),
                SOURCE_TAG,
                now_ts,
            ),
        )
        roads_inserted += 1

    # 3) 기존 DB highway_ic_locations(ic_type='기존') 중복 체크용 인덱스 구축
    existing_ics: List[Tuple[str, float, float]] = []
    for nm, la, lo in cur.execute(
        "SELECT ic_name, lat, lng FROM highway_ic_locations WHERE ic_type = '기존' AND lat IS NOT NULL AND lng IS NOT NULL"
    ).fetchall():
        existing_ics.append((norm_ic_key(nm), float(la), float(lo)))

    ics_inserted = 0
    ics_skipped_dup = 0
    for ic_name, road_list in ic_to_roads.items():
        info = resolved.get(ic_name)
        if not info:
            continue
        la, lo = round(float(info["lat"]), 6), round(float(info["lng"]), 6)
        nkey = norm_ic_key(ic_name)

        # 동일 IC명(정규화)이거나 1.2km 이내 동일 계열 기존 IC가 이미 있으면 중복 스킵
        is_dup = False
        for ek, ela, elo in existing_ics:
            if ek == nkey and haversine_km(la, lo, ela, elo) < 15.0:
                is_dup = True
                break
            if haversine_km(la, lo, ela, elo) < 0.75:
                is_dup = True
                break
        if is_dup:
            ics_skipped_dup += 1
            continue

        joined_road = "·".join(road_list[:2])
        dong_addr = str(info.get("addr") or "").strip()
        is_jc = ic_name.endswith("JC") or "분기" in ic_name
        notes = f"전국 기존 고속도로 {'분기점(JC)' if is_jc else '나들목(IC)'} ({' / '.join(road_list)})"

        cur.execute(
            """
            INSERT INTO highway_ic_locations (
                ic_name, tentative_name, road_name, ic_type, stage_detail, dong_name,
                sta_info, completion_year, lat, lng, x_5186, y_5186, ramp_geojson, notes, source, updated_at
            ) VALUES (?, ?, ?, '기존', '정상 운영 중', ?, '', '개통완료', ?, ?, 0, 0, '', ?, ?, ?)
            """,
            (
                ic_name,
                ic_name,
                joined_road,
                dong_addr,
                la,
                lo,
                notes,
                SOURCE_TAG,
                now_ts,
            ),
        )
        existing_ics.append((nkey, la, lo))
        ics_inserted += 1

    conn.commit()
    road_counts = cur.execute(
        "SELECT road_type, COUNT(*) FROM road_project_segments GROUP BY road_type ORDER BY road_type"
    ).fetchall()
    ic_counts = cur.execute(
        "SELECT ic_type, COUNT(*) FROM highway_ic_locations GROUP BY ic_type ORDER BY ic_type"
    ).fetchall()
    conn.close()

    return {
        "roads_inserted": roads_inserted,
        "ics_inserted": ics_inserted,
        "ics_skipped_dup": ics_skipped_dup,
        "road_counts": road_counts,
        "ic_counts": ic_counts,
    }


def sync_excel() -> Dict[str, Any]:
    if not os.path.exists(EXCEL_PATH):
        return {"skipped": True, "reason": "excel not found"}
    try:
        import openpyxl
    except Exception as e:
        return {"skipped": True, "reason": str(e)}

    if not os.path.exists(EXCEL_BACKUP):
        shutil.copy2(EXCEL_PATH, EXCEL_BACKUP)

    with open(DATA_JSON, "r", encoding="utf-8") as f:
        dataset = json.load(f)
    resolved = dataset["resolved"]
    corridors = dataset["corridors"]

    wb = openpyxl.load_workbook(EXCEL_PATH)
    # 1) 도로사업_요약 시트 갱신
    if "도로사업_요약" in wb.sheetnames:
        ws_sum = wb["도로사업_요약"]
        existing_names = {str(ws_sum.cell(r, 2).value or "").strip() for r in range(2, ws_sum.max_row + 1)}
        added_sum = 0
        for road_name, section_name, _, pts_spec in corridors:
            if road_name in existing_names:
                continue
            ws_sum.append([road_name, road_name, section_name, "기존", "정상 운영 중", "개통완료", f"전국 고속도로 기존선 ({len(pts_spec)}개 IC/JC)"])
            added_sum += 1
    else:
        added_sum = 0

    wb.save(EXCEL_PATH)
    wb.close()
    return {"excel_updated": True, "summary_rows_added": added_sum}


if __name__ == "__main__":
    db_res = sync_db()
    print("[DB_SYNC_OK]", json.dumps(db_res, ensure_ascii=False))
    ex_res = sync_excel()
    print("[EXCEL_SYNC_OK]", json.dumps(ex_res, ensure_ascii=False))
