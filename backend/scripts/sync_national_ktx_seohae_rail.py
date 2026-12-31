# -*- coding: utf-8 -*-
"""
서해선 현황 현행화 + 서해선-경부고속선 KTX 직결선(평택 청북~화성 향남 7.35km, 2031년 개통 목표)
+ 전국 기존 KTX · SRT · ITX 고속·간선철도망을
1) data/지하철역/지하철역_예정역포함_5차철도망추가.xlsx (자동 백업 후 갱신)
2) backend/data/map_data.db (subways, subway_lines)
에 멱등하게 일괄 반영하는 스크립트.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime
from typing import Any, Dict, List, Tuple

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
PROJECT_ROOT = os.path.abspath(os.path.join(BACKEND_DIR, ".."))
EXCEL_PATH = os.path.join(PROJECT_ROOT, "data", "지하철역", "지하철역_예정역포함_5차철도망추가.xlsx")
BACKUP_PATH = os.path.join(PROJECT_ROOT, "data", "지하철역", "지하철역_예정역포함_5차철도망추가_backup_before_ktx_seohae.xlsx")
DB_PATH = os.path.join(BACKEND_DIR, "data", "map_data.db")

# Kakao Local API 전수 검증 완료 전국 주요 철도역 좌표 마스터
# (역명 -> (주소, 위도, 경도))
VERIFIED_STATIONS: Dict[str, Tuple[str, float, float]] = {
    # 수도권·서해선·KTX 직결
    "행신": ("경기 고양시 덕양구 행신동 812", 37.611926, 126.834132),
    "서울역": ("서울 중구 봉래동2가 122-11", 37.554069, 126.970703),
    "용산": ("서울 용산구 한강로3가 40-999", 37.530076, 126.964824),
    "영등포": ("서울 영등포구 영등포동 618-496", 37.515683, 126.907878),
    "광명": ("경기 광명시 일직동 276-1", 37.416196, 126.884681),
    "수원": ("경기 수원시 팔달구 매산로1가 18", 37.265790, 127.000095),
    "원시": ("경기 안산시 단원구 원시동 산단로 지하 70", 37.302624, 126.786794),
    "국제테마파크": ("경기 화성시 송산면 신외리 (국제테마파크 예정)", 37.261459, 126.794969),
    "서화성": ("경기 화성시 남양읍 문호리 (서해선 서화성역)", 37.248658, 126.786524),
    "화성시청": ("경기 화성시 남양읍 북양리 (서해선 화성시청역)", 37.189735, 126.820574),
    "향남": ("경기 화성시 향남읍 평리 (서해선 향남역)", 37.122944, 126.912827),
    "평택청북(KTX연결분기)": ("경기 평택시 청북읍 어연리·토진리 일원 (경부고속선 7.35km 직결 접속부)", 37.081000, 127.003300),
    "안중": ("경기 평택시 안중읍 송담리 (서해선 안중역)", 36.971993, 126.937995),
    "인주": ("충남 아산시 인주면 문방리 (서해선 인주역)", 36.838541, 126.881734),
    "합덕": ("충남 당진시 합덕읍 도리 (서해선 합덕역)", 36.796421, 126.798988),
    "홍성": ("충남 홍성군 홍성읍 고암리 442-3", 36.599419, 126.680538),
    # KTX 경부고속선
    "천안아산": ("충남 아산시 배방읍 장재리 364-4", 36.794345, 127.104444),
    "오송": ("충북 청주시 흥덕구 오송읍 봉산리 370-31", 36.620087, 127.327603),
    "대전": ("대전 동구 정동 1-1", 36.332294, 127.434645),
    "김천구미": ("경북 김천시 남면 옥산리 787-1", 36.113546, 128.181004),
    "서대구": ("대구 서구 이현동 232-1", 35.881347, 128.540007),
    "동대구": ("대구 동구 신암동 294", 35.879324, 128.628394),
    "경주": ("경북 경주시 건천읍 화천리 1010", 35.798377, 129.138999),
    "울산": ("울산 울주군 삼남읍 신화리 88", 35.551427, 129.138599),
    "부산": ("부산 동구 초량동 1187-1", 35.115203, 129.041550),
    "포항": ("경북 포항시 북구 흥해읍 이인리 137-1", 36.071605, 129.341928),
    # KTX 호남고속선
    "공주": ("충남 공주시 이인면 신영리 167-1", 36.332487, 127.096833),
    "익산": ("전북특별자치도 익산시 창인동2가 1", 35.940533, 126.945717),
    "정읍": ("전북특별자치도 정읍시 연지동 343-380", 35.575507, 126.842250),
    "광주송정": ("광주 광산구 송정동 1003-1", 35.137668, 126.790805),
    "나주": ("전남 나주시 송월동 409-1", 35.014065, 126.717195),
    "목포": ("전남 목포시 호남동 1-867", 34.791134, 126.386575),
    # KTX 전라선
    "전주": ("전북특별자치도 전주시 덕진구 우아동3가 235-10", 35.849853, 127.161803),
    "남원": ("전북특별자치도 남원시 신정동 521-1", 35.411232, 127.361390),
    "곡성": ("전남 곡성군 곡성읍 읍내리 53-6", 35.283610, 127.303684),
    "구례구": ("전남 순천시 황전면 선변리 850-2", 35.163430, 127.452579),
    "순천": ("전남 순천시 덕암동 188-100", 34.945802, 127.503085),
    "여천": ("전남 여수시 여천동 903-19", 34.779133, 127.664168),
    "여수엑스포": ("전남 여수시 덕충동 61-7", 34.753067, 127.748641),
    # KTX 강릉선·동해지선
    "청량리": ("서울 동대문구 전농동 591-92", 37.579970, 127.047736),
    "상봉": ("서울 중랑구 상봉동 100-9", 37.596903, 127.085657),
    "양평": ("경기 양평군 양평읍 양근리 130-37", 37.492793, 127.491362),
    "서원주": ("강원특별자치도 원주시 지정면 간현리 1132", 37.349047, 127.839945),
    "만종": ("강원특별자치도 원주시 호저면 만종리 999-2", 37.353697, 127.892993),
    "횡성": ("강원특별자치도 횡성군 횡성읍 생운리 246-13", 37.483100, 128.010038),
    "둔내": ("강원특별자치도 횡성군 둔내면 자포곡리 산 165-2", 37.510318, 128.221216),
    "평창": ("강원특별자치도 평창군 용평면 재산리 1427-84", 37.562387, 128.429740),
    "진부(오대산)": ("강원특별자치도 평창군 진부면 송정리 산 169-4", 37.642737, 128.574497),
    "강릉": ("강원특별자치도 강릉시 교동 118", 37.764524, 128.899628),
    "정동진": ("강원특별자치도 강릉시 강동면 정동진리 303", 37.691430, 129.032690),
    "묵호": ("강원특별자치도 동해시 발한동 196-1", 37.546824, 129.107692),
    "동해": ("강원특별자치도 동해시 송정동 산 24-22", 37.498198, 129.123794),
    # KTX 중앙선(이음)
    "원주": ("강원특별자치도 원주시 무실동 773-5", 37.315907, 127.921888),
    "제천": ("충북 제천시 영천동 1381-1", 37.127865, 128.205501),
    "단양": ("충북 단양군 단양읍 증도리 산 1-1", 36.973247, 128.343701),
    "풍기": ("경북 영주시 풍기읍 서부리 70", 36.873856, 128.524441),
    "영주": ("경북 영주시 휴천동 257", 36.811066, 128.625018),
    "안동": ("경북 안동시 송현동 648", 36.574462, 128.674877),
    "의성": ("경북 의성군 의성읍 후죽리 829-2", 36.353796, 128.693483),
    "영천": ("경북 영천시 완산동 891-2", 35.959521, 128.939165),
    "태화강": ("울산 남구 삼산동 8-26", 35.538841, 129.353332),
    "부전": ("부산 부산진구 부전동 280-76", 35.164651, 129.060120),
    # KTX 경전선
    "밀양": ("경남 밀양시 가곡동 662-143", 35.474524, 128.771193),
    "진영": ("경남 김해시 진영읍 설창리 131-1", 35.298577, 128.773928),
    "창원중앙": ("경남 창원시 의창구 용동 산 32-9", 35.242350, 128.701307),
    "창원": ("경남 창원시 의창구 동정동 708-63", 35.257454, 128.606627),
    "마산": ("경남 창원시 마산회원구 합성동 764-3", 35.236141, 128.577029),
    "진주": ("경남 진주시 가좌동 68-10", 35.150713, 128.117917),
    # SRT 수서고속철도
    "수서": ("서울 강남구 수서동 214-16", 37.485496, 127.104371),
    "동탄": ("경기 화성시 동탄구 여울동 967-164", 37.199943, 127.095738),
    "평택지제": ("경기 평택시 지제동 559-4", 37.018782, 127.069833),
    # ITX-청춘
    "옥수": ("서울 성동구 옥수동 168-1", 37.541566, 127.017394),
    "왕십리": ("서울 성동구 행당동 192", 37.561268, 127.037103),
    "퇴계원": ("경기 남양주시 퇴계원읍 퇴계원리 218-142", 37.648266, 127.143537),
    "사릉": ("경기 남양주시 진건읍 사능리 605-3", 37.651124, 127.176926),
    "평내호평": ("경기 남양주시 평내동 660", 37.653214, 127.244439),
    "마석": ("경기 남양주시 화도읍 마석우리 222-2", 37.652792, 127.311687),
    "청평": ("경기 가평군 청평면 청평리 174", 37.735516, 127.426623),
    "가평": ("경기 가평군 가평읍 달전리 603-2", 37.814520, 127.510739),
    "강촌": ("강원특별자치도 춘천시 남산면 방곡리 409", 37.805722, 127.634152),
    "남춘천": ("강원특별자치도 춘천시 퇴계동 633-2", 37.864054, 127.723819),
    "춘천": ("강원특별자치도 춘천시 근화동 190", 37.884513, 127.716699),
    # ITX-새마을·마음 (경부·호남·장항선)
    "평택": ("경기 평택시 평택동 185-579", 36.990645, 127.085570),
    "천안": ("충남 천안시 동남구 대흥동 57-1", 36.809079, 127.146773),
    "조치원": ("세종특별자치시 조치원읍 원리 141-62", 36.601080, 127.296267),
    "영동": ("충북 영동군 영동읍 계산리 205-1", 36.172087, 127.786282),
    "김천": ("경북 김천시 평화동 264-1", 36.123463, 128.114703),
    "구미": ("경북 구미시 원평동 1008-1", 36.128272, 128.331016),
    "대구": ("대구 북구 칠성동2가 302-155", 35.876169, 128.595842),
    "경산": ("경북 경산시 사정동 84-1", 35.819364, 128.727618),
    "구포": ("부산 북구 구포동 1060-470", 35.205481, 128.997114),
    "서대전": ("대전 중구 오류동 74", 36.322492, 127.403306),
    "계룡": ("충남 계룡시 두마면 두계리 136-149", 36.272987, 127.265254),
    "논산": ("충남 논산시 반월동 33-59", 36.207282, 127.092485),
    "김제": ("전북특별자치도 김제시 신풍동 13-1", 35.792480, 126.902986),
    "장성": ("전남 장성군 장성읍 영천리 1273-5", 35.300022, 126.780194),
    "광주": ("광주 북구 중흥동 611-14", 35.165300, 126.909334),
    "아산": ("충남 아산시 배방읍 장재리 268", 36.792124, 127.104062),
    "온양온천": ("충남 아산시 온천동 56-9", 36.780505, 127.003186),
    "예산": ("충남 예산군 예산읍 산성리 358-8", 36.686694, 126.828888),
    "대천": ("충남 보령시 내항동 336-11", 36.341640, 126.586421),
    "장항": ("충남 서천군 마서면 덕암리 415", 36.039872, 126.714944),
    "군산": ("전북특별자치도 군산시 내흥동 474-14", 35.999253, 126.759789),
}


def _coord(name: str) -> List[float]:
    _, la, lo = VERIFIED_STATIONS[name]
    return [round(la, 6), round(lo, 6)]


# 전국 고속·간선철도 및 서해선 KTX 직결선 마스터 정의
# branches: List[List[str]] (각 분기/구간별 역명 시퀀스)
# stations_meta: List[Tuple[역명표기, 키, 상태, 확정상태, 근거, 메모]]
NATIONAL_RAIL_SPECS: List[Dict[str, Any]] = [
    {
        "region": "고속·광역철도(예정·직결)",
        "line": "서해선 KTX 직결선",
        "line_status": "개발 예정 (2031년 개통 목표 · 청북~향남 7.35km · 7,299억 원)",
        "confirm": "예타통과·추진(2031목표)",
        "basis": "서해선-경부고속선 직결사업 (총사업비 7,299억 원 · 홍성~용산 45분)",
        "note": "평택 청북~화성 향남 7.35km 신설 연결선으로 서해선과 경부고속선(KTX) 직결 · 홍성~용산 약 45분",
        "branches": [
            ["홍성", "합덕", "인주", "안중", "향남", "평택청북(KTX연결분기)", "광명", "용산"],
        ],
        "station_list": [
            ("홍성(서해선KTX)", "홍성", "개발 예정 (2031 서해선 KTX 직결 · 용산 45분)", "홍성역 KTX 직결 시종점"),
            ("합덕(서해선KTX)", "합덕", "개발 예정 (2031 서해선 KTX 직결)", "당진 합덕역 서해선 KTX 경유"),
            ("인주(서해선KTX)", "인주", "개발 예정 (2031 서해선 KTX 직결)", "아산 인주역 서해선 KTX 경유"),
            ("안중(서해선KTX)", "안중", "개발 예정 (2031 서해선 KTX 직결)", "평택 안중역 서해선 KTX 정차"),
            ("향남(서해선KTX분기)", "향남", "개발 예정 (2031 서해선 KTX 직결 · 7.35km 시점)", "화성 향남~평택 청북 7.35km 연결선 시점"),
            ("평택청북(KTX연결접속부)", "평택청북(KTX연결분기)", "개발 예정 (2031 서해선-경부고속선 접속부 · 7.35km)", "평택 청북 경부고속선 직결 접속부 (7,299억 원)"),
            ("광명(서해선KTX)", "광명", "개발 예정 (2031 서해선 KTX 직결 경유)", "경부고속선 합류 후 광명역 경유"),
            ("용산(서해선KTX)", "용산", "개발 예정 (2031 서해선 KTX 직결 · 홍성 45분)", "서해선 KTX 서울 도심 종점(홍성~용산 약 45분)"),
        ],
        "branch_markers": [
            {"name": "향남 분기(서해선)", "lat": VERIFIED_STATIONS["향남"][1], "lng": VERIFIED_STATIONS["향남"][2]},
            {"name": "평택 청북 경부고속선 접속부(7.35km)", "lat": VERIFIED_STATIONS["평택청북(KTX연결분기)"][1], "lng": VERIFIED_STATIONS["평택청북(KTX연결분기)"][2]},
        ],
    },
    {
        "region": "고속철도(KTX)",
        "line": "KTX 경부고속선",
        "line_status": "정상 운영 중",
        "confirm": "기존운영",
        "basis": "코레일 KTX 경부고속선 (행신·서울·용산~대전~동대구~부산 + 수원경유)",
        "note": "대한민국 핵심 고속철도 본선 · 평택 청북(서해선 KTX 접속예정)·천안아산·오송(호남선 분기)",
        "branches": [
            ["행신", "서울역", "용산", "영등포", "광명", "평택청북(KTX연결분기)", "천안아산", "오송", "대전", "김천구미", "서대구", "동대구", "경주", "울산", "부산"],
            ["영등포", "수원", "대전"],
        ],
        "station_list": [
            (nm, nm, "정상 운영 중", f"KTX 경부고속선 정차역 ({idx})")
            for idx, nm in enumerate(
                ["행신", "서울역", "용산", "영등포", "광명", "수원", "천안아산", "오송", "대전", "김천구미", "서대구", "동대구", "경주", "울산", "부산"],
                1,
            )
        ],
        "branch_markers": [
            {"name": "오송(호남고속선 분기)", "lat": VERIFIED_STATIONS["오송"][1], "lng": VERIFIED_STATIONS["오송"][2]},
            {"name": "동대구(경전·포항 분기)", "lat": VERIFIED_STATIONS["동대구"][1], "lng": VERIFIED_STATIONS["동대구"][2]},
        ],
    },
    {
        "region": "고속철도(KTX)",
        "line": "KTX 호남고속선",
        "line_status": "정상 운영 중",
        "confirm": "기존운영",
        "basis": "코레일 KTX 호남고속선 (오송~공주~익산~정읍~광주송정~나주~목포)",
        "note": "오송역에서 경부고속선과 분기 · 익산역에서 전라선 KTX 분기",
        "branches": [
            ["오송", "공주", "익산", "정읍", "광주송정", "나주", "목포"],
        ],
        "station_list": [
            (nm, nm, "정상 운영 중", f"KTX 호남고속선 정차역 ({idx})")
            for idx, nm in enumerate(["오송", "공주", "익산", "정읍", "광주송정", "나주", "목포"], 1)
        ],
        "branch_markers": [
            {"name": "익산(전라선 분기)", "lat": VERIFIED_STATIONS["익산"][1], "lng": VERIFIED_STATIONS["익산"][2]},
        ],
    },
    {
        "region": "고속철도(KTX)",
        "line": "KTX 전라선",
        "line_status": "정상 운영 중",
        "confirm": "기존운영",
        "basis": "코레일 KTX 전라선 (익산~전주~남원~곡성~구례구~순천~여천~여수엑스포)",
        "note": "익산역 호남고속선 직결 · 전주·순천·여수엑스포 연결",
        "branches": [
            ["익산", "전주", "남원", "곡성", "구례구", "순천", "여천", "여수엑스포"],
        ],
        "station_list": [
            (nm, nm, "정상 운영 중", f"KTX 전라선 정차역 ({idx})")
            for idx, nm in enumerate(["익산", "전주", "남원", "곡성", "구례구", "순천", "여천", "여수엑스포"], 1)
        ],
        "branch_markers": [],
    },
    {
        "region": "고속철도(KTX)",
        "line": "KTX 강릉선",
        "line_status": "정상 운영 중",
        "confirm": "기존운영",
        "basis": "코레일 KTX-이음 강릉선 (서울~청량리~양평~만종~횡성~평창~진부~강릉 + 동해지선)",
        "note": "강릉 본선 + 정동진·묵호·동해 지선 운영 중",
        "branches": [
            ["서울역", "청량리", "상봉", "양평", "서원주", "만종", "횡성", "둔내", "평창", "진부(오대산)", "강릉"],
            ["진부(오대산)", "정동진", "묵호", "동해"],
        ],
        "station_list": [
            (nm, nm, "정상 운영 중", f"KTX 강릉선·동해지선 정차역 ({idx})")
            for idx, nm in enumerate(
                ["서울역", "청량리", "상봉", "양평", "서원주", "만종", "횡성", "둔내", "평창", "진부(오대산)", "강릉", "정동진", "묵호", "동해"],
                1,
            )
        ],
        "branch_markers": [
            {"name": "진부(강릉·동해 분기)", "lat": VERIFIED_STATIONS["진부(오대산)"][1], "lng": VERIFIED_STATIONS["진부(오대산)"][2]},
        ],
    },
    {
        "region": "고속철도(KTX)",
        "line": "KTX 중앙선(이음)",
        "line_status": "정상 운영 중",
        "confirm": "기존운영",
        "basis": "코레일 KTX-이음 중앙선 전 구간 개통 (청량리~원주~제천~영주~안동~영천~경주~태화강~부전)",
        "note": "청량리~부산 부전역 KTX-이음 전 구간 개통 운영 중",
        "branches": [
            ["청량리", "양평", "서원주", "원주", "제천", "단양", "풍기", "영주", "안동", "의성", "영천", "경주", "태화강", "부전"],
        ],
        "station_list": [
            (nm, nm, "정상 운영 중", f"KTX 중앙선(이음) 정차역 ({idx})")
            for idx, nm in enumerate(
                ["청량리", "양평", "서원주", "원주", "제천", "단양", "풍기", "영주", "안동", "의성", "영천", "경주", "태화강", "부전"],
                1,
            )
        ],
        "branch_markers": [],
    },
    {
        "region": "고속철도(KTX)",
        "line": "KTX 경전선·포항선",
        "line_status": "정상 운영 중",
        "confirm": "기존운영",
        "basis": "코레일 KTX 경전선(동대구~밀양~진영~창원중앙~창원~마산~진주) · 동해선(동대구~포항)",
        "note": "동대구역에서 경부고속선과 직결 · 창원/마산/진주 및 포항 연결",
        "branches": [
            ["동대구", "밀양", "진영", "창원중앙", "창원", "마산", "진주"],
            ["동대구", "경주", "포항"],
        ],
        "station_list": [
            (nm, nm, "정상 운영 중", f"KTX 경전선·포항선 정차역 ({idx})")
            for idx, nm in enumerate(["동대구", "밀양", "진영", "창원중앙", "창원", "마산", "진주", "포항"], 1)
        ],
        "branch_markers": [],
    },
    {
        "region": "고속철도(SRT)",
        "line": "SRT 수서고속철도",
        "line_status": "정상 운영 중",
        "confirm": "기존운영",
        "basis": "SRT 수서평택고속선 (수서~동탄~평택지제~천안아산 경부·호남·전라·경전·동해 직결)",
        "note": "수서~동탄~평택지제 전용선로 · 평택분기점에서 경부고속선(천안아산~부산/목포/여수/진주/포항) 직결",
        "branches": [
            ["수서", "동탄", "평택지제", "천안아산"],
        ],
        "station_list": [
            (nm, nm, "정상 운영 중", f"SRT 수서고속철도 정차역 ({idx})")
            for idx, nm in enumerate(["수서", "동탄", "평택지제", "천안아산"], 1)
        ],
        "branch_markers": [
            {"name": "평택지제(경부고속선 합류)", "lat": VERIFIED_STATIONS["평택지제"][1], "lng": VERIFIED_STATIONS["평택지제"][2]},
        ],
    },
    {
        "region": "간선철도(ITX)",
        "line": "ITX-청춘",
        "line_status": "정상 운영 중",
        "confirm": "기존운영",
        "basis": "코레일 ITX-청춘 (용산~청량리~평내호평~마석~가평~남춘천~춘천)",
        "note": "경춘선 준고속 간선열차 ITX-청춘 정상 운영 중",
        "branches": [
            ["용산", "옥수", "왕십리", "청량리", "퇴계원", "사릉", "평내호평", "마석", "청평", "가평", "강촌", "남춘천", "춘천"],
        ],
        "station_list": [
            (nm, nm, "정상 운영 중", f"ITX-청춘 정차역 ({idx})")
            for idx, nm in enumerate(
                ["용산", "옥수", "왕십리", "청량리", "퇴계원", "사릉", "평내호평", "마석", "청평", "가평", "강촌", "남춘천", "춘천"],
                1,
            )
        ],
        "branch_markers": [],
    },
    {
        "region": "간선철도(ITX)",
        "line": "ITX-새마을·마음(경부·호남·장항)",
        "line_status": "정상 운영 중",
        "confirm": "기존운영",
        "basis": "코레일 ITX-새마을·ITX-마음 경부선·호남선·장항선 주요 정차역",
        "note": "서울·용산~수원~평택~천안~대전~대구~부산 / 서대전~논산~익산~광주 / 천안~온양온천~홍성~대천~장항~군산~익산",
        "branches": [
            ["서울역", "영등포", "수원", "평택", "천안", "조치원", "대전", "영동", "김천", "구미", "대구", "동대구", "경산", "밀양", "구포", "부산"],
            ["용산", "영등포", "수원", "평택", "천안", "조치원", "서대전", "계룡", "논산", "익산", "김제", "정읍", "장성", "광주송정", "광주"],
            ["천안", "아산", "온양온천", "예산", "홍성", "대천", "장항", "군산", "익산"],
        ],
        "station_list": [
            (nm, nm, "정상 운영 중", f"ITX-새마을·마음 정차역 ({idx})")
            for idx, nm in enumerate(
                [
                    "서울역", "용산", "영등포", "수원", "평택", "천안", "조치원", "대전",
                    "영동", "김천", "구미", "대구", "동대구", "경산", "밀양", "구포", "부산",
                    "서대전", "계룡", "논산", "익산", "김제", "정읍", "장성", "광주송정", "광주",
                    "아산", "온양온천", "예산", "홍성", "대천", "장항", "군산",
                ],
                1,
            )
        ],
        "branch_markers": [],
    },
]

# 삭제할 구버전 스텁 노선명 + 멱등 교체 대상 노선명
LEGACY_STUB_LINES = {"KTX", "SRT", "ITX"}
MANAGED_NEW_LINES = {sp["line"] for sp in NATIONAL_RAIL_SPECS}
SEOHAE_OPENED_2024 = {"서화성", "화성시청", "향남", "안중", "인주", "합덕", "홍성"}


def update_excel() -> Dict[str, Any]:
    if not os.path.exists(EXCEL_PATH):
        raise FileNotFoundError(f"Excel not found: {EXCEL_PATH}")
    if not os.path.exists(BACKUP_PATH):
        shutil.copy2(EXCEL_PATH, BACKUP_PATH)
        print(f"[Backup] Saved {BACKUP_PATH}")

    wb = openpyxl.load_workbook(EXCEL_PATH)
    ws = wb["전국_노선망_종합분석"]

    # 1) 기존 서해선 충남 구간 현행화 + 구버전 KTX/SRT/ITX 스텁 및 기존 관리 노선 삭제
    rows_to_delete = []
    seohae_updated = 0
    for r_idx in range(4, ws.max_row + 1):
        line_val = str(ws.cell(r_idx, 2).value or "").strip()
        st_val = str(ws.cell(r_idx, 3).value or "").strip()
        if line_val in LEGACY_STUB_LINES or line_val in MANAGED_NEW_LINES:
            rows_to_delete.append(r_idx)
        elif line_val == "서해선":
            if st_val in SEOHAE_OPENED_2024:
                ws.cell(r_idx, 7).value = "정상 운영 중 (2024.11 개통)"
                ws.cell(r_idx, 8).value = "기존운영(2024.11개통)"
                ws.cell(r_idx, 9).value = "2024-11-02 서해선 서화성~홍성 개통"
                ws.cell(r_idx, 10).value = "서해선(대곡~홍성 131km) 충남·화성 운영구간"
                seohae_updated += 1
            elif st_val == "국제테마파크":
                ws.cell(r_idx, 7).value = "개발 예정 (2026 상반기 직결 목표 · 신안산선 공용)"
                ws.cell(r_idx, 8).value = "직결공사중(2026상반기)"
                ws.cell(r_idx, 9).value = "서화성~원시 약 10km 직결 공사중 (현재 셔틀버스 운행)"
                ws.cell(r_idx, 10).value = "신안산선 공용구간 · 2026년 상반기 완전 직결 운행 목표"
                seohae_updated += 1

    for r_idx in reversed(rows_to_delete):
        ws.delete_rows(r_idx, 1)

    # 2) 전국 KTX · SRT · ITX + 서해선 KTX 직결선 행 추가
    added_rows = 0
    font_norm = Font(name="맑은 고딕", size=10)
    fill_ktx_link = PatternFill(start_color="FFE4E6", end_color="FFE4E6", fill_type="solid")
    fill_express = PatternFill(start_color="EFF6FF", end_color="EFF6FF", fill_type="solid")

    for spec in NATIONAL_RAIL_SPECS:
        is_planned = "예정" in spec["line_status"]
        fill = fill_ktx_link if is_planned else fill_express
        for idx, (disp_nm, st_key, st_status, memo) in enumerate(spec["station_list"], 1):
            addr, lat, lng = VERIFIED_STATIONS[st_key]
            row_vals = [
                spec["region"],
                spec["line"],
                disp_nm,
                addr,
                round(lat, 6),
                round(lng, 6),
                st_status,
                spec["confirm"],
                spec["basis"],
                f"#{idx} {memo}",
            ]
            ws.append(row_vals)
            cur_r = ws.max_row
            for c_idx in range(1, 11):
                cell = ws.cell(cur_r, c_idx)
                cell.font = font_norm
                cell.fill = fill
            added_rows += 1

    # 3) 요약 시트에도 서해선 KTX 직결선 & 전국 고속철도 요약 반영
    if "5차국가철도망_핵심요약" in wb.sheetnames:
        ws_sum = wb["5차국가철도망_핵심요약"]
        exists_seohae_ktx = any(
            str(ws_sum.cell(r, 2).value or "").strip() == "서해선 KTX 직결선"
            for r in range(2, ws_sum.max_row + 1)
        )
        if not exists_seohae_ktx:
            ws_sum.append([
                "수도권·충청 직결",
                "서해선 KTX 직결선",
                "홍성 ~ 합덕 ~ 인주 ~ 안중 ~ 향남 ~ 평택청북(7.35km 연결선) ~ 경부고속선 ~ 광명 ~ 용산",
                "2031년 개통 목표 · 총사업비 7,299억 원 · 홍성~용산 약 45분 (장항선 대비 1시간 15분 단축)",
                "예타통과·추진",
                "서화성~원시 10km는 2026 상반기 완전 직결 목표",
            ])

    wb.save(EXCEL_PATH)
    wb.close()
    return {
        "deleted_legacy_rows": len(rows_to_delete),
        "seohae_updated_rows": seohae_updated,
        "added_rail_rows": added_rows,
        "excel_path": EXCEL_PATH,
    }


def update_db() -> Dict[str, Any]:
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=60000;")
    cur = conn.cursor()

    # ------------------------------------------------------------------
    # 1) 서해선 현황 현행화 (subways + subway_lines)
    # ------------------------------------------------------------------
    for st_name in SEOHAE_OPENED_2024:
        cur.execute(
            "UPDATE subways SET status = '정상 운영 중 (2024.11 개통)' WHERE line = '서해선' AND name = ?",
            (st_name,),
        )
    cur.execute(
        "UPDATE subways SET status = '개발 예정 (2026 상반기 직결 목표 · 신안산선 공용)' "
        "WHERE line = '서해선' AND name = '국제테마파크'"
    )

    # 기존 서해선 subway_lines 좌표 재구성:
    # - 정상 운영 중: [대곡~원시 기존 수도권 선형, 서화성~화성시청~향남~안중~인주~합덕~홍성 2024.11 개통 선형]
    # - 개발 예정 (2026 상반기 직결 목표): [원시~국제테마파크~서화성 10km 공사구간]
    row_metro = cur.execute(
        "SELECT coordinates_json FROM subway_lines WHERE line = '서해선' AND status NOT LIKE '%예정%' LIMIT 1"
    ).fetchone()
    metro_coords = json.loads(row_metro[0]) if (row_metro and row_metro[0]) else []
    # 3D로 이미 변환되어 있을 수 있으므로 첫 세그먼트(대곡~원시)만 추출
    if metro_coords and isinstance(metro_coords[0][0], list):
        metro_coords = metro_coords[0]
    south_opened_coords = [
        _coord("서화성"),
        _coord("화성시청"),
        _coord("향남"),
        _coord("안중"),
        _coord("인주"),
        _coord("합덕"),
        _coord("홍성"),
    ]
    direct_gap_coords = [
        _coord("원시"),
        _coord("국제테마파크"),
        _coord("서화성"),
    ]

    cur.execute("DELETE FROM subway_lines WHERE line = '서해선'")
    cur.execute(
        "INSERT INTO subway_lines (line, status, coordinates_json, branches_json) VALUES (?, ?, ?, ?)",
        (
            "서해선",
            "정상 운영 중 (대곡~원시 · 서화성~홍성 2024.11 개통)",
            json.dumps([metro_coords, south_opened_coords] if metro_coords else [south_opened_coords], ensure_ascii=False),
            json.dumps([{"name": "향남(서해선 KTX 직결 분기예정)", "lat": VERIFIED_STATIONS["향남"][1], "lng": VERIFIED_STATIONS["향남"][2]}], ensure_ascii=False),
        ),
    )
    cur.execute(
        "INSERT INTO subway_lines (line, status, coordinates_json, branches_json) VALUES (?, ?, ?, ?)",
        (
            "서해선",
            "개발 예정 (2026 상반기 직결 목표 · 원시~서화성 10km · 신안산선 공용)",
            json.dumps(direct_gap_coords, ensure_ascii=False),
            "[]",
        ),
    )

    # ------------------------------------------------------------------
    # 2) 구버전 KTX/SRT/ITX 스텁 삭제 + 전국 KTX·SRT·ITX·서해선 KTX 직결선 멱등 적재
    # ------------------------------------------------------------------
    all_target_lines = list(LEGACY_STUB_LINES | MANAGED_NEW_LINES)
    ph = ",".join("?" * len(all_target_lines))
    cur.execute(f"DELETE FROM subways WHERE line IN ({ph})", all_target_lines)
    cur.execute(f"DELETE FROM subway_lines WHERE line IN ({ph})", all_target_lines)

    st_inserted = 0
    ln_inserted = 0
    for spec in NATIONAL_RAIL_SPECS:
        line_name = spec["line"]
        line_status = spec["line_status"]
        branch_coords = [[_coord(st_key) for st_key in br] for br in spec["branches"]]
        coords_payload = branch_coords[0] if len(branch_coords) == 1 else branch_coords

        cur.execute(
            "INSERT INTO subway_lines (line, status, coordinates_json, branches_json) VALUES (?, ?, ?, ?)",
            (
                line_name,
                line_status,
                json.dumps(coords_payload, ensure_ascii=False),
                json.dumps(spec.get("branch_markers") or [], ensure_ascii=False),
            ),
        )
        ln_inserted += 1

        for disp_nm, st_key, st_status, _ in spec["station_list"]:
            addr, lat, lng = VERIFIED_STATIONS[st_key]
            cur.execute(
                "INSERT INTO subways (line, name, address, lat, lng, status) VALUES (?, ?, ?, ?, ?, ?)",
                (line_name, disp_nm, addr, round(lat, 6), round(lng, 6), st_status),
            )
            st_inserted += 1

    conn.commit()
    total_st = cur.execute("SELECT COUNT(*) FROM subways").fetchone()[0]
    total_ln = cur.execute("SELECT COUNT(*) FROM subway_lines").fetchone()[0]
    conn.close()
    return {
        "stations_inserted": st_inserted,
        "lines_inserted": ln_inserted,
        "db_total_subways": total_st,
        "db_total_subway_lines": total_ln,
    }


if __name__ == "__main__":
    ex_res = update_excel()
    print("[EXCEL_UPDATED]", json.dumps(ex_res, ensure_ascii=False))
    db_res = update_db()
    print("[DB_UPDATED]", json.dumps(db_res, ensure_ascii=False))
