import os
import json
import math
import zipfile
import tempfile
import sqlite3
import shapely
from shapely.geometry import box, shape

try:
    import geopandas as gpd
except Exception:
    gpd = None

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "data", "map_data.db")
ZIP_PATH = os.path.join(os.path.dirname(BASE_DIR), "data", "산업단지", "전국산업단지.zip")
TAEKJI_GEOJSON_PATH = os.path.join(os.path.dirname(BASE_DIR), "public", "data", "taekji.geojson")
REF_JSON = r"C:\Users\llll\Documents\두인경매\온비드크롤링\weekly_reference_data.json"

# 전국 주요 반도체 클러스터·신규 국가첨단산단·수도권 핵심 도시첨단/일반산업단지 예정지역 (상세 메타데이터 포함)
PLANNED_INDUSTRIAL_CLUSTERS = [
    # ─── 1. 용인·안성·평택·이천·화성 (경기 남부 반도체 메가클러스터) ───
    {
        "name": "[국가산단 예정] 용인 첨단시스템반도체 클러스터 국가산업단지 (이동·남사읍 삼성전자)",
        "min_lat": 37.1371, "max_lat": 37.1654, "min_lng": 127.1797, "max_lng": 127.2269,
        "match_existing_id": 747,
        "meta": {
            "category": "국가첨단전략산업단지 (국가산단)",
            "location": "경기도 용인시 처인구 이동읍·남사읍 일원",
            "area_sqm": 7280000,
            "area_text": "약 728만㎡ (약 220만 평)",
            "stage": "국가산단 계획 승인 완료 · 토지보상 및 이주대책 추진",
            "timeline": "2024년 말 계획승인 / 2026년 부지착공 / 2030년 1호 팹 가동 목표",
            "developer": "한국토지주택공사(LH)",
            "key_industries": "삼성전자 첨단 시스템반도체 팹 6기 (총 360조원 투자), 소부장·팹리스 150여 개사",
            "investment_point": "인근 용인이동 공공주택지구(1.6만 호)·국도45호선 확장·경강선 연장 수혜 핵심지",
        },
    },
    {
        "name": "[일반산단 조성/예정] 용인 반도체클러스터 일반산업단지 (원삼면 SK하이닉스 본단지)",
        "min_lat": 37.1375, "max_lat": 37.1667, "min_lng": 127.3062, "max_lng": 127.3313,
        "meta": {
            "category": "일반산업단지 (반도체 특화단지)",
            "location": "경기도 용인시 처인구 원삼면 독성리·고당리·죽능리 일원",
            "area_sqm": 4156135,
            "area_text": "약 415만㎡ (약 126만 평)",
            "stage": "부지조성 및 SK하이닉스 1기 팹 착공 진행 중",
            "timeline": "2025년 1기 팹 착공 / 2027년 5월 1기 팹 준공·가동 목표",
            "developer": "용인일반산업단지(주) (SK에코플랜트 등)",
            "key_industries": "SK하이닉스 차세대 메모리·HBM 팹 4기 (총 122조원 투자), 협력 소부장 50여 개사",
            "investment_point": "세종~포천고속도로 남용인IC 개통 및 원삼면 일대 협력사·상주인구 급증 예상",
        },
    },
    {
        "name": "[일반산단 조성/예정] 용인 죽능일반산업단지 (원삼면 SK하이닉스 협력단지)",
        "min_lat": 37.1321, "max_lat": 37.1355, "min_lng": 127.3028, "max_lng": 127.3071,
        "match_existing_id": 724,
        "meta": {
            "category": "일반산업단지 (반도체 협력화단지)",
            "location": "경기도 용인시 처인구 원삼면 죽능리 일원",
            "area_sqm": 60000,
            "area_text": "약 6만㎡ (약 1.8만 평)",
            "stage": "산단계획 승인 및 조성 추진",
            "timeline": "2025~2027년 준공 목표",
            "developer": "민간 실수요자 조합",
            "key_industries": "SK하이닉스 반도체 소재·부품·장비(소부장) 협력기업",
            "investment_point": "원삼면 SK하이닉스 본단지 바로 인접 배후 협력 거점",
        },
    },
    {
        "name": "[소부장 특화단지지정/예정] 안성 동신 일반산업단지 (반도체 소부장 특화단지)",
        "min_lat": 37.0320, "max_lat": 37.0515, "min_lng": 127.2950, "max_lng": 127.3210,
        "meta": {
            "category": "일반산업단지 (정부 지정 반도체 소부장 특화단지)",
            "location": "경기도 안성시 보개면 동신리 일원",
            "area_sqm": 1570000,
            "area_text": "약 157만㎡ (약 47.5만 평)",
            "stage": "특화단지 지정 완료 · 산단계획 승인 및 인허가 절차 진행",
            "timeline": "2026~2027년 착공 / 2030년 준공 목표",
            "developer": "한국산업단지공단 (KICOX)",
            "key_industries": "반도체 장비·소재·부품(소부장) 특화 클러스터",
            "investment_point": "용인 SK하이닉스·평택 삼성전자 중간 거점, 세종~포천고속도로 안성맞춤IC 인접",
        },
    },
    {
        "name": "[도시첨단 예정] 경기용인 플랫폼시티 도시첨단산업단지 (보정·마북)",
        "min_lat": 37.2895, "max_lat": 37.3035, "min_lng": 127.0920, "max_lng": 127.1105,
        "match_existing_id": 740,
        "meta": {
            "category": "도시첨단산업단지 · 복합자족도시개발",
            "location": "경기도 용인시 기흥구 보정동·마북동·신갈동 일원",
            "area_sqm": 2729000,
            "area_text": "전체 273만㎡ 중 첨단산업·R&D 용지 약 45만㎡ (약 13.6만 평)",
            "stage": "실시계획 인가 완료 · 부지조성 착공 진행 중",
            "timeline": "2025년 착공 / 2030년 준공 목표",
            "developer": "경기도 · 용인시 · 경기주택도시공사(GH) · 용인도시공사",
            "key_industries": "반도체 R&D·AI·바이오·복합환승센터(GTX-A 구성역 직결)",
            "investment_point": "GTX-A 구성역·수인분당선 더블역세권 및 경부고속도로 EX-Hub 직결 최고급 자족도시",
        },
    },
    {
        "name": "[일반산단 조성/예정] 평택 브레인시티 일반산업단지 (카이스트·아주대병원)",
        "min_lat": 37.0180, "max_lat": 37.0430, "min_lng": 127.0810, "max_lng": 127.1180,
        "meta": {
            "category": "일반산업단지 (첨단복합산업단지)",
            "location": "경기도 평택시 도일동 일원",
            "area_sqm": 4820000,
            "area_text": "약 482만㎡ (약 146만 평)",
            "stage": "부지조성 및 주거·산업시설 순차 분양·착공 중",
            "timeline": "2025~2028년 단계별 준공 (카이스트 평택캠퍼스·아주대병원 조성)",
            "developer": "평택도시공사 · 브레인시티프로젝트금융투자(주)",
            "key_industries": "삼성전자 평택캠퍼스 연계 반도체·AI·KAIST 평택캠퍼스·의료바이오",
            "investment_point": "삼성 고덕캠퍼스 직주근접 배후, 지제역(SRT·GTX-A/C 연장 추진) 접근성 우수",
        },
    },
    {
        "name": "[일반산단 예정] 화성 H-테크노밸리 일반산업단지 (양감면 반도체·미래차)",
        "min_lat": 37.0650, "max_lat": 37.0820, "min_lng": 126.9320, "max_lng": 126.9560,
        "meta": {
            "category": "일반산업단지 (반도체·미래차 특화)",
            "location": "경기도 화성시 양감면 요당리 일원",
            "area_sqm": 736000,
            "area_text": "약 73.6만㎡ (약 22.3만 평)",
            "stage": "산업단지계획 승인 완료 · 토지보상 및 착공 추진",
            "timeline": "2025년 착공 / 2028년 준공 목표",
            "developer": "화성도시공사 · (주)한화",
            "key_industries": "반도체 소부장·미래차 부품·첨단 제조업",
            "investment_point": "서해선·평택제천고속도로 청북IC 인접, 화성·평택 반도체 벨트 확장축",
        },
    },
    {
        "name": "[국가/첨단 예정] 화성 송산그린시티 국제테마파크·첨단산업복합지구",
        "min_lat": 37.2480, "max_lat": 37.2850, "min_lng": 126.7650, "max_lng": 126.8250,
        "meta": {
            "category": "복합신도시·첨단산업·관광레저 예정지구",
            "location": "경기도 화성시 송산면·남양읍·새솔동 일원",
            "area_sqm": 5560000,
            "area_text": "서측·남측 첨단·테마지구 약 556만㎡ (전체 1,680만 평)",
            "stage": "국제테마파크(파라마운트) 관광단지 지정 및 서측지구 단계별 조성",
            "timeline": "2026년 테마파크 착공 / 2029~2030년 1단계 개장 목표",
            "developer": "한국수자원공사(K-water) · 신세계화성",
            "key_industries": "글로벌 테마파크(파라마운트)·미래모빌리티(K-City)·R&D 복합단지",
            "investment_point": "신안산선 연장·서해선 국제테마파크역(예정) 신설, 시화호권 대형 개발축",
        },
    },
    {
        "name": "[도시첨단 예정] 수원 R&D 사이언스파크 도시첨단산업단지 (입북동)",
        "min_lat": 37.2910, "max_lat": 37.3020, "min_lng": 126.9510, "max_lng": 126.9680,
        "meta": {
            "category": "도시첨단산업단지 · 연구개발특구 추진",
            "location": "경기도 수원시 권선구 입북동 일원 (성균관대 자연과학캠퍼스 인접)",
            "area_sqm": 352600,
            "area_text": "약 35.3만㎡ (약 10.7만 평)",
            "stage": "개발제한구역(GB) 해제 조건부 통과 · 도시개발·산단 조성 추진",
            "timeline": "2025년 구역지정 / 2027년 착공 / 2030년 준공 목표",
            "developer": "수원특례시 · 성균관대학교 협력",
            "key_industries": "AI·반도체·바이오·에너지 R&D 연구개발 클러스터",
            "investment_point": "성균관대역(1호선)·신분당선 연장 구운역(예정) 및 서수원권 첨단 자족거점",
        },
    },
    {
        "name": "[일반산단 예정] 오산 가장3 일반산업단지 및 세교3 배후 첨단산단",
        "min_lat": 37.1630, "max_lat": 37.1760, "min_lng": 127.0220, "max_lng": 127.0440,
        "meta": {
            "category": "일반산업단지 (반도체 소부장 배후)",
            "location": "경기도 오산시 가장동·지곶동 일원",
            "area_sqm": 330000,
            "area_text": "약 33만㎡ (약 10만 평)",
            "stage": "산단 조성·확장 및 인접 오산세교3 공공주택지구(3.1만 호) 연계 추진",
            "timeline": "2025~2029년 순차 준공 목표",
            "developer": "오산시 · 민간/공공 합동",
            "key_industries": "어플라이드머티어리얼즈·램리서치 등 글로벌 반도체 장비 R&D 연계 소부장",
            "investment_point": "화성 동탄·용인 남사·평택 고덕을 연결하는 K-반도체 벨트 정중앙 입지",
        },
    },
    {
        "name": "[일반산단 예정] 이천 대월2·부발 반도체 배후 일반산업단지",
        "min_lat": 37.2460, "max_lat": 37.2620, "min_lng": 127.4980, "max_lng": 127.5230,
        "meta": {
            "category": "일반산업단지 (SK하이닉스 이천 배후)",
            "location": "경기도 이천시 대월면·부발읍 일원",
            "area_sqm": 450000,
            "area_text": "약 45만㎡ (약 13.6만 평)",
            "stage": "산단계획 수립 및 수도권 자연보전권역 연접 개발 추진",
            "timeline": "2025~2028년 조성 목표",
            "developer": "이천시 · 민간/공공 합동",
            "key_industries": "SK하이닉스 이천캠퍼스(M16) 협력 반도체 장비·소재 기업",
            "investment_point": "부발역(경강선·GTX-D 추진·중부내륙선) 초인접, 반도체 종사자 수요 풍부",
        },
    },

    # ─── 2. 수도권 3기 신도시·서울 인접 도시첨단 테크노밸리 및 바이오 특화단지 ───
    {
        "name": "[도시첨단 예정] 광명시흥 테크노밸리 도시첨단·일반산업단지",
        "min_lat": 37.4110, "max_lat": 37.4310, "min_lng": 126.8360, "max_lng": 126.8580,
        "meta": {
            "category": "도시첨단산업단지 + 일반산업단지 + 유통단지 복합",
            "location": "경기도 광명시 가학동·시흥시 논곡동·무지내동 일원",
            "area_sqm": 2449000,
            "area_text": "전체 약 245만㎡ (약 74만 평 / 도시첨단·일반산단 147만㎡)",
            "stage": "부지조성 공사 진행 중 · 순차 분양 중",
            "timeline": "2024~2026년 단계별 준공",
            "developer": "경기주택도시공사(GH) · 한국토지주택공사(LH)",
            "key_industries": "AI·자율주행·첨단R&D·지식산업센터·제조업",
            "investment_point": "인접 광명시흥 3기 신도시(7만 호) 및 신안산선 학온역(예정) 직결 수혜",
        },
    },
    {
        "name": "[바이오 특화단지 예정] 시흥 배곧·정왕 국가첨단전략산업 바이오 특화단지",
        "min_lat": 37.3620, "max_lat": 37.3810, "min_lng": 126.7160, "max_lng": 126.7430,
        "meta": {
            "category": "국가첨단전략산업 바이오 특화단지 (경제자유구역)",
            "location": "경기도 시흥시 배곧동·정왕동 일원 (서울대 시흥캠퍼스 인접)",
            "area_sqm": 880000,
            "area_text": "약 88만㎡ (약 26.6만 평)",
            "stage": "정부 바이오 특화단지 지정 완료 (2024.06) · 서울대병원 착공 및 R&D 조성",
            "timeline": "2025년 시흥배곧서울대병원 착공 / 2029년 개원 및 바이오클러스터 조성",
            "developer": "시흥시 · 서울대학교 · 경기경제자유구역청",
            "key_industries": "바이오 의약품 R&D · 의료기기 · AI 바이오 · 종근당 등 선도기업",
            "investment_point": "인천 송도 바이오단지와 배곧대교(추진)로 연결되는 세계 최대 바이오 벨트",
        },
    },
    {
        "name": "[바이오 특화단지 예정] 인천 송도 11공구 바이오·첨단산업 특화단지",
        "min_lat": 37.3650, "max_lat": 37.3920, "min_lng": 126.6580, "max_lng": 126.6920,
        "meta": {
            "category": "국가첨단전략산업 바이오 특화단지 (인천경제자유구역)",
            "location": "인천광역시 연수구 송도동 11공구 일원",
            "area_sqm": 6920000,
            "area_text": "11공구 전체 약 692만㎡ (산업·연구용지 약 99만㎡ / 30만 평)",
            "stage": "기반시설 공사 및 삼성바이오로직스 제2바이오캠퍼스(5~8공장)·롯데바이오로직스 착공",
            "timeline": "2025년 5공장 가동 / 2027~2032년 단계별 대규모 증설",
            "developer": "인천경제자유구역청(IFEZ) · 삼성바이오·롯데바이오·셀트리온",
            "key_industries": "글로벌 바이오의약품 CDMO · 신약 R&D · 바이오 소부장",
            "investment_point": "GTX-B 송도(인천대입구역) 및 수인분당선 연계, 고소득 바이오 일자리 대거 창출",
        },
    },
    {
        "name": "[도시첨단 예정] 고양 일산테크노밸리 도시첨단산업단지",
        "min_lat": 37.6580, "max_lat": 37.6730, "min_lng": 126.7260, "max_lng": 126.7450,
        "meta": {
            "category": "도시첨단산업단지 · 바이오메디컬 복합단지",
            "location": "경기도 고양시 일산서구 대화동·법곳동 일원 (킨텍스 인접)",
            "area_sqm": 871840,
            "area_text": "약 87.2만㎡ (약 26.4만 평)",
            "stage": "부지조성 본공사 진행 중 · 토지공급 착수",
            "timeline": "2026년 말 준공 목표",
            "developer": "경기도 · 고양시 · 경기주택도시공사(GH) · 고양도시관리공사",
            "key_industries": "바이오·메디컬 · 미디어·콘텐츠 · 첨단제조·드론/UAM",
            "investment_point": "GTX-A 킨텍스역 도보·인접권, 고양 방송영상밸리·CJ라이브시티 연계 시너지",
        },
    },
    {
        "name": "[도시첨단 예정] 인천 계양테크노밸리 도시첨단산업단지",
        "min_lat": 37.5530, "max_lat": 37.5710, "min_lng": 126.7490, "max_lng": 126.7690,
        "meta": {
            "category": "도시첨단산업단지 (3기 신도시 자족용지)",
            "location": "인천광역시 계양구 동양동·박촌동·귤현동 일원",
            "area_sqm": 757000,
            "area_text": "약 75.7만㎡ (약 22.9만 평)",
            "stage": "1단계 도시첨단산단 지정·승인 완료 · 2단계 추가 지정 추진",
            "timeline": "2026년 1단계 준공 / 2029년 전체 완공 목표",
            "developer": "한국토지주택공사(LH) · 인천도시공사(iH)",
            "key_industries": "ICT·디지털콘텐츠·AI·친환경 첨단산업 (서울 마곡지구 연계)",
            "investment_point": "김포공항·마곡지구 직결 S-BRT 및 대장홍대선 계양 연장 추진 수혜",
        },
    },
    {
        "name": "[도시첨단 예정] 성남 제3판교(금토) 테크노밸리 도시첨단산업단지",
        "min_lat": 37.4125, "max_lat": 37.4255, "min_lng": 127.0790, "max_lng": 127.0970,
        "meta": {
            "category": "도시첨단산업단지 (판교 테크노밸리 확장)",
            "location": "경기도 성남시 수정구 금토동 일원 (성남금토 공공주택지구 내)",
            "area_sqm": 583000,
            "area_text": "전체 58.3만㎡ 중 자족·테크노밸리 연면적 약 50만㎡ (약 15만 평)",
            "stage": "부지조성 및 앵커기업·대학 유치, 건립 사업 추진 중",
            "timeline": "2025년 착공 / 2029~2030년 준공 목표",
            "developer": "경기도 · 성남시 · 경기주택도시공사(GH) · LH",
            "key_industries": "시스템반도체(팹리스) · AI · 자율주행 · 바이오 스타트업",
            "investment_point": "제1·2판교와 직결되는 대한민국 최고 핵심 IT/반도체 R&D 클러스터 확장축",
        },
    },
    {
        "name": "[도시첨단 예정] 남양주 왕숙 도시첨단산업단지",
        "min_lat": 37.6490, "max_lat": 37.6650, "min_lng": 127.1630, "max_lng": 127.1840,
        "meta": {
            "category": "도시첨단산업단지 (3기 신도시 핵심 자족단지)",
            "location": "경기도 남양주시 진건읍·퇴계원읍 일원 (왕숙 신도시 내)",
            "area_sqm": 1200000,
            "area_text": "약 120만㎡ (약 36.3만 평 / 수도권 최대급 도시첨단산단)",
            "stage": "산단계획 수립 및 카카오 데이터센터·우리금융 등 앵커기업 투자협약 체결",
            "timeline": "2026년 산단 지정·착공 / 2029~2031년 준공 목표",
            "developer": "한국토지주택공사(LH) · 경기주택도시공사(GH)",
            "key_industries": "AI·클라우드 데이터센터(카카오)·금융IT·바이오헬스·정밀기계",
            "investment_point": "GTX-B 왕숙역·지하철 9호선 연장(강동하남남양주선) 환승 초역세권",
        },
    },
    {
        "name": "[도시첨단 예정] 부천 대장 제1·2 도시첨단산업단지",
        "min_lat": 37.5355, "max_lat": 37.5495, "min_lng": 126.7760, "max_lng": 126.7970,
        "meta": {
            "category": "도시첨단산업단지 (3기 신도시 핵심 앵커단지)",
            "location": "경기도 부천시 오정구 대장동·오정동 일원",
            "area_sqm": 560000,
            "area_text": "약 56만㎡ (약 17만 평)",
            "stage": "도시첨단산단 지정 완료 · SK그린테크노캠퍼스·대한항공 UAM R&D 입주 확정",
            "timeline": "2025년 착공 / 2027~2029년 입주·준공 목표",
            "developer": "한국토지주택공사(LH) · 부천도시공사",
            "key_industries": "SK이노베이션·SK에너지 친환경 R&D(1조원), 대한항공 UAM·항공안전 R&D",
            "investment_point": "대장~홍대선(2031년 개통 목표) 시발역 및 마곡지구 초인접 직주근접지",
        },
    },
    {
        "name": "[일반산단 예정] 파주 메디컬클러스터·운정테크노밸리 산업단지",
        "min_lat": 37.7090, "max_lat": 37.7240, "min_lng": 126.7160, "max_lng": 126.7370,
        "meta": {
            "category": "도시개발·첨단산업 복합클러스터",
            "location": "경기도 파주시 서패동·연다산동 일원",
            "area_sqm": 920000,
            "area_text": "메디컬(45만㎡) + 운정테크노밸리(47만㎡) 약 92만㎡ (약 28만 평)",
            "stage": "메디컬클러스터 실시계획 인가·착공 추진 / 운정테크노밸리 사업화 추진",
            "timeline": "2025~2028년 단계별 준공 목표",
            "developer": "파주도시관광공사 · 민간합동 SPC",
            "key_industries": "국립암센터 혁신의료연구센터·종합병원·바이오의료·디스플레이/IT",
            "investment_point": "GTX-A 운정중앙역 개통 최대 수혜, 서북부 핵심 의료·첨단 자족 거점",
        },
    },
    {
        "name": "[도시첨단 예정] 양주 테크노밸리 도시첨단산업단지 (마전동)",
        "min_lat": 37.7750, "max_lat": 37.7870, "min_lng": 127.0420, "max_lng": 127.0580,
        "meta": {
            "category": "도시첨단산업단지 (경기북부 거점)",
            "location": "경기도 양주시 마전동 일원 (양주역세권 인접)",
            "area_sqm": 218000,
            "area_text": "약 21.8만㎡ (약 6.6만 평)",
            "stage": "부지조성 공사 진행 중 · 산업시설용지 분양 진행",
            "timeline": "2026년 준공 목표",
            "developer": "경기도 · 양주시 · 경기주택도시공사(GH)",
            "key_industries": "첨단제조·ICT·섬유/패션 스마트제조·전기전자 R&D",
            "investment_point": "1호선 양주역·GTX-C 덕정역·지하철 7호선 옥정연장 수혜 경기북부 첨단거점",
        },
    },
    {
        "name": "[일반산단 조성/예정] 김포 학운5·6·7 일반산업단지 (김포골드밸리 확장)",
        "min_lat": 37.6060, "max_lat": 37.6280, "min_lng": 126.6120, "max_lng": 126.6450,
        "meta": {
            "category": "일반산업단지 (김포골드밸리 확장지구)",
            "location": "경기도 김포시 양촌읍 학운리 일원",
            "area_sqm": 2100000,
            "area_text": "학운5·6·7 합계 약 210만㎡ (약 63.5만 평)",
            "stage": "학운5·6 조성·분양 진행 / 학운7 산단계획 추진",
            "timeline": "2025~2028년 순차 준공 목표",
            "developer": "민간/공공 합동 SPC",
            "key_industries": "금속·기계·전자부품·물류·친환경 제조업",
            "investment_point": "수도권 제2순환고속도로 검단양촌IC 직결, 인천 검단신도시 인접 산업벨트",
        },
    },
    {
        "name": "[일반산단 예정] 포천 에코그린·비즈니스 첨단산업단지 (군내면·신북면)",
        "min_lat": 37.8680, "max_lat": 37.8840, "min_lng": 127.1850, "max_lng": 127.2100,
        "meta": {
            "category": "일반산업단지 (경기북부 드론·친환경)",
            "location": "경기도 포천시 군내면·신북면 일원",
            "area_sqm": 520000,
            "area_text": "약 52만㎡ (약 15.7만 평)",
            "stage": "산단 조성 및 기회발전특구·드론특구 연계 추진",
            "timeline": "2026~2029년 준공 목표",
            "developer": "포천시 · 포천도시공사",
            "key_industries": "드론·방산·친환경 제조·스마트물류",
            "investment_point": "지하철 7호선 옥정~포천 연장선 및 세종~포천고속도로 직결 수혜",
        },
    },

    # ─── 3. 충청·강원·호남·영남 신규 국가첨단산업단지 후보지 (국토교통부 15대 국가산단) ───
    {
        "name": "[국가산단 예정] 천안 미래모빌리티 국가산업단지 (성환 종축장 부지)",
        "min_lat": 36.9160, "max_lat": 36.9440, "min_lng": 127.1060, "max_lng": 127.1440,
        "meta": {
            "category": "신규 국가산업단지 (국토부 15대 국가첨단산단)",
            "location": "충청남도 천안시 서북구 성환읍 신방리 일원 (국립축산과학원 부지)",
            "area_sqm": 4170000,
            "area_text": "약 417만㎡ (약 126만 평)",
            "stage": "예비타당성조사 추진 및 종축장 이전(전남 함평) 연계 진행",
            "timeline": "2027년 착공 / 2030년 준공 목표",
            "developer": "한국토지주택공사(LH)",
            "key_industries": "미래모빌리티(전기·자율주행차)·반도체 후공정·디스플레이 첨단소재",
            "investment_point": "1호선 성환역 인접 및 평택~천안 반도체·모빌리티 광역축 핵심, 국유지로 보상 신속",
        },
    },
    {
        "name": "[국가산단 예정] 홍성 내포신도시 미래신산업 국가산업단지",
        "min_lat": 36.6660, "max_lat": 36.6870, "min_lng": 126.6860, "max_lng": 126.7140,
        "meta": {
            "category": "신규 국가산업단지 (국토부 15대 국가첨단산단)",
            "location": "충청남도 홍성군 홍북읍 일원 (내포신도시 인접)",
            "area_sqm": 1712000,
            "area_text": "약 171만㎡ (약 52만 평)",
            "stage": "예비타당성조사 및 국가산단 계획 수립 추진 중",
            "timeline": "2026~2027년 착공 / 2030년 준공 목표",
            "developer": "한국토지주택공사(LH) · 충남개발공사",
            "key_industries": "미래자동차·수소산업·이차전지·AI 첨단신산업",
            "investment_point": "서해선 복선전철 내포역(신설 예정)·충남도청 소재지 내포신도시 직주근접",
        },
    },
    {
        "name": "[국가산단 예정] 강릉 천연물 바이오 국가산업단지",
        "min_lat": 37.7060, "max_lat": 37.7270, "min_lng": 128.8660, "max_lng": 128.8940,
        "meta": {
            "category": "신규 국가산업단지 (국토부 15대 국가첨단산단)",
            "location": "강원특별자치도 강릉시 구정면 금광리 일원",
            "area_sqm": 926000,
            "area_text": "약 92.6만㎡ (약 28만 평)",
            "stage": "예비타당성조사 추진 및 천연물바이오 기회발전특구 연계",
            "timeline": "2026년 계획승인 / 2027년 착공 / 2030년 준공 목표",
            "developer": "한국토지주택공사(LH)",
            "key_industries": "천연물 의약품·건강기능식품·그린바이오·화장품 소재",
            "investment_point": "동해북부선·강호축 철도 및 KTX 강릉선 연계 강원 영동권 최초 국가산단",
        },
    },
    {
        "name": "[국가산단 예정] 광주 미래차 국가산업단지 (빛그린산단 연계)",
        "min_lat": 35.1660, "max_lat": 35.1910, "min_lng": 126.6610, "max_lng": 126.6940,
        "meta": {
            "category": "신규 국가산업단지 (국토부 15대 국가첨단산단)",
            "location": "광주광역시 광산구 오운동 일원 (빛그린국가산단 인접)",
            "area_sqm": 3384000,
            "area_text": "약 338만㎡ (약 102만 평)",
            "stage": "개발제한구역(GB) 해제 및 예비타당성조사 통과 추진",
            "timeline": "2026~2027년 착공 / 2030년 준공 목표",
            "developer": "한국토지주택공사(LH) · 광주도시공사",
            "key_industries": "자율주행·전기차·수소차·AI 모빌리티·배터리 부품",
            "investment_point": "기존 빛그린산단·진곡산단과 합쳐 220만 평 규모 국내 최대 미래차 삼각벨트 구축",
        },
    },
    {
        "name": "[국가산단 예정] 대전 나노·반도체 국가산업단지 (유성구 교촌동)",
        "min_lat": 36.3100, "max_lat": 36.3360, "min_lng": 127.3020, "max_lng": 127.3340,
        "meta": {
            "category": "신규 국가산업단지 (국토부 15대 국가첨단산단)",
            "location": "대전광역시 유성구 교촌동 일원",
            "area_sqm": 3900000,
            "area_text": "약 390만㎡ (약 118만 평)",
            "stage": "예비타당성조사 추진 및 대덕특구 연계 첨단클러스터 조성",
            "timeline": "2027년 착공 / 2030년 준공 목표",
            "developer": "한국토지주택공사(LH) · 대전도시공사",
            "key_industries": "나노·시스템반도체·우주항공·국방·양자기술",
            "investment_point": "대덕연구개발특구·도안신도시·호남고속도로지선 서대전IC 인접",
        },
    },
    {
        "name": "[국가산단 예정] 청주 오송 철도클러스터 국가산업단지",
        "min_lat": 36.6120, "max_lat": 36.6320, "min_lng": 127.3160, "max_lng": 127.3440,
        "meta": {
            "category": "신규 국가산업단지 (국토부 15대 국가첨단산단)",
            "location": "충청북도 청주시 흥덕구 오송읍 일원 (KTX 오송역 인접)",
            "area_sqm": 993000,
            "area_text": "약 99.3만㎡ (약 30만 평)",
            "stage": "예비타당성조사 및 철도종합시험선로 연계 계획 수립",
            "timeline": "2026년 계획승인 / 2029년 준공 목표",
            "developer": "국가철도공단 · 충북개발공사",
            "key_industries": "고속철도 차량·신호통신·부품 R&D·철도 물류 거점",
            "investment_point": "KTX·SRT 분기역인 오송역 초인접 및 오송 바이오폴리스 시너지",
        },
    },
    {
        "name": "[국가산단 예정] 완주 수소특화 국가산업단지 (봉동읍)",
        "min_lat": 35.9500, "max_lat": 35.9720, "min_lng": 127.1450, "max_lng": 127.1750,
        "meta": {
            "category": "신규 국가산업단지 (국내 최초 수소특화 국가산단)",
            "location": "전북특별자치도 완주군 봉동읍 일원",
            "area_sqm": 1650000,
            "area_text": "약 165만㎡ (약 50만 평)",
            "stage": "예비타당성조사 추진 및 수소상용차 클러스터 확장",
            "timeline": "2027년 착공 / 2030년 준공 목표",
            "developer": "한국토지주택공사(LH) · 전북개발공사",
            "key_industries": "수소상용차(현대차 전주공장 연계)·수소저장용기·연료전지",
            "investment_point": "국내 수소상용차 생산 1위 거점 확장, 완주테크노밸리 직결",
        },
    },
    {
        "name": "[국가산단 예정] 익산 국가식품클러스터 2단계 국가산업단지",
        "min_lat": 35.9750, "max_lat": 35.9950, "min_lng": 127.0550, "max_lng": 127.0850,
        "meta": {
            "category": "신규 국가산업단지 (푸드테크 특화)",
            "location": "전북특별자치도 익산시 왕궁면 일원",
            "area_sqm": 2070000,
            "area_text": "약 207만㎡ (약 63만 평)",
            "stage": "예비타당성조사 및 1단계(232만㎡) 확장 사업 추진",
            "timeline": "2027년 착공 / 2030년 준공 목표",
            "developer": "한국토지주택공사(LH)",
            "key_industries": "푸드테크·대체식품·기능성식품·스마트농식품",
            "investment_point": "호남고속도로 익산IC 바로 인접, 국내 유일 국가식품클러스터 확장",
        },
    },
    {
        "name": "[국가산단 예정] 고흥 우주발사체 국가산업단지 (나로우주센터 연계)",
        "min_lat": 34.4880, "max_lat": 34.5120, "min_lng": 127.4350, "max_lng": 127.4680,
        "meta": {
            "category": "신규 국가산업단지 (예타 면제 확정 · 우주항공 특화)",
            "location": "전라남도 고흥군 봉래면 예내리 일원",
            "area_sqm": 1730000,
            "area_text": "약 173만㎡ (약 52만 평)",
            "stage": "예비타당성조사 면제 확정 (2024.06) · 산단계획 수립 가속화",
            "timeline": "2026년 계획승인·착공 / 2030년 준공 목표",
            "developer": "한국토지주택공사(LH) · 전남개발공사",
            "key_industries": "민간 우주발사체 제조·엔진 연소시험·위성 조립·우주부품",
            "investment_point": "예타 면제로 국내 신규 국가산단 중 사업 추진 속도 최상위권",
        },
    },
    {
        "name": "[국가산단 예정] 창원 방위·원자력 융합 국가산업단지 (의창구 북면)",
        "min_lat": 35.3120, "max_lat": 35.3380, "min_lng": 128.5900, "max_lng": 128.6250,
        "meta": {
            "category": "신규 국가산업단지 (K-방산·원자력 특화)",
            "location": "경상남도 창원시 의창구 북면·동읍 일원",
            "area_sqm": 3390000,
            "area_text": "약 339만㎡ (약 103만 평)",
            "stage": "개발제한구역 해제 및 예비타당성조사 추진",
            "timeline": "2027년 착공 / 2030년 준공 목표",
            "developer": "한국토지주택공사(LH) · 경남개발공사",
            "key_industries": "K-방산(한화에어로·현대로템 연계)·원자력(두산에너빌리티)·첨단기계",
            "investment_point": "창원국가산단 2.0 확장 프로젝트, 글로벌 방산·원전 수출 호황 직접 수혜",
        },
    },
    {
        "name": "[국가산단 예정] 대구 미래스마트기술 국가산업단지 (달성군 화원·옥포)",
        "min_lat": 35.7850, "max_lat": 35.8120, "min_lng": 128.4450, "max_lng": 128.4800,
        "meta": {
            "category": "신규 국가산업단지 (미래모빌리티·로봇 특화)",
            "location": "대구광역시 달성군 화원읍·옥포읍 일원",
            "area_sqm": 3290000,
            "area_text": "약 329만㎡ (약 100만 평)",
            "stage": "예비타당성조사 통과 추진 및 제2국가산단 조성 본격화",
            "timeline": "2027년 착공 / 2030년 준공 목표",
            "developer": "한국토지주택공사(LH) · 대구도시개발공사",
            "key_industries": "미래차·지능형 로봇·빅데이터·AI 첨단제조",
            "investment_point": "대구산업선 철도(신설 예정) 및 화원옥포IC 직결, 대구 제2국가산단",
        },
    },
    {
        "name": "[국가산단 예정] 경주 SMR(소형모듈원전) 국가산업단지 (문무대왕면)",
        "min_lat": 35.7350, "max_lat": 35.7580, "min_lng": 129.3950, "max_lng": 129.4250,
        "meta": {
            "category": "신규 국가산업단지 (차세대 SMR 원전 특화)",
            "location": "경상북도 경주시 문무대왕면 일원",
            "area_sqm": 1135000,
            "area_text": "약 113.5만㎡ (약 34.3만 평)",
            "stage": "예비타당성조사 추진 및 문무대왕과학연구소 연계 조성",
            "timeline": "2027년 착공 / 2030년 준공 목표",
            "developer": "한국토지주택공사(LH)",
            "key_industries": "소형모듈원전(SMR) 제조·원자력 소부장·수출형 원전 연구",
            "investment_point": "문무대왕과학연구소(한국원자력연구원) 바로 인접 차세대 에너지 거점",
        },
    },
    {
        "name": "[국가산단 예정] 안동 바이오생명 국가산업단지 (풍산읍)",
        "min_lat": 36.5780, "max_lat": 36.6000, "min_lng": 128.5780, "max_lng": 128.6080,
        "meta": {
            "category": "신규 국가산업단지 (백신·바이오 특화)",
            "location": "경상북도 안동시 풍산읍 노리 일원",
            "area_sqm": 1320000,
            "area_text": "약 132만㎡ (약 40만 평)",
            "stage": "예비타당성조사 및 바이오 국가첨단전략산업 특화단지(안동·포항) 지정 완료",
            "timeline": "2027년 착공 / 2030년 준공 목표",
            "developer": "한국토지주택공사(LH)",
            "key_industries": "백신(SK바이오사이언스 연계)·바이오의약품·헴프(대마) 바이오",
            "investment_point": "경북도청 신도시 및 중앙선 KTX-이음 안동역 연계 바이오벨트",
        },
    },
    {
        "name": "[국가산단 예정] 울진 원자력수소 국가산업단지 (죽변면)",
        "min_lat": 37.0480, "max_lat": 37.0700, "min_lng": 129.3920, "max_lng": 129.4220,
        "meta": {
            "category": "신규 국가산업단지 (예타 면제 확정 · 청정수소 특화)",
            "location": "경상북도 울진군 죽변면 후정리 일원 (한울원전 인접)",
            "area_sqm": 1520000,
            "area_text": "약 152만㎡ (약 46만 평)",
            "stage": "예비타당성조사 면제 확정 (2024.06) · 산단계획 승인 절차 진행",
            "timeline": "2026년 계획승인·착공 / 2030년 준공 목표",
            "developer": "한국토지주택공사(LH) · 경북개발공사",
            "key_industries": "무탄소 원자력 청정수소 생산·수전해 설비·수소 암모니아 저장",
            "investment_point": "예타 면제 통과로 신속 추진, 동해선 철도 개통 및 한울원전 전력 직접 연계",
        },
    },
]


def approx_polygon_area_sqm(geojson_str: str) -> float:
    """GeoJSON(WGS84) 폴리곤의 대략적 실측 면적(㎡)을 빠르게 계산합니다."""
    if not geojson_str:
        return 0.0
    try:
        obj = json.loads(geojson_str) if isinstance(geojson_str, str) else geojson_str
        geom_dict = obj.get("geometry") if isinstance(obj, dict) and obj.get("type") == "Feature" else obj
        geom = shape(geom_dict)
        if geom.is_empty:
            return 0.0
        minx, miny, maxx, maxy = geom.bounds
        mid_lat = (miny + maxy) / 2.0
        m_per_deg_lat = 111132.0
        m_per_deg_lng = 111320.0 * math.cos(math.radians(mid_lat))
        # 면적(deg^2) * m_per_deg_lat * m_per_deg_lng
        return round(abs(geom.area) * m_per_deg_lat * m_per_deg_lng, 1)
    except Exception:
        return 0.0


def format_area_text(area_sqm: float) -> str:
    if not area_sqm or area_sqm <= 0:
        return ""
    pyeong = area_sqm / 3.305785
    if area_sqm >= 10000:
        man_sqm = area_sqm / 10000.0
        man_py = pyeong / 10000.0
        return f"약 {man_sqm:,.1f}만㎡ (약 {man_py:,.1f}만 평)"
    return f"약 {round(area_sqm):,}㎡ (약 {round(pyeong):,}평)"


def ensure_details_column(cur, table_name: str):
    cols = [r[1] for r in cur.execute(f"PRAGMA table_info({table_name})").fetchall()]
    if "details_json" not in cols:
        cur.execute(f"ALTER TABLE {table_name} ADD COLUMN details_json TEXT")


def load_taekji_meta_map():
    """public/data/taekji.geojson에서 지구명별 면적(㎡) 및 단계 정보를 로드합니다."""
    meta_map = {}
    if not os.path.exists(TAEKJI_GEOJSON_PATH):
        return meta_map
    try:
        with open(TAEKJI_GEOJSON_PATH, "r", encoding="utf-8") as f:
            tj = json.load(f)
        step_desc = {
            "SA": "지구지정 (초기 단계)",
            "DA": "개발계획 승인 (중기 단계)",
            "RA": "실시계획·지구계획 승인 (보상/조성 중기)",
            "PC": "부지조성·공사 진행 (후기 단계)",
            "CP": "사업 준공·완료",
        }
        for feat in tj.get("features") or []:
            props = feat.get("properties") or {}
            zname = str(props.get("zoneName") or "").strip()
            if not zname:
                continue
            raw_ar = str(props.get("ar") or "").replace(",", "").strip()
            try:
                ar_sqm = float(raw_ar) if raw_ar else 0.0
            except Exception:
                ar_sqm = 0.0
            sc = str(props.get("stepCode") or "").upper()
            meta_map[zname] = {
                "zone_code": props.get("zoneCode") or "",
                "area_sqm": ar_sqm,
                "area_text": format_area_text(ar_sqm),
                "step_code": sc,
                "stage": step_desc.get(sc, "지구계획 추진 중"),
            }
    except Exception as e:
        print(f"[경고] taekji.geojson 메타 로드 실패: {e}")
    return meta_map


def main():
    if not os.path.exists(DB_PATH):
        print(f"DB not found: {DB_PATH}")
        return

    ref_parks = []
    if os.path.exists(REF_JSON):
        try:
            with open(REF_JSON, "r", encoding="utf-8") as f:
                ref_parks = json.load(f).get("industrial_parks") or []
        except Exception:
            pass

    taekji_map = load_taekji_meta_map()

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    ensure_details_column(cur, "industrial_polygons")
    ensure_details_column(cur, "zoning_polygons")

    # 1. 전국산업단지.zip 원본 속성(A6 유형, A7 지정일, A8/A9 단지명) 로드 (파일이 존재할 경우)
    shp_attrs = []
    if gpd is not None and os.path.exists(ZIP_PATH):
        try:
            with tempfile.TemporaryDirectory() as tmp:
                with zipfile.ZipFile(ZIP_PATH, "r") as z:
                    z.extractall(tmp)
                shp_files = [os.path.join(tmp, f) for f in os.listdir(tmp) if f.endswith(".shp")]
                if shp_files:
                    gdf = gpd.read_file(shp_files[0], encoding="cp949")
                    for _, row in gdf.iterrows():
                        if row.geometry is None or row.geometry.is_empty:
                            continue
                        a6 = str(row.get("A6") or "일반산업단지").strip()
                        a7 = str(row.get("A7") or "").strip()
                        a8 = str(row.get("A8") or "").strip()
                        a9 = str(row.get("A9") or "").strip()
                        if a7 in ("None", "nan"):
                            a7 = ""
                        if a8 in ("None", "nan"):
                            a8 = ""
                        if a9 in ("None", "nan"):
                            a9 = ""
                        if len(a7) == 8 and a7.isdigit():
                            a7 = f"{a7[:4]}-{a7[4:6]}-{a7[6:8]}"
                        shp_attrs.append({
                            "name": a9 or a8,
                            "category": a6,
                            "designated_date": a7,
                        })
        except Exception as e:
            print(f"[경고] 전국산업단지.zip 읽기 생략: {e}")

    # 2. 기존 industrial_polygons 행들에 details_json 보강 및 예정산단 메타 매핑
    override_by_id = {
        c["match_existing_id"]: c
        for c in PLANNED_INDUSTRIAL_CLUSTERS
        if c.get("match_existing_id")
    }
    cluster_by_name = {c["name"]: c for c in PLANNED_INDUSTRIAL_CLUSTERS}

    rows = cur.execute(
        "SELECT id, name, polygon_geojson, min_lat, max_lat, min_lng, max_lng, details_json FROM industrial_polygons ORDER BY id ASC"
    ).fetchall()
    print(f"Loaded {len(rows)} rows from industrial_polygons (shp_attrs={len(shp_attrs)})")

    updated_meta_cnt = 0
    for idx, (pid, old_name, poly_geo, min_lat, max_lat, min_lng, max_lng, old_details) in enumerate(rows):
        nm = str(old_name or "").strip()
        new_name = nm
        meta_obj = {}

        if pid in override_by_id:
            cfg = override_by_id[pid]
            new_name = cfg["name"]
            meta_obj = dict(cfg.get("meta") or {})
        elif nm in cluster_by_name:
            meta_obj = dict(cluster_by_name[nm].get("meta") or {})
        else:
            # 기존 SHP 또는 공공주택·배후신도시 폴리곤 메타 자동 보강
            area_sqm = approx_polygon_area_sqm(poly_geo)
            area_txt = format_area_text(area_sqm)

            if "공공주택" in nm or "배후신도시" in nm or "도시개발구역" in nm:
                clean_nm = nm.split("]")[-1].strip()
                matched_tj = None
                for tk, tv in taekji_map.items():
                    if tk and (tk in clean_nm or clean_nm in tk):
                        matched_tj = tv
                        break
                meta_obj = {
                    "category": "공공주택지구 · 산업단지 배후신도시",
                    "area_sqm": (matched_tj or {}).get("area_sqm") or area_sqm,
                    "area_text": (matched_tj or {}).get("area_text") or area_txt,
                    "stage": (matched_tj or {}).get("stage") or ("지구지정 (초기 단계)" if "초기" in nm else "지구계획승인 · 보상/조성 중"),
                    "developer": "한국토지주택공사(LH) · 지자체 도시공사",
                    "key_industries": "인근 첨단산업단지 직주근접 배후주거·자족시설·상업복합용지",
                    "investment_point": "공공택지 토지보상금 대토수요 및 주변 기반시설(도로·철도) 확충 수혜",
                }
            else:
                shp_info = shp_attrs[idx] if idx < len(shp_attrs) else {}
                cat = shp_info.get("category") or ("국가산업단지" if "국가" in nm else ("도시첨단산업단지" if "도시첨단" in nm else ("농공단지" if "농공" in nm else "일반산업단지")))
                desig_dt = shp_info.get("designated_date") or ""
                meta_obj = {
                    "category": cat,
                    "area_sqm": area_sqm,
                    "area_text": area_txt,
                    "designated_date": desig_dt,
                    "stage": "조성완료 / 운영중" if not ("예정" in nm or "조성" in nm) else "조성·개발 추진 중",
                }

        meta_json = json.dumps(meta_obj, ensure_ascii=False)
        if new_name != nm or meta_json != (old_details or ""):
            cur.execute(
                "UPDATE industrial_polygons SET name = ?, details_json = ? WHERE id = ?",
                (new_name, meta_json, pid),
            )
            updated_meta_cnt += 1

    print(f"Updated details_json/name for {updated_meta_cnt} existing rows in industrial_polygons.")

    # 3. 신규 산업단지 예정지역(기존 DB에 없는 예정지) 삽입 또는 메타 업데이트
    added_planned = 0
    for pc in PLANNED_INDUSTRIAL_CLUSTERS:
        if pc.get("match_existing_id"):
            c_lat = (pc["min_lat"] + pc["max_lat"]) / 2.0
            c_lng = (pc["min_lng"] + pc["max_lng"]) / 2.0
            exists_pt = cur.execute("SELECT 1 FROM industrial_complexes WHERE name = ?", (pc["name"],)).fetchone()
            if not exists_pt:
                cur.execute("INSERT INTO industrial_complexes (name, lat, lng) VALUES (?, ?, ?)", (pc["name"], c_lat, c_lng))
            continue

        meta_json = json.dumps(pc.get("meta") or {}, ensure_ascii=False)
        exists = cur.execute("SELECT id FROM industrial_polygons WHERE name = ?", (pc["name"],)).fetchone()
        if exists:
            cur.execute(
                "UPDATE industrial_polygons SET details_json = ?, min_lat = ?, max_lat = ?, min_lng = ?, max_lng = ? WHERE id = ?",
                (meta_json, pc["min_lat"], pc["max_lat"], pc["min_lng"], pc["max_lng"], exists[0]),
            )
            continue

        geom = box(pc["min_lng"], pc["min_lat"], pc["max_lng"], pc["max_lat"])
        buf_geom = box(pc["min_lng"] - 0.009, pc["min_lat"] - 0.009, pc["max_lng"] + 0.009, pc["max_lat"] + 0.009)
        geom_json = shapely.to_geojson(geom)
        buf_json = shapely.to_geojson(buf_geom)

        cur.execute(
            """
            INSERT INTO industrial_polygons (name, polygon_geojson, buffer_geojson, min_lat, max_lat, min_lng, max_lng, details_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (pc["name"], geom_json, buf_json, pc["min_lat"], pc["max_lat"], pc["min_lng"], pc["max_lng"], meta_json),
        )
        c_lat = (pc["min_lat"] + pc["max_lat"]) / 2.0
        c_lng = (pc["min_lng"] + pc["max_lng"]) / 2.0
        cur.execute("INSERT INTO industrial_complexes (name, lat, lng) VALUES (?, ?, ?)", (pc["name"], c_lat, c_lng))
        added_planned += 1

    print(f"Added {added_planned} new planned industrial polygons (total planned cluster configs: {len(PLANNED_INDUSTRIAL_CLUSTERS)}).")

    # 4. zoning_polygons 내 '공공주택지구_예정' / '산업단지_예정' 행들에도 details_json 보강
    z_rows = cur.execute(
        "SELECT id, name, propel_cd, geojson FROM zoning_polygons WHERE propel_cd IN ('공공주택지구_예정', '산업단지_예정')"
    ).fetchall()
    z_updated = 0
    for zid, znm, zpcd, zgeo in z_rows:
        znm_s = str(znm or "").strip()
        if zpcd == "산업단지_예정" and "SK하이닉스" in znm_s:
            z_meta = dict(PLANNED_INDUSTRIAL_CLUSTERS[1]["meta"])
        else:
            area_sqm = approx_polygon_area_sqm(zgeo)
            matched_tj = None
            for tk, tv in taekji_map.items():
                if tk and tk in znm_s:
                    matched_tj = tv
                    break
            final_area_sqm = (matched_tj or {}).get("area_sqm") or area_sqm
            z_meta = {
                "category": "공공주택지구 · 배후신도시 예정지역",
                "area_sqm": final_area_sqm,
                "area_text": (matched_tj or {}).get("area_text") or format_area_text(final_area_sqm),
                "stage": (matched_tj or {}).get("stage") or ("지구지정 (초기 단계)" if "초기" in znm_s else "지구계획승인 · 보상/조성 추진"),
                "developer": "한국토지주택공사(LH) · 지방도시공사",
                "key_industries": "첨단산업 배후 자족용지 · 공공주택 · 광역교통 신설 연계",
                "investment_point": "지구지정·보상 절차에 따른 인근 토지 대토 수요 및 생활인프라 확충 수혜",
            }
        cur.execute("UPDATE zoning_polygons SET details_json = ? WHERE id = ?", (json.dumps(z_meta, ensure_ascii=False), zid))
        z_updated += 1

    print(f"Updated details_json for {z_updated} planned zoning_polygons rows.")

    # 저배율 planned_only 고속 조회용 복합 인덱스 생성
    cur.execute("CREATE INDEX IF NOT EXISTS idx_zoning_propel_bounds ON zoning_polygons(propel_cd, max_lat, min_lat, max_lng, min_lng)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_ind_poly_bounds ON industrial_polygons(max_lat, min_lat, max_lng, min_lng)")

    conn.commit()
    conn.close()
    print("All planned industrial & public housing polygon metadata updated successfully!")


if __name__ == "__main__":
    main()
