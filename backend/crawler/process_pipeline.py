"""
4대 개발사업 분야별 표준 7단계 인허가 프로세스 파이프라인 및 현재 진행단계 자동 판정 엔진
- SOC (철도·광역도로): 상위계획 고시 → 예비타당성조사 → 기본계획 수립(전략환평) → 기본설계 → 실시설계(본환평) → 실시계획 승인·고시(토지수용권) → 용지보상 및 시공
- REDEV (재개발·재건축): 기본계획·안전진단 → 정비구역 지정·고시 → 추진위·조합설립 인가 → 통합심의·사업시행인가 → 종전자산평가·분양신청 → 관리처분계획 인가 → 착공·일반분양·준공
- HOUSING (공공택지·도시개발): 후보지 발굴·공람 → 지구지정·고시(전략환평) → 지구·개발계획 수립 → 환경·교통·재해영향평가 → 지구·실시계획 승인(토지수용권) → 토지보상·대토 → 부지조성 착공·분양
- INDUSTRIAL (산업단지): 투자의향·후보지 검토 → 지정신청·주민공람(전략환평) → 산단계획 승인·고시(통합승인·수용권) → 환경·교통영향평가 협의 → 토지보상·수용 → 부지·기반시설 착공 → 산업용지 분양·준공
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional


PROCESS_TRACKS: Dict[str, Dict[str, Any]] = {
    "SOC": {
        "track_key": "SOC",
        "track_name": "철도 · 광역도로 (SOC) 인허가 절차",
        "track_short": "철도·도로 SOC",
        "accent": "#38bdf8",
        "steps": [
            {
                "no": 1,
                "name": "상위계획 고시",
                "short": "상위계획",
                "signal": "국가철도망 구축계획 · 도로건설관리계획 고시",
                "parallel": "국토부·지자체 중장기 법정계획 반영",
                "invest_tip": "장기 개발 호재 포착 — 수혜 권역 선별 시점",
                "milestone": "",
            },
            {
                "no": 2,
                "name": "예비타당성조사",
                "short": "예타조사",
                "signal": "나라장터: 사전타당성·예타 대응 용역 / KDI PIMAC 예타",
                "parallel": "경제성(B/C)·정책성(AHP)·민자적격성 검증",
                "invest_tip": "예타 통과 여부가 사업 확정 1차 분수령",
                "milestone": "예타관문",
            },
            {
                "no": 3,
                "name": "기본계획 수립",
                "short": "기본계획",
                "signal": "나라장터: 기본계획 용역 + 전략환경영향평가 용역",
                "parallel": "★ 전략환경영향평가(초안·본안) 병행",
                "invest_tip": "개략 노선·예정역사·IC 윤곽 공개 — 역세권/IC 선점 구간",
                "milestone": "전략환평",
            },
            {
                "no": 4,
                "name": "기본설계",
                "short": "기본설계",
                "signal": "나라장터: 기본설계 용역",
                "parallel": "노선 선형·정거장·나들목 세부 위치 압축",
                "invest_tip": "예정역 출입구·교차로 구체화 — 핵심 반경 압축",
                "milestone": "",
            },
            {
                "no": 5,
                "name": "실시설계",
                "short": "실시설계",
                "signal": "나라장터: 실시설계 용역 + 환경영향평가 용역",
                "parallel": "★ 환경영향평가 본평가(초안·본안) + 교통·재해영향평가 병행",
                "invest_tip": "편입 필지 확정 직전 — 보상·잔여지 경매 핵심 분석 시점",
                "milestone": "본환경평가",
            },
            {
                "no": 6,
                "name": "실시계획 승인·고시",
                "short": "실시계획승인",
                "signal": "국토부·지자체 실시계획 승인·도로구역 결정 고시",
                "parallel": "★ 토지 수용권 발생 (사업인정 의제)",
                "invest_tip": "토지 수용권 공식 발생 — 공익사업 보상·대토 시나리오 가동",
                "milestone": "토지수용권",
            },
            {
                "no": 7,
                "name": "용지보상 및 시공",
                "short": "보상·시공",
                "signal": "나라장터: 공사 입찰 + 감리 용역 · 사후환경영향조사",
                "parallel": "감정평가·용지보상 협의 및 본공사 착공·개통",
                "invest_tip": "보상금 유입 및 착공 가시화 — 개통 수혜 본격 반영",
                "milestone": "착공·보상",
            },
        ],
    },
    "REDEV": {
        "track_key": "REDEV",
        "track_name": "재개발 · 재건축 정비사업 절차",
        "track_short": "재개발·재건축",
        "accent": "#fb923c",
        "steps": [
            {
                "no": 1,
                "name": "기본계획·안전진단",
                "short": "기본계획·진단",
                "signal": "정비기본계획 · 재건축진단 · 신속통합기획(모아타운) 후보지",
                "parallel": "노후도·주민동의율 충족 및 사전기획 착수",
                "invest_tip": "초기 저평가 구간 — 저가주택 취득세 중과배제·지분 분석",
                "milestone": "초기진입",
            },
            {
                "no": 2,
                "name": "정비구역 지정·고시",
                "short": "구역지정",
                "signal": "지자체 정비계획 수립·정비구역 지정 고시",
                "parallel": "★ 전략환경영향평가·도시계획위원회 심의 병행",
                "invest_tip": "권리산정기준일 확정 필수 확인 — 현금청산 리스크 점검",
                "milestone": "권리산정일",
            },
            {
                "no": 3,
                "name": "추진위·조합설립 인가",
                "short": "조합설립",
                "signal": "추진위원회 승인 · 조합설립인가 · 신탁/공공시행자 지정",
                "parallel": "조합 정관 확정 및 시공사 선정 착수",
                "invest_tip": "투기과열지구 조합원 지위양도 제한·경매 예외 조항 확인",
                "milestone": "조합설립",
            },
            {
                "no": 4,
                "name": "통합심의·사업시행인가",
                "short": "사업시행인가",
                "signal": "건축·교통·환경 통합심의 + 사업시행계획인가 고시",
                "parallel": "★ 환경영향평가 본평가(초안·본안) + 교육·재해영향평가 병행",
                "invest_tip": "용적률·세대수·기부채납 확정 — 사업성(비례율) 정밀 산출",
                "milestone": "본환경평가",
            },
            {
                "no": 5,
                "name": "종전자산평가·분양신청",
                "short": "분양신청",
                "signal": "종전자산 감정평가 · 조합원 평형 분양신청 공고",
                "parallel": "권리가액 산정 및 예상 추가분담금 통지",
                "invest_tip": "감정가·프리미엄·예상 분담금 기준 적정 낙찰가 산정",
                "milestone": "",
            },
            {
                "no": 6,
                "name": "관리처분계획 인가",
                "short": "관리처분인가",
                "signal": "관리처분계획 인가·고시 · 이주 및 철거 개시",
                "parallel": "★ 조합원 입주권 확정 · 주택멸실 및 명도 진행",
                "invest_tip": "사업 리스크 대부분 해소 — 입주권 취득·이주비 승계 점검",
                "milestone": "입주권확정",
            },
            {
                "no": 7,
                "name": "착공·일반분양·준공",
                "short": "착공·준공",
                "signal": "착공신고 · 일반분양 · 사후환경영향조사 · 준공/이전고시",
                "parallel": "본공사 시공 및 신축 아파트 입주",
                "invest_tip": "신축 시세 수렴 구간 — 입주 전후 잔금·세금 전략 확정",
                "milestone": "착공·입주",
            },
        ],
    },
    "HOUSING": {
        "track_key": "HOUSING",
        "track_name": "공공택지 · 도시개발사업 절차",
        "track_short": "택지·도시개발",
        "accent": "#34d399",
        "steps": [
            {
                "no": 1,
                "name": "후보지 발굴·공람",
                "short": "후보지·공람",
                "signal": "신규택지 후보지 발표 · 주민공람 · 토지거래허가구역 지정",
                "parallel": "개발행위허가 제한 및 기초조사 용역 착수",
                "invest_tip": "경매는 토지거래허가 예외 — 구역 인접지·보상 후보 선별",
                "milestone": "공람개시",
            },
            {
                "no": 2,
                "name": "지구지정·고시",
                "short": "지구지정",
                "signal": "공공주택지구·도시개발구역 지정 고시 + 전략환경영향평가",
                "parallel": "★ 전략환경영향평가(초안·본안) + 중앙도시계획위 심의",
                "invest_tip": "최종 지구 경계(SHP) 확정 — 구역 내·외 수혜 판별 시점",
                "milestone": "전략환평",
            },
            {
                "no": 3,
                "name": "지구·개발계획 수립",
                "short": "지구·개발계획",
                "signal": "나라장터: 조사설계·지구계획 용역 + 광역교통개선대책",
                "parallel": "토지이용계획(주거·상업·자족·공원) 및 광역교통망 배치",
                "invest_tip": "상업용지·신설역·자족용지 배치도 공개 — 입지 급지 결정",
                "milestone": "",
            },
            {
                "no": 4,
                "name": "환경·교통·재해영향평가",
                "short": "본환경평가",
                "signal": "EIASS: 환경영향평가 본평가 + 교통·재해·기후변화영향평가",
                "parallel": "★ 환경영향평가 본평가 협의 완료 (실시계획 승인 필수 관문)",
                "invest_tip": "실시계획 승인 임박 신호 — 세부 시설 경계 최종 조율",
                "milestone": "본환경평가",
            },
            {
                "no": 5,
                "name": "지구·실시계획 승인",
                "short": "실시계획승인",
                "signal": "지구계획·실시계획 인가 고시 (환지/수용방식 확정)",
                "parallel": "★ 토지 수용권 발생 (사업인정 고시 의제)",
                "invest_tip": "토지수용권 공식 발생 — 편입 토지 보상·환지 기준 확정",
                "milestone": "토지수용권",
            },
            {
                "no": 6,
                "name": "토지보상·대토",
                "short": "토지보상",
                "signal": "보상계획공고 · 지장물 조사 · 감정평가 · 협의/수용재결",
                "parallel": "협의양도인택지·대토보상·생활대책용지 선정",
                "invest_tip": "대규모 보상금 주변 유입 — 인접지 대체투자 수요 급증",
                "milestone": "토지보상",
            },
            {
                "no": 7,
                "name": "부지조성 착공·분양",
                "short": "착공·분양",
                "signal": "나라장터: 단지조성공사 입찰 + 감리 · 사후환경영향조사",
                "parallel": "부지조성 본공사 · 사전청약/본청약 · 준공",
                "invest_tip": "대규모 기반시설 착공 — 주변 기성시가지 시세 동반 상승",
                "milestone": "착공·분양",
            },
        ],
    },
    "INDUSTRIAL": {
        "track_key": "INDUSTRIAL",
        "track_name": "산업단지 지정 · 조성 절차",
        "track_short": "산업단지",
        "accent": "#a78bfa",
        "steps": [
            {
                "no": 1,
                "name": "투자의향·후보지 검토",
                "short": "후보지검토",
                "signal": "산단 투자의향서 제출 · 사전타당성·입지 검토 용역",
                "parallel": "수요조사 및 시·도 산업단지 지정계획 신청 준비",
                "invest_tip": "초기 저평가 배후 토지·주거지 모니터링 구간",
                "milestone": "",
            },
            {
                "no": 2,
                "name": "지정신청·주민공람",
                "short": "지정신청·공람",
                "signal": "산업단지 지정계획 반영 · 합동설명회 + 전략환경영향평가",
                "parallel": "★ 전략환경영향평가(초안·본안) + 산단계획 열람공고",
                "invest_tip": "산단 구역계 윤곽 공개 — 진입도로·배후 주거권역 포착",
                "milestone": "전략환평",
            },
            {
                "no": 3,
                "name": "산단계획 승인·고시",
                "short": "산단계획승인",
                "signal": "산단절차간소화 통합승인(구역지정+개발+실시계획 일괄 승인)",
                "parallel": "★ 토지 수용권 발생 (지정·실시 통합 고시)",
                "invest_tip": "토지수용권 공식 발생 + 앵커기업·배후 일자리 확정",
                "milestone": "토지수용권",
            },
            {
                "no": 4,
                "name": "환경·교통영향평가 협의",
                "short": "본환경평가",
                "signal": "EIASS: 환경영향평가 본평가 · 소규모환경영향평가 협의",
                "parallel": "★ 환경·교통·재해영향평가 협의 완료 (착공 조건 이행)",
                "invest_tip": "최종 사업조건 확정 — 보상 및 착공 임박 시그널",
                "milestone": "본환경평가",
            },
            {
                "no": 5,
                "name": "토지보상·수용",
                "short": "토지보상",
                "signal": "보상계획공고 · 감정평가 · 협의매수 · 수용재결",
                "parallel": "편입 토지·지장물 보상 완료 및 용지 확보",
                "invest_tip": "보상금 유입 및 인접 공장·창고·토지 대체 수요 발생",
                "milestone": "토지보상",
            },
            {
                "no": 6,
                "name": "부지·기반시설 착공",
                "short": "부지·기반착공",
                "signal": "나라장터: 부지조성·진입도로·용수·폐수처리장 공사 입찰 + 감리",
                "parallel": "국비 지원 진입도로·공업용수 인프라 동시 착공",
                "invest_tip": "진입도로 IC 및 인근 배후 주거(원룸·아파트) 임대수요 상승",
                "milestone": "착공·인프라",
            },
            {
                "no": 7,
                "name": "산업용지 분양·준공",
                "short": "분양·준공",
                "signal": "산업시설용지 분양 · 기업 입주 · 사후환경영향조사 · 준공",
                "parallel": "공장 가동 및 상주 고용인구 실유입",
                "invest_tip": "배후 상권·주거 실수요 안착 — 임대수익률 검증 시점",
                "milestone": "입주·준공",
            },
        ],
    },
}


def resolve_track_key(map_domain: str = "", category: str = "", title: str = "", description: str = "") -> str:
    """6대 도메인/카테고리/제목에서 4대 표준 절차 트랙(SOC / REDEV / HOUSING / INDUSTRIAL)을 결정합니다."""
    dom = (map_domain or "").upper().strip()
    if dom in ("RAIL", "RAILWAY", "ROAD"):
        return "SOC"
    if dom in ("REDEV", "REDEVELOPMENT"):
        return "REDEV"
    if dom == "INDUSTRIAL":
        return "INDUSTRIAL"
    if dom in ("PUBLIC_HOUSING", "URBAN_DEV"):
        return "HOUSING"

    cat = (category or "").strip()
    txt = f"{title or ''} {description or ''}"
    if any(k in cat for k in ("철도", "도로", "교통", "지하철")) or re.search(
        r"(철도|지하철|GTX|호선|고속도로|국도|국지도|지방도|광역도로|도로\s*개설|도로\s*확장|나들목|IC|교량|터널)",
        txt,
    ):
        return "SOC"
    if any(k in cat for k in ("재개발", "재건축", "정비")) or re.search(
        r"(재개발|재건축|정비구역|정비사업|재정비촉진|가로주택|모아타운|신속통합|소규모주택정비|리모델링)",
        txt,
    ):
        return "REDEV"
    if any(k in cat for k in ("산업단지", "산단", "물류")) or re.search(
        r"(산업단지|일반산단|국가산단|농공단지|첨단산단|테크노밸리|물류단지|물류센터|산단)",
        txt,
    ):
        return "INDUSTRIAL"
    return "HOUSING"


def _match_any(text: str, patterns: List[str]) -> Optional[str]:
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            return m.group(0)
    return None


def classify_process_step(
    map_domain: str = "",
    category: str = "",
    title: str = "",
    description: str = "",
    source: str = "",
    stage: str = "",
    original_excerpt: str = "",
) -> Dict[str, Any]:
    """
    공고의 분야·출처·제목·본문을 분석하여 4대 유형별 7단계 중 현재 진행단계와 전체 파이프라인 메타데이터를 반환합니다.
    """
    track_key = resolve_track_key(map_domain, category, title, description)
    track = PROCESS_TRACKS[track_key]
    steps = track["steps"]

    t_title = (title or "").strip()
    t_src = (source or "").strip()
    t_stage = (stage or "").strip()
    t_body = f"{description or ''} {original_excerpt or ''}"
    t_all = f"{t_title}\n{t_src}\n{t_body}"

    is_eiass_strategy = bool(re.search(r"(전략환경영향평가|사전환경성검토)", t_all))
    is_eiass_after = bool(re.search(r"사후환경영향조사", t_all))
    is_eiass_main = bool(
        re.search(r"(환경영향평가|소규모환경영향평가|기후변화영향평가)", t_all)
        and not is_eiass_strategy
        and not is_eiass_after
    )

    step_no: Optional[int] = None
    matched_reason = ""

    # ------------------------------------------------------------------
    # 1) 철도 · 광역도로 (SOC) 7단계 판정
    # ------------------------------------------------------------------
    if track_key == "SOC":
        # (A) 제목 우선 고신뢰 매칭
        if m := _match_any(t_title, [r"사후환경영향조사", r"용지보상", r"보상계획", r"토지보상", r"시공", r"착공", r"건설공사", r"노반공사", r"토목공사", r"확장공사", r"개설공사", r"궤도공사", r"전기공사", r"신호설비", r"통신설비", r"관급자재", r"나라장터\s*물품", r"건설사업관리", r"감리\s*용역", r"공사\s*입찰", r"준공"]):
            step_no, matched_reason = 7, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"실시계획\s*(변경)?\s*(승인|인가|고시)", r"도로구역\s*(변경)?\s*결정", r"사업인정", r"도시계획시설사업\s*실시계획"]):
            step_no, matched_reason = 6, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"실시설계", r"기본\s*및\s*실시설계", r"교통영향평가", r"재해영향평가"]):
            step_no, matched_reason = 5, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"기본설계"]):
            step_no, matched_reason = 4, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"기본계획", r"전략환경영향평가", r"사전환경성검토", r"노선계획", r"타당성조사\s*및\s*기본계획"]):
            step_no, matched_reason = 3, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"예비타당성", r"예타", r"사전타당성", r"민자적격성", r"적격성조사", r"타당성\s*재조사"]):
            step_no, matched_reason = 2, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"철도지하화\s*통합개발\s*종합계획", r"제\d차\s*철도지하화", r"국가철도망", r"5차\s*철도망", r"광역교통시행계획", r"국가도로망", r"도로건설관리계획", r"고속도로\s*건설계획", r"국도[·\s]*국지도", r"상위계획", r"도시철도망\s*구축계획", r"종합계획"]):
            step_no, matched_reason = 1, f"제목 시그널 '{m}'"
        elif "보도자료" in t_src:
            step_no, matched_reason = 1, "국토부·지자체 상위계획 보도자료"
        # (B) 출처/본문 EIASS · KDI · 나라장터 시그널 보조 매칭
        elif "KDI" in t_src.upper() or "PIMAC" in t_src.upper():
            step_no, matched_reason = 2, "KDI PIMAC 예비타당성조사 공고"
        elif is_eiass_after:
            step_no, matched_reason = 7, "EIASS 사후환경영향조사(시공·운영단계)"
        elif is_eiass_strategy:
            step_no, matched_reason = 3, "EIASS 전략환경영향평가(기본계획 병행)"
        elif is_eiass_main:
            step_no, matched_reason = 5, "EIASS 환경영향평가 본평가(실시설계 병행)"
        elif m := _match_any(t_body, [r"실시계획\s*(승인|인가|고시)", r"도로구역\s*결정"]):
            step_no, matched_reason = 6, f"본문 시그널 '{m}'"
        elif m := _match_any(t_body, [r"실시설계"]):
            step_no, matched_reason = 5, f"본문 시그널 '{m}'"
        elif m := _match_any(t_body, [r"기본설계"]):
            step_no, matched_reason = 4, f"본문 시그널 '{m}'"
        elif m := _match_any(t_body, [r"기본계획"]):
            step_no, matched_reason = 3, f"본문 시그널 '{m}'"
        elif m := _match_any(t_body, [r"예비타당성|사전타당성|예타"]):
            step_no, matched_reason = 2, f"본문 시그널 '{m}'"

    # ------------------------------------------------------------------
    # 2) 재개발 · 재건축 정비사업 7단계 판정
    # ------------------------------------------------------------------
    elif track_key == "REDEV":
        if m := _match_any(t_title, [r"사후환경영향조사", r"준공", r"이전고시", r"착공", r"일반분양", r"입주자모집"]):
            step_no, matched_reason = 7, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"관리처분", r"이주\s*개시", r"철거\s*공사"]):
            step_no, matched_reason = 6, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"분양신청", r"종전자산", r"감정평가"]):
            step_no, matched_reason = 5, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"사업시행계획", r"사업시행인가", r"사업시행\s*(변경)?\s*인가", r"통합심의", r"건축심의", r"도급계약"]):
            step_no, matched_reason = 4, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"조합설립", r"추진위원회", r"추진위", r"사업시행자\s*지정", r"공공시행자", r"지정개발자", r"신탁", r"시공사\s*선정"]):
            step_no, matched_reason = 3, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"정비구역\s*(변경)?\s*지정", r"특별정비구역", r"정비계획\s*(결정|변경|수립|입안)", r"재정비촉진계획", r"구역지정", r"지구지정"]):
            step_no, matched_reason = 2, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"정비기본계획", r"안전진단", r"재건축진단", r"신속통합기획", r"모아타운", r"후보지", r"예정구역", r"사전기획"]):
            step_no, matched_reason = 1, f"제목 시그널 '{m}'"
        elif m_cd := re.search(r"(PP\d{4}|FINISHED)", t_all, flags=re.IGNORECASE):
            from crawler.metro_redev_sync import PROPEL_CD_MAP
            cd_u = m_cd.group(1).upper()
            if cd_u in PROPEL_CD_MAP:
                step_no = PROPEL_CD_MAP[cd_u][0]
                matched_reason = f"공식 정비단계코드 '{cd_u}'"
        elif is_eiass_after:
            step_no, matched_reason = 7, "EIASS 사후환경영향조사(착공·시공단계)"
        elif is_eiass_main:
            step_no, matched_reason = 4, "EIASS 환경영향평가 본평가(사업시행인가 병행)"
        elif is_eiass_strategy:
            step_no, matched_reason = 2, "EIASS 전략환경영향평가(정비구역 지정 병행)"
        elif m := _match_any(t_body, [r"관리처분"]):
            step_no, matched_reason = 6, f"본문 시그널 '{m}'"
        elif m := _match_any(t_body, [r"사업시행(계획)?\s*인가|통합심의"]):
            step_no, matched_reason = 4, f"본문 시그널 '{m}'"
        elif m := _match_any(t_body, [r"조합설립|사업시행자\s*지정|시공사\s*선정"]):
            step_no, matched_reason = 3, f"본문 시그널 '{m}'"
        elif m := _match_any(t_body, [r"정비구역\s*지정|정비계획"]):
            step_no, matched_reason = 2, f"본문 시그널 '{m}'"

    # ------------------------------------------------------------------
    # 3) 산업단지 지정 · 조성 7단계 판정
    # ------------------------------------------------------------------
    elif track_key == "INDUSTRIAL":
        if m := _match_any(t_title, [r"사후환경영향조사", r"용지\s*분양", r"분양공고", r"입주\s*모집", r"준공"]):
            step_no, matched_reason = 7, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"조성공사", r"진입도로", r"공업용수", r"폐수처리", r"착공", r"시공", r"감리", r"공사\s*입찰", r"토목공사"]):
            step_no, matched_reason = 6, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"토지보상", r"보상계획", r"수용재결", r"감정평가", r"용지매수"]):
            step_no, matched_reason = 5, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"산업단지계획\s*(변경)?\s*승인", r"산단계획\s*(변경)?\s*승인", r"실시계획\s*(변경)?\s*(승인|인가)", r"지정\s*및\s*개발계획", r"승인\s*고시"]):
            step_no, matched_reason = 3, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"지정계획", r"지정신청", r"합동설명회", r"주민공람", r"열람공고"]):
            step_no, matched_reason = 2, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"투자의향", r"후보지", r"예비타당성", r"사전타당성", r"입지검토"]):
            step_no, matched_reason = 1, f"제목 시그널 '{m}'"
        elif is_eiass_after:
            step_no, matched_reason = 7, "EIASS 사후환경영향조사(조성·입주단계)"
        elif is_eiass_main:
            step_no, matched_reason = 4, "EIASS 환경영향평가 본평가 협의"
        elif is_eiass_strategy:
            step_no, matched_reason = 2, "EIASS 전략환경영향평가(지정신청·공람 병행)"
        elif m := _match_any(t_body, [r"산업단지계획\s*승인|실시계획\s*승인"]):
            step_no, matched_reason = 3, f"본문 시그널 '{m}'"

    # ------------------------------------------------------------------
    # 4) 공공택지 · 도시개발사업 7단계 판정
    # ------------------------------------------------------------------
    else:
        if m := _match_any(t_title, [r"사후환경영향조사", r"부지조성", r"단지조성", r"택지조성공사", r"조성공사", r"착공", r"감리", r"공사\s*입찰", r"사전청약", r"준공"]):
            step_no, matched_reason = 7, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"토지보상", r"보상계획", r"대토보상", r"수용재결", r"지장물", r"감정평가"]):
            step_no, matched_reason = 6, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"실시계획\s*(변경)?\s*(승인|인가|고시)", r"지구계획\s*(변경)?\s*승인", r"환지계획", r"사업인정"]):
            step_no, matched_reason = 5, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"교통영향평가", r"재해영향평가", r"기후변화영향평가"]):
            step_no, matched_reason = 4, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"개발계획", r"지구계획\s*수립", r"토지이용계획", r"광역교통개선대책", r"조사설계", r"기본설계"]):
            step_no, matched_reason = 3, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"지구지정", r"구역지정", r"공공주택지구\s*지정", r"도시개발구역\s*지정", r"전략환경영향평가"]):
            step_no, matched_reason = 2, f"제목 시그널 '{m}'"
        elif m := _match_any(t_title, [r"후보지", r"주민공람", r"공람공고", r"열람공고", r"예비타당성", r"타당성"]):
            step_no, matched_reason = 1, f"제목 시그널 '{m}'"
        elif is_eiass_after:
            step_no, matched_reason = 7, "EIASS 사후환경영향조사(부지조성·운영단계)"
        elif is_eiass_main:
            step_no, matched_reason = 4, "EIASS 환경영향평가 본평가 협의"
        elif is_eiass_strategy:
            step_no, matched_reason = 2, "EIASS 전략환경영향평가(지구지정 병행)"
        elif m := _match_any(t_body, [r"실시계획\s*(승인|인가)|지구계획\s*승인"]):
            step_no, matched_reason = 5, f"본문 시그널 '{m}'"
        elif m := _match_any(t_body, [r"개발계획|지구계획"]):
            step_no, matched_reason = 3, f"본문 시그널 '{m}'"
        elif m := _match_any(t_body, [r"지구지정|구역지정"]):
            step_no, matched_reason = 2, f"본문 시그널 '{m}'"

    # ------------------------------------------------------------------
    # Fallback: 기존 6단계 stage 필드 기반 안전 매핑
    # ------------------------------------------------------------------
    if step_no is None:
        if "1단계" in t_stage:
            step_no = 2 if track_key == "SOC" else 1
        elif "2단계" in t_stage:
            step_no = 3 if track_key == "SOC" else 2
        elif "3단계" in t_stage:
            step_no = 3
        elif "4단계" in t_stage:
            step_no = 5 if track_key == "SOC" else 4
        elif "5단계" in t_stage:
            step_no = 6 if track_key == "SOC" else (5 if track_key == "HOUSING" else (3 if track_key == "INDUSTRIAL" else 4))
        elif "6단계" in t_stage:
            step_no = 7
        else:
            step_no = 3
        matched_reason = f"단계 기본분류({t_stage or '검토중'})"

    step_no = max(1, min(len(steps), int(step_no)))
    cur_step = steps[step_no - 1]
    next_step = steps[step_no] if step_no < len(steps) else None
    progress_pct = round((step_no / len(steps)) * 100)

    return {
        "track_key": track["track_key"],
        "track_name": track["track_name"],
        "track_short": track["track_short"],
        "accent": track["accent"],
        "current_step": step_no,
        "total_steps": len(steps),
        "progress_pct": progress_pct,
        "current_name": cur_step["name"],
        "current_short": cur_step["short"],
        "current_signal": cur_step["signal"],
        "current_parallel": cur_step["parallel"],
        "current_invest_tip": cur_step["invest_tip"],
        "current_milestone": cur_step["milestone"],
        "next_step_name": next_step["name"] if next_step else "사업 완료·준공",
        "matched_reason": matched_reason,
        "steps": [
            {
                "no": s["no"],
                "name": s["name"],
                "short": s["short"],
                "signal": s["signal"],
                "parallel": s["parallel"],
                "invest_tip": s["invest_tip"],
                "milestone": s["milestone"],
                "status": "done" if s["no"] < step_no else ("current" if s["no"] == step_no else "upcoming"),
            }
            for s in steps
        ],
    }
