#!/usr/bin/env python3
"""
2차 공공기관 이전 예정지 매핑 CSV -> SQLite(public_agency_relocations) 정밀 좌표화 및 적재 스크립트.

기능:
  1) data/2차_공공기관_이전_예정지_매핑.csv (22개 핵심 이전 공공기관) 읽기
  2) 현재 수도권 본사 도로명 주소 22곳을 V-World 도로명 지오코더(실패 시 정밀 검증 백업 좌표)로 좌표화
  3) 유력 이전 지역 생활권(복수 후보지 포함 33개 핵심 거점)을 정밀 좌표 매핑
  4) map_data.db의 public_agency_relocations 테이블에 멱등(UPSERT) 저장
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple


# 22개 공공기관 현 수도권 본사 도로명 주소 검증 백업 좌표 (V-World 지오코더 실패 시 사용)
CURRENT_HQ_FALLBACK_COORDS: Dict[str, Tuple[float, float]] = {
    "한국은행": (37.561858, 126.980892),                # 서울 중구 남대문로 39
    "예금보험공사": (37.568625, 126.981092),            # 서울 중구 청계천로 30
    "서민금융진흥원": (37.567385, 126.977811),          # 서울 중구 세종대로 124 (프레스센터)
    "한국과학기술연구원(KIST)": (37.602494, 127.045698), # 서울 성북구 화랑로 14길 5
    "국토교통과학기술진흥원": (37.392490, 126.960958),   # 경기 안양시 동안구 시민대로 286
    "한국벤처투자": (37.493680, 127.011052),            # 서울 서초구 서초대로45길 16
    "한국투자공사(KIC)": (37.561334, 126.982258),        # 서울 중구 퇴계로 100 (스테이트타워 남산)
    "농협중앙회": (37.566654, 126.967502),              # 서울 중구 새문안로 16
    "대한무역투자진흥공사(KOTRA)": (37.465827, 127.058607), # 서울 서초구 헌릉로 13
    "한국국제협력단(KOICA)": (37.417845, 127.099640),    # 경기 성남시 수정구 대왕판교로 825
    "서울보증보험": (37.573432, 126.999077),            # 서울 종로구 김상옥로 29
    "한국지역난방공사": (37.386327, 127.120560),         # 경기 성남시 분당구 분당수서로 57
    "한국에너지기술평가원": (37.508214, 127.065067),     # 서울 강남구 테헤란로 114길 14
    "수협중앙회": (37.515060, 127.107268),              # 서울 송파구 오금로 62
    "한국공항공사": (37.560855, 126.801230),            # 서울 강서구 하늘길 78
    "한국철도기술연구원": (37.312516, 126.949879),       # 경기 의왕시 철도박물관로 176
    "한국마사회": (37.448161, 127.014331),              # 경기 과천시 경마공원대로 107
    "새마을금고중앙회": (37.515614, 127.066634),         # 서울 강남구 봉은사로 114길 20
    "데이터산업진흥원": (37.562135, 126.973780),         # 서울 중구 세종대로 9길 42
    "한국국방연구원": (37.590665, 127.043934),          # 서울 동대문구 회기로 37
    "한국석유관리원": (37.402400, 127.108850),          # 경기 성남시 분당구 판교역로 231
    "보건의료연구원": (37.560220, 127.084690),          # 서울 광진구 능동로 400
}

# 22개 공공기관 유력 이전 지역 생활권 정밀 거점 목록 (복수 유력 후보지 포함)
# 각 항목: {"name": 거점명, "addr": 대표지역/주소, "lat": 위도, "lng": 경도, "priority": "유력 1순위"|"복수 후보"}
TARGET_RELOCATION_HUBS: Dict[str, List[Dict[str, Any]]] = {
    "한국은행": [
        {"name": "세종 어진동 (행복도시 1생활권·금융위 인근)", "addr": "세종특별자치시 어진동", "lat": 36.5041, "lng": 127.2654, "priority": "유력 1순위"},
        {"name": "세종 나성동 중심상업지구 (2생활권)", "addr": "세종특별자치시 나성동", "lat": 36.4892, "lng": 127.2587, "priority": "복수 후보"},
        {"name": "세종 집현동 (4생활권 공동캠퍼스)", "addr": "세종특별자치시 집현동", "lat": 36.4974, "lng": 127.3266, "priority": "복수 후보"},
    ],
    "예금보험공사": [
        {"name": "세종 나성동 중심상업·업무지구", "addr": "세종특별자치시 나성동", "lat": 36.4892, "lng": 127.2587, "priority": "유력 1순위"},
        {"name": "세종 어진동 (정부세종청사 인근)", "addr": "세종특별자치시 어진동", "lat": 36.5041, "lng": 127.2654, "priority": "복수 후보"},
    ],
    "서민금융진흥원": [
        {"name": "세종 나성동 (금융정책 클러스터)", "addr": "세종특별자치시 나성동", "lat": 36.4882, "lng": 127.2602, "priority": "유력 1순위"},
        {"name": "세종 어진동 (금융위 인근)", "addr": "세종특별자치시 어진동", "lat": 36.5041, "lng": 127.2654, "priority": "복수 후보"},
    ],
    "한국과학기술연구원(KIST)": [
        {"name": "대전 유성구 가정동 (대덕연구개발특구)", "addr": "대전광역시 유성구 가정동", "lat": 36.3822, "lng": 127.3672, "priority": "유력 1순위"},
        {"name": "대전 유성구 어은동 (KAIST 인근)", "addr": "대전광역시 유성구 어은동", "lat": 36.3652, "lng": 127.3563, "priority": "복수 후보"},
        {"name": "대전 유성구 전민동 (대덕특구 연구단지)", "addr": "대전광역시 유성구 전민동", "lat": 36.3976, "lng": 127.4017, "priority": "복수 후보"},
    ],
    "국토교통과학기술진흥원": [
        {"name": "대전 유성구 대덕특구 (도룡동·가정동)", "addr": "대전광역시 유성구 도룡동", "lat": 36.3802, "lng": 127.3812, "priority": "유력 1순위"},
        {"name": "대전 서구 둔산동 (정부대전청사 인근)", "addr": "대전광역시 서구 둔산동", "lat": 36.3518, "lng": 127.3849, "priority": "복수 후보"},
    ],
    "한국벤처투자": [
        {"name": "대전 유성구 궁동 (스타트업파크)", "addr": "대전광역시 유성구 궁동", "lat": 36.3627, "lng": 127.3497, "priority": "유력 1순위"},
        {"name": "대전 서구 둔산동 업무지구", "addr": "대전광역시 서구 둔산동", "lat": 36.3518, "lng": 127.3849, "priority": "복수 후보"},
    ],
    "한국투자공사(KIC)": [
        {"name": "전주 덕진구 만성동 (전북혁신도시·국민연금 인접)", "addr": "전북특별자치도 전주시 덕진구 만성동", "lat": 35.8336, "lng": 127.0644, "priority": "유력 1순위"},
        {"name": "완주군 이서면 (전북혁신도시 금융권역)", "addr": "전북특별자치도 완주군 이서면 갈산리", "lat": 35.8266, "lng": 127.0548, "priority": "복수 후보"},
    ],
    "농협중앙회": [
        {"name": "전주 만성동 (전북혁신도시)", "addr": "전북특별자치도 전주시 덕진구 만성동", "lat": 35.8336, "lng": 127.0644, "priority": "유력 1순위"},
        {"name": "완주군 이서면 (농촌진흥청 인근)", "addr": "전북특별자치도 완주군 이서면 농생명로", "lat": 35.8278, "lng": 127.0493, "priority": "복수 후보"},
    ],
    "대한무역투자진흥공사(KOTRA)": [
        {"name": "부산 남구 문현동 (부산국제금융센터 BIFC)", "addr": "부산광역시 남구 문현금융로 40", "lat": 35.1476, "lng": 129.0652, "priority": "유력 1순위"},
        {"name": "부산 동구 초량동 (북항재개발구역)", "addr": "부산광역시 동구 충장대로 북항재개발구역", "lat": 35.1149, "lng": 129.0487, "priority": "복수 후보"},
    ],
    "한국국제협력단(KOICA)": [
        {"name": "부산 동구 북항재개발 일원", "addr": "부산광역시 동구 초량동 북항 일원", "lat": 35.1149, "lng": 129.0487, "priority": "유력 1순위"},
        {"name": "부산 해운대구 우동 (센텀시티·BEXCO)", "addr": "부산광역시 해운대구 센텀남대로", "lat": 35.1695, "lng": 129.1319, "priority": "복수 후보"},
    ],
    "서울보증보험": [
        {"name": "부산 남구 문현동 (BIFC 제2금융중심지)", "addr": "부산광역시 남구 문현동 BIFC 일원", "lat": 35.1476, "lng": 129.0652, "priority": "유력 1순위"},
    ],
    "한국지역난방공사": [
        {"name": "전남 나주시 빛가람동 (광주전남공동혁신도시·한전 인근)", "addr": "전라남도 나주시 빛가람동", "lat": 35.0161, "lng": 126.7873, "priority": "유력 1순위"},
    ],
    "한국에너지기술평가원": [
        {"name": "전남 나주시 빛가람동 (빛가람혁신도시 에너지밸리)", "addr": "전라남도 나주시 빛가람동", "lat": 35.0195, "lng": 126.7924, "priority": "유력 1순위"},
    ],
    "수협중앙회": [
        {"name": "전남 무안군 삼향읍·목포시 (남악신도시)", "addr": "전라남도 무안군 삼향읍 남악리", "lat": 34.8124, "lng": 126.4631, "priority": "유력 1순위"},
        {"name": "전남 목포시 옥암동·항만권", "addr": "전라남도 목포시 옥암동", "lat": 34.8037, "lng": 126.4337, "priority": "복수 후보"},
        {"name": "전남 나주시 빛가람동 (광주·나주권)", "addr": "전라남도 나주시 빛가람동", "lat": 35.0161, "lng": 126.7873, "priority": "복수 후보"},
    ],
    "한국공항공사": [
        {"name": "충북 청주시 청원구 내수읍 (청주국제공항 인근)", "addr": "충청북도 청주시 청원구 내수읍 오창대로 980", "lat": 36.7170, "lng": 127.4991, "priority": "유력 1순위"},
    ],
    "한국철도기술연구원": [
        {"name": "충북 청주시 흥덕구 오송읍 (오송역·철도종합시험선로)", "addr": "충청북도 청주시 흥덕구 오송읍 오송가락로 123", "lat": 36.6203, "lng": 127.3274, "priority": "유력 1순위"},
    ],
    "한국마사회": [
        {"name": "경북 영천시 금호읍 일원 (영천 렛츠런파크)", "addr": "경상북도 영천시 금호읍 성천리", "lat": 35.9154, "lng": 128.8878, "priority": "유력 1순위"},
    ],
    "새마을금고중앙회": [
        {"name": "대구 동구 신서동 (대구혁신도시·신용보증기금 인근)", "addr": "대구광역시 동구 신서동", "lat": 35.8774, "lng": 128.7267, "priority": "유력 1순위"},
        {"name": "대구 수성구 대흥동 (수성알파시티)", "addr": "대구광역시 수성구 대흥동 알파시티", "lat": 35.8396, "lng": 128.6869, "priority": "복수 후보"},
    ],
    "데이터산업진흥원": [
        {"name": "대구 수성구 대흥동 (수성알파시티 디지털·SW 산단)", "addr": "대구광역시 수성구 대흥동 수성알파시티", "lat": 35.8396, "lng": 128.6869, "priority": "유력 1순위"},
    ],
    "한국국방연구원": [
        {"name": "충남 계룡시 신도안면 일원 (계룡대 3군본부 인근)", "addr": "충청남도 계룡시 신도안면 남선리", "lat": 36.2981, "lng": 127.2371, "priority": "유력 1순위"},
    ],
    "한국석유관리원": [
        {"name": "울산 중구 우정동 (울산혁신도시·한국석유공사 인근)", "addr": "울산광역시 중구 우정동", "lat": 35.5665, "lng": 129.3177, "priority": "유력 1순위"},
        {"name": "울산 남구 석유화학단지 인근 (선암동·야음동)", "addr": "울산광역시 남구 선암동", "lat": 35.5125, "lng": 129.3356, "priority": "복수 후보"},
    ],
    "보건의료연구원": [
        {"name": "강원 원주시 반곡동 일원 (강원혁신도시·건보공단/심평원)", "addr": "강원특별자치도 원주시 반곡동", "lat": 37.3228, "lng": 127.9838, "priority": "유력 1순위"},
    ],
}


def _get_vworld_key() -> Tuple[str, str]:
    key = (os.environ.get("VWORLD_API_KEY") or "").strip()
    dom = (os.environ.get("VWORLD_DOMAIN") or "ai-auction-experts.cloud").strip()
    if not key:
        try:
            backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            if backend_dir not in sys.path:
                sys.path.insert(0, backend_dir)
            from vworld_land_service import VWORLD_API_KEY, VWORLD_DOMAIN
            key = (VWORLD_API_KEY or "").strip()
            dom = (VWORLD_DOMAIN or dom).strip()
        except Exception:
            pass
    return key, dom


def _geocode_road_address_vworld(addr: str, api_key: str, domain: str) -> Optional[Tuple[float, float]]:
    if not api_key or not addr:
        return None
    for addr_type in ("ROAD", "PARCEL"):
        try:
            url = (
                "https://api.vworld.kr/req/address?"
                + urllib.parse.urlencode({
                    "service": "address",
                    "request": "getcoord",
                    "version": "2.0",
                    "crs": "epsg:4326",
                    "address": addr,
                    "refine": "true",
                    "simple": "false",
                    "format": "json",
                    "type": addr_type,
                    "key": api_key,
                    "domain": domain,
                })
            )
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": f"https://{domain}/"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            res = data.get("response") or {}
            if res.get("status") == "OK":
                pt = (res.get("result") or {}).get("point") or {}
                lat = float(pt.get("y") or 0)
                lng = float(pt.get("x") or 0)
                if 33.0 <= lat <= 39.0 and 124.0 <= lng <= 132.0:
                    return round(lat, 6), round(lng, 6)
        except Exception:
            continue
    return None


def ensure_public_agency_relocations_table(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS public_agency_relocations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agency_name TEXT UNIQUE NOT NULL,
            region_group TEXT NOT NULL,
            current_addr TEXT NOT NULL,
            current_lat REAL NOT NULL,
            current_lng REAL NOT NULL,
            target_area_text TEXT NOT NULL,
            target_hubs_json TEXT NOT NULL,
            reason TEXT,
            geocode_source TEXT,
            updated_at TEXT
        )
        """
    )
    conn.commit()


def sync_relocations(csv_path: str, db_path: str, use_live_geocode: bool = True) -> Dict[str, Any]:
    if not os.path.exists(csv_path):
        raise FileNotFoundError(f"CSV 파일을 찾을 수 없습니다: {csv_path}")

    api_key, domain = _get_vworld_key() if use_live_geocode else ("", "")
    conn = sqlite3.connect(db_path, timeout=30)
    conn.execute("PRAGMA busy_timeout=30000;")
    ensure_public_agency_relocations_table(conn)
    cur = conn.cursor()

    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    inserted = 0
    geocoded_live = 0
    total_target_hubs = 0

    with open(csv_path, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            region_group = (row.get("권역") or "").strip()
            agency_name = (row.get("기관명") or "").strip()
            current_addr = (row.get("현재_수도권_본사_주소") or "").strip()
            target_area_text = (row.get("유력_이전_지역_생활권") or "").strip()
            reason = (row.get("선정_사유_및_특징") or "").strip()
            if not agency_name:
                continue

            coords = _geocode_road_address_vworld(current_addr, api_key, domain) if use_live_geocode else None
            if coords:
                c_lat, c_lng = coords
                geo_src = "vworld_road_geocoder"
                geocoded_live += 1
            else:
                fb = CURRENT_HQ_FALLBACK_COORDS.get(agency_name)
                if not fb:
                    raise ValueError(f"좌표 미정의 기관: {agency_name} ({current_addr})")
                c_lat, c_lng = fb
                geo_src = "verified_fallback"

            hubs = TARGET_RELOCATION_HUBS.get(agency_name, [])
            if not hubs:
                raise ValueError(f"이전예정 거점 미정의 기관: {agency_name}")
            total_target_hubs += len(hubs)

            cur.execute(
                """
                INSERT INTO public_agency_relocations
                (agency_name, region_group, current_addr, current_lat, current_lng,
                 target_area_text, target_hubs_json, reason, geocode_source, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(agency_name) DO UPDATE SET
                    region_group=excluded.region_group,
                    current_addr=excluded.current_addr,
                    current_lat=excluded.current_lat,
                    current_lng=excluded.current_lng,
                    target_area_text=excluded.target_area_text,
                    target_hubs_json=excluded.target_hubs_json,
                    reason=excluded.reason,
                    geocode_source=excluded.geocode_source,
                    updated_at=excluded.updated_at
                """,
                (
                    agency_name,
                    region_group,
                    current_addr,
                    c_lat,
                    c_lng,
                    target_area_text,
                    json.dumps(hubs, ensure_ascii=False),
                    reason,
                    geo_src,
                    now_iso,
                ),
            )
            inserted += 1

    conn.commit()
    conn.close()
    res = {
        "status": "ok",
        "agencies": inserted,
        "geocoded_live": geocoded_live,
        "total_target_hubs": total_target_hubs,
        "db_path": db_path,
    }
    print(f"[공공기관 2차 이전 매핑] 적재 완료: {res}")
    return res


def main() -> None:
    root_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    default_csv = os.path.join(root_dir, "data", "2차_공공기관_이전_예정지_매핑.csv")
    default_db = os.path.join(root_dir, "backend", "data", "map_data.db")
    parser = argparse.ArgumentParser(description="2차 공공기관 이전 예정지 DB 적재")
    parser.add_argument("--csv", default=default_csv)
    parser.add_argument("--db", default=default_db)
    parser.add_argument("--no-geocode", action="store_true")
    args = parser.parse_args()
    sync_relocations(args.csv, args.db, use_live_geocode=(not args.no_geocode))


if __name__ == "__main__":
    main()
