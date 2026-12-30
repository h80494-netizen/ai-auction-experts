# -*- coding: utf-8 -*-
"""
탑다운 개발이슈 심층 분석기 & 분석파일(.html / JSON) 생성 엔진
- [6대 핵심 테마] -> [출처(나라장터·환경영향평가·국토부·KDI예타·지자체·보도자료)] -> [핵심지역(전체/특정지역)]
  또는 개별 공고(issue_id)에 대해:
  1) 현재 인허가·추진 단계(7단계) 및 진행률(%)
  2) 향후 진행과정 로드맵 및 단계별 소요기간
  3) 예상 착공·완공(개통·준공) 시기
  4) 해당 지역 부동산·상권·경공매 파급효과 및 핵심 리스크
  5) 실제 매칭 공고별 상세 매트릭스
  를 JSON 및 다운로드 가능한 독립 HTML(인쇄/PDF 지원) 보고서 파일로 생성합니다.
"""
import html as _html
import os
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

from crawler.early_detection_crawler import DB_PATH
from crawler.issue_scanner import (
    MAP_DOMAIN_LABELS,
    get_all_issues,
    get_issues_summary_counts,
)
from crawler.process_pipeline import PROCESS_TRACKS, classify_process_step

KST = timezone(timedelta(hours=9))

DOMAIN_TO_TRACK = {
    "ROAD": "SOC",
    "RAIL": "SOC",
    "REDEV": "REDEV",
    "INDUSTRIAL": "INDUSTRIAL",
    "PUBLIC_HOUSING": "HOUSING",
    "URBAN_DEV": "HOUSING",
}

SOURCE_EXPLAIN = {
    "all": ("전체 출처", "공식 공고와 보도자료를 모두 포함한 전체 데이터입니다."),
    "official": ("공식공고 전체", "나라장터·환경영향평가·국토부·KDI예타·지자체 고시 등 공식 행정 절차에 등록된 실제 사업 공고입니다."),
    "g2b": (
        "나라장터(조달청 입찰·발주)",
        "국가·지자체·공기업(LH/SH/국가철도공단/도로공사 등)이 실제 예산을 편성해 타당성·기본설계·실시설계·감리·시공 업체를 선정하는 발주 공고입니다. 계획 문서를 넘어 '실제 돈이 집행되는' 가장 확실한 선행 신호입니다.",
    ),
    "eiass_all": (
        "환경영향평가시스템(EIASS)",
        "개발사업이 노선·지구 경계를 구체화하여 전략환경영향평가(초기 입지 확정) 또는 본 환경영향평가(실시계획·착공 직전) 협의를 거치는 공식 인허가 단계입니다.",
    ),
    "molit": (
        "국토교통부(국가계획·고시)",
        "제5차 국가철도망·고속도로 건설계획·공공주택지구 지정 등 국가 최상위 법정계획 및 고시 자료로, 중장기 대형 개발축의 방향을 결정합니다.",
    ),
    "kdi": (
        "KDI 예비타당성조사",
        "총사업비 500억 원 이상(국비 300억 이상) 대형 SOC·공공사업의 경제성(B/C)과 정책성(AHP)을 심사하는 핵심 관문입니다. 통과 시 사업 확정성이 급상승합니다.",
    ),
    "local": (
        "지자체 고시·공고",
        "서울시·경기도·인천시 등 광역 및 기초 지자체가 직접 고시하는 정비구역 지정, 도시관리계획 결정, 실시계획 인가, 보상계획 열람공고 등 지역 밀착형 확정 절차입니다.",
    ),
    "public_corp": (
        "공공기관(LH·SH·GH·iH·한국부동산원·HUG)",
        "LH·SH·GH·iH 등 주택·도시개발 공기업과 한국부동산원(청약홈·보상)·HUG(보증·주택공급)·산업단지공단의 공식 분양·임대·토지보상·산업단지 공급 공고입니다.",
    ),
    "corp_lh": (
        "LH 한국토지주택공사 (분양·임대·토지보상·산단)",
        "LH 청약플러스(공공분양·지분적립형·임대주택·토지/산업단지)와 LH 본사 공모·토지보상·민간참여 공공주택 공식 공고입니다.",
    ),
    "corp_sh": (
        "SH 서울주택도시공사 (서울 분양·임대·보상)",
        "서울주택도시공사의 공공분양·미리내집(장기전세)·행복주택·매입임대·보상/이주·토지 공급 공식 공고입니다.",
    ),
    "corp_gh": (
        "GH 경기주택도시공사 (경기 분양·임대·산단)",
        "경기주택도시공사의 공공분양·임대주택·산업단지·지식산업센터·토지 공급 공식 공고입니다.",
    ),
    "corp_ih": (
        "iH 인천도시공사 (인천 분양·임대·토지)",
        "인천도시공사의 검단·영종·인천권 주택분양·임대·토지 공급 및 도시개발 공식 공고입니다.",
    ),
    "corp_reb": (
        "한국부동산원 (청약홈 분양·토지보상)",
        "한국부동산원 청약홈의 3기 신도시 공공분양·본청약(고양창릉 등) 및 보상수탁 감정평가법인 선정 공식 공고입니다.",
    ),
    "corp_hug": (
        "HUG 주택도시보증공사 (보증·주택공급)",
        "주택도시보증공사의 분양/임대보증·주택공급 펀드·공공지원민간임대·전세피해·승계공사 공식 공고입니다.",
    ),
    "corp_etc": (
        "기타 지방도시공사·산업단지공단·국가공단",
        "한국산업단지공단·지방도시개발공사·국가철도공단·한국도로공사 등의 공식 개발·보상·발주 공고입니다.",
    ),
    "press": (
        "보도자료·언론동향",
        "국토부·지자체 공식 발표 및 정책 브리핑 자료로, 공식 고시 직전의 정책 방향과 추진 의지를 빠르게 포착할 수 있습니다.",
    ),
}

# 4대 트랙 × 7단계별 잔여 소요기간(개월 범위: min_m, max_m) 및 실무 해설
TRACK_STEP_TIMING: Dict[str, Dict[int, Dict[str, Any]]] = {
    "SOC": {
        1: {"step_m": (12, 24), "to_start_m": (48, 78), "to_done_m": (96, 150), "meaning": "국가철도망·도로망 상위계획 반영 및 사전타당성 단계로 장기 개발축의 출발점입니다."},
        2: {"step_m": (10, 18), "to_start_m": (36, 60), "to_done_m": (84, 132), "meaning": "KDI 예비타당성조사(또는 예타면제) 통과 여부가 사업 운명을 가르는 핵심 분기점입니다."},
        3: {"step_m": (12, 18), "to_start_m": (24, 42), "to_done_m": (72, 114), "meaning": "기본계획 수립 및 전략환경영향평가 단계로 노선과 예정역·IC 윤곽이 처음 드러납니다."},
        4: {"step_m": (10, 16), "to_start_m": (18, 30), "to_done_m": (60, 96), "meaning": "기본설계 발주 단계로 정거장 출입구·교차로 위치가 구체화되며 수혜 반경이 압축됩니다."},
        5: {"step_m": (12, 18), "to_start_m": (8, 18), "to_done_m": (48, 84), "meaning": "실시설계 및 본 환경영향평가 단계로 착공 직전 설계 확정 구간입니다."},
        6: {"step_m": (6, 12), "to_start_m": (3, 10), "to_done_m": (36, 72), "meaning": "실시계획 승인·고시 및 도로구역/철도사업 확정 단계로 토지보상과 착공이 임박했습니다."},
        7: {"step_m": (36, 66), "to_start_m": (0, 3), "to_done_m": (24, 60), "meaning": "토지보상 집행·시공사 선정·실착공 단계로 개통 시점까지 단계적 시세 재평가가 진행됩니다."},
    },
    "REDEV": {
        1: {"step_m": (12, 24), "to_start_m": (72, 108), "to_done_m": (108, 156), "meaning": "정비기본계획·안전진단·신속통합기획 후보지 단계로 초기 사업성 검토 구간입니다."},
        2: {"step_m": (12, 18), "to_start_m": (54, 84), "to_done_m": (90, 126), "meaning": "정비구역 지정·고시 단계로 구역 경계와 용적률·건폐율 등 개발 청사진이 확정됩니다."},
        3: {"step_m": (12, 18), "to_start_m": (42, 66), "to_done_m": (78, 108), "meaning": "추진위·조합설립인가 및 시공사 선정 단계로 사업 추진 주체가 본격 가동됩니다."},
        4: {"step_m": (12, 20), "to_start_m": (24, 42), "to_done_m": (60, 84), "meaning": "사업시행계획인가 단계로 건축계획·세대수·환경/교통영향평가가 최종 확정됩니다."},
        5: {"step_m": (6, 12), "to_start_m": (18, 30), "to_done_m": (54, 72), "meaning": "종전자산 감정평가 및 조합원 분양신청 단계로 권리가액·프리미엄이 가시화됩니다."},
        6: {"step_m": (12, 18), "to_start_m": (6, 15), "to_done_m": (42, 54), "meaning": "관리처분계획인가 단계로 동·호수 및 추가분담금이 확정되며 이주·철거로 진입합니다."},
        7: {"step_m": (30, 42), "to_start_m": (0, 3), "to_done_m": (24, 40), "meaning": "이주·철거 완료 및 착공·일반분양·준공 단계로 신축 입주 프리미엄이 실현됩니다."},
    },
    "HOUSING": {
        1: {"step_m": (10, 18), "to_start_m": (48, 72), "to_done_m": (84, 120), "meaning": "공공주택지구·도시개발 후보지 공람 및 주민의견청취 단계로 사업 윤곽이 공개됩니다."},
        2: {"step_m": (12, 18), "to_start_m": (36, 60), "to_done_m": (72, 108), "meaning": "지구지정 고시 및 전략환경영향평가 단계로 택지 경계와 개발 규모가 법적으로 확정됩니다."},
        3: {"step_m": (12, 18), "to_start_m": (24, 42), "to_done_m": (60, 96), "meaning": "지구계획·개발계획 승인 단계로 토지이용계획(주거·상업·공원·광역교통)이 구체화됩니다."},
        4: {"step_m": (8, 14), "to_start_m": (18, 30), "to_done_m": (54, 84), "meaning": "본 환경영향평가·교통영향평가 협의 단계로 최종 설계 보완이 이루어집니다."},
        5: {"step_m": (8, 12), "to_start_m": (10, 20), "to_done_m": (42, 72), "meaning": "실시계획 승인·인가 단계로 택지조성공사 착공과 보상 집행의 법적 효력이 발생합니다."},
        6: {"step_m": (12, 18), "to_start_m": (3, 12), "to_done_m": (36, 60), "meaning": "토지보상계획 공고·감정평가·협의보상 단계로 막대한 보상자금이 인근 시장에 풀립니다."},
        7: {"step_m": (30, 48), "to_start_m": (0, 3), "to_done_m": (24, 48), "meaning": "부지조성 착공·본청약·입주 단계로 신도시 생활 인프라와 주변 지가가 동반 상승합니다."},
    },
    "INDUSTRIAL": {
        1: {"step_m": (8, 14), "to_start_m": (36, 60), "to_done_m": (72, 108), "meaning": "국가·일반·첨단 산업단지 후보지 검토 및 타당성 용역 단계입니다."},
        2: {"step_m": (10, 16), "to_start_m": (24, 42), "to_done_m": (60, 90), "meaning": "산업단지 지정신청 및 합동설명회·주민공람 단계로 입주 업종과 면적이 공개됩니다."},
        3: {"step_m": (8, 14), "to_start_m": (18, 30), "to_done_m": (48, 78), "meaning": "산업단지계획 승인 고시(특례법 원스톱 인허가) 단계로 사업 추진이 확정됩니다."},
        4: {"step_m": (6, 12), "to_start_m": (12, 24), "to_done_m": (42, 66), "meaning": "본 환경영향평가·재해영향평가 협의 단계로 환경기준과 기반시설 용량이 확정됩니다."},
        5: {"step_m": (10, 16), "to_start_m": (3, 12), "to_done_m": (36, 60), "meaning": "토지·지장물 보상계획 공고 및 협의보상 단계로 인근 대토·이주 수요가 집중됩니다."},
        6: {"step_m": (24, 36), "to_start_m": (0, 3), "to_done_m": (24, 48), "meaning": "부지조성·진입도로·용수·전력 기반시설 착공 단계로 기업 입주 기대감이 가시화됩니다."},
        7: {"step_m": (12, 24), "to_start_m": (0, 0), "to_done_m": (12, 30), "meaning": "산업시설용지 분양·기업 입주·준공 단계로 직주근접 배후 주거·상권 수요가 폭발합니다."},
    },
}

DOMAIN_RIPPLE_PROFILES: Dict[str, Dict[str, Any]] = {
    "ROAD": {
        "property": "신설 나들목(IC)·분기점(JCT) 및 광역간선도로 접속부 반경 1~3km 내 공장·물류창고·근린생활시설·전원/택지 지가가 우선 재평가됩니다. 통상 '노선 확정(기본설계) -> 보상·착공 -> 개통 직전' 3차례 계단식 상승 패턴을 보입니다.",
        "commercial": "도심·수도권 접근 시간 단축으로 물류 거점 및 교외 복합상권이 확장되며, 기존 정체 구간 인근 주거지의 교통 할인 요인이 해소됩니다.",
        "auction": "IC 예정지 반경 2km 내 계획관리·자연녹지·준공업 토지 및 도로 접면 근린상가·공장 경매 물건의 낙찰가율이 선행 상승합니다. 단, 도로구역 직접 편입 필지는 수용 보상(공시지가 기반 감정평가) 대상이므로 편입 여부 확인이 필수입니다.",
        "risks": "총사업비 증액에 따른 타당성 재조사(타재), 환경영향평가 보완 요구(생태·소음), 민자사업 협약 지연 시 착공이 1~3년 순연될 수 있습니다.",
    },
    "RAIL": {
        "property": "예정 역사(환승역·GTX·지하철 연장) 반경 500m 초역세권 및 1km 간접역세권 아파트·오피스텔·상가 시세에 가장 강력한 프리미엄이 형성됩니다. '예타 통과 -> 기본계획/설계(출입구 확정) -> 착공 -> 개통' 단계마다 호가가 재조정됩니다.",
        "commercial": "환승 거점 중심으로 유동인구가 집중되어 역세권 중심상업·오피스 임대료와 공실 개선 효과가 두드러지며, 직주근접 외곽 주거지의 서울·업무지구 통근권 편입 효과가 큽니다.",
        "auction": "기본설계·실시설계 발주(나라장터) 구간은 출입구 윤곽이 잡히면서도 시세에 100% 반영되기 전이라 경·공매 저가 매수 효율이 가장 높습니다. 역세권 구축 아파트·꼬마빌딩·지분/NPL 물건의 명도 후 보유 전략이 유효합니다.",
        "risks": "지자체 간 역사 위치·노선 갈등, 지하 안전/환경 협의 지연, 민자·재정 분담 협의 지연으로 실제 개통 시기가 초기 발표보다 2~4년 늦어지는 사례가 잦아 자금 보유 여력이 중요합니다.",
    },
    "REDEV": {
        "property": "노후 저층 주거지가 신축 대단지 아파트로 탈바꿈하며 인근 구도심 전체의 시세 상한선을 끌어올립니다. 구역지정·조합설립·사업시행인가·관리처분인가 등 인허가 관문을 넘을 때마다 프리미엄(P)이 단계적으로 상승합니다.",
        "commercial": "철거·이주 기간에는 일시적으로 기존 골목상권이 위축되나, 인근 지역 전세·월세 이주수요가 급증하며 준공 후에는 대단지 배후 신축 상권으로 재편됩니다.",
        "auction": "경·공매 입찰 시 '투기과열지구 조합원 지위 양도 제한', '권리산정기준일 이후 지분 쪼개기(현금청산 리스크)', '추정 분담금'을 반드시 검증해야 합니다. 사업시행인가~관리처분 직전 물건은 불확실성이 줄어든 실전 공략 구간입니다.",
        "risks": "공사비 상승에 따른 조합원 추가분담금 급증, 조합 내분 및 소송, 일반분양가 규제 또는 미분양 리스크가 사업 속도를 크게 좌우합니다.",
    },
    "INDUSTRIAL": {
        "property": "국가·첨단 산업단지(반도체·바이오·이차전지 등) 지정 시 대규모 앵커기업과 협력사 유입으로 반경 3~10km 배후 주거지(아파트·오피스텔·원룸)와 산업지원 용지 지가가 구조적으로 상승합니다.",
        "commercial": "상주 근로자 및 협력업체 임직원 유입으로 직주근접 먹자상권·숙박·지식산업센터·물류 수요가 장기적으로 확대됩니다.",
        "auction": "산단 토지보상 개시 시점에 풀리는 막대한 현금 보상자금이 인근 토지(대토 수요)와 수익형 부동산으로 재유입됩니다. 산단 진입도로변 공장·창고·근린주택 경매 물건의 실수요 낙찰 경쟁이 높아집니다.",
        "risks": "전력·용수 등 핵심 인프라 공급 지연, 글로벌 업황 변동에 따른 앵커기업 투자 속도 조절, 과잉 공급 지역의 미분양 리스크를 점검해야 합니다.",
    },
    "PUBLIC_HOUSING": {
        "property": "공공택지지구·신도시 지정은 대규모 주거 공급과 광역교통개선대책(철도·도로)이 패키지로 추진되어 자족도시형 생활권을 형성합니다. 보상 단계에서 인근 비편입지 지가가 먼저 반응하고, 본청약·입주 전후로 주변 구축 시세와 키맞추기가 일어납니다.",
        "commercial": "택지지구 내 중심상업지 분양가가 높게 형성되는 반면, 지구 외곽 연접 기존 상권이나 진입로 근생 물건이 상대적 가격 메리트를 얻는 경우가 많습니다.",
        "auction": "지구 경계 연접지(비편입 토지·근린시설)와 광역교통 개선 수혜 구축 아파트가 핵심 타깃입니다. 지구 내부 필지는 수용 보상(협의양도인 택지·이주자택지 자격 요건 확인 필요) 관점으로 접근해야 합니다.",
        "risks": "토지보상 협의 지연, 광역교통망 후행 착공(선입주·후교통 문제), 동시 입주 물량 집중에 따른 단기 전세가 약세 구간에 유의해야 합니다.",
    },
    "URBAN_DEV": {
        "property": "민간·환지/수용 방식 도시개발사업 및 지구단위계획 구역은 미니 신도시급 정주 여건 개선과 토지 용도 상향(녹지·농지 -> 주거·상업)을 통해 큰 지가 상승 레버리지를 발생시킵니다.",
        "commercial": "역세권·도심 연접 도시개발지구는 준공 후 신축 아파트와 복합상업시설이 결합해 지역 신흥 랜드마크 상권을 형성합니다.",
        "auction": "환지 방식 구역은 감보율과 체비지·환지 예정지 지정 여부를, 수용 방식은 보상 기준일과 감정평가 수준을 확인해야 합니다. 구역 연접 도로변 토지·상가의 파급 수혜가 큽니다.",
        "risks": "민간 PF 금융 조달 여건, 시행사 자금력, 지주 동의율 확보(면적 2/3·소유자 1/2 이상) 여부에 따라 사업 기간 편차가 큽니다.",
    },
    "ALL": {
        "property": "광역교통(철도·도로)과 거점개발(택지·산단·정비사업)이 중첩되는 지역은 단독 호재 대비 지가·시세 상승 탄력이 1.5~2배 높게 나타납니다.",
        "commercial": "대규모 일자리(산단)·주거(택지/재개발)·접근성(철도/도로) 3박자가 맞물리는 핵심 거점에서 상권 매출과 임대 수요가 구조적으로 성장합니다.",
        "auction": "초기 공고(전략환평·예타)는 선점 매입, 중기 공고(나라장터 기본·실시설계·지구계획)는 확정성 검증 후 경·공매 입찰, 후기 공고(보상·착공)는 보상금 유입 인근지 및 완공 수혜 물건 공략이 정석입니다.",
        "risks": "금리·PF 환경 및 정부·지자체 예산 배정에 따라 초기 계획(1~2단계) 사업은 순연 가능성이 있으므로, 나라장터 실제 설계·시공 발주(4~7단계) 여부를 반드시 교차 확인해야 합니다.",
    },
}


def _extract_target_years(issues: List[Dict[str, Any]], now_year: int) -> List[int]:
    years: List[int] = []
    pat = re.compile(r"(20[2-4]\d)\s*(?:년|준공|개통|완공|입주|목표|까지)")
    for it in issues:
        blob = " ".join(
            str(it.get(k) or "")
            for k in ("title", "description", "completion_date", "original_content")
        )
        for m in pat.finditer(blob[:1500]):
            y = int(m.group(1))
            if now_year <= y <= now_year + 18:
                years.append(y)
    return years


def _year_range_from_months(now_dt: datetime, min_m: int, max_m: int) -> str:
    y1 = now_dt.year + (now_dt.month - 1 + min_m) // 12
    q1 = ((now_dt.month - 1 + min_m) % 12) // 3 + 1
    y2 = now_dt.year + (now_dt.month - 1 + max_m) // 12
    q2 = ((now_dt.month - 1 + max_m) % 12) // 3 + 1
    if min_m == 0 and max_m <= 3:
        return f"진행 중 ~ {y2}년 {q2}분기 착공·집행"
    if y1 == y2:
        return f"{y1}년 {q1}분기 ~ {y2}년 {q2}분기 (약 {min_m}~{max_m}개월)"
    return f"{y1}년 ~ {y2}년 (약 {round(min_m/12, 1)}~{round(max_m/12, 1)}년 소요 예상)"


def _fetch_single_issue(issue_id: int) -> Optional[Dict[str, Any]]:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("SELECT * FROM detected_issues WHERE id = ?", (int(issue_id),))
    row = cur.fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    pinfo = classify_process_step(
        map_domain=d.get("map_domain") or "",
        category=d.get("category") or "",
        title=d.get("title") or "",
        description=d.get("description") or "",
        source=d.get("source") or "",
        stage=d.get("stage") or "",
        original_excerpt=(d.get("original_content") or "")[:400],
    )
    d["process_track"] = d.get("process_track") or pinfo.get("track")
    d["process_step"] = d.get("process_step") or pinfo.get("step")
    d["process_info"] = pinfo
    return d


def build_topdown_analysis_data(
    map_domain: Optional[str] = None,
    source_filter: Optional[str] = None,
    region: Optional[str] = None,
    keyword: Optional[str] = None,
    period: Optional[str] = "all",
    issue_id: Optional[int] = None,
) -> Dict[str, Any]:
    now_dt = datetime.now(KST)
    now_str = now_dt.strftime("%Y-%m-%d %H:%M KST")

    dom_clean = (map_domain or "").strip().upper()
    if dom_clean in ("", "ALL"):
        dom_clean = "ALL"
    src_clean = (source_filter or "official").strip()
    reg_clean = (region or "").strip()
    kw_clean = (keyword or "").strip()
    per_clean = (period or "all").strip()

    single_issue: Optional[Dict[str, Any]] = None
    if issue_id:
        single_issue = _fetch_single_issue(int(issue_id))
        if single_issue:
            if dom_clean == "ALL" and single_issue.get("map_domain"):
                dom_clean = str(single_issue.get("map_domain")).upper()
            if not reg_clean and single_issue.get("region"):
                reg_clean = str(single_issue.get("region")).strip()
            src_raw = str(single_issue.get("source") or "")
            if "나라장터" in src_raw or "조달청" in src_raw:
                src_clean = "g2b"
            elif "환경영향" in src_raw or "EIASS" in src_raw.upper():
                src_clean = "eiass_all"
            elif "국토" in src_raw or "철도망" in src_raw or "도로망" in src_raw:
                src_clean = "molit"
            elif "KDI" in src_raw.upper() or "예타" in src_raw:
                src_clean = "kdi"
            elif "공공기관" in src_raw or any(k in src_raw for k in ("LH", "SH", "GH", "인천도시공사", "한국부동산원", "청약홈", "HUG", "주택도시보증공사")):
                src_clean = "public_corp"
            elif "보도" in src_raw or "언론" in src_raw:
                src_clean = "press"
            else:
                src_clean = "local"

    if single_issue:
        matched_issues = [single_issue]
        total_matched = 1
        summary = {}
    else:
        matched_issues = get_all_issues(
            region=reg_clean or None,
            keyword=kw_clean or None,
            source_filter=src_clean if src_clean != "all" else None,
            map_domain=dom_clean if dom_clean != "ALL" else None,
            period=per_clean,
            core_only=(dom_clean == "ALL" and src_clean != "press"),
            sort_by="importance",
            limit=60,
            offset=0,
        )
        summary = get_issues_summary_counts(
            region=reg_clean or None,
            keyword=kw_clean or None,
            source_filter=src_clean if src_clean != "all" else None,
            period=per_clean,
            core_only=(dom_clean == "ALL" and src_clean != "press"),
            map_domain=dom_clean if dom_clean != "ALL" else None,
        )
        total_matched = int(summary.get("total") or len(matched_issues))

    # 트랙 결정
    if dom_clean in DOMAIN_TO_TRACK:
        track_key = DOMAIN_TO_TRACK[dom_clean]
    else:
        track_counter = Counter(
            str(it.get("process_track") or "").upper()
            for it in matched_issues
            if it.get("process_track")
        )
        track_key = track_counter.most_common(1)[0][0] if track_counter else "SOC"
        if track_key not in PROCESS_TRACKS:
            track_key = "SOC"

    track_def = PROCESS_TRACKS[track_key]
    steps_def = track_def["steps"]

    # 7단계 분포 및 대표 현재 단계 계산
    step_counts: Dict[int, int] = {i: 0 for i in range(1, 8)}
    valid_steps: List[int] = []
    region_counter: Counter = Counter()
    agency_counter: Counter = Counter()
    scores: List[int] = []

    for it in matched_issues:
        pinfo = it.get("process_info")
        if not isinstance(pinfo, dict):
            pinfo = classify_process_step(
                map_domain=it.get("map_domain") or "",
                category=it.get("category") or "",
                title=it.get("title") or "",
                description=it.get("description") or "",
                source=it.get("source") or "",
                stage=it.get("stage") or "",
                original_excerpt=str(it.get("original_content") or "")[:300],
            )
            it["process_info"] = pinfo
        st_no = int(it.get("process_step") or pinfo.get("step") or 1)
        st_no = max(1, min(7, st_no))
        step_counts[st_no] += 1
        valid_steps.append(st_no)

        r_txt = str(it.get("region") or "").strip()
        if r_txt and r_txt not in ("전국", "미상", "-"):
            region_counter[r_txt] += 1
        a_txt = str(it.get("agency") or "").strip()
        if a_txt:
            agency_counter[a_txt] += 1
        scores.append(int(it.get("importance_score") or 70))

    if single_issue and valid_steps:
        current_step_no = valid_steps[0]
    elif valid_steps:
        # 최빈 단계 우선, 동률이면 진행도가 높은 단계 선택
        max_c = max(step_counts.values())
        top_steps = [s for s, c in step_counts.items() if c == max_c and c > 0]
        current_step_no = max(top_steps) if top_steps else 3
    else:
        # 매칭 공고가 없더라도 출처 성격 기준 대표 단계 안내
        current_step_no = 4 if src_clean == "g2b" else (3 if src_clean == "eiass_all" else 2)

    progress_pct = int(round((current_step_no / 7.0) * 100))
    cur_step_meta = next((s for s in steps_def if s["no"] == current_step_no), steps_def[0])
    timing_meta = TRACK_STEP_TIMING.get(track_key, TRACK_STEP_TIMING["SOC"]).get(
        current_step_no, TRACK_STEP_TIMING["SOC"][3]
    )

    # 공고 본문에서 실제 언급된 목표 연도 추출
    mentioned_years = _extract_target_years(matched_issues, now_dt.year)
    est_start_str = _year_range_from_months(now_dt, *timing_meta["to_start_m"])
    est_done_str = _year_range_from_months(now_dt, *timing_meta["to_done_m"])
    if mentioned_years:
        min_y, max_y = min(mentioned_years), max(mentioned_years)
        year_note = f"공고·계획서 내 언급 목표연도: {min_y}년" + (f"~{max_y}년" if max_y > min_y else "")
    else:
        year_note = "공고문 내 명시적 준공연도 미기재 — 현 인허가 단계 기준 표준 공정표로 산출"

    # 7단계 로드맵 (완료 / 현재 / 향후 진행)
    roadmap: List[Dict[str, Any]] = []
    t_map = TRACK_STEP_TIMING.get(track_key, TRACK_STEP_TIMING["SOC"])
    for s in steps_def:
        sno = int(s["no"])
        status = "done" if sno < current_step_no else ("current" if sno == current_step_no else "upcoming")
        sm = t_map.get(sno, {"step_m": (8, 16), "meaning": ""})
        roadmap.append({
            "step": sno,
            "name": s["name"],
            "short": s["short"],
            "status": status,
            "count": step_counts.get(sno, 0),
            "signal": s.get("signal", ""),
            "parallel": s.get("parallel", ""),
            "invest_tip": s.get("invest_tip", ""),
            "milestone": s.get("milestone", ""),
            "duration_label": f"약 {sm['step_m'][0]}~{sm['step_m'][1]}개월",
            "meaning": sm.get("meaning", ""),
        })

    theme_label = "전체 6대 핵심 테마" if dom_clean == "ALL" else MAP_DOMAIN_LABELS.get(dom_clean, dom_clean)
    src_title, src_desc = SOURCE_EXPLAIN.get(
        src_clean,
        (src_clean, "선택한 출처 기관에서 수집된 공식 개발·인허가 공고입니다."),
    )
    region_label = reg_clean if reg_clean else "전국 전체"

    ripple = DOMAIN_RIPPLE_PROFILES.get(dom_clean, DOMAIN_RIPPLE_PROFILES["ALL"])

    # 지역 맞춤형 파급 요약 추가
    top_regions = [{"region": r, "count": c} for r, c in region_counter.most_common(10)]
    top_agencies = [{"agency": a, "count": c} for a, c in agency_counter.most_common(8)]
    focus_region_text = (
        f"'{region_label}' 권역"
        if reg_clean
        else (f"{', '.join(x['region'] for x in top_regions[:5])} 등 상위 집중 권역" if top_regions else "전국 주요 개발 거점")
    )

    # 개별 공고별 요약 매트릭스 (상위 25건)
    issue_rows: List[Dict[str, Any]] = []
    for it in matched_issues[:25]:
        pinfo = it.get("process_info") or {}
        st_no = max(1, min(7, int(it.get("process_step") or pinfo.get("step") or current_step_no)))
        t_k = str(it.get("process_track") or pinfo.get("track") or track_key).upper()
        if t_k not in TRACK_STEP_TIMING:
            t_k = track_key
        st_timing = TRACK_STEP_TIMING[t_k].get(st_no, timing_meta)
        it_years = _extract_target_years([it], now_dt.year)
        if it_years:
            it_done = f"{min(it_years)}~{max(it_years)}년 (공고 언급)" if min(it_years) != max(it_years) else f"{it_years[0]}년 목표"
        else:
            it_done = _year_range_from_months(now_dt, *st_timing["to_done_m"]).split(" (")[0]
        next_step_name = ""
        tk_steps = PROCESS_TRACKS.get(t_k, track_def)["steps"]
        if st_no < 7:
            next_step_name = next((x["name"] for x in tk_steps if x["no"] == st_no + 1), "착공·준공")
        else:
            next_step_name = "준공·개통/입주 완료"
        issue_rows.append({
            "id": it.get("id"),
            "title": it.get("title") or "",
            "region": it.get("region") or "-",
            "source": it.get("source") or "-",
            "agency": it.get("agency") or "-",
            "review_date": it.get("review_date") or it.get("scanned_date") or "-",
            "completion_date": it.get("completion_date") or "-",
            "importance_stars": int(it.get("importance_stars") or 3),
            "importance_score": int(it.get("importance_score") or 70),
            "step_no": st_no,
            "step_name": pinfo.get("step_name") or next((x["name"] for x in tk_steps if x["no"] == st_no), f"{st_no}단계"),
            "next_step": next_step_name,
            "est_completion": it_done,
            "invest_tip": pinfo.get("invest_tip") or "",
            "url": it.get("url") or "",
            "description": (it.get("description") or "")[:240],
        })

    avg_score = round(sum(scores) / len(scores), 1) if scores else 0.0

    # 종합 브리핑 문구
    if single_issue:
        report_title = f"[개별 공고 심층 분석] {single_issue.get('title') or ''}"
    else:
        report_title = f"[{theme_label}] × [{src_title}] × [{region_label}] 탑다운 심층 분석 보고서"

    track_label = track_def.get("label") or track_def.get("title") or track_def.get("name") or track_key
    executive_summary = (
        f"선택하신 경로({theme_label} ▶ {src_title} ▶ {region_label})에서 총 {total_matched:,}건의 실제 공고가 확인되었습니다. "
        f"표준 7단계 인허가 체계({track_label}) 기준으로 현재 핵심 위치는 【{current_step_no}단계: {cur_step_meta['name']} (진행률 {progress_pct}%)】이며, "
        f"{timing_meta['meaning']} "
        f"향후 잔여 절차를 거쳐 예상 착공은 {est_start_str}, 예상 완공·개통 시기는 {est_done_str} 수준으로 추정됩니다."
    )

    return {
        "generated_at": now_str,
        "mode": "single_issue" if single_issue else "topdown_filter",
        "report_title": report_title,
        "breadcrumb": {
            "theme_code": dom_clean,
            "theme_label": theme_label,
            "source_code": src_clean,
            "source_label": src_title,
            "source_explain": src_desc,
            "region_label": region_label,
            "keyword": kw_clean,
            "period": per_clean,
            "issue_id": issue_id,
        },
        "kpi": {
            "total_matched": total_matched,
            "analyzed_sample": len(matched_issues),
            "avg_importance_score": avg_score,
            "current_step_no": current_step_no,
            "current_step_name": cur_step_meta["name"],
            "progress_pct": progress_pct,
            "track_key": track_key,
            "track_label": track_label,
        },
        "executive_summary": executive_summary,
        "current_stage_diagnosis": {
            "step_no": current_step_no,
            "step_name": cur_step_meta["name"],
            "progress_pct": progress_pct,
            "meaning": timing_meta["meaning"],
            "signal": cur_step_meta.get("signal", ""),
            "parallel": cur_step_meta.get("parallel", ""),
            "invest_tip": cur_step_meta.get("invest_tip", ""),
            "step_distribution": step_counts,
        },
        "timeline_estimate": {
            "estimated_start": est_start_str,
            "estimated_completion": est_done_str,
            "mentioned_years": sorted(set(mentioned_years))[:10],
            "year_basis_note": year_note,
        },
        "roadmap": roadmap,
        "regional_impact": {
            "focus_region": focus_region_text,
            "property_price_effect": ripple["property"],
            "commercial_population_effect": ripple["commercial"],
            "auction_npl_strategy": ripple["auction"],
            "key_risks": ripple["risks"],
            "top_regions": top_regions,
            "top_agencies": top_agencies,
        },
        "issues": issue_rows,
    }


def render_topdown_analysis_html(data: Dict[str, Any]) -> str:
    """독립 실행·오프라인 열람·PDF 인쇄 가능한 HTML 심층 분석 보고서 파일 생성"""
    esc = _html.escape
    bc = data["breadcrumb"]
    kpi = data["kpi"]
    diag = data["current_stage_diagnosis"]
    tl = data["timeline_estimate"]
    imp = data["regional_impact"]

    roadmap_html = []
    for st in data["roadmap"]:
        cls = st["status"]
        badge = "✅ 완료" if cls == "done" else ("🔥 현재 핵심 단계" if cls == "current" else "⏳ 향후 예정")
        roadmap_html.append(
            f"""
            <div class="rm-step rm-{cls}">
                <div class="rm-head">
                    <span class="rm-no">{st['step']}단계</span>
                    <strong>{esc(st['name'])}</strong>
                    <span class="rm-badge">{badge}</span>
                    <span class="rm-dur">{esc(st['duration_label'])}</span>
                    <span class="rm-cnt">{st['count']}건</span>
                </div>
                <div class="rm-body">
                    <div><b>행정 신호:</b> {esc(st['signal'])}</div>
                    <div><b>병행 절차:</b> {esc(st['parallel'])}</div>
                    <div class="rm-tip"><b>투자 시사점:</b> {esc(st['invest_tip'])}</div>
                </div>
            </div>
            """
        )

    regions_chips = "".join(
        f'<span class="chip">{esc(r["region"])} ({r["count"]}건)</span>'
        for r in imp.get("top_regions", [])
    ) or '<span class="chip">전국 단위 사업</span>'

    agencies_chips = "".join(
        f'<span class="chip chip-sub">{esc(a["agency"])} ({a["count"]}건)</span>'
        for a in imp.get("top_agencies", [])
    ) or '<span class="chip chip-sub">관계 중앙부처·지자체</span>'

    issue_trs = []
    for idx, it in enumerate(data.get("issues", []), 1):
        stars = "★" * max(1, min(5, int(it["importance_stars"])))
        link_html = (
            f'<a href="{esc(it["url"])}" target="_blank" rel="noopener">원문↗</a>'
            if it.get("url")
            else "-"
        )
        issue_trs.append(
            f"""
            <tr>
                <td class="tc">{idx}</td>
                <td>
                    <div class="it-title">{esc(it['title'])}</div>
                    <div class="it-sub">{esc(it['agency'])} · {esc(it['source'])}</div>
                </td>
                <td class="tc">{esc(it['region'])}</td>
                <td class="tc"><span class="st-pill">{it['step_no']}단계 · {esc(it['step_name'])}</span><div class="it-sub">다음: {esc(it['next_step'])}</div></td>
                <td class="tc">{esc(it['est_completion'])}</td>
                <td class="tc">{esc(it['review_date'])}</td>
                <td class="tc"><span class="stars">{stars}</span><div class="it-sub">{it['importance_score']}점</div></td>
                <td class="tc">{link_html}</td>
            </tr>
            """
        )
    if not issue_trs:
        issue_trs.append('<tr><td colspan="8" class="tc" style="padding:20px;color:#64748b;">해당 필터 조건에 매칭된 세부 공고가 없습니다.</td></tr>')

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{esc(data['report_title'])}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin:0; padding:24px; background:#0f172a; color:#e2e8f0; font-family:'Malgun Gothic','Apple SD Gothic Neo',sans-serif; line-height:1.6; }}
  .wrap {{ max-width:1080px; margin:0 auto; background:#111c33; border:1px solid #263759; border-radius:16px; padding:28px 32px; box-shadow:0 20px 50px rgba(0,0,0,0.45); }}
  .top-actions {{ display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:16px; flex-wrap:wrap; }}
  .print-btn {{ background:#0284c7; color:#fff; border:none; border-radius:8px; padding:9px 16px; font-weight:800; cursor:pointer; font-size:13px; }}
  .print-btn:hover {{ background:#0369a1; }}
  .crumb {{ display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-bottom:10px; font-size:13px; }}
  .crumb span {{ background:#1e293b; border:1px solid #38bdf8; color:#7dd3fc; padding:3px 10px; border-radius:999px; font-weight:700; }}
  h1 {{ margin:6px 0 8px; font-size:22px; color:#f8fafc; }}
  .meta {{ font-size:12px; color:#94a3b8; margin-bottom:18px; }}
  .kpi-grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(190px, 1fr)); gap:12px; margin:16px 0 22px; }}
  .kpi {{ background:#0b1325; border:1px solid #253657; border-radius:12px; padding:14px 16px; }}
  .kpi-l {{ font-size:12px; color:#94a3b8; }}
  .kpi-v {{ font-size:20px; font-weight:800; color:#38bdf8; margin-top:4px; }}
  .kpi-s {{ font-size:11px; color:#cbd5e1; margin-top:3px; }}
  .sec {{ background:#0b1325; border:1px solid #233352; border-radius:12px; padding:18px 20px; margin-bottom:18px; }}
  .sec h2 {{ margin:0 0 12px; font-size:16px; color:#7dd3fc; border-bottom:1px solid #1e2d4a; padding-bottom:8px; }}
  .summary-box {{ background:rgba(14,165,233,0.1); border-left:4px solid #38bdf8; padding:12px 15px; border-radius:8px; font-size:14px; color:#f1f5f9; }}
  .src-box {{ margin-top:10px; background:rgba(245,158,11,0.08); border:1px solid rgba(245,158,11,0.3); padding:10px 14px; border-radius:8px; font-size:13px; color:#fde68a; }}
  .progress-bar {{ height:14px; background:#1e293b; border-radius:999px; overflow:hidden; margin:10px 0 14px; }}
  .progress-fill {{ height:100%; background:linear-gradient(90deg,#0ea5e9,#10b981); width:{kpi['progress_pct']}%; }}
  .rm-list {{ display:flex; flex-direction:column; gap:10px; }}
  .rm-step {{ border:1px solid #243554; border-radius:10px; padding:11px 14px; background:#101a30; }}
  .rm-done {{ border-color:#15803d; background:rgba(16,185,129,0.08); }}
  .rm-current {{ border:2px solid #38bdf8; background:rgba(14,165,233,0.14); }}
  .rm-head {{ display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin-bottom:6px; }}
  .rm-no {{ background:#1e293b; color:#38bdf8; padding:2px 8px; border-radius:6px; font-size:12px; font-weight:800; }}
  .rm-badge {{ font-size:11px; padding:2px 8px; border-radius:999px; background:#1e293b; color:#e2e8f0; font-weight:700; }}
  .rm-current .rm-badge {{ background:#0284c7; color:#fff; }}
  .rm-dur {{ margin-left:auto; font-size:12px; color:#fbbf24; font-weight:700; }}
  .rm-cnt {{ font-size:12px; color:#94a3b8; }}
  .rm-body {{ font-size:12.5px; color:#cbd5e1; }}
  .rm-tip {{ color:#6ee7b7; margin-top:3px; }}
  .impact-grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(240px, 1fr)); gap:12px; }}
  .imp-card {{ background:#101a30; border:1px solid #243554; border-radius:10px; padding:13px 15px; }}
  .imp-card h3 {{ margin:0 0 6px; font-size:14px; color:#f8fafc; }}
  .imp-card p {{ margin:0; font-size:13px; color:#cbd5e1; }}
  .chips {{ display:flex; gap:6px; flex-wrap:wrap; margin-top:8px; }}
  .chip {{ background:#1e293b; border:1px solid #334155; color:#7dd3fc; padding:3px 10px; border-radius:999px; font-size:12px; font-weight:700; }}
  .chip-sub {{ color:#cbd5e1; }}
  table {{ width:100%; border-collapse:collapse; font-size:12.5px; }}
  th, td {{ border-bottom:1px solid #1e2d4a; padding:9px 8px; vertical-align:top; }}
  th {{ background:#14223e; color:#93c5fd; font-weight:800; }}
  .tc {{ text-align:center; white-space:nowrap; }}
  .it-title {{ font-weight:700; color:#f8fafc; }}
  .it-sub {{ font-size:11px; color:#94a3b8; margin-top:2px; }}
  .st-pill {{ display:inline-block; background:#1e3a5f; color:#7dd3fc; padding:2px 7px; border-radius:6px; font-size:11px; font-weight:700; }}
  .stars {{ color:#fbbf24; font-weight:800; }}
  a {{ color:#38bdf8; text-decoration:none; font-weight:700; }}
  @media print {{
    body {{ background:#fff; color:#0f172a; padding:0; }}
    .wrap {{ background:#fff; border:none; box-shadow:none; padding:12px; }}
    .top-actions {{ display:none; }}
    .sec, .kpi, .rm-step, .imp-card {{ background:#fff; border-color:#cbd5e1; color:#0f172a; }}
    h1, .imp-card h3, .it-title {{ color:#0f172a; }}
    .sec h2, .kpi-v {{ color:#0369a1; }}
    .summary-box {{ background:#f0f9ff; color:#0f172a; }}
    .src-box {{ background:#fffbeb; color:#92400e; }}
    .rm-body, .imp-card p, .kpi-s {{ color:#334155; }}
    th {{ background:#e2e8f0; color:#0f172a; }}
  }}
</style>
</head>
<body>
<div class="wrap">
  <div class="top-actions">
    <div class="crumb">
      <span>STEP 1 · {esc(bc['theme_label'])}</span> ▶
      <span>STEP 2 · {esc(bc['source_label'])}</span> ▶
      <span>STEP 3 · {esc(bc['region_label'])}</span>
      {f" ▶ <span>검색어: {esc(bc['keyword'])}</span>" if bc.get('keyword') else ""}
    </div>
    <button type="button" class="print-btn" onclick="window.print()">🖨️ PDF 저장 / 인쇄</button>
  </div>

  <h1>{esc(data['report_title'])}</h1>
  <div class="meta">생성일시: {esc(data['generated_at'])} · 기준 공정 체계: {esc(kpi['track_label'])} · AI Auction Expert 탑다운 개발계획 심층분석 엔진</div>

  <div class="kpi-grid">
    <div class="kpi">
      <div class="kpi-l">매칭 공식 공고 수</div>
      <div class="kpi-v">{kpi['total_matched']:,}건</div>
      <div class="kpi-s">평균 중요도 {kpi['avg_importance_score']}점</div>
    </div>
    <div class="kpi">
      <div class="kpi-l">현재 핵심 추진 단계</div>
      <div class="kpi-v">{kpi['current_step_no']}단계 · {esc(kpi['current_step_name'])}</div>
      <div class="kpi-s">전체 7단계 중 진행률 {kpi['progress_pct']}%</div>
    </div>
    <div class="kpi">
      <div class="kpi-l">예상 착공 시기</div>
      <div class="kpi-v" style="font-size:15px;color:#fbbf24;">{esc(tl['estimated_start'])}</div>
      <div class="kpi-s">인허가·보상 후 실착공 기준</div>
    </div>
    <div class="kpi">
      <div class="kpi-l">예상 완공·개통 시기</div>
      <div class="kpi-v" style="font-size:15px;color:#34d399;">{esc(tl['estimated_completion'])}</div>
      <div class="kpi-s">{esc(tl['year_basis_note'])}</div>
    </div>
  </div>

  <div class="sec">
    <h2>1. 핵심 요약 & 선택 출처 해석</h2>
    <div class="summary-box">{esc(data['executive_summary'])}</div>
    <div class="src-box"><b>📌 [{esc(bc['source_label'])}] 출처의 의미:</b> {esc(bc['source_explain'])}</div>
  </div>

  <div class="sec">
    <h2>2. 현재 인허가 단계 진단 & 향후 7단계 진행 로드맵 ({kpi['progress_pct']}%)</h2>
    <div class="progress-bar"><div class="progress-fill"></div></div>
    <div style="font-size:13px;color:#cbd5e1;margin-bottom:12px;">
      <b>현재 단계 핵심:</b> {esc(diag['meaning'])}<br>
      <b>실전 포인트:</b> <span style="color:#6ee7b7;">{esc(diag['invest_tip'])}</span>
    </div>
    <div class="rm-list">
      {''.join(roadmap_html)}
    </div>
  </div>

  <div class="sec">
    <h2>3. 해당 지역({esc(imp['focus_region'])}) 파급효과 & 경·공매 실전 전략</h2>
    <div class="impact-grid">
      <div class="imp-card">
        <h3>📈 지가·부동산 시세 파급효과</h3>
        <p>{esc(imp['property_price_effect'])}</p>
      </div>
      <div class="imp-card">
        <h3>🏙️ 상권·인구·일자리 변화</h3>
        <p>{esc(imp['commercial_population_effect'])}</p>
      </div>
      <div class="imp-card">
        <h3>⚖️ 경매·공매·NPL 실전 공략</h3>
        <p>{esc(imp['auction_npl_strategy'])}</p>
      </div>
      <div class="imp-card">
        <h3>⚠️ 핵심 리스크 & 체크포인트</h3>
        <p>{esc(imp['key_risks'])}</p>
      </div>
    </div>
    <div style="margin-top:12px;font-size:12px;color:#94a3b8;"><b>핵심 집중 지역:</b></div>
    <div class="chips">{regions_chips}</div>
    <div style="margin-top:10px;font-size:12px;color:#94a3b8;"><b>주요 발주·시행 기관:</b></div>
    <div class="chips">{agencies_chips}</div>
  </div>

  <div class="sec">
    <h2>4. 매칭 공고별 단계·완공시기 상세 매트릭스 (상위 {len(data.get('issues', []))}건)</h2>
    <div style="overflow-x:auto;">
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>공고명 / 발주기관·출처</th>
            <th>지역</th>
            <th>현재 단계 / 다음 절차</th>
            <th>추정 완공시기</th>
            <th>검토일</th>
            <th>중요도</th>
            <th>원문</th>
          </tr>
        </thead>
        <tbody>
          {''.join(issue_trs)}
        </tbody>
      </table>
    </div>
  </div>
</div>
</body>
</html>
"""
