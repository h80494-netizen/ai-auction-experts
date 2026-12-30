# -*- coding: utf-8 -*-
"""
5대/6대 개발계획(철도·역사, 광역도로·IC, 공공택지지구, 일반택지·도시개발, 산업단지, 재개발·재건축)
HWP / HWPX / PDF 고시문·과업지시서·환경영향평가서 정밀 분석 및 확정 도면 요약 PDF 컴파일러
- 제안된 DevPlanPDFConfirmer 멀티모달 도면 스코어링 아키텍처 내장
- LibreOffice 없이도 HWP(OLE2+zlib) / HWPX(ZIP+XML) 본문·표·도면 이미지 고속 추출 지원
- 정확한 지정지역(시군구·읍면동리·지번), 예정역사, 도로 나들목(IC/JCT), 핵심 제원 자동 구조화
- V-World / 지역 좌표 기반 정밀 지오코딩 + 지도 레이어 즉시 반영 후보(suggested_map_items) 생성
"""

import io
import os
import re
import json
import uuid
import zlib
import struct
import zipfile
import logging
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIRMED_PDF_DIR = os.path.join(BACKEND_DIR, "data", "confirmed_plans")
os.makedirs(CONFIRMED_PDF_DIR, exist_ok=True)


@dataclass
class ConfirmedPage:
    page_num: int
    domain: str
    score: int
    matched_keywords: List[str]
    image_coverage: float
    vector_count: int
    is_landscape: bool
    caption: str


# 지도 레이어 연동 6대 핵심 개발 도메인 정의
DOMAIN_PROFILES: Dict[str, Dict[str, Any]] = {
    "RAIL": {
        "label": "지하철·철도노선",
        "map_layer_key": "subways",
        "map_layer_label": "지하철·철도 예정역사",
        "detect_kw": [
            "철도", "도시철도", "광역철도", "광역급행철도", "트램", "정거장", "차량기지",
            "GTX", "복선전철", "지하철", "경전철", "연장선", "신분당선", "위례", "대장홍대",
        ],
        "map_primary": ["노선도", "대안별 노선", "정거장 위치", "정거장 배치", "차량기지 위치", "선형계획", "종단면도", "노선계획"],
        "map_secondary": ["1안", "2안", "3안", "환기구", "시점", "종점", "본선", "역사", "환승"],
    },
    "ROAD": {
        "label": "광역도로·IC",
        "map_layer_key": "highway_ic",
        "map_layer_label": "광역도로·나들목(IC)",
        "detect_kw": [
            "고속도로", "고속국도", "국도", "국지도", "지방도", "광역도로", "간선도로",
            "나들목", "분기점", "IC", "JCT", "우회도로", "지하도로", "교량", "터널", "도로건설", "도로확장",
        ],
        "map_primary": ["노선도", "도로노선", "출입시설", "나들목 위치", "IC 위치", "평면도", "종단면도", "선형계획"],
        "map_secondary": ["1안", "2안", "램프", "교차로", "터널", "시점", "종점", "진입도로", "분기점"],
    },
    "PUBLIC_HOUSING": {
        "label": "공공택지지구",
        "map_layer_key": "public_housing",
        "map_layer_label": "공공택지지구(택지지구 레이어)",
        "detect_kw": [
            "공공주택지구", "공공택지", "신도시", "3기신도시", "보금자리", "공공지원민간임대주택 공급촉진지구",
            "공공주택사업", "한국토지주택공사", "경기주택도시공사", "서울주택도시공사", "인천도시공사",
            "주택도시보증공사", "한국부동산원", "청약홈", "공공분양", "분양주택", "임대주택", "공공임대",
            "국민임대", "행복주택", "영구임대", "장기전세", "미리내집", "매입임대", "전세임대", "든든전세",
            "통합공공임대", "신혼희망타운", "지분적립형", "뉴:홈", "입주자모집", "본청약", "사전청약",
            "고양창릉", "하남교산", "남양주왕숙", "부천대장", "인천계양", "광명시흥",
        ],
        "map_primary": ["지구지정", "지구계", "구역계", "위치도", "토지이용계획도", "개발계획도", "편입토지"],
        "map_secondary": ["지구경계", "공동주택용지", "상업용지", "자족시설", "공원녹지", "수용인구", "공공주택"],
    },
    "URBAN_DEV": {
        "label": "일반택지·도시개발",
        "map_layer_key": "urban_dev",
        "map_layer_label": "일반택지·도시개발(택지지구 레이어)",
        "detect_kw": [
            "도시개발구역", "도시개발사업", "택지개발", "지구단위계획", "지구지정", "지구계획",
            "복합개발", "역세권개발", "환지방식", "수용방식", "주택건설사업",
        ],
        "map_primary": ["지구지정", "지구계", "구역계", "위치도", "토지이용계획도", "개발계획도", "편입토지"],
        "map_secondary": ["지구경계", "공동주택용지", "상업용지", "기반시설", "공원녹지", "수용인구", "면적"],
    },
    "INDUSTRIAL": {
        "label": "산업단지 지정",
        "map_layer_key": "industrial",
        "map_layer_label": "산업단지 지정",
        "detect_kw": [
            "산업단지", "산업공단", "일반산업단지", "국가산업단지", "도시첨단산업단지", "농공단지",
            "물류단지", "테크노밸리", "첨단산단", "산업입지", "클러스터", "지식산업", "산업시설용지",
        ],
        "map_primary": ["토지이용계획도", "산업단지 위치도", "지구계", "구역계", "업종배치계획도", "진입도로 위치도"],
        "map_secondary": ["산업시설용지", "지원시설용지", "유치업종", "폐수처리", "지구경계", "면적"],
    },
    "REDEV": {
        "label": "재개발·재건축 지정",
        "map_layer_key": "redevelopment",
        "map_layer_label": "재개발·재건축 지구지정",
        "detect_kw": [
            "재개발", "재건축", "정비구역", "정비계획", "도시환경정비", "주택재개발", "주택재건축",
            "가로주택정비", "모아타운", "신속통합기획", "공공재개발", "공공재건축", "재정비촉진", "뉴타운",
            "소규모주택정비", "노후계획도시",
        ],
        "map_primary": ["정비구역 결정도", "정비구역 위치도", "구역계", "토지이용계획도", "건축배치계획도", "획지계획도"],
        "map_secondary": ["정비기반시설", "용적률", "건폐율", "층수", "세대수", "구역경계", "편입지번"],
    },
}

# 부동산·지도 레이어와 무관한 환경평가 노이즈 판별용 키워드 (하천정비·태양광·풍력·축사 등)
NON_REAL_ESTATE_NOISE_KW = [
    "태양광", "풍력발전", "해상풍력", "연료전지", "전력설비", "송전선로", "변전소",
    "하천환경정비", "하천정비", "소하천정비", "재해복구", "수해복구", "제방", "보설치", "어항",
    "채석", "토석채취", "광업", "양식장", "축사", "돈사", "계사", "퇴비", "가축분뇨",
    "폐기물처리", "소각시설", "매립장", "묘지", "납골당", "봉안당", "골프장", "스키장",
]

EXCLUDE_PATTERNS = [
    r"목\s*차", r"표\s*목\s*차", r"그\s*림\s*목\s*차", r"제출문", r"참여기술자", r"평가대행자"
]

STAGE_RULES = [
    ("고시·확정 단계 (최고 신뢰도)", ["지구지정 고시", "구역지정 고시", "기본계획 고시", "실시계획 승인", "지형도면 고시", "결정(변경) 고시", "결정 고시", "실시계획 인가"]),
    ("설계·본평가 단계 (구체화)", ["실시설계", "기본설계", "환경영향평가서", "지구계획 승인", "산업단지계획 승인", "사업시행계획"]),
    ("기본계획·전략평가 단계 (윤곽 확정)", ["전략환경영향평가", "타당성조사 및 기본계획", "지구지정(안)", "정비계획(안)", "초안", "공람", "열람공고"]),
    ("사전타당성·구상 단계 (초기 포착)", ["사전타당성", "예비타당성", "투자의향서", "기초조사", "타당성 검토", "과업지시서"]),
]


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def is_noise_non_realestate(title: str, description: str = "") -> bool:
    """태양광·풍력·하천환경정비 등 지도 레이어·부동산 개발과 무관한 공고인지 판별합니다."""
    blob = f"{title or ''} {description or ''}".replace(" ", "")
    # 핵심 부동산 개발 키워드가 강하게 있으면 노이즈에서 제외
    strong_re = [
        "철도", "지하철", "GTX", "트램", "고속도로", "고속국도", "나들목", "IC", "JCT",
        "공공주택지구", "도시개발", "택지개발", "산업단지", "물류단지", "테크노밸리",
        "재개발", "재건축", "주택정비", "모아타운", "신속통합기획", "재정비촉진",
    ]
    if any(k in blob for k in strong_re):
        return False
    return any(nk in blob for nk in NON_REAL_ESTATE_NOISE_KW)


def classify_6_domain(title: str, text: str = "", agency: str = "") -> str:
    """제목·본문·기관명을 분석해 지도 레이어 연동 6대 개발 도메인(또는 OTHER)으로 정밀 분류합니다."""
    t_compact = _norm_ws(f"{title or ''} {agency or ''}").replace(" ", "")
    full_compact = _norm_ws(f"{title or ''} {agency or ''} {(text or '')[:4000]}").replace(" ", "")

    if is_noise_non_realestate(title, text[:400]):
        return "OTHER"

    # 1순위: 하천정비사업이 '정비사업' 문자열로 재개발에 오분류되는 것 원천 차단
    is_river_or_water = any(w in t_compact for w in ["하천환경정비", "하천정비", "소하천", "수해복구", "배수개선", "하수도", "상수도"])

    scores: Dict[str, int] = {k: 0 for k in DOMAIN_PROFILES.keys()}
    for dom, prof in DOMAIN_PROFILES.items():
        for kw in prof["detect_kw"]:
            kw_c = kw.replace(" ", "")
            if kw_c in t_compact:
                scores[dom] += 12
            if kw_c in full_compact:
                scores[dom] += min(full_compact.count(kw_c) * 2, 10)

    if is_river_or_water:
        scores["REDEV"] = 0

    # 공공택지 vs 일반택지 정밀 가중치
    if any(k in full_compact for k in [
        "공공주택지구", "공공택지", "3기신도시", "보금자리", "공공지원민간임대", "공공주택사업",
        "공공분양", "임대주택", "공공임대", "국민임대", "행복주택", "장기전세", "미리내집",
        "신혼희망타운", "지분적립형", "입주자모집", "본청약", "고양창릉", "하남교산", "남양주왕숙", "부천대장", "인천계양",
    ]):
        scores["PUBLIC_HOUSING"] += 20
    elif any(k in t_compact for k in ["도시개발", "택지개발", "지구단위계획", "역세권개발"]):
        scores["URBAN_DEV"] += 15

    # 철도/역사 우선 가중치
    if any(k in t_compact for k in ["철도", "지하철", "GTX", "도시철도", "광역철도", "트램", "복선전철", "경전철"]):
        scores["RAIL"] += 20

    # 산업단지 우선 가중치
    if any(k in t_compact for k in ["산업단지", "농공단지", "물류단지", "테크노밸리", "국가산단", "일반산단"]):
        scores["INDUSTRIAL"] += 20

    # 재개발·재건축 우선 가중치 (하천정비 제외)
    if not is_river_or_water and any(k in t_compact for k in ["재개발", "재건축", "주택정비", "가로주택", "모아타운", "신속통합", "정비구역", "재정비촉진"]):
        scores["REDEV"] += 20

    # 도로·IC 우선 가중치
    if any(k in t_compact for k in ["고속도로", "고속국도", "광역도로", "국지도", "우회도로", "나들목", "분기점", "IC", "JCT", "도로건설", "도로확장"]):
        scores["ROAD"] += 18

    best_dom = max(scores, key=lambda k: scores[k])
    if scores[best_dom] <= 0:
        return "OTHER"
    return best_dom


def extract_structured_entities(text: str, title: str = "", domain: str = "URBAN_DEV") -> Dict[str, Any]:
    """
    고시문·첨부 HWP/PDF 텍스트에서 정확한 지정지역(시군구·읍면동리·지번),
    예정역사, 도로 나들목(IC/JCT), 노선구간, 핵심 제원을 구조화 추출합니다.
    """
    full = f"{title or ''}\n{text or ''}"
    norm = _norm_ws(full)

    # 1. 정확한 지정지역(행정구역 + 읍·면·동·리 + 번지/일원) 추출
    loc_patterns = [
        # 예: 경기도 화성시 송산면 고정리 123-4번지 일원 / 서울특별시 은평구 불광동 329 일원
        r"(?:서울특별시|서울시|서울|부산광역시|부산시|부산|대구광역시|대구시|대구|인천광역시|인천시|인천|광주광역시|광주시|광주|대전광역시|대전시|대전|울산광역시|울산시|울산|세종특별자치시|세종시|경기도|경기|강원특별자치도|강원도|강원|충청북도|충북|충청남도|충남|전북특별자치도|전라북도|전북|전라남도|전남|경상북도|경북|경상남도|경남|제주특별자치도|제주도|제주)\s+"
        r"[가-힣]{1,6}(?:시|군|구)(?:\s+[가-힣]{1,6}(?:구|읍|면|동|가))?(?:\s+[가-힣]{1,6}(?:읍|면|동|리|가))?(?:\s+(?:산\s*)?\d+(?:-\d+)?(?:번지)?)?(?:\s*일원)?",
        # 예: 성남시 분당구 정자동 일원 / 하남시 감일동 527번지 일원
        r"[가-힣]{2,5}(?:시|군)\s+[가-힣]{1,5}(?:구|읍|면|동)(?:\s+[가-힣]{1,5}(?:동|리|가))?(?:\s+(?:산\s*)?\d+(?:-\d+)?(?:번지)?)?(?:\s*일원)?",
        # 예: 은평구 갈현동 12 일원 / 마포구 아현동 일대
        r"[가-힣]{2,4}구\s+[가-힣]{1,5}(?:동|가)\d*(?:\s+(?:산\s*)?\d+(?:-\d+)?(?:번지)?)?(?:\s*(?:일원|일대))?",
    ]
    raw_locs: List[str] = []
    for pat in loc_patterns:
        for m in re.finditer(pat, full):
            loc = _norm_ws(m.group(0)).strip(" ,.;:()[]")
            if len(loc) >= 5 and not any(bad in loc for bad in ["시행령", "시행규칙", "도시계획", "기본계획", "환경영향"]):
                raw_locs.append(loc)

    # 구체적인 주소(동·리·번지 포함) 우선 정렬 후 중복 제거
    def _loc_rank(s: str) -> Tuple[int, int]:
        has_jibun = 1 if re.search(r"\d+(?:-\d+)?(?:번지|일원)", s) else 0
        has_dong = 1 if re.search(r"[가-힣](?:동|리|읍|면)\b", s) else 0
        return (has_jibun * 2 + has_dong, len(s))

    dedup_locs: List[str] = []
    for loc in sorted(set(raw_locs), key=_loc_rank, reverse=True):
        if not any(loc in existing for existing in dedup_locs):
            dedup_locs.append(loc)
        if len(dedup_locs) >= 10:
            break

    # 2. 예정역사·정거장 추출
    station_stop = {
        "역", "지역", "구역", "권역", "전역", "내역", "영역", "광역", "역할", "역사", "연역",
        "정거장역", "신설역", "예정역", "환승역", "해당역", "인근역", "주변역", "기존역", "기점역", "종점역",
    }
    stations: List[str] = []
    st_patterns = [
        r"(?:\(가칭\)\s*|가칭\s+)?([가-힣A-Za-z0-9]{2,10}역)(?:\s*\((?:가칭|신설|예정|환승)\))?",
        r"(?:정거장|예정역|신설역)\s*[:：]?\s*([가-힣A-Za-z0-9·\-\s]{2,14}?)(?:역|정거장|,|\)|$)",
    ]
    if domain == "RAIL" or any(k in norm for k in ["철도", "지하철", "GTX", "노선", "정거장", "트램", "전철"]):
        for pat in st_patterns:
            for m in re.finditer(pat, full):
                cand = _norm_ws(m.group(1)).strip(" ()[]·,-")
                if not cand.endswith("역"):
                    cand_check = cand + "역"
                else:
                    cand_check = cand
                if len(cand_check) < 3 or len(cand_check) > 12:
                    continue
                if cand_check in station_stop or any(cand_check.endswith(sw) for sw in ["지역", "구역", "권역", "전역", "내역", "영역", "광역", "역할", "유역", "해역", "수역", "공역"]):
                    continue
                if re.search(r"(?:사업|계획|평가|지정|개발|공사|용역|기준|구역)", cand_check):
                    continue
                if cand_check not in stations:
                    stations.append(cand_check)
                if len(stations) >= 15:
                    break

    # 3. 도로 나들목(IC)·분기점(JCT)·교차로 추출
    ics: List[str] = []
    ic_stop = {"IC", "JCT", "나들목", "분기점", "기존IC", "신설IC", "예정IC", "인근IC"}
    ic_patterns = [
        r"(?:\(가칭\)\s*|가칭\s+)?([가-힣A-Za-z0-9]{2,10}\s*(?:IC|JCT|나들목|분기점))",
        r"([가-힣]{2,8}(?:교차로|터널|대교))",
    ]
    if domain in ("ROAD", "INDUSTRIAL", "PUBLIC_HOUSING", "URBAN_DEV") or any(k in norm for k in ["도로", "IC", "JCT", "나들목", "분기점"]):
        for pat in ic_patterns:
            for m in re.finditer(pat, full):
                cand = re.sub(r"\s+", "", m.group(1)).strip(" ()[]·,-")
                if cand in ic_stop or len(cand) < 4 or len(cand) > 14:
                    continue
                if re.search(r"(?:사업|계획|설치|개량|접속|확장|신설|위치|구간)", cand):
                    continue
                if cand not in ics:
                    ics.append(cand)
                if len(ics) >= 15:
                    break

    # 4. 노선 구간 (시점~종점)
    routes: List[str] = []
    for m in re.finditer(r"([가-힣]{2,8}(?:역|IC|시|구|군|동|면|읍)?\s*[~∼\-→]\s*[가-힣]{2,8}(?:역|IC|시|구|군|동|면|읍)?(?:\s*[~∼\-→]\s*[가-힣]{2,8})*)", full):
        rt = _norm_ws(m.group(1))
        if len(rt) >= 5 and rt not in routes:
            routes.append(rt)
        if len(routes) >= 6:
            break

    # 5. 핵심 제원(연장, 면적, 세대수, 정거장수, IC수, 용적률, 사업비, 목표연도)
    specs: Dict[str, str] = {}
    m_len = re.search(r"(?:연장|총연장|노선연장)\s*[:：]?\s*(?:약\s*)?([0-9,.]+\s*(?:km|㎞|m))", norm, re.IGNORECASE)
    if m_len:
        specs["연장"] = m_len.group(1).strip()

    m_area = re.search(r"(?:사업면적|부지면적|지구면적|구역면적|계획면적|면적)\s*[:：]?\s*(?:약\s*)?([0-9,.]+\s*(?:㎡|㎢|ha|만㎡|천㎡))", norm)
    if m_area:
        specs["면적"] = m_area.group(1).strip()

    m_st_cnt = re.search(r"(?:정거장|역사)\s*[:：]?\s*([0-9]+\s*개소)", norm)
    if m_st_cnt:
        specs["정거장"] = m_st_cnt.group(1).strip()

    m_ic_cnt = re.search(r"(?:나들목|IC|분기점|JCT|출입시설)\s*[:：]?\s*([0-9]+\s*개소)", norm, re.IGNORECASE)
    if m_ic_cnt:
        specs["IC/JCT"] = m_ic_cnt.group(1).strip()

    m_house = re.search(r"(?:세대수|계획세대|공급규모|주택공급|수용세대)\s*[:：]?\s*(?:약\s*)?([0-9,]+\s*(?:세대|호|가구))", norm)
    if m_house:
        specs["규모"] = m_house.group(1).strip()

    m_far = re.search(r"(?:용적률)\s*[:：]?\s*([0-9,.]+\s*%)", norm)
    if m_far:
        specs["용적률"] = m_far.group(1).strip()

    m_cost = re.search(r"(?:총사업비|사업비|추정가격|예산)\s*[:：]?\s*(?:약\s*)?([0-9,.]+\s*(?:조\s*[0-9,.]*\s*억\s*원|억\s*원|조\s*원))", norm)
    if m_cost:
        specs["사업비"] = m_cost.group(1).strip()

    m_yr = re.search(r"(?:준공|개통|완공|목표|사업기간)[^\n]{0,20}?(20[2-4][0-9]\s*년)", norm)
    if m_yr:
        specs["목표시기"] = m_yr.group(1).replace(" ", "")

    spec_summary = " / ".join([f"{k} {v}" for k, v in specs.items()]) if specs else "본문·도면 제원표 참조"

    return {
        "locations": dedup_locs,
        "stations": stations,
        "ics": ics,
        "routes": routes,
        "specs": specs,
        "spec_summary": spec_summary,
    }


def _load_env_key(key_name: str) -> str:
    val = os.getenv(key_name, "").strip()
    if val:
        return val
    for env_path in [os.path.join(BACKEND_DIR, ".env"), os.path.join(os.path.dirname(BACKEND_DIR), ".env")]:
        if os.path.exists(env_path):
            try:
                with open(env_path, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith(f"{key_name}="):
                            return line.split("=", 1)[1].strip().strip('"').strip("'")
            except Exception:
                pass
    return ""


def geocode_korean_address(query: str, fallback_region: str = "", fallback_title: str = "") -> Dict[str, Any]:
    """
    V-World 주소/지번/장소 API를 우선 호출하여 정확한 좌표를 산출하고,
    실패 시 내부 시군구·역사 중심 좌표로 폴백하며 정밀도 등급(coord_precision)을 명시합니다.
    """
    q = _norm_ws(re.sub(r"\s*(?:일원|일대|주변|부근)$", "", str(query or ""))).strip()
    vw_key = _load_env_key("VWORLD_API_KEY")
    vw_domain = _load_env_key("VWORLD_DOMAIN") or "ai-auction-experts.cloud"
    if not vw_key:
        try:
            from vworld_land_service import VWORLD_API_KEY as _VWK, VWORLD_DOMAIN as _VWD
            vw_key = _VWK
            vw_domain = _VWD or vw_domain
        except Exception:
            pass
    vw_headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": f"https://{vw_domain}",
        "Origin": f"https://{vw_domain}",
    }

    # 1) V-World Address Geocoder (parcel -> road)
    if vw_key and q and len(q) >= 3:
        for addr_type in ("parcel", "road"):
            try:
                params = urllib.parse.urlencode({
                    "service": "address",
                    "request": "getcoord",
                    "version": "2.0",
                    "crs": "epsg:4326",
                    "address": q,
                    "refine": "true",
                    "simple": "false",
                    "format": "json",
                    "type": addr_type,
                    "key": vw_key,
                    "domain": vw_domain,
                })
                url = f"https://api.vworld.kr/req/address?{params}"
                req = urllib.request.Request(url, headers=vw_headers)
                with urllib.request.urlopen(req, timeout=5) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                st = ((data.get("response") or {}).get("status") or "").upper()
                if st == "OK":
                    pt = ((data.get("response") or {}).get("result") or {}).get("point") or {}
                    lng = float(pt.get("x") or 0)
                    lat = float(pt.get("y") or 0)
                    if 33.0 <= lat <= 39.0 and 124.0 <= lng <= 132.0:
                        refined = ((data.get("response") or {}).get("refined") or {}).get("text") or q
                        return {
                            "lat": round(lat, 6),
                            "lng": round(lng, 6),
                            "matched_address": refined,
                            "coord_precision": "exact_parcel" if addr_type == "parcel" else "exact_road",
                            "precision_label": "✅ 정확한 지번/도로명 좌표 확정 (V-World)",
                            "is_exact": True,
                        }
            except Exception:
                pass

        # 2) V-World Search API (역사명·IC명·지구명·읍면동 중심 검색)
        for search_type in ("place", "district"):
            try:
                params = urllib.parse.urlencode({
                    "service": "search",
                    "request": "search",
                    "version": "2.0",
                    "crs": "EPSG:4326",
                    "size": "3",
                    "page": "1",
                    "query": q,
                    "type": search_type,
                    "format": "json",
                    "errorformat": "json",
                    "key": vw_key,
                    "domain": vw_domain,
                })
                url = f"https://api.vworld.kr/req/search?{params}"
                req = urllib.request.Request(url, headers=vw_headers)
                with urllib.request.urlopen(req, timeout=5) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                items = (((data.get("response") or {}).get("result") or {}).get("items")) or []
                if items:
                    it = items[0]
                    pt = it.get("point") or {}
                    lng = float(pt.get("x") or 0)
                    lat = float(pt.get("y") or 0)
                    if 33.0 <= lat <= 39.0 and 124.0 <= lng <= 132.0:
                        title_hit = it.get("title") or ((it.get("address") or {}).get("parcel")) or q
                        return {
                            "lat": round(lat, 6),
                            "lng": round(lng, 6),
                            "matched_address": str(title_hit),
                            "coord_precision": "exact_place" if search_type == "place" else "exact_dong",
                            "precision_label": "✅ 장소/행정동 좌표 확인 (V-World — 미세조정 가능)",
                            "is_exact": True,
                        }
            except Exception:
                pass

    # 3) 내부 지역 중심 좌표 폴백
    try:
        from crawler.redevelopment_pipeline import resolve_region_coords
        rlat, rlng, rlabel = resolve_region_coords(fallback_region or q, fallback_title or q, q)
        return {
            "lat": round(float(rlat), 6),
            "lng": round(float(rlng), 6),
            "matched_address": rlabel or fallback_region or q,
            "coord_precision": "region_approx",
            "precision_label": "⚠️ 시군구 중심 추정 좌표 — 미니맵에서 정확한 위치 클릭 권장",
            "is_exact": False,
        }
    except Exception:
        return {
            "lat": 37.5665,
            "lng": 126.9780,
            "matched_address": q or fallback_region or "서울특별시",
            "coord_precision": "region_approx",
            "precision_label": "⚠️ 기본 좌표 — 미니맵에서 정확한 위치를 지정해 주세요",
            "is_exact": False,
        }


# ==================== HWP / HWPX 순수 파이썬 고속 파서 ====================

def extract_text_and_images_from_hwpx(file_bytes: bytes) -> Tuple[str, List[bytes]]:
    """HWPX(ZIP+XML) 파일에서 본문·표 텍스트와 삽입 도면 이미지를 추출합니다."""
    texts: List[str] = []
    images: List[bytes] = []
    with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
        section_names = sorted(
            [n for n in zf.namelist() if n.startswith("Contents/section") and n.endswith(".xml")]
        )
        for sec in section_names:
            try:
                xml_bytes = zf.read(sec)
                root = ET.fromstring(xml_bytes)
                sec_lines = []
                for elem in root.iter():
                    tag = elem.tag.split("}")[-1]
                    if tag == "t" and elem.text:
                        sec_lines.append(elem.text)
                    elif tag in ("p", "tr"):
                        sec_lines.append("\n")
                texts.append("".join(sec_lines))
            except Exception as e:
                logger.warning(f"HWPX section parse error ({sec}): {e}")

        for name in sorted(zf.namelist()):
            low = name.lower()
            if low.startswith("bindata/") and any(low.endswith(ext) for ext in (".png", ".jpg", ".jpeg", ".bmp")):
                try:
                    img_b = zf.read(name)
                    if len(img_b) >= 15_000:  # 작은 아이콘 제외, 도면·지도 후보 이미지만
                        images.append(img_b)
                except Exception:
                    pass
    return "\n".join(texts), images[:12]


def _extract_hwp_section_text(section_bytes: bytes) -> str:
    """HWP 5.0 BodyText Section 바이너리 레코드(Tag 67: HWPTAG_PARA_TEXT)에서 UTF-16LE 텍스트 추출"""
    out: List[str] = []
    pos = 0
    n = len(section_bytes)
    while pos + 4 <= n:
        header = struct.unpack_from("<I", section_bytes, pos)[0]
        pos += 4
        tag_id = header & 0x3FF
        size = (header >> 20) & 0xFFF
        if size == 0xFFF:
            if pos + 4 > n:
                break
            size = struct.unpack_from("<I", section_bytes, pos)[0]
            pos += 4
        if pos + size > n:
            break
        payload = section_bytes[pos:pos + size]
        pos += size

        if tag_id == 67:  # HWPTAG_PARA_TEXT
            chars: List[str] = []
            i = 0
            plen = len(payload)
            while i + 2 <= plen:
                code = struct.unpack_from("<H", payload, i)[0]
                i += 2
                # HWP 제어문자 스킵 규칙 (확장 제어문자 14바이트 추가 소비)
                if code in (1, 2, 3, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23):
                    i += 12
                elif code in (0, 4, 5, 6, 7, 8, 9, 19, 20):
                    if code == 9:
                        chars.append("\t")
                elif code in (10, 13):
                    chars.append("\n")
                elif code >= 32:
                    chars.append(chr(code))
            line = "".join(chars).strip()
            if line:
                out.append(line)
    return "\n".join(out)


def extract_text_and_images_from_hwp(file_bytes: bytes) -> Tuple[str, List[bytes]]:
    """HWP 5.0 (OLE2) 파일에서 PrvText + BodyText 전체 본문과 BinData 도면 이미지를 추출합니다."""
    import olefile

    texts: List[str] = []
    images: List[bytes] = []
    with olefile.OleFileIO(io.BytesIO(file_bytes)) as ole:
        # 압축 여부 확인 (FileHeader 36바이트 오프셋 bit 0)
        is_compressed = True
        if ole.exists("FileHeader"):
            hdr = ole.openstream("FileHeader").read()
            if len(hdr) >= 40:
                flags = struct.unpack_from("<I", hdr, 36)[0]
                is_compressed = bool(flags & 1)

        # BodyText/Section* 순회
        sec_streams = sorted(
            [s for s in ole.listdir() if len(s) == 2 and s[0] == "BodyText" and s[1].startswith("Section")],
            key=lambda x: int(re.sub(r"\D", "", x[1]) or 0),
        )
        for s in sec_streams:
            try:
                raw = ole.openstream(s).read()
                if is_compressed:
                    try:
                        raw = zlib.decompress(raw, -15)
                    except Exception:
                        raw = zlib.decompress(raw)
                sec_txt = _extract_hwp_section_text(raw)
                if sec_txt:
                    texts.append(sec_txt)
            except Exception as e:
                logger.warning(f"HWP section parse error ({s}): {e}")

        # 폴백: BodyText가 비어 있으면 PrvText 사용
        if not texts and ole.exists("PrvText"):
            try:
                prv = ole.openstream("PrvText").read().decode("utf-16le", errors="ignore")
                if prv.strip():
                    texts.append(prv.strip())
            except Exception:
                pass

        # BinData 이미지 추출 (도면 후보)
        for entry in ole.listdir():
            if len(entry) == 2 and entry[0] == "BinData":
                low = entry[1].lower()
                if any(low.endswith(ext) for ext in (".png", ".jpg", ".jpeg", ".bmp")):
                    try:
                        raw_img = ole.openstream(entry).read()
                        if is_compressed:
                            try:
                                raw_img = zlib.decompress(raw_img, -15)
                            except Exception:
                                pass
                        if len(raw_img) >= 15_000:
                            images.append(raw_img)
                    except Exception:
                        pass

    return "\n".join(texts), images[:12]


# ==================== DevPlanPDFConfirmer 통합 엔진 ====================

class DevPlanPDFConfirmer:
    """
    나라장터(G2B)·환경영향평가(EIASS)·지자체 고시문(PDF / HWP / HWPX)에서
    6대 지도연동 개발 분야의 지정지역·예정역사·도로 나들목(IC/JCT)·노선/지구지정 도면을 추출하고
    단일 '확정 요약 PDF(_CONFIRMED.pdf)'로 컴파일하는 엔진
    """

    def __init__(self, score_threshold: int = 55, dpi: int = 300):
        self.score_threshold = score_threshold
        self.dpi = dpi

    def _detect_stage(self, full_sample: str) -> str:
        compact = _norm_ws(full_sample).replace(" ", "")
        for stage_label, kws in STAGE_RULES:
            if any(kw.replace(" ", "") in compact for kw in kws):
                return stage_label
        return "검토·추진 단계 (세부 확인 필요)"

    def _image_coverage(self, page) -> float:
        page_area = page.rect.width * page.rect.height
        if page_area <= 0:
            return 0.0
        img_area = 0.0
        for img in page.get_images(full=True):
            for rect in page.get_image_rects(img[0]):
                clipped = rect & page.rect
                if not clipped.is_empty:
                    img_area += clipped.width * clipped.height
        return min(img_area / page_area, 1.0)

    def _extract_caption(self, text: str) -> str:
        patterns = [
            r"[<\[\(〈【]?\s*(?:그림|도면|Fig)[^>\)\]〉】]{0,20}[>\]\)〉】]?\s*[^\n]{2,50}",
            r"(?:노선도|위치도|토지이용계획도|지구지정|정비구역\s*결정도|평면도)[^\n]{0,35}",
        ]
        for pat in patterns:
            m = re.search(pat, text or "")
            if m:
                return _norm_ws(m.group(0))[:85]
        return _norm_ws(text or "")[:85]

    def score_page(self, page, page_idx: int, domain: str, prev_hint: Optional[str] = None) -> Tuple[ConfirmedPage, Optional[str]]:
        raw_text = page.get_text("text") or ""
        norm_text = _norm_ws(raw_text)
        compact = norm_text.replace(" ", "")
        img_cov = self._image_coverage(page)
        vec_count = len(page.get_drawings())
        is_landscape = page.rect.width > page.rect.height

        for ex in EXCLUDE_PATTERNS:
            if re.search(ex, raw_text[:300]):
                return (
                    ConfirmedPage(page_idx + 1, domain, 0, [], round(img_cov, 3), vec_count, is_landscape, "EXCLUDED"),
                    None,
                )

        profile = DOMAIN_PROFILES.get(domain, DOMAIN_PROFILES["URBAN_DEV"])
        score = 0
        matched: List[str] = []

        for kw in profile["map_primary"]:
            if kw.replace(" ", "") in compact:
                score += 35
                matched.append(kw)

        sec_hits = 0
        for kw in profile["map_secondary"]:
            if kw.replace(" ", "") in compact:
                sec_hits += 1
                if len(matched) < 6:
                    matched.append(kw)
        score += min(sec_hits * 8, 24)

        if img_cov >= 0.55:
            score += 35
        elif img_cov >= 0.30:
            score += 22

        if vec_count >= 1500:
            score += 30
        elif vec_count >= 500:
            score += 18

        if is_landscape:
            score += 15

        if prev_hint and (img_cov >= 0.35 or vec_count >= 400 or is_landscape):
            score += 25
            if not matched:
                matched.append("연속페이지도면")

        if len(norm_text) > 1800 and img_cov < 0.2 and vec_count < 300:
            score -= 30

        next_hint = None
        tail = raw_text[-int(len(raw_text) * 0.45):] if raw_text else ""
        if re.search(r"(?:노선도|위치도|토지이용계획도|지구계|구역계|평면도).{0,20}(?:다음|아래|그림)", tail):
            next_hint = self._extract_caption(tail)

        return (
            ConfirmedPage(
                page_num=page_idx + 1,
                domain=domain,
                score=max(score, 0),
                matched_keywords=matched,
                image_coverage=round(img_cov, 3),
                vector_count=vec_count,
                is_landscape=is_landscape,
                caption=self._extract_caption(raw_text) or (prev_hint or "도면 페이지"),
            ),
            next_hint,
        )

    def _build_cover_page(
        self,
        out_doc,
        source_name: str,
        domain: str,
        stage: str,
        entities: Dict[str, Any],
        pages: List[ConfirmedPage],
        extra_note: str = "",
    ):
        import fitz

        cover = out_doc.new_page(width=595, height=842)
        prof = DOMAIN_PROFILES.get(domain, DOMAIN_PROFILES["URBAN_DEV"])
        now_str = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M KST")

        locs_str = ", ".join(entities.get("locations", [])[:5]) or "본문 참조"
        st_str = ", ".join(entities.get("stations", [])[:8]) or "해당없음/본문 참조"
        ic_str = ", ".join(entities.get("ics", [])[:8]) or "해당없음/본문 참조"
        rt_str = ", ".join(entities.get("routes", [])[:4]) or "-"

        lines = [
            "==========================================================",
            "  [조기감지 개발계획 노선·지구지정 확정 도면 리포트]",
            "==========================================================",
            f"■ 분석 일시   : {now_str}",
            f"■ 원본 문서명 : {source_name}",
            f"■ 개발 분야   : {prof['label']} ({domain})",
            f"■ 추진 단계   : {stage}",
            f"■ 핵심 제원   : {entities.get('spec_summary', '-')}",
            "----------------------------------------------------------",
            f"■ 지정지역    : {locs_str}",
            f"■ 예정역사    : {st_str}",
            f"■ 도로 IC/JCT : {ic_str}",
            f"■ 노선 구간   : {rt_str}",
            "----------------------------------------------------------",
            f"■ 확정 도면수 : 총 {len(pages)}페이지 선별 완료",
            "",
        ]
        if extra_note:
            lines.append(extra_note)
            lines.append("")
        for idx, p in enumerate(pages[:24], start=1):
            kw_str = ", ".join(p.matched_keywords[:3]) if p.matched_keywords else "그래픽도면"
            lines.append(f"  {idx:02d}. [원본 p.{p.page_num:03d}] (점수:{p.score}) {p.caption[:36]} [{kw_str}]")

        cover.insert_textbox(
            fitz.Rect(38, 40, 557, 805),
            "\n".join(lines),
            fontsize=9.5,
            fontname="korea",
            color=(0.1, 0.12, 0.16),
        )

    def _build_suggested_map_items(
        self,
        title: str,
        domain: str,
        stage: str,
        entities: Dict[str, Any],
        source_url: str = "",
    ) -> List[Dict[str, Any]]:
        """추출된 지정지역·예정역사·IC 목록에서 지도보기 DB에 바로 반영할 후보 항목을 생성합니다."""
        prof = DOMAIN_PROFILES.get(domain, DOMAIN_PROFILES["URBAN_DEV"])
        target_layer = prof["map_layer_key"]
        primary_loc = (entities.get("locations") or [""])[0]
        target_year = (entities.get("specs") or {}).get("목표시기", "")
        suggestions: List[Dict[str, Any]] = []

        if domain == "RAIL" and entities.get("stations"):
            # 철도: 예정역사별로 개별 후보 생성 (최대 10개)
            line_name = re.sub(r"\[[^\]]+\]", "", title or "").strip()[:32] or "신규 예정노선"
            for st_name in entities["stations"][:10]:
                q_addr = f"{primary_loc.split()[0]} {st_name}" if primary_loc else st_name
                suggestions.append({
                    "target_layer": "subways",
                    "name": st_name,
                    "line_or_road": line_name,
                    "address_query": q_addr,
                    "stage": stage,
                    "target_year": target_year,
                    "radius_m": 500,
                    "notes": f"문서 추출 예정역사 | {entities.get('spec_summary', '')}",
                    "source_url": source_url,
                })
        elif domain == "ROAD" and entities.get("ics"):
            road_name = re.sub(r"\[[^\]]+\]", "", title or "").strip()[:32] or "신규 광역도로"
            for ic_name in entities["ics"][:10]:
                q_addr = f"{primary_loc.split()[0]} {ic_name}" if primary_loc else ic_name
                suggestions.append({
                    "target_layer": "highway_ic",
                    "name": ic_name,
                    "line_or_road": road_name,
                    "address_query": q_addr,
                    "stage": stage,
                    "target_year": target_year,
                    "radius_m": 1000,
                    "notes": f"문서 추출 나들목/분기점 | {entities.get('spec_summary', '')}",
                    "source_url": source_url,
                })

        # 기본 사업지(지구/구역/산단/노선 대표지) 항목 1건 추가
        clean_title = re.sub(r"\[[^\]]+\]", "", title or "").strip()[:55] or "신규 개발지구"
        default_radius = 400 if domain == "REDEV" else (700 if domain in ("PUBLIC_HOUSING", "URBAN_DEV", "INDUSTRIAL") else 500)
        suggestions.insert(0, {
            "target_layer": target_layer,
            "name": clean_title,
            "line_or_road": (entities.get("routes") or [""])[0],
            "address_query": primary_loc or clean_title,
            "stage": stage,
            "target_year": target_year,
            "radius_m": default_radius,
            "notes": f"{prof['label']} | {entities.get('spec_summary', '')}",
            "source_url": source_url,
        })

        # 상위 3개 후보에 대해 V-World 정밀 지오코딩 선행 수행
        for idx, item in enumerate(suggestions):
            if idx < 3:
                geo = geocode_korean_address(item["address_query"], fallback_region=primary_loc, fallback_title=clean_title)
                item.update(geo)
        return suggestions

    def analyze_file_bytes(
        self,
        file_bytes: bytes,
        filename: str,
        title_hint: str = "",
        source_url: str = "",
    ) -> Dict[str, Any]:
        """PDF / HWP / HWPX 바이트를 분석하고 확정 도면 PDF(_CONFIRMED.pdf) 및 구조화 개체를 반환합니다."""
        import fitz

        ext = Path(filename or "doc.pdf").suffix.lower()
        stem = re.sub(r"[^가-힣A-Za-z0-9_\-]", "_", Path(filename or "document").stem)[:48]
        file_id = uuid.uuid4().hex[:12]

        if ext == ".pdf":
            doc = fitz.open(stream=file_bytes, filetype="pdf")
            total_pages = len(doc)
            sample_texts = [title_hint, filename]
            full_text_parts = []
            for i in range(total_pages):
                ptxt = doc[i].get_text("text") or ""
                if i < 20:
                    sample_texts.append(ptxt)
                if i < 60:
                    full_text_parts.append(ptxt)
            full_text = "\n".join(full_text_parts)
            domain = classify_6_domain(title_hint or filename, " ".join(sample_texts))
            if domain == "OTHER":
                domain = "URBAN_DEV"
            stage = self._detect_stage(" ".join(sample_texts))
            entities = extract_structured_entities(full_text, title_hint or filename, domain)

            confirmed_pages: List[ConfirmedPage] = []
            prev_hint = None
            for idx in range(total_pages):
                cand, next_hint = self.score_page(doc[idx], idx, domain, prev_hint)
                prev_hint = next_hint
                if cand.score >= self.score_threshold:
                    confirmed_pages.append(cand)

            # 도면 페이지가 하나도 기준치를 못 넘은 경우 상위 3페이지(또는 1~2p) 보완 선택
            if not confirmed_pages and total_pages > 0:
                fallback_cands = []
                for idx in range(min(total_pages, 30)):
                    c, _ = self.score_page(doc[idx], idx, domain, None)
                    if c.caption != "EXCLUDED":
                        fallback_cands.append(c)
                fallback_cands.sort(key=lambda x: x.score, reverse=True)
                confirmed_pages = sorted(fallback_cands[:3], key=lambda x: x.page_num)

            out_name = f"{file_id}_[{domain}]_{stem}_CONFIRMED.pdf"
            out_path = os.path.join(CONFIRMED_PDF_DIR, out_name)
            out_doc = fitz.open()
            self._build_cover_page(out_doc, filename, domain, stage, entities, confirmed_pages)
            for item in confirmed_pages[:25]:
                p_idx = item.page_num - 1
                if 0 <= p_idx < total_pages:
                    out_doc.insert_pdf(doc, from_page=p_idx, to_page=p_idx)
            out_doc.save(out_path, garbage=3, deflate=True)
            out_doc.close()
            doc.close()

            suggestions = self._build_suggested_map_items(title_hint or filename, domain, stage, entities, source_url)
            from crawler.process_pipeline import classify_process_step
            process_info = classify_process_step(
                map_domain=domain,
                title=title_hint or filename,
                description=full_text[:2500],
                stage=stage,
            )
            return {
                "status": "success",
                "file_type": "PDF",
                "source_filename": filename,
                "total_pages": total_pages,
                "domain": domain,
                "domain_label": DOMAIN_PROFILES[domain]["label"],
                "map_layer_key": DOMAIN_PROFILES[domain]["map_layer_key"],
                "stage": stage,
                "process_info": process_info,
                "entities": entities,
                "extracted_page_count": len(confirmed_pages),
                "pages": [asdict(p) for p in confirmed_pages[:25]],
                "confirmed_pdf_id": out_name,
                "confirmed_pdf_url": f"/api/issues/confirmed_pdf/{urllib.parse.quote(out_name)}",
                "text_preview": _norm_ws(full_text)[:1200],
                "suggested_map_items": suggestions,
            }

        elif ext in (".hwp", ".hwpx"):
            if ext == ".hwpx":
                full_text, images = extract_text_and_images_from_hwpx(file_bytes)
            else:
                full_text, images = extract_text_and_images_from_hwp(file_bytes)

            domain = classify_6_domain(title_hint or filename, full_text[:6000])
            if domain == "OTHER":
                domain = "URBAN_DEV"
            stage = self._detect_stage(f"{title_hint} {filename} {full_text[:6000]}")
            entities = extract_structured_entities(full_text, title_hint or filename, domain)

            out_name = f"{file_id}_[{domain}]_{stem}_CONFIRMED.pdf"
            out_path = os.path.join(CONFIRMED_PDF_DIR, out_name)
            out_doc = fitz.open()
            pseudo_pages = [
                ConfirmedPage(i + 1, domain, 80, ["HWP내부도면"], 0.8, 0, False, f"HWP/HWPX 삽입 도면 #{i+1}")
                for i in range(len(images))
            ]
            self._build_cover_page(
                out_doc,
                filename,
                domain,
                stage,
                entities,
                pseudo_pages,
                extra_note=f"■ HWP/HWPX 본문 텍스트 추출량: {len(full_text):,}자 / 삽입 이미지 {len(images)}장",
            )
            # 본문 핵심 발췌 1페이지 추가
            excerpt_page = out_doc.new_page(width=595, height=842)
            key_lines = [
                "[원문 핵심 발췌 — 지정지역·노선·제원 관련 문단]",
                "----------------------------------------------------------",
            ]
            for para in full_text.splitlines():
                p_clean = _norm_ws(para)
                if len(p_clean) >= 8 and any(
                    k in p_clean for k in ["위치", "면적", "연장", "정거장", "역", "나들목", "IC", "지구", "구역", "지정", "기간", "세대", "사업비", "노선"]
                ):
                    key_lines.append("• " + p_clean[:110])
                if len(key_lines) >= 42:
                    break
            if len(key_lines) <= 2:
                key_lines.append(_norm_ws(full_text)[:1500])
            excerpt_page.insert_textbox(
                fitz.Rect(38, 40, 557, 805),
                "\n".join(key_lines),
                fontsize=9,
                fontname="korea",
                color=(0.12, 0.14, 0.18),
            )
            # 삽입 도면 이미지가 있으면 페이지로 추가
            for img_b in images[:10]:
                try:
                    ip = out_doc.new_page(width=842, height=595)  # A4 Landscape for maps
                    ip.insert_image(fitz.Rect(24, 24, 818, 571), stream=img_b, keep_proportion=True)
                except Exception:
                    pass
            out_doc.save(out_path, garbage=3, deflate=True)
            out_doc.close()

            suggestions = self._build_suggested_map_items(title_hint or filename, domain, stage, entities, source_url)
            from crawler.process_pipeline import classify_process_step
            process_info = classify_process_step(
                map_domain=domain,
                title=title_hint or filename,
                description=full_text[:2500],
                stage=stage,
            )
            return {
                "status": "success",
                "file_type": ext.lstrip(".").upper(),
                "source_filename": filename,
                "total_pages": 2 + len(images),
                "domain": domain,
                "domain_label": DOMAIN_PROFILES[domain]["label"],
                "map_layer_key": DOMAIN_PROFILES[domain]["map_layer_key"],
                "stage": stage,
                "process_info": process_info,
                "entities": entities,
                "extracted_page_count": len(images),
                "pages": [asdict(p) for p in pseudo_pages],
                "confirmed_pdf_id": out_name,
                "confirmed_pdf_url": f"/api/issues/confirmed_pdf/{urllib.parse.quote(out_name)}",
                "text_preview": _norm_ws(full_text)[:1400],
                "suggested_map_items": suggestions,
            }
        else:
            raise ValueError(f"지원하지 않는 파일 형식입니다: {ext} (PDF, HWP, HWPX만 지원)")

    def analyze_text_only(self, title: str, text: str, source_url: str = "") -> Dict[str, Any]:
        """첨부파일 다운로드가 불가능할 때 공고 원문 텍스트만으로 6대 도메인·개체·좌표를 구조화 분석합니다."""
        domain = classify_6_domain(title, text)
        if domain == "OTHER":
            domain = "URBAN_DEV"
        stage = self._detect_stage(f"{title} {text[:4000]}")
        entities = extract_structured_entities(text, title, domain)
        suggestions = self._build_suggested_map_items(title, domain, stage, entities, source_url)
        from crawler.process_pipeline import classify_process_step
        process_info = classify_process_step(
            map_domain=domain,
            title=title,
            description=text[:2500],
            stage=stage,
        )
        return {
            "status": "success",
            "file_type": "TEXT",
            "source_filename": title[:60],
            "total_pages": 1,
            "domain": domain,
            "domain_label": DOMAIN_PROFILES[domain]["label"],
            "map_layer_key": DOMAIN_PROFILES[domain]["map_layer_key"],
            "stage": stage,
            "process_info": process_info,
            "entities": entities,
            "extracted_page_count": 0,
            "pages": [],
            "confirmed_pdf_id": None,
            "confirmed_pdf_url": None,
            "text_preview": _norm_ws(text)[:1400],
            "suggested_map_items": suggestions,
        }


def download_attachment_bytes(url: str, referer: str = "", timeout: int = 20) -> Tuple[bytes, str]:
    """공식 공고 첨부파일 URL에서 파일 바이트와 추정 파일명을 내려받습니다."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125.0.0.0 Safari/537.36",
    }
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
        cd = resp.headers.get("Content-Disposition") or ""
        fname = ""
        m = re.search(r"filename\*=UTF-8''([^;]+)", cd, re.IGNORECASE)
        if m:
            fname = urllib.parse.unquote(m.group(1)).strip(' "\'')
        else:
            m2 = re.search(r'filename="?([^";]+)"?', cd, re.IGNORECASE)
            if m2:
                fname = m2.group(1).strip(' "\'')
        if not fname:
            fname = os.path.basename(urllib.parse.urlparse(url).path) or "attachment.pdf"
        # 시그니처 기반 확장자 보정
        if data[:4] == b"%PDF" and not fname.lower().endswith(".pdf"):
            fname = Path(fname).stem + ".pdf"
        elif data[:4] == b"\xd0\xcf\x11\xe0" and not fname.lower().endswith(".hwp"):
            fname = Path(fname).stem + ".hwp"
        elif data[:2] == b"PK" and not fname.lower().endswith(".hwpx"):
            fname = Path(fname).stem + ".hwpx"
        return data, fname
