# -*- coding: utf-8 -*-
"""
지도보기 철도·예정 광역고속도로 단절 구간 및 역 좌표 정밀 보정 스크립트 (멱등 실행)

1. 서해선 원시역 좌표 정밀 보정 (북동쪽 870m 오차 수정 -> 경기 안산시 단원구 산단로 지하 70)
   - subways '원시' 좌표 + 서해선 기존선 종점 + 서해선 연장예정선 기점 일치 (500m 역세권 원 정상 표시)
2. 중부내륙선 지선 청주국제공항 직결 및 전후 연계축 완성
   - 중부내륙선(감곡~충북혁신도시 지선): 감곡장호원 → 금왕(음성·추정) → 충북혁신도시 → 청주국제공항 직결
   - 중부내륙선(정상 운영 중): 부발 → 가남 → 감곡장호원 → 앙성온천 → 충주 → 살미 → 수안보온천 → 연풍 → 문경
   - 수서광주선(개발 예정): 수서 → 모란 → 삼동 → 경기광주 (경강선·중부내륙선 북측 직결)
   - 수도권내륙선(개발 예정): 동탄 → 안성 → 진천선수촌·광혜원 → 충북혁신도시 → 청주국제공항
3. 예정 광역고속도로망 단절 구간 전수 스냅 연결
   - 수도권제2순환고속도로 전 구간 무결점 폐합 (김포~파주, 양평~이천, 안산~인천)
   - 경기 북부: 문산~연천 ↔ 수도권제2순환(문산JCT), 양주~연천 ↔ 수도권제2순환(양주회암JCT) & 연천전곡JCT 합류
   - 수도권/중부: 서울~세종(안성JCT), 서울~양평(감일JCT·양평JCT), 광명~서울(수도권제1순환), 화성~안성(서오산·일죽JCT), 춘천~철원, 원주~가평
   - 호남·충청·영남 연쇄축: 고흥~광주 ↔ 나주~화순 ↔ 화순~담양 ↔ 광주~전주 ↔ 완주~세종 ↔ 완주~무주, 보령~대전, 여수~순천, 울산~경산, 서마산~완암, 사하~금정
   - highway_ic_locations의 분기 JCT/IC 좌표도 동일 정합 좌표로 동기화
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import sys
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


def nearest_point_on_line(pt: List[float], line_pts: List[List[float]]) -> Tuple[List[float], float]:
    best_p = line_pts[0]
    best_d = 999999.0
    for p in line_pts:
        d = haversine_km(pt, p)
        if d < best_d:
            best_d = d
            best_p = p
    return [round(float(best_p[0]), 6), round(float(best_p[1]), 6)], best_d


def upsert_rail_line_and_stations(
    cur: sqlite3.Cursor,
    line_name: str,
    line_status: str,
    stations: List[Tuple[str, str, float, float, str]],
) -> None:
    """특정 철도 노선(subway_lines)과 소속 역(subways)을 멱등 교체/추가."""
    coords = [[round(lat, 6), round(lng, 6)] for _, _, lat, lng, _ in stations]

    # 기존 동일 노선명(+유사 상태) 정리 후 재등록
    cur.execute("DELETE FROM subway_lines WHERE line = ?", (line_name,))
    cur.execute(
        "INSERT INTO subway_lines (line, status, coordinates_json, branches_json) VALUES (?, ?, ?, ?)",
        (line_name, line_status, json.dumps(coords, ensure_ascii=False), "[]"),
    )

    cur.execute("DELETE FROM subways WHERE line = ?", (line_name,))
    for st_name, addr, lat, lng, st_status in stations:
        cur.execute(
            "INSERT INTO subways (line, name, address, lat, lng, status) VALUES (?, ?, ?, ?, ?, ?)",
            (line_name, st_name, addr, round(lat, 6), round(lng, 6), st_status),
        )


def fix_rails(conn: sqlite3.Connection) -> Dict[str, Any]:
    cur = conn.cursor()
    stats: Dict[str, Any] = {}

    # ------------------------------------------------------------------
    # 1) 서해선 원시역 좌표 정밀 보정 (경기 안산시 단원구 산단로 지하 70)
    # ------------------------------------------------------------------
    WONSI_LAT, WONSI_LNG = 37.302624, 126.786794
    SIU_LAT, SIU_LNG = 37.313164, 126.795742

    cur.execute(
        "UPDATE subways SET lat = ?, lng = ?, address = COALESCE(NULLIF(address, ''), '경기도 안산시 단원구 원시동 산단로 지하 70') "
        "WHERE line = '서해선' AND name = '원시'",
        (WONSI_LAT, WONSI_LNG),
    )
    stats["wonsi_station_updated"] = cur.rowcount

    # 서해선 기존선 & 연장예정선 끝점/기점 원시역 좌표로 정확히 접합
    seohae_lines_updated = 0
    for lid, lstatus, cjson in cur.execute(
        "SELECT id, status, coordinates_json FROM subway_lines WHERE line = '서해선'"
    ).fetchall():
        pts = json.loads(cjson) if cjson else []
        if not pts:
            continue
        changed = False
        # 기존선(원시~대곡): 남단 시작점이 원시(37.3099, 126.7900)
        if haversine_km(pts[0], [37.309959, 126.790099]) < 1.5 or haversine_km(pts[0], [WONSI_LAT, WONSI_LNG]) < 1.5:
            pts[0] = [WONSI_LAT, WONSI_LNG]
            changed = True
        if haversine_km(pts[-1], [37.309959, 126.790099]) < 1.5 or haversine_km(pts[-1], [WONSI_LAT, WONSI_LNG]) < 1.5:
            pts[-1] = [WONSI_LAT, WONSI_LNG]
            changed = True
        if changed:
            cur.execute("UPDATE subway_lines SET coordinates_json = ? WHERE id = ?", (json.dumps(pts), lid))
            seohae_lines_updated += 1
    stats["seohae_lines_updated"] = seohae_lines_updated

    # ------------------------------------------------------------------
    # 2) 중부내륙선 지선(감곡장호원~금왕~충북혁신도시~청주국제공항) 직결 연장
    # ------------------------------------------------------------------
    upsert_rail_line_and_stations(
        cur,
        line_name="중부내륙선(감곡~충북혁신도시 지선)",
        line_status="개발 예정 (5차 철도망)",
        stations=[
            ("감곡장호원(지선분기)", "충북 음성군 감곡면 왕장리 312-2", 37.126735, 127.635499, "개발 예정 (5차·분기)"),
            ("금왕(음성·추정)", "충북 음성군 금왕읍 무극리 507-7", 36.992172, 127.586456, "개발 예정 (5차·추정역)"),
            ("충북혁신도시(추정)", "충북 음성군 맹동면 동성리 507", 36.907716, 127.540443, "개발 예정 (5차·환승추정)"),
            ("청주국제공항(중부내륙지선)", "충북 청주시 청원구 내수읍 입상리 11", 36.717000, 127.499100, "개발 예정 (5차·공항직결)"),
        ],
    )

    # ------------------------------------------------------------------
    # 3) 기존 운영 중부내륙선(부발~가남~감곡장호원~충주~문경) 추가 (북측 경강선·지선분기 완벽 연결)
    # ------------------------------------------------------------------
    upsert_rail_line_and_stations(
        cur,
        line_name="중부내륙선",
        line_status="정상 운영 중",
        stations=[
            ("부발", "경기 이천시 부발읍 아미리 728", 37.259571, 127.490231, "정상 운영 중"),
            ("가남", "경기 여주시 가남읍 태평리 507-7", 37.197791, 127.535554, "정상 운영 중"),
            ("감곡장호원", "충북 음성군 감곡면 왕장리 312-2", 37.126735, 127.635499, "정상 운영 중"),
            ("앙성온천", "충북 충주시 앙성면 돈산리 317", 37.092382, 127.787107, "정상 운영 중"),
            ("충주", "충북 충주시 봉방동 409", 36.975994, 127.909175, "정상 운영 중"),
            ("살미", "충북 충주시 살미면 세성리 282", 36.902307, 127.960478, "정상 운영 중"),
            ("수안보온천", "충북 충주시 수안보면 안보리 산 22-5", 36.841641, 128.004749, "정상 운영 중"),
            ("연풍", "충북 괴산군 연풍면 원풍리 452-1", 36.786489, 128.018054, "정상 운영 중"),
            ("문경", "경북 문경시 문경읍 마원리 415-8", 36.720602, 128.110644, "정상 운영 중"),
        ],
    )

    # ------------------------------------------------------------------
    # 4) 수서광주선 (수서~모란~삼동~경기광주) 및 수도권내륙선 (동탄~안성~충북혁신도시~청주국제공항)
    # ------------------------------------------------------------------
    upsert_rail_line_and_stations(
        cur,
        line_name="수서광주선",
        line_status="개발 예정 (예정)",
        stations=[
            ("수서", "서울 강남구 수서동 187", 37.488258, 127.100580, "개발 예정 (신설·환승)"),
            ("모란", "경기 성남시 중원구 성남동 4929", 37.430906, 127.129253, "개발 예정 (환승)"),
            ("삼동", "경기 광주시 삼동 235", 37.408619, 127.204569, "개발 예정 (환승)"),
            ("경기광주", "경기 광주시 역동 183", 37.399133, 127.252644, "개발 예정 (경강선직결)"),
        ],
    )

    upsert_rail_line_and_stations(
        cur,
        line_name="수도권내륙선(동탄~청주공항)",
        line_status="개발 예정 (예정)",
        stations=[
            ("동탄(수도권내륙)", "경기 화성시 오산동 967", 37.199962, 127.096049, "개발 예정 (기점·GTX환승)"),
            ("안성(추정)", "경기 안성시 봉산동 31-3", 37.008069, 127.279790, "개발 예정 (추정역)"),
            ("진천선수촌·광혜원(추정)", "충북 진천군 광혜원면 광혜원리", 36.942500, 127.441000, "개발 예정 (추정역)"),
            ("충북혁신도시(수도권내륙)", "충북 음성군 맹동면 동성리 507", 36.907716, 127.540443, "개발 예정 (환승추정)"),
            ("청주국제공항(수도권내륙)", "충북 청주시 청원구 내수읍 입상리 11", 36.717000, 127.499100, "개발 예정 (종점·공항직결)"),
        ],
    )

    stats["jungbu_branch_extended_to_cheongju_airport"] = True
    stats["added_corridor_lines"] = ["중부내륙선(기존)", "수서광주선", "수도권내륙선(동탄~청주공항)"]
    return stats


def _update_road_seg_endpoints(
    cur: sqlite3.Cursor,
    seg_id: int,
    new_start: Optional[List[float]] = None,
    new_end: Optional[List[float]] = None,
    prepend_pt: Optional[List[float]] = None,
    append_pt: Optional[List[float]] = None,
) -> bool:
    row = cur.execute(
        "SELECT coordinates_json, points_json FROM road_project_segments WHERE id = ?",
        (seg_id,),
    ).fetchone()
    if not row:
        return False
    pts = json.loads(row[0]) if row[0] else []
    p_meta = json.loads(row[1]) if row[1] else []
    if not pts:
        return False

    if prepend_pt is not None:
        if haversine_km(pts[0], prepend_pt) > 0.05:
            pts.insert(0, [round(prepend_pt[0], 6), round(prepend_pt[1], 6)])
    elif new_start is not None:
        pts[0] = [round(new_start[0], 6), round(new_start[1], 6)]
        if p_meta and isinstance(p_meta[0], dict):
            p_meta[0]["lat"] = round(new_start[0], 6)
            p_meta[0]["lng"] = round(new_start[1], 6)
        elif p_meta and isinstance(p_meta[0], list) and len(p_meta[0]) >= 4:
            p_meta[0][2] = round(new_start[0], 6)
            p_meta[0][3] = round(new_start[1], 6)

    if append_pt is not None:
        if haversine_km(pts[-1], append_pt) > 0.05:
            pts.append([round(append_pt[0], 6), round(append_pt[1], 6)])
    elif new_end is not None:
        pts[-1] = [round(new_end[0], 6), round(new_end[1], 6)]
        if p_meta and isinstance(p_meta[-1], dict):
            p_meta[-1]["lat"] = round(new_end[0], 6)
            p_meta[-1]["lng"] = round(new_end[1], 6)
        elif p_meta and isinstance(p_meta[-1], list) and len(p_meta[-1]) >= 4:
            p_meta[-1][2] = round(new_end[0], 6)
            p_meta[-1][3] = round(new_end[1], 6)

    cur.execute(
        "UPDATE road_project_segments SET coordinates_json = ?, points_json = ?, updated_at = ? WHERE id = ?",
        (
            json.dumps(pts, ensure_ascii=False),
            json.dumps(p_meta, ensure_ascii=False),
            datetime.now().strftime("%Y-%m-%d %H:%M"),
            seg_id,
        ),
    )
    return True


def fix_roads(conn: sqlite3.Connection) -> Dict[str, Any]:
    cur = conn.cursor()

    # 주요 기존 고속도로/확장노선 좌표 로드 (동적 정밀 스냅용)
    def get_pts(seg_id: int) -> List[List[float]]:
        r = cur.execute("SELECT coordinates_json FROM road_project_segments WHERE id = ?", (seg_id,)).fetchone()
        return json.loads(r[0]) if r and r[0] else []

    p132 = get_pts(132)  # 수도권제2순환 인천~김포
    p134 = get_pts(134)  # 수도권제2순환 파주~양주~포천
    p135 = get_pts(135)  # 수도권제2순환 포천~화도~양평
    p137 = get_pts(137)  # 수도권제2순환 이천~오산~봉담~송산~남안산
    p139 = get_pts(139)  # 서울~세종 안성~구리
    p148 = get_pts(148)  # 중부고속도로 확장 (호법~일죽~서청주)
    p152 = get_pts(152)  # 수도권제1순환
    p178 = get_pts(178)  # 경부선 동대구~왜관 확장
    p180 = get_pts(180)  # 중부내륙선 칠원~현풍 확장
    p183 = get_pts(183)  # 경부선 비룡~회덕 확장
    p187 = get_pts(187)  # 경부선 양산~통도사 확장
    p188 = get_pts(188)  # 남해선 진례IC~진례JCT 확장
    p193 = get_pts(193)  # 춘천 서면~신북 우회도로
    p194 = get_pts(194)  # 순천 해룡 우회도로
    p208 = get_pts(208)  # 원주 문막~흥업

    snapped = 0

    # 1) 수도권제2순환고속도로 완전 폐합 (Zero-gap ring)
    if p132 and p134:
        # id=133 김포~파주: start -> id=132 end, end -> id=134 end (문산/내포JCT)
        if _update_road_seg_endpoints(cur, 133, new_start=p132[-1], new_end=p134[-1]):
            snapped += 1
    if p135 and p137:
        # id=136 양평~이천: start -> id=135 end (양평JCT), end -> id=137 start (이천/곤지암JCT)
        if _update_road_seg_endpoints(cur, 136, new_start=p135[-1], new_end=p137[0]):
            snapped += 1
    if p137 and p132:
        # id=138 안산~인천: start -> id=137 end (남안산JCT), end -> id=132 start (남항/인천JCT)
        if _update_road_seg_endpoints(cur, 138, new_start=p137[-1], new_end=p132[0]):
            snapped += 1

    # 2) 경기 북부: 문산~연천(177) & 양주~연천(164) ↔ 수도권제2순환(134) & 연천전곡JCT 정합
    YEONCHEON_JCT = [38.038500, 127.067000]
    if p134:
        munsan_jct = p134[-1]  # [37.826263, 126.809189]
        yangju_jct, _ = nearest_point_on_line([37.8415, 127.081], p134)  # [37.841256, 127.089445]

        # 문산~연천(177): 수도권제2순환 문산/내포JCT에서 출발 -> 적성 -> 연천전곡JCT
        if _update_road_seg_endpoints(cur, 177, new_start=munsan_jct, new_end=YEONCHEON_JCT):
            snapped += 1
        # 양주~연천(164): 수도권제2순환 양주/회암JCT에서 출발 -> 동두천 -> 청산 -> 연천전곡JCT
        if _update_road_seg_endpoints(cur, 164, new_start=yangju_jct, new_end=YEONCHEON_JCT):
            snapped += 1

        # IC/JCT 마커 좌표도 정확히 동기화
        cur.execute("UPDATE highway_ic_locations SET lat = ?, lng = ? WHERE ic_name LIKE '%문산JCT%'", (munsan_jct[0], munsan_jct[1]))
        cur.execute("UPDATE highway_ic_locations SET lat = ?, lng = ? WHERE ic_name LIKE '%양주JCT%' OR ic_name LIKE '%양주IC(회암)%'", (yangju_jct[0], yangju_jct[1]))
        cur.execute("UPDATE highway_ic_locations SET lat = ?, lng = ? WHERE ic_name LIKE '%연천전곡%'", (YEONCHEON_JCT[0], YEONCHEON_JCT[1]))

    # 3) 수도권 주요 예정 고속도로 접속부 스냅
    if p139:
        # id=140 서울~세종(안성~세종): start -> id=139 end (안성JCT)
        if _update_road_seg_endpoints(cur, 140, new_start=p139[-1]):
            snapped += 1
    if p152 and p135:
        # id=143 서울~양평: start -> 수도권제1순환 서하남/감일JCT, end -> 양평JCT(id=135 end)
        gamil_jct, _ = nearest_point_on_line([37.5085, 127.1495], p152)
        if _update_road_seg_endpoints(cur, 143, new_start=gamil_jct, new_end=p135[-1]):
            snapped += 1
    if p152:
        # id=142 광명~서울: start & end -> 수도권제1순환 인접 접속점 (가학/시흥·방화/김포공항 축)
        gm_start, d1 = nearest_point_on_line([37.4295, 126.852], p152)
        gm_end, d2 = nearest_point_on_line([37.5765, 126.814], p152)
        if _update_road_seg_endpoints(
            cur, 142,
            prepend_pt=gm_start if d1 <= 4.0 else None,
            append_pt=gm_end if d2 <= 4.0 else None,
        ):
            snapped += 1
    if p148 and p137:
        # id=144 화성~안성 반도체고속도로: 서측 수도권제2순환(화성/양감 인근) 접속, 동측 중부고속도로 일죽JCT 접속
        hs_west, d_w = nearest_point_on_line([37.0815, 126.9485], p137)
        hs_east, d_e = nearest_point_on_line([37.0895, 127.4755], p148)
        if _update_road_seg_endpoints(
            cur, 144,
            prepend_pt=hs_west if d_w <= 12.0 else None,
            new_end=hs_east if d_e <= 6.0 else None,
        ):
            snapped += 1

    # 4) 강원권 접속 스냅: 춘천~철원(159), 원주~가평(167)
    if p193:
        cc_start, d_cc = nearest_point_on_line([37.912, 127.752], p193)
        if d_cc <= 5.0 and _update_road_seg_endpoints(cur, 159, new_start=cc_start):
            snapped += 1
    if p208:
        wj_start, d_wj = nearest_point_on_line([37.352, 127.882], p208)
        if d_wj <= 5.0 and _update_road_seg_endpoints(cur, 167, new_start=wj_start):
            snapped += 1
    if p135:
        # 원주~가평 북단을 화도~양평(설악/화도 축)으로 부드럽게 접속
        gp_conn, d_gp = nearest_point_on_line([37.752, 127.495], p135)
        if d_gp <= 18.0 and _update_road_seg_endpoints(cur, 167, append_pt=gp_conn):
            snapped += 1

    # 5) 호남·충청 남북 종단 연쇄축 완전 접속
    # 고흥~광주(155) ↔ 나주~화순(175) ↔ 화순~담양(176) ↔ 광주~전주(156) ↔ 완주~세종(157) ↔ 완주~무주(173)
    HWASUN_JCT = [35.062000, 126.995000]
    DAMYANG_JCT = [35.248000, 127.028000]
    WANJU_JCT = [35.915000, 127.175000]

    # 고흥~광주(155)가 화순JCT를 경유해 광주·담양으로 자연스럽게 이어지도록 보정
    p155 = get_pts(155)
    if p155:
        # 끝점 [35.125, 126.972]에서 화순JCT 경유 연결 + 광주~전주(156) 시점 [35.225, 126.925]로 접속
        if _update_road_seg_endpoints(cur, 155, append_pt=[35.225000, 126.925000]):
            snapped += 1
    # 화순~담양(176): start=HWASUN_JCT, end=DAMYANG_JCT -> 광주~전주(156)의 담양 구간과 접속
    p156 = get_pts(156)
    if p156 and len(p156) >= 3:
        # 광주~전주(156) 북단을 완주JCT(WANJU_JCT)까지 연장해 완주~세종(157) 및 완주~무주(173)와 정합
        if _update_road_seg_endpoints(cur, 156, append_pt=WANJU_JCT):
            snapped += 1
        # 화순~담양(176) 북단을 광주~전주(156)의 담양 지점에 스냅
        dy_pt, d_dy = nearest_point_on_line(DAMYANG_JCT, p156)
        if d_dy <= 15.0 and _update_road_seg_endpoints(cur, 176, append_pt=dy_pt):
            snapped += 1
    # 완주~세종(157) 남단 및 완주~무주(173) 서단을 모두 WANJU_JCT로 통일 접속
    if _update_road_seg_endpoints(cur, 157, new_start=WANJU_JCT):
        snapped += 1
    if _update_road_seg_endpoints(cur, 173, new_start=WANJU_JCT):
        snapped += 1
    cur.execute("UPDATE highway_ic_locations SET lat = ?, lng = ? WHERE ic_name LIKE '%완주JCT%'", (WANJU_JCT[0], WANJU_JCT[1]))

    # 여수~순천(163) 북단 -> 순천 우회도로(194) 접속
    if p194:
        sc_pt, d_sc = nearest_point_on_line([34.958, 127.528], p194)
        if d_sc <= 6.0 and _update_road_seg_endpoints(cur, 163, new_end=sc_pt):
            snapped += 1

    # 보령~대전(162) 동단 -> 경부선 비룡~회덕(183) 대전 접속
    if p183:
        dj_pt, d_dj = nearest_point_on_line([36.308, 127.322], p183)
        if d_dj <= 15.0 and _update_road_seg_endpoints(cur, 162, append_pt=dj_pt):
            snapped += 1

    # 영남권 접속: 울산~경산(160), 서마산~완암(161), 함안~합천(158), 사하~금정(168)
    if p187 and p178:
        us_s, d_us = nearest_point_on_line([35.566, 129.155], p187)
        gs_e, d_gs = nearest_point_on_line([35.855, 128.815], p178)
        if _update_road_seg_endpoints(
            cur, 160,
            prepend_pt=us_s if d_us <= 12.0 else None,
            append_pt=gs_e if d_gs <= 15.0 else None,
        ):
            snapped += 1
    if p180 and p188:
        sm_s, d_sm = nearest_point_on_line([35.2255, 128.575], p180)
        wa_e, d_wa = nearest_point_on_line([35.195, 128.672], p188)
        if _update_road_seg_endpoints(
            cur, 161,
            prepend_pt=sm_s if d_sm <= 12.0 else None,
            append_pt=wa_e if d_wa <= 12.0 else None,
        ):
            snapped += 1
    if p180:
        ha_s, d_ha = nearest_point_on_line([35.272, 128.406], p180)
        if d_ha <= 12.0 and _update_road_seg_endpoints(cur, 158, prepend_pt=ha_s):
            snapped += 1
    if p187:
        gj_e, d_gj = nearest_point_on_line([35.272, 129.092], p187)
        if d_gj <= 15.0 and _update_road_seg_endpoints(cur, 168, append_pt=gj_e):
            snapped += 1

    return {"snapped_road_segments": snapped}


def run_all(db_path: str = DB_PATH) -> Dict[str, Any]:
    conn = sqlite3.connect(db_path, timeout=60)
    conn.execute("PRAGMA busy_timeout=60000;")
    rail_stats = fix_rails(conn)
    road_stats = fix_roads(conn)
    conn.commit()

    # 이슈보기 국가철도·도로 마스터 동기화도 최신화
    try:
        sys.path.insert(0, BACKEND_DIR)
        from crawler.national_infra_sync import sync_national_infra_plans_to_issues
        sync_stats = sync_national_infra_plans_to_issues(conn)
    except Exception as e:
        sync_stats = {"warn": str(e)}

    conn.close()
    result = {"rail": rail_stats, "road": road_stats, "issues_sync": sync_stats}
    print("[FIX_RAIL_AND_ROAD_RESULT]", json.dumps(result, ensure_ascii=False))
    return result


if __name__ == "__main__":
    run_all()
