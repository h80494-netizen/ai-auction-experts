# -*- coding: utf-8 -*-
"""
고속·광역도로 사업노선(기존/예정) 마스터 엑셀 관리 · DB 동기화 · API 업데이트 엔진
- 마스터 엑셀 경로: <PROJECT_ROOT>/data/도로사업/광역도로_사업노선_마스터.xlsx
- 지원 기능:
  1. 사업명 · 도로명 · 구간명 · 구분(기존/예정)별 마스터 엑셀 자동 생성 및 읽기/내보내기
  2. map_data.db (road_project_segments) 동기화 및 지도보기 조회
  3. 사용자 편집 엑셀(.xlsx) 또는 QGIS/ITS 공간파일(.geojson / .shp / .zip, EPSG:5186 자동 변환) 업로드 반영
  4. V-World 도로구역 API 및 DB highway_ic_locations 최신 IC 좌표 자동 보정 업데이트
"""
import os
import io
import re
import json
import math
import zipfile
import sqlite3
import tempfile
import shutil
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(BACKEND_DIR, ".."))
ROAD_DATA_DIR = os.path.join(PROJECT_ROOT, "data", "도로사업")
MASTER_EXCEL_PATH = os.path.join(ROAD_DATA_DIR, "광역도로_사업노선_마스터.xlsx")
DB_PATH = os.path.join(BACKEND_DIR, "data", "map_data.db")

# 기본 시드 데이터: 사업명, 도로명, 구간명, 구분(기존/예정), 진행단계, 개통목표, 지점 리스트[(지점명, 소재지, 위도, 경도, 비고)]
BUILTIN_ROAD_PROJECTS: List[Dict[str, Any]] = [
    # ==================== 1. 수도권제2순환고속도로 (제400호선) ====================
    {
        "project_name": "수도권제2순환고속도로",
        "road_name": "수도권제2순환고속도로 (인천~김포)",
        "section_name": "인천~김포 구간 (28.9km)",
        "road_type": "기존",
        "stage": "개통 완료 (운영중)",
        "target_year": "2017 개통",
        "color": "#0F766E",
        "summary": "인천 남항~청라~검단~서김포통진 연결 개통 구간",
        "points": [
            ("남항(인천항)교차로", "인천 중구 신흥동3가", 37.4545, 126.6255, "인천~김포 남측 기점"),
            ("남청라JCT", "인천 서구 원창동", 37.5175, 126.6245, "인천국제공항고속도로 접속"),
            ("북청라IC", "인천 서구 경서동", 37.5625, 126.6215, "청라국제도시·인천북항 연결"),
            ("검단양촌IC", "인천 서구 오류동·김포 양촌읍", 37.6045, 126.6125, "검단산단·학운산단 연결"),
            ("대곶IC", "경기 김포시 대곶면", 37.6485, 126.5885, "김포 대곶면 연결"),
            ("서김포통진IC", "경기 김포시 양촌읍 흥신리", 37.6845, 126.5915, "국도48호선 김포 통진 직결"),
        ],
    },
    {
        "project_name": "수도권제2순환고속도로",
        "road_name": "수도권제2순환고속도로 (김포~파주)",
        "section_name": "김포~파주 구간 (25.4km · 한강하저터널)",
        "road_type": "예정",
        "stage": "공사중",
        "target_year": "2027 목표",
        "color": "#EA580C",
        "summary": "서김포통진~하성~한강하저터널~파주 운정·파주JCT 직결 공사",
        "points": [
            ("서김포통진IC", "경기 김포시 양촌읍 흥신리", 37.6845, 126.5915, "인천~김포 구간 접속"),
            ("월곶IC(김포파주)", "경기 김포시 월곶면 갈산리", 37.7115, 126.5565, "국도48호선·강화 진입 연결"),
            ("하성IC", "경기 김포시 하성면 후평리", 37.7172, 126.6438, "국지도78호선 하성면 인근"),
            ("운정IC(한강터널)", "경기 파주시 연다산동·동패동", 37.7168, 126.7125, "한강하저터널 북단 출구·운정신도시 직결"),
            ("파주JCT(내포)", "경기 파주시 파주읍 부곡리", 37.8260, 126.8095, "평택파주선·파주~양주 구간 접속"),
        ],
    },
    {
        "project_name": "수도권제2순환고속도로",
        "road_name": "수도권제2순환고속도로 (파주~양주~포천)",
        "section_name": "파주~양주~포천 구간 (30.7km)",
        "road_type": "기존",
        "stage": "개통 완료 (운영중)",
        "target_year": "2024.12 개통",
        "color": "#0F766E",
        "summary": "파주 법원~양주 광적·회암~옥정~포천 소흘 연결 개통 구간",
        "points": [
            ("파주JCT(내포)", "경기 파주시 파주읍 부곡리", 37.8260, 126.8095, "평택파주선 접속"),
            ("법원IC", "경기 파주시 법원읍 대능리", 37.8445, 126.8850, "파주 법원1·2산단 직결"),
            ("광적IC", "경기 양주시 광적면 가납리", 37.8325, 126.9825, "양주 가납·홍죽산단 연결"),
            ("양주IC(회암)", "경기 양주시 회암동", 37.8415, 127.0810, "양주 옥정·회천신도시 직결"),
            ("소흘JCT", "경기 포천시 소흘읍 무봉리", 37.8385, 127.1520, "세종포천선 교차 분기점"),
        ],
    },
    {
        "project_name": "수도권제2순환고속도로",
        "road_name": "수도권제2순환고속도로 (포천~화도~양평)",
        "section_name": "포천~화도~양평 구간 (46.3km)",
        "road_type": "기존",
        "stage": "개통 완료 (운영중)",
        "target_year": "2023~2024 개통",
        "color": "#0F766E",
        "summary": "포천 소흘~내촌~남양주 수동~화도~조안~양평IC 개통 구간",
        "points": [
            ("소흘JCT", "경기 포천시 소흘읍 무봉리", 37.8385, 127.1520, "포천~양주 구간 접속"),
            ("내촌IC", "경기 포천시 내촌면 내리", 37.7915, 127.2345, "국도47호선·진접2 북측 연결"),
            ("수동IC", "경기 남양주시 수동면 운수리", 37.7145, 127.3115, "남양주 수동면 연결"),
            ("화도JCT", "경기 남양주시 화도읍 차산리", 37.6485, 127.3385, "서울양양선 교차"),
            ("서종IC", "경기 양평군 서종면 문호리", 37.6195, 127.3585, "양평 서종·북한강 연결"),
            ("조안IC", "경기 남양주시 조안면 삼봉리", 37.5785, 127.3245, "조안·양수리 연결"),
            ("양평IC", "경기 양평군 옥천면 아신리", 37.5115, 127.4485, "중부내륙선·국도6호선 접속"),
        ],
    },
    {
        "project_name": "수도권제2순환고속도로",
        "road_name": "수도권제2순환고속도로 (양평~이천)",
        "section_name": "양평~이천 구간 (19.4km)",
        "road_type": "예정",
        "stage": "공사중",
        "target_year": "2026~2027 목표",
        "color": "#EA580C",
        "summary": "양평IC~여주 산북~이천 신둔~곤지암JCT 공사 구간",
        "points": [
            ("양평IC", "경기 양평군 옥천면 아신리", 37.5115, 127.4485, "화도~양평 구간 접속"),
            ("산북IC", "경기 여주시 산북면 상품리", 37.4085, 127.4415, "국지도98호선 산북·곤지암 연결"),
            ("신둔하이패스IC", "경기 이천시 신둔면 인후리", 37.3390, 127.3980, "신둔 도예촌·국도3호선 연계"),
            ("곤지암JCT", "경기 광주시 곤지암읍 삼리", 37.3315, 127.3620, "중부선·이천~오산 구간 접속"),
        ],
    },
    {
        "project_name": "수도권제2순환고속도로",
        "road_name": "수도권제2순환고속도로 (이천~오산~봉담~송산~안산)",
        "section_name": "이천~오산~봉담~송산~남안산 구간 (77.1km)",
        "road_type": "기존",
        "stage": "개통 완료 (운영중)",
        "target_year": "2009~2023 개통",
        "color": "#0F766E",
        "summary": "곤지암~도척~포곡~서용인~동탄~북오산~정남~봉담~송산마도~남안산 개통 구간",
        "points": [
            ("곤지암JCT", "경기 광주시 곤지암읍 삼리", 37.3315, 127.3620, "중부선 접속"),
            ("도척IC", "경기 광주시 도척면 진우리", 37.3195, 127.3385, "도척·곤지암 물류단지 직결"),
            ("포곡IC", "경기 용인시 처인구 포곡읍 전대리", 37.2895, 127.2245, "포곡·모현 연결"),
            ("서용인IC", "경기 용인시 처인구 삼가동", 37.2415, 127.1625, "용인시청·동백 연결"),
            ("동탄JCT", "경기 화성시 방교동", 37.1752, 127.0932, "경부선 교차 분기점"),
            ("북오산IC", "경기 오산시 세교동", 37.1845, 127.0515, "오산 세교신도시 직결"),
            ("정남IC", "경기 화성시 정남면 보통리", 37.1825, 126.9885, "정남일반산단 연결"),
            ("봉담IC", "경기 화성시 봉담읍 동화리", 37.2195, 126.9635, "화성 봉담지구 연결"),
            ("송산마도IC", "경기 화성시 마도면 쌍송리", 37.2115, 126.7720, "송산그린시티·마도산단 직결"),
            ("남안산IC", "경기 안산시 단원구 성곡동", 37.3185, 126.7725, "시화MTV·반월산단 직결"),
        ],
    },
    {
        "project_name": "수도권제2순환고속도로",
        "road_name": "수도권제2순환고속도로 (안산~인천)",
        "section_name": "안산~인천 구간 (19.8km · 시화나래~송도~남항)",
        "road_type": "예정",
        "stage": "설계·추진 예정",
        "target_year": "2030+ 목표",
        "color": "#EA580C",
        "summary": "수도권제2순환 마지막 미착공 구간(시화MTV~송도~인천 남항 연결)",
        "points": [
            ("남안산IC", "경기 안산시 단원구 성곡동", 37.3185, 126.7725, "송산~안산 구간 접속"),
            ("시화나래IC(예정)", "경기 시흥시 정왕동 시화MTV", 37.3265, 126.7010, "시화MTV·거북섬 연계"),
            ("송도JCT(예정)", "인천 연수구 송도동 아암대로", 37.3865, 126.6285, "송도국제도시 서측 해안교량/지하화"),
            ("남항(인천항)교차로", "인천 중구 신흥동3가", 37.4545, 126.6255, "인천~김포 구간과 순환 완성"),
        ],
    },

    # ==================== 2. 서울~세종고속도로 (제29호선) ====================
    {
        "project_name": "서울~세종고속도로",
        "road_name": "서울~세종고속도로 (안성~구리)",
        "section_name": "안성~구리 구간 (72.2km)",
        "road_type": "기존",
        "stage": "개통 완료 (운영중)",
        "target_year": "2025.01 개통",
        "color": "#2563EB",
        "summary": "강동고덕~하남~성남~광주~용인(원삼 SK하이닉스)~안성 직결 개통 구간",
        "points": [
            ("강동IC", "서울 강동구 고덕동", 37.5642, 127.1635, "고덕토평대교·올림픽대로 직결"),
            ("초이IC", "경기 하남시 초이동", 37.5378, 127.1695, "하남 초이·감북 연계"),
            ("서하남JCT", "경기 하남시 감일동", 37.5125, 127.1558, "수도권제1순환 교차"),
            ("성남IC(서울세종)", "경기 성남시 중원구 갈현동", 37.4162, 127.1724, "국도3호선 성남 갈현 접속"),
            ("광주성남IC", "경기 광주시 직동", 37.3924, 127.2045, "광주 태전·고산지구 연결"),
            ("오포IC", "경기 광주시 오포읍 추자동", 37.3502, 127.2348, "국지도57호선 오포·분당 직결"),
            ("모현IC", "경기 용인시 처인구 모현읍 일산리", 37.3245, 127.2432, "국도45호선·포곡 연계"),
            ("동용인IC(추가신설)", "경기 용인시 처인구 고림동", 37.2485, 127.2480, "고림지구·국제물류4.0 추가 신설 확정"),
            ("용인JCT", "경기 용인시 처인구 양지면 송문리", 37.2325, 127.2625, "영동고속도로 교차"),
            ("원삼IC", "경기 용인시 처인구 원삼면 학일리", 37.1578, 127.3025, "용인 SK하이닉스 반도체클러스터 직결"),
            ("안성맞춤IC", "경기 안성시 보개면 가율리", 37.0585, 127.2980, "안성 시내·산단 연결"),
            ("남안성JCT", "경기 안성시 금광면 장죽리", 37.0012, 127.3110, "평택제천선 교차"),
        ],
    },
    {
        "project_name": "서울~세종고속도로",
        "road_name": "서울~세종고속도로 (안성~세종)",
        "section_name": "안성~세종 구간 (55.9km)",
        "road_type": "예정",
        "stage": "공사중",
        "target_year": "2026~2027 목표",
        "color": "#DC2626",
        "summary": "남안성JCT~서운입장~동천안~연기~세종IC 공사 구간",
        "points": [
            ("남안성JCT", "경기 안성시 금광면 장죽리", 37.0012, 127.3110, "안성~구리 구간 접속"),
            ("서운입장IC", "경기 안성시 서운면 / 충남 천안시 입장면", 36.9355, 127.2562, "국도34호선 천안 입장·안성 서운 연결"),
            ("동천안IC", "충남 천안시 동남구 성남면", 36.7582, 127.2588, "천안 제5일반산단·병천 연결"),
            ("연기IC", "세종특별자치시 연기면", 36.5785, 127.2695, "세종 스마트 국가산단 연결"),
            ("세종IC", "세종특별자치시 장군면 하봉리", 36.4945, 127.2115, "세종 행정중심복합도시 직결"),
        ],
    },

    # ==================== 3. 계양~강화고속도로 ====================
    {
        "project_name": "계양~강화고속도로",
        "road_name": "계양~강화고속도로",
        "section_name": "계양~검단~김포~강화 구간 (29.9km)",
        "road_type": "예정",
        "stage": "실시설계·환경영향평가",
        "target_year": "2031 목표",
        "color": "#9333EA",
        "summary": "인천 계양 3기신도시~검단~김포한강2 콤팩트시티~강화 직결 고속도로",
        "points": [
            ("계양IC(계양강화)", "인천 계양구 상야동", 37.5695, 126.7620, "계양테크노밸리·벌말로 직결"),
            ("검단IC(계양강화)", "인천 서구 당하동·마전동", 37.6012, 126.6785, "검단신도시 중앙 접속"),
            ("한강신도시IC", "경기 김포시 장기동·운양동", 37.6485, 126.6625, "김포한강2 콤팩트시티 연계"),
            ("양촌IC", "경기 김포시 양촌읍 누산리", 37.6745, 126.6180, "국도48호선 누산·학운산단 연결"),
            ("마송IC", "경기 김포시 통진읍 마송리", 37.6940, 126.5820, "김포 마송지구·제2순환 교차"),
            ("강화IC", "인천 강화군 선원면 신정리", 37.7315, 126.5015, "신설 강화대교 종점 IC"),
        ],
    },

    # ==================== 4. 광명~서울고속도로 ====================
    {
        "project_name": "광명~서울고속도로",
        "road_name": "광명~서울고속도로",
        "section_name": "광명 가학~부천~강서 방화 구간 (20.2km)",
        "road_type": "예정",
        "stage": "공사중 (민자)",
        "target_year": "2027 목표",
        "color": "#D97706",
        "summary": "광명시흥 3기신도시~부천 대장~서울 강서(방화대교·올림픽대로) 직결",
        "points": [
            ("가학IC", "경기 광명시 가학동", 37.4295, 126.8520, "광명시흥 3기신도시·테크노밸리 직결"),
            ("광명IC(광명서울)", "경기 광명시 광명동·옥길동", 37.4685, 126.8425, "제2경인선·부천 옥길 연결"),
            ("동부천IC", "경기 부천시 오정구 작동", 37.5150, 126.8195, "부천 대장신도시 동측 연계"),
            ("강서IC(방화)", "서울 강서구 방화동", 37.5765, 126.8140, "올림픽대로·방화대교 직결"),
        ],
    },

    # ==================== 5. 송파~하남 · 서울~양평고속도로 ====================
    {
        "project_name": "서울~양평고속도로",
        "road_name": "송파~하남·서울~양평고속도로",
        "section_name": "감일~교산~퇴촌~양평 구간 (약 27~29km)",
        "road_type": "예정",
        "stage": "타당성·노선계획 추진",
        "target_year": "2031+ 목표",
        "color": "#DB2777",
        "summary": "하남 감일·교산 3기신도시~광주 퇴촌~양평 직결 광역고속도로",
        "points": [
            ("감일IC(송파하남)", "경기 하남시 감북동·감일동", 37.5085, 127.1495, "송파 오륜·하남 감일지구 시점"),
            ("교산신도시IC", "경기 하남시 천현동·춘궁동", 37.5195, 127.2095, "하남교산 3기신도시 중심 IC"),
            ("북광주IC(서울양평)", "경기 광주시 퇴촌면 도수리", 37.4695, 127.3125, "국지도88호선 퇴촌면 연결"),
            ("양평IC(연계)", "경기 양평군 옥천면·양서면 일원", 37.5115, 127.4485, "중부내륙·수도권제2순환 연계"),
        ],
    },

    # ==================== 6. 화성~안성(반도체)고속도로 (KDI 민자적격성 통과 · 양성IC 연계 선형) ====================
    {
        "project_name": "화성~안성 반도체고속도로",
        "road_name": "화성~안성고속도로 (반도체고속도로 · 양성IC 경유)",
        "section_name": "화성 양감~남사진위~용인 남사~안성 양성IC~고삼~일죽 (45.3km · 4~6차로)",
        "road_type": "예정",
        "stage": "민자적격성 통과·설계 추진",
        "target_year": "2031 목표",
        "color": "#7C3AED",
        "summary": "화성 양감(평택파주선)~남사진위(경부선)~용인 남사(국도45)~안성 양성IC(지방도314·국도45 연계)~고삼(세종포천선)~일죽(중부선) 동서 직결",
        "points": [
            ("양감JCT(시점)", "경기 화성시 양감면 신왕리", 37.0815, 126.9485, "평택파주고속도로 접속·서측 시점"),
            ("남사진위JCT(교차)", "경기 평택시 진위면·용인 남사읍", 37.0985, 127.0975, "경부고속도로 교차 연계"),
            ("남사·이동 남측교차(국도45 연계)", "경기 용인시 처인구 남사읍 완장리·안성 양성면 장서리", 37.0920, 127.1680, "삼성 첨단반도체 국가산단 남측·국도45호선(4→8차로) 교차"),
            ("양성IC(신설예정)", "경기 안성시 양성면 추곡리 일원", 37.0650, 127.2145, "화성~안성 민자고속도로 신설 IC · 지방도 314호선 및 국도 45호선 직결 연계"),
            ("고삼·북안성JCT(교차)", "경기 안성시 고삼면·보개면 일원", 37.0750, 127.2980, "서울~세종고속도로 교차(원삼IC·안성맞춤IC 직결)"),
            ("일죽JCT(종점)", "경기 안성시 일죽면 월정리", 37.0895, 127.4755, "중부고속도로 접속·동측 종점"),
        ],
    },

    # ==================== 6-B. 주요 도로 확장예정 사업 (4->8차로, 2->4차로, 4->6차로, 6~8->10차로) ====================
    {
        "project_name": "국도 45호선 확장",
        "road_name": "국도 45호선 확장 (4→8차로 · 용인~남사~양성IC)",
        "section_name": "용인 마평·대촌~이동·남사반도체IC~장서~안성 양성IC (18.5km)",
        "road_type": "확장예정",
        "stage": "예타 면제 확정 (4→8차로)",
        "target_year": "2030 목표",
        "color": "#EA580C",
        "summary": "용인 마평(국도42·국지도57)~삼성 반도체 국가산단(남사반도체IC)~안성 양성IC(반도체고속도로·지방도314 연계) 핵심 남북축 4→8차로 확장",
        "points": [
            ("마평교차로(북측 연계)", "경기 용인시 처인구 마평동", 37.2365, 127.2185, "국도42호선·국지도57호선(확장) 직결 접속"),
            ("대촌교차로(확장 기점)", "경기 용인시 처인구 남동", 37.2195, 127.2045, "국도42호선 대체우회도로 접속"),
            ("송전(이동읍)교차로", "경기 용인시 처인구 이동읍 송전리", 37.1635, 127.1975, "이동공공주택지구·국지도82호선(확장) 교차"),
            ("남사반도체IC(국가산단)", "경기 용인시 처인구 이동읍·남사읍", 37.1365, 127.1855, "삼성 첨단시스템반도체 국가산단 중심 관통"),
            ("장서교차로(반도체선 접속)", "경기 안성시 양성면 장서리", 37.0875, 127.1815, "화성~안성 반도체고속도로 교차·안성 진입"),
            ("양성IC(국도45·지방도314 연계)", "경기 안성시 양성면 추곡리", 37.0650, 127.2145, "반도체고속도로 양성IC 및 지방도 314호선 직결 연계"),
        ],
    },
    {
        "project_name": "지방도 314호선 확장·연계",
        "road_name": "지방도 314호선 확장·연계 (안성 원곡~양성IC~고삼)",
        "section_name": "안성JCT(원곡)~양성면~양성IC(국도45·반도체선)~안성맞춤IC (16.2km)",
        "road_type": "확장예정",
        "stage": "반도체고속도로 양성IC 연계 확포장 추진",
        "target_year": "2030~2031 목표",
        "color": "#D97706",
        "summary": "화성~안성 반도체고속도로 양성IC 핵심 접속 지방도(안성 원곡·경부선~양성면~양성IC~고삼·안성맞춤IC 동서 연결)",
        "points": [
            ("원곡·안성JCT 연계", "경기 안성시 원곡면 반제리", 37.0285, 127.1362, "경부고속도로·평택제천선·서안성권 연결"),
            ("양성면 중심교차로(동항·석화)", "경기 안성시 양성면 동항리", 37.0585, 127.1895, "양성면 소재지·국도45호선 연계"),
            ("양성IC(반도체고속도로 직결)", "경기 안성시 양성면 추곡리", 37.0650, 127.2145, "화성~안성 반도체고속도로 양성IC·국도45호선 직접 접속"),
            ("고삼·안성맞춤IC 연계", "경기 안성시 고삼면·보개면 가율리", 37.0585, 127.2980, "서울~세종고속도로 안성맞춤IC·국지도57호선 직결"),
        ],
    },
    {
        "project_name": "국지도 82호선 확장",
        "road_name": "국지도 82호선 확장 (2→4차로 · 동탄~남사~송전~원삼)",
        "section_name": "동탄JCT~화성 장지~용인 남사~이동 송전~원삼IC (19.5km)",
        "road_type": "확장예정",
        "stage": "타당성·확장 추진 (2→4차로)",
        "target_year": "2029~2030 목표",
        "color": "#F59E0B",
        "summary": "동탄2신도시(경부선)~남사 한숲시티~이동 송전(국도45 8차로)~원삼IC(SK하이닉스) 반도체 벨트 동서 연결축 확장",
        "points": [
            ("동탄JCT(경부·제2순환 연계)", "경기 화성시 방교동", 37.1752, 127.0932, "경부고속도로·수도권제2순환 직결"),
            ("장지교차로(동탄2 남측)", "경기 화성시 장지동", 37.1620, 127.1060, "동탄2신도시 남측 진입"),
            ("남사(아곡·봉명)교차로", "경기 용인시 처인구 남사읍 아곡리", 37.1525, 127.1455, "남사 한숲시티·아곡지구 연계"),
            ("송전교차로(국도45 8차로 접속)", "경기 용인시 처인구 이동읍 송전리", 37.1635, 127.1975, "국도45호선 8차로 확장구간 및 이동공공주택지구 직결"),
            ("원삼IC(SK하이닉스·지방도321 연계)", "경기 용인시 처인구 원삼면 학일리", 37.1578, 127.3025, "서울~세종선 원삼IC·SK하이닉스 반도체클러스터 접속"),
        ],
    },
    {
        "project_name": "중부고속도로 확장",
        "road_name": "중부고속도로 확장 (4→6차로 · 호법~서청주)",
        "section_name": "호법JCT~남이천~일죽~음성~증평~서청주 (70km)",
        "road_type": "확장예정",
        "stage": "설계·공사 추진 (4→6차로)",
        "target_year": "2030~2031 목표",
        "color": "#0891B2",
        "summary": "수도권 동남부·충북 반도체·이차전지 물류축 4차로→6차로 확장",
        "points": [
            ("호법JCT(북측 시점)", "경기 이천시 호법면 안평리", 37.2375, 127.4325, "영동고속도로 교차 분기점"),
            ("남이천IC", "경기 이천시 모가면 소고리", 37.1680, 127.4485, "이천 모가·테르메덴 인근"),
            ("일죽IC", "경기 안성시 일죽면 월정리", 37.0895, 127.4755, "반도체고속도로 동측 연계"),
            ("대소JCT·음성IC", "충북 음성군 대소면", 36.9685, 127.4620, "평택제천선 교차·음성산단"),
            ("진천·증평IC", "충북 증평군 증평읍", 36.7985, 127.5415, "진천·증평 산단 연계"),
            ("서청주IC(남측 종점)", "충북 청주시 흥덕구 지동동", 36.6525, 127.4195, "청주 테크노폴리스·오창 연계"),
        ],
    },
    {
        "project_name": "영동고속도로 확장",
        "road_name": "영동고속도로 확장·개량 (6~8→10차로 · 서창~북수원)",
        "section_name": "서창JCT~월곶~서안산~안산~군포~북수원 구간",
        "road_type": "확장예정",
        "stage": "확장·병목 개량 추진",
        "target_year": "2029~2031 목표",
        "color": "#0284C7",
        "summary": "수도권 서남부 상습 정체 구간(서창~안산~군포~북수원) 차로 확장 및 JCT 개량",
        "points": [
            ("서창JCT", "인천 남동구 서창동", 37.4325, 126.7365, "제2경인선 교차·서측 시점"),
            ("월곶JCT", "경기 시흥시 월곶동", 37.3915, 126.7485, "제3경인선 교차"),
            ("서안산IC", "경기 안산시 단원구 선부동", 37.3485, 126.8015, "안산 단원구·반월산단"),
            ("안산IC", "경기 안산시 상록구 양상동", 37.3395, 126.8615, "안산 장상3기신도시 인접"),
            ("군포IC", "경기 군포시 대야미동", 37.3315, 126.9125, "군포 대야미·송정지구"),
            ("북수원IC", "경기 수원시 장안구 파장동", 37.3168, 126.9920, "북수원·의왕 고천 연계"),
        ],
    },
    {
        "project_name": "국지도 57호선 확장",
        "road_name": "국지도 57호선 확장 (4차로 · 안성맞춤~원삼~양지~마평)",
        "section_name": "안성맞춤IC~원삼IC(SK하이닉스)~용인JCT(양지)~마평동 (22.8km)",
        "road_type": "확장예정",
        "stage": "설계·확장 추진 (4차로)",
        "target_year": "2029~2030 목표",
        "color": "#10B981",
        "summary": "안성맞춤IC(지방도314 연계)~용인 원삼IC(SK하이닉스)~양지(용인JCT·영동선)~처인구 마평동(국도45 접속) 남북 4차로 확장",
        "points": [
            ("안성맞춤IC(남측 연계)", "경기 안성시 보개면 가율리", 37.0585, 127.2980, "서울~세종선·지방도314호선(양성IC 방면) 접속"),
            ("원삼IC(SK하이닉스)", "경기 용인시 처인구 원삼면 학일리", 37.1578, 127.3025, "용인 SK하이닉스 반도체클러스터·국지도82호선 연계"),
            ("양지·용인JCT 교차로", "경기 용인시 처인구 양지면 송문리·양지리", 37.2325, 127.2625, "영동고속도로·서울~세종선 용인JCT 직결"),
            ("마평교차로(국도45 접속)", "경기 용인시 처인구 마평동", 37.2365, 127.2185, "용인 처인구 도심·국도45호선(8차로)·국도42호선 접속"),
        ],
    },

    # ==================== 7. 경부고속도로 지하화 (기흥~양재) ====================
    {
        "project_name": "경부고속도로 지하화",
        "road_name": "경부고속도로 지하화 (기흥~양재)",
        "section_name": "기흥IC~수원신갈~판교~양재IC (26.1km)",
        "road_type": "예정",
        "stage": "예타 통과·타당성/설계",
        "target_year": "2032+ 목표",
        "color": "#E11D48",
        "summary": "수도권 남부 상습 정체 해소 및 대심도 지하고속도로 신설",
        "points": [
            ("기흥IC", "경기 용인시 기흥구 공세동", 37.2248, 127.1045, "지하화 남측 시점"),
            ("수원신갈IC", "경기 용인시 기흥구 상갈동", 37.2654, 127.1072, "수원 영통·용인 기흥 연결"),
            ("신갈JCT", "경기 용인시 기흥구 신갈동", 37.2852, 127.1058, "용인 플랫폼시티 인접"),
            ("판교IC", "경기 성남시 분당구 백현동", 37.3986, 127.0997, "판교테크노밸리 직결"),
            ("판교JCT", "경기 성남시 수정구 금토동", 37.4072, 127.0968, "수도권제1순환 교차"),
            ("양재IC", "서울 서초구 양재동", 37.4633, 127.0419, "지하화 북측 종점·강남권 진입"),
        ],
    },

    # ==================== 8. 기존 핵심 고속도로 (운영중 실선 비교용) ====================
    {
        "project_name": "수도권제1순환고속도로",
        "road_name": "수도권제1순환고속도로 (제100호선)",
        "section_name": "수도권 외곽 순환 전 구간 (128km)",
        "road_type": "기존",
        "stage": "개통 완료 (운영중)",
        "target_year": "운영중",
        "color": "#0284C7",
        "summary": "판교~성남~송파~강일~구리~의정부~고양~일산~김포~계양~부천~시흥~산본~평촌~판교 순환",
        "points": [
            ("판교JCT", "경기 성남시 수정구 금토동", 37.4072, 127.0968, "경부선 교차"),
            ("성남IC", "경기 성남시 중원구 여수동", 37.4235, 127.1310, "성남·모란 연결"),
            ("송파IC", "서울 송파구 장지동", 37.4755, 127.1292, "위례·문정 연결"),
            ("서하남IC", "경기 하남시 감북동", 37.5152, 127.1520, "하남 감일·교산 진입"),
            ("상일IC", "서울 강동구 상일동", 37.5495, 127.1782, "고덕·미사 연결"),
            ("강일IC", "서울 강동구 강일동", 37.5714, 127.1775, "서울양양선 분기"),
            ("구리IC", "경기 구리시 인창동", 37.6012, 127.1558, "구리 도심 연결"),
            ("퇴계원IC", "경기 남양주시 별내동", 37.6382, 127.1335, "퇴계원·왕숙 연결"),
            ("의정부IC", "경기 의정부시 장암동", 37.7052, 127.0558, "동부간선·의정부 연결"),
            ("송추IC", "경기 양주시 장흥면 부곡리", 37.7175, 126.9715, "양주 장흥 연결"),
            ("통일로IC", "경기 고양시 덕양구 대자동", 37.6885, 126.8975, "삼송·원흥 연결"),
            ("고양IC", "경기 고양시 덕양구 성사동", 37.6495, 126.8515, "창릉3기신도시 연결"),
            ("일산IC", "경기 고양시 일산동구 백석동", 37.6305, 126.8015, "일산신도시 직결"),
            ("김포IC", "경기 김포시 고촌읍 신곡리", 37.5992, 126.7720, "김포 고촌 연결"),
            ("계양IC", "인천 계양구 서운동", 37.5365, 126.7475, "계양·부천 대장 연결"),
            ("중동IC", "경기 부천시 원미구 상동", 37.5025, 126.7485, "부천 중동·상동 연결"),
            ("장수IC", "인천 남동구 장수동", 37.4652, 126.7595, "인천 남동구 연결"),
            ("시흥IC", "경기 시흥시 대야동", 37.4418, 126.7885, "시흥 은계·대야 연결"),
            ("산본IC", "경기 군포시 산본동", 37.3735, 126.9210, "군포 산본 직결"),
            ("평촌IC", "경기 안양시 동안구 평촌동", 37.3822, 126.9685, "안양 평촌·인덕원 직결"),
            ("학의JCT", "경기 의왕시 학의동", 37.3885, 127.0015, "과천봉담선 교차"),
            ("판교JCT", "경기 성남시 수정구 금토동", 37.4072, 127.0968, "수도권제1순환 순환 연결"),
        ],
    },
    {
        "project_name": "경부고속도로",
        "road_name": "경부고속도로 (수도권·충청축)",
        "section_name": "양재~판교~신갈~동탄~오산~안성~천안 구간",
        "road_type": "기존",
        "stage": "개통 완료 (운영중)",
        "target_year": "운영중",
        "color": "#1D4ED8",
        "summary": "대한민국 핵심 남북 대동맥 기존 운영 구간",
        "points": [
            ("양재IC", "서울 서초구 양재동", 37.4633, 127.0419, "강남 진입 관문"),
            ("판교JCT", "경기 성남시 수정구 금토동", 37.4072, 127.0968, "수도권제1순환 교차"),
            ("판교IC", "경기 성남시 분당구 백현동", 37.3986, 127.0997, "판교테크노밸리 직결"),
            ("신갈JCT", "경기 용인시 기흥구 신갈동", 37.2852, 127.1058, "영동선 교차"),
            ("수원신갈IC", "경기 용인시 기흥구 상갈동", 37.2654, 127.1072, "수원 영통 연결"),
            ("기흥IC", "경기 용인시 기흥구 공세동", 37.2248, 127.1045, "기흥·동탄 북측"),
            ("기흥동탄IC", "경기 화성시 석우동", 37.2135, 127.0956, "삼성 화성/기흥캠퍼스"),
            ("동탄JCT", "경기 화성시 방교동", 37.1752, 127.0932, "수도권제2순환 교차"),
            ("오산IC", "경기 오산시 원동", 37.1445, 127.0865, "오산 시내 연결"),
            ("남사진위IC", "경기 평택시 진위면", 37.1065, 127.0975, "남사·진위 산단 연결"),
            ("안성JCT", "경기 안성시 원곡면", 37.0285, 127.1362, "평택제천선 교차"),
            ("안성IC", "경기 안성시 공도읍", 36.9852, 127.1528, "안성 공도·평택 용이"),
            ("북천안IC", "충남 천안시 서북구 성거읍", 36.9125, 127.1620, "천안 성거·직산"),
            ("천안IC", "충남 천안시 동남구 신부동", 36.8265, 127.1678, "천안 도심 연결"),
        ],
    },
    {
        "project_name": "영동고속도로",
        "road_name": "영동고속도로 (수도권 동서축)",
        "section_name": "서창~안산~군포~수원~신갈~용인~이천~여주 구간",
        "road_type": "기존",
        "stage": "개통 완료 (운영중)",
        "target_year": "운영중",
        "color": "#0369A1",
        "summary": "인천 서창~안산~수원~용인~이천~여주 동서 간선축",
        "points": [
            ("서창JCT", "인천 남동구 서창동", 37.4325, 126.7365, "영동선 기점"),
            ("월곶JCT", "경기 시흥시 월곶동", 37.3915, 126.7485, "배곧·월곶 연결"),
            ("서안산IC", "경기 안산시 단원구 선부동", 37.3485, 126.8015, "안산 단원구"),
            ("안산IC", "경기 안산시 상록구 양상동", 37.3395, 126.8615, "장상3기신도시 인접"),
            ("군포IC", "경기 군포시 대야미동", 37.3315, 126.9125, "군포 대야미 연결"),
            ("부곡IC", "경기 의왕시 삼동", 37.3215, 126.9565, "의왕ICD·3기신도시 직결"),
            ("북수원IC", "경기 수원시 장안구 파장동", 37.3168, 126.9920, "북수원 연결"),
            ("동수원IC", "경기 수원시 영통구 이의동", 37.2985, 127.0585, "광교신도시 직결"),
            ("신갈JCT", "경기 용인시 기흥구 신갈동", 37.2852, 127.1058, "경부선 교차"),
            ("마성IC", "경기 용인시 처인구 포곡읍", 37.2805, 127.1815, "용인 동백·포곡"),
            ("용인IC", "경기 용인시 처인구 유방동", 37.2585, 127.2145, "용인 처인구 중심"),
            ("양지IC", "경기 용인시 처인구 양지면", 37.2320, 127.2865, "양지물류단지 직결"),
            ("덕평IC", "경기 이천시 마장면 각평리", 37.2395, 127.3885, "마장택지·덕평물류"),
            ("호법JCT", "경기 이천시 호법면 안평리", 37.2375, 127.4325, "중부선 교차"),
            ("이천IC", "경기 이천시 부발읍 아미리", 37.2512, 127.4885, "SK하이닉스 이천 직결"),
            ("여주IC", "경기 여주시 점봉동", 37.2585, 127.6385, "여주 도심 연결"),
        ],
    },
]

# 국토교통부 2026.12.17 확정 도로망 확충계획(제3차 고속도로 35건 + 제6차 국대도·수도권 국도/국지도) 병합 및 중복 제거
try:
    try:
        from national_road_plan_2026 import ALL_2026_ROAD_PROJECTS, EXISTING_ROAD_MERGES_2026
    except ImportError:
        from backend.national_road_plan_2026 import ALL_2026_ROAD_PROJECTS, EXISTING_ROAD_MERGES_2026
except Exception:
    ALL_2026_ROAD_PROJECTS = []
    EXISTING_ROAD_MERGES_2026 = {}


def _norm_road_key(project_name: str, road_name: str, road_type: str = "") -> str:
    base = f"{project_name or ''}::{road_name or ''}::{road_type or ''}"
    base = re.sub(r"[\s\-~·()\[\]•]+", "", base).lower()
    return base


def deduplicate_road_segments(segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """사업명·도로명·구분 기준 중복 노선 제거 (뒤에 들어온 최신 항목 또는 더 상세한 항목 유지)."""
    seen: Dict[str, int] = {}
    out: List[Dict[str, Any]] = []
    for seg in segments:
        proj = str(seg.get("project_name") or "").strip()
        road = str(seg.get("road_name") or "").strip()
        rtype = str(seg.get("road_type") or "예정").strip()
        key = _norm_road_key(proj, road, rtype)
        if key in seen:
            idx = seen[key]
            # 기존보다 포인트가 더 많거나 요약이 더 길면 교체
            old = out[idx]
            if len(seg.get("points") or []) >= len(old.get("points") or []):
                out[idx] = seg
        else:
            seen[key] = len(out)
            out.append(seg)
    return out


def _apply_2026_road_plan_to_builtins() -> None:
    if not BUILTIN_ROAD_PROJECTS:
        return
    # 1) 기존 중복 노선(국지도57호선·국지도82호선 등)에 제6차 확정 정보 병합
    for seg in BUILTIN_ROAD_PROJECTS:
        m = EXISTING_ROAD_MERGES_2026.get(seg.get("project_name", ""))
        if m:
            if m.get("stage"):
                seg["stage"] = m["stage"]
            if m.get("target_year"):
                seg["target_year"] = m["target_year"]
            app_txt = m.get("summary_append", "")
            if app_txt and app_txt not in (seg.get("summary") or ""):
                seg["summary"] = (seg.get("summary") or "") + app_txt
    # 2) 제3차 고속도로 35건 + 제6차 국도대체우회도로·수도권 핵심 노선 병합 (중복 자동 제거)
    if ALL_2026_ROAD_PROJECTS:
        merged = deduplicate_road_segments(list(BUILTIN_ROAD_PROJECTS) + list(ALL_2026_ROAD_PROJECTS))
        BUILTIN_ROAD_PROJECTS[:] = merged


_apply_2026_road_plan_to_builtins()

_ROAD_PROJECTS_INITIALIZED = False


def _connect_db(db_path: str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=30.0)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=30000;")
    except Exception:
        pass
    return conn


def ensure_road_projects_table(db_path: str = DB_PATH) -> None:
    conn = _connect_db(db_path)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS road_project_segments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_name TEXT NOT NULL,
            road_name TEXT NOT NULL,
            section_name TEXT DEFAULT '',
            road_type TEXT DEFAULT '예정',
            stage TEXT DEFAULT '',
            target_year TEXT DEFAULT '',
            color TEXT DEFAULT '#ea580c',
            summary TEXT DEFAULT '',
            coordinates_json TEXT NOT NULL,
            points_json TEXT DEFAULT '[]',
            source_type TEXT DEFAULT 'excel_master',
            updated_at TEXT DEFAULT ''
        )
    """)
    conn.commit()
    conn.close()


def write_master_excel(segments: List[Dict[str, Any]], excel_path: str = MASTER_EXCEL_PATH) -> str:
    """사업명·도로명별 도로사업 마스터 엑셀(.xlsx) 생성/갱신"""
    os.makedirs(os.path.dirname(excel_path), exist_ok=True)
    wb = openpyxl.Workbook()

    # 스타일 정의
    title_font = Font(name="맑은 고딕", size=13, bold=True, color="FFFFFF")
    title_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    hdr_font = Font(name="맑은 고딕", size=10, bold=True, color="FFFFFF")
    hdr_fill = PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid")
    planned_fill = PatternFill(start_color="FFF7ED", end_color="FFF7ED", fill_type="solid")
    expand_fill = PatternFill(start_color="FAF5FF", end_color="FAF5FF", fill_type="solid")
    active_fill = PatternFill(start_color="F0FDF4", end_color="F0FDF4", fill_type="solid")
    body_font = Font(name="맑은 고딕", size=9.5)
    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # 시트 1: 도로사업_노선좌표
    ws = wb.active
    ws.title = "도로사업_노선좌표"
    ws.merge_cells("A1:L1")
    ws["A1"] = "고속·광역도로 사업노선 마스터 데이터 (사업명·도로명·기존/예정 구분)"
    ws["A1"].font = title_font
    ws["A1"].fill = title_fill
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 26

    headers = [
        "사업명", "도로명", "구간명", "구분(기존/예정)", "진행단계", "개통목표",
        "순번", "지점명(IC/JCT)", "소재지", "위도", "경도", "비고"
    ]
    ws.append(headers)
    for col_i in range(1, len(headers) + 1):
        c = ws.cell(row=2, column=col_i)
        c.font = hdr_font
        c.fill = hdr_fill
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border
    ws.row_dimensions[2].height = 22

    for seg in segments:
        pts = seg.get("points", [])
        rtype = seg.get("road_type", "예정")
        row_fill = expand_fill if "확장" in rtype else (planned_fill if "예정" in rtype else active_fill)
        for idx, pt in enumerate(pts, start=1):
            if isinstance(pt, (list, tuple)):
                p_name, p_addr, p_lat, p_lng, p_note = pt[0], pt[1], float(pt[2]), float(pt[3]), (pt[4] if len(pt) > 4 else "")
            else:
                p_name = pt.get("name", f"지점{idx}")
                p_addr = pt.get("address", "")
                p_lat = float(pt.get("lat", 0))
                p_lng = float(pt.get("lng", 0))
                p_note = pt.get("note", "")
            row_vals = [
                seg.get("project_name", ""),
                seg.get("road_name", ""),
                seg.get("section_name", ""),
                rtype,
                seg.get("stage", ""),
                seg.get("target_year", ""),
                idx,
                p_name,
                p_addr,
                round(p_lat, 6),
                round(p_lng, 6),
                p_note,
            ]
            ws.append(row_vals)
            r_num = ws.max_row
            for col_i in range(1, len(headers) + 1):
                c = ws.cell(row=r_num, column=col_i)
                c.font = body_font
                c.fill = row_fill
                c.border = border
                if col_i in (4, 6, 7):
                    c.alignment = Alignment(horizontal="center", vertical="center")

    col_widths = [24, 34, 32, 14, 18, 14, 7, 20, 28, 12, 13, 36]
    for i, w in enumerate(col_widths, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
    ws.freeze_panes = "A3"

    # 시트 2: 도로사업_요약
    sws = wb.create_sheet(title="도로사업_요약")
    sws.merge_cells("A1:G1")
    sws["A1"] = "주요 고속·광역도로 사업노선 요약표 (지도보기 기존/예정 레이어 연동)"
    sws["A1"].font = title_font
    sws["A1"].fill = title_fill
    sws["A1"].alignment = Alignment(horizontal="left", vertical="center")
    sws.row_dimensions[1].height = 26

    sum_headers = ["사업명", "도로명", "구간명", "구분", "진행단계", "개통목표", "핵심 요약"]
    sws.append(sum_headers)
    for col_i in range(1, len(sum_headers) + 1):
        c = sws.cell(row=2, column=col_i)
        c.font = hdr_font
        c.fill = hdr_fill
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border

    for seg in segments:
        rtype = seg.get("road_type", "예정")
        row_fill = expand_fill if "확장" in rtype else (planned_fill if "예정" in rtype else active_fill)
        sws.append([
            seg.get("project_name", ""),
            seg.get("road_name", ""),
            seg.get("section_name", ""),
            rtype,
            seg.get("stage", ""),
            seg.get("target_year", ""),
            seg.get("summary", ""),
        ])
        r_num = sws.max_row
        for col_i in range(1, len(sum_headers) + 1):
            c = sws.cell(row=r_num, column=col_i)
            c.font = body_font
            c.fill = row_fill
            c.border = border

    for i, w in enumerate([24, 34, 32, 10, 18, 14, 48], start=1):
        sws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
    sws.freeze_panes = "A3"

    try:
        wb.save(excel_path)
        return excel_path
    except PermissionError:
        alt_path = excel_path.replace(".xlsx", "_최신업데이트.xlsx")
        wb.save(alt_path)
        return alt_path


def _default_color_for_road(project_name: str, road_type: str) -> str:
    p = project_name or ""
    rt = road_type or ""
    if "확장" in rt:
        if "45호선" in p:
            return "#C026D3"
        if "82호선" in p:
            return "#9333EA"
        if "중부" in p:
            return "#0891B2"
        if "영동" in p:
            return "#0284C7"
        if "57호선" in p:
            return "#A21CAF"
        return "#C026D3"
    is_planned = "예정" in rt
    if "제2순환" in p:
        return "#EA580C" if is_planned else "#0F766E"
    if "세종" in p:
        return "#DC2626" if is_planned else "#2563EB"
    if "계양" in p or "강화" in p:
        return "#9333EA"
    if "광명" in p:
        return "#D97706"
    if "양평" in p or "송파" in p:
        return "#DB2777"
    if "반도체" in p or "화성" in p:
        return "#7C3AED"
    if "지하화" in p:
        return "#E11D48"
    if "제1순환" in p:
        return "#0284C7"
    if "경부" in p:
        return "#1D4ED8"
    if "영동" in p:
        return "#0369A1"
    return "#EA580C" if is_planned else "#0284C7"


def parse_road_excel(excel_source) -> List[Dict[str, Any]]:
    """
    엑셀 파일 경로 또는 BytesIO로부터 도로사업 노선 세그먼트 리스트 파싱.
    컬럼: 사업명, 도로명, 구간명, 구분(기존/예정), 진행단계, 개통목표, 순번, 지점명, 소재지, 위도, 경도, 비고
    """
    wb = openpyxl.load_workbook(excel_source, data_only=True)
    ws = wb["도로사업_노선좌표"] if "도로사업_노선좌표" in wb.sheetnames else wb.active

    # 헤더 행 탐색 ('사업명' 또는 '도로명' 포함 행)
    header_row = 1
    for r in range(1, min(6, ws.max_row + 1)):
        vals = [str(ws.cell(r, c).value or "").strip() for c in range(1, min(15, ws.max_column + 1))]
        if any("도로명" in v or "사업명" in v for v in vals) and any("위도" in v for v in vals):
            header_row = r
            break

    headers = [str(ws.cell(header_row, c).value or "").strip() for c in range(1, ws.max_column + 1)]

    def _find_col(keywords: List[str], default_idx: int) -> int:
        for i, h in enumerate(headers):
            for kw in keywords:
                if kw in h:
                    return i
        return default_idx

    c_proj = _find_col(["사업명"], 0)
    c_road = _find_col(["도로명"], 1)
    c_sect = _find_col(["구간명", "구간"], 2)
    c_type = _find_col(["구분", "기존", "예정"], 3)
    c_stage = _find_col(["진행단계", "단계", "상태"], 4)
    c_year = _find_col(["개통목표", "목표", "연도"], 5)
    c_seq = _find_col(["순번", "순서"], 6)
    c_pt = _find_col(["지점명", "IC", "JCT", "명칭"], 7)
    c_addr = _find_col(["소재지", "주소"], 8)
    c_lat = _find_col(["위도", "lat", "LAT"], 9)
    c_lng = _find_col(["경도", "lng", "LON"], 10)
    c_note = _find_col(["비고", "설명", "요약"], 11)

    grouped: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
    for r in range(header_row + 1, ws.max_row + 1):
        row = [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
        if not any(row):
            continue
        proj = str(row[c_proj] or "").strip() if c_proj < len(row) else ""
        road = str(row[c_road] or "").strip() if c_road < len(row) else ""
        if not proj and not road:
            continue
        if not proj:
            proj = road
        if not road:
            road = proj
        sect = str(row[c_sect] or "").strip() if c_sect < len(row) else ""
        raw_type = str(row[c_type] or "예정").strip() if c_type < len(row) else "예정"
        if "확장" in raw_type or "개량" in raw_type:
            rtype = "확장예정"
        elif "예정" in raw_type or "공사" in raw_type or "계획" in raw_type or "설계" in raw_type:
            rtype = "예정"
        else:
            rtype = "기존"
        stage = str(row[c_stage] or ("공사·추진 예정" if rtype == "예정" else "개통 완료 (운영중)")).strip() if c_stage < len(row) else ""
        target_year = str(row[c_year] or "").strip() if c_year < len(row) else ""
        try:
            seq = float(row[c_seq]) if (c_seq < len(row) and row[c_seq] is not None) else float(r)
        except Exception:
            seq = float(r)
        pt_name = str(row[c_pt] or f"지점{r}").strip() if c_pt < len(row) else f"지점{r}"
        addr = str(row[c_addr] or "").strip() if c_addr < len(row) else ""
        try:
            lat = float(row[c_lat])
            lng = float(row[c_lng])
        except Exception:
            continue
        if not (32.0 <= lat <= 39.5 and 124.0 <= lng <= 132.0):
            continue
        note = str(row[c_note] or "").strip() if c_note < len(row) else ""

        gkey = (proj, road, sect, rtype)
        if gkey not in grouped:
            grouped[gkey] = {
                "project_name": proj,
                "road_name": road,
                "section_name": sect,
                "road_type": rtype,
                "stage": stage,
                "target_year": target_year,
                "color": _default_color_for_road(proj, rtype),
                "summary": f"{proj} · {sect or road} ({stage})",
                "points": [],
            }
        grouped[gkey]["points"].append((seq, pt_name, addr, lat, lng, note))

    # 요약 시트가 있으면 summary 문구 보강
    if "도로사업_요약" in wb.sheetnames:
        sws = wb["도로사업_요약"]
        sum_map = {}
        for r in range(3, sws.max_row + 1):
            p = str(sws.cell(r, 1).value or "").strip()
            rn = str(sws.cell(r, 2).value or "").strip()
            sm = str(sws.cell(r, 7).value or "").strip()
            if rn and sm:
                sum_map[(p, rn)] = sm
        for g in grouped.values():
            if (g["project_name"], g["road_name"]) in sum_map:
                g["summary"] = sum_map[(g["project_name"], g["road_name"])]

    results = []
    for g in grouped.values():
        g["points"].sort(key=lambda x: x[0])
        pts_clean = [
            {"name": x[1], "address": x[2], "lat": x[3], "lng": x[4], "note": x[5]}
            for x in g["points"]
        ]
        if len(pts_clean) < 2:
            continue
        g["points"] = pts_clean
        g["coordinates"] = [[p["lat"], p["lng"]] for p in pts_clean]
        results.append(g)
    return results


def save_segments_to_db(
    segments: List[Dict[str, Any]],
    db_path: str = DB_PATH,
    source_type: str = "excel_master",
    replace_all: bool = True,
) -> Dict[str, Any]:
    ensure_road_projects_table(db_path)
    segments = deduplicate_road_segments(segments)
    conn = _connect_db(db_path)
    cur = conn.cursor()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if replace_all:
        cur.execute("DELETE FROM road_project_segments")

    inserted = 0
    for seg in segments:
        coords = seg.get("coordinates")
        pts = seg.get("points", [])
        if not coords:
            coords = [
                [float(p[2]), float(p[3])] if isinstance(p, (list, tuple)) else [float(p["lat"]), float(p["lng"])]
                for p in pts
            ]
        if not coords:
            continue
        pts_norm = []
        for idx, p in enumerate(pts, start=1):
            if isinstance(p, (list, tuple)):
                pts_norm.append({"name": p[0], "address": p[1], "lat": float(p[2]), "lng": float(p[3]), "note": p[4] if len(p) > 4 else ""})
            else:
                pts_norm.append(p)

        if not replace_all:
            cur.execute(
                "DELETE FROM road_project_segments WHERE project_name=? AND road_name=? AND road_type=?",
                (seg.get("project_name", ""), seg.get("road_name", ""), seg.get("road_type", "예정")),
            )

        cur.execute(
            """
            INSERT INTO road_project_segments
                (project_name, road_name, section_name, road_type, stage, target_year, color, summary, coordinates_json, points_json, source_type, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                seg.get("project_name", ""),
                seg.get("road_name", ""),
                seg.get("section_name", ""),
                seg.get("road_type", "예정"),
                seg.get("stage", ""),
                seg.get("target_year", ""),
                seg.get("color") or _default_color_for_road(seg.get("project_name", ""), seg.get("road_type", "예정")),
                seg.get("summary", ""),
                json.dumps(coords),
                json.dumps(pts_norm, ensure_ascii=False),
                source_type,
                now_str,
            ),
        )
        inserted += 1

    conn.commit()
    total_cnt = cur.execute("SELECT COUNT(*) FROM road_project_segments").fetchone()[0]
    conn.close()
    return {"inserted": inserted, "total_segments": total_cnt, "updated_at": now_str}


def init_road_projects_if_needed(db_path: str = DB_PATH, excel_path: str = MASTER_EXCEL_PATH) -> Dict[str, Any]:
    """마스터 엑셀이 없으면 생성하고, DB가 비어 있으면 엑셀에서 자동 적재."""
    global _ROAD_PROJECTS_INITIALIZED
    ensure_road_projects_table(db_path)

    if not os.path.exists(excel_path):
        write_master_excel(BUILTIN_ROAD_PROJECTS, excel_path)

    conn = _connect_db(db_path)
    cnt = conn.execute("SELECT COUNT(*) FROM road_project_segments").fetchone()[0]
    conn.close()

    if cnt == 0:
        segs = parse_road_excel(excel_path)
        res = save_segments_to_db(segs, db_path=db_path, source_type="excel_master", replace_all=True)
        _ROAD_PROJECTS_INITIALIZED = True
        return res

    _ROAD_PROJECTS_INITIALIZED = True
    return {"inserted": 0, "total_segments": cnt}


def update_road_project_segment(
    seg_id: int,
    payload: Dict[str, Any],
    db_path: str = DB_PATH,
    excel_path: str = MASTER_EXCEL_PATH,
) -> Dict[str, Any]:
    """
    기존 도로사업 노선의 지점 좌표(points), 완공목표(target_year), 진행단계(stage), 요약(summary) 등을
    사후 확정 시 즉시 수정하고 DB + 마스터 엑셀 + 연동 예정IC 좌표까지 일괄 반영합니다.
    """
    ensure_road_projects_table(db_path)
    conn = _connect_db(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    row = cur.execute("SELECT * FROM road_project_segments WHERE id = ?", (int(seg_id),)).fetchone()
    if not row:
        conn.close()
        return {"status": "error", "message": f"도로사업(id={seg_id})을 찾을 수 없습니다."}

    seg = dict(row)
    project_name = str(payload.get("project_name") if payload.get("project_name") is not None else seg["project_name"]).strip()
    road_name = str(payload.get("road_name") if payload.get("road_name") is not None else seg["road_name"]).strip()
    section_name = str(payload.get("section_name") if payload.get("section_name") is not None else seg["section_name"]).strip()
    road_type = str(payload.get("road_type") if payload.get("road_type") is not None else seg["road_type"]).strip()
    stage = str(payload.get("stage") if payload.get("stage") is not None else seg["stage"]).strip()
    target_year = str(payload.get("target_year") if payload.get("target_year") is not None else seg["target_year"]).strip()
    summary = str(payload.get("summary") if payload.get("summary") is not None else seg["summary"]).strip()
    color = str(payload.get("color") if payload.get("color") is not None else seg["color"]).strip() or seg["color"]

    raw_pts = payload.get("points")
    if raw_pts is not None:
        pts_norm = []
        for idx, p in enumerate(raw_pts, start=1):
            try:
                lat = round(float(p.get("lat")), 6)
                lng = round(float(p.get("lng")), 6)
            except Exception:
                continue
            if not (32.0 <= lat <= 39.8 and 124.0 <= lng <= 132.0):
                continue
            pts_norm.append({
                "name": str(p.get("name") or f"지점{idx}").strip(),
                "address": str(p.get("address") or "").strip(),
                "lat": lat,
                "lng": lng,
                "note": str(p.get("note") or "").strip(),
            })
        if len(pts_norm) < 2:
            conn.close()
            return {"status": "error", "message": "유효한 위경도 지점이 최소 2개 이상 필요합니다."}
        coords = [[p["lat"], p["lng"]] for p in pts_norm]
    else:
        pts_norm = json.loads(seg.get("points_json") or "[]")
        coords = json.loads(seg.get("coordinates_json") or "[]")

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur.execute(
        """
        UPDATE road_project_segments
           SET project_name=?, road_name=?, section_name=?, road_type=?, stage=?,
               target_year=?, color=?, summary=?, coordinates_json=?, points_json=?,
               source_type='manual_edit', updated_at=?
         WHERE id=?
        """,
        (
            project_name, road_name, section_name, road_type, stage,
            target_year, color, summary,
            json.dumps(coords), json.dumps(pts_norm, ensure_ascii=False),
            now_str, int(seg_id),
        ),
    )

    # 연동 예정IC(highway_ic_locations) 좌표도 동일 명칭이 있으면 함께 보정
    ic_synced = 0
    if payload.get("sync_ic", True):
        try:
            try:
                from highway_ic_manager import wgs84_to_epsg5186
            except ImportError:
                from backend.highway_ic_manager import wgs84_to_epsg5186
            for p in pts_norm:
                nm = p["name"]
                nm_clean = nm.replace("(예상)", "").replace("(연계예상)", "").replace("(연계)", "").strip()
                x5, y5 = wgs84_to_epsg5186(p["lat"], p["lng"])
                cur.execute(
                    """
                    UPDATE highway_ic_locations
                       SET lat=?, lng=?, x_5186=?, y_5186=?,
                           completion_year=CASE WHEN ? != '' THEN ? ELSE completion_year END,
                           dong_name=CASE WHEN ? != '' THEN ? ELSE dong_name END,
                           updated_at=?
                     WHERE ic_type='예정' AND (ic_name=? OR ic_name=? OR REPLACE(ic_name,'(예상)','')=?)
                    """,
                    (
                        p["lat"], p["lng"], x5, y5,
                        target_year, target_year,
                        p["address"], p["address"],
                        now_str[:16], nm, nm_clean, nm_clean,
                    ),
                )
                ic_synced += cur.rowcount
        except Exception:
            pass

    conn.commit()
    all_rows = [dict(r) for r in cur.execute("SELECT * FROM road_project_segments ORDER BY id").fetchall()]
    updated_row = dict(cur.execute("SELECT * FROM road_project_segments WHERE id=?", (int(seg_id),)).fetchone())
    conn.close()

    # 마스터 엑셀 & 보조 DB 동기화
    excel_segs = [
        {
            "project_name": r["project_name"],
            "road_name": r["road_name"],
            "section_name": r["section_name"],
            "road_type": r["road_type"],
            "stage": r["stage"],
            "target_year": r["target_year"],
            "color": r["color"],
            "summary": r["summary"],
            "points": json.loads(r.get("points_json") or "[]"),
        }
        for r in all_rows
    ]
    saved_excel = write_master_excel(excel_segs, excel_path)
    alt_db = os.path.join(PROJECT_ROOT, "data", "map_data.db")
    if os.path.exists(alt_db) and os.path.abspath(alt_db) != os.path.abspath(db_path):
        try:
            save_segments_to_db(excel_segs, db_path=alt_db, source_type="manual_edit", replace_all=True)
        except Exception:
            pass

    return {
        "status": "success",
        "segment": updated_row,
        "ic_synced": ic_synced,
        "excel_saved": saved_excel,
        "updated_at": now_str,
    }


def sync_ic_coord_to_road_segments(
    ic_name: str,
    lat: float,
    lng: float,
    dong_name: str = "",
    db_path: str = DB_PATH,
    excel_path: str = MASTER_EXCEL_PATH,
) -> int:
    """예정IC 좌표를 수정했을 때 동일 지점명을 가진 road_project_segments 노선 선형도 자동 보정."""
    if not ic_name:
        return 0
    ensure_road_projects_table(db_path)
    conn = _connect_db(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    target_norm = ic_name.replace("(예상)", "").replace("(연계예상)", "").replace("(연계)", "").strip()
    rows = [dict(r) for r in cur.execute("SELECT * FROM road_project_segments ORDER BY id").fetchall()]
    updated_segs = 0
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for r in rows:
        pts = json.loads(r.get("points_json") or "[]")
        changed = False
        for p in pts:
            pn = str(p.get("name") or "").strip()
            pn_norm = pn.replace("(예상)", "").replace("(연계예상)", "").replace("(연계)", "").strip()
            if pn == ic_name or pn_norm == target_norm:
                p["lat"] = round(float(lat), 6)
                p["lng"] = round(float(lng), 6)
                if dong_name:
                    p["address"] = dong_name
                changed = True
        if changed and len(pts) >= 2:
            coords = [[float(p["lat"]), float(p["lng"])] for p in pts]
            cur.execute(
                "UPDATE road_project_segments SET coordinates_json=?, points_json=?, updated_at=? WHERE id=?",
                (json.dumps(coords), json.dumps(pts, ensure_ascii=False), now_str, r["id"]),
            )
            r["points_json"] = json.dumps(pts, ensure_ascii=False)
            updated_segs += 1
    if updated_segs > 0:
        conn.commit()
        excel_segs = [
            {
                "project_name": r["project_name"],
                "road_name": r["road_name"],
                "section_name": r["section_name"],
                "road_type": r["road_type"],
                "stage": r["stage"],
                "target_year": r["target_year"],
                "color": r["color"],
                "summary": r["summary"],
                "points": json.loads(r.get("points_json") or "[]"),
            }
            for r in rows
        ]
        try:
            write_master_excel(excel_segs, excel_path)
        except Exception:
            pass
    conn.close()
    return updated_segs


def get_all_road_projects(db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    if not _ROAD_PROJECTS_INITIALIZED:
        init_road_projects_if_needed(db_path)
    conn = _connect_db(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM road_project_segments ORDER BY road_type DESC, project_name, id").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def sync_from_master_excel(db_path: str = DB_PATH, excel_path: str = MASTER_EXCEL_PATH) -> Dict[str, Any]:
    if not os.path.exists(excel_path):
        write_master_excel(BUILTIN_ROAD_PROJECTS, excel_path)
    segs = parse_road_excel(excel_path)
    res = save_segments_to_db(segs, db_path=db_path, source_type="excel_master", replace_all=True)
    res["excel_path"] = excel_path
    return res


def sync_road_projects_via_api(db_path: str = DB_PATH, excel_path: str = MASTER_EXCEL_PATH) -> Dict[str, Any]:
    """
    1) DB highway_ic_locations의 최신 IC 실측 좌표와 도로사업 지점을 매칭하여 좌표 자동 보정
    2) V-World Data API (LT_C_UPISUQ151) 연결 상태 및 최신 고시 도로 정보 점검
    3) 보정 결과를 DB 및 마스터 엑셀에 반영
    """
    init_road_projects_if_needed(db_path, excel_path)
    conn = _connect_db(db_path)
    conn.row_factory = sqlite3.Row

    # 1) highway_ic_locations 최신 IC 좌표 사전 구축
    ic_lookup: Dict[str, Tuple[float, float, str, str]] = {}
    try:
        for r in conn.execute("SELECT ic_name, lat, lng, dong_name, stage_detail FROM highway_ic_locations WHERE lat IS NOT NULL AND lng IS NOT NULL").fetchall():
            ic_lookup[str(r["ic_name"]).strip()] = (float(r["lat"]), float(r["lng"]), str(r["dong_name"] or ""), str(r["stage_detail"] or ""))
    except Exception:
        pass

    segs = [dict(r) for r in conn.execute("SELECT * FROM road_project_segments ORDER BY id").fetchall()]
    updated_points = 0
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rebuilt_for_excel = []

    for seg in segs:
        pts = json.loads(seg.get("points_json") or "[]")
        coords = json.loads(seg.get("coordinates_json") or "[]")
        changed = False
        for idx, p in enumerate(pts):
            nm = str(p.get("name", "")).strip()
            if nm in ic_lookup:
                nlat, nlng, ndong, _ = ic_lookup[nm]
                if abs(float(p.get("lat", 0)) - nlat) > 1e-5 or abs(float(p.get("lng", 0)) - nlng) > 1e-5:
                    p["lat"] = round(nlat, 6)
                    p["lng"] = round(nlng, 6)
                    if ndong and not p.get("address"):
                        p["address"] = ndong
                    updated_points += 1
                    changed = True
        if changed and pts:
            coords = [[float(p["lat"]), float(p["lng"])] for p in pts]
            conn.execute(
                "UPDATE road_project_segments SET coordinates_json=?, points_json=?, source_type=?, updated_at=? WHERE id=?",
                (json.dumps(coords), json.dumps(pts, ensure_ascii=False), "api_ic_sync", now_str, seg["id"]),
            )
        rebuilt_for_excel.append({
            "project_name": seg["project_name"],
            "road_name": seg["road_name"],
            "section_name": seg["section_name"],
            "road_type": seg["road_type"],
            "stage": seg["stage"],
            "target_year": seg["target_year"],
            "color": seg["color"],
            "summary": seg["summary"],
            "points": pts,
        })

    # 2) V-World API 도로구역 연결 점검 (실시간 상태 확인)
    vworld_status = "skipped"
    vworld_count = 0
    try:
        import requests
        vkey = os.environ.get("VWORLD_API_KEY", "8E5DFFF6-C1E4-48F4-83C4-0A49E53D59DE")
        resp = requests.get(
            "https://api.vworld.kr/req/data",
            params={
                "service": "data",
                "request": "GetFeature",
                "data": "LT_C_UPISUQ151",
                "key": vkey,
                "domain": os.environ.get("VWORLD_DOMAIN", "ai-auction-experts.cloud"),
                "geomFilter": "BOX(127.14,37.48,127.25,37.56)",
                "size": "10",
                "format": "json",
            },
            headers={"Referer": "https://ai-auction-experts.cloud"},
            timeout=6,
        )
        if resp.status_code == 200:
            jd = resp.json().get("response", {})
            vworld_status = jd.get("status", "UNKNOWN")
            if vworld_status == "OK":
                vworld_count = int(jd.get("record", {}).get("total", 0) or 0)
    except Exception as e:
        vworld_status = f"offline({str(e)[:40]})"

    conn.commit()
    conn.close()

    saved_excel = write_master_excel(rebuilt_for_excel, excel_path)
    return {
        "status": "success",
        "total_segments": len(segs),
        "ic_lookup_count": len(ic_lookup),
        "updated_points": updated_points,
        "vworld_api_status": vworld_status,
        "vworld_sample_roads": vworld_count,
        "excel_saved": saved_excel,
        "updated_at": now_str,
    }


def _convert_coords_if_epsg5186(x: float, y: float) -> Tuple[float, float]:
    """좌표가 WGS84 범위(lng 124~132, lat 32~39.5) 밖이면 EPSG:5186으로 간주해 WGS84(lat, lng)로 변환."""
    if 124.0 <= x <= 132.0 and 32.0 <= y <= 39.5:
        return round(y, 6), round(x, 6)
    try:
        from highway_ic_manager import epsg5186_to_wgs84
        return epsg5186_to_wgs84(x, y)
    except Exception:
        return round(y, 6), round(x, 6)


def import_uploaded_road_file(
    filename: str,
    file_bytes: bytes,
    default_project_name: str = "",
    default_road_type: str = "예정",
    replace_all: bool = False,
    db_path: str = DB_PATH,
    excel_path: str = MASTER_EXCEL_PATH,
) -> Dict[str, Any]:
    """
    업로드된 파일(.xlsx, .geojson, .json, .zip(SHP))을 파싱해 road_project_segments에 반영.
    """
    ext = os.path.splitext(filename or "")[1].lower()
    if ext in (".xlsx", ".xlsm"):
        segs = parse_road_excel(io.BytesIO(file_bytes))
        if not segs:
            return {"status": "error", "message": "엑셀 파일에서 유효한 도로 노선 좌표(최소 2개 지점)를 찾지 못했습니다."}
        res = save_segments_to_db(segs, db_path=db_path, source_type="excel_upload", replace_all=replace_all)
        # 마스터 엑셀에도 최신 전체 DB 동기화
        all_rows = get_all_road_projects(db_path)
        excel_segs = [
            {
                "project_name": r["project_name"],
                "road_name": r["road_name"],
                "section_name": r["section_name"],
                "road_type": r["road_type"],
                "stage": r["stage"],
                "target_year": r["target_year"],
                "color": r["color"],
                "summary": r["summary"],
                "points": json.loads(r.get("points_json") or "[]"),
            }
            for r in all_rows
        ]
        write_master_excel(excel_segs, excel_path)
        return {"status": "success", "format": "excel", **res}

    if ext in (".geojson", ".json"):
        gj = json.loads(file_bytes.decode("utf-8-sig"))
        feats = gj.get("features", []) if isinstance(gj, dict) else []
        segs = []
        for idx, f in enumerate(feats, start=1):
            props = f.get("properties") or {}
            geom = f.get("geometry") or {}
            gtype = geom.get("type", "")
            raw_coords = geom.get("coordinates") or []
            lines = []
            if gtype == "LineString":
                lines = [raw_coords]
            elif gtype == "MultiLineString":
                lines = raw_coords
            else:
                continue

            proj = str(props.get("project_name") or props.get("사업명") or default_project_name or os.path.splitext(filename)[0]).strip()
            road = str(props.get("road_name") or props.get("도로명") or props.get("ROAD_NAME") or props.get("name") or f"{proj}_{idx}").strip()
            sect = str(props.get("section_name") or props.get("구간명") or "").strip()
            rtype_raw = str(props.get("road_type") or props.get("구분") or default_road_type).strip()
            rtype = "확장예정" if ("확장" in rtype_raw or "개량" in rtype_raw) else ("예정" if ("예정" in rtype_raw or "공사" in rtype_raw) else "기존")
            stage = str(props.get("stage") or props.get("진행단계") or ("공사·추진 예정" if rtype == "예정" else "개통 완료")).strip()
            year = str(props.get("target_year") or props.get("개통목표") or "").strip()

            conv_lines = []
            for ln in lines:
                pts = []
                for c in ln:
                    if len(c) >= 2:
                        lat, lng = _convert_coords_if_epsg5186(float(c[0]), float(c[1]))
                        pts.append([lat, lng])
                if len(pts) >= 2:
                    conv_lines.append(pts)
            if not conv_lines:
                continue
            coords_payload = conv_lines[0] if len(conv_lines) == 1 else conv_lines
            first_pt = conv_lines[0][0]
            last_pt = conv_lines[-1][-1]
            segs.append({
                "project_name": proj,
                "road_name": road,
                "section_name": sect,
                "road_type": rtype,
                "stage": stage,
                "target_year": year,
                "color": _default_color_for_road(proj, rtype),
                "summary": str(props.get("summary") or props.get("비고") or f"{proj} · {road} (GeoJSON 업로드)"),
                "coordinates": coords_payload,
                "points": [
                    {"name": f"{road} 시점", "address": "", "lat": first_pt[0], "lng": first_pt[1], "note": "GeoJSON"},
                    {"name": f"{road} 종점", "address": "", "lat": last_pt[0], "lng": last_pt[1], "note": "GeoJSON"},
                ],
            })
        if not segs:
            return {"status": "error", "message": "GeoJSON에서 LineString/MultiLineString 도로 선형을 찾지 못했습니다."}
        res = save_segments_to_db(segs, db_path=db_path, source_type="geojson_upload", replace_all=replace_all)
        return {"status": "success", "format": "geojson", **res}

    if ext == ".zip":
        import shapefile  # pyshp
        tmpdir = tempfile.mkdtemp(prefix="road_shp_")
        try:
            with zipfile.ZipFile(io.BytesIO(file_bytes), "r") as zf:
                zf.extractall(tmpdir)
            shp_files = []
            for root, _, files in os.walk(tmpdir):
                for fn in files:
                    if fn.lower().endswith(".shp"):
                        shp_files.append(os.path.join(root, fn))
            if not shp_files:
                return {"status": "error", "message": "ZIP 파일 내에 .shp 파일이 없습니다."}
            sf = shapefile.Reader(shp_files[0], encoding="cp949")
            fields = [f[0] for f in sf.fields[1:]]
            segs = []
            for idx, sr in enumerate(sf.iterShapeRecords(), start=1):
                rec = dict(zip(fields, sr.record))
                shp = sr.shape
                if not shp.points or len(shp.points) < 2:
                    continue
                parts = list(shp.parts) + [len(shp.points)]
                conv_lines = []
                for p_i in range(len(parts) - 1):
                    sub = shp.points[parts[p_i]:parts[p_i + 1]]
                    pts = [_convert_coords_if_epsg5186(float(x), float(y)) for x, y in sub]
                    if len(pts) >= 2:
                        conv_lines.append([[lat, lng] for lat, lng in pts])
                if not conv_lines:
                    continue
                proj = str(rec.get("사업명") or rec.get("PROJECT") or default_project_name or os.path.splitext(filename)[0]).strip()
                road = str(rec.get("도로명") or rec.get("ROAD_NAME") or rec.get("NAME") or f"{proj}_{idx}").strip()
                rtype_raw = str(rec.get("구분") or rec.get("STATUS") or default_road_type).strip()
                rtype = "확장예정" if ("확장" in rtype_raw or "개량" in rtype_raw) else ("예정" if ("예정" in rtype_raw or "공사" in rtype_raw) else "기존")
                coords_payload = conv_lines[0] if len(conv_lines) == 1 else conv_lines
                first_pt = conv_lines[0][0]
                last_pt = conv_lines[-1][-1]
                segs.append({
                    "project_name": proj,
                    "road_name": road,
                    "section_name": str(rec.get("구간명") or "").strip(),
                    "road_type": rtype,
                    "stage": str(rec.get("진행단계") or ("공사·추진 예정" if rtype == "예정" else "개통 완료")).strip(),
                    "target_year": str(rec.get("개통목표") or "").strip(),
                    "color": _default_color_for_road(proj, rtype),
                    "summary": f"{proj} · {road} (SHP 업로드)",
                    "coordinates": coords_payload,
                    "points": [
                        {"name": f"{road} 시점", "address": "", "lat": first_pt[0], "lng": first_pt[1], "note": "SHP"},
                        {"name": f"{road} 종점", "address": "", "lat": last_pt[0], "lng": last_pt[1], "note": "SHP"},
                    ],
                })
            if not segs:
                return {"status": "error", "message": "SHP에서 유효한 선형 도로를 추출하지 못했습니다."}
            res = save_segments_to_db(segs, db_path=db_path, source_type="shp_upload", replace_all=replace_all)
            return {"status": "success", "format": "shp_zip", **res}
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    return {"status": "error", "message": f"지원하지 않는 파일 형식입니다 ({ext}). .xlsx, .geojson, .zip(SHP)을 업로드해 주세요."}


if __name__ == "__main__":
    excel_out = write_master_excel(BUILTIN_ROAD_PROJECTS, MASTER_EXCEL_PATH)
    print(f"[OK] Master Excel written: {excel_out}")
    res = sync_from_master_excel(DB_PATH, excel_out)
    print(f"[OK] Local DB synced: {res}")
    alt_db = os.path.join(PROJECT_ROOT, "data", "map_data.db")
    if os.path.exists(alt_db):
        res2 = sync_from_master_excel(alt_db, excel_out)
        print(f"[OK] Alt DB synced: {res2}")
