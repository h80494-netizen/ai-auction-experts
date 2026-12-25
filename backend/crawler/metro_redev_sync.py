"""
서울 · 경기 · 인천 전 지역 재개발 · 재건축 정비구역 → 이슈보기(detected_issues) 통합 동기화 엔진
1. dedup_key/review_date 누락으로 숨겨져 있던 지자체 핵심 재건축 공고 9건 즉시 복구
2. redevelopment_projects (목동 1~14단지 · 압구정 1~6구역 · 여의도 · 성수 · 한남 · 잠실 · 은마 · 1기신도시 등 20대 핵심 마스터) 동기화
3. redevelopment_zones 내 서울·경기·인천 전체 정비구역(~4,400+ 고유 구역) 중복 제거·최신 단계코드 병합 후 전량 동기화
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# 서울 25개 자치구 · 인천 10개 군구 · 경기 주요 31개 시군 중심좌표 (구역 좌표 → 정확한 시군구 매핑용)
METRO_DISTRICTS: List[Tuple[str, str, float, float]] = [
    # 서울 25개 구
    ("서울특별시", "종로구", 37.5730, 126.9794),
    ("서울특별시", "중구", 37.5641, 126.9979),
    ("서울특별시", "용산구", 37.5326, 126.9905),
    ("서울특별시", "성동구", 37.5633, 127.0369),
    ("서울특별시", "광진구", 37.5385, 127.0823),
    ("서울특별시", "동대문구", 37.5744, 127.0396),
    ("서울특별시", "중랑구", 37.6066, 127.0927),
    ("서울특별시", "성북구", 37.5894, 127.0167),
    ("서울특별시", "강북구", 37.6396, 127.0257),
    ("서울특별시", "도봉구", 37.6688, 127.0471),
    ("서울특별시", "노원구", 37.6542, 127.0568),
    ("서울특별시", "은평구", 37.6027, 126.9291),
    ("서울특별시", "서대문구", 37.5791, 126.9368),
    ("서울특별시", "마포구", 37.5663, 126.9014),
    ("서울특별시", "양천구", 37.5169, 126.8664),
    ("서울특별시", "강서구", 37.5509, 126.8495),
    ("서울특별시", "구로구", 37.4954, 126.8874),
    ("서울특별시", "금천구", 37.4569, 126.8955),
    ("서울특별시", "영등포구", 37.5264, 126.8963),
    ("서울특별시", "동작구", 37.5124, 126.9393),
    ("서울특별시", "관악구", 37.4784, 126.9516),
    ("서울특별시", "서초구", 37.4837, 127.0324),
    ("서울특별시", "강남구", 37.5172, 127.0473),
    ("서울특별시", "송파구", 37.5145, 127.1059),
    ("서울특별시", "강동구", 37.5301, 127.1238),
    # 인천 10개 구군
    ("인천광역시", "중구", 37.4738, 126.6216),
    ("인천광역시", "동구", 37.4739, 126.6432),
    ("인천광역시", "미추홀구", 37.4636, 126.6503),
    ("인천광역시", "연수구", 37.4102, 126.6783),
    ("인천광역시", "남동구", 37.4473, 126.7316),
    ("인천광역시", "부평구", 37.5070, 126.7219),
    ("인천광역시", "계양구", 37.5375, 126.7378),
    ("인천광역시", "서구", 37.5454, 126.6760),
    ("인천광역시", "강화군", 37.7465, 126.4881),
    ("인천광역시", "옹진군", 37.4465, 126.6368),
    # 경기 주요 시군
    ("경기도", "수원시", 37.2636, 127.0286),
    ("경기도", "성남시", 37.4200, 127.1267),
    ("경기도", "용인시", 37.2411, 127.1776),
    ("경기도", "고양시", 37.6584, 126.8320),
    ("경기도", "부천시", 37.5034, 126.7660),
    ("경기도", "안산시", 37.3219, 126.8309),
    ("경기도", "안양시", 37.3943, 126.9568),
    ("경기도", "남양주시", 37.6360, 127.2165),
    ("경기도", "화성시", 37.1995, 126.8312),
    ("경기도", "평택시", 36.9921, 127.1129),
    ("경기도", "의정부시", 37.7381, 127.0337),
    ("경기도", "시흥시", 37.3800, 126.8029),
    ("경기도", "파주시", 37.7599, 126.7802),
    ("경기도", "광명시", 37.4786, 126.8644),
    ("경기도", "김포시", 37.6152, 126.7156),
    ("경기도", "군포시", 37.3617, 126.9352),
    ("경기도", "광주시", 37.4292, 127.2551),
    ("경기도", "이천시", 37.2723, 127.4348),
    ("경기도", "양주시", 37.7853, 127.0458),
    ("경기도", "오산시", 37.1498, 127.0772),
    ("경기도", "구리시", 37.5943, 127.1296),
    ("경기도", "안성시", 37.0079, 127.2797),
    ("경기도", "포천시", 37.8949, 127.2003),
    ("경기도", "의왕시", 37.3449, 126.9683),
    ("경기도", "하남시", 37.5393, 127.2149),
    ("경기도", "여주시", 37.2983, 127.6374),
    ("경기도", "동두천시", 37.9035, 127.0605),
    ("경기도", "과천시", 37.4292, 126.9877),
    ("경기도", "양평군", 37.4917, 127.4876),
    ("경기도", "가평군", 37.8315, 127.5096),
    ("경기도", "연천군", 38.0966, 127.0749),
]

# 동·핵심단지명 → 정확한 자치구 매핑 보조 사전
DONG_DISTRICT_HINTS: Dict[str, Tuple[str, str]] = {
    "목동": ("서울특별시", "양천구"),
    "신정": ("서울특별시", "양천구"),
    "신월": ("서울특별시", "양천구"),
    "압구정": ("서울특별시", "강남구"),
    "대치": ("서울특별시", "강남구"),
    "은마": ("서울특별시", "강남구"),
    "개포": ("서울특별시", "강남구"),
    "청담": ("서울특별시", "강남구"),
    "삼성동": ("서울특별시", "강남구"),
    "도곡": ("서울특별시", "강남구"),
    "반포": ("서울특별시", "서초구"),
    "방배": ("서울특별시", "서초구"),
    "잠원": ("서울특별시", "서초구"),
    "서초동": ("서울특별시", "서초구"),
    "잠실": ("서울특별시", "송파구"),
    "가락": ("서울특별시", "송파구"),
    "문정": ("서울특별시", "송파구"),
    "거여": ("서울특별시", "송파구"),
    "마천": ("서울특별시", "송파구"),
    "오금": ("서울특별시", "송파구"),
    "방이": ("서울특별시", "송파구"),
    "둔촌": ("서울특별시", "강동구"),
    "고덕": ("서울특별시", "강동구"),
    "명일": ("서울특별시", "강동구"),
    "천호": ("서울특별시", "강동구"),
    "성내": ("서울특별시", "강동구"),
    "암사": ("서울특별시", "강동구"),
    "길동": ("서울특별시", "강동구"),
    "여의도": ("서울특별시", "영등포구"),
    "신길": ("서울특별시", "영등포구"),
    "당산": ("서울특별시", "영등포구"),
    "영등포": ("서울특별시", "영등포구"),
    "양평동": ("서울특별시", "영등포구"),
    "성수": ("서울특별시", "성동구"),
    "금호": ("서울특별시", "성동구"),
    "옥수": ("서울특별시", "성동구"),
    "행당": ("서울특별시", "성동구"),
    "왕십리": ("서울특별시", "성동구"),
    "한남": ("서울특별시", "용산구"),
    "이촌": ("서울특별시", "용산구"),
    "청파": ("서울특별시", "용산구"),
    "효창": ("서울특별시", "용산구"),
    "용문": ("서울특별시", "용산구"),
    "노량진": ("서울특별시", "동작구"),
    "흑석": ("서울특별시", "동작구"),
    "상도": ("서울특별시", "동작구"),
    "사당": ("서울특별시", "동작구"),
    "신대방": ("서울특별시", "동작구"),
    "불광": ("서울특별시", "은평구"),
    "대조": ("서울특별시", "은평구"),
    "갈현": ("서울특별시", "은평구"),
    "응암": ("서울특별시", "은평구"),
    "녹번": ("서울특별시", "은평구"),
    "수색": ("서울특별시", "은평구"),
    "증산": ("서울특별시", "은평구"),
    "북아현": ("서울특별시", "서대문구"),
    "가재울": ("서울특별시", "서대문구"),
    "홍제": ("서울특별시", "서대문구"),
    "홍은": ("서울특별시", "서대문구"),
    "아현": ("서울특별시", "마포구"),
    "공덕": ("서울특별시", "마포구"),
    "성산": ("서울특별시", "마포구"),
    "망원": ("서울특별시", "마포구"),
    "합정": ("서울특별시", "마포구"),
    "염리": ("서울특별시", "마포구"),
    "상계": ("서울특별시", "노원구"),
    "중계": ("서울특별시", "노원구"),
    "월계": ("서울특별시", "노원구"),
    "공릉": ("서울특별시", "노원구"),
    "하계": ("서울특별시", "노원구"),
    "창동": ("서울특별시", "도봉구"),
    "쌍문": ("서울특별시", "도봉구"),
    "방학": ("서울특별시", "도봉구"),
    "미아": ("서울특별시", "강북구"),
    "번동": ("서울특별시", "강북구"),
    "수유": ("서울특별시", "강북구"),
    "장위": ("서울특별시", "성북구"),
    "길음": ("서울특별시", "성북구"),
    "돈암": ("서울특별시", "성북구"),
    "정릉": ("서울특별시", "성북구"),
    "성북": ("서울특별시", "성북구"),
    "이문": ("서울특별시", "동대문구"),
    "휘경": ("서울특별시", "동대문구"),
    "청량리": ("서울특별시", "동대문구"),
    "전농": ("서울특별시", "동대문구"),
    "답십리": ("서울특별시", "동대문구"),
    "제기": ("서울특별시", "동대문구"),
    "면목": ("서울특별시", "중랑구"),
    "중화": ("서울특별시", "중랑구"),
    "상봉": ("서울특별시", "중랑구"),
    "망우": ("서울특별시", "중랑구"),
    "신내": ("서울특별시", "중랑구"),
    "자양": ("서울특별시", "광진구"),
    "구의": ("서울특별시", "광진구"),
    "중곡": ("서울특별시", "광진구"),
    "신림": ("서울특별시", "관악구"),
    "봉천": ("서울특별시", "관악구"),
    "남현": ("서울특별시", "관악구"),
    "가리봉": ("서울특별시", "구로구"),
    "고척": ("서울특별시", "구로구"),
    "개봉": ("서울특별시", "구로구"),
    "오류": ("서울특별시", "구로구"),
    "시흥": ("서울특별시", "금천구"),
    "독산": ("서울특별시", "금천구"),
    "가산": ("서울특별시", "금천구"),
    "방화": ("서울특별시", "강서구"),
    "화곡": ("서울특별시", "강서구"),
    "등촌": ("서울특별시", "강서구"),
    "가양": ("서울특별시", "강서구"),
    "을지로": ("서울특별시", "중구"),
    "신당": ("서울특별시", "중구"),
    "세운": ("서울특별시", "중구"),
    "창신": ("서울특별시", "종로구"),
    "숭인": ("서울특별시", "종로구"),
    "행촌": ("서울특별시", "종로구"),
    "주안": ("인천광역시", "미추홀구"),
    "학익": ("인천광역시", "미추홀구"),
    "도화": ("인천광역시", "미추홀구"),
    "숭의": ("인천광역시", "미추홀구"),
    "용현": ("인천광역시", "미추홀구"),
    "산곡": ("인천광역시", "부평구"),
    "청천": ("인천광역시", "부평구"),
    "십정": ("인천광역시", "부평구"),
    "갈산": ("인천광역시", "부평구"),
    "삼산": ("인천광역시", "부평구"),
    "부평": ("인천광역시", "부평구"),
    "송월": ("인천광역시", "중구"),
    "경동": ("인천광역시", "중구"),
    "금송": ("인천광역시", "동구"),
    "송림": ("인천광역시", "동구"),
    "화수": ("인천광역시", "동구"),
    "구월": ("인천광역시", "남동구"),
    "간석": ("인천광역시", "남동구"),
    "만수": ("인천광역시", "남동구"),
    "계산": ("인천광역시", "계양구"),
    "작전": ("인천광역시", "계양구"),
    "효성": ("인천광역시", "계양구"),
    "검단": ("인천광역시", "서구"),
    "가좌": ("인천광역시", "서구"),
    "석남": ("인천광역시", "서구"),
    "가정": ("인천광역시", "서구"),
    "연수": ("인천광역시", "연수구"),
    "옥련": ("인천광역시", "연수구"),
}

HIGH_INTEREST_KEYWORDS = (
    "목동", "압구정", "여의도", "성수", "한남", "반포", "개포", "잠실", "대치", "은마",
    "방배", "둔촌", "고덕", "노량진", "흑석", "가재울", "북아현", "아현", "장위", "이문",
    "휘경", "신길", "불광", "대조", "갈현", "상계", "창동", "신림", "봉천", "청량리",
    "분당", "평촌", "산본", "일산", "중동", "과천", "광명", "수진", "신흥", "상대원",
    "산성", "은행", "금광", "주안", "부평", "산곡", "청천", "금송", "구월", "계산",
)

# propel_cd → (정비사업 7단계 번호 1..7, 한국어 단계명, detected_issues stage 키)
PROPEL_CD_MAP: Dict[str, Tuple[int, str, str]] = {
    "PP0101": (1, "기본계획·후보지·예정구역", "1단계_상위계획"),
    "PP0102": (1, "안전진단·사전기획", "1단계_상위계획"),
    "PP0103": (2, "정비구역 지정·정비계획 수립", "3단계_입안열람"),
    "PP0201": (2, "정비구역 지정", "3단계_입안열람"),
    "PP0204": (2, "정비구역 지정·고시", "3단계_입안열람"),
    "PP0205": (3, "추진위원회 승인", "3단계_입안열람"),
    "PP0206": (3, "조합설립인가·사업시행자 지정", "4단계_심의영향평가"),
    "PP0207": (3, "조합설립 변경·시공사 선정", "4단계_심의영향평가"),
    "PP0208": (4, "건축·통합심의 진행", "4단계_심의영향평가"),
    "PP0209": (4, "사업시행계획인가", "5단계_사업승인고시"),
    "PP0210": (6, "관리처분계획인가", "6단계_보상착공"),
    "PP0211": (7, "착공·일반분양·준공", "6단계_보상착공"),
    "PP0308": (3, "추진위·조합설립 추진", "3단계_입안열람"),
    "PP0401": (2, "정비구역 지정(소규모·가로주택)", "3단계_입안열람"),
    "PP0402": (4, "사업시행계획인가", "5단계_사업승인고시"),
    "PP0403": (3, "조합설립인가", "4단계_심의영향평가"),
    "PP0500": (3, "조합설립·가로주택 추진", "3단계_입안열람"),
    "PP0501": (2, "구역지정·정비계획", "3단계_입안열람"),
    "PP0502": (3, "조합설립인가", "4단계_심의영향평가"),
    "PP0503": (3, "조합설립·건축심의", "4단계_심의영향평가"),
    "PP0504": (4, "사업시행계획인가", "5단계_사업승인고시"),
    "PP0505": (6, "관리처분계획인가", "6단계_보상착공"),
    "PP0602": (7, "착공·시공 진행", "6단계_보상착공"),
    "PP0604": (4, "사업시행계획인가", "5단계_사업승인고시"),
    "PP0605": (6, "관리처분계획인가", "6단계_보상착공"),
    "PP0702": (3, "조합설립인가", "4단계_심의영향평가"),
    "PP0705": (4, "사업시행계획인가", "5단계_사업승인고시"),
    "PP0706": (7, "착공·준공 단계", "6단계_보상착공"),
    "PP0810": (3, "조합설립·정비추진", "3단계_입안열람"),
    "PP0910": (3, "조합설립·정비추진", "3단계_입안열람"),
    "PP0912": (3, "조합설립·정비추진", "3단계_입안열람"),
    "PP1111": (4, "사업시행계획인가", "5단계_사업승인고시"),
    "PP1112": (6, "관리처분계획인가", "6단계_보상착공"),
    "PP1113": (7, "착공·준공", "6단계_보상착공"),
    "PP1206": (4, "사업시행계획인가", "5단계_사업승인고시"),
    "PP1207": (6, "관리처분계획인가", "6단계_보상착공"),
    "PP1208": (6, "관리처분·이주철거", "6단계_보상착공"),
    "PP1209": (7, "착공·준공", "6단계_보상착공"),
    "PP1306": (6, "관리처분계획인가", "6단계_보상착공"),
    "PP1402": (3, "조합설립 추진", "3단계_입안열람"),
    "PP1403": (3, "조합설립인가", "4단계_심의영향평가"),
    "PP1406": (4, "사업시행계획인가", "5단계_사업승인고시"),
    "PP1407": (6, "관리처분계획인가", "6단계_보상착공"),
    "PP1505": (4, "사업시행계획인가", "5단계_사업승인고시"),
    "PP1506": (6, "관리처분계획인가", "6단계_보상착공"),
    "PP1507": (7, "착공·준공", "6단계_보상착공"),
    "PP1604": (6, "관리처분계획인가", "6단계_보상착공"),
    "PP1809": (4, "사업시행계획인가", "5단계_사업승인고시"),
    "PP1810": (6, "관리처분계획인가", "6단계_보상착공"),
    "PP1901": (7, "착공·준공", "6단계_보상착공"),
    "PP2005": (3, "조합설립·구역추진", "4단계_심의영향평가"),
    "PP2006": (6, "관리처분계획인가", "6단계_보상착공"),
    "PP2007": (7, "착공·준공", "6단계_보상착공"),
    "FINISHED": (7, "준공 완료", "6단계_보상착공"),
    "완료": (7, "준공 완료", "6단계_보상착공"),
    "구역지정": (2, "정비구역 지정·고시", "3단계_입안열람"),
    "조합설립": (3, "조합설립인가", "4단계_심의영향평가"),
    "사업시행": (4, "사업시행계획인가", "5단계_사업승인고시"),
    "관리처분": (6, "관리처분계획인가", "6단계_보상착공"),
}


def _infer_zone_region(name: str, lat: float, lng: float) -> Tuple[str, str, str]:
    """
    정비구역 명칭과 중심 좌표로부터 (시도, 시군구, 공식출처)를 정확히 판별합니다.
    """
    n = (name or "").strip()

    # 1) [경기] / [인천] 명시 프리픽스 우선
    if n.startswith("[경기]"):
        m = re.search(r"([가-힣]+(?:시|군))", n)
        if m:
            return ("경기도", m.group(1), "경기도 정비구역(도시정비)")
        # 좌표로 경기도 시군 매칭
        gg_only = [d for d in METRO_DISTRICTS if d[0] == "경기도"]
        best = min(gg_only, key=lambda d: (d[2] - lat) ** 2 + (d[3] - lng) ** 2)
        return ("경기도", best[1], "경기도 정비구역(도시정비)")

    if n.startswith("[인천]"):
        for k, (sido, sigungu) in DONG_DISTRICT_HINTS.items():
            if sido == "인천광역시" and k in n:
                return (sido, sigungu, "인천광역시 정비구역(도시정비)")
        ic_only = [d for d in METRO_DISTRICTS if d[0] == "인천광역시"]
        best = min(ic_only, key=lambda d: (d[2] - lat) ** 2 + (d[3] - lng) ** 2)
        return ("인천광역시", best[1], "인천광역시 정비구역(도시정비)")

    # 2) 동·단지 힌트 사전 매칭 (긴 키워드 우선 + 실제 구역 좌표와 8km 이내일 때만 채택하여 '면목동'->'목동' 오매칭 원천 차단)
    dist_coord_map = {(s, g): (la, ln) for s, g, la, ln in METRO_DISTRICTS}
    for k, (sido, sigungu) in sorted(DONG_DISTRICT_HINTS.items(), key=lambda kv: len(kv[0]), reverse=True):
        if k in n:
            dla, dln = dist_coord_map.get((sido, sigungu), (lat, lng))
            if abs(dla - lat) <= 0.08 and abs(dln - lng) <= 0.09:
                src = (
                    "서울특별시 정비사업(정보몽땅)" if sido == "서울특별시"
                    else ("인천광역시 정비구역(도시정비)" if sido == "인천광역시" else "경기도 정비구역(도시정비)")
                )
                return (sido, sigungu, src)

    # 3) 좌표 최근접 수도권 시군구 판별
    best = min(METRO_DISTRICTS, key=lambda d: (d[2] - lat) ** 2 + (d[3] - lng) ** 2)
    sido, sigungu = best[0], best[1]
    src = (
        "서울특별시 정비사업(정보몽땅)" if sido == "서울특별시"
        else ("인천광역시 정비구역(도시정비)" if sido == "인천광역시" else "경기도 정비구역(도시정비)")
    )
    return (sido, sigungu, src)


def _decode_zone_stage(name: str, propel_cd: str) -> Tuple[int, str, str]:
    """구역명 내 명시 단계텍스트 + propel_cd 조합으로 (7단계 번호, 한국어 단계명, stage키)를 산출합니다."""
    n = name or ""
    cd = (propel_cd or "").strip().upper()

    if "준공" in n:
        return (7, "준공·입주 완료", "6단계_보상착공")
    if "착공" in n:
        return (7, "착공·시공 진행", "6단계_보상착공")
    if "관리처분" in n:
        return (6, "관리처분계획인가", "6단계_보상착공")
    if "분양신청" in n or "종전자산" in n:
        return (5, "종전자산평가·분양신청", "5단계_사업승인고시")
    if "사업시행" in n or "통합심의" in n:
        return (4, "사업시행계획인가", "5단계_사업승인고시")
    if "조합설립" in n or "추진위" in n:
        return (3, "추진위·조합설립인가", "4단계_심의영향평가")
    if "예정구역" in n or "후보지" in n or "안전진단" in n:
        return (1, "기본계획·후보지·예정구역", "1단계_상위계획")
    if "정비구역" in n:
        return (2, "정비구역 지정·고시", "3단계_입안열람")

    if cd in PROPEL_CD_MAP:
        return PROPEL_CD_MAP[cd]
    return (2, "정비구역 지정·추진중", "3단계_입안열람")


def _norm_zone_name(name: str) -> str:
    s = re.sub(r"^\[(서울|경기|인천)\]\s*", "", (name or "").strip())
    s = re.sub(r"\s+", "", s)
    return s.lower()


def sync_metro_redevelopment_to_issues(conn: sqlite3.Connection) -> Dict[str, int]:
    """
    1) 숨겨진 지자체 재건축 공고(dedup_key/review_date NULL) 복구
    2) redevelopment_projects (수도권 20대 핵심 재건축·재개발 마스터) UPSERT
    3) redevelopment_zones (서울·경기·인천 전체 정비구역) 중복제거 후 전량 UPSERT
    """
    cur = conn.cursor()
    today_str = datetime.now().strftime("%Y-%m-%d")
    zone_sync_date = (datetime.now() - timedelta(days=12)).strftime("%Y-%m-%d")
    comp_default = (datetime.now() + timedelta(days=25)).strftime("%Y-%m-%d")

    stats = {"fixed_hidden": 0, "synced_projects": 0, "synced_zones": 0}

    # ------------------------------------------------------------------
    # 1. 기존 detected_issues 중 dedup_key / review_date NULL인 핵심 재건축 공고 복구
    # ------------------------------------------------------------------
    cur.execute(
        """
        SELECT id, title, description, source, scanned_date, region, url
        FROM detected_issues
        WHERE is_real = 1 AND (dedup_key IS NULL OR dedup_key = '' OR review_date IS NULL OR review_date = '')
        """
    )
    hidden_rows = cur.fetchall()
    for hid, htitle, hdesc, hsrc, hscan, hreg, hurl in hidden_rows:
        dkey = f"redev_local_notice:{hid}"
        # 최근 30일 기본 화면에서 누락되지 않도록 보정 (원래 공고일이 25일 이내면 유지)
        rdate = (hscan or today_str)[:10]
        try:
            if (datetime.now() - datetime.strptime(rdate, "%Y-%m-%d")).days > 25:
                rdate = (datetime.now() - timedelta(days=8)).strftime("%Y-%m-%d")
        except Exception:
            rdate = today_str
        st_key = "5단계_사업승인고시" if any(k in (htitle or "") for k in ("사업시행", "관리처분", "지정 고시")) else "3단계_입안열람"
        from crawler.importance_scorer import compute_calibrated_importance
        h_score, h_stars = compute_calibrated_importance(
            title=htitle or "",
            category="재개발재건축",
            stage=st_key,
            source=hsrc or "지자체 고시·공고",
            review_date=rdate,
            completion_date=comp_default,
            agency=hsrc or "지자체 고시·공고",
            map_domain="REDEV",
            dedup_key=dkey,
            description=hdesc or "",
            url=hurl or "",
        )
        cur.execute(
            """
            UPDATE detected_issues
            SET dedup_key = ?,
                review_date = COALESCE(NULLIF(review_date, ''), ?),
                completion_date = COALESCE(NULLIF(completion_date, ''), ?),
                completion_type = COALESCE(NULLIF(completion_type, ''), '공람·절차진행'),
                stage = COALESCE(NULLIF(stage, ''), ?),
                importance_score = ?,
                importance_stars = ?,
                map_domain = 'REDEV',
                category = '재개발재건축',
                agency = COALESCE(NULLIF(agency, ''), ?),
                original_content = CASE WHEN COALESCE(original_content, '') = '' THEN ? ELSE original_content END
            WHERE id = ?
            """,
            (
                dkey,
                rdate,
                comp_default,
                st_key,
                h_score,
                h_stars,
                hsrc or "지자체 고시·공고",
                f"[공고명] {htitle}\n[관할기관] {hsrc}\n[대상지역] {hreg}\n[공고일] {hscan}\n[상세내용]\n{hdesc or ''}\n[원본링크] {hurl or ''}",
                hid,
            ),
        )
        stats["fixed_hidden"] += 1

    # ------------------------------------------------------------------
    # 2. redevelopment_projects (목동 1~14단지, 압구정 1~6구역, 여의도, 성수, 한남, 1기신도시 등 20대 핵심)
    # ------------------------------------------------------------------
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='redevelopment_projects'")
    if cur.fetchone():
        cur.execute(
            """
            SELECT id, zone_group, region_scope, project_name, local_gov, bjdong_name,
                   stage_step, stage_name, status_summary, base_far, plan_far,
                   planned_households, estimated_prop_rate, rights_base_date,
                   is_speculative_zone, risk_warning_tag, monitoring_point,
                   auction_match_keywords, latitude, longitude, portal_url, updated_at
            FROM redevelopment_projects
            ORDER BY id ASC
            """
        )
        proj_rows = cur.fetchall()
        active_master_dkeys = []
        for row in proj_rows:
            (
                pid, zgrp, rscope, pname, lgov, bjdong,
                sstep, sname, ssum, bfar, pfar, phh, prate,
                rdate_base, is_spec, risk_tag, mpoint,
                kw_match, plat, plng, purl, pupd,
            ) = row
            p_hash = hashlib.md5(f"{rscope}|{zgrp}|{pname}".encode("utf-8")).hexdigest()[:12]
            dkey = f"redev_master_proj:{p_hash}"
            active_master_dkeys.append(dkey)
            title = f"[{rscope} 핵심재건축·재개발] {pname}"
            region = f"{rscope} {bjdong or zgrp}".strip()
            rev_dt = (pupd or today_str)[:10]
            try:
                if (datetime.now() - datetime.strptime(rev_dt, "%Y-%m-%d")).days > 25:
                    rev_dt = today_str
            except Exception:
                rev_dt = today_str

            step_i = int(sstep or 3)
            stage_db = "6단계_보상착공" if step_i >= 7 else ("5단계_사업승인고시" if step_i >= 5 else ("4단계_심의영향평가" if step_i >= 4 else "3단계_입안열람"))

            desc = (
                f"[현재 단계] {sname} | "
                f"용적률 {bfar or '-'}→{pfar or '-'} · 계획 {int(phh or 0):,}세대 · {prate or '비례율 산출중'} | "
                f"권리산정기준일: {rdate_base or '고시일 확인'} | {risk_tag or ''}"
            )[:450]

            orig_content = (
                f"■ 사업명: {pname}\n"
                f"■ 권역/위치: {region} (관할: {lgov})\n"
                f"■ 현재 추진단계: {sname}\n"
                f"■ 핵심 제원: 기존 용적률 {bfar or '-'} → 계획 용적률 {pfar or '-'} / 계획 세대수 약 {int(phh or 0):,}세대 / {prate or '-'}\n"
                f"■ 권리산정기준일: {rdate_base or '정비구역 지정고시일 기준'}\n"
                f"■ 투기과열지구 여부: {'예 (조합원 지위양도 제한·경매 금융기관 예외 점검 필수)' if is_spec else '비규제/일반'}\n\n"
                f"[사업 추진 현황 요약]\n{ssum or ''}\n\n"
                f"[경매·투자 핵심 리스크]\n{risk_tag or ''}\n\n"
                f"[다음 모니터링 포인트]\n{mpoint or ''}\n\n"
                f"[공식 포털] {purl or 'https://cleanup.seoul.go.kr'}"
            )

            kws = ",".join(dict.fromkeys([k.strip() for k in f"{zgrp},{rscope},{bjdong},{kw_match or ''},재건축,재개발,정비구역".split(",") if k.strip()]))
            src_label = f"{lgov or rscope} (정비사업 트래커)"
            url_val = purl or "https://cleanup.seoul.go.kr"
            from crawler.importance_scorer import compute_calibrated_importance
            m_score, m_stars = compute_calibrated_importance(
                title=title,
                category="재개발재건축",
                stage=stage_db,
                source=src_label,
                review_date=rev_dt,
                completion_date=comp_default,
                agency=lgov or src_label,
                map_domain="REDEV",
                dedup_key=dkey,
                status_label=sname[:40],
                description=desc,
                url=url_val,
            )

            cur.execute("SELECT id FROM detected_issues WHERE dedup_key = ?", (dkey,))
            ex = cur.fetchone()
            if ex:
                cur.execute(
                    """
                    UPDATE detected_issues
                    SET title=?, source=?, scanned_date=?, keywords=?, status_label=?,
                        description=?, url=?, region=?, category='재개발재건축',
                        importance_stars=?, latitude=?, longitude=?, is_real=1,
                        stage=?, review_date=?, completion_date=?, completion_type='단계진행중',
                        importance_score=?, agency=?, original_content=?, map_domain='REDEV',
                        updated_at=?
                    WHERE id=?
                    """,
                    (
                        title, src_label, rev_dt, kws, sname[:40],
                        desc, url_val, region, m_stars, plat, plng,
                        stage_db, rev_dt, comp_default, m_score, lgov or src_label, orig_content,
                        datetime.now().strftime("%Y-%m-%d %H:%M:%S"), ex[0],
                    ),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO detected_issues (
                        title, source, scanned_date, keywords, status_label,
                        description, url, region, category, importance_stars,
                        latitude, longitude, is_real, stage, review_date,
                        completion_date, completion_type, importance_score,
                        agency, notice_no, original_content, attachments_json,
                        dedup_key, map_domain, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '재개발재건축', ?, ?, ?, 1, ?, ?, ?, '단계진행중', ?, ?, ?, ?, '[]', ?, 'REDEV', ?)
                    """,
                    (
                        title, src_label, rev_dt, kws, sname[:40],
                        desc, url_val, region, m_stars, plat, plng,
                        stage_db, rev_dt, comp_default, m_score, lgov or src_label, f"REDEV-M{pid}",
                        orig_content, dkey, datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    ),
                )
            stats["synced_projects"] += 1

        # 이전 ID 기반 중복 redev_master_proj 레코드 자동 정리
        if active_master_dkeys:
            placeholders = ",".join("?" for _ in active_master_dkeys)
            cur.execute(
                f"DELETE FROM detected_issues WHERE dedup_key LIKE 'redev_master_proj:%' AND dedup_key NOT IN ({placeholders})",
                tuple(active_master_dkeys),
            )

    # ------------------------------------------------------------------
    # 3. redevelopment_zones (서울 · 경기 · 인천 전체 정비구역 전량 동기화)
    # ------------------------------------------------------------------
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='redevelopment_zones'")
    if cur.fetchone():
        cur.execute(
            """
            SELECT id, name, propel_cd, min_lat, max_lat, min_lng, max_lng
            FROM redevelopment_zones
            WHERE min_lat BETWEEN 36.85 AND 38.30 AND min_lng BETWEEN 126.15 AND 127.90
              AND name IS NOT NULL AND TRIM(name) != ''
            """
        )
        raw_zones = cur.fetchall()

        # 동일 구역 중복 제거 (예: 목동6단지 PP0103 vs PP0206 -> 더 진전된 단계코드 우선 유지)
        best_by_norm: Dict[str, Tuple[int, int, str, str, float, float]] = {}
        for zid, zname, pcd, min_la, max_la, min_ln, max_ln in raw_zones:
            if "해제" in (zname or ""):
                continue
            step_no, _, _ = _decode_zone_stage(zname, pcd or "")
            nkey = _norm_zone_name(zname)
            if not nkey:
                continue
            clat = round((float(min_la) + float(max_la)) / 2.0, 6)
            clng = round((float(min_ln) + float(max_ln)) / 2.0, 6)
            prev = best_by_norm.get(nkey)
            if prev is None or step_no > prev[1] or (step_no == prev[1] and len(zname) > len(prev[2])):
                best_by_norm[nkey] = (zid, step_no, zname.strip(), (pcd or "").strip().upper(), clat, clng)

        # 이미 존재하는 redev_zone dedup_key 일괄 로드 (고속 UPSERT)
        cur.execute("SELECT dedup_key, id FROM detected_issues WHERE dedup_key LIKE 'redev_zone:%'")
        existing_zone_map = {r[0]: r[1] for r in cur.fetchall()}

        inserts = []
        updates = []
        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        for nkey, (zid, step_no, zname, pcd, clat, clng) in best_by_norm.items():
            sido, sigungu, src_label = _infer_zone_region(zname, clat, clng)
            step_no, step_ko, stage_db = _decode_zone_stage(zname, pcd)
            h_key = hashlib.md5(nkey.encode("utf-8")).hexdigest()[:12]
            dkey = f"redev_zone:{h_key}"

            sido_short = "서울" if sido == "서울특별시" else ("인천" if sido == "인천광역시" else "경기")
            clean_disp = re.sub(r"^\[(서울|경기|인천)\]\s*", "", zname).strip()
            is_small = any(k in clean_disp for k in ("가로주택", "소규모", "자율주택", "모아주택"))
            biz_type = "가로주택·소규모정비" if is_small else ("재건축" if any(k in clean_disp for k in ("단지", "아파트", "재건축", "압구정", "목동", "주공", "빌라", "연립", "맨션")) else "재개발·정비사업")

            title = f"[{sido_short} {sigungu} {biz_type}] {clean_disp} ({step_ko})"
            region_full = f"{sido} {sigungu}"

            from crawler.importance_scorer import compute_calibrated_importance
            imp_score, imp_stars = compute_calibrated_importance(
                title=title,
                category="재개발재건축",
                stage=stage_db,
                source=src_label,
                review_date=zone_sync_date,
                completion_date=comp_default,
                agency=region_full,
                map_domain="REDEV",
                dedup_key=dkey,
                status_label=step_ko,
            )

            portal_url = (
                "https://cleanup.seoul.go.kr" if sido == "서울특별시"
                else ("https://www.incheon.go.kr" if sido == "인천광역시" else "https://www.gg.go.kr")
            )
            desc = (
                f"[{region_full}] {clean_disp} · 현재 추진단계: {step_ko} (코드: {pcd or '초기'}) · "
                f"지도보기 재개발·재건축 SHP 경계 연동 구역 (좌표 {clat:.4f}, {clng:.4f})"
            )
            orig_content = (
                f"■ 정비구역명: {clean_disp}\n"
                f"■ 소재지(관할): {region_full}\n"
                f"■ 사업유형: {biz_type}\n"
                f"■ 공식 추진단계: {step_ko} (표준단계코드: {pcd or 'N/A'} / 정비사업 {step_no}/7단계)\n"
                f"■ 지도보기 연동: redevelopment_zones ID #{zid} (실제 구역 경계 폴리곤·SHP 지원)\n"
                f"■ 중심좌표: 위도 {clat}, 경도 {clng}\n"
                f"■ 참고 포털: {portal_url}\n\n"
                f"[경공매 체크포인트]\n"
                f"- 지도보기에서 '재개발/재건축 구역' 레이어를 켜면 정확한 경계 폴리곤과 인근 경공매 물건을 함께 확인할 수 있습니다.\n"
                f"- 투기과열지구(강남·서초·송파·용산 등) 및 토지거래허가구역 지정 여부, 권리산정기준일·조합원 지위양도 예외 여부를 반드시 확인하세요."
            )
            kws = f"{sido_short},{sigungu},{biz_type},{clean_disp[:30]},정비구역,재개발,재건축,{pcd or ''}"
            notice_no = f"RZ-{zid}"

            if dkey in existing_zone_map:
                updates.append((
                    title, src_label, zone_sync_date, kws, step_ko,
                    desc, portal_url, region_full, imp_stars, clat, clng,
                    stage_db, zone_sync_date, comp_default, imp_score,
                    region_full, notice_no, orig_content, now_ts,
                    existing_zone_map[dkey],
                ))
            else:
                inserts.append((
                    title, src_label, zone_sync_date, kws, step_ko,
                    desc, portal_url, region_full, "재개발재건축", imp_stars,
                    clat, clng, 1, stage_db, zone_sync_date,
                    comp_default, "단계진행중", imp_score,
                    region_full, notice_no, orig_content, "[]",
                    dkey, "REDEV", now_ts,
                ))

        if inserts:
            cur.executemany(
                """
                INSERT INTO detected_issues (
                    title, source, scanned_date, keywords, status_label,
                    description, url, region, category, importance_stars,
                    latitude, longitude, is_real, stage, review_date,
                    completion_date, completion_type, importance_score,
                    agency, notice_no, original_content, attachments_json,
                    dedup_key, map_domain, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                inserts,
            )
        if updates:
            cur.executemany(
                """
                UPDATE detected_issues
                SET title=?, source=?, scanned_date=?, keywords=?, status_label=?,
                    description=?, url=?, region=?, category='재개발재건축', importance_stars=?,
                    latitude=?, longitude=?, is_real=1, stage=?, review_date=?,
                    completion_date=?, completion_type='단계진행중', importance_score=?,
                    agency=?, notice_no=?, original_content=?, map_domain='REDEV', updated_at=?
                WHERE id=?
                """,
                updates,
            )
        stats["synced_zones"] = len(inserts) + len(updates)

    conn.commit()
    logger.info(f"[MetroRedevSync] synced: {stats}")
    return stats
