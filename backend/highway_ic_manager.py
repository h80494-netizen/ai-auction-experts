# -*- coding: utf-8 -*-
"""
기존도로(운영 중 고속도로·도시고속화도로) 및 최근 예정도로(신설·공사·실시계획고시·환경영향평가) IC/JCT 위치 관리 모듈
- QGIS 지오레퍼런싱 매뉴얼 호환:
  * EPSG:5186 (Korea 2000 / Central Belt 2010: X_5186, Y_5186) <-> EPSG:4326 (WGS84: 경도_Lon, 위도_Lat) 정밀 양방향 변환
  * 예정IC_위치.shp (.zip / .shp / .gpkg / .geojson / .csv) 필드 자동 인식:
    IC_명칭(가칭 포함), 노선명, 상태(기존/예정), 행정동명, 측점(STA), X_5186, Y_5186, 경도_Lon, 위도_Lat
"""

import os
import re
import io
import csv
import math
import json
import time
import shutil
import sqlite3
import zipfile
import logging
import tempfile
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple

logger = logging.getLogger(__name__)

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BACKEND_DIR, "data", "map_data.db")
GIS_EXPORT_DIR = os.path.join(BACKEND_DIR, "data", "gis_layers")
os.makedirs(GIS_EXPORT_DIR, exist_ok=True)


# ==============================================================================
# 1. EPSG:5186 (Korea 2000 / Central Belt 2010) <-> EPSG:4326 (WGS84) 정밀 좌표 변환
#    (GRS80 타원체, 중앙자오선 127°E, 원점위도 38°N, False Easting 200,000m, False Northing 600,000m, k0=1.0)
# ==============================================================================
def wgs84_to_epsg5186(lat: float, lng: float) -> Tuple[float, float]:
    """WGS84 (위도 lat, 경도 lng) -> EPSG:5186 (X_5186 Easting, Y_5186 Northing) 변환"""
    try:
        from pyproj import Transformer
        tr = Transformer.from_crs("EPSG:4326", "EPSG:5186", always_xy=True)
        x, y = tr.transform(float(lng), float(lat))
        return round(float(x), 2), round(float(y), 2)
    except Exception:
        pass

    # Pure Python GRS80 Transverse Mercator (EPSG:5186)
    a = 6378137.0
    f = 1.0 / 298.257222101
    e2 = 2 * f - f * f
    ep2 = e2 / (1.0 - e2)
    k0 = 1.0
    lat0 = math.radians(38.0)
    lon0 = math.radians(127.0)
    fe = 200000.0
    fn = 600000.0

    def _meridian_arc(phi: float) -> float:
        e4 = e2 * e2
        e6 = e4 * e2
        return a * (
            (1.0 - e2 / 4.0 - 3.0 * e4 / 64.0 - 5.0 * e6 / 256.0) * phi
            - (3.0 * e2 / 8.0 + 3.0 * e4 / 32.0 + 45.0 * e6 / 1024.0) * math.sin(2.0 * phi)
            + (15.0 * e4 / 256.0 + 45.0 * e6 / 1024.0) * math.sin(4.0 * phi)
            - (35.0 * e6 / 3072.0) * math.sin(6.0 * phi)
        )

    phi = math.radians(float(lat))
    lam = math.radians(float(lng))
    m0 = _meridian_arc(lat0)
    m = _meridian_arc(phi)

    sin_p = math.sin(phi)
    cos_p = math.cos(phi)
    tan_p = math.tan(phi)
    t = tan_p * tan_p
    c = ep2 * cos_p * cos_p
    a_term = (lam - lon0) * cos_p
    n = a / math.sqrt(1.0 - e2 * sin_p * sin_p)

    x = fe + k0 * n * (
        a_term
        + (1.0 - t + c) * (a_term ** 3) / 6.0
        + (5.0 - 18.0 * t + t * t + 72.0 * c - 58.0 * ep2) * (a_term ** 5) / 120.0
    )
    y = fn + k0 * (
        m - m0
        + n * tan_p * (
            (a_term ** 2) / 2.0
            + (5.0 - t + 9.0 * c + 4.0 * c * c) * (a_term ** 4) / 24.0
            + (61.0 - 58.0 * t + t * t + 600.0 * c - 330.0 * ep2) * (a_term ** 6) / 720.0
        )
    )
    return round(x, 2), round(y, 2)


def epsg5186_to_wgs84(x_5186: float, y_5186: float) -> Tuple[float, float]:
    """EPSG:5186 (X_5186 Easting, Y_5186 Northing) -> WGS84 (위도 lat, 경도 lng) 변환"""
    try:
        from pyproj import Transformer
        tr = Transformer.from_crs("EPSG:5186", "EPSG:4326", always_xy=True)
        lng, lat = tr.transform(float(x_5186), float(y_5186))
        return round(float(lat), 6), round(float(lng), 6)
    except Exception:
        pass

    a = 6378137.0
    f = 1.0 / 298.257222101
    e2 = 2 * f - f * f
    ep2 = e2 / (1.0 - e2)
    k0 = 1.0
    lat0 = math.radians(38.0)
    lon0 = math.radians(127.0)
    fe = 200000.0
    fn = 600000.0

    e4 = e2 * e2
    e6 = e4 * e2
    m0 = a * (
        (1.0 - e2 / 4.0 - 3.0 * e4 / 64.0 - 5.0 * e6 / 256.0) * lat0
        - (3.0 * e2 / 8.0 + 3.0 * e4 / 32.0 + 45.0 * e6 / 1024.0) * math.sin(2.0 * lat0)
        + (15.0 * e4 / 256.0 + 45.0 * e6 / 1024.0) * math.sin(4.0 * lat0)
        - (35.0 * e6 / 3072.0) * math.sin(6.0 * lat0)
    )

    m = m0 + (float(y_5186) - fn) / k0
    e1 = (1.0 - math.sqrt(1.0 - e2)) / (1.0 + math.sqrt(1.0 - e2))
    mu = m / (a * (1.0 - e2 / 4.0 - 3.0 * e4 / 64.0 - 5.0 * e6 / 256.0))

    phi1 = (
        mu
        + (3.0 * e1 / 2.0 - 27.0 * (e1 ** 3) / 32.0) * math.sin(2.0 * mu)
        + (21.0 * (e1 ** 2) / 16.0 - 55.0 * (e1 ** 4) / 32.0) * math.sin(4.0 * mu)
        + (151.0 * (e1 ** 3) / 96.0) * math.sin(6.0 * mu)
        + (1097.0 * (e1 ** 4) / 512.0) * math.sin(8.0 * mu)
    )

    sin_p1 = math.sin(phi1)
    cos_p1 = math.cos(phi1)
    tan_p1 = math.tan(phi1)
    t1 = tan_p1 * tan_p1
    c1 = ep2 * cos_p1 * cos_p1
    n1 = a / math.sqrt(1.0 - e2 * sin_p1 * sin_p1)
    r1 = a * (1.0 - e2) / ((1.0 - e2 * sin_p1 * sin_p1) ** 1.5)
    d = (float(x_5186) - fe) / (n1 * k0)

    lat_rad = phi1 - (n1 * tan_p1 / r1) * (
        (d ** 2) / 2.0
        - (5.0 + 3.0 * t1 + 10.0 * c1 - 4.0 * c1 * c1 - 9.0 * ep2) * (d ** 4) / 24.0
        + (61.0 + 90.0 * t1 + 298.0 * c1 + 45.0 * t1 * t1 - 252.0 * ep2 - 3.0 * c1 * c1) * (d ** 6) / 720.0
    )
    lon_rad = lon0 + (
        d
        - (1.0 + 2.0 * t1 + c1) * (d ** 3) / 6.0
        + (5.0 - 2.0 * c1 + 28.0 * t1 - 3.0 * c1 * c1 + 8.0 * ep2 + 24.0 * t1 * t1) * (d ** 5) / 120.0
    ) / cos_p1

    return round(math.degrees(lat_rad), 6), round(math.degrees(lon_rad), 6)


# ==============================================================================
# 2. 기본 내장 고속도로·광역도로 IC 데이터셋 (기존 운영중 IC + 최근 예정도로 신설·공사·고시 IC)
# ==============================================================================
BUILTIN_HIGHWAY_ICS: List[Dict[str, Any]] = [
    # --- [A] 최근 예정도로 IC (신설 · 공사중 · 실시계획고시 · 환경영향평가) ---
    # 1) 서울~세종고속도로 (세종~포천고속도로 안성~구리 및 세종~안성 구간)
    {"ic_name": "강동IC", "tentative_name": "고덕강일IC(가칭)", "road_name": "서울~세종고속도로(안성~구리)", "ic_type": "예정", "stage_detail": "공사중(개통임박)", "dong_name": "서울 강동구 고덕동", "sta_info": "STA. 70+800", "completion_year": "2025~2026", "lat": 37.5642, "lng": 127.1635, "notes": "올림픽대로·강동고덕지구 직결 나들목"},
    {"ic_name": "초이IC", "tentative_name": "하남초이IC(가칭)", "road_name": "서울~세종고속도로(안성~구리)", "ic_type": "예정", "stage_detail": "공사중(개통임박)", "dong_name": "경기 하남시 초이동", "sta_info": "STA. 67+200", "completion_year": "2025~2026", "lat": 37.5378, "lng": 127.1695, "notes": "하남 초이·감북 및 위례북부 광역 연계"},
    {"ic_name": "서하남JCT", "tentative_name": "서하남분기점(신설)", "road_name": "서울~세종고속도로(안성~구리)", "ic_type": "예정", "stage_detail": "공사중", "dong_name": "경기 하남시 감일동", "sta_info": "STA. 63+500", "completion_year": "2025~2026", "lat": 37.5125, "lng": 127.1558, "notes": "수도권제1순환고속도로 교차 분기점"},
    {"ic_name": "성남IC(서울세종)", "tentative_name": "남성남·갈현IC(가칭)", "road_name": "서울~세종고속도로(안성~구리)", "ic_type": "예정", "stage_detail": "공사중", "dong_name": "경기 성남시 중원구 갈현동", "sta_info": "STA. 53+100", "completion_year": "2025~2026", "lat": 37.4162, "lng": 127.1724, "notes": "경충대로(국도3호선) 성남 갈현동 접속"},
    {"ic_name": "광주성남IC", "tentative_name": "태전·직동IC(가칭)", "road_name": "서울~세종고속도로(안성~구리)", "ic_type": "예정", "stage_detail": "공사중(개통)", "dong_name": "경기 광주시 직동", "sta_info": "STA. 47+400", "completion_year": "2025", "lat": 37.3924, "lng": 127.2045, "notes": "광주 태전·고산지구 및 성남~장호원 자동차전용도로 연계"},
    {"ic_name": "오포IC", "tentative_name": "광주오포·추자IC(가칭)", "road_name": "서울~세종고속도로(안성~구리)", "ic_type": "예정", "stage_detail": "공사중(개통)", "dong_name": "경기 광주시 오포읍 추자동", "sta_info": "STA. 40+600", "completion_year": "2025", "lat": 37.3502, "lng": 127.2348, "notes": "국지도57호선 오포·분당 직결 나들목"},
    {"ic_name": "모현IC", "tentative_name": "용인모현·북용인IC(가칭)", "road_name": "서울~세종고속도로(안성~구리)", "ic_type": "예정", "stage_detail": "공사중(개통)", "dong_name": "경기 용인시 처인구 모현읍 일산리", "sta_info": "STA. 34+800", "completion_year": "2025", "lat": 37.3245, "lng": 127.2432, "notes": "국도45호선 및 수도권제2순환(포곡) 연계"},
    {"ic_name": "동용인IC", "tentative_name": "고림·양지IC(가칭)", "road_name": "서울~세종고속도로(안성~구리)", "ic_type": "예정", "stage_detail": "실시설계/신설고시", "dong_name": "경기 용인시 처인구 고림동", "sta_info": "STA. 26+400", "completion_year": "2028 목표", "lat": 37.2485, "lng": 127.2480, "notes": "용인 국제물류4.0 단지 및 고림지구 직결 추가신설 확정 IC"},
    {"ic_name": "용인JCT", "tentative_name": "용인분기점(신설)", "road_name": "서울~세종고속도로(안성~구리)", "ic_type": "예정", "stage_detail": "공사중(개통)", "dong_name": "경기 용인시 처인구 양지면 송문리", "sta_info": "STA. 24+900", "completion_year": "2025", "lat": 37.2325, "lng": 127.2625, "notes": "영동고속도로 교차 분기점"},
    {"ic_name": "원삼IC", "tentative_name": "용인원삼·SK하이닉스IC(가칭)", "road_name": "서울~세종고속도로(안성~구리)", "ic_type": "예정", "stage_detail": "공사중(반도체핵심)", "dong_name": "경기 용인시 처인구 원삼면 학일리", "sta_info": "STA. 14+300", "completion_year": "2025~2026", "lat": 37.1578, "lng": 127.3025, "notes": "용인 SK하이닉스 반도체클러스터 직결 핵심 IC"},
    {"ic_name": "안성맞춤IC", "tentative_name": "동안성·보개IC(가칭)", "road_name": "서울~세종고속도로(안성~구리)", "ic_type": "예정", "stage_detail": "공사중(개통)", "dong_name": "경기 안성시 보개면 가율리", "sta_info": "STA. 7+200", "completion_year": "2025", "lat": 37.0585, "lng": 127.2980, "notes": "국지도57호선·국도38호선 안성 시내 및 산단 연결"},
    {"ic_name": "남안성JCT", "tentative_name": "남안성분기점(신설)", "road_name": "서울~세종고속도로(안성~구리)", "ic_type": "예정", "stage_detail": "공사중(개통)", "dong_name": "경기 안성시 금광면 장죽리", "sta_info": "STA. 0+000", "completion_year": "2025", "lat": 37.0012, "lng": 127.3110, "notes": "평택제천고속도로 교차 분기점"},
    {"ic_name": "서운입장IC", "tentative_name": "안성서운·입장IC(가칭)", "road_name": "서울~세종고속도로(세종~안성)", "ic_type": "예정", "stage_detail": "공사중", "dong_name": "경기 안성시 서운면 / 충남 천안시 입장면", "sta_info": "STA. 52+300", "completion_year": "2026~2027", "lat": 36.9355, "lng": 127.2562, "notes": "국도34호선 천안 입장·안성 서운 제4산단 연결"},
    {"ic_name": "동천안IC", "tentative_name": "성남·병천IC(가칭)", "road_name": "서울~세종고속도로(세종~안성)", "ic_type": "예정", "stage_detail": "공사중", "dong_name": "충남 천안시 동남구 성남면", "sta_info": "STA. 36+500", "completion_year": "2026~2027", "lat": 36.7582, "lng": 127.2588, "notes": "천안 제5일반산단 및 병천 연결"},
    {"ic_name": "연기IC", "tentative_name": "세종연기·전동IC(가칭)", "road_name": "서울~세종고속도로(세종~안성)", "ic_type": "예정", "stage_detail": "공사중", "dong_name": "세종특별자치시 연기면", "sta_info": "STA. 15+400", "completion_year": "2026~2027", "lat": 36.5785, "lng": 127.2695, "notes": "세종 스마트 국가산단 및 행정중심복합도시 북측 진입"},
    {"ic_name": "세종IC", "tentative_name": "세종장군IC(가칭)", "road_name": "서울~세종고속도로(세종~안성)", "ic_type": "예정", "stage_detail": "공사중", "dong_name": "세종특별자치시 장군면 하봉리", "sta_info": "STA. 4+200", "completion_year": "2026~2027", "lat": 36.4945, "lng": 127.2115, "notes": "세종 행정중심복합도시 서측 직결 나들목"},

    # 2) 수도권제2순환고속도로 (김포~파주 · 파주~양주 · 양평~이천 공사중 구간)
    {"ic_name": "월곶IC(김포파주)", "tentative_name": "김포월곶IC(가칭)", "road_name": "수도권제2순환고속도로(김포~파주)", "ic_type": "예정", "stage_detail": "공사중", "dong_name": "경기 김포시 월곶면 갈산리", "sta_info": "STA. 3+800", "completion_year": "2027 목표", "lat": 37.7115, "lng": 126.5565, "notes": "국도48호선 김포 월곶·통진 및 강화 진입 연결"},
    {"ic_name": "하성IC", "tentative_name": "김포하성IC(가칭)", "road_name": "수도권제2순환고속도로(김포~파주)", "ic_type": "예정", "stage_detail": "공사중", "dong_name": "경기 김포시 하성면 후평리", "sta_info": "STA. 12+400", "completion_year": "2027 목표", "lat": 37.7172, "lng": 126.6438, "notes": "국지도78호선 하성면·태산패밀리파크 인근"},
    {"ic_name": "운정IC(한강터널)", "tentative_name": "파주심학산·운정IC(가칭)", "road_name": "수도권제2순환고속도로(김포~파주)", "ic_type": "예정", "stage_detail": "공사중", "dong_name": "경기 파주시 연다산동·동패동", "sta_info": "STA. 20+100", "completion_year": "2027 목표", "lat": 37.7168, "lng": 126.7125, "notes": "한강 해저터널 북단 출구 · 파주 운정신도시·출판단지 직결"},
    {"ic_name": "법원IC", "tentative_name": "파주법원산단IC(가칭)", "road_name": "수도권제2순환고속도로(파주~양주)", "ic_type": "예정", "stage_detail": "공사중(개통)", "dong_name": "경기 파주시 법원읍 대능리", "sta_info": "STA. 8+500", "completion_year": "2025", "lat": 37.8445, "lng": 126.8850, "notes": "국지도56호선 파주 법원1·2일반산업단지 직결"},
    {"ic_name": "광적IC", "tentative_name": "양주광적·가납IC(가칭)", "road_name": "수도권제2순환고속도로(파주~양주)", "ic_type": "예정", "stage_detail": "공사중(개통)", "dong_name": "경기 양주시 광적면 가납리", "sta_info": "STA. 16+200", "completion_year": "2025", "lat": 37.8325, "lng": 126.9825, "notes": "국지도39호선 양주 가납·홍죽산단 연결"},
    {"ic_name": "양주IC(회암)", "tentative_name": "양주회암·옥정IC(가칭)", "road_name": "수도권제2순환고속도로(파주~양주)", "ic_type": "예정", "stage_detail": "공사중(개통)", "dong_name": "경기 양주시 회암동", "sta_info": "STA. 23+400", "completion_year": "2025", "lat": 37.8415, "lng": 127.0810, "notes": "양주 옥정·회천신도시 및 국도3호선 우회도로 직결"},
    {"ic_name": "산북IC", "tentative_name": "여주산북·상품IC(가칭)", "road_name": "수도권제2순환고속도로(양평~이천)", "ic_type": "예정", "stage_detail": "공사중", "dong_name": "경기 여주시 산북면 상품리", "sta_info": "STA. 9+600", "completion_year": "2026 목표", "lat": 37.4085, "lng": 127.4415, "notes": "국지도98호선 여주 산북면·곤지암 연결"},
    {"ic_name": "신둔하이패스IC", "tentative_name": "이천신둔IC(가칭)", "road_name": "수도권제2순환고속도로(양평~이천)", "ic_type": "예정", "stage_detail": "공사중", "dong_name": "경기 이천시 신둔면 인후리", "sta_info": "STA. 16+800", "completion_year": "2026 목표", "lat": 37.3390, "lng": 127.3980, "notes": "이천 신둔면 도예촌 및 국도3호선 연계"},

    # 3) 계양~강화고속도로 (실시설계 · 도로구역 결정고시 · 환경영향평가)
    {"ic_name": "계양IC(계양강화)", "tentative_name": "상야·계양신도시IC(가칭)", "road_name": "계양~강화고속도로", "ic_type": "예정", "stage_detail": "실시설계/환경영향평가", "dong_name": "인천 계양구 상야동", "sta_info": "STA. 1+200", "completion_year": "2031 목표", "lat": 37.5695, "lng": 126.7620, "notes": "인천 계양 3기 신도시(계양테크노밸리) 및 벌말로 직결"},
    {"ic_name": "검단IC(계양강화)", "tentative_name": "검단신도시·당하IC(가칭)", "road_name": "계양~강화고속도로", "ic_type": "예정", "stage_detail": "실시설계/환경영향평가", "dong_name": "인천 서구 당하동·마전동", "sta_info": "STA. 8+900", "completion_year": "2031 목표", "lat": 37.6012, "lng": 126.6785, "notes": "인천 검단신도시 중앙 접속 나들목"},
    {"ic_name": "한강신도시IC", "tentative_name": "김포한강·장기운양IC(가칭)", "road_name": "계양~강화고속도로", "ic_type": "예정", "stage_detail": "실시설계/환경영향평가", "dong_name": "경기 김포시 장기동·운양동", "sta_info": "STA. 14+300", "completion_year": "2031 목표", "lat": 37.6485, "lng": 126.6625, "notes": "김포한강2 콤팩트시티 및 김포한강로 연계"},
    {"ic_name": "양촌IC", "tentative_name": "김포양촌·누산IC(가칭)", "road_name": "계양~강화고속도로", "ic_type": "예정", "stage_detail": "실시설계/환경영향평가", "dong_name": "경기 김포시 양촌읍 누산리", "sta_info": "STA. 18+700", "completion_year": "2031 목표", "lat": 37.6745, "lng": 126.6180, "notes": "국도48호선 누산교차로 및 양촌·학운산단 연결"},
    {"ic_name": "마송IC", "tentative_name": "통진마송IC(가칭)", "road_name": "계양~강화고속도로", "ic_type": "예정", "stage_detail": "실시설계/환경영향평가", "dong_name": "경기 김포시 통진읍 마송리", "sta_info": "STA. 23+500", "completion_year": "2031 목표", "lat": 37.6940, "lng": 126.5820, "notes": "김포 마송택지지구 및 수도권제2순환 교차"},
    {"ic_name": "강화IC", "tentative_name": "강화선원·신정IC(가칭)", "road_name": "계양~강화고속도로", "ic_type": "예정", "stage_detail": "실시설계/환경영향평가", "dong_name": "인천 강화군 선원면 신정리", "sta_info": "STA. 29+800", "completion_year": "2031 목표", "lat": 37.7315, "lng": 126.5015, "notes": "신설 강화대교 건너 강화군 선원면 종점 IC"},

    # 4) 광명~서울고속도로 (민자 · 공사중)
    {"ic_name": "가학IC", "tentative_name": "광명가학·시흥광명신도시IC(가칭)", "road_name": "광명~서울고속도로", "ic_type": "예정", "stage_detail": "공사중", "dong_name": "경기 광명시 가학동", "sta_info": "STA. 2+100", "completion_year": "2027 목표", "lat": 37.4295, "lng": 126.8520, "notes": "광명시흥 3기 신도시 및 광명테크노밸리 직결"},
    {"ic_name": "광명IC(광명서울)", "tentative_name": "광명원광명IC(가칭)", "road_name": "광명~서울고속도로", "ic_type": "예정", "stage_detail": "공사중", "dong_name": "경기 광명시 광명동·옥길동", "sta_info": "STA. 7+400", "completion_year": "2027 목표", "lat": 37.4685, "lng": 126.8425, "notes": "제2경인고속도로 및 광명뉴타운·부천옥길 연결"},
    {"ic_name": "동부천IC", "tentative_name": "부천작동·고강IC(가칭)", "road_name": "광명~서울고속도로", "ic_type": "예정", "stage_detail": "공사중", "dong_name": "경기 부천시 오정구 작동", "sta_info": "STA. 13+200", "completion_year": "2027 목표", "lat": 37.5150, "lng": 126.8195, "notes": "부천 작동·대장신도시 동측 및 경인고속도로 연계"},
    {"ic_name": "강서IC(방화)", "tentative_name": "서울강서·방화IC(가칭)", "road_name": "광명~서울고속도로", "ic_type": "예정", "stage_detail": "공사중", "dong_name": "서울 강서구 방화동", "sta_info": "STA. 19+800", "completion_year": "2027 목표", "lat": 37.5765, "lng": 126.8140, "notes": "올림픽대로·인천국제공항고속도로(88JCT/방화대교) 직결"},

    # 5) 서부내륙고속도로 (평택~부여~익산)
    {"ic_name": "평택현덕IC", "tentative_name": "안중·현덕하이패스IC(가칭)", "road_name": "서부내륙고속도로(평택~부여)", "ic_type": "예정", "stage_detail": "실시설계/추진", "dong_name": "경기 평택시 현덕면 인광리", "sta_info": "STA. 8+200", "completion_year": "2027 목표", "lat": 36.9615, "lng": 126.9120, "notes": "평택 화양지구·현덕지구 및 안중역세권 연계"},
    {"ic_name": "영인IC", "tentative_name": "아산영인IC", "road_name": "서부내륙고속도로(평택~부여)", "ic_type": "예정", "stage_detail": "신규개통/확장", "dong_name": "충남 아산시 영인면 아산리", "sta_info": "STA. 21+500", "completion_year": "2025", "lat": 36.8695, "lng": 126.9520, "notes": "국도39호선 아산 영인·인주산단 직결"},
    {"ic_name": "아산현충사IC", "tentative_name": "염치·아산IC", "road_name": "서부내륙고속도로(평택~부여)", "ic_type": "예정", "stage_detail": "신규개통/확장", "dong_name": "충남 아산시 염치읍 방현리", "sta_info": "STA. 31+400", "completion_year": "2025", "lat": 36.8115, "lng": 126.9885, "notes": "아산 탕정디스플레이시티·아산신도시 연결"},
    {"ic_name": "예산추사고택IC", "tentative_name": "신암·예산IC", "road_name": "서부내륙고속도로(평택~부여)", "ic_type": "예정", "stage_detail": "신규개통/확장", "dong_name": "충남 예산군 신암면 오산리", "sta_info": "STA. 46+100", "completion_year": "2025", "lat": 36.7165, "lng": 126.8095, "notes": "국도32호선 예산·내포신도시 연계"},

    # 6) 송파~하남 · 서울~양평 · 화성~안성 · 남사 반도체 국가산단 등 주요 신설 예정 IC
    {"ic_name": "감일IC(송파하남)", "tentative_name": "감일·북위례IC(가칭)", "road_name": "송파~하남고속도로", "ic_type": "예정", "stage_detail": "실시설계/환경영향평가", "dong_name": "경기 하남시 감북동·감일동", "sta_info": "STA. 3+400", "completion_year": "2030 목표", "lat": 37.5085, "lng": 127.1495, "notes": "하남 감일지구·송파 오륜동 직결 3기신도시 광역교통대책"},
    {"ic_name": "교산신도시IC", "tentative_name": "하남교산·천현IC(가칭)", "road_name": "송파~하남고속도로", "ic_type": "예정", "stage_detail": "실시설계/환경영향평가", "dong_name": "경기 하남시 천현동·춘궁동", "sta_info": "STA. 9+800", "completion_year": "2030 목표", "lat": 37.5195, "lng": 127.2095, "notes": "3기 신도시 하남교산 공공주택지구 중심 나들목"},
    {"ic_name": "북광주IC(서울양평)", "tentative_name": "퇴촌·남종IC(가칭)", "road_name": "서울~양평고속도로(계획)", "ic_type": "예정", "stage_detail": "노선계획/타당성", "dong_name": "경기 광주시 퇴촌면 도수리", "sta_info": "STA. 14+500", "completion_year": "2031 목표", "lat": 37.4695, "lng": 127.3125, "notes": "국지도88호선 광주 퇴촌면 일대 계획 나들목"},
    {"ic_name": "남사반도체IC", "tentative_name": "첨단반도체국가산단·완장IC(가칭)", "road_name": "국도45호선 확장·반도체고속도로(예정)", "ic_type": "예정", "stage_detail": "국가산단고시/설계", "dong_name": "경기 용인시 처인구 남사읍 완장리·이동읍 천리", "sta_info": "STA. 11+200", "completion_year": "2029~2030 목표", "lat": 37.1365, "lng": 127.1855, "notes": "용인 이동·남사 삼성전자 첨단시스템반도체 국가산단 및 이동신도시 직결"},
    {"ic_name": "양감IC", "tentative_name": "화성양감IC(가칭)", "road_name": "화성~안성고속도로(민자추진)", "ic_type": "예정", "stage_detail": "민자적격성/설계", "dong_name": "경기 화성시 양감면 신왕리", "sta_info": "STA. 6+500", "completion_year": "2031 목표", "lat": 37.0815, "lng": 126.9485, "notes": "화성 양감·향남 제약산단 및 평택파주선 연계"},
    {"ic_name": "양성IC", "tentative_name": "안성양성·테크노밸리IC(가칭)", "road_name": "화성~안성고속도로(민자추진)", "ic_type": "예정", "stage_detail": "민자적격성/설계", "dong_name": "경기 안성시 양성면 추곡리", "sta_info": "STA. 28+400", "completion_year": "2031 목표", "lat": 37.0650, "lng": 127.2145, "notes": "안성 제5일반산단·안성테크노밸리 및 원삼 반도체축 연계"},
    {"ic_name": "범박옥길IC", "tentative_name": "부천옥길·시흥은계IC(가칭)", "road_name": "제2경인선 광역연계도로(예정)", "ic_type": "예정", "stage_detail": "광역교통계획", "dong_name": "경기 부천시 소사구 옥길동", "sta_info": "STA. 4+100", "completion_year": "2028 목표", "lat": 37.4615, "lng": 126.8215, "notes": "부천 옥길지구·시흥 은계지구 광역 진입 개선"},

    # --- [B] 기존도로 IC / JCT (운영 중 주요 고속도로·도시고속화도로 나들목) ---
    # 1) 경부고속도로 (1호선)
    {"ic_name": "양재IC", "tentative_name": "양재나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "서울 서초구 양재동", "sta_info": "STA. 416+100", "completion_year": "운영중", "lat": 37.4633, "lng": 127.0419, "notes": "양재대로·헌릉로·강남권 진입 핵심 관문"},
    {"ic_name": "판교IC", "tentative_name": "판교나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 성남시 분당구 백현동", "sta_info": "STA. 405+500", "completion_year": "운영중", "lat": 37.3986, "lng": 127.0997, "notes": "판교제1·2테크노밸리 및 분당신도시 직결"},
    {"ic_name": "판교JCT", "tentative_name": "판교분기점", "road_name": "경부고속도로·수도권제1순환", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 성남시 수정구 금토동", "sta_info": "STA. 406+300", "completion_year": "운영중", "lat": 37.4072, "lng": 127.0968, "notes": "경부고속도로·수도권제1순환고속도로 교차"},
    {"ic_name": "서울TG(죽전)", "tentative_name": "서울요금소·죽전하이패스", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 성남시 분당구 궁내동", "sta_info": "STA. 398+200", "completion_year": "운영중", "lat": 37.3598, "lng": 127.1034, "notes": "분당 궁내·용인 죽전 진입"},
    {"ic_name": "신갈JCT", "tentative_name": "신갈분기점", "road_name": "경부고속도로·영동고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 용인시 기흥구 신갈동", "sta_info": "STA. 391+400", "completion_year": "운영중", "lat": 37.2852, "lng": 127.1058, "notes": "용인 플랫폼시티 인접 · 경부/영동선 교차"},
    {"ic_name": "수원신갈IC", "tentative_name": "수원신갈나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 용인시 기흥구 상갈동", "sta_info": "STA. 388+900", "completion_year": "운영중", "lat": 37.2654, "lng": 127.1072, "notes": "수원 영통·용인 기흥 연결"},
    {"ic_name": "기흥IC", "tentative_name": "기흥나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 용인시 기흥구 공세동", "sta_info": "STA. 383+800", "completion_year": "운영중", "lat": 37.2248, "lng": 127.1045, "notes": "기흥 고매·공세·동탄1신도시 북측 연결"},
    {"ic_name": "기흥동탄IC", "tentative_name": "기흥동탄나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 화성시 석우동·기흥구 농서동", "sta_info": "STA. 382+100", "completion_year": "운영중", "lat": 37.2135, "lng": 127.0956, "notes": "삼성전자 기흥/화성캠퍼스 및 동탄신도시 직결"},
    {"ic_name": "동탄JCT", "tentative_name": "동탄분기점", "road_name": "경부고속도로·수도권제2순환", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 화성시 방교동", "sta_info": "STA. 377+500", "completion_year": "운영중", "lat": 37.1752, "lng": 127.0932, "notes": "경부선 지하화 구간 및 수도권제2순환 교차"},
    {"ic_name": "오산IC", "tentative_name": "오산나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 오산시 원동", "sta_info": "STA. 372+800", "completion_year": "운영중", "lat": 37.1445, "lng": 127.0865, "notes": "오산 시내 및 동탄일반산단 연결"},
    {"ic_name": "남사진위IC", "tentative_name": "남사진위나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 평택시 진위면 갈곶리·용인 남사읍", "sta_info": "STA. 368+500", "completion_year": "운영중", "lat": 37.1065, "lng": 127.0975, "notes": "용인 남사·평택 진위 LG디지털파크 연결"},
    {"ic_name": "안성JCT", "tentative_name": "안성분기점", "road_name": "경부고속도로·평택제천고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 안성시 원곡면 반제리", "sta_info": "STA. 359+400", "completion_year": "운영중", "lat": 37.0285, "lng": 127.1362, "notes": "경부선·평택제천선 교차 물류 허브"},
    {"ic_name": "안성IC", "tentative_name": "안성나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 안성시 공도읍 진사리", "sta_info": "STA. 353+800", "completion_year": "운영중", "lat": 36.9852, "lng": 127.1528, "notes": "안성 공도·평택 용이동(스타필드 안성) 직결"},
    {"ic_name": "북천안IC", "tentative_name": "북천안나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "충남 천안시 서북구 성거읍", "sta_info": "STA. 346+200", "completion_year": "운영중", "lat": 36.9125, "lng": 127.1620, "notes": "천안 성거·직산 산단 연결"},
    {"ic_name": "천안IC", "tentative_name": "천안나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "충남 천안시 동남구 신부동", "sta_info": "STA. 339+500", "completion_year": "운영중", "lat": 36.8265, "lng": 127.1678, "notes": "천안 도심 및 삼성SDI·천안산단 연결"},
    {"ic_name": "청주IC", "tentative_name": "청주나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "충북 청주시 흥덕구 강내면", "sta_info": "STA. 306+100", "completion_year": "운영중", "lat": 36.6315, "lng": 127.3925, "notes": "청주 도심 및 오송생명과학단지 연결"},
    {"ic_name": "대전IC", "tentative_name": "대전나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "대전 대덕구 비래동", "sta_info": "STA. 272+000", "completion_year": "운영중", "lat": 36.3515, "lng": 127.4565, "notes": "대전 동구·대덕구 진입 관문"},
    {"ic_name": "구미IC", "tentative_name": "구미나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경북 구미시 광평동", "sta_info": "STA. 173+500", "completion_year": "운영중", "lat": 36.1035, "lng": 128.3595, "notes": "구미 국가산업단지 직결"},
    {"ic_name": "북대구IC", "tentative_name": "북대구나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "대구 북구 서변동", "sta_info": "STA. 134+200", "completion_year": "운영중", "lat": 35.9125, "lng": 128.5915, "notes": "대구 도심 및 신천대로 직결"},
    {"ic_name": "서울산IC", "tentative_name": "서울산(삼남)나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "울산 울주군 삼남읍", "sta_info": "STA. 46+500", "completion_year": "운영중", "lat": 35.5450, "lng": 129.1180, "notes": "KTX울산역세권 및 언양 연결"},
    {"ic_name": "양산IC", "tentative_name": "양산나들목", "road_name": "경부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경남 양산시 상북면", "sta_info": "STA. 18+500", "completion_year": "운영중", "lat": 35.3715, "lng": 129.0485, "notes": "양산 신도시 및 산단 연결"},

    # 2) 수도권제1순환고속도로 (100호선)
    {"ic_name": "성남IC", "tentative_name": "성남나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 성남시 중원구 여수동", "sta_info": "STA. 4+600", "completion_year": "운영중", "lat": 37.4235, "lng": 127.1310, "notes": "성남시청·모란·분당 야탑 직결"},
    {"ic_name": "송파IC", "tentative_name": "송파나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "서울 송파구 장지동", "sta_info": "STA. 9+600", "completion_year": "운영중", "lat": 37.4755, "lng": 127.1292, "notes": "위례신도시·문정법조단지·가락시장 직결"},
    {"ic_name": "서하남IC", "tentative_name": "서하남나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 하남시 감북동", "sta_info": "STA. 14+300", "completion_year": "운영중", "lat": 37.5152, "lng": 127.1520, "notes": "올림픽공원·둔촌동·하남 감일/교산 진입"},
    {"ic_name": "상일IC", "tentative_name": "상일나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "서울 강동구 상일동", "sta_info": "STA. 21+200", "completion_year": "운영중", "lat": 37.5495, "lng": 127.1782, "notes": "강동 고덕비즈밸리·하남 미사강변도시 연결"},
    {"ic_name": "강일IC", "tentative_name": "강일나들목", "road_name": "수도권제1순환·서울양양고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "서울 강동구 강일동", "sta_info": "STA. 23+700", "completion_year": "운영중", "lat": 37.5714, "lng": 127.1775, "notes": "올림픽대로·서울양양선·수도권제1순환 분기점"},
    {"ic_name": "구리IC", "tentative_name": "구리나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 구리시 인창동", "sta_info": "STA. 27+900", "completion_year": "운영중", "lat": 37.6012, "lng": 127.1558, "notes": "구리 도심 및 북부간선도로 연결"},
    {"ic_name": "남양주IC", "tentative_name": "남양주나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 남양주시 도농동(다산동)", "sta_info": "STA. 26+200", "completion_year": "운영중", "lat": 37.5905, "lng": 127.1618, "notes": "다산신도시·왕숙신도시 남측 진입"},
    {"ic_name": "퇴계원IC", "tentative_name": "퇴계원나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 남양주시 별내동", "sta_info": "STA. 31+000", "completion_year": "운영중", "lat": 37.6382, "lng": 127.1335, "notes": "남양주 퇴계원·왕숙신도시 북측·구리갈매 연결"},
    {"ic_name": "별내IC", "tentative_name": "별내나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 남양주시 별내동", "sta_info": "STA. 33+400", "completion_year": "운영중", "lat": 37.6542, "lng": 127.1155, "notes": "별내신도시·서울 노원구 연결"},
    {"ic_name": "의정부IC", "tentative_name": "의정부나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 의정부시 장암동", "sta_info": "STA. 39+500", "completion_year": "운영중", "lat": 37.7052, "lng": 127.0558, "notes": "동부간선도로·의정부 도심 직결"},
    {"ic_name": "송추IC", "tentative_name": "송추나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 양주시 장흥면 부곡리", "sta_info": "STA. 47+900", "completion_year": "운영중", "lat": 37.7175, "lng": 126.9715, "notes": "양주 장흥·의정부 가능동 연결"},
    {"ic_name": "통일로IC", "tentative_name": "통일로나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 고양시 덕양구 대자동", "sta_info": "STA. 57+500", "completion_year": "운영중", "lat": 37.6885, "lng": 126.8975, "notes": "국도1호선(통일로) 삼송·원흥·벽제 연결"},
    {"ic_name": "고양IC", "tentative_name": "고양나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 고양시 덕양구 성사동", "sta_info": "STA. 63+800", "completion_year": "운영중", "lat": 37.6495, "lng": 126.8515, "notes": "고양 원당·화정·창릉3기신도시 연결"},
    {"ic_name": "일산IC", "tentative_name": "일산나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 고양시 일산동구 백석동", "sta_info": "STA. 68+400", "completion_year": "운영중", "lat": 37.6305, "lng": 126.8015, "notes": "일산신도시 백석·마두 직결"},
    {"ic_name": "자유로IC", "tentative_name": "자유로나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 고양시 일산동구 신평동", "sta_info": "STA. 70+800", "completion_year": "운영중", "lat": 37.6195, "lng": 126.7745, "notes": "자유로·킨텍스·한강하구 연결"},
    {"ic_name": "김포IC", "tentative_name": "김포나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 김포시 고촌읍 신곡리", "sta_info": "STA. 75+300", "completion_year": "운영중", "lat": 37.5992, "lng": 126.7720, "notes": "김포 고촌·김포한강로·국도48호선 연결"},
    {"ic_name": "계양IC", "tentative_name": "계양나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "인천 계양구 서운동", "sta_info": "STA. 80+800", "completion_year": "운영중", "lat": 37.5365, "lng": 126.7475, "notes": "인천 계양구·부천 대장신도시 연결"},
    {"ic_name": "중동IC", "tentative_name": "중동나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 부천시 원미구 상동", "sta_info": "STA. 84+800", "completion_year": "운영중", "lat": 37.5025, "lng": 126.7485, "notes": "부천 상동·중동신도시·인천 부평 연결"},
    {"ic_name": "송내IC", "tentative_name": "송내나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 부천시 소사구 송내동", "sta_info": "STA. 86+800", "completion_year": "운영중", "lat": 37.4865, "lng": 126.7515, "notes": "경인로(국도46호선) 부천 송내·인천 부개 연결"},
    {"ic_name": "장수IC", "tentative_name": "장수나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "인천 남동구 장수동", "sta_info": "STA. 89+400", "completion_year": "운영중", "lat": 37.4652, "lng": 126.7595, "notes": "인천 남동구·영동고속도로 서창방면 진입"},
    {"ic_name": "시흥IC", "tentative_name": "시흥나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 시흥시 대야동", "sta_info": "STA. 93+600", "completion_year": "운영중", "lat": 37.4418, "lng": 126.7885, "notes": "시흥 대야·신천·은계지구 연결"},
    {"ic_name": "목감IC", "tentative_name": "목감나들목", "road_name": "서해안고속도로·제3경인", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 시흥시 조남동·목감동", "sta_info": "STA. 327+200", "completion_year": "운영중", "lat": 37.3812, "lng": 126.8635, "notes": "시흥 목감지구·광명역세권 연결"},
    {"ic_name": "산본IC", "tentative_name": "산본나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 군포시 산본동", "sta_info": "STA. 109+500", "completion_year": "운영중", "lat": 37.3735, "lng": 126.9210, "notes": "군포 산본신도시·안양 호계 연결"},
    {"ic_name": "평촌IC", "tentative_name": "평촌나들목", "road_name": "수도권제1순환고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 안양시 동안구 평촌동", "sta_info": "STA. 113+800", "completion_year": "운영중", "lat": 37.3822, "lng": 126.9685, "notes": "안양 평촌신도시·의왕 포일·인덕원 직결"},
    {"ic_name": "학의JCT", "tentative_name": "학의분기점", "road_name": "수도권제1순환·과천봉담도시고속화도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 의왕시 학의동", "sta_info": "STA. 116+500", "completion_year": "운영중", "lat": 37.3885, "lng": 127.0015, "notes": "백운밸리·과천~봉담간 고속화도로 교차"},

    # 3) 영동고속도로 (50호선)
    {"ic_name": "서창JCT", "tentative_name": "서창분기점", "road_name": "영동고속도로·제2경인고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "인천 남동구 서창동", "sta_info": "STA. 0+000", "completion_year": "운영중", "lat": 37.4325, "lng": 126.7365, "notes": "영동선 기점 · 제2경인선 교차"},
    {"ic_name": "월곶JCT", "tentative_name": "월곶분기점", "road_name": "영동고속도로·제3경인고속화도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 시흥시 월곶동", "sta_info": "STA. 5+200", "completion_year": "운영중", "lat": 37.3915, "lng": 126.7485, "notes": "배곧신도시·월곶항 연결"},
    {"ic_name": "서안산IC", "tentative_name": "서안산나들목", "road_name": "영동고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 안산시 단원구 선부동", "sta_info": "STA. 12+400", "completion_year": "운영중", "lat": 37.3485, "lng": 126.8015, "notes": "안산 단원구·시화/반월국가산단 북측 진입"},
    {"ic_name": "안산IC", "tentative_name": "안산나들목", "road_name": "영동고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 안산시 상록구 양상동", "sta_info": "STA. 17+800", "completion_year": "운영중", "lat": 37.3395, "lng": 126.8615, "notes": "안산 상록구·장상3기신도시 인접"},
    {"ic_name": "군포IC", "tentative_name": "군포나들목", "road_name": "영동고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 군포시 대야미동", "sta_info": "STA. 22+800", "completion_year": "운영중", "lat": 37.3315, "lng": 126.9125, "notes": "군포 대야미지구·의왕·안산 건건동 연결"},
    {"ic_name": "동군포IC", "tentative_name": "동군포나들목", "road_name": "영동고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 군포시 도마교동", "sta_info": "STA. 24+900", "completion_year": "운영중", "lat": 37.3265, "lng": 126.9355, "notes": "군포 송정지구·군포복합물류터미널 직결"},
    {"ic_name": "부곡IC", "tentative_name": "부곡(의왕)나들목", "road_name": "영동고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 의왕시 삼동", "sta_info": "STA. 26+500", "completion_year": "운영중", "lat": 37.3215, "lng": 126.9565, "notes": "의왕ICD·의왕군포안산 3기신도시 직결"},
    {"ic_name": "북수원IC", "tentative_name": "북수원나들목", "road_name": "영동고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 수원시 장안구 파장동", "sta_info": "STA. 29+800", "completion_year": "운영중", "lat": 37.3168, "lng": 126.9920, "notes": "국도1호선(경수대로) 북수원·의왕 고천 연결"},
    {"ic_name": "동수원IC", "tentative_name": "동수원(광교)나들목", "road_name": "영동고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 수원시 영통구 이의동", "sta_info": "STA. 35+400", "completion_year": "운영중", "lat": 37.2985, "lng": 127.0585, "notes": "광교신도시·경기도청 신청사 직결"},
    {"ic_name": "마성IC", "tentative_name": "마성(에버랜드)나들목", "road_name": "영동고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 용인시 처인구 포곡읍 마성리", "sta_info": "STA. 46+200", "completion_year": "운영중", "lat": 37.2805, "lng": 127.1815, "notes": "용인 동백·포곡 에버랜드 연결"},
    {"ic_name": "용인IC", "tentative_name": "용인나들목", "road_name": "영동고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 용인시 처인구 유방동", "sta_info": "STA. 50+300", "completion_year": "운영중", "lat": 37.2585, "lng": 127.2145, "notes": "용인 처인구 중심·고림진덕지구 연결"},
    {"ic_name": "양지IC", "tentative_name": "양지나들목", "road_name": "영동고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 용인시 처인구 양지면 양지리", "sta_info": "STA. 57+800", "completion_year": "운영중", "lat": 37.2320, "lng": 127.2865, "notes": "국도42호선·국도17호선 용인 양지물류단지 직결"},
    {"ic_name": "덕평IC", "tentative_name": "덕평나들목", "road_name": "영동고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 이천시 마장면 각평리", "sta_info": "STA. 65+400", "completion_year": "운영중", "lat": 37.2395, "lng": 127.3885, "notes": "이천 마장택지지구·덕평물류허브 연결"},
    {"ic_name": "호법JCT", "tentative_name": "호법분기점", "road_name": "영동고속도로·중부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 이천시 호법면 안평리", "sta_info": "STA. 69+200", "completion_year": "운영중", "lat": 37.2375, "lng": 127.4325, "notes": "영동선·중부선 교차 핵심 분기점"},
    {"ic_name": "이천IC", "tentative_name": "이천나들목", "road_name": "영동고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 이천시 부발읍 아미리", "sta_info": "STA. 74+800", "completion_year": "운영중", "lat": 37.2512, "lng": 127.4885, "notes": "SK하이닉스 이천본사 및 국도3호선 직결"},
    {"ic_name": "여주IC", "tentative_name": "여주나들목", "road_name": "영동고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 여주시 점봉동", "sta_info": "STA. 88+200", "completion_year": "운영중", "lat": 37.2585, "lng": 127.6385, "notes": "여주 프리미엄아울렛 및 여주 도심 연결"},
    {"ic_name": "원주IC", "tentative_name": "원주나들목", "road_name": "영동고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "강원 원주시 태장동", "sta_info": "STA. 129+500", "completion_year": "운영중", "lat": 37.3725, "lng": 127.9615, "notes": "원주 도심 및 북원주 진입"},

    # 4) 용인~서울고속도로 (171호선)
    {"ic_name": "헌릉IC", "tentative_name": "헌릉나들목", "road_name": "용인서울고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "서울 강남구 세곡동·서초구 내곡동", "sta_info": "STA. 22+900", "completion_year": "운영중", "lat": 37.4665, "lng": 127.0815, "notes": "헌릉로·강남 세곡·내곡지구 연결"},
    {"ic_name": "고등IC", "tentative_name": "고등나들목", "road_name": "용인서울고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 성남시 수정구 고등동", "sta_info": "STA. 18+800", "completion_year": "운영중", "lat": 37.4295, "lng": 127.0825, "notes": "성남 고등공공주택지구 연결"},
    {"ic_name": "서판교IC", "tentative_name": "서판교나들목", "road_name": "용인서울고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 성남시 분당구 운중동", "sta_info": "STA. 14+500", "completion_year": "운영중", "lat": 37.3885, "lng": 127.0725, "notes": "서판교 운중동·판교대장지구 연결"},
    {"ic_name": "서분당(고기)IC", "tentative_name": "서분당나들목", "road_name": "용인서울고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 성남시 분당구 대장동·용인 고기동", "sta_info": "STA. 11+200", "completion_year": "운영중", "lat": 37.3595, "lng": 127.0685, "notes": "판교 대장동·용인 수지 동천/고기동 연결"},
    {"ic_name": "서수지IC", "tentative_name": "서수지나들목", "road_name": "용인서울고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 용인시 수지구 성복동", "sta_info": "STA. 6+200", "completion_year": "운영중", "lat": 37.3165, "lng": 127.0525, "notes": "용인 수지 성복·신봉동 연결"},
    {"ic_name": "광교상현IC", "tentative_name": "광교상현나들목", "road_name": "용인서울고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 용인시 수지구 상현동", "sta_info": "STA. 3+100", "completion_year": "운영중", "lat": 37.2945, "lng": 127.0655, "notes": "광교신도시·용인 상현동 법조타운 직결"},
    {"ic_name": "흥덕IC", "tentative_name": "흥덕나들목", "road_name": "용인서울고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 용인시 기흥구 영덕동", "sta_info": "STA. 0+000", "completion_year": "운영중", "lat": 37.2742, "lng": 127.0785, "notes": "용인 흥덕지구·수원 영통·국도42호선 연결"},

    # 5) 서해안고속도로 (15호선) & 평택시흥고속도로
    {"ic_name": "금천IC", "tentative_name": "금천나들목", "road_name": "서해안고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "서울 금천구 독산동", "sta_info": "STA. 340+000", "completion_year": "운영중", "lat": 37.4585, "lng": 126.8905, "notes": "서부간선도로·강남순환로·가산디지털단지 직결"},
    {"ic_name": "광명역IC", "tentative_name": "광명역나들목", "road_name": "서해안고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 광명시 일직동", "sta_info": "STA. 332+100", "completion_year": "운영중", "lat": 37.4125, "lng": 126.8785, "notes": "KTX광명역세권·이케아/코스트코 직결"},
    {"ic_name": "매송IC", "tentative_name": "매송나들목", "road_name": "서해안고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 화성시 매송면 원평리", "sta_info": "STA. 314+500", "completion_year": "운영중", "lat": 37.2565, "lng": 126.8855, "notes": "화성 어천지구·수원 호매실 연결"},
    {"ic_name": "비봉IC", "tentative_name": "비봉나들목", "road_name": "서해안고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 화성시 비봉면 양노리", "sta_info": "STA. 310+100", "completion_year": "운영중", "lat": 37.2315, "lng": 126.8765, "notes": "화성 비봉공공주택지구·남양뉴타운 연결"},
    {"ic_name": "발안IC", "tentative_name": "발안나들목", "road_name": "서해안고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 화성시 팔탄면 매곡리", "sta_info": "STA. 296+800", "completion_year": "운영중", "lat": 37.1325, "lng": 126.9045, "notes": "화성 향남1·2신도시 및 발안산단 직결"},
    {"ic_name": "서평택IC", "tentative_name": "서평택나들목", "road_name": "서해안고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 평택시 포승읍 희곡리", "sta_info": "STA. 282+100", "completion_year": "운영중", "lat": 36.9945, "lng": 126.8655, "notes": "평택항·포승국가산업단지 직결"},
    {"ic_name": "송악IC", "tentative_name": "송악나들목", "road_name": "서해안고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "충남 당진시 송악읍", "sta_info": "STA. 270+500", "completion_year": "운영중", "lat": 36.9315, "lng": 126.7625, "notes": "현대제철 당진제철소 및 아산국가산단 연결"},
    {"ic_name": "당진IC", "tentative_name": "당진나들목", "road_name": "서해안고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "충남 당진시 사기소동", "sta_info": "STA. 261+800", "completion_year": "운영중", "lat": 36.8965, "lng": 126.6715, "notes": "당진 시내 연결"},
    {"ic_name": "남안산IC", "tentative_name": "남안산나들목", "road_name": "평택시흥고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 안산시 단원구 성곡동", "sta_info": "STA. 36+500", "completion_year": "운영중", "lat": 37.3185, "lng": 126.7725, "notes": "반월·시화국가산업단지 및 시화MTV 직결"},
    {"ic_name": "송산마도IC", "tentative_name": "송산마도나들목", "road_name": "평택시흥고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 화성시 마도면 쌍송리", "sta_info": "STA. 21+800", "completion_year": "운영중", "lat": 37.2115, "lng": 126.7720, "notes": "화성 송산그린시티·마도일반산단 직결"},

    # 6) 평택파주고속도로 (수원~광명 · 서울~문산) & 수도권제2순환 개통구간
    {"ic_name": "봉담IC", "tentative_name": "봉담나들목", "road_name": "평택파주·수도권제2순환", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 화성시 봉담읍 동화리", "sta_info": "STA. 28+500", "completion_year": "운영중", "lat": 37.2195, "lng": 126.9635, "notes": "화성 봉담1·2지구·효행지구 연결"},
    {"ic_name": "정남IC", "tentative_name": "정남나들목", "road_name": "수도권제2순환(봉담~동탄)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 화성시 정남면 보통리", "sta_info": "STA. 7+800", "completion_year": "운영중", "lat": 37.1825, "lng": 126.9885, "notes": "화성 정남일반산단 연결"},
    {"ic_name": "북오산IC", "tentative_name": "북오산나들목", "road_name": "수도권제2순환(봉담~동탄)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 오산시 세교동", "sta_info": "STA. 14+200", "completion_year": "운영중", "lat": 37.1845, "lng": 127.0515, "notes": "오산 세교1·2·3신도시 직결"},
    {"ic_name": "북청라IC", "tentative_name": "북청라나들목", "road_name": "수도권제2순환(인천~김포)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "인천 서구 경서동", "sta_info": "STA. 14+500", "completion_year": "운영중", "lat": 37.5625, "lng": 126.6215, "notes": "청라국제도시·인천북항 연결"},
    {"ic_name": "검단양촌IC", "tentative_name": "검단양촌나들목", "road_name": "수도권제2순환(인천~김포)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "인천 서구 오류동·김포 양촌읍", "sta_info": "STA. 20+200", "completion_year": "운영중", "lat": 37.6045, "lng": 126.6125, "notes": "검단일반산단·김포 학운산단 연결"},
    {"ic_name": "서김포통진IC", "tentative_name": "서김포통진나들목", "road_name": "수도권제2순환(인천~김포)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 김포시 양촌읍 흥신리", "sta_info": "STA. 28+800", "completion_year": "운영중", "lat": 37.6845, "lng": 126.5915, "notes": "국도48호선 김포 통진·양촌 직결"},
    {"ic_name": "금촌IC", "tentative_name": "금촌나들목", "road_name": "평택파주고속도로(서울~문산)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 파주시 아동동", "sta_info": "STA. 22+500", "completion_year": "운영중", "lat": 37.7725, "lng": 126.7685, "notes": "파주 금촌·운정신도시 북측 연결"},
    {"ic_name": "설문IC", "tentative_name": "설문나들목", "road_name": "평택파주고속도로(서울~문산)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 고양시 일산동구 설문동", "sta_info": "STA. 15+800", "completion_year": "운영중", "lat": 37.7215, "lng": 126.8045, "notes": "고양 일산동구·파주 조리 연결"},
    {"ic_name": "사리현IC", "tentative_name": "사리현나들목", "road_name": "평택파주고속도로(서울~문산)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 고양시 일산동구 사리현동", "sta_info": "STA. 10+400", "completion_year": "운영중", "lat": 37.6885, "lng": 126.8355, "notes": "고양 식사지구·일산 동측 연결"},
    {"ic_name": "내촌IC", "tentative_name": "내촌나들목", "road_name": "수도권제2순환(포천~화도)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 포천시 내촌면 내리", "sta_info": "STA. 10+200", "completion_year": "운영중", "lat": 37.7915, "lng": 127.2345, "notes": "국도47호선 포천 내촌·진접2지구 북측 연결"},
    {"ic_name": "수동IC", "tentative_name": "수동나들목", "road_name": "수도권제2순환(포천~화도)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 남양주시 수동면 운수리", "sta_info": "STA. 21+500", "completion_year": "운영중", "lat": 37.7145, "lng": 127.3115, "notes": "남양주 수동면·가평 연결"},
    {"ic_name": "서종IC", "tentative_name": "서종나들목", "road_name": "서울양양·수도권제2순환", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 양평군 서종면 문호리", "sta_info": "STA. 19+200", "completion_year": "운영중", "lat": 37.6195, "lng": 127.3585, "notes": "양평 서종·북한강변 연결"},
    {"ic_name": "조안IC", "tentative_name": "조안나들목", "road_name": "수도권제2순환(화도~양평)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 남양주시 조안면 삼봉리", "sta_info": "STA. 8+400", "completion_year": "운영중", "lat": 37.5785, "lng": 127.3245, "notes": "남양주 조안·양수리(두물머리) 연결"},
    {"ic_name": "양평IC", "tentative_name": "양평나들목", "road_name": "중부내륙·수도권제2순환", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 양평군 옥천면 아신리", "sta_info": "STA. 17+600", "completion_year": "운영중", "lat": 37.5115, "lng": 127.4485, "notes": "국도6호선 양평 읍내 연결"},
    {"ic_name": "도척IC", "tentative_name": "도척나들목", "road_name": "수도권제2순환(이천~오산)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 광주시 도척면 진우리", "sta_info": "STA. 24+500", "completion_year": "운영중", "lat": 37.3195, "lng": 127.3385, "notes": "광주 도척·곤지암 물류단지 직결"},
    {"ic_name": "포곡IC", "tentative_name": "포곡나들목", "road_name": "수도권제2순환(이천~오산)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 용인시 처인구 포곡읍 전대리", "sta_info": "STA. 15+200", "completion_year": "운영중", "lat": 37.2895, "lng": 127.2245, "notes": "용인 포곡·모현 연결"},
    {"ic_name": "서용인IC", "tentative_name": "서용인나들목", "road_name": "수도권제2순환(이천~오산)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 용인시 처인구 삼가동", "sta_info": "STA. 8+400", "completion_year": "운영중", "lat": 37.2415, "lng": 127.1625, "notes": "용인시청·역삼지구·동백 연결"},

    # 7) 중부고속도로 (35호선) & 평택제천고속도로 (40호선) & 제2경인고속도로 (110호선)
    {"ic_name": "하남IC", "tentative_name": "하남나들목", "road_name": "중부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 하남시 창우동", "sta_info": "STA. 114+200", "completion_year": "운영중", "lat": 37.5295, "lng": 127.2265, "notes": "하남 검단산·스타필드 하남 직결"},
    {"ic_name": "경기광주IC", "tentative_name": "광주나들목", "road_name": "중부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 광주시 초월읍 대쌍령리", "sta_info": "STA. 99+500", "completion_year": "운영중", "lat": 37.3985, "lng": 127.2895, "notes": "광주 시내·초월물류단지 연결"},
    {"ic_name": "곤지암IC", "tentative_name": "곤지암나들목", "road_name": "중부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 광주시 곤지암읍 삼리", "sta_info": "STA. 90+200", "completion_year": "운영중", "lat": 37.3515, "lng": 127.3445, "notes": "국도3호선 곤지암역세권·물류허브 연결"},
    {"ic_name": "서이천IC", "tentative_name": "서이천나들목", "road_name": "중부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 이천시 마장면 장암리", "sta_info": "STA. 78+500", "completion_year": "운영중", "lat": 37.2695, "lng": 127.3925, "notes": "이천 마장·도드람산단 연결"},
    {"ic_name": "일죽IC", "tentative_name": "일죽나들목", "road_name": "중부고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 안성시 일죽면 월정리", "sta_info": "STA. 55+400", "completion_year": "운영중", "lat": 37.0895, "lng": 127.4755, "notes": "국도38호선 안성 일죽·음성 연결"},
    {"ic_name": "청북IC", "tentative_name": "청북나들목", "road_name": "평택제천고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 평택시 청북읍 현곡리", "sta_info": "STA. 8+900", "completion_year": "운영중", "lat": 37.0245, "lng": 126.9355, "notes": "평택 청북신도시·현곡산단 연결"},
    {"ic_name": "평택고덕IC", "tentative_name": "평택고덕나들목", "road_name": "평택제천고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 평택시 고덕동(방축리)", "sta_info": "STA. 17+200", "completion_year": "운영중", "lat": 37.0325, "lng": 127.0285, "notes": "평택 고덕국제신도시·삼성전자 평택캠퍼스 직결"},
    {"ic_name": "송탄IC", "tentative_name": "송탄나들목", "road_name": "평택제천고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 평택시 도일동", "sta_info": "STA. 22+800", "completion_year": "운영중", "lat": 37.0445, "lng": 127.0945, "notes": "평택 브레인시티·송탄산단 직결"},
    {"ic_name": "남동IC", "tentative_name": "남동나들목", "road_name": "제2경인고속도로", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "인천 남동구 남촌동", "sta_info": "STA. 10+800", "completion_year": "운영중", "lat": 37.4345, "lng": 126.7125, "notes": "남동국가산업단지·구월동 직결"},
    {"ic_name": "북의왕IC", "tentative_name": "북의왕나들목", "road_name": "제2경인고속도로(안양~성남)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 의왕시 포일동", "sta_info": "STA. 33+400", "completion_year": "운영중", "lat": 37.3985, "lng": 126.9925, "notes": "의왕 포일·과천 지식정보타운 연결"},
    {"ic_name": "북청계IC", "tentative_name": "북청계나들목", "road_name": "제2경인고속도로(안양~성남)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 의왕시 청계동", "sta_info": "STA. 36+800", "completion_year": "운영중", "lat": 37.4025, "lng": 127.0315, "notes": "의왕 청계지구·성남 운중동 연결"},
    {"ic_name": "여수대로IC", "tentative_name": "성남여수나들목", "road_name": "제2경인고속도로(안양~성남)", "ic_type": "기존", "stage_detail": "운영중", "dong_name": "경기 성남시 중원구 여수동", "sta_info": "STA. 46+100", "completion_year": "운영중", "lat": 37.4195, "lng": 127.1255, "notes": "제2경인선 종점 · 성남시청·성남~장호원 도로 직결"},
]


_HIGHWAY_IC_INITIALIZED = False


def _connect_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=30000;")
    except Exception:
        pass
    return conn


def ensure_highway_ic_table(force: bool = False) -> None:
    """
    map_data.db 내에 highway_ic_locations 테이블을 생성하고 기본 기존/예정 IC 데이터를 시드합니다.
    """
    global _HIGHWAY_IC_INITIALIZED
    if _HIGHWAY_IC_INITIALIZED and not force:
        return

    conn = _connect_db()
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS highway_ic_locations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ic_name TEXT NOT NULL,
            tentative_name TEXT DEFAULT '',
            road_name TEXT NOT NULL,
            ic_type TEXT DEFAULT '기존',
            stage_detail TEXT DEFAULT '운영중',
            dong_name TEXT DEFAULT '',
            sta_info TEXT DEFAULT '',
            completion_year TEXT DEFAULT '',
            lat REAL NOT NULL,
            lng REAL NOT NULL,
            x_5186 REAL DEFAULT 0.0,
            y_5186 REAL DEFAULT 0.0,
            ramp_geojson TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            source TEXT DEFAULT 'BUILTIN',
            updated_at TEXT DEFAULT ''
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_highway_ic_lat_lng ON highway_ic_locations(lat, lng)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_highway_ic_type ON highway_ic_locations(ic_type)")

    # 중복 레코드 자동 정리 및 UNIQUE 인덱스 보장
    cursor.execute("""
        DELETE FROM highway_ic_locations
         WHERE id NOT IN (
             SELECT MIN(id) FROM highway_ic_locations GROUP BY ic_name, road_name
         )
    """)
    cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_highway_ic_unique_name_road ON highway_ic_locations(ic_name, road_name)")

    cursor.execute("SELECT ic_name, road_name FROM highway_ic_locations")
    existing_keys = {(str(r[0]).strip(), str(r[1]).strip()) for r in cursor.fetchall()}

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    inserted = 0
    for item in BUILTIN_HIGHWAY_ICS:
        key = (item["ic_name"].strip(), item["road_name"].strip())
        if key in existing_keys:
            continue
        lat = float(item["lat"])
        lng = float(item["lng"])
        x5186, y5186 = wgs84_to_epsg5186(lat, lng)
        cursor.execute("""
            INSERT INTO highway_ic_locations (
                ic_name, tentative_name, road_name, ic_type, stage_detail,
                dong_name, sta_info, completion_year, lat, lng, x_5186, y_5186,
                ramp_geojson, notes, source, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            item["ic_name"],
            item.get("tentative_name", ""),
            item["road_name"],
            item.get("ic_type", "기존"),
            item.get("stage_detail", "운영중"),
            item.get("dong_name", ""),
            item.get("sta_info", ""),
            item.get("completion_year", ""),
            lat,
            lng,
            x5186,
            y5186,
            item.get("ramp_geojson", ""),
            item.get("notes", ""),
            "BUILTIN",
            now_str,
        ))
        existing_keys.add(key)
        inserted += 1

    conn.commit()
    conn.close()
    _HIGHWAY_IC_INITIALIZED = True


def query_highway_ics(
    min_lat: Optional[float] = None,
    max_lat: Optional[float] = None,
    min_lng: Optional[float] = None,
    max_lng: Optional[float] = None,
    ic_types: Optional[str] = None,
    search_query: Optional[str] = None,
    limit: int = 1000,
) -> List[Dict[str, Any]]:
    """
    기존/예정 고속도로·광역도로 IC 목록 조회
    """
    ensure_highway_ic_table()
    conn = _connect_db()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    where_clauses: List[str] = []
    params: List[Any] = []

    if min_lat is not None and max_lat is not None and min_lng is not None and max_lng is not None:
        # 1~3km 반경 원이 화면 가장자리에 걸치는 경우까지 표시되도록 0.03도(약 3km) 여유 패딩 부여
        pad = 0.035
        where_clauses.append("lat BETWEEN ? AND ? AND lng BETWEEN ? AND ?")
        params.extend([float(min_lat) - pad, float(max_lat) + pad, float(min_lng) - pad, float(max_lng) + pad])

    if ic_types:
        types_list = [t.strip() for t in ic_types.split(",") if t.strip()]
        if types_list and len(types_list) < 2:
            if "예정" in types_list:
                where_clauses.append("ic_type = '예정'")
            elif "기존" in types_list:
                where_clauses.append("ic_type = '기존'")

    if search_query and search_query.strip():
        q = f"%{search_query.strip()}%"
        where_clauses.append("(ic_name LIKE ? OR tentative_name LIKE ? OR road_name LIKE ? OR dong_name LIKE ? OR notes LIKE ?)")
        params.extend([q, q, q, q, q])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    sql = f"""
        SELECT id, ic_name, tentative_name, road_name, ic_type, stage_detail,
               dong_name, sta_info, completion_year, lat, lng, x_5186, y_5186,
               ramp_geojson, notes, source, updated_at
          FROM highway_ic_locations
          {where_sql}
         ORDER BY CASE WHEN ic_type = '예정' THEN 0 ELSE 1 END, road_name ASC, ic_name ASC
         LIMIT ?
    """
    params.append(int(limit))
    cursor.execute(sql, params)
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows


def add_or_update_highway_ic(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    새로운 예정/기존 IC를 추가하거나 기존 레코드를 업데이트합니다.
    - WGS84 (lat, lng) 또는 QGIS EPSG:5186 (x_5186, y_5186) 좌표 중 하나만 입력해도 자동 상호 변환!
    """
    ensure_highway_ic_table()
    ic_id = payload.get("id")
    ic_name = str(payload.get("ic_name") or "").strip()
    tentative_name = str(payload.get("tentative_name") or "").strip()
    road_name = str(payload.get("road_name") or "예정 고속도로·광역도로").strip()
    raw_type = str(payload.get("ic_type") or payload.get("ic_status") or "예정").strip()
    ic_type = "예정" if ("예정" in raw_type or "공사" in raw_type or "신설" in raw_type or "고시" in raw_type or "설계" in raw_type) else "기존"
    stage_detail = str(payload.get("stage_detail") or ("공사/고시·설계" if ic_type == "예정" else "운영중")).strip()
    dong_name = str(payload.get("dong_name") or "").strip()
    sta_info = str(payload.get("sta_info") or "").strip()
    completion_year = str(payload.get("completion_year") or ("2027~2030 목표" if ic_type == "예정" else "운영중")).strip()
    notes = str(payload.get("notes") or "").strip()
    ramp_geojson = str(payload.get("ramp_geojson") or "").strip()

    if not ic_name and tentative_name:
        ic_name = tentative_name
    if not ic_name:
        return {"status": "error", "message": "IC 명칭(또는 가칭)을 입력해 주세요."}

    lat = payload.get("lat")
    lng = payload.get("lng")
    x_5186 = payload.get("x_5186")
    y_5186 = payload.get("y_5186")

    has_wgs84 = False
    try:
        if lat is not None and lng is not None and str(lat).strip() != "" and str(lng).strip() != "":
            lat_f = float(lat)
            lng_f = float(lng)
            if 32.0 <= lat_f <= 40.0 and 123.0 <= lng_f <= 132.0:
                has_wgs84 = True
    except Exception:
        has_wgs84 = False

    has_5186 = False
    try:
        if x_5186 is not None and y_5186 is not None and str(x_5186).strip() != "" and str(y_5186).strip() != "":
            x_f = float(x_5186)
            y_f = float(y_5186)
            if 50000.0 <= x_f <= 450000.0 and 100000.0 <= y_f <= 800000.0:
                has_5186 = True
    except Exception:
        has_5186 = False

    if not has_wgs84 and not has_5186:
        return {
            "status": "error",
            "message": "유효한 WGS84 위도/경도(예: 37.25, 127.24) 또는 QGIS EPSG:5186 좌표(예: X=215000, Y=520000)를 입력해 주세요."
        }

    if has_5186 and not has_wgs84:
        lat_f, lng_f = epsg5186_to_wgs84(float(x_5186), float(y_5186))
        x_f, y_f = round(float(x_5186), 2), round(float(y_5186), 2)
    else:
        lat_f, lng_f = round(float(lat), 6), round(float(lng), 6)
        if has_5186:
            x_f, y_f = round(float(x_5186), 2), round(float(y_5186), 2)
        else:
            x_f, y_f = wgs84_to_epsg5186(lat_f, lng_f)

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    conn = _connect_db()
    cursor = conn.cursor()

    if ic_id:
        cursor.execute("""
            UPDATE highway_ic_locations
               SET ic_name = ?, tentative_name = ?, road_name = ?, ic_type = ?,
                   stage_detail = ?, dong_name = ?, sta_info = ?, completion_year = ?,
                   lat = ?, lng = ?, x_5186 = ?, y_5186 = ?, ramp_geojson = ?,
                   notes = ?, source = 'MANUAL_UPDATE', updated_at = ?
             WHERE id = ?
        """, (
            ic_name, tentative_name, road_name, ic_type, stage_detail,
            dong_name, sta_info, completion_year, lat_f, lng_f, x_f, y_f,
            ramp_geojson, notes, now_str, int(ic_id)
        ))
        new_id = int(ic_id)
    else:
        # 동일 노선명 + IC명칭이 있으면 위치·속성 최신화(Upsert)
        cursor.execute(
            "SELECT id FROM highway_ic_locations WHERE ic_name = ? AND road_name = ?",
            (ic_name, road_name)
        )
        exist_row = cursor.fetchone()
        if exist_row:
            new_id = int(exist_row[0])
            cursor.execute("""
                UPDATE highway_ic_locations
                   SET tentative_name = ?, ic_type = ?, stage_detail = ?, dong_name = ?,
                       sta_info = ?, completion_year = ?, lat = ?, lng = ?,
                       x_5186 = ?, y_5186 = ?, ramp_geojson = ?, notes = ?,
                       source = 'MANUAL_UPDATE', updated_at = ?
                 WHERE id = ?
            """, (
                tentative_name, ic_type, stage_detail, dong_name,
                sta_info, completion_year, lat_f, lng_f, x_f, y_f,
                ramp_geojson, notes, now_str, new_id
            ))
        else:
            cursor.execute("""
                INSERT INTO highway_ic_locations (
                    ic_name, tentative_name, road_name, ic_type, stage_detail,
                    dong_name, sta_info, completion_year, lat, lng, x_5186, y_5186,
                    ramp_geojson, notes, source, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'MANUAL_ADD', ?)
            """, (
                ic_name, tentative_name, road_name, ic_type, stage_detail,
                dong_name, sta_info, completion_year, lat_f, lng_f, x_f, y_f,
                ramp_geojson, notes, now_str
            ))
            new_id = int(cursor.lastrowid)

    conn.commit()
    conn.close()

    # 예정IC 좌표 수정 시 고속·광역도로 사업노선(road_project_segments) 선형 좌표도 자동 보정 연동
    road_synced = 0
    try:
        try:
            from road_project_manager import sync_ic_coord_to_road_segments
        except ImportError:
            from backend.road_project_manager import sync_ic_coord_to_road_segments
        road_synced = sync_ic_coord_to_road_segments(ic_name, lat_f, lng_f, dong_name)
    except Exception:
        pass

    return {
        "status": "success",
        "id": new_id,
        "road_segments_synced": road_synced,
        "item": {
            "id": new_id,
            "ic_name": ic_name,
            "tentative_name": tentative_name,
            "road_name": road_name,
            "ic_type": ic_type,
            "stage_detail": stage_detail,
            "dong_name": dong_name,
            "sta_info": sta_info,
            "completion_year": completion_year,
            "lat": lat_f,
            "lng": lng_f,
            "x_5186": x_f,
            "y_5186": y_f,
            "notes": notes,
            "updated_at": now_str,
        }
    }


def delete_highway_ic(ic_id: int) -> Dict[str, Any]:
    ensure_highway_ic_table()
    conn = _connect_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM highway_ic_locations WHERE id = ?", (int(ic_id),))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    return {"status": "success", "deleted": deleted}


def sync_2026_planned_ics_and_dedup() -> Dict[str, Any]:
    """
    1) highway_ic_locations 내 중복 IC 정리 (동일 정규화 명칭 + 반경 ~1km 이내 중복 제거)
    2) 2026.12.17 국토부 도로망 확충계획 예상 고속예정IC를 중복 없이 적재
    """
    ensure_highway_ic_table()
    conn = _connect_db()
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    def _norm_ic(name: str) -> str:
        s = str(name or "").strip()
        s = re.sub(r"\([^)]*\)", "", s)
        s = re.sub(r"\s+", "", s)
        return s.lower()

    # 1) 기존 중복 정리
    rows = [dict(r) for r in cur.execute("SELECT * FROM highway_ic_locations ORDER BY id ASC").fetchall()]
    kept = []
    removed_ids = []
    for r in rows:
        nk = _norm_ic(r["ic_name"])
        rlat, rlng = float(r["lat"] or 0), float(r["lng"] or 0)
        dup_idx = None
        for idx, k in enumerate(kept):
            if _norm_ic(k["ic_name"]) == nk and k["ic_type"] == r["ic_type"]:
                if abs(float(k["lat"] or 0) - rlat) < 0.015 and abs(float(k["lng"] or 0) - rlng) < 0.015:
                    dup_idx = idx
                    break
        if dup_idx is not None:
            # road_name/notes가 더 상세한 레코드 유지
            old = kept[dup_idx]
            old_score = len(str(old.get("road_name") or "")) + len(str(old.get("notes") or ""))
            new_score = len(str(r.get("road_name") or "")) + len(str(r.get("notes") or ""))
            if new_score > old_score:
                removed_ids.append(old["id"])
                kept[dup_idx] = r
            else:
                removed_ids.append(r["id"])
        else:
            kept.append(r)

    if removed_ids:
        cur.executemany("DELETE FROM highway_ic_locations WHERE id = ?", [(i,) for i in removed_ids])

    # 2) 2026 계획 예상 IC 적재 (기존 IC와 이름·위치 중복 스킵)
    try:
        try:
            from national_road_plan_2026 import build_planned_ics_from_2026_plan
        except ImportError:
            from backend.national_road_plan_2026 import build_planned_ics_from_2026_plan
        new_ics = build_planned_ics_from_2026_plan()
    except Exception:
        new_ics = []

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    inserted = 0
    skipped = 0
    for item in new_ics:
        nk = _norm_ic(item["ic_name"])
        ilat, ilng = float(item["lat"]), float(item["lng"])
        exists = False
        for k in kept:
            if _norm_ic(k["ic_name"]) == nk and abs(float(k["lat"] or 0) - ilat) < 0.03 and abs(float(k["lng"] or 0) - ilng) < 0.03:
                exists = True
                break
        if exists:
            skipped += 1
            continue
        x5, y5 = wgs84_to_epsg5186(ilat, ilng)
        cur.execute(
            """
            INSERT INTO highway_ic_locations (
                ic_name, tentative_name, road_name, ic_type, stage_detail,
                dong_name, sta_info, completion_year, lat, lng, x_5186, y_5186,
                ramp_geojson, notes, source, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?)
            """,
            (
                item["ic_name"], item["tentative_name"], item["road_name"],
                item["ic_type"], item["stage_detail"], item["dong_name"],
                item["sta_info"], item["completion_year"], ilat, ilng, x5, y5,
                item["notes"], item["source"], now_str,
            ),
        )
        kept.append({"ic_name": item["ic_name"], "ic_type": item["ic_type"], "lat": ilat, "lng": ilng})
        inserted += 1

    conn.commit()
    total_planned = cur.execute("SELECT COUNT(*) FROM highway_ic_locations WHERE ic_type='예정'").fetchone()[0]
    total_all = cur.execute("SELECT COUNT(*) FROM highway_ic_locations").fetchone()[0]
    conn.close()
    return {
        "dedup_removed": len(removed_ids),
        "inserted_2026_ics": inserted,
        "skipped_existing": skipped,
        "total_planned_ics": total_planned,
        "total_ics": total_all,
    }


def _extract_point_from_geometry(geom: Optional[Dict[str, Any]]) -> Optional[Tuple[float, float, str]]:
    """
    GeoJSON Point / MultiPoint / LineString / Polygon 으로부터 중심 좌표 (lat, lng, ramp_geojson_str) 추출
    - 좌표값이 EPSG:5186 (X: 50,000~450,000, Y: 100,000~800,000) 범위이면 자동으로 WGS84로 변환!
    """
    if not geom or "coordinates" not in geom:
        return None

    gtype = str(geom.get("type") or "")
    coords = geom.get("coordinates")
    xs: List[float] = []
    ys: List[float] = []

    def _walk(c: Any) -> None:
        if not isinstance(c, (list, tuple)) or not c:
            return
        if isinstance(c[0], (int, float)) and len(c) >= 2:
            xs.append(float(c[0]))
            ys.append(float(c[1]))
        else:
            for item in c:
                _walk(item)

    _walk(coords)
    if not xs or not ys:
        return None

    cx = (min(xs) + max(xs)) / 2.0
    cy = (min(ys) + max(ys)) / 2.0

    # EPSG:5186 평면직각좌표 범위 판별
    if 50000.0 <= cx <= 450000.0 and 100000.0 <= cy <= 800000.0:
        lat, lng = epsg5186_to_wgs84(cx, cy)
    elif 100000.0 <= cx <= 800000.0 and 50000.0 <= cy <= 450000.0:
        # X/Y 순서가 뒤집힌 EPSG:5186
        lat, lng = epsg5186_to_wgs84(cy, cx)
    elif 123.0 <= cx <= 133.0 and 32.0 <= cy <= 40.0:
        lng, lat = cx, cy
    elif 32.0 <= cx <= 40.0 and 123.0 <= cy <= 133.0:
        lat, lng = cx, cy
    else:
        return None

    ramp_str = ""
    if gtype in ("Polygon", "MultiPolygon", "LineString", "MultiLineString"):
        ramp_str = json.dumps(geom, ensure_ascii=False)
    return round(lat, 6), round(lng, 6), ramp_str


def parse_and_import_highway_ic_features(
    features_or_rows: List[Dict[str, Any]],
    default_sub_type: str = "",
    replace_existing: bool = False,
    source_label: str = "USER_SHP_UPLOAD",
) -> Tuple[int, int]:
    """
    QGIS에서 추출한 `예정IC_위치.shp` (.zip / .shp / .gpkg / .geojson / .csv) 피처 또는 행 리스트를 파싱하여
    `highway_ic_locations` 테이블에 적재합니다.
    매뉴얼 지원 필드명:
      - IC_명칭, ic_name, 명칭, NAME, IC명, 나들목명
      - 고시명칭, 가칭, tentative_name
      - 노선명, road_name, 도로명, 노선
      - 상태, ic_status, ic_type, 구분 (예: '예정', '공사중', '설계', '기존', '운영중')
      - 행정동명, 행정동, dong_name, 주소, 지역
      - 측점, STA, sta_info
      - X_5186, Y_5186 ($x, $y)
      - 경도_Lon, 위도_Lat, lon, lat, lng, X, Y
    """
    ensure_highway_ic_table()
    conn = _connect_db()
    cursor = conn.cursor()

    if replace_existing:
        if default_sub_type in ("예정", "기존"):
            cursor.execute("DELETE FROM highway_ic_locations WHERE ic_type = ?", (default_sub_type,))
        else:
            cursor.execute("DELETE FROM highway_ic_locations WHERE source != 'BUILTIN'")

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    inserted_or_updated = 0

    def _pick(props: Dict[str, Any], keys: List[str], default_val: str = "") -> str:
        # 대소문자 및 공백 무시 매칭
        norm_map = {str(k).strip().lower(): v for k, v in props.items() if v is not None}
        for k in keys:
            kl = k.strip().lower()
            if kl in norm_map and str(norm_map[kl]).strip() not in ("", "None", "null", "nan"):
                return str(norm_map[kl]).strip()
        return default_val

    for item in features_or_rows:
        props = item.get("properties") if ("properties" in item and isinstance(item.get("properties"), dict)) else item
        geom = item.get("geometry") if isinstance(item.get("geometry"), dict) else None

        ic_name = _pick(props, ["IC_명칭", "ic_name", "IC명", "나들목명", "교차로명", "명칭", "name", "fac_nam", "dgm_nm"])
        tentative_name = _pick(props, ["고시명칭", "가칭", "tentative_name", "alias", "별칭"])
        road_name = _pick(props, ["노선명", "road_name", "도로명", "노선", "route_nm", "road_nm"], "예정 고속도로·광역도로")
        raw_status = _pick(props, ["상태", "ic_status", "ic_type", "구분", "status", "stage", "진행상태"], default_sub_type or "예정")
        dong_name = _pick(props, ["행정동명", "행정동", "dong_name", "법정동", "주소", "지역", "address", "region"])
        sta_info = _pick(props, ["측점", "STA", "sta_info", "sta_no"])
        comp_year = _pick(props, ["개통예정", "개통연도", "completion_year", "준공예정", "목표연도"])
        notes = _pick(props, ["비고", "설명", "notes", "memo", "impact"])

        if not ic_name and tentative_name:
            ic_name = tentative_name
        if not ic_name:
            ic_name = f"{road_name} 나들목"

        is_planned = any(k in raw_status for k in ["예정", "공사", "신설", "고시", "설계", "계획", "평가", "추진"]) or (default_sub_type == "예정")
        if any(k in raw_status for k in ["기존", "운영", "개통완료"]) and default_sub_type != "예정":
            is_planned = False
        ic_type = "예정" if is_planned else "기존"
        stage_detail = raw_status if raw_status not in ("예정", "기존", "") else ("공사·설계·고시" if ic_type == "예정" else "운영중")

        lat_f: Optional[float] = None
        lng_f: Optional[float] = None
        x5186_f: Optional[float] = None
        y5186_f: Optional[float] = None
        ramp_str = ""

        # 1) 속성 테이블 내 경도_Lon / 위도_Lat 또는 X_5186 / Y_5186 확인
        raw_lon = _pick(props, ["경도_Lon", "경도_lon", "경도", "lng", "lon", "longitude", "wgs84_x"])
        raw_lat = _pick(props, ["위도_Lat", "위도_lat", "위도", "lat", "latitude", "wgs84_y"])
        raw_x5186 = _pick(props, ["X_5186", "x_5186", "x5186", "tm_x", "x"])
        raw_y5186 = _pick(props, ["Y_5186", "y_5186", "y5186", "tm_y", "y"])

        try:
            if raw_lat and raw_lon:
                la = float(raw_lat)
                lo = float(raw_lon)
                if 32.0 <= la <= 40.0 and 123.0 <= lo <= 133.0:
                    lat_f, lng_f = round(la, 6), round(lo, 6)
        except Exception:
            pass

        try:
            if raw_x5186 and raw_y5186:
                xv = float(raw_x5186)
                yv = float(raw_y5186)
                if 50000.0 <= xv <= 450000.0 and 100000.0 <= yv <= 800000.0:
                    x5186_f, y5186_f = round(xv, 2), round(yv, 2)
                    if lat_f is None or lng_f is None:
                        lat_f, lng_f = epsg5186_to_wgs84(x5186_f, y5186_f)
        except Exception:
            pass

        # 2) Geometry 에서 좌표 추출
        if (lat_f is None or lng_f is None) and geom:
            pt_res = _extract_point_from_geometry(geom)
            if pt_res:
                lat_f, lng_f, ramp_str = pt_res
        elif geom:
            pt_res = _extract_point_from_geometry(geom)
            if pt_res and pt_res[2]:
                ramp_str = pt_res[2]

        if lat_f is None or lng_f is None:
            continue

        if x5186_f is None or y5186_f is None:
            x5186_f, y5186_f = wgs84_to_epsg5186(lat_f, lng_f)

        cursor.execute(
            "SELECT id FROM highway_ic_locations WHERE ic_name = ? AND road_name = ?",
            (ic_name, road_name)
        )
        exist = cursor.fetchone()
        if exist:
            cursor.execute("""
                UPDATE highway_ic_locations
                   SET tentative_name = ?, ic_type = ?, stage_detail = ?, dong_name = ?,
                       sta_info = ?, completion_year = ?, lat = ?, lng = ?,
                       x_5186 = ?, y_5186 = ?, ramp_geojson = ?, notes = ?,
                       source = ?, updated_at = ?
                 WHERE id = ?
            """, (
                tentative_name, ic_type, stage_detail, dong_name,
                sta_info, comp_year or ("2027~2030 목표" if ic_type == "예정" else "운영중"),
                lat_f, lng_f, x5186_f, y5186_f, ramp_str, notes,
                source_label, now_str, int(exist[0])
            ))
        else:
            cursor.execute("""
                INSERT INTO highway_ic_locations (
                    ic_name, tentative_name, road_name, ic_type, stage_detail,
                    dong_name, sta_info, completion_year, lat, lng, x_5186, y_5186,
                    ramp_geojson, notes, source, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                ic_name, tentative_name, road_name, ic_type, stage_detail,
                dong_name, sta_info, comp_year or ("2027~2030 목표" if ic_type == "예정" else "운영중"),
                lat_f, lng_f, x5186_f, y5186_f, ramp_str, notes,
                source_label, now_str
            ))
        inserted_or_updated += 1

    conn.commit()
    cursor.execute("SELECT COUNT(*) FROM highway_ic_locations")
    total_cnt = cursor.fetchone()[0]
    conn.close()
    return inserted_or_updated, total_cnt


def export_highway_ics_as_geojson_features() -> List[Dict[str, Any]]:
    """
    QGIS 매뉴얼 컬럼 규격(`IC_명칭`, `고시명칭`, `노선명`, `상태`, `행정동명`, `STA`, `X_5186`, `Y_5186`, `경도_Lon`, `위도_Lat`)으로
    GeoJSON Feature 리스트를 반환합니다.
    """
    rows = query_highway_ics(limit=5000)
    features: List[Dict[str, Any]] = []
    for r in rows:
        features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [float(r["lng"]), float(r["lat"])]
            },
            "properties": {
                "id": r["id"],
                "IC_명칭": r["ic_name"],
                "고시명칭": r["tentative_name"] or r["ic_name"],
                "노선명": r["road_name"],
                "상태": r["ic_type"],
                "진행단계": r["stage_detail"],
                "행정동명": r["dong_name"],
                "STA": r["sta_info"],
                "개통예정": r["completion_year"],
                "X_5186": r["x_5186"],
                "Y_5186": r["y_5186"],
                "경도_Lon": r["lng"],
                "위도_Lat": r["lat"],
                "비고": r["notes"],
                "수정일시": r["updated_at"],
            }
        })
    return features
