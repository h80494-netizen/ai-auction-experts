# -*- coding: utf-8 -*-
"""
이슈보기(detected_issues) 통합 중요도 점수(0~100) 및 5단계 별점(★1~★5) 정밀 채점 엔진

핵심 원칙:
1. 국토교통부 공식 상위계획·고시·국가계획 자료(제5차 철도망, 도로망 확충계획, 국가상위계획,
   국토부·지방국토관리청·대광위 6대 핵심 본사업) → ★5 (93~100점)
2. 보도자료·언론 RSS 인용자료(PRESS::*, source/title에 '보도자료', 정책브리핑/지자체 보도자료 등)
   → 인용자료이므로 절대 ★5 불가! 최대 ★4 (86점 상한)
3. 비핵심 OTHER 도메인, 소규모환경영향평가, 사후환경영향조사, 부대·유지보수 공사
   → 절대 ★5 불가! (최대 ★3, 대부분 ★1~★2)
4. ★5는 전체 공고 중 국토부 공식 계획·KDI 6대 핵심 SOC 예타·초대형 국책/광역 본사업 등
   상위 약 1.5~2.5% 수준으로 정예화하여 변별력을 극대화.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Optional, Tuple

CORE_6_DOMAINS = frozenset({
    "ROAD",
    "RAIL",
    "REDEV",
    "INDUSTRIAL",
    "PUBLIC_HOUSING",
    "URBAN_DEV",
})

# 보도자료 / 언론 인용 URL 패턴
_PRESS_URL_PATTERNS = (
    "news.google.com",
    "korea.kr/briefing/pressrelease",
    "gnews.gg.go.kr",
    "news.seoul.go.kr",
    "incheon.go.kr/ic010205",
    "news.naver.com",
    "n.news.naver.com",
)

# 부대공사 · 소규모 · 단순 유지보수 · 비부동산 시설 제외 키워드 (★5 절대 불가)
_MINOR_OR_AUX_KEYWORDS = (
    "배수지", "송전선로", "임시이설", "지중화", "변전소", "개폐소",
    "진입도로", "농어촌도로", "군도", "면도", "리도", "임도", "마을안길",
    "확포장", "선형개량", "위험도로", "병목지점", "교차로 개선", "포장보수", "교량보수", "교량개축",
    "관로", "하수관로", "상수도", "정수장", "하수처리", "폐수처리", "소각처리", "매립장", "폐기물",
    "하천정비", "하천환경정비", "하천기본계획", "소하천", "재해예방", "방재", "사방", "저수지",
    "방음벽", "보도설치", "자전거도로", "산책로", "탐방로", "둘레길", "등산로",
    "가로주택", "소규모재건축", "소규모재개발", "자율주택", "모아주택", "빈집정비",
    "경미한 변경", "변경(경미)", "단순변경", "기간연장", "보완설계", "안전진단 용역",
    "휴양단지", "관광휴양", "야영장", "캠핑장", "글램핑", "펜션", "수목원", "자연휴양림",
    "태양광", "풍력", "발전소", "ESS", "축사", "돈사", "계사", "우사", "양어장",
    "단독주택 신축", "근린생활시설", "창고시설", "일반창고", "골프장", "묘지", "납골당", "봉안당",
    "채석", "토석채취", "골재", "광산", "경찰서", "소방서", "우체국", "교도소", "간부숙소", "벨로드롬",
    "폴리텍대학", "캠퍼스", "감염병", "자연유산원", "행정공통시스템",
    "통근버스", "임차용역", "졸음쉼터", "제연설비", "시설물 유지", "안전점검", "정밀안전진단",
    "공사비 추정 연구", "질의사항", "답변 공고", "복합화력", "발전사업", "집단에너지", "에너지개발",
    "경미한 주변 환경", "수산식품클러스터",
)

# 최하위(★1) 강등 트리거 키워드 (OTHER/소규모/사후와 결합 시 ★1)
_LOW_NOISE_KEYWORDS = (
    "농어촌", "태양광", "풍력", "축사", "돈사", "계사", "우사", "양어장",
    "야영장", "캠핑장", "글램핑", "관광휴양", "휴양림", "골프장", "묘지", "봉안당",
    "채석", "토석채취", "골재", "소하천", "하천정비", "하천기본계획", "저수지",
    "배수지", "송전선로", "하수처리", "정수장", "폐기물", "소각", "임도", "마을안길",
    "진입도로", "확포장", "경미한 변경", "창고", "근린생활", "리모델링", "보수공사",
    "5도2촌", "충전소",
)

# 국책 · 광역 초대형 플래그십 키워드 (6대 핵심 본사업에서 ★5 자격 부여)
_FLAGSHIP_DEV_KEYWORDS = (
    "GTX", "수도권광역급행철도", "광역철도", "도시철도", "철도지하화", "국가철도망",
    "복선전철", "신분당선", "신안산선", "위례신사", "월곶판교", "월판선", "인덕원",
    "동북선", "서부선", "대장홍대선", "고양은평선", "강동하남남양주선", "송파하남선", "수서광주선",
    "고속도로", "고속국도", "지하고속도로", "순환고속도로", "민자고속도로",
    "국가산업단지", "국가첨단산업단지", "첨단산업단지", "첨단시스템반도체", "반도체 클러스터",
    "용인반도체", "국가첨단전략산업",
    "3기 신도시", "공공주택지구", "신도시", "공공택지지구",
    "노후계획도시", "선도지구", "재정비촉진지구", "신속통합기획", "신통기획", "복합환승센터",
)

# 주요 중대형 키워드 (★4 승격 기여)
_MAJOR_DEV_KEYWORDS = (
    "일반산업단지", "도시첨단산업단지", "산업단지", "테크노밸리", "경제자유구역",
    "도시개발구역", "도시개발사업", "택지개발", "지구단위계획", "역세권",
    "재개발", "재건축", "정비구역", "정비계획", "사업시행인가", "관리처분인가",
    "국도", "국지도", "국대도", "광역도로", "우회도로", "나들목", "IC", "JCT",
    "예비타당성", "타당성재조사", "전략환경영향평가", "실시계획", "보상계획", "사업인정",
    "공공기관 이전", "공공기관 2차", "지방이전", "혁신도시", "신공항", "행정수도", "기회발전특구",
)

# 수도권 초핵심 정비사업 입지 키워드 (redev_zone에서 ★4 상위 선별)
_PRIME_REDEV_KEYWORDS = (
    "압구정", "목동", "여의도", "성수", "한남", "노량진", "잠실", "반포", "대치", "개포",
    "은마", "서초", "강남", "용산", "흑석", "둔촌", "가양", "방배", "신반포", "청담",
    "분당", "일산", "평촌", "산본", "중동", "과천", "광명뉴타운", "구리", "성남", "수지",
    "송도", "청라", "부평", "검단", "재정비촉진", "신통기획", "선도지구",
)

# 국토부 소속 공식 기관 판별 키워드
_MOLIT_AGENCY_KEYWORDS = (
    "국토교통부", "국토부", "지방국토관리청", "대도시권광역교통위원회", "대광위",
    "행정중심복합도시건설청", "행복청", "새만금개발청",
)

# 국가 SOC 공기업 (전략/본환경영향평가 6대 핵심 본사업 가산)
_NATIONAL_CORP_KEYWORDS = (
    "국가철도공단", "한국도로공사", "한국토지주택공사", "LH", "한국철도공사", "KORAIL",
    "서울주택도시공사", "SH", "경기주택도시공사", "GH", "인천도시공사", "iH",
    "한국부동산원", "주택도시보증공사", "HUG", "한국산업단지공단",
)


def is_press_release_citation(
    source: str = "",
    title: str = "",
    dedup_key: str = "",
    status_label: str = "",
    url: str = "",
) -> bool:
    """보도자료·언론 RSS 등 인용자료 여부 판별 (True이면 절대 ★5 금지)"""
    dk = str(dedup_key or "").strip()
    # 국토부 확정 국가상위계획 마스터 레코드(MASTER_PLAN::*)는 공식 국가계획 자료로 취급
    if dk.startswith(("MASTER_PLAN::", "RAIL_PLAN::", "ROAD_PLAN::")):
        return False
    if dk.startswith("PRESS::"):
        return True

    src = str(source or "")
    ttl = str(title or "")
    st = str(status_label or "")
    u = str(url or "").lower()

    if "보도자료" in src or ttl.startswith("[보도자료") or "보도자료" in st:
        return True
    if any(p in u for p in _PRESS_URL_PATTERNS):
        return True
    return False


def is_molit_official_material(
    source: str = "",
    agency: str = "",
    title: str = "",
    dedup_key: str = "",
    map_domain: str = "",
    is_press: bool = False,
) -> bool:
    """국토교통부 공식 계획·고시·국가계획 자료 여부 판별"""
    if is_press:
        return False

    dk = str(dedup_key or "").strip()
    src = str(source or "")
    ag = str(agency or "")
    dom = str(map_domain or "").upper()

    # 1) 국토부 국가철도망 / 도로망 / 국가상위계획 마스터 자료 → 무조건 국토부 공식 자료
    if dk.startswith(("RAIL_PLAN::", "ROAD_PLAN::", "MASTER_PLAN::")):
        return True
    if src.startswith("국토부 ·") or src.startswith("국토교통부 ·"):
        return True

    # 2) EIASS·고시공고 중 국토교통부/지방국토관리청/대광위 주관 6대 핵심 본사업 (단, 나라장터 일반용역·소규모·사후 제외)
    if any(k in ag or k in src for k in _MOLIT_AGENCY_KEYWORDS):
        if "소규모" in src or "사후" in src:
            return False
        if "나라장터" in src or "G2B" in src:
            # 나라장터 발주 건은 실제 대형 노선/지구 타당성·기본계획·설계 본사업만 국토부 본사업 인정
            if not any(w in str(title or "") for w in ("고속도로", "광역철도", "도시철도", "복선전철", "철도지하화", "공공주택지구", "국가산업단지 조성", "국가첨단")):
                return False
        if dom in CORE_6_DOMAINS or any(k in str(title or "") for k in _FLAGSHIP_DEV_KEYWORDS):
            return True

    return False


def _infer_domain_fallback(map_domain: str, category: str, title: str) -> str:
    dom = str(map_domain or "").strip().upper()
    if dom in CORE_6_DOMAINS or dom == "OTHER":
        return dom
    cat = str(category or "")
    ttl = str(title or "")
    if "철도" in cat or "지하철" in cat or any(w in ttl for w in ("GTX", "철도", "지하철", "트램", "전철")):
        return "RAIL"
    if "도로" in cat or any(w in ttl for w in ("고속도로", "국도", "국지도", "광역도로", "나들목")):
        return "ROAD"
    if "재개발" in cat or "재건축" in cat or any(w in ttl for w in ("재개발", "재건축", "정비구역", "가로주택")):
        return "REDEV"
    if "산업단지" in cat or "산단" in ttl or "산업단지" in ttl:
        return "INDUSTRIAL"
    if "공공주택" in ttl or "신도시" in ttl or "공공택지" in ttl:
        return "PUBLIC_HOUSING"
    if "택지" in cat or "도시개발" in cat or "도시개발" in ttl:
        return "URBAN_DEV"
    return "OTHER"


def _score_to_stars(score: int, max_stars: int = 5) -> int:
    """5단계 점수 구간 매핑 (★5: 92+, ★4: 78~91, ★3: 62~77, ★2: 44~61, ★1: ~43)"""
    if score >= 92:
        st = 5
    elif score >= 78:
        st = 4
    elif score >= 62:
        st = 3
    elif score >= 44:
        st = 2
    else:
        st = 1
    return max(1, min(max_stars, st))


def compute_calibrated_importance(
    title: str,
    category: str = "",
    stage: str = "",
    source: str = "",
    review_date: str = "",
    completion_date: str = "",
    completion_type: str = "",
    agency: str = "",
    map_domain: str = "",
    dedup_key: str = "",
    status_label: str = "",
    description: str = "",
    url: str = "",
    process_step: Optional[int] = None,
) -> Tuple[int, int]:
    """
    모든 크롤러·동기화 모듈·백필 스크립트가 공통 호출하는 통합 중요도 채점 함수.
    Returns: (importance_score: int [20..100], importance_stars: int [1..5])
    """
    ttl = str(title or "").strip()
    src = str(source or "").strip()
    ag = str(agency or "").strip()
    dk = str(dedup_key or "").strip()
    desc = str(description or "").strip()
    st_label = str(status_label or "").strip()
    dom = _infer_domain_fallback(map_domain, category, ttl)
    hay = f"{ttl} {desc[:200]}"

    is_press = is_press_release_citation(
        source=src, title=ttl, dedup_key=dk, status_label=st_label, url=url
    )
    is_molit = is_molit_official_material(
        source=src, agency=ag, title=ttl, dedup_key=dk, map_domain=dom, is_press=is_press
    )

    is_small_eia = ("소규모환경영향평가" in src) or ("소규모" in ttl and "환경영향" in src)
    is_post_eia = ("사후환경영향조사" in src)
    is_strategic_eia = ("전략환경영향평가" in src)
    is_full_eia = ("· 환경영향평가" in src) or (src == "환경영향평가정보지원시스템 (EIASS)")
    is_climate_eia = ("기후변화영향평가" in src)
    is_kdi = ("KDI" in src) or ("PIMAC" in src) or ("KDI" in ag) or ("PIMAC" in ag)
    is_g2b = ("나라장터" in src) or ("G2B" in src)
    is_redev_master = dk.startswith("redev_master_proj:")
    is_redev_zone = dk.startswith("redev_zone:") or ("정비사업(정보몽땅)" in src) or ("정비구역(도시정비)" in src)
    is_local_gosi = ("고시·공고" in src) or ("입찰·용역" in src)
    is_public_corp = dk.startswith("PUBCORP::") or src.startswith("공공기관 ·")

    has_minor_aux = any(k in ttl for k in _MINOR_OR_AUX_KEYWORDS)
    has_low_noise = any(k in ttl for k in _LOW_NOISE_KEYWORDS)
    flagship_hits = sum(1 for k in _FLAGSHIP_DEV_KEYWORDS if k in hay)
    major_hits = sum(1 for k in _MAJOR_DEV_KEYWORDS if k in hay)

    # =========================================================================
    # 트랙 1: 보도자료 · 언론 RSS 인용자료 (★5 절대 금지, 최대 ★4 / 86점 상한)
    # =========================================================================
    if is_press:
        score = 58
        if dom in CORE_6_DOMAINS:
            score += 8
        if any(k in ag or k in src for k in _MOLIT_AGENCY_KEYWORDS):
            score += 8  # 국토부 정책브리핑·국토부 관련 보도는 ★4 상위까지 허용
        elif any(k in ag or k in src for k in ("서울", "경기", "인천", "수도권")):
            score += 5
        else:
            score += 3

        if flagship_hits >= 1:
            score += min(10, 6 + flagship_hits * 2)
        elif major_hits >= 1:
            score += min(6, major_hits * 3)

        if any(w in ttl for w in ("확정", "고시", "예타 통과", "착공", "지구지정", "선도지구", "종합계획", "구축계획")):
            score += 4
        if has_minor_aux or has_low_noise:
            score -= 16
        if dom == "OTHER":
            score = min(score, 60)

        score = max(32, min(86, int(score)))
        return score, _score_to_stars(score, max_stars=4)

    # =========================================================================
    # 트랙 2: 국토부 공식 계획·고시·국가상위계획 자료 (★5 확정, 93~100점)
    # =========================================================================
    is_curated_molit_master = dk.startswith(("MASTER_PLAN::", "RAIL_PLAN::", "ROAD_PLAN::"))
    if is_curated_molit_master or (is_molit and not has_minor_aux):
        if dk.startswith("MASTER_PLAN::"):
            score = 99 if ("MASTER" in dk or "LEAD" in dk) else 96
        elif dk.startswith("RAIL_PLAN::"):
            if any(w in hay for w in ("GTX", "착공", "실시", "예타", "제5차", "신설", "복복선", "지하화")):
                score = 97
            else:
                score = 94
        elif dk.startswith("ROAD_PLAN::"):
            if any(w in hay for w in ("고속도로", "고속국도", "지하화", "신설", "제3차", "착공", "예타")):
                score = 96
            else:
                score = 93
        else:
            # 국토교통부/지방국토관리청/대광위 주관 6대 핵심 본사업
            score = 94 if (flagship_hits >= 1 or is_strategic_eia or is_full_eia) else 92
        return min(100, int(score)), 5

    # =========================================================================
    # 트랙 3: KDI PIMAC 예비타당성조사 · 타당성재조사
    # =========================================================================
    if is_kdi:
        if dom in CORE_6_DOMAINS and not has_minor_aux:
            score = 95 if (flagship_hits >= 1 or dom in ("RAIL", "ROAD", "PUBLIC_HOUSING")) else 92
            return score, 5
        # 경찰서·병원·정수장·하천·대학BTL 등 비부동산(OTHER) KDI 사업은 ★2~★3
        if has_minor_aux or has_low_noise:
            return 52, 2
        return 66, 3

    # =========================================================================
    # 트랙 4: 수도권 핵심 정비사업 트래커 (redev_master_proj: 20대 대표 사업)
    # =========================================================================
    if is_redev_master:
        # 계획 세대수 추출 (2,500세대 이상 또는 선도지구/신통기획/1기신도시/압구정/목동/여의도/성수/한남 핵심은 ★5)
        m_hh = re.search(r"([\d,]+)\s*세대", desc)
        hh = int(m_hh.group(1).replace(",", "")) if m_hh else 0
        is_super_redev = (
            hh >= 2500
            or any(k in ttl for k in ("압구정", "목동", "여의도", "성수", "한남", "노량진", "분당", "일산", "평촌", "산본", "중동", "선도지구", "은마", "잠실"))
        )
        if is_super_redev:
            score = 94 if hh >= 4000 else 92
            return score, 5
        return 86, 4

    # =========================================================================
    # 트랙 5: 수도권 정비구역 DB 동기화 (redev_zone: 약 4,450건)
    # =========================================================================
    if is_redev_zone:
        is_small_redev = any(k in ttl for k in ("가로주택", "소규모", "자율주택", "모아주택"))
        is_prime = any(k in ttl for k in _PRIME_REDEV_KEYWORDS)
        is_late_stage = any(k in ttl or k in st_label for k in ("사업시행", "관리처분", "착공", "이주", "분양"))
        is_mid_stage = any(k in ttl or k in st_label for k in ("조합설립", "구역지정", "추진위원회", "정비계획"))

        if is_small_redev:
            score = 56 if is_late_stage else 48
            return score, _score_to_stars(score, max_stars=3)

        score = 64
        if is_prime:
            score += 12
        if is_late_stage:
            score += 10
        elif is_mid_stage:
            score += 5
        if "서울" in ttl or "서울" in src:
            score += 3
        score = max(48, min(88, score))
        # 일반 정비구역은 최대 ★4 (★5는 대표 트래커/국토부 선도지구만 허용)
        return score, _score_to_stars(score, max_stars=4)

    # =========================================================================
    # 트랙 5-B: 공공기관 직접 공식 공고 (LH·SH·GH·iH·한국부동산원·HUG)
    # =========================================================================
    if is_public_corp:
        # 3기 신도시 공공분양 본청약 / 대규모 토지보상·감정평가 / 국가·첨단산단 공급 → ★4~★5
        is_3gi_supply = any(k in ttl for k in ("고양창릉", "하남교산", "남양주왕숙", "부천대장", "인천계양", "광명시흥", "과천지식", "3기 신도시"))
        is_major_bosang_or_sandan = any(k in ttl for k in ("토지보상", "보상계획", "감정평가", "산업단지", "산업공단", "국가산단", "GTX", "고속도로"))
        is_public_sale = any(k in ttl for k in ("공공분양", "본청약", "지분적립형", "신혼희망타운", "민간참여 공공주택", "주거재생혁신지구"))
        is_general_rental = any(k in ttl for k in ("매입임대", "전세임대", "행복주택", "국민임대", "영구임대", "든든전세", "오피스텔", "상가", "무순위", "잔지", "수의계약"))

        if is_3gi_supply and is_public_sale:
            return 93, 5
        if is_major_bosang_or_sandan and any(k in ttl for k in ("GTX", "수도권광역급행철도", "국가산업단지", "고속도로", "고양창릉", "하남교산", "남양주왕숙", "용인")):
            return 92, 5
        if is_public_sale or is_major_bosang_or_sandan or any(k in ttl for k in ("장기전세", "미리내집", "지식산업센터", "주택공급", "민간임대")):
            score = 84 if not is_general_rental else 74
            return score, _score_to_stars(score, max_stars=4)
        if is_general_rental:
            score = 68
            return score, _score_to_stars(score, max_stars=3)
        score = 72
        return score, _score_to_stars(score, max_stars=4)

    # =========================================================================
    # 트랙 6: EIASS · 나라장터 · 지자체 고시·공고 (일반 정밀 채점)
    # =========================================================================
    # 6-A) 소규모환경영향평가 / 사후환경영향조사 — 절대 ★5 금지 (상한 ★3)
    if is_small_eia:
        if dom not in CORE_6_DOMAINS:
            if has_low_noise or has_minor_aux:
                return 34, 1
            return 48, 2
        # 6대 핵심 도메인이더라도 소규모환경영향평가는 부대공사 여부 확인
        if has_minor_aux or has_low_noise:
            return 50, 2
        score = 66 if (flagship_hits >= 1 or major_hits >= 1) else 58
        return score, _score_to_stars(score, max_stars=3)

    if is_post_eia:
        # 이미 착공/준공 이후 사후 모니터링
        if dom not in CORE_6_DOMAINS:
            if has_low_noise or has_minor_aux:
                return 36, 1
            return 48, 2
        if has_minor_aux or has_low_noise:
            return 50, 2
        score = 68 if flagship_hits >= 1 else 58
        return score, _score_to_stars(score, max_stars=3)

    # 6-B) 비핵심 OTHER 도메인 — 절대 ★5/★4 금지 (최대 ★3)
    if dom not in CORE_6_DOMAINS:
        if has_low_noise or has_minor_aux:
            return 38, 1
        score = 64 if (is_strategic_eia or is_full_eia) else 54
        return score, _score_to_stars(score, max_stars=3)

    # 6-C) 6대 핵심 개발 도메인 본사업 (전략환평 / 본환평 / 기후환평 / 나라장터 / 지자체 고시·공고)
    score = 58

    # 출처·절차 권위도
    if is_strategic_eia or is_full_eia:
        score += 14
    elif is_climate_eia:
        score += 10
    elif is_local_gosi:
        score += 10
    elif is_g2b:
        score += 8
    else:
        score += 6

    # 국가 공기업/광역지자체 가산
    if any(k in ag for k in _NATIONAL_CORP_KEYWORDS):
        score += 6
    elif any(k in ag or k in src for k in ("서울특별시", "경기도", "인천광역시", "부산광역시", "대구광역시", "대전광역시", "광주광역시", "세종")):
        score += 3

    # 도메인 기반 가중치
    if dom in ("RAIL", "ROAD", "PUBLIC_HOUSING"):
        score += 5
    elif dom in ("INDUSTRIAL", "REDEV", "URBAN_DEV"):
        score += 4

    # 사업 규모·핵심성 키워드
    if flagship_hits >= 2:
        score += 14
    elif flagship_hits == 1:
        # 전략환경영향평가 / 본환경영향평가의 초대형 국가·광역 본사업(고속도로·공공주택지구·국가산단·광역/도시철도)은 ★5 도달 허용
        if (is_strategic_eia or is_full_eia) and dom in ("RAIL", "ROAD", "PUBLIC_HOUSING", "INDUSTRIAL"):
            score += 12
        else:
            score += 9
    elif major_hits >= 2:
        score += 6
    elif major_hits == 1:
        score += 3

    # 행정단계 가중치
    if stage in ("2단계_타당성환경", "4단계_설계보상", "5단계_사업승인고시"):
        score += 3
    elif stage == "3단계_입안열람":
        score += 2

    # 최신성 미세 조정 (과거 오래된 일반 공고는 약간 감점)
    today = datetime.now().date()
    try:
        if review_date and len(review_date) >= 10:
            r_dt = datetime.strptime(review_date[:10], "%Y-%m-%d").date()
            age = (today - r_dt).days
            if age <= 30:
                score += 2
            elif age > 540:
                score -= 6
            elif age > 365:
                score -= 3
    except Exception:
        pass

    # 부대공사/유지보수 감점 및 상한 제한
    if has_minor_aux or has_low_noise:
        score = min(score - 16, 68)
        score = max(36, score)
        return score, _score_to_stars(score, max_stars=3)

    # ★5 최종 관문: 국토부·KDI가 아닌 일반 본사업은 반드시 플래그십 대형 키워드 + 전략/본환경영향평가(또는 핵심 지정고시/국가공기업 본사업)를 충족해야 ★5 허용!
    can_be_star5 = (
        flagship_hits >= 1
        and (
            is_strategic_eia
            or is_full_eia
            or (is_local_gosi and any(w in ttl for w in ("정비구역 지정", "재정비촉진", "신통기획", "선도지구", "공공주택지구", "도시철도", "광역철도", "고속도로")))
            or (is_g2b and any(k in ag for k in _NATIONAL_CORP_KEYWORDS) and any(w in ttl for w in ("기본계획", "기본설계", "실시설계", "타당성", "노선")))
        )
    )
    if not can_be_star5:
        score = min(score, 89)
        max_st = 4
    else:
        max_st = 5

    score = max(25, min(97, int(score)))
    return score, _score_to_stars(score, max_stars=max_st)


def get_star_tier_meta(stars: int) -> dict:
    """별점(1~5)별 한글 등급 라벨 및 배지 메타데이터"""
    s = max(1, min(5, int(stars or 3)))
    return {
        5: {"stars": 5, "label": "최핵심·국토부", "color": "#f59e0b"},
        4: {"stars": 4, "label": "주요 개발", "color": "#38bdf8"},
        3: {"stars": 3, "label": "일반 개발", "color": "#a78bfa"},
        2: {"stars": 2, "label": "소규모·보조", "color": "#94a3b8"},
        1: {"stars": 1, "label": "단순 참고", "color": "#64748b"},
    }[s]
