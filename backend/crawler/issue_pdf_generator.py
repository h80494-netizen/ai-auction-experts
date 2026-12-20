# -*- coding: utf-8 -*-
"""
주제별(도로·철도·택지개발·산업단지·재개발재건축)·지역별·기간별(당일/최근1주일/한달)
고품질 정식 A4 벡터 PDF 보고서 생성 엔진 (Playwright Chromium + 나눔 한글 폰트)

각 사업(안건)별 7대 핵심 심층 항목 자동 수록:
  1. 사업내용 (원문 기반 사업 개요·소재지·시행자·기관)
  2. 사업규모 (원문에서 연장 km / 면적 ㎡·만㎡ / 세대수 / 총사업비 자동 추출)
  3. 완공시기 (원문 사업기간·준공예정 추출 + 단계별 표준 잔여공정 산출)
  4. 진행절차 (주제별 법정 표준 인허가·사업추진 절차 로드맵)
  5. 현재 진행단계 (시각적 단계 바 + 검토일자·완료일자·D-Day)
  6. 사업리스크 (주제·단계별 핵심 인허가·보상·규제·재무 리스크)
  7. 입지영향 (수혜 반경·지가/시세 파급·경공매 입찰 연계 전략)
"""
import os
import re
import html
import json
import sqlite3
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from crawler.early_detection_crawler import (
    DB_PATH,
    STAGE_META,
    VALID_CATEGORIES,
    fetch_live_original_content,
)
from crawler.issue_scanner import get_all_issues

logger = logging.getLogger(__name__)

# 주제별 별칭 매핑 (사용자 입력 편의)
TOPIC_ALIAS_MAP = {
    "all": "all",
    "전체": "all",
    "도로": "도로·IC",
    "도로·IC": "도로·IC",
    "철도": "철도·광역교통",
    "철도·광역교통": "철도·광역교통",
    "택지": "택지·도시개발",
    "택지개발": "택지·도시개발",
    "택지·도시개발": "택지·도시개발",
    "산업단지": "산업단지",
    "산단": "산업단지",
    "재개발": "재개발·재건축",
    "재건축": "재개발·재건축",
    "재개발재건축": "재개발·재건축",
    "재개발·재건축": "재개발·재건축",
    "도시계획": "도시계획·시설",
    "도시계획·시설": "도시계획·시설",
}

# 주제별 표준 법정 진행절차 (6단계 로드맵)
PROCEDURE_STEPS: Dict[str, List[str]] = {
    "철도·광역교통": [
        "1. 국가/도시철도망 계획 반영·사전타당성",
        "2. KDI 예비타당성조사·민자적격성",
        "3. 기본계획 수립·전략환경영향평가",
        "4. 기본/실시설계·환경영향평가 협의",
        "5. 사업계획승인·지형도면·토지보상",
        "6. 착공·노반/궤도공사·개통(준공)",
    ],
    "도로·IC": [
        "1. 도로건설관리계획·타당성조사",
        "2. KDI 예타·전략환경영향평가(노선대안)",
        "3. 기본설계·도로구역 결정 열람공고",
        "4. 실시설계·환경영향평가 본안협의",
        "5. 도로구역 결정고시·지형도면·토지보상",
        "6. 착공·교량/터널/IC 시공·개통",
    ],
    "택지·도시개발": [
        "1. 후보지 발굴·개발구상 용역",
        "2. 전략환경영향평가·지구지정 공람",
        "3. 지구지정 고시·개발행위허가 제한",
        "4. 개발계획·실시계획(환경영향평가) 승인",
        "5. 토지보상·대토보상·부지조성 착공",
        "6. 주택분양·기반시설 완료·준공",
    ],
    "산업단지": [
        "1. 입지타당성·산업단지 지정계획 반영",
        "2. 전략환경영향평가·투자의향/심의",
        "3. 산단계획 열람공고·합동설명회",
        "4. 산업단지계획 승인·지형도면 고시",
        "5. 토지보상·부지조성 착공·분양",
        "6. 기반시설 준공·기업 입주 가동",
    ],
    "재개발·재건축": [
        "1. 정비기본계획·안전진단/신통기획",
        "2. 정비계획 입안·EIASS 환경협의·주민공람",
        "3. 정비구역 지정 고시·권리산정기준일",
        "4. 추진위/조합설립·통합심의·시공사선정",
        "5. 사업시행계획인가·종전자산평가",
        "6. 관리처분인가·이주/철거·착공·준공",
    ],
    "도시계획·시설": [
        "1. 도시기본계획·기초조사 용역",
        "2. 전략/소규모 환경영향평가 협의",
        "3. 도시관리계획 결정(안) 열람·공청회",
        "4. 도시계획위원회 심의·결정고시",
        "5. 지형도면 고시·실시계획인가/보상",
        "6. 시설 착공·조성 완료·준공",
    ],
}


def resolve_period_dates(period: str = "30d", date_from: Optional[str] = None, date_to: Optional[str] = None) -> Tuple[str, str, str]:
    """기간 프리셋(today/7d/30d/all/custom) → (시작일, 종료일, 한글 라벨)"""
    today = datetime.now().date()
    p = (period or "30d").strip().lower()
    if p in ("today", "1d", "당일"):
        s = today.strftime("%Y-%m-%d")
        return s, s, f"당일 ({s})"
    if p in ("7d", "week", "1w", "1주일", "최근1주일"):
        s = (today - timedelta(days=7)).strftime("%Y-%m-%d")
        e = today.strftime("%Y-%m-%d")
        return s, e, f"최근 1주일 ({s} ~ {e})"
    if p in ("30d", "month", "1m", "한달", "최근한달"):
        s = (today - timedelta(days=30)).strftime("%Y-%m-%d")
        e = today.strftime("%Y-%m-%d")
        return s, e, f"최근 한달 ({s} ~ {e})"
    if p in ("all", "전체"):
        return "2025-01-01", today.strftime("%Y-%m-%d"), f"2025년 이후 전체 (2025-01-01 ~ {today.strftime('%Y-%m-%d')})"
    # custom
    s = (date_from or (today - timedelta(days=30)).strftime("%Y-%m-%d"))[:10]
    e = (date_to or today.strftime("%Y-%m-%d"))[:10]
    return s, e, f"지정 기간 ({s} ~ {e})"


def _enrich_originals_for_pdf(items: List[Dict[str, Any]], max_live_fetch: int = 18) -> Dict[int, str]:
    """
    PDF 수록 대상 사업 중 상세 원문이 아직 캐시되지 않은 EIASS 항목을 병렬로 조회하여
    사업위치·사업규모·사업기간·시행자를 실제 원문에서 추출하고 DB에 캐시합니다.
    """
    id_to_orig: Dict[int, str] = {}
    if not items:
        return id_to_orig

    ids = [int(it["id"]) for it in items if it.get("id")]
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("PRAGMA busy_timeout=30000;")
    cur = conn.cursor()
    placeholders = ",".join("?" for _ in ids)
    cur.execute(f"SELECT id, original_content, url, source FROM detected_issues WHERE id IN ({placeholders})", tuple(ids))
    rows = cur.fetchall()
    conn.close()

    to_fetch: List[Tuple[int, str, str, str]] = []
    for rid, orig, url, src in rows:
        orig_s = (orig or "").strip()
        id_to_orig[rid] = orig_s
        if len(to_fetch) < max_live_fetch and url and "eiass.go.kr/biz/base/info/" in url and "[상세 원문]" not in orig_s:
            to_fetch.append((rid, orig_s, url, src or ""))

    if to_fetch:
        def _worker(job):
            rid, old_orig, url, src = job
            try:
                live_txt, _ = fetch_live_original_content(url, src)
                if live_txt and len(live_txt) > 80:
                    merged = f"{old_orig}\n\n[상세 원문]\n{live_txt}" if old_orig else live_txt
                    return rid, merged[:8000]
            except Exception:
                pass
            return rid, old_orig

        with ThreadPoolExecutor(max_workers=6) as ex:
            fetched_pairs = list(ex.map(_worker, to_fetch))

        updates = []
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for rid, merged in fetched_pairs:
            if merged and merged != id_to_orig.get(rid, ""):
                id_to_orig[rid] = merged
                updates.append((merged, now_s, rid))

        if updates:
            try:
                conn2 = sqlite3.connect(DB_PATH, timeout=30)
                conn2.execute("PRAGMA busy_timeout=30000;")
                conn2.executemany("UPDATE detected_issues SET original_content=?, updated_at=? WHERE id=?", updates)
                conn2.commit()
                conn2.close()
            except Exception as e:
                logger.warning(f"[PDF cache update skip] {e}")

    return id_to_orig


def _extract_7_factors(item: Dict[str, Any], orig_text: str) -> Dict[str, Any]:
    """개별 사업의 원문·메타데이터에서 7대 심층 항목 정밀 추출"""
    title = item.get("title") or ""
    cat = item.get("category") or "도시계획·시설"
    stage = item.get("stage") or "2단계_타당성환경"
    region = item.get("region") or "전국"
    source = item.get("source") or ""
    review_date = item.get("review_date") or "-"
    completion_date = item.get("completion_date") or "-"
    dday = item.get("dday_label") or "-"
    hay = f"{title}\n{item.get('description') or ''}\n{orig_text or ''}"

    # 1. 사업내용 (위치·시행자·협의/승인기관 추출)
    loc_m = re.search(r'(?:사업위치|위치|시점|소재지)\s*[:：]\s*([^\n]{4,110})', hay)
    impl_m = re.search(r'(?:사업시행자|시행자|수요기관|공고기관)\s*[:：]\s*([^\n]{2,60})', hay)
    approv_m = re.search(r'(?:승인기관|협의기관|담당부서)\s*[:：]\s*([^\n]{2,60})', hay)
    content_parts = []
    if loc_m:
        content_parts.append(f"위치: {loc_m.group(1).strip()}")
    if impl_m:
        content_parts.append(f"시행/발주: {impl_m.group(1).strip()}")
    if approv_m:
        content_parts.append(f"승인/협의: {approv_m.group(1).strip()}")
    base_desc = (item.get("description") or "").strip()
    if base_desc:
        content_parts.append(base_desc[:220])
    business_content = " · ".join(content_parts) if content_parts else f"{region} 일원 {cat} 추진 사업 ({source})"

    # 2. 사업규모 (면적·연장·세대수·총사업비 정밀 파싱)
    scale_hits = []
    m_len = re.search(r'(?:총\s*연장|연장|노선\s*길이|L\s*=)\s*[:：=]?\s*([0-9,.]+\s*(?:km|㎞|m))', hay, re.I)
    if not m_len:
        m_len = re.search(r'([0-9]+(?:\.[0-9]+)?\s*(?:km|㎞))', hay, re.I)
    if m_len:
        scale_hits.append(f"연장 {m_len.group(1).strip()}")

    m_area = re.search(r'(?:사업면적|부지면적|구역면적|면적|A\s*=)\s*[:：=]?\s*([0-9,.]+\s*(?:만\s*)?(?:㎡|m2|m²|ha|평))', hay, re.I)
    if not m_area:
        m_area = re.search(r'([0-9,.]+\s*(?:만\s*㎡|㎡|m²|ha))', hay, re.I)
    if m_area:
        scale_hits.append(f"면적 {m_area.group(1).strip()}")

    m_house = re.search(r'([0-9,]+\s*(?:세대|가구|호))', hay)
    if m_house:
        scale_hits.append(f"규모 {m_house.group(1).strip()}")

    m_cost = re.search(r'(?:총사업비|추정/배정예산|추정가격|사업비)\s*[:：]?\s*([0-9,.]+\s*(?:조|억|천만|백만)?\s*원)', hay)
    if m_cost and "참조" not in m_cost.group(1):
        scale_hits.append(f"사업비 {m_cost.group(1).strip()}")

    if scale_hits:
        business_scale = " / ".join(dict.fromkeys(scale_hits))
    else:
        if "소규모환경영향평가" in source:
            business_scale = "소규모 환경영향평가 대상 (지목·용도지역별 5,000~30,000㎡급, 세부 조서 원문 참조)"
        elif "전략환경영향평가" in source:
            business_scale = "상위 행정·개발기본계획 단위 (광역·지구 단위 계획면적, 원문 평가서 참조)"
        elif "환경영향평가" in source:
            business_scale = "대규모 환경영향평가 대상 (도시개발 25만㎡↑ / 산단 15만㎡↑ / 도로 4km↑ / 철도 4km↑급)"
        elif "나라장터" in source:
            business_scale = "공공 발주 용역·공사 (세부 추정가 및 과업범위는 공고번호 규격서 참조)"
        else:
            business_scale = "세부 면적·연장·예산은 공식 공고 원문 및 첨부 지형도면 참조"

    # 3. 완공시기 (원문 사업기간/목표년도 파싱 + 단계별 표준 추정)
    m_period = re.search(r'(?:사업기간|공사기간|추진기간|시행기간)\s*[:：]?\s*(20\d{2}[.\-/년\s\d월]*[~\-]\s*20\d{2}[.\-/년\s\d월]*)', hay)
    m_target_yr = re.search(r'(20(?:2[7-9]|3[0-9]|40))\s*년?\s*(?:준공|개통|완공|목표|예정)', hay)
    try:
        base_yr = int(review_date[:4])
    except Exception:
        base_yr = datetime.now().year

    if m_period:
        completion_horizon = f"{m_period.group(1).strip()} (공고 원문 기재)"
    elif m_target_yr:
        completion_horizon = f"{m_target_yr.group(1)}년 목표 (원문 기준)"
    else:
        add_map = {
            "철도·광역교통": {"1단계_구상발주": (6, 9), "2단계_타당성환경": (5, 7), "3단계_입안열람": (4, 6), "4단계_설계보상": (3, 5)},
            "도로·IC": {"1단계_구상발주": (5, 7), "2단계_타당성환경": (4, 6), "3단계_입안열람": (3, 5), "4단계_설계보상": (2, 4)},
            "재개발·재건축": {"1단계_구상발주": (7, 10), "2단계_타당성환경": (6, 8), "3단계_입안열람": (5, 7), "4단계_설계보상": (3, 5)},
            "택지·도시개발": {"1단계_구상발주": (5, 8), "2단계_타당성환경": (4, 6), "3단계_입안열람": (3, 5), "4단계_설계보상": (2, 4)},
            "산업단지": {"1단계_구상발주": (4, 6), "2단계_타당성환경": (3, 5), "3단계_입안열람": (2, 4), "4단계_설계보상": (2, 3)},
        }
        lo, hi = add_map.get(cat, {"1단계_구상발주": (4, 6), "2단계_타당성환경": (3, 5), "3단계_입안열람": (2, 4), "4단계_설계보상": (1, 3)}).get(stage, (3, 5))
        if "사후환경영향조사" in source:
            completion_horizon = f"착공/운영 진행 중 (사후조사 기간 기준 {completion_date} 종료)"
        else:
            completion_horizon = f"약 {base_yr + lo}~{base_yr + hi}년 예상 (현 단계 기준 표준 잔여공정 {lo}~{hi}년)"

    # 4. 진행절차 & 5. 현재 진행단계 인덱스 (1~6)
    steps = PROCEDURE_STEPS.get(cat, PROCEDURE_STEPS["도시계획·시설"])
    if "사후환경영향조사" in source:
        cur_step_idx = 6
    elif stage == "1단계_구상발주":
        cur_step_idx = 1
    elif stage == "2단계_타당성환경":
        cur_step_idx = 3 if ("전략" in source or "기본계획" in title) else (2 if "KDI" in source else 4)
    elif stage == "3단계_입안열람":
        cur_step_idx = 3
    else:
        cur_step_idx = 5

    current_stage_summary = (
        f"{STAGE_META.get(stage, {}).get('label', stage)} ({STAGE_META.get(stage, {}).get('lead', '')}) · "
        f"절차 {cur_step_idx}/6단계 [{steps[cur_step_idx - 1]}] | "
        f"검토일 {review_date} → 완료일 {completion_date} ({dday})"
    )

    # 6. 사업리스크 (주제·단계별 전문 실무 진단)
    risk_by_cat = {
        "철도·광역교통": "① KDI 예타 B/C·AHP 미달 및 지자체 재정분담 갈등에 따른 노선 축소·지연 리스크 ② 전략환경평가 단계 대안노선(역사 위치) 변경 가능성 ③ 착공 전 지형도면 고시·토지보상 지연 리스크",
        "도로·IC": "① 환경영향평가(생태자연도·소음·지하수) 보완 요구에 따른 노선 선형 변경 리스크 ② 편입 필지 수용보상 협의 지연 및 잔여지 분쟁 ③ IC·접속부 교통영향 심의 조건부 변경",
        "택지·도시개발": "① 지구지정 공람과 동반되는 개발행위허가 제한(최대 5년) 및 토지거래허가구역 규제 ② 토지보상가 산정 이의·대토보상 요건 미충족 리스크 ③ 기반시설 광역교통분담금 협의 지연",
        "산업단지": "① 농지·산지전용 및 환경오염/폐수·대기 배출 협의 보완 리스크 ② 분양·입주기업 수요 변동 및 PF 자금조달 지연 ③ 진입도로·용수·전력 인프라 적기 공급 여부",
        "재개발·재건축": "① 권리산정기준일 이후 신축·분할·지분쪼개기 물건의 현금청산(물딱지) 리스크 ② 투기과열지구 조합원 지위 양도 제한 및 경매 승계 예외요건 확인 필수 ③ 공사비 급등에 따른 비례율 하락·분담금 증가 및 EIASS 기부채납/층수 협의 조건",
        "도시계획·시설": "① 도시계획위원회 심의 보류·수정가결에 따른 용적률/용도지역 변경 폭 축소 ② 장기미집행 시설 편입 시 행위제한 및 매수청구·행정소송 소요 ③ 지형도면 고시 전 경계선 변동 가능성",
    }
    business_risk = risk_by_cat.get(cat, risk_by_cat["도시계획·시설"])

    # 7. 입지영향 (수혜·경공매 연계 투자 인사이트)
    impact_by_cat = {
        "철도·광역교통": f"[{region}] 신설·연장 역사 반경 500m~1km 초역세권 지가·주거가치 재평가 및 환승축 상권 활성화. 기본계획·지형도면 확정 이전 경·공매 저평가 구간 선점 시 시세차익 극대화 가능.",
        "도로·IC": f"[{region}] 신설 도로·IC 반경 1~3km 물류·통근 접근성 획기적 개선. 비편입 인접 필지(맹지 탈출·접도구역 확보)는 지가 급등 수혜, 직접 편입 필지는 사업인정고시 기준 보상·대토 전략 유효.",
        "택지·도시개발": f"[{region}] 대규모 주거·기반시설 공급에 따른 배후 상권 확장 및 인근 토지 대토수요 유입. 보상금 풀림 시점 인근 저평가 토지·상가 경매 물건 수혜 기대.",
        "산업단지": f"[{region}] 첨단기업·일자리 유입에 따른 직주근접 배후 주거지(아파트·오피스텔·원룸) 임차수요 및 상권 매출 동반 상승. 진입도로·배후 주거축 선제 분석 권장.",
        "재개발·재건축": f"[{region}] 노후 주거지 정비 및 용적률·기반시설 개선으로 신축 대단지 프리미엄 형성. 구역지정·EIASS 단계에서 권리산정기준일 통과 경매 물건(토지거래허가 제외 특례 활용) 선점 전략 유효.",
        "도시계획·시설": f"[{region}] 지구단위계획·역세권 활성화·기반시설 확충에 따른 용도지역 상향 및 개발밀도 개선 수혜. 경계 인접 필지 및 장기미집행 해제 수혜지 교차 검토 권장.",
    }
    location_impact = impact_by_cat.get(cat, impact_by_cat["도시계획·시설"])

    return {
        "business_content": business_content,
        "business_scale": business_scale,
        "completion_horizon": completion_horizon,
        "procedure_steps": steps,
        "current_step_idx": cur_step_idx,
        "current_stage_summary": current_stage_summary,
        "business_risk": business_risk,
        "location_impact": location_impact,
    }


def _extract_parent_sigungu_hint(region: Optional[str]) -> Optional[str]:
    """'하남교산', '남양주왕숙', '화성동탄', '고양창릉', '성남분당' 같은 지구명에서 관할 시/구 2~3글자 추출"""
    r = (region or "").strip()
    if not r or len(r) < 3:
        return None
    # 공백 분리 시 첫 토큰(예: '하남시 교산동' -> '하남시')
    parts = r.split()
    if len(parts) >= 2 and len(parts[0]) >= 2:
        return parts[0]
    # 붙여쓴 지구명 접두 시/군 매칭
    prefixes = [
        "하남", "남양주", "고양", "부천", "인천", "과천", "성남", "화성", "수원", "용인",
        "안양", "광명", "시흥", "의왕", "군포", "평택", "김포", "파주", "의정부", "구리",
        "광주", "양주", "안산", "오산", "이천", "여주", "안성", "포천", "양평", "동두천",
        "강남", "서초", "송파", "강동", "용산", "성동", "마포", "영등포", "양천", "동작",
        "은평", "노원", "도봉", "강북", "성북", "동대문", "중랑", "광진", "강서", "구로",
        "금천", "관악", "서대문", "종로", "세종", "대전", "대구", "부산", "울산", "청주", "천안",
    ]
    for pf in prefixes:
        if r.startswith(pf) and r != pf:
            return pf
    return None


def _query_pdf_items_with_fallback(
    region: Optional[str] = None,
    category: Optional[str] = "all",
    source_filter: Optional[str] = "all",
    period: str = "30d",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    sort_by: str = "importance",
) -> Dict[str, Any]:
    """
    조건에 맞는 항목을 조회하되, 특정 지역 지정 시 단기 기간 0건이면
    자동으로 전체 기간 및 관할 시·군 광역 연계 공고까지 확장하여 빈 PDF를 방지합니다.
    """
    norm_cat = TOPIC_ALIAS_MAP.get((category or "all").strip(), (category or "all").strip())
    d_from, d_to, period_label = resolve_period_dates(period, date_from, date_to)
    reg_clean = (region or "").strip()

    raw_items = get_all_issues(
        region=reg_clean or None,
        category=norm_cat if norm_cat != "all" else None,
        source_filter=source_filter if source_filter and source_filter != "all" else None,
        sort_by=sort_by or "importance",
        limit=0,
    )

    if (period or "").lower() == "all":
        strict_filtered = list(raw_items)
    else:
        strict_filtered = [
            x for x in raw_items
            if (x.get("review_date") or "") >= d_from and (x.get("review_date") or "") <= d_to
        ]

    final_items = list(strict_filtered)
    fallback_notes: List[str] = []
    expanded_related_count = 0

    # 1) 특정 지역 검색인데 선택한 단기 기간 내 0건 → 전체 누적 기간으로 자동 확장
    if reg_clean and len(final_items) == 0 and len(raw_items) > 0:
        final_items = list(raw_items)
        fallback_notes.append(
            f"선택하신 기간({period_label}) 내 '{reg_clean}' 신규 공고가 0건이어서, 전체 누적 기간({len(raw_items)}건)으로 자동 확장했습니다."
        )

    # 2) 지구명(예: 하남교산) 직접 매칭이 적으면(5건 미만) 관할 시·군(예: 하남)의 연계 사업 보강
    parent_hint = _extract_parent_sigungu_hint(reg_clean)
    parent_total = 0
    if parent_hint:
        parent_raw = get_all_issues(
            region=parent_hint,
            category=norm_cat if norm_cat != "all" else None,
            source_filter=source_filter if source_filter and source_filter != "all" else None,
            sort_by=sort_by or "importance",
            limit=0,
        )
        parent_total = len(parent_raw)
        if len(final_items) < 6 and parent_raw:
            seen_ids = {int(x["id"]) for x in final_items if x.get("id")}
            for pit in parent_raw:
                pid = int(pit.get("id") or 0)
                if pid and pid not in seen_ids:
                    pit_copy = dict(pit)
                    pit_copy["_is_parent_linked"] = True
                    final_items.append(pit_copy)
                    seen_ids.add(pid)
                    expanded_related_count += 1
            if expanded_related_count > 0:
                fallback_notes.append(
                    f"'{reg_clean}' 직접 공고({len(final_items) - expanded_related_count}건)에 관할 권역('{parent_hint}') 연계 도로·철도·택지·정비 공고 {expanded_related_count}건을 함께 통합 분석했습니다."
                )

    return {
        "norm_cat": norm_cat,
        "d_from": d_from,
        "d_to": d_to,
        "period_label": period_label,
        "strict_count": len(strict_filtered),
        "all_period_count": len(raw_items),
        "parent_hint": parent_hint,
        "parent_total": parent_total,
        "expanded_related_count": expanded_related_count,
        "final_items": final_items,
        "fallback_notes": fallback_notes,
    }


def preview_pdf_match_counts(
    region: Optional[str] = None,
    category: Optional[str] = "all",
    source_filter: Optional[str] = "all",
    period: str = "30d",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> Dict[str, Any]:
    q = _query_pdf_items_with_fallback(
        region=region,
        category=category,
        source_filter=source_filter,
        period=period,
        date_from=date_from,
        date_to=date_to,
    )
    return {
        "status": "success",
        "period_label": q["period_label"],
        "strict_count": q["strict_count"],
        "all_period_count": q["all_period_count"],
        "final_count": len(q["final_items"]),
        "parent_hint": q["parent_hint"],
        "expanded_related_count": q["expanded_related_count"],
        "fallback_notes": q["fallback_notes"],
    }


def _build_executive_summary_html(
    region_label: str,
    cat_label: str,
    items: List[Dict[str, Any]],
    cat_counts: Dict[str, int],
    stage_counts: Dict[str, int],
    fallback_notes: List[str],
) -> str:
    """보고서 맨 앞 [해당 지역·주제 종합 심층 총평 (Executive Summary)] HTML 생성"""
    esc = html.escape
    total = len(items)
    if total == 0:
        return ""

    # 상위 2개 핵심 주제 파악
    sorted_cats = sorted(cat_counts.items(), key=lambda kv: kv[1], reverse=True)
    top_cats_txt = ", ".join(f"{k}({v}건)" for k, v in sorted_cats if v > 0)[:140] or "복합 개발"
    lead_titles = [it.get("title") or "" for it in items[:3]]
    lead_str = " / ".join(esc(t[:48]) for t in lead_titles)

    # 단계 요약
    st1 = stage_counts.get("1단계_구상발주", 0)
    st2 = stage_counts.get("2단계_타당성환경", 0)
    st3 = stage_counts.get("3단계_입안열람", 0)
    st4 = stage_counts.get("4단계_설계보상", 0)
    avg_score = round(sum((it.get("importance_score") or 70) for it in items) / max(1, total), 1)

    # 임박 완료일 Top 1
    upcoming = sorted(
        [it for it in items if not it.get("is_past") and it.get("completion_date")],
        key=lambda x: x.get("completion_date") or "9999-99-99",
    )
    next_deadline = (
        f"{upcoming[0].get('completion_date')} ({upcoming[0].get('dday_label')}) · {(upcoming[0].get('title') or '')[:42]}"
        if upcoming else "진행 중 단기 마감 일정 없음 (중장기 협의·시공 단계)"
    )

    # 권역·주제별 핵심 리스크 & 입찰 전략 종합
    has_transit = (cat_counts.get("철도·광역교통", 0) + cat_counts.get("도로·IC", 0)) > 0
    has_redev = cat_counts.get("재개발·재건축", 0) > 0
    has_housing = (cat_counts.get("택지·도시개발", 0) + cat_counts.get("산업단지", 0)) > 0

    risk_points = []
    strategy_points = []
    if has_transit:
        risk_points.append("도로·철도 노선 대안 변경(전략환경평가 단계), KDI 예타 B/C·재정분담 지연 및 편입필지 수용보상 갈등")
        strategy_points.append("신설 역사·IC 반경 500m~1km 비편입 접도·역세권 경매 물건 선점 (지형도면 고시 전 저평가 구간 공략)")
    if has_redev:
        risk_points.append("재개발·재건축 권리산정기준일 이후 분할·신축 물건 현금청산(물딱지) 및 투기과열지구 조합원 지위 승계 제한")
        strategy_points.append("권리산정기준일 통과 물건 선별 및 법원 경매 취득 시 토지거래허가 제외 특례·금융기관 채무불이행 승계 예외 검토")
    if has_housing:
        risk_points.append("택지·산단 지정에 수반되는 개발행위허가 제한(최대 5년) 및 토지보상 협의 지연 리스크")
        strategy_points.append("택지·산단 보상금 유입 시점 인근 배후 주거지·상권 및 대토보상 수요 집중 권역 경공매 선제 대응")
    if not risk_points:
        risk_points.append("도시관리계획 심의 보류·수정가결에 따른 용도지역 상향 폭 축소 및 장기미집행 시설 편입 리스크")
        strategy_points.append("지구단위계획·역세권 활성화 구역 경계 인접 저평가 물건 및 장기미집행 해제 수혜지 집중 분석")

    fb_banner = ""
    if fallback_notes:
        fb_banner = f"""
        <div style="background:#fffbeb; border:1px solid #f59e0b; border-left:4px solid #d97706; border-radius:6px; padding:7px 10px; margin-bottom:10px; font-size:8.8px; color:#92400e;">
            <strong>ℹ️ 자동 통합 분석 안내:</strong> {' '.join(esc(n) for n in fallback_notes)}
        </div>
        """

    return f"""
    {fb_banner}
    <div style="background:#f8fafc; border:1.5px solid #1e3a8a; border-radius:8px; padding:11px 13px; margin-bottom:13px; page-break-inside:avoid;">
        <div style="font-size:10.5px; font-weight:800; color:#1e3a8a; border-bottom:1px solid #cbd5e1; padding-bottom:5px; margin-bottom:7px;">
            📌 [{esc(region_label)} · {esc(cat_label)}] 종합 심층 분석 총평 (Executive Summary)
        </div>
        <table class="factor-table" style="font-size:8.9px;">
            <tbody>
                <tr>
                    <th style="width:17%; background:#eff6ff; color:#1e40af;">① 핵심 개발 축</th>
                    <td>총 <strong>{total:,}건</strong> (평균 중요도 <strong>{avg_score}점</strong>) · 분야 분포: <strong>{esc(top_cats_txt)}</strong><br>대표 선도사업: {lead_str}</td>
                </tr>
                <tr>
                    <th style="background:#f5f3ff; color:#5b21b6;">② 추진단계·일정</th>
                    <td>1단계 구상·발주 <strong>{st1}건</strong> · 2단계 타당성·환경 <strong>{st2}건</strong> · 3단계 입안·열람 <strong>{st3}건</strong> · 4단계 설계·보상 <strong>{st4}건</strong><br>차기 주요 마감/완료 일정: <strong style="color:#b91c1c;">{esc(next_deadline)}</strong></td>
                </tr>
                <tr>
                    <th style="background:#fef2f2; color:#991b1b;">③ 종합 리스크</th>
                    <td style="color:#7f1d1d;">{' / '.join(esc(x) for x in risk_points)}</td>
                </tr>
                <tr>
                    <th style="background:#ecfdf5; color:#065f46;">④ 입지·투자 전략</th>
                    <td style="color:#064e3b;">{' / '.join(esc(x) for x in strategy_points)}</td>
                </tr>
            </tbody>
        </table>
    </div>
    """


def build_analytics_pdf_bytes(
    region: Optional[str] = None,
    category: Optional[str] = "all",
    source_filter: Optional[str] = "all",
    period: str = "30d",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    sort_by: str = "importance",
    max_cards: int = 30,
) -> Tuple[bytes, str, Dict[str, Any]]:
    """
    주제별·해당지역별·기간별(당일/최근1주일/한달) 7대 심층 항목 + 종합 총평 정식 A4 PDF 생성.
    반환: (pdf_bytes, suggested_filename, meta_summary)
    """
    q = _query_pdf_items_with_fallback(
        region=region,
        category=category,
        source_filter=source_filter,
        period=period,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
    )
    norm_cat = q["norm_cat"]
    period_label = q["period_label"]
    filtered = q["final_items"]
    fallback_notes = q["fallback_notes"]

    total_matched = len(filtered)

    # 주제별·단계별 집계
    cat_counts = {c: 0 for c in VALID_CATEGORIES}
    stage_counts = {k: 0 for k in STAGE_META.keys()}
    for it in filtered:
        c = it.get("category") if it.get("category") in cat_counts else "도시계획·시설"
        cat_counts[c] += 1
        st = it.get("stage") if it.get("stage") in stage_counts else "2단계_타당성환경"
        stage_counts[st] += 1

    # 심층 7대 항목 분석 대상 상위 max_cards건 선정 (중요도·최신성 균형)
    top_items = filtered[:max_cards]
    orig_map = _enrich_originals_for_pdf(top_items, max_live_fetch=16)

    # HTML 보고서 조립
    esc = html.escape
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    region_label = (region or "").strip() or "전국 전체"
    cat_label = "전체 (도로·철도·택지·산단·재개발·도시계획)" if norm_cat == "all" else norm_cat
    src_label = "전체 공식 포털 (EIASS 6대 평가 · 나라장터 G2B · KDI · 시·도 고시)" if (not source_filter or source_filter == "all") else source_filter

    # 1) 주제별 요약 바 HTML
    cat_pills_html = "".join(
        f"""
        <div class="stat-pill">
            <div class="sp-label">{esc(c)}</div>
            <div class="sp-val">{cat_counts[c]:,}건</div>
        </div>
        """
        for c in ["도로·IC", "철도·광역교통", "택지·도시개발", "산업단지", "재개발·재건축", "도시계획·시설"]
    )

    # 2) 일자별 타임라인 테이블 (최대 50건)
    timeline_sorted = sorted(
        filtered,
        key=lambda x: (x.get("review_date") or "", x.get("importance_score") or 0),
        reverse=True,
    )[:50]
    timeline_rows = "".join(
        f"""
        <tr>
            <td style="text-align:center; font-weight:700; white-space:nowrap;">{esc(it.get('review_date') or '-')}</td>
            <td style="text-align:center; white-space:nowrap; color:#b91c1c; font-weight:700;">{esc(it.get('completion_date') or '-')}<br><span style="font-size:8.5px; color:#64748b;">({esc(it.get('dday_label') or '-')})</span></td>
            <td style="text-align:center; font-weight:700; color:#1d4ed8;">{esc(it.get('category') or '-')}</td>
            <td>
                <a href="{esc(it.get('url') or '#')}" style="color:#0f172a; font-weight:700; text-decoration:none;">{esc(it.get('title') or '')}</a>
                <div style="font-size:8.5px; color:#64748b; margin-top:2px;">{esc(it.get('source') or '')} · {esc(it.get('region') or '')} {('· No.' + esc(it.get('notice_no') or '')) if it.get('notice_no') else ''}</div>
            </td>
            <td style="text-align:center; font-weight:800; color:#d97706;">★{it.get('importance_stars') or 3}<br><span style="font-size:8.5px; color:#475569;">({it.get('importance_score') or 0}점)</span></td>
        </tr>
        """
        for it in timeline_sorted
    ) or '<tr><td colspan="5" style="text-align:center; padding:18px; color:#64748b;">선택하신 조건(지역·주제·기간)에 해당하는 공고가 없습니다. 기간을 [최근 한달] 또는 [전체]로 넓혀 다시 생성해 보세요.</td></tr>'

    exec_summary_html = _build_executive_summary_html(
        region_label=region_label,
        cat_label=cat_label,
        items=filtered,
        cat_counts=cat_counts,
        stage_counts=stage_counts,
        fallback_notes=fallback_notes,
    )

    # 3) 개별 핵심 사업 7대 항목 심층 분석 카드
    detail_cards_html = []
    for idx, it in enumerate(top_items, 1):
        f7 = _extract_7_factors(it, orig_map.get(int(it["id"]), ""))
        cur_i = f7["current_step_idx"]
        step_bar_html = "".join(
            f'<div class="step-item {"done" if (si + 1) < cur_i else ("cur" if (si + 1) == cur_i else "")}">{esc(st_txt)}</div>'
            for si, st_txt in enumerate(f7["procedure_steps"])
        )
        detail_cards_html.append(f"""
        <div class="proj-card">
            <div class="proj-head">
                <div class="proj-head-left">
                    <span class="badge-num">#{idx:02d}</span>
                    <span class="badge-cat">{esc(it.get('category') or '')}</span>
                    <span class="badge-src">{esc(it.get('source') or '')}</span>
                    <span class="badge-reg">{esc(it.get('region') or '전국')}</span>
                    {('<span class="badge-src" style="background:#fef3c7;color:#92400e;">권역연계</span>' if it.get('_is_parent_linked') else '')}
                </div>
                <div class="proj-head-right">
                    <span class="badge-star">★{it.get('importance_stars') or 3} ({it.get('importance_score') or 0}점)</span>
                    <span class="badge-date">검토 {esc(it.get('review_date') or '-')} · 완료 {esc(it.get('completion_date') or '-')} ({esc(it.get('dday_label') or '-')})</span>
                </div>
            </div>
            <h4 class="proj-title">
                <a href="{esc(it.get('url') or '#')}" style="color:#0f172a; text-decoration:none;">{esc(it.get('title') or '')}</a>
            </h4>
            <div class="step-strip">{step_bar_html}</div>
            <table class="factor-table">
                <tbody>
                    <tr>
                        <th>① 사업내용</th>
                        <td colspan="3">{esc(f7['business_content'])}</td>
                    </tr>
                    <tr>
                        <th>② 사업규모</th>
                        <td style="width:36%; font-weight:700; color:#1e3a8a;">{esc(f7['business_scale'])}</td>
                        <th>③ 완공시기</th>
                        <td style="width:36%; font-weight:700; color:#047857;">{esc(f7['completion_horizon'])}</td>
                    </tr>
                    <tr>
                        <th>④ 진행절차</th>
                        <td colspan="3" style="font-size:9px; color:#334155;">{' → '.join(esc(s) for s in f7['procedure_steps'])}</td>
                    </tr>
                    <tr>
                        <th>⑤ 현재 진행단계</th>
                        <td colspan="3" style="font-weight:700; color:#7c3aed;">{esc(f7['current_stage_summary'])}</td>
                    </tr>
                    <tr>
                        <th style="background:#fef2f2; color:#991b1b;">⑥ 사업리스크</th>
                        <td colspan="3" style="background:#fffafa; color:#7f1d1d;">{esc(f7['business_risk'])}</td>
                    </tr>
                    <tr>
                        <th style="background:#ecfdf5; color:#065f46;">⑦ 입지영향</th>
                        <td colspan="3" style="background:#f0fdf4; color:#064e3b;">{esc(f7['location_impact'])}</td>
                    </tr>
                </tbody>
            </table>
            <div class="proj-foot">
                <span>공고/관리번호: <strong>{esc(it.get('notice_no') or '-')}</strong></span>
                <span>공식 원문 링크: <a href="{esc(it.get('url') or '#')}" style="color:#2563eb; text-decoration:underline;">{esc((it.get('url') or '')[:95])}</a></span>
            </div>
        </div>
        """)

    cards_joined = "\n".join(detail_cards_html) if detail_cards_html else (
        '<div style="padding:28px; text-align:center; border:1px dashed #cbd5e1; border-radius:8px; color:#64748b;">'
        '해당 필터 조건에 일치하는 상세 사업 공고가 없습니다. 기간 프리셋(최근 1주일 / 최근 한달 / 전체) 또는 지역 조건을 조정해 보세요.</div>'
    )

    html_doc = f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<title>주제별·지역별·일자별 개발계획 심층 분석 보고서</title>
<style>
    @page {{
        size: A4 portrait;
        margin: 13mm 11mm 14mm 11mm;
    }}
    * {{ box-sizing: border-box; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }}
    body {{
        font-family: 'NanumBarunGothic', 'NanumSquare', 'Malgun Gothic', sans-serif;
        color: #0f172a;
        background: #ffffff;
        margin: 0;
        font-size: 10px;
        line-height: 1.48;
    }}
    .cover-header {{
        background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 60%, #312e81 100%);
        color: #ffffff;
        border-radius: 10px;
        padding: 18px 22px;
        margin-bottom: 14px;
    }}
    .cover-sub {{
        font-size: 8.5px;
        letter-spacing: 0.8px;
        color: #7dd3fc;
        font-weight: 700;
        margin-bottom: 4px;
    }}
    .cover-title {{
        font-size: 18px;
        font-weight: 800;
        margin: 0 0 8px 0;
        letter-spacing: -0.4px;
    }}
    .cover-meta {{
        display: grid;
        grid-template-columns: repeat(2, 1fr);
        gap: 4px 16px;
        font-size: 9.2px;
        color: #e2e8f0;
        border-top: 1px solid rgba(255,255,255,0.2);
        padding-top: 8px;
    }}
    .kpi-strip {{
        display: grid;
        grid-template-columns: repeat(6, 1fr);
        gap: 6px;
        margin-bottom: 14px;
    }}
    .stat-pill {{
        background: #f8fafc;
        border: 1px solid #cbd5e1;
        border-top: 3px solid #2563eb;
        border-radius: 6px;
        padding: 7px 6px;
        text-align: center;
    }}
    .sp-label {{ font-size: 8.2px; color: #475569; font-weight: 700; }}
    .sp-val {{ font-size: 13px; color: #0f172a; font-weight: 800; margin-top: 2px; }}
    .section-bar {{
        background: #0f172a;
        color: #ffffff;
        padding: 7px 12px;
        border-radius: 6px;
        font-size: 11px;
        font-weight: 800;
        margin: 14px 0 9px 0;
        display: flex;
        justify-content: space-between;
        align-items: center;
        page-break-after: avoid;
    }}
    .section-bar span.sub {{ font-size: 8.5px; color: #93c5fd; font-weight: 600; }}
    table.summary-tbl {{
        width: 100%;
        border-collapse: collapse;
        font-size: 9px;
        margin-bottom: 12px;
    }}
    table.summary-tbl th {{
        background: #f1f5f9;
        color: #0f172a;
        border: 1px solid #cbd5e1;
        padding: 6px 5px;
        font-weight: 800;
    }}
    table.summary-tbl td {{
        border: 1px solid #e2e8f0;
        padding: 5.5px 6px;
        vertical-align: middle;
    }}
    table.summary-tbl tr {{ page-break-inside: avoid; }}
    .proj-card {{
        border: 1.2px solid #94a3b8;
        border-radius: 8px;
        padding: 10px 12px;
        margin-bottom: 11px;
        background: #ffffff;
        page-break-inside: avoid;
    }}
    .proj-head {{
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 6px;
        margin-bottom: 5px;
    }}
    .proj-head-left, .proj-head-right {{ display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }}
    .badge-num {{ background: #0f172a; color: #fff; font-weight: 800; font-size: 8.5px; padding: 2px 6px; border-radius: 4px; }}
    .badge-cat {{ background: #dbeafe; color: #1d4ed8; font-weight: 800; font-size: 8.5px; padding: 2px 6px; border-radius: 4px; }}
    .badge-src {{ background: #ede9fe; color: #6d28d9; font-weight: 700; font-size: 8px; padding: 2px 6px; border-radius: 4px; }}
    .badge-reg {{ background: #f1f5f9; color: #334155; font-weight: 700; font-size: 8px; padding: 2px 6px; border-radius: 4px; }}
    .badge-star {{ background: #fef3c7; color: #b45309; font-weight: 800; font-size: 8.5px; padding: 2px 6px; border-radius: 4px; }}
    .badge-date {{ font-size: 8.2px; color: #475569; font-weight: 700; }}
    .proj-title {{
        font-size: 11.2px;
        font-weight: 800;
        color: #0f172a;
        margin: 3px 0 7px 0;
        line-height: 1.35;
    }}
    .step-strip {{
        display: grid;
        grid-template-columns: repeat(6, 1fr);
        gap: 3px;
        margin-bottom: 7px;
    }}
    .step-item {{
        font-size: 7.4px;
        padding: 3px 4px;
        border-radius: 4px;
        background: #f1f5f9;
        color: #64748b;
        border: 1px solid #e2e8f0;
        text-align: center;
        line-height: 1.2;
    }}
    .step-item.done {{ background: #dbeafe; color: #1e40af; border-color: #93c5fd; font-weight: 700; }}
    .step-item.cur {{ background: #7c3aed; color: #ffffff; border-color: #6d28d9; font-weight: 800; }}
    table.factor-table {{
        width: 100%;
        border-collapse: collapse;
        font-size: 9px;
    }}
    table.factor-table th {{
        width: 14%;
        background: #f8fafc;
        color: #1e293b;
        border: 1px solid #cbd5e1;
        padding: 5px 6px;
        text-align: left;
        font-weight: 800;
        vertical-align: top;
        white-space: nowrap;
    }}
    table.factor-table td {{
        border: 1px solid #cbd5e1;
        padding: 5px 7px;
        vertical-align: top;
        line-height: 1.45;
    }}
    .proj-foot {{
        display: flex;
        justify-content: space-between;
        flex-wrap: wrap;
        gap: 6px;
        font-size: 8px;
        color: #64748b;
        margin-top: 5px;
        padding-top: 4px;
        border-top: 1px dashed #cbd5e1;
    }}
</style>
</head>
<body>
    <div class="cover-header">
        <div class="cover-sub">AI AUCTION EXPERTS · REAL-TIME SOC & URBAN DEVELOPMENT INTELLIGENCE REPORT</div>
        <h1 class="cover-title">주제별·지역별·일자별 개발계획 심층 분석 보고서</h1>
        <div class="cover-meta">
            <div><strong>분석 주제:</strong> {esc(cat_label)}</div>
            <div><strong>분석 기간:</strong> {esc(period_label)}</div>
            <div><strong>대상 지역:</strong> {esc(region_label)}</div>
            <div><strong>총 감지 건수:</strong> {total_matched:,}건 (심층 분석 수록: 상위 {len(top_items)}건)</div>
            <div><strong>데이터 출처:</strong> {esc(src_label)}</div>
            <div><strong>발행 일시:</strong> {esc(now_str)} (KST)</div>
        </div>
    </div>

    <div class="kpi-strip">{cat_pills_html}</div>

    {exec_summary_html}

    <div class="section-bar">
        <span>PART 1. 핵심 사업별 7대 심층 분석 (사업내용 · 규모 · 완공시기 · 진행절차 · 현재단계 · 리스크 · 입지영향)</span>
        <span class="sub">중요도·최신성 상위 {len(top_items)}건 (제목·링크 클릭 시 공식 원문 이동)</span>
    </div>
    {cards_joined}

    <div class="section-bar" style="page-break-before: auto;">
        <span>PART 2. 일자별(검토일자 최신순) 감지 공고 총괄 목록</span>
        <span class="sub">최근 {len(timeline_sorted)}건 요약</span>
    </div>
    <table class="summary-tbl">
        <thead>
            <tr>
                <th style="width:74px;">검토일자</th>
                <th style="width:78px;">완료일자(D-Day)</th>
                <th style="width:78px;">주제</th>
                <th>사업명 · 공식 공고 (클릭 시 원문 이동)</th>
                <th style="width:54px;">중요도</th>
            </tr>
        </thead>
        <tbody>
            {timeline_rows}
        </tbody>
    </table>
</body>
</html>
"""

    # Playwright Chromium으로 벡터 PDF 생성
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_content(html_doc, wait_until="load")
        pdf_bytes = page.pdf(
            format="A4",
            print_background=True,
            display_header_footer=True,
            header_template='<div style="font-size:8px;color:#64748b;width:100%;text-align:right;padding-right:12mm;">AI Auction Experts · 개발계획 조기감지 심층 분석서</div>',
            footer_template='<div style="font-size:8px;color:#64748b;width:100%;display:flex;justify-content:space-between;padding:0 12mm;"><span>공식 출처: EIASS · 나라장터(G2B) · KDI PIMAC · 지자체 고시</span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>',
            margin={"top": "14mm", "bottom": "15mm", "left": "10mm", "right": "10mm"},
        )
        browser.close()

    safe_reg = re.sub(r'[^\w가-힣\-]', '', region_label)[:16] or "전국"
    safe_cat = re.sub(r'[^\w가-힣\-]', '', norm_cat if norm_cat != "all" else "전체주제")[:16]
    p_tag = {"today": "당일", "7d": "최근1주일", "30d": "최근한달", "all": "전체기간"}.get((period or "30d").lower(), "기간지정")
    today_compact = datetime.now().strftime("%Y%m%d")
    filename = f"개발계획_심층분석_{safe_reg}_{safe_cat}_{p_tag}_{today_compact}.pdf"

    meta = {
        "total_matched": total_matched,
        "cards_included": len(top_items),
        "period_label": period_label,
        "region": region_label,
        "category": cat_label,
        "pdf_bytes_size": len(pdf_bytes),
    }
    return pdf_bytes, filename, meta
