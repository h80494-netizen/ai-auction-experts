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

# 6대 핵심 테마 공식 라벨 및 별칭 매핑
MAP_DOMAIN_LABELS_PDF: Dict[str, str] = {
    "all": "전체 6대 핵심 개발",
    "ROAD": "광역도로·IC",
    "RAIL": "지하철·철도",
    "REDEV": "재개발·재건축",
    "INDUSTRIAL": "산업단지",
    "PUBLIC_HOUSING": "공공택지지구",
    "URBAN_DEV": "일반택지·도시개발",
}

MAP_DOMAIN_ALIAS_MAP: Dict[str, str] = {
    "all": "all",
    "전체": "all",
    "전체 6대 핵심": "all",
    "road": "ROAD",
    "광역도로·ic": "ROAD",
    "도로·ic": "ROAD",
    "도로": "ROAD",
    "rail": "RAIL",
    "지하철·철도": "RAIL",
    "철도·광역교통": "RAIL",
    "철도": "RAIL",
    "redev": "REDEV",
    "재개발·재건축": "REDEV",
    "재개발재건축": "REDEV",
    "industrial": "INDUSTRIAL",
    "산업단지": "INDUSTRIAL",
    "산단": "INDUSTRIAL",
    "public_housing": "PUBLIC_HOUSING",
    "공공택지지구": "PUBLIC_HOUSING",
    "공공택지": "PUBLIC_HOUSING",
    "urban_dev": "URBAN_DEV",
    "일반택지·도시개발": "URBAN_DEV",
    "도시개발": "URBAN_DEV",
}

SOURCE_FILTER_LABELS_PDF: Dict[str, str] = {
    "all": "전체 (공식공고 + 보도자료 통합)",
    "official": "공식공고 전체 (보도자료 제외)",
    "press": "보도자료 전체 (국토부·지자체)",
    "g2b": "나라장터 (G2B)",
    "eiass": "환경영향평가시스템 (EIASS 전체)",
    "molit": "국토교통부 (5차철도·광역도로·철도지하화)",
    "kdi": "KDI PIMAC (예타·민자적격성)",
    "local": "지자체 고시·공고",
    "public_corp": "공공기관 전체 (LH·SH·GH·iH·부동산원·HUG)",
    "corp_lh": "LH 한국토지주택공사",
    "corp_sh": "SH 서울주택도시공사",
    "corp_gh": "GH 경기주택도시공사",
    "corp_ih": "iH 인천도시공사",
    "corp_reb": "한국부동산원",
    "corp_hug": "HUG 주택도시보증공사",
}

# 6대 핵심 테마별 실전 의사결정 체크리스트 & 치명 리스크
DOMAIN_DECISION_MATRIX: Dict[str, Dict[str, Any]] = {
    "ROAD": {
        "checklist": [
            "예정 나들목(IC)·분기점(JCT) 반경 1~3km 실제 차량 진입 동선 및 기존 국도·지방도 접속 여부 확인",
            "노선 직하부·도로구역 직접 편입 필지(수용보상 대상) vs 비편입 인접 접도 수혜 필지 구분",
            "전략환경영향평가 대안노선(1·2·3안) 및 지자체·주민 민원에 따른 선형 변경 가능성 점검",
            "인접 맹지·준보전산지·계획관리지역의 4m 이상 현황도로 연결 및 개발행위 가능성 교차 검증",
            "도로구역 결정고시·지형도면 고시 일정과 보상 예산 배정 시점 추적",
        ],
        "fatal_risks": [
            "전략환평 이전 노선 미확정 상태에서 직하부 토지 고가 추격매수 → 선형 변경 시 수혜 소멸",
            "접도구역·완충녹지 지정으로 건축이 제한되는 필지를 도로 인접 수혜지로 오인",
            "편입 필지 경매 입찰 시 보상 시점 지연(2~4년)에 따른 금융비용·기회비용 과소평가",
        ],
    },
    "RAIL": {
        "checklist": [
            "예정역사 출입구 반경 300~500m 초역세권 및 기존 노선 환승역(더블·트리플) 여부 확인",
            "국가철도망(제5차)·광역교통시행계획의 '신규반영' vs '추가검토' 등급 및 KDI 예타(B/C) 통과 여부 점검",
            "역사 주변 용도지역(상업·준주거·역세권 활성화 구역) 상향 및 지구단위계획 연계 여부 확인",
            "철도지하화·복합개발 구간의 경우 상부 데크·철도부지 개발계획과 인접 노후 주거지 수혜 분석",
            "착공 전 단계의 장기 공기(5~10년)를 감안한 임대수익(현금흐름) 버팀력 검증",
        ],
        "fatal_risks": [
            "보도자료·지자체 건의 단계 노선을 확정 개통으로 오인한 단기 고점 매수",
            "철도 선로만 통과하고 정거장(역사)이 없는 통과 구간 토지 매입 (소음·진동만 발생, 수혜 미미)",
            "공사 지연·총사업비 증액에 따른 개통 연기 리스크 미반영",
        ],
    },
    "REDEV": {
        "checklist": [
            "권리산정기준일 고시 여부 및 대상 물건의 신축·분할·지분쪼개기 해당 여부 최우선 확인 (현금청산 방지)",
            "투기과열지구 조합원 지위양도 제한 및 법원 경매 취득 시 승계 예외(금융기관 채무불이행 등) 충족 여부 점검",
            "분양신청 완료 여부(사업시행인가 이후 미신청 시 현금청산) 및 추정 비례율·추가분담금 산출",
            "정비구역 지정·신통기획·모아타운 구역 경계(포함/제척) 및 동의율·비대위 갈등 유무 확인",
            "토지거래허가구역 지정 여부와 법원 경매 취득 시 허가 제외 특례 활용 가능성 검토",
        ],
        "fatal_risks": [
            "권리산정기준일 이후 건축·분할된 물건(물딱지) 낙찰 → 입주권 불가·현금청산 손실",
            "공사비 급등(평당 800~1,000만원+)에 따른 비례율 하락 및 과도한 추가분담금 발생",
            "투기과열지구 지위양도 제한 예외 미충족 물건 낙찰 → 조합원 자격 승계 불가",
        ],
    },
    "INDUSTRIAL": {
        "checklist": [
            "국가첨단·일반산단 앵커기업(반도체·바이오·이차전지 등) 투자 확정 및 실제 분양률 확인",
            "산단 출퇴근 10~15분 배후 주거지(아파트·오피스텔·원룸) 및 근린상가 임차수요 분석",
            "산단 외곽 진입도로 인접 계획관리지역·준보전산지 물류·창고·협력사 부지 적합성 검증",
            "산단계획 승인·지형도면 고시 여부 및 용수·전력·폐수처리 기반시설 확보 현황 점검",
            "토지보상 집행 시점(대토·인근 대체투자 자금 유입)에 맞춘 주변 토지 선제 탐색",
        ],
        "fatal_risks": [
            "미분양 장기화 우려가 큰 외곽 일반산단 배후지 수익형 부동산 선매수 → 공실 리스크",
            "상수원보호구역·수변구역·개발제한구역·공익용산지 저촉으로 인허가 불가한 인근 임야 매입",
            "앵커기업 투자 축소·연기 시 배후 주거지 공급과잉 직격탄",
        ],
    },
    "PUBLIC_HOUSING": {
        "checklist": [
            "공공주택지구 주민공람일·지구지정일 기준 편입 여부 및 개발행위허가 제한·토지거래허가구역 범위 확인",
            "지구 내 편입 필지의 경우 협의양도인택지·대토보상·이주자택지 기준일(공람일 이전 보유) 충족 여부 점검",
            "지구 경계 바로 바깥 비편입 인접 생활권·역세권으로의 대규모 토지보상금 재유입 효과 분석",
            "광역교통개선대책(신설 철도·도로·IC)의 실제 예산 배정 및 입주 시점 일치 여부 확인",
            "공공분양·임대주택 공급 물량과 시기(입주장 전세가 하락기) 고려한 주변 기존 단지 매수 타이밍 조절",
        ],
        "fatal_risks": [
            "공람공고일 이후 취득해 이주자택지·대토보상 자격을 받지 못하면서 보상 지연까지 겪는 사례",
            "지구 지정 직후 개발행위허가 제한(최대 5년)으로 활용·매각이 묶이는 토지 매입",
            "대규모 입주 집중기 직전 인근 구도심 아파트 고점 매수 → 단기 역전세 리스크",
        ],
    },
    "URBAN_DEV": {
        "checklist": [
            "도시개발사업 추진 방식(환지방식 vs 수용방식 vs 혼용방식)과 평균 감보율 확인",
            "지구단위계획 구역 내 용도지역 상향·건폐율/용적률 완화 인센티브 및 기부채납 비율 점검",
            "조합(민간) 시행 시 토지소유자 동의율(면적 2/3, 소유자 1/2) 및 PF 금융 조달 안정성 확인",
            "지구 내 상업·준주거용지 비율(낮을수록 상가 희소가치↑)과 주변 기존 상권과의 경쟁 구도 분석",
            "실시계획인가·환지계획인가 일정에 따른 체비지 매각 및 경공매 권리 변동(청산금) 확인",
        ],
        "fatal_risks": [
            "민간 조합 내부 갈등·PF 부실로 실시계획인가 이후 장기간 사업 표류",
            "환지방식에서 과도한 감보율(50~60%↑) 적용 시 기대 수익률 급감",
            "지구단위계획 변경 심의 보류·수정가결로 기대했던 용도상향 무산",
        ],
    },
}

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
    """기간 프리셋(24h/today/7d/30d/all/custom) → (시작일, 종료일, 한글 라벨)"""
    today = datetime.now().date()
    p = (period or "30d").strip().lower()
    if p in ("24h", "today", "1d", "당일", "24시간"):
        s = (today - timedelta(days=1)).strftime("%Y-%m-%d")
        e = today.strftime("%Y-%m-%d")
        return s, e, f"24시간 내 · 전일포함 ({s} ~ {e})"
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


def _normalize_map_domain(map_domain: Optional[str], category: Optional[str]) -> Tuple[str, str]:
    """6대 핵심 테마(map_domain)와 구 카테고리(category)를 안전하게 정규화"""
    raw_dom = (map_domain or "").strip()
    raw_cat = (category or "all").strip()
    if raw_dom and raw_dom.lower() != "all":
        norm_dom = MAP_DOMAIN_ALIAS_MAP.get(raw_dom.lower(), raw_dom.upper())
        if norm_dom in MAP_DOMAIN_LABELS_PDF:
            return norm_dom, "all"
    # category 인자에 6대 핵심 테마 코드나 라벨이 들어온 경우도 자동 매핑
    if raw_cat and raw_cat.lower() != "all":
        mapped_dom = MAP_DOMAIN_ALIAS_MAP.get(raw_cat.lower())
        if mapped_dom and mapped_dom in MAP_DOMAIN_LABELS_PDF:
            return mapped_dom, "all"
    norm_cat = TOPIC_ALIAS_MAP.get(raw_cat, raw_cat)
    return "all", norm_cat


def _matches_period_item(item: Dict[str, Any], period: str, d_from: str, d_to: str) -> bool:
    """메인 화면(issue_scanner._apply_period_clause)과 100% 동일한 기간 매칭 판정"""
    p = (period or "30d").strip().lower()
    if p in ("all", "전체"):
        return True
    eff_date = (item.get("review_date") or item.get("scanned_date") or "").strip()[:10]
    scan_date = (item.get("scanned_date") or "").strip()[:10]
    if p in ("24h", "today", "1d", "당일", "24시간"):
        return (eff_date >= d_from) or (scan_date >= d_from)
    if p in ("7d", "week", "1w", "1주일", "최근1주일", "30d", "month", "1m", "한달", "최근한달"):
        return (eff_date >= d_from) or (scan_date >= d_from)
    # custom range
    return bool(eff_date and d_from <= eff_date <= d_to)


def _query_pdf_items_with_fallback(
    region: Optional[str] = None,
    category: Optional[str] = "all",
    map_domain: Optional[str] = "all",
    source_filter: Optional[str] = "all",
    period: str = "30d",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    keyword: Optional[str] = None,
    sort_by: str = "importance",
) -> Dict[str, Any]:
    """
    메인 화면(6대 핵심 테마 · 오늘/7일/30일/전체 · 출처 · 지역 · 키워드)과 100% 동일 기준으로 조회하되,
    직접 매칭이 0건일 경우 보도자료 포함 / 최근 7일·30일·전체 기간으로 단계적 자동 확장하여 빈 PDF를 원천 차단합니다.
    """
    norm_dom, norm_cat = _normalize_map_domain(map_domain, category)
    d_from, d_to, period_label = resolve_period_dates(period, date_from, date_to)
    reg_clean = (region or "").strip()
    kw_clean = (keyword or "").strip()
    src_clean = (source_filter or "all").strip()
    if src_clean == "":
        src_clean = "all"

    # 메인 화면과 동일하게 6대 핵심(core_only) 기준 반영: map_domain='all'이고 official일 때 잡음 제외
    use_core_only = (norm_dom == "all" and norm_cat == "all" and src_clean != "press")

    def _fetch(src_val: str, per_val: Optional[str] = None, reg_val: Optional[str] = None) -> List[Dict[str, Any]]:
        return get_all_issues(
            region=(reg_val if reg_val is not None else reg_clean) or None,
            keyword=kw_clean or None,
            map_domain=norm_dom if norm_dom != "all" else None,
            category=norm_cat if (norm_dom == "all" and norm_cat != "all") else None,
            source_filter=src_val if (src_val and src_val != "all") else None,
            period=per_val if (per_val and per_val not in ("all", "custom")) else None,
            core_only=use_core_only if src_val != "press" else False,
            sort_by=sort_by or "importance",
            limit=0,
        )

    raw_items = _fetch(src_clean, per_val=None)
    p_low = (period or "30d").strip().lower()
    is_24h = p_low in ("24h", "today", "1d", "당일", "24시간")
    if p_low in ("all", "전체"):
        strict_filtered = list(raw_items)
    elif is_24h or p_low in ("7d", "week", "1w", "30d", "month", "1m"):
        strict_filtered = _fetch(src_clean, per_val=("24h" if is_24h else p_low))
    else:
        strict_filtered = [x for x in raw_items if _matches_period_item(x, p_low, d_from, d_to)]

    final_items = list(strict_filtered)
    fallback_notes: List[str] = []
    expanded_related_count = 0
    effective_period_label = period_label
    effective_src = src_clean

    # 1) 선택 출처가 official 등 세부 기관인데 24시간(전일포함)/선택기간 0건이면, 동일 기간 내 전체(공식+보도자료) 확인
    if len(final_items) == 0 and src_clean != "all":
        all_src_same_period = _fetch("all", per_val=("24h" if is_24h else (p_low if p_low in ("7d", "30d") else None)))
        if p_low == "custom":
            all_src_same_period = [x for x in all_src_same_period if _matches_period_item(x, p_low, d_from, d_to)]
        if all_src_same_period:
            final_items = list(all_src_same_period)
            effective_src = "all"
            src_nm = SOURCE_FILTER_LABELS_PDF.get(src_clean, src_clean)
            fallback_notes.append(
                f"선택하신 기간({period_label}) 내 [{src_nm}] 직접 매칭이 0건이어서, 동일 기간의 전체 출처(공식공고+보도자료 {len(final_items)}건)로 자동 확장했습니다."
            )

    # 2) 그래도 0건이면(전국·특정지역 모두 적용!) 최근 7일 → 최근 30일 → 전체 기간 순으로 자동 확장 (빈 PDF 원천 차단)
    if len(final_items) == 0 and p_low not in ("all", "전체"):
        for fb_p, fb_lbl in [("7d", "최근 7일"), ("30d", "최근 30일"), ("all", "전체 누적 기간")]:
            if fb_p == p_low:
                continue
            cand = _fetch(effective_src, per_val=(None if fb_p == "all" else fb_p))
            if not cand and effective_src != "all":
                cand = _fetch("all", per_val=(None if fb_p == "all" else fb_p))
                if cand:
                    effective_src = "all"
            if cand:
                final_items = list(cand)
                _, _, effective_period_label = resolve_period_dates(fb_p)
                fallback_notes.append(
                    f"선택 기간({period_label}) 내 해당 조건 신규 공고가 0건이어서, 빈 보고서 방지를 위해 [{fb_lbl}](총 {len(final_items):,}건) 기준으로 자동 확장 분석했습니다."
                )
                break

    # 3) 지구명(예: 하남교산) 직접 매칭이 적으면(6건 미만) 관할 시·군(예: 하남)의 연계 사업 보강
    parent_hint = _extract_parent_sigungu_hint(reg_clean)
    parent_total = 0
    if parent_hint:
        parent_raw = _fetch(effective_src, per_val=None, reg_val=parent_hint)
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
                    f"'{reg_clean}' 직접 공고({len(final_items) - expanded_related_count}건)에 관할 권역('{parent_hint}') 연계 공고 {expanded_related_count}건을 통합 분석했습니다."
                )

    return {
        "norm_dom": norm_dom,
        "norm_cat": norm_cat,
        "d_from": d_from,
        "d_to": d_to,
        "period_label": effective_period_label,
        "requested_period_label": period_label,
        "effective_src": effective_src,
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
    map_domain: Optional[str] = "all",
    source_filter: Optional[str] = "all",
    period: str = "30d",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    keyword: Optional[str] = None,
) -> Dict[str, Any]:
    q = _query_pdf_items_with_fallback(
        region=region,
        category=category,
        map_domain=map_domain,
        source_filter=source_filter,
        period=period,
        date_from=date_from,
        date_to=date_to,
        keyword=keyword,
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


def _evaluate_item_decision(item: Dict[str, Any], f7: Dict[str, Any]) -> Dict[str, str]:
    """개별 안건에 대한 의사결정 등급·권장 액션·근거 한 줄 생성"""
    score = int(item.get("importance_score") or 70)
    stars = int(item.get("importance_stars") or 3)
    stage = item.get("stage") or "2단계_타당성환경"
    src = str(item.get("source") or "")
    cat = str(item.get("category") or "")
    is_press = ("보도자료" in src)

    if is_press:
        if score >= 82:
            return {
                "signal": "🟡 선별 추적 (보도자료)",
                "color": "#b45309",
                "bg": "#fef3c7",
                "action": "정책 방향성 선행 포착 — 공식 고시·지형도면 확정 전까지 추격매수 자제, 후보지 리스트업 권장",
            }
        return {
            "signal": "⚪ 참고·관망 (보도자료)",
            "color": "#475569",
            "bg": "#f1f5f9",
            "action": "언론·보도 단계 참고 자료 — 지자체 공식 공람·고시 전환 여부 추적 필요",
        }

    if stage == "4단계_설계보상":
        return {
            "signal": "🟢 보상·실전 대응",
            "color": "#065f46",
            "bg": "#d1fae5",
            "action": "사업 확정·보상 임박 구간 — 편입 필지 보상수익률 계산 및 인접 비편입 수혜지 경공매 즉시 검토",
        }
    if stage == "3단계_입안열람" or (stars >= 4 and score >= 80):
        return {
            "signal": "🟢 적극 선점 검토",
            "color": "#065f46",
            "bg": "#dcfce7",
            "action": (
                "권리산정기준일 통과 물건 및 경매 특례(토지거래허가 제외) 집중 공략 골든타임"
                if "재개발" in cat
                else "노선·지구 경계 윤곽 공개 구간 — 핵심 반경(역사 500m·IC 1~3km·지구 외곽) 저평가 경공매 선점 유망"
            ),
        }
    if stage == "2단계_타당성환경":
        return {
            "signal": "🟡 전략 추적·선별",
            "color": "#92400e",
            "bg": "#fef3c7",
            "action": "타당성·환경협의 핵심 관문 — 공람·본안 통과 추적 및 대안 노선/경계 변동 리스크 분산 접근",
        }
    return {
        "signal": "🔵 장기 관점 리스트업",
        "color": "#1e40af",
        "bg": "#dbeafe",
        "action": "초기 구상·용역 단계 — 단기 시세 반영보다 중장기 수혜 축 파악 및 저가 토지 모니터링 권장",
    }


def _build_executive_summary_html(
    region_label: str,
    theme_label: str,
    period_label: str,
    items: List[Dict[str, Any]],
    dom_counts: Dict[str, int],
    stage_counts: Dict[str, int],
    fallback_notes: List[str],
    norm_dom: str = "all",
) -> str:
    """보고서 맨 앞 [SECTION Ⅰ. 종합 전략 총평 & 투자 의사결정 결론] HTML 생성"""
    esc = html.escape
    total = len(items)
    if total == 0:
        return ""

    # 1) 핵심 KPI 지표
    star5_cnt = sum(1 for x in items if (x.get("importance_stars") or 0) >= 5)
    star4_cnt = sum(1 for x in items if (x.get("importance_stars") or 0) >= 4)
    press_cnt = sum(1 for x in items if "보도자료" in str(x.get("source") or ""))
    official_cnt = total - press_cnt
    avg_score = round(sum((it.get("importance_score") or 70) for it in items) / max(1, total), 1)

    st1 = stage_counts.get("1단계_구상발주", 0)
    st2 = stage_counts.get("2단계_타당성환경", 0)
    st3 = stage_counts.get("3단계_입안열람", 0)
    st4 = stage_counts.get("4단계_설계보상", 0)
    actionable_cnt = st3 + st4

    # 2) 신호등 종합 판정
    if official_cnt > 0 and (star5_cnt >= 1 or actionable_cnt >= max(2, int(total * 0.25)) or avg_score >= 82):
        verdict_badge = "🟢 적극 선점·실전 검토 구간 (GO)"
        verdict_bg = "#ecfdf5"
        verdict_bd = "#059669"
        verdict_col = "#065f46"
        verdict_msg = (
            f"공식 인허가·고시 공고 {official_cnt:,}건(★4 이상 {star4_cnt:,}건, 입안·보상 핵심단계 {actionable_cnt:,}건)이 집중 감지되었습니다. "
            f"아래 TOP 5 우선순위 안건을 중심으로 경공매·NPL 저평가 매물과 토지보상 수혜 권역을 즉시 교차 점검하는 전략이 유효합니다."
        )
    elif official_cnt == 0 and press_cnt > 0:
        verdict_badge = "🟡 정책 동향 추적 구간 (WATCH · 보도자료 중심)"
        verdict_bg = "#fffbeb"
        verdict_bd = "#d97706"
        verdict_col = "#92400e"
        verdict_msg = (
            f"감지된 {total:,}건이 국토부·지자체 보도자료 중심입니다. 개발 방향성 선행 파악에는 유용하나, "
            f"실제 매수·입찰은 공식 고시·지형도면·권리산정기준일 확인 후 단계적으로 진입하시기 바랍니다."
        )
    else:
        verdict_badge = "🟡 선별 추적·중장기 전략 구간 (SELECTIVE)"
        verdict_bg = "#eff6ff"
        verdict_bd = "#2563eb"
        verdict_col = "#1e3a8a"
        verdict_msg = (
            f"타당성·환경협의 및 초기 구상 단계({st1 + st2:,}건) 비중이 높아 단기 추격매수보다 핵심 집중 권역의 "
            f"후보지 리스트업 및 공람·예타 통과 시그널 추적 전략이 적합합니다."
        )

    # 3) 자금·호재 집중 권역 TOP 5 집계
    reg_counter: Dict[str, int] = {}
    for it in items:
        r_raw = (it.get("region") or "전국").strip()
        r_key = r_raw.split()[0] if r_raw else "전국"
        if r_key in ("전국", "미정", "기타", "민간투자시", ""):
            continue
        reg_counter[r_key] = reg_counter.get(r_key, 0) + 1
    top_regions = sorted(reg_counter.items(), key=lambda kv: -kv[1])[:5]
    if top_regions:
        max_rc = top_regions[0][1]
        reg_bars_html = "".join(
            f"""
            <div style="display:flex; align-items:center; gap:6px; margin-bottom:3px; font-size:8.4px;">
                <span style="width:68px; font-weight:800; color:#0f172a; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">{esc(rk)}</span>
                <div style="flex:1; background:#e2e8f0; height:8px; border-radius:4px; overflow:hidden;">
                    <div style="width:{max(10, int(rc / max_rc * 100))}%; height:100%; background:#2563eb; border-radius:4px;"></div>
                </div>
                <span style="width:52px; text-align:right; font-weight:800; color:#1e3a8a;">{rc}건 ({int(rc/total*100)}%)</span>
            </div>
            """
            for rk, rc in top_regions
        )
    else:
        reg_bars_html = '<div style="font-size:8.4px; color:#64748b;">전국 단위 상위계획 및 광역 공고 중심</div>'

    # 4) 임박 마감 일정 TOP 3
    upcoming = sorted(
        [it for it in items if not it.get("is_past") and it.get("completion_date")],
        key=lambda x: x.get("completion_date") or "9999-99-99",
    )[:3]
    if upcoming:
        deadline_html = "".join(
            f'<div style="margin-bottom:2px;">• <strong style="color:#b91c1c;">{esc(u.get("completion_date"))} ({esc(u.get("dday_label") or "-")})</strong> · {esc((u.get("title") or "")[:54])}</div>'
            for u in upcoming
        )
    else:
        deadline_html = '<div style="color:#64748b;">단기 마감 공고 없음 (중장기 인허가·협의·시공 단계)</div>'

    # 5) 테마 분포 요약
    sorted_doms = sorted(dom_counts.items(), key=lambda kv: -kv[1])
    top_doms_txt = ", ".join(f"{MAP_DOMAIN_LABELS_PDF.get(k, k)}({v}건)" for k, v in sorted_doms if v > 0)[:160] or theme_label

    fb_banner = ""
    if fallback_notes:
        fb_banner = f"""
        <div style="background:#fffbeb; border:1px solid #f59e0b; border-left:4px solid #d97706; border-radius:6px; padding:7px 10px; margin-bottom:10px; font-size:8.6px; color:#92400e;">
            <strong>ℹ️ 자동 보정·통합 분석 안내:</strong> {' '.join(esc(n) for n in fallback_notes)}
        </div>
        """

    return f"""
    {fb_banner}
    <div style="background:{verdict_bg}; border:1.5px solid {verdict_bd}; border-left:5px solid {verdict_bd}; border-radius:8px; padding:10px 13px; margin-bottom:11px; page-break-inside:avoid;">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">
            <span style="font-size:10.5px; font-weight:900; color:{verdict_col};">📌 종합 의사결정 판정: {verdict_badge}</span>
            <span style="font-size:8.4px; font-weight:800; color:#334155;">공식공고 {official_cnt:,}건 · 보도자료 {press_cnt:,}건 · 평균 중요도 {avg_score}점</span>
        </div>
        <div style="font-size:8.9px; color:#1e293b; line-height:1.5;">{esc(verdict_msg)}</div>
    </div>

    <div style="display:grid; grid-template-columns:1.05fr 1fr; gap:10px; margin-bottom:12px; page-break-inside:avoid;">
        <div style="background:#f8fafc; border:1px solid #cbd5e1; border-radius:7px; padding:9px 11px;">
            <div style="font-size:9.3px; font-weight:900; color:#1e3a8a; border-bottom:1px solid #cbd5e1; padding-bottom:4px; margin-bottom:6px;">
                🗺️ 호재·개발 집중 권역 TOP 5 ({esc(region_label)})
            </div>
            {reg_bars_html}
        </div>
        <div style="background:#f8fafc; border:1px solid #cbd5e1; border-radius:7px; padding:9px 11px;">
            <div style="font-size:9.3px; font-weight:900; color:#5b21b6; border-bottom:1px solid #cbd5e1; padding-bottom:4px; margin-bottom:6px;">
                ⏱️ 추진단계 분포 &amp; 주요 마감 일정
            </div>
            <div style="font-size:8.4px; margin-bottom:5px; color:#334155;">
                1단계 구상·발주 <strong>{st1}건</strong> · 2단계 타당성·환경 <strong>{st2}건</strong> · 3단계 입안·열람 <strong>{st3}건</strong> · 4단계 설계·보상 <strong>{st4}건</strong>
            </div>
            <div style="font-size:8.3px; color:#1e293b; line-height:1.45;">
                {deadline_html}
            </div>
        </div>
    </div>
    <div style="font-size:8.3px; color:#475569; margin:-6px 0 10px 2px;">
        <strong>• 분석 범위 요약:</strong> [{esc(period_label)}] · [{esc(theme_label)}] · 분야별 분포: {esc(top_doms_txt)} · ★5 최핵심 {star5_cnt}건 / ★4+ 주요 {star4_cnt}건
    </div>
    """


def build_analytics_pdf_bytes(
    region: Optional[str] = None,
    category: Optional[str] = "all",
    map_domain: Optional[str] = "all",
    source_filter: Optional[str] = "all",
    period: str = "30d",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    keyword: Optional[str] = None,
    sort_by: str = "importance",
    max_cards: int = 30,
) -> Tuple[bytes, str, Dict[str, Any]]:
    """
    6대 핵심 테마·지역별·기간별(오늘/최근1주일/한달/전체) 의사결정형 종합 심층 분석 정식 A4 PDF 생성.
    반환: (pdf_bytes, suggested_filename, meta_summary)
    """
    q = _query_pdf_items_with_fallback(
        region=region,
        category=category,
        map_domain=map_domain,
        source_filter=source_filter,
        period=period,
        date_from=date_from,
        date_to=date_to,
        keyword=keyword,
        sort_by=sort_by,
    )
    norm_dom = q["norm_dom"]
    norm_cat = q["norm_cat"]
    period_label = q["period_label"]
    filtered = q["final_items"]
    fallback_notes = q["fallback_notes"]
    eff_src = q["effective_src"]

    total_matched = len(filtered)

    # 6대 핵심 테마별 & 단계별 집계
    dom_order = ["ROAD", "RAIL", "REDEV", "INDUSTRIAL", "PUBLIC_HOUSING", "URBAN_DEV"]
    dom_counts = {k: 0 for k in dom_order}
    stage_counts = {k: 0 for k in STAGE_META.keys()}
    for it in filtered:
        md = str(it.get("map_domain") or "").upper()
        if md in dom_counts:
            dom_counts[md] += 1
        else:
            # 카테고리 기반 보조 매핑
            c_txt = str(it.get("category") or "")
            if "도로" in c_txt:
                dom_counts["ROAD"] += 1
            elif "철도" in c_txt:
                dom_counts["RAIL"] += 1
            elif "재개발" in c_txt:
                dom_counts["REDEV"] += 1
            elif "산업" in c_txt:
                dom_counts["INDUSTRIAL"] += 1
            elif "공공주택" in str(it.get("title") or "") or "신도시" in str(it.get("title") or ""):
                dom_counts["PUBLIC_HOUSING"] += 1
            else:
                dom_counts["URBAN_DEV"] += 1
        st = it.get("stage") if it.get("stage") in stage_counts else "2단계_타당성환경"
        stage_counts[st] += 1

    # 심층 분석 대상 상위 max_cards건 선정
    top_items = filtered[:max_cards]
    orig_map = _enrich_originals_for_pdf(top_items, max_live_fetch=16)

    esc = html.escape
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    region_label = (region or "").strip() or "전국 전체"
    if norm_dom != "all":
        theme_label = MAP_DOMAIN_LABELS_PDF.get(norm_dom, norm_dom)
    elif norm_cat != "all":
        theme_label = norm_cat
    else:
        theme_label = "전체 6대 핵심 개발 (도로·철도·재개발·산단·공공/일반택지)"
    src_label = SOURCE_FILTER_LABELS_PDF.get(eff_src, eff_src)

    # 1) 6대 핵심 테마 KPI 바 HTML
    cat_pills_html = "".join(
        f"""
        <div class="stat-pill {'active-pill' if norm_dom == dk else ''}">
            <div class="sp-label">{esc(MAP_DOMAIN_LABELS_PDF[dk])}</div>
            <div class="sp-val">{dom_counts[dk]:,}건</div>
        </div>
        """
        for dk in dom_order
    )

    # 2) Executive Summary (SECTION Ⅰ)
    exec_summary_html = _build_executive_summary_html(
        region_label=region_label,
        theme_label=theme_label,
        period_label=period_label,
        items=filtered,
        dom_counts=dom_counts,
        stage_counts=stage_counts,
        fallback_notes=fallback_notes,
        norm_dom=norm_dom,
    )

    # 3) 개별 7대 심층 + 의사결정 판정 사전 계산 (TOP 5 비교표 & 본문 카드 공용)
    enriched_top: List[Tuple[Dict[str, Any], Dict[str, Any], Dict[str, str]]] = []
    for it in top_items:
        f7 = _extract_7_factors(it, orig_map.get(int(it["id"]), ""))
        dec = _evaluate_item_decision(it, f7)
        enriched_top.append((it, f7, dec))

    # 4) SECTION Ⅱ: 투자 우선순위 TOP 5 핵심 안건 의사결정 비교 매트릭스
    top5_rows = "".join(
        f"""
        <tr>
            <td style="text-align:center; font-weight:900; color:#1e3a8a;">TOP {idx}</td>
            <td>
                <a href="{esc(it.get('url') or '#')}" style="color:#0f172a; font-weight:800; text-decoration:none;">{esc((it.get('title') or '')[:64])}</a>
                <div style="font-size:8px; color:#64748b; margin-top:2px;">{esc(it.get('region') or '전국')} · {esc(it.get('source') or '')} · ★{it.get('importance_stars') or 3} ({it.get('importance_score') or 0}점)</div>
            </td>
            <td style="font-size:8.3px;">
                <strong>{esc(STAGE_META.get(it.get('stage') or '', {}).get('label', it.get('stage') or '-'))}</strong><br>
                <span style="color:#047857;">{esc(f7['completion_horizon'][:32])}</span>
            </td>
            <td style="font-size:8.2px; color:#334155;">{esc(f7['business_scale'][:48])}</td>
            <td style="font-size:8.2px;">
                <span style="display:inline-block; padding:2px 6px; border-radius:4px; font-weight:800; background:{dec['bg']}; color:{dec['color']}; margin-bottom:2px;">{esc(dec['signal'])}</span>
                <div style="color:#334155; line-height:1.35;">{esc(dec['action'][:72])}</div>
            </td>
        </tr>
        """
        for idx, (it, f7, dec) in enumerate(enriched_top[:5], 1)
    ) or '<tr><td colspan="5" style="text-align:center; padding:14px; color:#64748b;">비교 대상 안건이 없습니다.</td></tr>'

    # 5) SECTION Ⅲ: 선택 테마(또는 최다 테마) 실전 의사결정 체크리스트 & 치명 리스크 매트릭스
    dominant_dom = norm_dom if norm_dom in DOMAIN_DECISION_MATRIX else max(dom_order, key=lambda k: dom_counts[k])
    dom_matrix = DOMAIN_DECISION_MATRIX.get(dominant_dom, DOMAIN_DECISION_MATRIX["REDEV"])
    dom_matrix_title = MAP_DOMAIN_LABELS_PDF.get(dominant_dom, "핵심 개발")
    chk_list_html = "".join(
        f'<div style="margin-bottom:4px; font-size:8.6px; color:#0f172a;">☐ &nbsp;{esc(c)}</div>'
        for c in dom_matrix["checklist"]
    )
    fatal_list_html = "".join(
        f'<div style="margin-bottom:5px; font-size:8.6px; color:#7f1d1d;">⛔ &nbsp;{esc(r)}</div>'
        for r in dom_matrix["fatal_risks"]
    )

    # 6) SECTION Ⅳ: 주요 안건별 심층 브리핑 (7대 항목 + ⑧ 의사결정 의견)
    detail_cards_html = []
    for idx, (it, f7, dec) in enumerate(enriched_top, 1):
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
                    <span class="badge-cat">{esc(MAP_DOMAIN_LABELS_PDF.get(str(it.get('map_domain') or '').upper(), it.get('category') or ''))}</span>
                    <span class="badge-src">{esc(it.get('source') or '')}</span>
                    <span class="badge-reg">{esc(it.get('region') or '전국')}</span>
                    <span style="background:{dec['bg']}; color:{dec['color']}; font-weight:800; font-size:8px; padding:2px 6px; border-radius:4px;">{esc(dec['signal'])}</span>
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
                        <td colspan="3" style="font-size:8.8px; color:#334155;">{' → '.join(esc(s) for s in f7['procedure_steps'])}</td>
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
                    <tr>
                        <th style="background:#eff6ff; color:#1e3a8a;">⑧ 의사결정 의견</th>
                        <td colspan="3" style="background:#f8fafc; font-weight:700; color:{dec['color']};">[{esc(dec['signal'])}] {esc(dec['action'])}</td>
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
        '해당 필터 조건에 일치하는 상세 사업 공고가 없습니다. 기간 프리셋(최근 1주일 / 최근 한달 / 전체) 또는 출처를 [전체]로 조정해 보세요.</div>'
    )

    # 7) SECTION Ⅴ: 일자별 타임라인 총괄표 (최대 50건)
    timeline_sorted = sorted(
        filtered,
        key=lambda x: (x.get("review_date") or x.get("scanned_date") or "", x.get("importance_score") or 0),
        reverse=True,
    )[:50]
    timeline_rows = "".join(
        f"""
        <tr>
            <td style="text-align:center; font-weight:700; white-space:nowrap;">{esc(it.get('review_date') or it.get('scanned_date') or '-')}</td>
            <td style="text-align:center; white-space:nowrap; color:#b91c1c; font-weight:700;">{esc(it.get('completion_date') or '-')}<br><span style="font-size:8px; color:#64748b;">({esc(it.get('dday_label') or '-')})</span></td>
            <td style="text-align:center; font-weight:700; color:#1d4ed8;">{esc(MAP_DOMAIN_LABELS_PDF.get(str(it.get('map_domain') or '').upper(), it.get('category') or '-'))}</td>
            <td>
                <a href="{esc(it.get('url') or '#')}" style="color:#0f172a; font-weight:700; text-decoration:none;">{esc(it.get('title') or '')}</a>
                <div style="font-size:8.2px; color:#64748b; margin-top:2px;">{esc(it.get('source') or '')} · {esc(it.get('region') or '')} {('· No.' + esc(it.get('notice_no') or '')) if it.get('notice_no') else ''}</div>
            </td>
            <td style="text-align:center; font-weight:800; color:#d97706;">★{it.get('importance_stars') or 3}<br><span style="font-size:8px; color:#475569;">({it.get('importance_score') or 0}점)</span></td>
        </tr>
        """
        for it in timeline_sorted
    ) or '<tr><td colspan="5" style="text-align:center; padding:18px; color:#64748b;">선택하신 조건에 해당하는 공고가 없습니다.</td></tr>'

    html_doc = f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<title>6대 핵심 개발계획 투자 의사결정 심층 보고서</title>
<style>
    @page {{
        size: A4 portrait;
        margin: 13mm 11mm 14mm 11mm;
    }}
    * {{ box-sizing: border-box; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }}
    body {{
        font-family: 'NanumBarunGothic', 'NanumGothic', 'Malgun Gothic', sans-serif;
        color: #0f172a;
        background: #ffffff;
        margin: 0;
        font-size: 9.8px;
        line-height: 1.48;
    }}
    .cover-header {{
        background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 60%, #312e81 100%);
        color: #ffffff;
        border-radius: 10px;
        padding: 16px 20px;
        margin-bottom: 12px;
    }}
    .cover-sub {{
        font-size: 8.2px;
        letter-spacing: 0.8px;
        color: #7dd3fc;
        font-weight: 700;
        margin-bottom: 4px;
    }}
    .cover-title {{
        font-size: 17px;
        font-weight: 900;
        margin: 0 0 8px 0;
        letter-spacing: -0.4px;
    }}
    .cover-meta {{
        display: grid;
        grid-template-columns: repeat(2, 1fr);
        gap: 4px 16px;
        font-size: 9px;
        color: #e2e8f0;
        border-top: 1px solid rgba(255,255,255,0.2);
        padding-top: 8px;
    }}
    .kpi-strip {{
        display: grid;
        grid-template-columns: repeat(6, 1fr);
        gap: 6px;
        margin-bottom: 12px;
    }}
    .stat-pill {{
        background: #f8fafc;
        border: 1px solid #cbd5e1;
        border-top: 3px solid #2563eb;
        border-radius: 6px;
        padding: 6px 5px;
        text-align: center;
    }}
    .stat-pill.active-pill {{
        background: #eff6ff;
        border: 1.5px solid #2563eb;
        border-top: 3.5px solid #1d4ed8;
    }}
    .sp-label {{ font-size: 7.9px; color: #475569; font-weight: 700; }}
    .sp-val {{ font-size: 12.5px; color: #0f172a; font-weight: 900; margin-top: 2px; }}
    .section-bar {{
        background: #0f172a;
        color: #ffffff;
        padding: 6.5px 11px;
        border-radius: 6px;
        font-size: 10.5px;
        font-weight: 800;
        margin: 13px 0 8px 0;
        display: flex;
        justify-content: space-between;
        align-items: center;
        page-break-after: avoid;
    }}
    .section-bar span.sub {{ font-size: 8.2px; color: #93c5fd; font-weight: 600; }}
    table.summary-tbl {{
        width: 100%;
        border-collapse: collapse;
        font-size: 8.7px;
        margin-bottom: 11px;
    }}
    table.summary-tbl th {{
        background: #f1f5f9;
        color: #0f172a;
        border: 1px solid #cbd5e1;
        padding: 5.5px 5px;
        font-weight: 800;
    }}
    table.summary-tbl td {{
        border: 1px solid #e2e8f0;
        padding: 5px 6px;
        vertical-align: middle;
    }}
    table.summary-tbl tr {{ page-break-inside: avoid; }}
    .proj-card {{
        border: 1.2px solid #94a3b8;
        border-radius: 8px;
        padding: 9px 11px;
        margin-bottom: 10px;
        background: #ffffff;
        page-break-inside: avoid;
    }}
    .proj-head {{
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 5px;
        margin-bottom: 5px;
    }}
    .proj-head-left, .proj-head-right {{ display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }}
    .badge-num {{ background: #0f172a; color: #fff; font-weight: 800; font-size: 8.3px; padding: 2px 6px; border-radius: 4px; }}
    .badge-cat {{ background: #dbeafe; color: #1d4ed8; font-weight: 800; font-size: 8.3px; padding: 2px 6px; border-radius: 4px; }}
    .badge-src {{ background: #ede9fe; color: #6d28d9; font-weight: 700; font-size: 7.9px; padding: 2px 6px; border-radius: 4px; }}
    .badge-reg {{ background: #f1f5f9; color: #334155; font-weight: 700; font-size: 7.9px; padding: 2px 6px; border-radius: 4px; }}
    .badge-star {{ background: #fef3c7; color: #b45309; font-weight: 800; font-size: 8.3px; padding: 2px 6px; border-radius: 4px; }}
    .badge-date {{ font-size: 8px; color: #475569; font-weight: 700; }}
    .proj-title {{
        font-size: 11px;
        font-weight: 800;
        color: #0f172a;
        margin: 3px 0 6px 0;
        line-height: 1.35;
    }}
    .step-strip {{
        display: grid;
        grid-template-columns: repeat(6, 1fr);
        gap: 3px;
        margin-bottom: 6px;
    }}
    .step-item {{
        font-size: 7.3px;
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
        font-size: 8.8px;
    }}
    table.factor-table th {{
        width: 15%;
        background: #f8fafc;
        color: #1e293b;
        border: 1px solid #cbd5e1;
        padding: 4.5px 6px;
        text-align: left;
        font-weight: 800;
        vertical-align: top;
        white-space: nowrap;
    }}
    table.factor-table td {{
        border: 1px solid #cbd5e1;
        padding: 4.5px 7px;
        vertical-align: top;
        line-height: 1.44;
    }}
    .proj-foot {{
        display: flex;
        justify-content: space-between;
        flex-wrap: wrap;
        gap: 6px;
        font-size: 7.9px;
        color: #64748b;
        margin-top: 5px;
        padding-top: 4px;
        border-top: 1px dashed #cbd5e1;
    }}
</style>
</head>
<body>
    <div class="cover-header">
        <div class="cover-sub">AI AUCTION EXPERTS · EXECUTIVE INVESTMENT &amp; DEVELOPMENT DECISION REPORT</div>
        <h1 class="cover-title">[{esc(theme_label)}] 투자 의사결정 종합 심층 보고서</h1>
        <div class="cover-meta">
            <div><strong>분석 테마:</strong> {esc(theme_label)}</div>
            <div><strong>분석 기간:</strong> {esc(period_label)}</div>
            <div><strong>대상 지역:</strong> {esc(region_label)}{(' · 키워드: ' + esc(keyword)) if keyword else ''}</div>
            <div><strong>총 분석 건수:</strong> {total_matched:,}건 (심층 브리핑 수록: 상위 {len(top_items)}건)</div>
            <div><strong>데이터 출처:</strong> {esc(src_label)}</div>
            <div><strong>발행 일시:</strong> {esc(now_str)} (KST)</div>
        </div>
    </div>

    <div class="kpi-strip">{cat_pills_html}</div>

    <div class="section-bar" style="margin-top:4px;">
        <span>SECTION Ⅰ. 종합 전략 총평 &amp; 투자 의사결정 결론 (Executive Decision Brief)</span>
        <span class="sub">신호등 판정 · 집중 권역 TOP 5 · 추진단계</span>
    </div>
    {exec_summary_html}

    <div class="section-bar">
        <span>SECTION Ⅱ. 투자 우선순위 TOP 5 핵심 안건 의사결정 비교표</span>
        <span class="sub">중요도·추진단계·권장 액션 한눈에 비교</span>
    </div>
    <table class="summary-tbl">
        <thead>
            <tr>
                <th style="width:48px;">순위</th>
                <th>사업명 · 지역 · 출처</th>
                <th style="width:118px;">현재 단계 / 예상 완공</th>
                <th style="width:125px;">핵심 규모·제원</th>
                <th style="width:175px;">투자 판정 &amp; 권장 액션</th>
            </tr>
        </thead>
        <tbody>{top5_rows}</tbody>
    </table>

    <div class="section-bar">
        <span>SECTION Ⅲ. [{esc(dom_matrix_title)}] 실전 의사결정 체크리스트 &amp; 회피 리스크</span>
        <span class="sub">매수·경공매 입찰 전 필수 검증 항목</span>
    </div>
    <div style="display:grid; grid-template-columns:1.25fr 0.95fr; gap:10px; margin-bottom:12px; page-break-inside:avoid;">
        <div style="background:#f0fdf4; border:1px solid #86efac; border-radius:7px; padding:9px 11px;">
            <div style="font-size:9.2px; font-weight:900; color:#065f46; border-bottom:1px solid #bbf7d0; padding-bottom:4px; margin-bottom:6px;">
                ✅ 입찰·매수 전 필수 확인 5대 체크포인트
            </div>
            {chk_list_html}
        </div>
        <div style="background:#fef2f2; border:1px solid #fca5a5; border-radius:7px; padding:9px 11px;">
            <div style="font-size:9.2px; font-weight:900; color:#991b1b; border-bottom:1px solid #fecaca; padding-bottom:4px; margin-bottom:6px;">
                ⛔ 반드시 회피해야 할 3대 치명 리스크
            </div>
            {fatal_list_html}
        </div>
    </div>

    <div class="section-bar">
        <span>SECTION Ⅳ. 주요 안건별 심층 브리핑 (7대 핵심 항목 + ⑧ 의사결정 의견)</span>
        <span class="sub">상위 {len(top_items)}건 상세 분석 (제목 클릭 시 공식 원문 이동)</span>
    </div>
    {cards_joined}

    <div class="section-bar" style="page-break-before: auto;">
        <span>SECTION Ⅴ. 전체 감지 공고 일자별 총괄표</span>
        <span class="sub">최신 검토일순 상위 {len(timeline_sorted)}건 요약</span>
    </div>
    <table class="summary-tbl">
        <thead>
            <tr>
                <th style="width:72px;">검토일자</th>
                <th style="width:76px;">완료일자(D-Day)</th>
                <th style="width:82px;">핵심 테마</th>
                <th>사업명 · 공식 공고 (클릭 시 원문 이동)</th>
                <th style="width:52px;">중요도</th>
            </tr>
        </thead>
        <tbody>
            {timeline_rows}
        </tbody>
    </table>
</body>
</html>
"""

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_content(html_doc, wait_until="load")
        pdf_bytes = page.pdf(
            format="A4",
            print_background=True,
            display_header_footer=True,
            header_template='<div style="font-size:8px;color:#64748b;width:100%;text-align:right;padding-right:12mm;">AI Auction Experts · 6대 핵심 개발계획 투자 의사결정 심층 보고서</div>',
            footer_template='<div style="font-size:8px;color:#64748b;width:100%;display:flex;justify-content:space-between;padding:0 12mm;"><span>공식 출처: EIASS · 나라장터(G2B) · KDI · 국토부 · 지자체 · LH/SH/GH/iH</span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>',
            margin={"top": "14mm", "bottom": "15mm", "left": "10mm", "right": "10mm"},
        )
        browser.close()

    safe_reg = re.sub(r'[^\w가-힣\-]', '', region_label)[:16] or "전국"
    safe_theme = re.sub(r'[^\w가-힣\-]', '', (MAP_DOMAIN_LABELS_PDF.get(norm_dom, norm_cat) if norm_dom != "all" else (norm_cat if norm_cat != "all" else "전체6대핵심")))[:16]
    p_tag = {"24h": "24시간전일포함", "today": "24시간전일포함", "1d": "24시간전일포함", "7d": "최근7일", "30d": "최근30일", "all": "전체기간"}.get((period or "30d").lower(), "기간지정")
    today_compact = datetime.now().strftime("%Y%m%d")
    filename = f"의사결정_심층보고서_{safe_reg}_{safe_theme}_{p_tag}_{today_compact}.pdf"

    meta = {
        "total_matched": total_matched,
        "cards_included": len(top_items),
        "period_label": period_label,
        "region": region_label,
        "category": theme_label,
        "map_domain": norm_dom,
        "effective_source": eff_src,
        "pdf_bytes_size": len(pdf_bytes),
    }
    return pdf_bytes, filename, meta
