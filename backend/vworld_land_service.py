# -*- coding: utf-8 -*-
"""
V-World 국토교통부 토지임야정보 및 토지이용계획(토지이음) 연동 서비스
- API Key: 8E5DFFF6-C1E4-48F4-83C4-0A49E53D59DE (도메인: ai-auction-experts.cloud)
- 토지특성정보(getLandCharacteristics): 지목, 토지면적, 공시지가, 용도지역, 도로접면, 지세/형상
- 토지이용계획속성(getLandUseAttr): 산업단지, 공공택지지구, 도시계획시설/도로, 개발제한구역 등 규제 및 보상 대상 분석
"""

import os
import re
import json
import logging
import requests
from typing import Dict, Any, Optional, List, Tuple

logger = logging.getLogger(__name__)

VWORLD_API_KEY = "8E5DFFF6-C1E4-48F4-83C4-0A49E53D59DE"
VWORLD_DOMAIN = "ai-auction-experts.cloud"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": f"https://{VWORLD_DOMAIN}",
    "Origin": f"https://{VWORLD_DOMAIN}"
}

# 로컬 캐시 (동일 주소/PNU 반복 호출 방지)
_LAND_CACHE: Dict[str, Dict[str, Any]] = {}


def get_pnu_from_vworld(address: str, lat: Optional[float] = None, lng: Optional[float] = None) -> Optional[str]:
    """
    V-World Geocoder API를 호출하여 주소로부터 19자리 PNU 코드를 취득합니다.
    """
    clean_addr = clean_korean_address(address)
    if not clean_addr:
        return None

    url = "https://api.vworld.kr/req/address"
    params = {
        "service": "address",
        "request": "getcoord",
        "version": "2.0",
        "crs": "EPSG:4326",
        "address": clean_addr,
        "refine": "true",
        "simple": "false",
        "format": "json",
        "type": "PARCEL",
        "key": VWORLD_API_KEY,
        "domain": VWORLD_DOMAIN
    }

    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=4)
        if resp.status_code == 200:
            data = resp.json()
            res = data.get("response", {})
            if res.get("status") == "OK":
                structure = res.get("refined", {}).get("structure", {})
                pnu = structure.get("level4LC")
                if pnu and len(pnu) == 19:
                    return pnu
    except Exception as e:
        logger.warning(f"V-World Geocoder failed for '{clean_addr}': {e}")

    # 번지 형태만 있을 때 다시 한번 시도
    m = re.search(r'([가-힣\s]+(?:시|군|구)\s+[가-힣\s]+(?:읍|면|동|리)\s*(?:산\s*)?\d+(?:-\d+)?)', clean_addr)
    if m and m.group(1) != clean_addr:
        try:
            params["address"] = m.group(1).strip()
            resp = requests.get(url, params=params, headers=HEADERS, timeout=4)
            if resp.status_code == 200:
                data = resp.json()
                res = data.get("response", {})
                if res.get("status") == "OK":
                    structure = res.get("refined", {}).get("structure", {})
                    pnu = structure.get("level4LC")
                    if pnu and len(pnu) == 19:
                        return pnu
        except Exception:
            pass

    return None


def clean_korean_address(addr: str) -> str:
    """주소에서 괄호, 호수, 층수 등을 제거하고 순수 지번 주소로 정제"""
    if not addr:
        return ""
    text = re.sub(r'\[.*?\]|\(.*?\)', ' ', addr)
    text = re.sub(r'\b\d+층.*|\b\d+호.*', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def fetch_vworld_land_characteristics(pnu: str) -> Optional[Dict[str, Any]]:
    """
    V-World 토지특성정보조회 (getLandCharacteristics)
    실측 지목, 토지면적, 공시지가, 용도지역1/2 반환
    """
    if not pnu or len(pnu) != 19:
        return None

    url = "http://api.vworld.kr/ned/data/getLandCharacteristics"
    params = {
        "key": VWORLD_API_KEY,
        "domain": VWORLD_DOMAIN,
        "pnu": pnu,
        "format": "json",
        "numOfRows": "5",
        "pageNo": "1"
    }

    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=5)
        if resp.status_code == 200:
            data = resp.json()
            container = data.get("landCharacteristicss", {}) or data.get("response", {})
            fields = container.get("field", [])
            if isinstance(fields, list) and len(fields) > 0:
                # 최신 연도순 정렬
                sorted_fields = sorted(fields, key=lambda x: str(x.get("stdrYear", "")), reverse=True)
                latest = sorted_fields[0]
                
                # 지목명, 면적, 공시지가, 용도지역명 추출
                jimok = latest.get("lndcgrCodeNm") or ""
                area_sqm = float(latest.get("lndpclAr") or 0.0)
                official_price = float(latest.get("pblntfPclnd") or 0.0)
                zoning1 = latest.get("prposArea1Nm") or ""
                zoning2 = latest.get("prposArea2Nm") or ""
                road_side = latest.get("roadSideCodeNm") or ""
                height = latest.get("tpgrphHgCodeNm") or ""
                shape = latest.get("tpgrphFrmCodeNm") or ""
                stdr_year = latest.get("stdrYear") or ""

                return {
                    "source": "vworld_characteristics",
                    "pnu": pnu,
                    "stdr_year": stdr_year,
                    "jimok": jimok,
                    "area_sqm": area_sqm,
                    "official_price_sqm": official_price,
                    "zoning": zoning1 if zoning1 and zoning1 != "-" else zoning2,
                    "zoning1": zoning1,
                    "zoning2": zoning2,
                    "road_side": road_side,
                    "height": height,
                    "shape": shape
                }
    except Exception as e:
        logger.warning(f"V-World getLandCharacteristics failed for PNU {pnu}: {e}")

    return None


def fetch_vworld_land_use_attr(pnu: str) -> Optional[Dict[str, Any]]:
    """
    V-World 토지이용계획속성조회 (getLandUseAttr - 토지이음)
    용도지역지구구역 목록 및 산업단지/공공택지/도시계획시설 분류
    """
    if not pnu or len(pnu) != 19:
        return None

    url = "http://api.vworld.kr/ned/data/getLandUseAttr"
    params = {
        "key": VWORLD_API_KEY,
        "domain": VWORLD_DOMAIN,
        "pnu": pnu,
        "format": "json",
        "numOfRows": "50",
        "pageNo": "1"
    }

    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=5)
        if resp.status_code == 200:
            data = resp.json()
            container = data.get("landUses", {})
            fields = container.get("field", [])
            if isinstance(fields, list) and len(fields) > 0:
                raw_zones = []
                zonings = []
                industrial_zones = []
                public_housing_zones = []
                urban_facilities = []
                deregulation_zones = []
                green_belts = []

                for item in fields:
                    zone_name = (item.get("prposAreaDstrcCodeNm") or "").strip()
                    cnflc = (item.get("cnflcAtNm") or "").strip() # 저촉, 포함 등
                    if not zone_name or zone_name in raw_zones:
                        continue
                    raw_zones.append(zone_name)

                    # 1. 국토계획법상 21개 표준 용도지역 필터
                    STANDARD_ZONINGS = [
                        "제1종전용주거지역", "제2종전용주거지역", "제1종일반주거지역", "제2종일반주거지역", "제3종일반주거지역", "준주거지역",
                        "중심상업지역", "일반상업지역", "근린상업지역", "유통상업지역",
                        "전용공업지역", "일반공업지역", "준공업지역",
                        "보전녹지지역", "생산녹지지역", "자연녹지지역",
                        "보전관리지역", "생산관리지역", "계획관리지역",
                        "농림지역", "자연환경보전지역"
                    ]
                    for std_z in STANDARD_ZONINGS:
                        if std_z in zone_name:
                            if std_z not in zonings:
                                zonings.append(std_z)
                            break

                    # 2. 산업단지 관련
                    if any(k in zone_name for k in ["산업단지", "국가산단", "일반산단", "도시첨단산업단지", "지식산업", "공장입지", "농공단지"]):
                        industrial_zones.append({"name": zone_name, "status": cnflc or "지정"})

                    # 3. 공공택지지구 / 공공주택지구 / 도시개발구역
                    if any(k in zone_name for k in ["공공주택지구", "택지개발", "도시개발구역", "재정비촉진", "보금자리", "주거환경개선"]):
                        public_housing_zones.append({"name": zone_name, "status": cnflc or "지정"})

                    # 4. 도시계획시설 / 도시기반시설 (도로, 철도, 공원, 완충녹지 등)
                    is_zoning_name = any(zone_name.endswith(zn) for zn in ["녹지지역", "주거지역", "상업지역", "공업지역", "관리지역", "농림지역", "보전지역"])
                    if not is_zoning_name and any(k in zone_name for k in ["도로", "철도", "공원", "완충녹지", "경관녹지", "연결녹지", "광장", "유수지", "하천", "공공공지", "학교", "주차장", "도시계획시설"]):
                        urban_facilities.append({"name": zone_name, "status": cnflc or "지정"})

                    # 5. 개발제한구역 (그린벨트)
                    if "개발제한구역" in zone_name:
                        green_belts.append(zone_name)

                    # 6. 기타 규제완화/지구단위
                    if "지구단위계획" in zone_name:
                        deregulation_zones.append(zone_name)

                primary_zoning = zonings[0] if zonings else None

                return {
                    "source": "vworld_land_use",
                    "pnu": pnu,
                    "all_zones": raw_zones,
                    "primary_zoning": primary_zoning,
                    "zonings": zonings,
                    "industrial_zones": industrial_zones,
                    "public_housing_zones": public_housing_zones,
                    "urban_facilities": urban_facilities,
                    "green_belts": green_belts,
                    "deregulation_zones": deregulation_zones,
                    "is_compensation_target": bool(industrial_zones or public_housing_zones or urban_facilities)
                }
    except Exception as e:
        logger.warning(f"V-World getLandUseAttr failed for PNU {pnu}: {e}")

    return None


_EUM_SESSION: Optional[requests.Session] = None
_EUM_LOGIN_ATTEMPTED: bool = False
_EUM_GOSI_CACHE: Dict[str, List[Dict[str, str]]] = {}


def _get_eum_session() -> requests.Session:
    """
    국토교통부 토지이음(eum.go.kr) 세션을 생성하고 계정(h80494) 로그인 연동을 1회 시도합니다.
    (비밀번호 5회 오류 잠금 방지를 위해 프로세스당 최대 1회만 로그인 시도하며,
     토지이용계획 열람 및 고시정보는 세션 쿠키 기반으로 즉시 조회합니다.)
    """
    global _EUM_SESSION, _EUM_LOGIN_ATTEMPTED
    if _EUM_SESSION is not None:
        return _EUM_SESSION

    s = requests.Session()
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://www.eum.go.kr/web/am/amMain.jsp"
    })
    if not _EUM_LOGIN_ATTEMPTED:
        _EUM_LOGIN_ATTEMPTED = True
        login_id = os.getenv("EUM_LOGIN_ID", "h80494")
        login_pw = os.getenv("EUM_LOGIN_PW", "spring11!!")
        try:
            r_init = s.get("https://www.eum.go.kr/web/mb/mbLogin.jsp", timeout=4)
            m_csrf = re.search(r'name="_csrf"\s+value="([^"]+)"', r_init.text)
            if m_csrf and login_id and login_pw:
                csrf_token = m_csrf.group(1)
                s.post(
                    "https://www.eum.go.kr/web/mb/mbLoginAjaxXml.jsp",
                    data={
                        "function": "selectLogin",
                        "loginId": login_id,
                        "pswd": login_pw,
                        "_csrf": csrf_token
                    },
                    headers={
                        "X-CSRF-TOKEN": csrf_token,
                        "X-Requested-With": "XMLHttpRequest",
                        "Referer": "https://www.eum.go.kr/web/mb/mbLogin.jsp"
                    },
                    timeout=4
                )
        except Exception as e:
            logger.debug(f"EUM session init note: {e}")

    _EUM_SESSION = s
    return s


def fetch_eum_direct_land_and_gosi(pnu: str) -> Dict[str, Any]:
    """
    토지이음(eum.go.kr) 필지별 토지이용계획 열람(luLandDet.jsp) 및
    관할 시·군·구 최신 고시·공람(gvGosiList.jsp) 원문을 실시간 조회합니다.
    - 개발행위허가제한지역, 토지거래허가구역(지정기간·용도), 지구단위계획, 도시계획시설, 정비구역 등 추출
    """
    result: Dict[str, Any] = {
        "mark1_zones": [],
        "mark2_zones": [],
        "mark3_notes": [],
        "permit_restriction_zones": [],
        "land_tx_permit_zones": [],
        "recent_gosi_list": [],
        "jimok": None,
        "area_sqm": None
    }
    if not pnu or len(pnu) != 19:
        return result

    s = _get_eum_session()

    # 1. 필지별 토지이용계획 및 추가기재(개발행위허가제한지역·토지거래허가구역 등) 파싱
    try:
        r_det = s.get(
            "https://www.eum.go.kr/web/ar/lu/luLandDet.jsp",
            params={"pnu": pnu, "mode": "search", "isNoScr": "script"},
            timeout=5
        )
        if r_det.status_code == 200 and r_det.text:
            html_text = r_det.text

            m_jm = re.search(r'id="present_class_val"\s+value="([^"]+)"', html_text)
            if m_jm:
                result["jimok"] = m_jm.group(1).strip()

            m_ar = re.search(r'<td[^>]*id="present_area"[^>]*>([^<]+)</td>', html_text)
            if m_ar:
                ar_str = re.sub(r'[^0-9.]', '', m_ar.group(1))
                if ar_str:
                    result["area_sqm"] = float(ar_str)

            def _extract_td_clean(td_id: str) -> str:
                m_td = re.search(rf'<td[^>]*id="{td_id}"[^>]*>(.*?)</td>', html_text, re.S)
                if not m_td:
                    return ""
                raw_inner = re.sub(r'<div[^>]*class="layer_pop.*?</div>\s*</div>\s*</div>\s*</div>', ' ', m_td.group(1), flags=re.S)
                raw_inner = re.sub(r'<[^>]+>', ' ', raw_inner)
                raw_inner = raw_inner.replace('&lt;', '<').replace('&gt;', '>').replace('&nbsp;', ' ')
                return re.sub(r'\s+', ' ', raw_inner).strip()

            mark1_str = _extract_td_clean("present_mark1")
            mark2_str = _extract_td_clean("present_mark2")
            mark3_str = _extract_td_clean("present_mark3")

            if mark1_str:
                result["mark1_zones"] = [z.strip() for z in mark1_str.split(",") if z.strip()]
            if mark2_str:
                result["mark2_zones"] = [z.strip() for z in mark2_str.split(",") if z.strip()]
            if mark3_str:
                result["mark3_notes"] = [z.strip() for z in re.split(r'\)\s*,|,\s*(?=토지거래|개발행위)', mark3_str) if z.strip()]

            combined_items = result["mark1_zones"] + result["mark2_zones"] + result["mark3_notes"]
            for item in combined_items:
                if any(k in item for k in ["개발행위허가제한", "개발행위제한", "행위제한"]):
                    if item not in result["permit_restriction_zones"]:
                        result["permit_restriction_zones"].append(item)
                if "토지거래계약에관한허가구역" in item or "토지거래허가" in item:
                    if item not in result["land_tx_permit_zones"]:
                        result["land_tx_permit_zones"].append(item)
    except Exception as e:
        logger.warning(f"EUM luLandDet fetch failed for PNU {pnu}: {e}")

    # 2. 관할 시·군·구(pnu[:5]) 토지이음 최신 고시·공람(gvGosiList.jsp) 조회 (캐시 적용)
    sgg_cd = pnu[:5]
    if sgg_cd in _EUM_GOSI_CACHE:
        result["recent_gosi_list"] = _EUM_GOSI_CACHE[sgg_cd]
    else:
        try:
            r_gosi = s.get(
                "https://www.eum.go.kr/web/gs/gv/gvGosiList.jsp",
                params={"selSggCd": sgg_cd},
                timeout=4
            )
            if r_gosi.status_code == 200 and r_gosi.text:
                gosi_items: List[Dict[str, str]] = []
                rows = re.findall(r'<tr[^>]*>(.*?)</tr>', r_gosi.text, re.S)
                for row_html in rows[1:8]:
                    tds = re.findall(r'<td[^>]*>(.*?)</td>', row_html, re.S)
                    if len(tds) >= 4:
                        clean_tds = [re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', c)).strip() for c in tds]
                        if clean_tds[0] and re.match(r'\d{4}[-.]\d{2}[-.]\d{2}', clean_tds[0]):
                            gosi_items.append({
                                "date": clean_tds[0],
                                "gosi_no": clean_tds[1],
                                "title": clean_tds[2],
                                "org": clean_tds[3]
                            })
                _EUM_GOSI_CACHE[sgg_cd] = gosi_items[:5]
                result["recent_gosi_list"] = _EUM_GOSI_CACHE[sgg_cd]
        except Exception as e:
            logger.warning(f"EUM gvGosiList fetch failed for SGG {sgg_cd}: {e}")

    return result


def get_comprehensive_land_info(address: str, lat: Optional[float] = None, lng: Optional[float] = None) -> Dict[str, Any]:
    """
    주소 및 좌표를 바탕으로 V-World 토지특성, 토지이용계획 및 토지이음(eum.go.kr) 원문을 종합 조회하여
    정확한 용도지역, 지목, 면적, 공시지가, 개발행위허가제한지역·토지보상 대상 여부를 반환합니다.
    """
    cache_key = f"{address}_{lat}_{lng}"
    if cache_key in _LAND_CACHE:
        return _LAND_CACHE[cache_key]

    pnu = get_pnu_from_vworld(address, lat, lng)
    char_info = None
    use_info = None
    eum_info: Dict[str, Any] = {}

    if pnu:
        char_info = fetch_vworld_land_characteristics(pnu)
        use_info = fetch_vworld_land_use_attr(pnu)
        eum_info = fetch_eum_direct_land_and_gosi(pnu)

    if use_info is None:
        use_info = {
            "source": "eum_direct",
            "pnu": pnu,
            "all_zones": [],
            "primary_zoning": None,
            "zonings": [],
            "industrial_zones": [],
            "public_housing_zones": [],
            "urban_facilities": [],
            "green_belts": [],
            "deregulation_zones": [],
            "is_compensation_target": False
        }

    # 토지이음 실시간 파싱 데이터 병합
    if eum_info:
        for z in (eum_info.get("mark1_zones", []) + eum_info.get("mark2_zones", [])):
            clean_z = re.sub(r'<[^>]+>', '', z).strip()
            if clean_z and clean_z not in use_info["all_zones"]:
                use_info["all_zones"].append(clean_z)
        use_info["permit_restriction_zones"] = eum_info.get("permit_restriction_zones", [])
        use_info["land_tx_permit_zones"] = eum_info.get("land_tx_permit_zones", [])
        use_info["mark3_notes"] = eum_info.get("mark3_notes", [])
        use_info["recent_gosi_list"] = eum_info.get("recent_gosi_list", [])
        if use_info["permit_restriction_zones"]:
            use_info["is_compensation_target"] = True

    # 지목 판별
    jimok = None
    if char_info and char_info.get("jimok"):
        jimok = char_info["jimok"]
    elif eum_info and eum_info.get("jimok"):
        jimok = eum_info["jimok"]

    # 용도지역 판별 (토지이용계획 우선 > 토지특성 > None)
    zoning = None
    if use_info and use_info.get("primary_zoning"):
        zoning = use_info["primary_zoning"]
    elif char_info and char_info.get("zoning"):
        zoning = char_info["zoning"]

    # 토지면적 (㎡)
    area_sqm = None
    if char_info and char_info.get("area_sqm"):
        area_sqm = char_info["area_sqm"]
    elif eum_info and eum_info.get("area_sqm"):
        area_sqm = eum_info["area_sqm"]

    # 공시지가 (원/㎡)
    official_price_sqm = None
    if char_info and char_info.get("official_price_sqm"):
        official_price_sqm = char_info["official_price_sqm"]

    result = {
        "status": "success" if (char_info or use_info or eum_info) else "partial",
        "pnu": pnu,
        "jimok": jimok,
        "zoning": zoning,
        "area_sqm": area_sqm,
        "official_price_sqm": official_price_sqm,
        "char_info": char_info or {},
        "use_info": use_info or {},
        "eum_info": eum_info or {}
    }

    _LAND_CACHE[cache_key] = result
    return result


# =============================================================================
# 산지관리법 준보전산지(UFM200) · 계획관리지역(UQB100) · 4m↑ 접도 · 규제회피 판정 엔진
# =============================================================================
import math
import sqlite3
import time as _time
from concurrent.futures import ThreadPoolExecutor

_QUASI_MTN_CACHE: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
_QUASI_MTN_CACHE_TTL = 600.0  # 10분 캐시


def _haversine_m(la1: float, lo1: float, la2: float, lo2: float) -> float:
    R = 6371000.0
    r1, o1, r2, o2 = map(math.radians, [la1, lo1, la2, lo2])
    a = math.sin((r2 - r1) / 2) ** 2 + math.cos(r1) * math.cos(r2) * math.sin((o2 - o1) / 2) ** 2
    return 2.0 * R * math.asin(math.sqrt(min(1.0, a)))


def _extract_poly_bbox_and_center(geom: Dict[str, Any]) -> Tuple[float, float, float, float, float, float]:
    """GeoJSON Polygon/MultiPolygon에서 (min_lat, max_lat, min_lng, max_lng, c_lat, c_lng) 반환"""
    lats: List[float] = []
    lngs: List[float] = []

    def _walk(coords):
        if not coords:
            return
        if isinstance(coords[0], (int, float)) and len(coords) >= 2:
            lngs.append(float(coords[0]))
            lats.append(float(coords[1]))
        else:
            for item in coords:
                _walk(item)

    _walk((geom or {}).get("coordinates"))
    if not lats:
        return 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
    min_la, max_la = min(lats), max(lats)
    min_lo, max_lo = min(lngs), max(lngs)
    return min_la, max_la, min_lo, max_lo, (min_la + max_la) / 2.0, (min_lo + max_lo) / 2.0


def _classify_zone_flags(code_list_str: str, name_list_str: str, all_zones: Optional[List[str]] = None) -> Dict[str, Any]:
    codes = {c.strip().upper() for c in str(code_list_str or "").split(",") if c.strip()}
    names_raw = str(name_list_str or "")
    zones_list = list(all_zones or [])
    if names_raw and not zones_list:
        zones_list = [x.strip() for x in names_raw.split(",") if x.strip()]
    blob = f"{names_raw} {' '.join(zones_list)}"

    has_quasi_mtn = ("UFM200" in codes) or ("준보전산지" in blob)
    has_public_mtn = ("UFM120" in codes) or ("공익용산지" in blob)
    has_forestry_mtn = ("UFM110" in codes) or ("임업용산지" in blob)
    has_forest_prot = ("산림보호구역" in blob) or ("백두대간" in blob)
    has_planned_mgmt = ("UQB100" in codes) or ("계획관리지역" in blob)
    has_water_source = ("UMI100" in codes) or ("상수원보호구역" in blob) or ("상수원보호" in blob)
    has_waterside = ("수변구역" in blob)
    has_greenbelt = ("UD801" in codes) or ("개발제한구역" in blob)
    has_emission_limit = ("UMN200" in codes) or ("배출시설설치제한" in blob)
    has_special_measure = ("UMM100" in codes) or ("특별대책지역" in blob)
    has_nature_cons = ("UBA300" in codes) or ("자연보전권역" in blob)
    has_factory_limit = ("공장설립제한지역" in blob)
    has_factory_approve = ("UM2100" in codes) or ("공장설립승인지역" in blob)

    critical_blocks: List[str] = []
    if has_water_source:
        critical_blocks.append("상수원보호구역")
    if has_waterside:
        critical_blocks.append("수변구역")
    if has_greenbelt:
        critical_blocks.append("개발제한구역(그린벨트)")
    if has_public_mtn:
        critical_blocks.append("공익용산지(보전산지)")
    if has_forest_prot:
        critical_blocks.append("산림보호구역")

    caution_items: List[str] = []
    if has_forestry_mtn:
        caution_items.append("임업용산지(보전산지 저촉)")
    if has_factory_limit:
        caution_items.append("공장설립제한지역")
    if has_emission_limit:
        caution_items.append("배출시설설치제한지역")
    if has_special_measure:
        caution_items.append("팔당·대청 특별대책지역")
    if has_nature_cons:
        caution_items.append("자연보전권역")
    if has_factory_approve:
        caution_items.append("공장설립승인지역")

    return {
        "has_quasi_mtn": has_quasi_mtn,
        "has_public_mtn": has_public_mtn,
        "has_forestry_mtn": has_forestry_mtn,
        "has_forest_prot": has_forest_prot,
        "has_planned_mgmt": has_planned_mgmt,
        "has_water_source": has_water_source,
        "has_waterside": has_waterside,
        "has_greenbelt": has_greenbelt,
        "has_emission_limit": has_emission_limit,
        "has_special_measure": has_special_measure,
        "has_nature_cons": has_nature_cons,
        "has_factory_limit": has_factory_limit,
        "has_factory_approve": has_factory_approve,
        "critical_blocks": critical_blocks,
        "caution_items": caution_items,
        "is_restricted": bool(critical_blocks),
    }


def find_nearest_road_4m_in_db(lat: float, lng: float, db_path: str, search_deg: float = 0.0025) -> Optional[Dict[str, Any]]:
    """로컬/AWS road_widths 및 planning_roads 테이블에서 폭 4m 이상 최단 도로 조회"""
    if not db_path or not os.path.exists(db_path) or not lat or not lng:
        return None
    best: Optional[Dict[str, Any]] = None
    try:
        conn = sqlite3.connect(db_path, timeout=15)
        cur = conn.cursor()
        tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

        if "road_widths" in tables:
            rows = cur.execute(
                """
                SELECT road_name, road_bt, width_class, min_lat, max_lat, min_lng, max_lng
                FROM road_widths
                WHERE road_bt >= 4.0
                  AND max_lat >= ? AND min_lat <= ?
                  AND max_lng >= ? AND min_lng <= ?
                LIMIT 120
                """,
                (lat - search_deg, lat + search_deg, lng - search_deg, lng + search_deg),
            ).fetchall()
            for r_nm, r_bt, w_cls, mn_la, mx_la, mn_lo, mx_lo in rows:
                c_la = max(mn_la, min(lat, mx_la))
                c_lo = max(mn_lo, min(lng, mx_lo))
                dist_m = _haversine_m(lat, lng, c_la, c_lo)
                if best is None or dist_m < best["distance_m"]:
                    best = {
                        "road_name": r_nm or "현황도로",
                        "width_m": round(float(r_bt or 4.0), 1),
                        "width_class": w_cls or f"{float(r_bt or 4.0):.0f}m+",
                        "distance_m": round(dist_m, 1),
                        "source": "road_widths",
                    }

        if (best is None or best["distance_m"] > 80.0) and "planning_roads" in tables:
            rows2 = cur.execute(
                """
                SELECT name, road_class, min_lat, max_lat, min_lng, max_lng
                FROM planning_roads
                WHERE max_lat >= ? AND min_lat <= ?
                  AND max_lng >= ? AND min_lng <= ?
                LIMIT 80
                """,
                (lat - search_deg, lat + search_deg, lng - search_deg, lng + search_deg),
            ).fetchall()
            for r_nm, r_cls, mn_la, mx_la, mn_lo, mx_lo in rows2:
                c_la = max(mn_la, min(lat, mx_la))
                c_lo = max(mn_lo, min(lng, mx_lo))
                dist_m = _haversine_m(lat, lng, c_la, c_lo)
                w_est = 25.0 if "대로" in str(r_cls or "") else (12.0 if "중로" in str(r_cls or "") else 8.0)
                if best is None or dist_m < best["distance_m"]:
                    best = {
                        "road_name": r_nm or (r_cls or "도시계획도로"),
                        "width_m": w_est,
                        "width_class": str(r_cls or "소로(4m+)"),
                        "distance_m": round(dist_m, 1),
                        "source": "planning_roads",
                    }
        conn.close()
    except Exception as e:
        logger.debug(f"find_nearest_road_4m_in_db note: {e}")
    return best


def _simplify_geojson_geom(geom: Optional[Dict[str, Any]], max_pts: int) -> Optional[Dict[str, Any]]:
    """저줌·중광역 전송 속도 향상을 위한 GeoJSON 경량 꼭짓점 단순화"""
    if not geom or not isinstance(geom, dict) or max_pts <= 0:
        return geom
    gtype = geom.get("type")
    coords = geom.get("coordinates")
    if not coords:
        return geom

    def _decimate(ring):
        n = len(ring)
        if n <= max_pts:
            return [[round(p[0], 5), round(p[1], 5)] for p in ring]
        step = max(1, n // max_pts)
        out = [[round(ring[i][0], 5), round(ring[i][1], 5)] for i in range(0, n - 1, step)]
        if out and out[0] != out[-1]:
            out.append(out[0])
        return out

    try:
        if gtype == "Polygon":
            return {"type": "Polygon", "coordinates": [_decimate(r) for r in coords[:1]]}
        if gtype == "MultiPolygon":
            return {"type": "MultiPolygon", "coordinates": [[_decimate(r) for r in poly[:1]] for poly in coords[:3]]}
    except Exception:
        pass
    return geom


def fetch_quasi_mountain_parcels_in_bbox(
    min_lat: float,
    max_lat: float,
    min_lng: float,
    max_lng: float,
    db_path: str = "",
    only_planned: bool = False,
    only_road4m: bool = False,
    exclude_restricted: bool = False,
    zoom: Optional[float] = None,
) -> Dict[str, Any]:
    """
    V-World 토지이용계획도 WFS(dt_d154)에서 현재 화면 영역의 준보전산지(UFM200) 필지 폴리곤을 실시간 조회하고,
    계획관리지역(UQB100) 중첩 · 도로폭 4m↑ 접도 · 핵심 규제(상수원·수변·개발제한·공익산지) 회피 여부를 판정합니다.

    [3단계 줌별 고속 조회 전략 — 계획관리지역과 동일하게 Zoom 8.0부터 즉시 표시]
    - Zoom 13.5+ (detail): 2×2 타일 병렬 전수 조회 (개별 필지 경계 정밀 표시)
    - Zoom 11.5~13.4 (mid): 3×3 균등 격자 + 계획관리지역 대형 중심점 보강 병렬 마이크로-윈도우 (약 0.6~1.2초)
    - Zoom 8.0~11.4 (overview): 3×4 균등 격자 + 계획관리지역 대형 중심점 보강 병렬 마이크로-윈도우 + 권역 클러스터 요약 반환
    """
    lat_span = abs(max_lat - min_lat)
    lng_span = abs(max_lng - min_lng)

    if zoom is not None:
        eff_zoom = float(zoom)
    else:
        if lat_span <= 0.065 and lng_span <= 0.09:
            eff_zoom = 14.0
        elif lat_span <= 0.22 and lng_span <= 0.30:
            eff_zoom = 12.0
        elif lat_span <= 1.6 and lng_span <= 2.2:
            eff_zoom = 9.5
        else:
            eff_zoom = 7.5

    if eff_zoom < 8.0 or lat_span > 2.6 or lng_span > 3.4:
        return {
            "status": "zoom_required",
            "mode": "zoom_required",
            "message": "준보전산지 탐색은 지도를 Zoom 8 이상으로 확대하시면 광역 분포부터 즉시 표시됩니다.",
            "data": [],
            "clusters": [],
            "stats": {"total_quasi": 0, "filtered_count": 0, "planned_match": 0, "road4m_match": 0, "golden_match": 0},
        }

    if eff_zoom >= 13.5 and lat_span <= 0.085 and lng_span <= 0.115:
        mode = "detail"
        simplify_pts = 0
    elif eff_zoom >= 11.5 and lat_span <= 0.28 and lng_span <= 0.36:
        mode = "mid"
        simplify_pts = 14
    else:
        mode = "overview"
        simplify_pts = 10

    round_prec = 3 if mode == "detail" else (2 if mode == "mid" else 1)
    ckey = f"{mode}_{round(min_lat, round_prec)}_{round(max_lat, round_prec)}_{round(min_lng, round_prec)}_{round(max_lng, round_prec)}"
    now_t = _time.time()
    cached = _QUASI_MTN_CACHE.get(ckey)
    raw_items: Optional[List[Dict[str, Any]]] = None
    if cached and (now_t - cached[0]) < _QUASI_MTN_CACHE_TTL:
        raw_items = cached[1]

    if raw_items is None:
        sub_boxes: List[Tuple[float, float, float, float]] = []
        max_feats_per_box = "350"
        req_timeout = 9

        if mode == "detail":
            mid_lat = (min_lat + max_lat) / 2.0
            mid_lng = (min_lng + max_lng) / 2.0
            if lat_span > 0.018 or lng_span > 0.022:
                sub_boxes = [
                    (min_lat, mid_lat, min_lng, mid_lng),
                    (min_lat, mid_lat, mid_lng, max_lng),
                    (mid_lat, max_lat, min_lng, mid_lng),
                    (mid_lat, max_lat, mid_lng, max_lng),
                ]
            else:
                sub_boxes = [(min_lat, max_lat, min_lng, max_lng)]
        else:
            # 중광역/광역: 작은 마이크로-윈도우 병렬 샘플링으로 V-World 응답을 0.5~1.2초로 단축하면서 화면 전역 균등 커버
            rows_n, cols_n = (3, 3) if mode == "mid" else (3, 4)
            win_half_lat = min(lat_span / (rows_n * 2.0), 0.013 if mode == "mid" else 0.010)
            win_half_lng = min(lng_span / (cols_n * 2.0), 0.016 if mode == "mid" else 0.013)
            max_feats_per_box = "220" if mode == "mid" else "180"
            req_timeout = 7

            for r_i in range(rows_n):
                for c_i in range(cols_n):
                    clat = min_lat + (r_i + 0.5) * lat_span / rows_n
                    clng = min_lng + (c_i + 0.5) * lng_span / cols_n
                    sub_boxes.append((
                        max(min_lat, clat - win_half_lat),
                        min(max_lat, clat + win_half_lat),
                        max(min_lng, clng - win_half_lng),
                        min(max_lng, clng + win_half_lng),
                    ))

            # 화면 내 DB 계획관리지역 대형 중심점을 최대 4곳 추가 보강 (준보전∩계획관리 핵심 후보지 우선 포착)
            if db_path and os.path.exists(db_path):
                try:
                    pm_conn = sqlite3.connect(db_path, timeout=10)
                    pm_cur = pm_conn.cursor()
                    has_pm_rtree = pm_cur.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='zoning_pm_rtree'"
                    ).fetchone()
                    if has_pm_rtree:
                        pm_rows = pm_cur.execute(
                            """
                            SELECT (min_lat + max_lat) / 2.0 AS clat, (min_lng + max_lng) / 2.0 AS clng
                            FROM zoning_pm_rtree
                            WHERE max_lat >= ? AND min_lat <= ?
                              AND max_lng >= ? AND min_lng <= ?
                            ORDER BY ((max_lat - min_lat) * (max_lng - min_lng)) DESC
                            LIMIT 30
                            """,
                            (min_lat, max_lat, min_lng, max_lng),
                        ).fetchall()
                        added_anchors = 0
                        min_sep = max(0.025, min(lat_span, lng_span) * 0.16)
                        for clat, clng in pm_rows:
                            if added_anchors >= 4:
                                break
                            too_close = any(
                                abs((b[0] + b[1]) / 2.0 - clat) < min_sep and abs((b[2] + b[3]) / 2.0 - clng) < min_sep
                                for b in sub_boxes
                            )
                            if not too_close:
                                sub_boxes.append((
                                    max(min_lat, clat - win_half_lat),
                                    min(max_lat, clat + win_half_lat),
                                    max(min_lng, clng - win_half_lng),
                                    min(max_lng, clng + win_half_lng),
                                ))
                                added_anchors += 1
                    pm_conn.close()
                except Exception as pm_err:
                    logger.debug(f"pm anchor lookup skipped: {pm_err}")

        def _fetch_sub(box: Tuple[float, float, float, float]) -> List[Dict[str, Any]]:
            b_mn_la, b_mx_la, b_mn_lo, b_mx_lo = box
            try:
                resp = requests.get(
                    "https://api.vworld.kr/ned/wfs/getLandUseWFS",
                    params={
                        "service": "WFS",
                        "version": "1.1.0",
                        "request": "GetFeature",
                        "typename": "dt_d154",
                        "output": "application/json",
                        "srsname": "EPSG:4326",
                        "bbox": f"{b_mn_la},{b_mn_lo},{b_mx_la},{b_mx_lo},EPSG:4326",
                        "maxFeatures": max_feats_per_box,
                        "key": VWORLD_API_KEY,
                        "domain": VWORLD_DOMAIN,
                    },
                    headers=HEADERS,
                    timeout=req_timeout,
                )
                if resp.status_code == 200 and resp.text.lstrip().startswith("{"):
                    return resp.json().get("features") or []
            except Exception as e:
                logger.warning(f"V-World dt_d154 sub-fetch warning: {e}")
            return []

        all_feats: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=min(16, max(1, len(sub_boxes)))) as ex:
            for flist in ex.map(_fetch_sub, sub_boxes):
                all_feats.extend(flist)

        # DB 4m 이상 도로 선분 bbox 캐시 로드 (광역에서는 각 마이크로-윈도우별 소량 조회로 편향·지연 방지)
        road4m_boxes: List[Tuple[str, float, float, float, float, float]] = []
        if db_path and os.path.exists(db_path):
            try:
                rconn = sqlite3.connect(db_path, timeout=15)
                rcur = rconn.cursor()
                tbls = {r[0] for r in rcur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                pad = 0.0025
                query_boxes = [(min_lat, max_lat, min_lng, max_lng)] if mode == "detail" else sub_boxes
                per_box_lim = 1500 if mode == "detail" else 140
                seen_rd = set()
                if "road_widths" in tbls:
                    for qb in query_boxes:
                        for r_nm, r_bt, mn_la, mx_la, mn_lo, mx_lo in rcur.execute(
                            """
                            SELECT road_name, road_bt, min_lat, max_lat, min_lng, max_lng
                            FROM road_widths
                            WHERE road_bt >= 4.0
                              AND max_lat >= ? AND min_lat <= ?
                              AND max_lng >= ? AND min_lng <= ?
                            LIMIT ?
                            """,
                            (qb[0] - pad, qb[1] + pad, qb[2] - pad, qb[3] + pad, per_box_lim),
                        ).fetchall():
                            rk = (round(float(mn_la), 5), round(float(mn_lo), 5), round(float(mx_la), 5))
                            if rk not in seen_rd:
                                seen_rd.add(rk)
                                road4m_boxes.append((r_nm or "현황도로", float(r_bt or 4.0), float(mn_la), float(mx_la), float(mn_lo), float(mx_lo)))
                if "planning_roads" in tbls and mode == "detail":
                    for r_nm, r_cls, mn_la, mx_la, mn_lo, mx_lo in rcur.execute(
                        """
                        SELECT name, road_class, min_lat, max_lat, min_lng, max_lng
                        FROM planning_roads
                        WHERE max_lat >= ? AND min_lat <= ?
                          AND max_lng >= ? AND min_lng <= ?
                        LIMIT 600
                        """,
                        (min_lat - pad, max_lat + pad, min_lng - pad, max_lng + pad),
                    ).fetchall():
                        w_est = 25.0 if "대로" in str(r_cls or "") else (12.0 if "중로" in str(r_cls or "") else 8.0)
                        road4m_boxes.append((r_nm or (r_cls or "도시계획도로"), w_est, float(mn_la), float(mx_la), float(mn_lo), float(mx_lo)))
                rconn.close()
            except Exception as re_err:
                logger.debug(f"road4m bulk prefetch note: {re_err}")

        seen_pnu = set()
        raw_items = []
        for feat in all_feats:
            props = feat.get("properties") or {}
            pnu = str(props.get("pnu") or "").strip()
            if not pnu or pnu in seen_pnu:
                continue
            code_list = str(props.get("prpos_area_dstrc_code_list") or "")
            name_list = str(props.get("prpos_area_dstrc_nm_list") or "")
            flags = _classify_zone_flags(code_list, name_list)
            if not flags["has_quasi_mtn"]:
                continue
            seen_pnu.add(pnu)

            geom = feat.get("geometry")
            if not geom:
                continue
            mn_la, mx_la, mn_lo, mx_lo, c_la, c_lo = _extract_poly_bbox_and_center(geom)
            if c_la <= 30 or c_lo <= 120:
                continue

            # 도로폭 4m↑ 접도 근접 판정 (필지 경계에서 약 60m 이내 4m+ 도로 또는 도로구역/접도구역 포함)
            nearest_road = None
            has_road_zone_tag = ("도로구역" in name_list) or ("접도구역" in name_list) or ("소로" in name_list) or ("중로" in name_list) or ("대로" in name_list)
            for r_nm, r_bt, r_mn_la, r_mx_la, r_mn_lo, r_mx_lo in road4m_boxes:
                d_la = 0.0 if (r_mx_la >= mn_la and r_mn_la <= mx_la) else min(abs(r_mn_la - mx_la), abs(mn_la - r_mx_la))
                d_lo = 0.0 if (r_mx_lo >= mn_lo and r_mn_lo <= mx_lo) else min(abs(r_mn_lo - mx_lo), abs(mn_lo - r_mx_lo))
                if d_la > 0.0012 or d_lo > 0.0015:
                    continue
                dist_m = math.hypot(d_la * 111000.0, d_lo * 88700.0)
                if nearest_road is None or dist_m < nearest_road["distance_m"]:
                    nearest_road = {"road_name": r_nm, "width_m": round(r_bt, 1), "distance_m": round(dist_m, 1)}

            road4m_ok = bool((nearest_road and nearest_road["distance_m"] <= 60.0) or has_road_zone_tag)
            jibun_lbl = str(props.get("lnm_lndcgr_smbol") or "").strip()
            eum_url = f"https://www.eum.go.kr/web/ar/lu/luLandDet.jsp?pnu={pnu}&mode=search&isNoScr=script"

            if flags["is_restricted"]:
                tier = "restricted"
                tier_label = "규제 저촉 주의"
            elif flags["has_planned_mgmt"] and road4m_ok:
                tier = "golden"
                tier_label = "★ 창고부지 최적(준보전∩계획관리∩4m↑)"
            elif flags["has_planned_mgmt"]:
                tier = "planned_quasi"
                tier_label = "준보전산지 ∩ 계획관리지역"
            else:
                tier = "quasi_only"
                tier_label = "준보전산지"

            out_geom = _simplify_geojson_geom(geom, simplify_pts) if simplify_pts > 0 else geom
            raw_items.append({
                "pnu": pnu,
                "jibun": jibun_lbl or pnu[-8:],
                "lat": round(c_la, 6),
                "lng": round(c_lo, 6),
                "min_lat": round(mn_la, 6),
                "max_lat": round(mx_la, 6),
                "min_lng": round(mn_lo, 6),
                "max_lng": round(mx_lo, 6),
                "tier": tier,
                "tier_label": tier_label,
                "has_planned_mgmt": flags["has_planned_mgmt"],
                "road4m_ok": road4m_ok,
                "nearest_road_4m": nearest_road,
                "is_restricted": flags["is_restricted"],
                "critical_blocks": flags["critical_blocks"],
                "caution_items": flags["caution_items"],
                "zones_summary": name_list[:220],
                "eum_url": eum_url,
                "geojson": out_geom,
            })

        if len(_QUASI_MTN_CACHE) > 100:
            oldest_k = min(_QUASI_MTN_CACHE.keys(), key=lambda k: _QUASI_MTN_CACHE[k][0])
            _QUASI_MTN_CACHE.pop(oldest_k, None)
        _QUASI_MTN_CACHE[ckey] = (now_t, raw_items)

    # 조건 필터 적용
    filtered = []
    for it in raw_items:
        if only_planned and not it["has_planned_mgmt"]:
            continue
        if only_road4m and not it["road4m_ok"]:
            continue
        if exclude_restricted and it["is_restricted"]:
            continue
        filtered.append(it)

    # 광역(overview) · 중광역(mid)에서 축소 상태에서도 한눈에 보이도록 권역 클러스터 집계
    clusters: List[Dict[str, Any]] = []
    if mode in ("overview", "mid") and filtered:
        grid_div_lat = 5.5 if mode == "overview" else 4.5
        grid_div_lng = 6.5 if mode == "overview" else 5.5
        cell_lat = max(0.012, lat_span / grid_div_lat)
        cell_lng = max(0.015, lng_span / grid_div_lng)
        buckets: Dict[Tuple[int, int], List[Dict[str, Any]]] = {}
        for it in filtered:
            bi = int((it["lat"] - min_lat) / cell_lat)
            bj = int((it["lng"] - min_lng) / cell_lng)
            buckets.setdefault((bi, bj), []).append(it)

        base_rad_m = max(450.0, min(5500.0, (lat_span * 111000.0) / (15.0 if mode == "overview" else 20.0)))
        for (_, _), grp in buckets.items():
            cnt = len(grp)
            avg_lat = sum(x["lat"] for x in grp) / cnt
            avg_lng = sum(x["lng"] for x in grp) / cnt
            pl_cnt = sum(1 for x in grp if x["has_planned_mgmt"])
            r4_cnt = sum(1 for x in grp if x["road4m_ok"])
            gd_cnt = sum(1 for x in grp if x["tier"] == "golden")
            rs_cnt = sum(1 for x in grp if x["is_restricted"])

            if gd_cnt > 0:
                c_tier = "golden"
            elif pl_cnt > 0:
                c_tier = "planned_quasi"
            elif rs_cnt == cnt:
                c_tier = "restricted"
            else:
                c_tier = "quasi_only"

            scale = min(1.55, 0.85 + math.log2(cnt + 1) * 0.14)
            clusters.append({
                "lat": round(avg_lat, 5),
                "lng": round(avg_lng, 5),
                "radius_m": round(base_rad_m * scale, 0),
                "total_count": cnt,
                "planned_count": pl_cnt,
                "road4m_count": r4_cnt,
                "golden_count": gd_cnt,
                "restricted_count": rs_cnt,
                "tier": c_tier,
                "sample_jibun": grp[0].get("jibun") or "",
            })
        clusters.sort(key=lambda c: (-c["golden_count"], -c["planned_count"], -c["total_count"]))

    stats = {
        "mode": mode,
        "total_quasi": len(raw_items),
        "filtered_count": len(filtered),
        "cluster_count": len(clusters),
        "planned_match": sum(1 for x in raw_items if x["has_planned_mgmt"]),
        "road4m_match": sum(1 for x in raw_items if x["road4m_ok"]),
        "golden_match": sum(1 for x in raw_items if x["tier"] == "golden"),
    }
    return {"status": "success", "mode": mode, "data": filtered, "clusters": clusters, "stats": stats}


def evaluate_warehouse_site_suitability(
    address: str,
    lat: Optional[float],
    lng: Optional[float],
    pnu: Optional[str] = None,
    all_zones: Optional[List[str]] = None,
    zoning: Optional[str] = None,
    jimok: Optional[str] = None,
    char_info: Optional[Dict[str, Any]] = None,
    db_path: str = "",
) -> Dict[str, Any]:
    """
    입지분석 패널용 [창고부지 적합성 & 규제 회피 판정 (산지관리법·토지이음 실측)] 구조화 진단 생성:
    - 준보전산지 vs 보전산지(공익용·임업용)
    - 계획관리지역 충족 여부
    - 도로폭 4m 이상 접도 충족 여부 (토지특성 road_side + DB road_widths 4m↑ 교차 판정)
    - 상수원보호구역 · 수변구역 · 공익용산지 · 개발제한구역(GB) 회피 판정
    - 토지이음(eum.go.kr) PNU 직링크 및 산림공간정보서비스(fgis.forest.go.kr) 교차검증 링크
    """
    zones = [str(z).strip() for z in (all_zones or []) if str(z).strip()]
    if zoning and str(zoning).strip() not in zones:
        zones.append(str(zoning).strip())

    # PNU가 없거나 상세 토지이용계획/토지특성이 비어있으면 V-World에서 1회 보완
    cinfo = dict(char_info or {})
    resolved_pnu = pnu
    if (not resolved_pnu or len(zones) <= 1 or not cinfo) and address:
        try:
            comp = get_comprehensive_land_info(address, lat, lng)
            if comp.get("pnu"):
                resolved_pnu = comp.get("pnu")
            if comp.get("char_info") and not cinfo:
                cinfo = comp["char_info"]
            for z in ((comp.get("use_info") or {}).get("all_zones") or []):
                if z and z not in zones:
                    zones.append(z)
            if comp.get("zoning") and comp["zoning"] not in zones:
                zones.append(comp["zoning"])
            if comp.get("jimok") and not jimok:
                jimok = comp["jimok"]
        except Exception:
            pass

    flags = _classify_zone_flags("", "", all_zones=zones)
    road_side = str(cinfo.get("road_side") or "").strip()
    height_str = str(cinfo.get("height") or "").strip()
    shape_str = str(cinfo.get("shape") or "").strip()

    nearest_road = find_nearest_road_4m_in_db(lat, lng, db_path) if (lat and lng and db_path) else None

    # 도로폭 4m 이상 충족 여부 판정 (토지특성 road_side + 실측 DB road_widths 종합)
    road_4m_by_char = any(k in road_side for k in ("광대", "중로", "소로", "세로(가)", "세로한면(가)", "세로각지(가)"))
    road_blind_by_char = ("맹지" in road_side) or ("세로(불)" in road_side) or ("세로한면(불)" in road_side)
    road_4m_by_db = bool(nearest_road and nearest_road["distance_m"] <= 55.0 and nearest_road["width_m"] >= 4.0)

    if road_blind_by_char and not road_4m_by_db:
        road_status = "fail"
        road_label = f"미충족 ({road_side or '맹지'} · 건축허가 4m 접도 불가)"
    elif road_4m_by_char or road_4m_by_db:
        road_status = "pass"
        parts = []
        if road_side:
            parts.append(f"공부상 {road_side}")
        if nearest_road:
            parts.append(f"실측 {nearest_road['road_name']} 폭 {nearest_road['width_m']}m ({nearest_road['distance_m']}m)")
        road_label = "충족 (" + " · ".join(parts) + ")"
    else:
        road_status = "check"
        road_label = (
            f"현장확인 필요 (인접 4m↑ 도로 {nearest_road['road_name']} 약 {nearest_road['distance_m']}m)"
            if nearest_road else "토지이음·지적도 도로폭(4m↑) 직접 확인 필요"
        )

    # 산지관리법 구분 판정
    if flags["has_public_mtn"] or flags["has_forest_prot"]:
        mtn_status = "fail"
        mtn_label = "불가·제한 (공익용산지/산림보호구역 저촉)"
    elif flags["has_quasi_mtn"] and not flags["has_forestry_mtn"]:
        mtn_status = "pass"
        mtn_label = "적합 (준보전산지 — 산지전용·창고개발 유리)"
    elif flags["has_quasi_mtn"] and flags["has_forestry_mtn"]:
        mtn_status = "check"
        mtn_label = "혼재 주의 (준보전산지 + 임업용산지 저촉 · 지번 경계 확인)"
    elif flags["has_forestry_mtn"]:
        mtn_status = "fail"
        mtn_label = "제한 (임업용 보전산지 · 창고 산지전용 까다로움)"
    else:
        mtn_status = "neutral"
        mtn_label = f"비산지 / 일반토지 (지목: {jimok or '-'})"

    # 핵심 규제 3종 회피 판정
    water_avoid_ok = not (flags["has_water_source"] or flags["has_waterside"])
    gb_avoid_ok = not flags["has_greenbelt"]
    public_mtn_avoid_ok = not (flags["has_public_mtn"] or flags["has_forest_prot"])

    # 종합 등급 산출
    if not (water_avoid_ok and gb_avoid_ok and public_mtn_avoid_ok):
        overall_grade = "BLOCKED"
        overall_badge = "⛔ 핵심 규제 저촉 (창고 신축·산지전용 제한)"
        overall_color = "#dc2626"
    elif flags["has_quasi_mtn"] and flags["has_planned_mgmt"] and road_status == "pass" and not flags["has_forestry_mtn"]:
        overall_grade = "OPTIMAL"
        overall_badge = "✅ 창고부지 최적 (준보전산지 ∩ 계획관리 ∩ 4m↑ 접도 · 규제 회피)"
        overall_color = "#059669"
    elif (flags["has_planned_mgmt"] or flags["has_quasi_mtn"]) and road_status != "fail":
        overall_grade = "CONDITIONAL"
        overall_badge = "🟡 창고부지 조건부 검토 (핵심규제 회피 · 세부 조건 확인)"
        overall_color = "#d97706"
    else:
        overall_grade = "CHECK"
        overall_badge = "ℹ️ 일반 토지 · 토지이음 최종 확인 권장"
        overall_color = "#2563eb"

    eum_url = (
        f"https://www.eum.go.kr/web/ar/lu/luLandDet.jsp?pnu={resolved_pnu}&mode=search&isNoScr=script"
        if resolved_pnu
        else "https://www.eum.go.kr/web/am/amMain.jsp"
    )
    fgis_url = "https://www.forest.go.kr/kfsweb/kfs/subIdx/Index.do?mn=NKFS_02_02_01_01"

    # 성장관리계획구역 (국토계획법 제75조의2) 판정 — 건폐율 최대 50% · 용적률 최대 125% 완화 및 산업형/주거형/일반형 구분
    gm_blob = " ".join(zones)
    has_growth_mgmt = ("성장관리계획" in gm_blob) or ("성장관리지역" in gm_blob) or ("성장관리방안" in gm_blob)
    gm_type_label = ""
    if has_growth_mgmt:
        if "산업형" in gm_blob or "공업형" in gm_blob:
            gm_type_label = "산업형 (공장·창고 허용 · 건폐율 최대 50% / 용적률 125%)"
            gm_status = "pass"
        elif "주거형" in gm_blob:
            gm_type_label = "주거형 (주택·근생 중심 · 공장/위해시설 입지 제한 · 건폐율 완화)"
            gm_status = "check"
        elif "복합형" in gm_blob or "근린형" in gm_blob:
            gm_type_label = "복합·근린형 (주거·근생·일부 창고 허용 · 건폐율 최대 50%)"
            gm_status = "pass"
        else:
            gm_type_label = "일반형 (기반시설 기준 충족 시 건폐율 최대 50% / 용적률 125%)"
            gm_status = "pass"
    else:
        gm_status = "neutral"
        gm_type_label = "미지정 (계획관리지역 기본 건폐율 40% · 용적률 100% 적용)"

    checks = [
        {
            "key": "mountain",
            "title": "산지관리법 (준보전산지 / 공익용산지 회피)",
            "status": mtn_status,
            "detail": mtn_label,
        },
        {
            "key": "planned_mgmt",
            "title": "국토계획법 (계획관리지역 충족)",
            "status": "pass" if flags["has_planned_mgmt"] else "neutral",
            "detail": (
                "충족 (계획관리지역 · 성장관리계획구역 완화 최대 건폐율 50%)"
                if (flags["has_planned_mgmt"] and has_growth_mgmt)
                else ("충족 (계획관리지역 · 건폐율 40% / 창고시설 허용)" if flags["has_planned_mgmt"] else f"미해당 (현재 용도: {zoning or '토지이음 확인'})")
            ),
        },
        {
            "key": "growth_mgmt",
            "title": "성장관리계획구역 (건폐율·공장/창고 인센티브)",
            "status": gm_status,
            "detail": gm_type_label,
        },
        {
            "key": "road_4m",
            "title": "건축법 접도요건 (도로폭 4m 이상)",
            "status": road_status,
            "detail": road_label,
        },
        {
            "key": "water",
            "title": "상수원보호구역 · 수변구역 회피",
            "status": "pass" if water_avoid_ok else "fail",
            "detail": "회피 확인 (상수원보호·수변구역 미저촉)" if water_avoid_ok else f"저촉 주의 ({', '.join([x for x in ['상수원보호구역' if flags['has_water_source'] else '', '수변구역' if flags['has_waterside'] else ''] if x])})",
        },
        {
            "key": "greenbelt",
            "title": "개발제한구역 (그린벨트) 회피",
            "status": "pass" if gb_avoid_ok else "fail",
            "detail": "회피 확인 (개발제한구역 미저촉)" if gb_avoid_ok else "저촉 (개발제한구역 — 일반 창고 신축 원칙 불가)",
        },
        {
            "key": "topography",
            "title": "지세·경사도 및 추가 환경규제 (토목비 리스크)",
            "status": "fail" if "급경사" in height_str else ("check" if flags["caution_items"] else "pass"),
            "detail": (
                f"지세: {height_str or '확인필요'} / 형상: {shape_str or '-'}"
                + (f" · 참고규제: {', '.join(flags['caution_items'][:4])}" if flags["caution_items"] else " · 특이 환경규제 미감지")
            ),
        },
    ]

    return {
        "pnu": resolved_pnu or "",
        "overall_grade": overall_grade,
        "overall_badge": overall_badge,
        "overall_color": overall_color,
        "has_quasi_mtn": flags["has_quasi_mtn"],
        "has_planned_mgmt": flags["has_planned_mgmt"],
        "has_growth_mgmt": has_growth_mgmt,
        "growth_mgmt_label": gm_type_label,
        "road4m_ok": road_status == "pass",
        "water_avoid_ok": water_avoid_ok,
        "gb_avoid_ok": gb_avoid_ok,
        "public_mtn_avoid_ok": public_mtn_avoid_ok,
        "critical_blocks": flags["critical_blocks"],
        "caution_items": flags["caution_items"],
        "nearest_road_4m": nearest_road,
        "road_side": road_side,
        "height": height_str,
        "shape": shape_str,
        "checks": checks,
        "eum_url": eum_url,
        "fgis_url": fgis_url,
        "zones_count": len(zones),
    }


# ==================== 성장관리계획구역 (국토계획법 제75조의2) 3단계 줌 실시간 조회 엔진 ====================
_GROWTH_MGMT_CACHE: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
_GROWTH_MGMT_CACHE_TTL = 300.0


def _classify_growth_mgmt_subtype(code_list: str, name_list: str) -> Tuple[bool, str, str, str]:
    """
    V-World dt_d154 필지 속성에서 성장관리계획구역 지정 여부와 세부 유형 분류:
    반환: (is_gm, gm_type_key, gm_type_label, incentive_summary)
    """
    blob = f"{name_list} {code_list}"
    is_gm = ("성장관리계획" in blob) or ("성장관리지역" in blob) or ("성장관리방안" in blob) or ("UQQ902" in code_list)
    if not is_gm:
        return False, "", "", ""

    gm_parts = [p.strip() for p in str(name_list or "").split(",") if "성장관리" in p]
    gm_txt = " ".join(gm_parts) if gm_parts else blob

    if any(k in gm_txt for k in ("산업형", "공업형", "유통형", "물류형")):
        return (
            True,
            "industrial",
            "🏭 성장관리계획구역 (산업형)",
            "공장·창고·제조업소 입지 허용 · 건폐율 최대 50% / 용적률 최대 125% 완화",
        )
    if any(k in gm_txt for k in ("주거형", "취락형")):
        return (
            True,
            "residential",
            "🏘️ 성장관리계획구역 (주거형)",
            "주택·근린생활시설 중심(공장 제한) · 기반시설 충족 시 건폐율/용적률 완화",
        )
    if any(k in gm_txt for k in ("복합형", "근린형", "상업형", "관광형")):
        return (
            True,
            "general",
            "📐 성장관리계획구역 (복합·근린형)",
            "주거·근생·일부 창고 복합 허용 · 건폐율 최대 50% / 용적률 최대 125% 완화",
        )
    return (
        True,
        "general",
        "📐 성장관리계획구역 (일반형)",
        "기반시설·건축배치 기준 충족 시 건폐율 최대 50% / 용적률 최대 125% 완화",
    )


def fetch_growth_mgmt_parcels_in_bbox(
    min_lat: float,
    max_lat: float,
    min_lng: float,
    max_lng: float,
    db_path: str = "",
    gm_type: str = "all",
    only_planned: bool = False,
    only_road4m: bool = False,
    zoom: Optional[float] = None,
) -> Dict[str, Any]:
    """
    V-World 토지이용계획도 WFS(dt_d154)에서 현재 화면 영역의 [성장관리계획구역(UQQ902 등)]을
    3단계 줌(Zoom 8.0+ 광역 / 11.5+ 중광역 / 13.5+ 정밀)으로 실시간 조회합니다.
    """
    lat_span = abs(max_lat - min_lat)
    lng_span = abs(max_lng - min_lng)

    if zoom is not None:
        eff_zoom = float(zoom)
    else:
        if lat_span <= 0.065 and lng_span <= 0.09:
            eff_zoom = 14.0
        elif lat_span <= 0.22 and lng_span <= 0.30:
            eff_zoom = 12.0
        elif lat_span <= 1.6 and lng_span <= 2.2:
            eff_zoom = 9.5
        else:
            eff_zoom = 7.5

    if eff_zoom < 8.0 or lat_span > 2.6 or lng_span > 3.4:
        return {
            "status": "zoom_required",
            "mode": "zoom_required",
            "message": "성장관리계획구역 탐색은 지도를 Zoom 8 이상으로 확대하시면 광역 분포부터 즉시 표시됩니다.",
            "data": [],
            "clusters": [],
            "stats": {"total_gm": 0, "filtered_count": 0, "industrial_cnt": 0, "residential_cnt": 0, "general_cnt": 0, "planned_match": 0, "road4m_match": 0},
        }

    if eff_zoom >= 13.5 and lat_span <= 0.085 and lng_span <= 0.115:
        mode = "detail"
        simplify_pts = 0
    elif eff_zoom >= 11.5 and lat_span <= 0.28 and lng_span <= 0.36:
        mode = "mid"
        simplify_pts = 14
    else:
        mode = "overview"
        simplify_pts = 10

    round_prec = 3 if mode == "detail" else (2 if mode == "mid" else 1)
    ckey = f"gm_{mode}_{round(min_lat, round_prec)}_{round(max_lat, round_prec)}_{round(min_lng, round_prec)}_{round(max_lng, round_prec)}"
    now_t = _time.time()
    cached = _GROWTH_MGMT_CACHE.get(ckey)
    raw_items: Optional[List[Dict[str, Any]]] = None
    if cached and (now_t - cached[0]) < _GROWTH_MGMT_CACHE_TTL:
        raw_items = cached[1]

    if raw_items is None:
        sub_boxes: List[Tuple[float, float, float, float]] = []
        max_feats_per_box = "350"
        req_timeout = 9

        if mode == "detail":
            mid_lat = (min_lat + max_lat) / 2.0
            mid_lng = (min_lng + max_lng) / 2.0
            if lat_span > 0.018 or lng_span > 0.022:
                sub_boxes = [
                    (min_lat, mid_lat, min_lng, mid_lng),
                    (min_lat, mid_lat, mid_lng, max_lng),
                    (mid_lat, max_lat, min_lng, mid_lng),
                    (mid_lat, max_lat, mid_lng, max_lng),
                ]
            else:
                sub_boxes = [(min_lat, max_lat, min_lng, max_lng)]
        else:
            rows_n, cols_n = (3, 3) if mode == "mid" else (3, 4)
            win_half_lat = min(lat_span / (rows_n * 2.0), 0.013 if mode == "mid" else 0.010)
            win_half_lng = min(lng_span / (cols_n * 2.0), 0.016 if mode == "mid" else 0.013)
            max_feats_per_box = "220" if mode == "mid" else "180"
            req_timeout = 7

            for r_i in range(rows_n):
                for c_i in range(cols_n):
                    clat = min_lat + (r_i + 0.5) * lat_span / rows_n
                    clng = min_lng + (c_i + 0.5) * lng_span / cols_n
                    sub_boxes.append((
                        max(min_lat, clat - win_half_lat),
                        min(max_lat, clat + win_half_lat),
                        max(min_lng, clng - win_half_lng),
                        min(max_lng, clng + win_half_lng),
                    ))

            if db_path and os.path.exists(db_path):
                try:
                    pm_conn = sqlite3.connect(db_path, timeout=10)
                    pm_cur = pm_conn.cursor()
                    has_pm_rtree = pm_cur.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='zoning_pm_rtree'"
                    ).fetchone()
                    if has_pm_rtree:
                        pm_rows = pm_cur.execute(
                            """
                            SELECT (min_lat + max_lat) / 2.0 AS clat, (min_lng + max_lng) / 2.0 AS clng
                            FROM zoning_pm_rtree
                            WHERE max_lat >= ? AND min_lat <= ?
                              AND max_lng >= ? AND min_lng <= ?
                            ORDER BY ((max_lat - min_lat) * (max_lng - min_lng)) DESC
                            LIMIT 30
                            """,
                            (min_lat, max_lat, min_lng, max_lng),
                        ).fetchall()
                        added_anchors = 0
                        min_sep = max(0.025, min(lat_span, lng_span) * 0.16)
                        for clat, clng in pm_rows:
                            if added_anchors >= 4:
                                break
                            too_close = any(
                                abs((b[0] + b[1]) / 2.0 - clat) < min_sep and abs((b[2] + b[3]) / 2.0 - clng) < min_sep
                                for b in sub_boxes
                            )
                            if not too_close:
                                sub_boxes.append((
                                    max(min_lat, clat - win_half_lat),
                                    min(max_lat, clat + win_half_lat),
                                    max(min_lng, clng - win_half_lng),
                                    min(max_lng, clng + win_half_lng),
                                ))
                                added_anchors += 1
                    pm_conn.close()
                except Exception:
                    pass

        def _fetch_sub_gm(box: Tuple[float, float, float, float]) -> List[Dict[str, Any]]:
            b_mn_la, b_mx_la, b_mn_lo, b_mx_lo = box
            try:
                resp = requests.get(
                    "https://api.vworld.kr/ned/wfs/getLandUseWFS",
                    params={
                        "service": "WFS",
                        "version": "1.1.0",
                        "request": "GetFeature",
                        "typename": "dt_d154",
                        "output": "application/json",
                        "srsname": "EPSG:4326",
                        "bbox": f"{b_mn_la},{b_mn_lo},{b_mx_la},{b_mx_lo},EPSG:4326",
                        "maxFeatures": max_feats_per_box,
                        "key": VWORLD_API_KEY,
                        "domain": VWORLD_DOMAIN,
                    },
                    headers=HEADERS,
                    timeout=req_timeout,
                )
                if resp.status_code == 200 and resp.text.lstrip().startswith("{"):
                    return resp.json().get("features") or []
            except Exception as e:
                logger.warning(f"V-World dt_d154 growth_mgmt sub-fetch warning: {e}")
            return []

        all_feats: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=min(16, max(1, len(sub_boxes)))) as ex:
            for flist in ex.map(_fetch_sub_gm, sub_boxes):
                all_feats.extend(flist)

        road4m_boxes: List[Tuple[str, float, float, float, float, float]] = []
        if db_path and os.path.exists(db_path):
            try:
                rconn = sqlite3.connect(db_path, timeout=15)
                rcur = rconn.cursor()
                tbls = {r[0] for r in rcur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                pad = 0.0025
                query_boxes = [(min_lat, max_lat, min_lng, max_lng)] if mode == "detail" else sub_boxes
                per_box_lim = 1500 if mode == "detail" else 140
                seen_rd = set()
                if "road_widths" in tbls:
                    for qb in query_boxes:
                        for r_nm, r_bt, mn_la, mx_la, mn_lo, mx_lo in rcur.execute(
                            """
                            SELECT road_name, road_bt, min_lat, max_lat, min_lng, max_lng
                            FROM road_widths
                            WHERE road_bt >= 4.0
                              AND max_lat >= ? AND min_lat <= ?
                              AND max_lng >= ? AND min_lng <= ?
                            LIMIT ?
                            """,
                            (qb[0] - pad, qb[1] + pad, qb[2] - pad, qb[3] + pad, per_box_lim),
                        ).fetchall():
                            rk = (round(float(mn_la), 5), round(float(mn_lo), 5), round(float(mx_la), 5))
                            if rk not in seen_rd:
                                seen_rd.add(rk)
                                road4m_boxes.append((r_nm or "현황도로", float(r_bt or 4.0), float(mn_la), float(mx_la), float(mn_lo), float(mx_lo)))
                rconn.close()
            except Exception:
                pass

        seen_pnu = set()
        raw_items = []
        for feat in all_feats:
            props = feat.get("properties") or {}
            pnu = str(props.get("pnu") or "").strip()
            if not pnu or pnu in seen_pnu:
                continue
            code_list = str(props.get("prpos_area_dstrc_code_list") or "")
            name_list = str(props.get("prpos_area_dstrc_nm_list") or "")
            is_gm, gm_key, gm_label, gm_incentive = _classify_growth_mgmt_subtype(code_list, name_list)
            if not is_gm:
                continue
            seen_pnu.add(pnu)

            geom = feat.get("geometry")
            if not geom:
                continue
            mn_la, mx_la, mn_lo, mx_lo, c_la, c_lo = _extract_poly_bbox_and_center(geom)
            if c_la <= 30 or c_lo <= 120:
                continue

            flags = _classify_zone_flags(code_list, name_list)
            nearest_road = None
            has_road_zone_tag = ("도로구역" in name_list) or ("접도구역" in name_list) or ("소로" in name_list) or ("중로" in name_list) or ("대로" in name_list)
            for r_nm, r_bt, r_mn_la, r_mx_la, r_mn_lo, r_mx_lo in road4m_boxes:
                d_la = 0.0 if (r_mx_la >= mn_la and r_mn_la <= mx_la) else min(abs(r_mn_la - mx_la), abs(mn_la - r_mx_la))
                d_lo = 0.0 if (r_mx_lo >= mn_lo and r_mn_lo <= mx_lo) else min(abs(r_mn_lo - mx_lo), abs(mn_lo - r_mx_lo))
                if d_la > 0.0012 or d_lo > 0.0015:
                    continue
                dist_m = math.hypot(d_la * 111000.0, d_lo * 88700.0)
                if nearest_road is None or dist_m < nearest_road["distance_m"]:
                    nearest_road = {"road_name": r_nm, "width_m": round(r_bt, 1), "distance_m": round(dist_m, 1)}

            road4m_ok = bool((nearest_road and nearest_road["distance_m"] <= 60.0) or has_road_zone_tag)
            jibun_lbl = str(props.get("lnm_lndcgr_smbol") or "").strip()
            eum_url = f"https://www.eum.go.kr/web/ar/lu/luLandDet.jsp?pnu={pnu}&mode=search&isNoScr=script"
            out_geom = _simplify_geojson_geom(geom, simplify_pts) if simplify_pts > 0 else geom

            raw_items.append({
                "pnu": pnu,
                "jibun": jibun_lbl or pnu[-8:],
                "lat": round(c_la, 6),
                "lng": round(c_lo, 6),
                "min_lat": round(mn_la, 6),
                "max_lat": round(mx_la, 6),
                "min_lng": round(mn_lo, 6),
                "max_lng": round(mx_lo, 6),
                "gm_type": gm_key,
                "gm_label": gm_label,
                "gm_incentive": gm_incentive,
                "has_planned_mgmt": flags["has_planned_mgmt"],
                "has_quasi_mtn": flags["has_quasi_mtn"],
                "road4m_ok": road4m_ok,
                "nearest_road_4m": nearest_road,
                "is_restricted": flags["is_restricted"],
                "critical_blocks": flags["critical_blocks"],
                "zones_summary": name_list[:220],
                "eum_url": eum_url,
                "geojson": out_geom,
            })

        if len(_GROWTH_MGMT_CACHE) > 100:
            oldest_k = min(_GROWTH_MGMT_CACHE.keys(), key=lambda k: _GROWTH_MGMT_CACHE[k][0])
            _GROWTH_MGMT_CACHE.pop(oldest_k, None)
        _GROWTH_MGMT_CACHE[ckey] = (now_t, raw_items)

    gm_type_clean = (gm_type or "all").strip().lower()
    filtered = []
    for it in raw_items:
        if gm_type_clean != "all" and it["gm_type"] != gm_type_clean:
            continue
        if only_planned and not it["has_planned_mgmt"]:
            continue
        if only_road4m and not it["road4m_ok"]:
            continue
        filtered.append(it)

    clusters: List[Dict[str, Any]] = []
    if mode in ("overview", "mid") and filtered:
        grid_div_lat = 5.5 if mode == "overview" else 4.5
        grid_div_lng = 6.5 if mode == "overview" else 5.5
        cell_lat = max(0.012, lat_span / grid_div_lat)
        cell_lng = max(0.015, lng_span / grid_div_lng)
        buckets: Dict[Tuple[int, int], List[Dict[str, Any]]] = {}
        for it in filtered:
            bi = int((it["lat"] - min_lat) / cell_lat)
            bj = int((it["lng"] - min_lng) / cell_lng)
            buckets.setdefault((bi, bj), []).append(it)

        base_rad_m = max(450.0, min(5500.0, (lat_span * 111000.0) / (15.0 if mode == "overview" else 20.0)))
        for (_, _), grp in buckets.items():
            cnt = len(grp)
            avg_lat = sum(x["lat"] for x in grp) / cnt
            avg_lng = sum(x["lng"] for x in grp) / cnt
            ind_cnt = sum(1 for x in grp if x["gm_type"] == "industrial")
            res_cnt = sum(1 for x in grp if x["gm_type"] == "residential")
            gen_cnt = cnt - ind_cnt - res_cnt
            pl_cnt = sum(1 for x in grp if x["has_planned_mgmt"])
            r4_cnt = sum(1 for x in grp if x["road4m_ok"])
            dom_type = "industrial" if ind_cnt >= max(res_cnt, gen_cnt) and ind_cnt > 0 else ("residential" if res_cnt >= gen_cnt and res_cnt > 0 else "general")
            scale = min(1.55, 0.85 + math.log2(cnt + 1) * 0.14)
            clusters.append({
                "lat": round(avg_lat, 5),
                "lng": round(avg_lng, 5),
                "radius_m": round(base_rad_m * scale, 0),
                "total_count": cnt,
                "industrial_count": ind_cnt,
                "residential_count": res_cnt,
                "general_count": gen_cnt,
                "planned_count": pl_cnt,
                "road4m_count": r4_cnt,
                "gm_type": dom_type,
            })
        clusters.sort(key=lambda c: (-c["industrial_count"], -c["total_count"]))

    stats = {
        "mode": mode,
        "total_gm": len(raw_items),
        "filtered_count": len(filtered),
        "cluster_count": len(clusters),
        "industrial_cnt": sum(1 for x in raw_items if x["gm_type"] == "industrial"),
        "residential_cnt": sum(1 for x in raw_items if x["gm_type"] == "residential"),
        "general_cnt": sum(1 for x in raw_items if x["gm_type"] == "general"),
        "planned_match": sum(1 for x in raw_items if x["has_planned_mgmt"]),
        "road4m_match": sum(1 for x in raw_items if x["road4m_ok"]),
        "quasi_mtn_match": sum(1 for x in raw_items if x["has_quasi_mtn"]),
    }
    return {"status": "success", "mode": mode, "data": filtered, "clusters": clusters, "stats": stats}
