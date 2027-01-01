# -*- coding: utf-8 -*-
"""
개별 개발이슈 심층 분석(Dossier) 및 단일 사업 A4 PDF 리포트 생성 엔진
- 1~7단계 전체 절차별(완료 단계 이력 · 현재 단계 원문 요약 · 향후 잔여 단계 계획 · 단계별 투자 포인트) 구조화
- 사업 유형별 특화 입지 정리:
  * 도로·IC: 연관 예정/기존 나들목(IC)·분기점(JCT) + 시점/종점/경유거점
  * 지하철·철도: 연관 예정역사·환승역·신설역
  * 재개발·재건축: 연관 정비구역·권리산정·분담금 체크
  * 택지개발(공공·일반/도시개발): 연관 지구·보상·배후지
  * 산업단지(산업공단): 연관 산단·유치업종·배후 수요
- 공식 포털(EIASS·나라장터·정보몽땅 등) 홈 리다이렉트 문제 해결용 직접 검색·코드복사 링크 제공
"""
import gc
import html
import json
import logging
import os
import re
import sqlite3
import urllib.parse
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from crawler.early_detection_crawler import DB_PATH
from crawler.issue_scanner import get_issue_original
from crawler.process_pipeline import classify_process_step

logger = logging.getLogger(__name__)

# 불용어 (핵심 사업명 토큰 추출 시 제외)
STOP_TOKENS = {
    "전략환경영향평가", "환경영향평가", "소규모환경영향평가", "사후환경영향조사",
    "기후변화영향평가", "민간투자시설", "민간투자사업", "민간투자", "민자사업",
    "고속도로", "국도", "지방도", "도로", "철도", "지하철", "도시철도", "광역철도",
    "재개발", "재건축", "정비사업", "정비구역", "주택재개발", "주택재건축", "도시환경정비",
    "산업단지", "일반산업단지", "국가산업단지", "도시첨단산업단지", "농공단지",
    "택지개발", "공공주택지구", "도시개발사업", "도시개발구역", "지구단위계획",
    "기본계획", "기본설계", "실시설계", "타당성조사", "예비타당성조사", "사전타당성",
    "조성사업", "건설공사", "건설사업", "확장공사", "개설공사", "신설공사", "연장사업",
    "변경", "수립", "지정", "고시", "공고", "열람", "초안", "본안", "결정", "승인",
    "주식회사", "가칭", "대한민국", "국토교통부", "경기도", "서울특별시", "인천광역시",
    "사업", "계획", "공사", "구역", "지구", "노선", "구간", "일원", "인근", "주변",
}

# 트랙 × 단계별 상세 투자 포인트 및 향후 예상 소요기간 가이드
STEP_INVEST_GUIDE: Dict[str, Dict[int, Dict[str, Any]]] = {
    "SOC": {
        1: {
            "eta": "장기 검토 (착공까지 통상 6~10년)",
            "role": "국가철도망 구축계획·국가도로망 종합계획·광역교통시행계획 등 최상위 법정계획 반영 단계입니다.",
            "invest": "광역 수혜 축(권역)을 선별하는 장기 관점 구간입니다. 정확한 역사·나들목(IC) 위치가 확정 전이므로 단기 추격 매수보다 저평가 토지·배후 주거지 리스트업에 집중하세요.",
            "checks": ["상위 법정계획(신규반영 vs 추가검토사업) 등급 확인", "지자체 광역교통망 연계 및 병목 해소 효과 점검"],
        },
        2: {
            "eta": "예타 통과까지 1~2년 (착공까지 5~8년)",
            "role": "KDI 예비타당성조사(B/C·AHP) 또는 민자적격성 조사를 통해 사업 추진 여부가 결정되는 1차 관문입니다.",
            "invest": "예타·민자적격성 통과 발표 직후 1차 시세 점프가 발생합니다. 통과 가능성이 높은 핵심 축은 예타 막바지 경공매 저가 매수를 검토하되, B/C 미달 탈락 리스크를 분산하세요.",
            "checks": ["경제성(B/C)·정책성(AHP)·민자적격성 통과 여부 추적", "기존 간선망 대비 통행시간 단축 효과 및 수요 근거 확인"],
        },
        3: {
            "eta": "기본계획 고시까지 6~18개월 (착공까지 3~6년)",
            "role": "기본계획 수립과 전략환경영향평가(초안 공람·주민설명회·본안 협의)를 통해 노선 대안과 예정역사·나들목(IC) 윤곽이 공개됩니다.",
            "invest": "실전 선점의 골든타임입니다. 주민설명회·공람이 열리는 경유 읍면동과 예정 IC(반경 1~3km)·예정역사(반경 500m) 권역의 경공매 물건을 선별하세요. 단, 노선 직하부 편입 우려 필지는 신중히 검토해야 합니다.",
            "checks": ["전략환경영향평가 초안·본안 노선 대안 및 공람·설명회 지역 확인", "예정 나들목(IC)·분기점(JCT)·예정역사 위치 및 주민 민원 쟁점 점검"],
        },
        4: {
            "eta": "기본설계 완료 1~1.5년 (착공까지 2~4년)",
            "role": "기본설계(또는 턴키·BTO 실시협약) 단계로 노선 선형과 정거장·나들목(IC) 세부 위치가 압축됩니다.",
            "invest": "역사 출입구·IC 접속 도로가 구체화되므로 직선거리보다 실제 차량·도보 진입 동선과 접속 도로 폭을 기준으로 핵심 반경을 좁혀 입찰하세요.",
            "checks": ["IC 접속 국도·지방도 연결 위치 및 교차로 구조 확인", "예정역 출입구 위치·환승 통로 배치 및 용도지역(상업/준주거) 확인"],
        },
        5: {
            "eta": "실시설계·환경영향평가 1~1.5년 (보상 임박)",
            "role": "실시설계와 환경영향평가 본안·교통/재해영향평가가 병행되며 편입 지번(필지)이 사실상 확정됩니다.",
            "invest": "보상·잔여지 경공매 핵심 구간입니다. 도로·철도 편입 예정지는 공시지가·감정평가 기준 보상 수익률을 계산하고, 편입 직외곽 접도/역세권 필지의 개발 가능성을 검토하세요.",
            "checks": ["실시설계 노선도 기준 편입 필지·잔여지 및 접도구역 규제 확인", "환경영향평가 본안 협의 완료 및 주민 보상설명회 일정 추적"],
        },
        6: {
            "eta": "고시 후 6~18개월 내 보상·착공",
            "role": "도로구역 결정·철도사업계획 승인 및 지형도면 고시가 확정되고 감정평가·토지보상이 개시됩니다.",
            "invest": "사업 불확실성이 사실상 해소됩니다. 토지보상금이 인근 부동산으로 재유입되는 대토·인접지 수혜를 노리되, 편입 필지 경매 입찰 시 보상 시점과 명도·지장물 조건을 정밀 산정하세요.",
            "checks": ["지형도면 고시 편입 조서 및 표준지 공시지가 대비 감정가 추정", "토지보상금 풀리는 인접 생활권·신규 IC 접속부 상권 점검"],
        },
        7: {
            "eta": "공사기간 통상 4~6년 후 개통",
            "role": "실제 착공(노반·교량·터널·역사 시공)이 진행되어 개통 시점이 가시화되는 단계입니다.",
            "invest": "착공 직후와 개통 1~2년 전에 실수요 기반 2·3차 가격 반영이 이루어집니다. 공정률과 개통 목표연도에 맞춰 수익형(상가·오피스텔·물류)·주거형 출구 전략을 설계하세요.",
            "checks": ["실제 착공 여부·예산 배정 및 공정률 지연 리스크 점검", "개통 시점 전후 입주 물량·임대수요 변화 체크"],
        },
    },
    "REDEV": {
        1: {
            "eta": "구역지정까지 통상 1~3년",
            "role": "도시·주거환경정비기본계획 반영, 안전진단(재건축) 또는 신속통합기획·모아타운 후보지 선정 단계입니다.",
            "invest": "초기 진입 구간으로 가격이 저렴하나 구역 해제·지연 변수가 있습니다. 노후도·접도율·동의율 등 지정 요건 충족 여부와 지분 쪼개기 규제를 최우선 확인하세요.",
            "checks": ["노후도·호수밀도·동의율 등 정비구역 지정 요건 충족 여부", "권리산정기준일 고시 여부 및 토지거래허가구역 지정 확인"],
        },
        2: {
            "eta": "지정 고시 후 조합설립까지 1~2년",
            "role": "정비계획 입안·주민공람·도시계획위원회 심의를 거쳐 정비구역이 공식 지정·고시되는 핵심 분수령입니다.",
            "invest": "권리산정기준일 확정 여부를 반드시 확인하세요. 기준일 이후 신축·분할·지분 쪼개기 물건은 입주권이 나오지 않고 현금청산 대상이 될 수 있습니다.",
            "checks": ["권리산정기준일 및 건축허가 제한 공고 확인(현금청산 방지)", "정비계획상 용적률·임대비율·일반분양 세대수(사업성) 분석"],
        },
        3: {
            "eta": "조합설립 후 사업시행인가까지 1.5~3년",
            "role": "추진위원회 승인 및 조합설립인가(재건축은 조합원 지위양도 제한 개시 구간) 단계입니다.",
            "invest": "투기과열지구 재건축은 조합설립인가 이후 조합원 지위양도가 원칙적으로 제한됩니다(예외 요건·경매 취득 예외 여부 필수 확인). 시공사 선정 전후 프리미엄 추이를 점검하세요.",
            "checks": ["투기과열지구 조합원 지위양도 제한 및 경매 취득 시 예외(10년 보유·5년 거주 또는 금융기관 경매) 여부", "조합 내 갈등·비대위 유무 및 통합심의 적용 여부"],
        },
        4: {
            "eta": "사업시행인가 후 관리처분까지 1~2년",
            "role": "건축심의·환경/교통영향평가·사업시행계획인가로 총 세대수·평형 구성·기부채납이 확정됩니다.",
            "invest": "사업 규모가 확정되면서 리스크가 크게 줄어드는 구간입니다. 종전자산 감정평가 시점이 임박하므로 대지지분·권리가액 대비 프리미엄(P) 적정성을 계산하세요.",
            "checks": ["확정 세대수 대비 일반분양 비율 및 공사비(평당 도급액) 추이", "종전자산 감정평가 기준일 및 재당첨 제한 여부 확인"],
        },
        5: {
            "eta": "분양신청 후 관리처분까지 6~12개월",
            "role": "종전자산 평가 및 조합원 분양신청이 진행되며 분담금 윤곽이 드러납니다.",
            "invest": "경공매 물건의 경우 '조합원 분양신청 완료 여부'를 반드시 확인해야 합니다. 분양신청 기간을 도과해 미신청 처리된 물건은 현금청산 대상이므로 입찰 전 조합 확인이 필수입니다.",
            "checks": ["조합원 분양신청 완료 여부 및 신청 평형 확인(미신청 시 현금청산)", "추정 비례율 및 예상 추가분담금 산출"],
        },
        6: {
            "eta": "이주·철거 1~2년 후 착공",
            "role": "관리처분계획인가로 권리가액·비례율·추가분담금이 최종 확정되고 이주·철거가 개시됩니다.",
            "invest": "재개발도 투기과열지구에서는 관리처분인가 이후 조합원 지위양도가 제한됩니다. 입주권 승계 가능 여부, 이주비 대출 승계 및 명도(세입자 이사비) 조건을 꼼꼼히 따지세요.",
            "checks": ["조합원 지위 승계 가능 여부(도시정비법 제39조 예외 확인)", "확정 추가분담금·이주비 대출·세입자 명도 비용 합산 총투자금 산정"],
        },
        7: {
            "eta": "착공 후 준공·입주까지 약 3~4년",
            "role": "이주·철거 완료 후 일반분양·착공·준공 단계입니다.",
            "invest": "사업 무산 리스크는 거의 없으나 공사비 증액 분쟁·추가분담금 변동과 입주 시점 주변 공급 물량을 점검하여 안전마진을 확보하세요.",
            "checks": ["시공사 공사비 증액 이슈 및 일반분양 청약 경쟁률", "입주 예정연도 주변 신규 입주 물량 및 전세가율 추이"],
        },
    },
    "HOUSING": {
        1: {
            "eta": "지구지정까지 1~2년",
            "role": "신규 택지 후보지 발굴·개발구상 용역 및 기초조사 단계입니다.",
            "invest": "후보지 발표 전후 투기방지대책(토지거래허가구역·개발행위허가제한)이 동반되므로 지구 내부보다 지구 외곽 인접 생활권과 광역교통 연결축을 주목하세요.",
            "checks": ["개발행위허가제한·토지거래허가구역 지정 범위 확인", "사업시행자(LH·GH·SH 등) 및 광역교통개선대책 여부"],
        },
        2: {
            "eta": "지구지정 고시까지 6~12개월",
            "role": "전략환경영향평가 및 공공주택지구·도시개발구역 지정 주민공람 단계입니다.",
            "invest": "지구 경계선이 최초로 공개되는 시점입니다. 지구 내 편입 필지는 보상 기준 시점(공람공고일)을, 지구 경계 바로 바깥 필지는 향후 배후 상권·토지 가치 상승을 분석하세요.",
            "checks": ["주민공람 도면상 지구 경계(편입 vs 제척) 정밀 확인", "전략환평 쟁점(그린벨트 해제·농지전용·생태등급) 점검"],
        },
        3: {
            "eta": "지구계획 승인까지 1.5~2.5년",
            "role": "지구지정 고시로 개발이 확정되고 토지이용계획 수립으로 넘어갑니다.",
            "invest": "보상 대상자 요건(이주자택지·협의양도인택지·대토보상 기준일)은 통상 공람공고일 이전 보유가 기준이므로, 지구 내 매수는 순수 보상 수익률 관점으로 접근하세요.",
            "checks": ["지정 고시 면적·계획인구·수용세대수 및 자족용지 비율", "인근 기존 구도심·역세권으로의 보상금 유입 효과 분석"],
        },
        4: {
            "eta": "보상 착수까지 1~2년",
            "role": "지구계획(개발·실시계획) 승인과 환경·교통영향평가 본안 협의로 토지이용계획도(아파트·상업·자족·공원)가 확정됩니다.",
            "invest": "토지이용계획도에서 역·간선도로와 맞닿은 상업용지·자족용지·점포겸용 단독주택용지 위치를 파악해 주변 배후지 투자 우선순위를 결정하세요.",
            "checks": ["토지이용계획도상 상업·자족·철도/도로 접속부 배치 확인", "환지방식(도시개발) vs 수용방식(공공택지) 사업방식 구분"],
        },
        5: {
            "eta": "보상 진행 1~2년",
            "role": "감정평가 및 토지보상(현금·대토)·지장물 보상이 본격적으로 집행되는 단계입니다.",
            "invest": "대규모 토지보상금이 풀리면서 반경 5~10km 이내 인접 토지·꼬마빌딩·아파트로 대체투자 수요가 급증하는 핵심 타이밍입니다.",
            "checks": ["보상 공고 일정 및 대토보상·이주자택지 공급 조건 확인", "보상금 유입이 집중될 인접 비규제 토지·수익형 물건 선별"],
        },
        6: {
            "eta": "부지조성 2~4년",
            "role": "부지조성 착공, 용지 분양(공동주택·상업·근생·단독) 및 기반시설 공사가 진행됩니다.",
            "invest": "민간 분양가 상한제 적용 여부와 상업용지 비율(상업비율 낮을수록 상가 희소가치↑)을 분석해 분양·경매 전략을 수립하세요.",
            "checks": ["지구 내 상업용지 비율 및 자족시설(기업) 유치 현황", "광역교통개선대책(철도·도로) 실제 착공 일치 여부"],
        },
        7: {
            "eta": "입주·준공 및 상권 성숙기 2~3년",
            "role": "기반시설 준공 및 대규모 주택 입주가 시작되는 단계입니다.",
            "invest": "초기 입주장(전세가 하락·급매) 이후 교통·학군·상권이 완성되며 2차 가치 상승이 나타납니다. 입주 집중기 급매·경매 저가 매수를 노리세요.",
            "checks": ["연도별 입주 물량(입주장 소화 기간) 및 학군·교통 개통 시점"],
        },
    },
    "INDUSTRIAL": {
        1: {
            "eta": "산단계획 승인까지 1.5~3년",
            "role": "산업단지 지정계획 반영 및 입지타당성·투자의향 검토 단계입니다.",
            "invest": "대기업 앵커기업 입주·국가첨단산단 지정 여부가 핵심입니다. 산단 자체보다 출퇴근 10~15분 거리의 기존 생활권 주거지·상가를 선별하세요.",
            "checks": ["앵커기업(반도체·바이오·이차전지 등) 투자 확정 여부", "고속도로 IC·간선도로 물류 접근성 점검"],
        },
        2: {
            "eta": "산단 승인까지 1~2년",
            "role": "전략환경영향평가·투자의향서 심의 및 관계기관 협의 단계입니다.",
            "invest": "산단 경계와 진입도로 계획이 윤곽을 드러내는 시점입니다. 산단 외곽 물류·창고 가능 계획관리지역 토지와 배후 주거지 경공매를 모니터링하세요.",
            "checks": ["진입도로 개설 계획 및 용수·전력 인프라 확보 여부", "환경영향평가 쟁점(폐수·대기·주거지 이격거리) 확인"],
        },
        3: {
            "eta": "산단계획 승인까지 6~12개월",
            "role": "산업단지계획 열람공고 및 합동설명회 개최 단계로 사업 범위·유치업종이 공개됩니다.",
            "invest": "유치업종(첨단 R&D vs 일반제조/물류)에 따라 배후 부동산 수요 성격이 완전히 달라집니다. R&D·대기업 비중이 높을수록 인근 신축 아파트·오피스텔 임대수요가 강합니다.",
            "checks": ["유치업종 구성 및 예상 상주 근로자 수 확인", "열람공고상 편입 필지 및 인접 진입도로 접속부 확인"],
        },
        4: {
            "eta": "보상·착공까지 6~18개월",
            "role": "산업단지계획 승인 및 지형도면 고시로 사업이 법적으로 확정됩니다.",
            "invest": "인허가 리스크가 해소되어 실수요 기업과 투자자 유입이 본격화됩니다. 배후 주거지·근린상가·소형 공장/창고의 경공매 낙찰가율 상승 전에 선점하세요.",
            "checks": ["지형도면 고시 확정 면적 및 조성원가(분양가 경쟁력)", "산단 인접 계획관리/공업지역 시세 대비 경매 최저가 비교"],
        },
        5: {
            "eta": "보상·부지조성 2~3년",
            "role": "토지보상 및 부지조성 착공 단계입니다.",
            "invest": "토지보상금의 인근 지역 재투자 효과와 공사 인력 유입(단기 숙박·원룸·식당 수요)이 동시에 발생합니다.",
            "checks": ["보상 일정·진척률 및 배후 지역 토지/다가구 거래량 추이"],
        },
        6: {
            "eta": "분양·기업입주 1~3년",
            "role": "산업시설용지·지원시설용지 분양 및 입주기업 공장 건축이 진행됩니다.",
            "invest": "분양률(입주 계약률)이 실제 배후 수요의 바로미터입니다. 분양률 70% 이상 확인 시 배후 원룸·오피스텔·상가의 공실 리스크가 크게 낮아집니다.",
            "checks": ["산업용지 실제 분양률 및 대기업·중견기업 착공 현황", "지원시설용지(상가·기숙사) 공급량 대비 배후 상권 경쟁도"],
        },
        7: {
            "eta": "준공·가동 및 상권 활성화",
            "role": "기반시설 준공 및 입주기업 본격 가동 단계입니다.",
            "invest": "실제 상주 근로자 수와 출퇴근 교통망(셔틀·광역버스·철도)을 바탕으로 안정적인 임대수익형 부동산(상가·다가구·지산)에 집중하세요.",
            "checks": ["실제 입주 가동률 및 출퇴근 시간대 배후 상권 유동인구"],
        },
    },
}


def _clean_project_name(title: str) -> str:
    """제목에서 앞의 [전략환경영향평가·...] 태그를 제거한 순수 사업명 반환"""
    t = str(title or "").strip()
    t = re.sub(r'^\[[^\]]+\]\s*', '', t).strip()
    t = re.sub(r'^\[[^\]]+\]\s*', '', t).strip()
    return t or str(title or "").strip()


def _extract_core_tokens(title: str, region: str = "") -> List[str]:
    """사업명에서 DB 교차 매칭용 핵심 키워드(노선명·구역명·지역명) 추출"""
    clean = _clean_project_name(title)
    # 괄호 안 노선 구간(예: 하남~남양주~포천) + 본명 모두 추출
    raw_parts = re.split(r'[\s\(\)\[\]\{\}·,~,\-/]+', clean)
    tokens: List[str] = []
    seen = set()
    for p in raw_parts:
        p = p.strip()
        if len(p) < 2:
            continue
        # 조사/접미 단순 정리
        p_norm = re.sub(r'(고속도로|철도|지하철|민간투자사업|민간투자|조성사업|정비사업|건설사업|개발사업)$', '', p).strip()
        candidates = [p]
        if p_norm and len(p_norm) >= 2 and p_norm != p:
            candidates.append(p_norm)
        for c in candidates:
            if len(c) < 2 or c in STOP_TOKENS or c.isdigit():
                continue
            if c not in seen:
                seen.add(c)
                tokens.append(c)
    if region and len(region.strip()) >= 2 and region.strip() not in ("전국", "민간투자시", "기타", "미정"):
        r_tok = region.strip().split()[0]
        if r_tok not in seen and len(r_tok) >= 2:
            tokens.append(r_tok)
    return tokens[:8]


def _extract_field(text: str, patterns: List[str], max_len: int = 160) -> str:
    for pat in patterns:
        m = re.search(pat, text, re.MULTILINE)
        if m:
            val = re.sub(r'\s+', ' ', (m.group(1) or '')).strip(" :·-|\t")
            if val and val not in ("-", "없음", "무", "해당없음", "표"):
                return val[:max_len]
    return ""


def parse_structured_original(
    orig_text: str,
    title: str,
    source: str,
    notice_no: str,
    review_date: str,
    completion_date: str,
) -> Dict[str, Any]:
    """EIASS / 나라장터 / KDI / 지자체 원문 텍스트에서 핵심 제원·이력·공고번호·설명회 장소 구조화 파싱"""
    t = (orig_text or "").replace("\xa0", " ")
    clean_name = _clean_project_name(title)

    biz_code = _extract_field(t, [
        r'사업코드\s*[:：]\s*([A-Z0-9\-]{5,24})',
        r'PER_CD=([A-Z0-9\-]+)',
        r'EIA_CD=([A-Z0-9\-]+)',
    ], 32)
    if not biz_code and notice_no and notice_no != "-":
        biz_code = str(notice_no).split("-")[0].strip()

    eval_type = _extract_field(t, [
        r'평가유형\s*[:：]\s*([^\n]+)',
        r'사업구분\s*[:：]\s*([^\n:]{2,40})',
    ], 50)
    status_now = _extract_field(t, [
        r'진행현황\s*[:：]\s*([^\n]+)',
    ], 60)
    developer = _extract_field(t, [
        r'사업시행자명\s*[:：]?\s*([^\n:]{2,70})',
        r'사업시행자\s*[:：]\s*(?!사업시행자 표)([^\n:]{2,70})',
        r'시행자\s*[:：]\s*([^\n:]{2,70})',
    ], 80)
    approver = _extract_field(t, [
        r'승인기관명\s*[:：]?\s*([^\n:]{2,50})',
        r'승인기관\s*[:：]\s*(?!승인기관 표)([^\n:]{2,50})',
    ], 60)
    reviewer = _extract_field(t, [
        r'협의기관\s*[:：]\s*([^\n:]{2,50})',
    ], 60)
    dept = _extract_field(t, [
        r'부서명\s*[:：]\s*([^\n:]{2,50})',
    ], 50)

    # 시점 / 종점 (EIASS 표 잔여 텍스트 ': 소재지 : 면적 : B : L' 정리)
    loc_start = _extract_field(t, [
        r'\*\s*시점\s*[:：]\s*\n?\s*([^\n\*]{4,140})',
        r'시점\s*[:：]\s*([^\n\*]{4,120})',
    ], 130)
    loc_end = _extract_field(t, [
        r'\*\s*종점\s*[:：]\s*\n?\s*([^\n\*]{4,140})',
        r'종점\s*[:：]\s*([^\n\*]{4,120})',
    ], 130)
    loc_start = re.sub(r'\s*[:：]\s*(?:소재지|면적|B\s*[:：]|L\s*[:：]).*$', '', loc_start).strip()
    loc_end = re.sub(r'\s*[:：]\s*(?:소재지|면적|B\s*[:：]|L\s*[:：]).*$', '', loc_end).strip()
    loc_general = _extract_field(t, [
        r'소재지\s*[:：]\s*(?!면적)([^\n]{4,140})',
        r'사업위치\s*[:：]\s*(?!선형|면적)([^\n]{4,140})',
        r'위\s*치\s*[:：]\s*([^\n]{4,140})',
    ], 140)
    if loc_start and loc_end:
        location_summary = f"시점: {loc_start} → 종점: {loc_end}"
    else:
        location_summary = loc_general or loc_start or ""

    # 사업규모 / 사업비 / 사업기간
    scale = _extract_field(t, [
        r'사업규모\s*[:：]\s*([0-9,\.]+\s*(?:km|㎞|m|㎡|만㎡|㎢|ha|세대|가구|호)[^\n:]{0,30})',
        r'연장\s*[:：]?\s*([0-9,\.]+\s*(?:km|㎞))',
        r'면적\s*[:：]\s*([0-9,\.]+\s*(?:㎡|만㎡|㎢|ha))',
    ], 70)
    if not scale:
        m_km = re.search(r'(\d+(?:\.\d+)?)\s*(?:km|㎞)', t, re.I)
        m_sqm = re.search(r'([\d,]+(?:\.\d+)?)\s*(㎡|만㎡|㎢)', t)
        if m_km:
            scale = f"연장 약 {m_km.group(1)} km"
        elif m_sqm:
            scale = f"면적 약 {m_sqm.group(1)} {m_sqm.group(2)}"

    budget = _extract_field(t, [
        r'사업비\s*(?:\(단위\s*[:：]\s*억원\))?\s*[:：]\s*([0-9,\.]+(?:\s*억원|\s*조원)?)',
        r'총사업비\s*[:：]?\s*([0-9,\.]+\s*(?:억원|조원|백만원))',
    ], 40)
    if budget and budget.replace(",", "").replace(".", "").isdigit():
        budget = f"{budget}억 원"

    period_raw = _extract_field(t, [
        r'사업기간\s*[:：]\s*([0-9\.\-\s~년월일]{6,40})',
    ], 50)
    period = period_raw
    m_p8 = re.search(r'(\d{4})(\d{2})(\d{2})\s*~\s*(\d{4})(\d{2})(\d{2})', period_raw)
    if m_p8:
        period = f"{m_p8.group(1)}.{m_p8.group(2)}.{m_p8.group(3)} ~ {m_p8.group(4)}.{m_p8.group(5)}.{m_p8.group(6)}"

    legal_basis = _extract_field(t, [
        r'협의대상\s*\(협의근거\)\s*[:：]\s*([^\n]{6,160})',
        r'관련법령\s*[:：]\s*([^\n]{6,140})',
    ], 150)

    hearing_places = _extract_field(t, [
        r'공람장소\s*[:：]\s*([^\n]{4,240})',
    ], 220)
    briefing_places = _extract_field(t, [
        r'설명회장소\s*[:：]\s*([^\n]{4,240})',
    ], 220)

    # 고시/공고 번호 추출 (예: 국토교통부공고제2022-1610호, 제2026-627호 등)
    notice_refs = sorted(set(re.findall(r'[가-힣]{2,12}(?:공고|고시)\s*제?\s*\d{4}\s*-\s*\d+\s*호', t)))[:8]

    # 원문 내 PDF 첨부/평가서 파일명 (대표 8개)
    pdf_names = []
    seen_pdf = set()
    for m in re.finditer(r'([^\s\[\]:]{2,60}\.pdf)', t, re.I):
        fn = m.group(1).strip()
        if fn not in seen_pdf:
            seen_pdf.add(fn)
            pdf_names.append(fn)
        if len(pdf_names) >= 10:
            break

    # 원문 내 주요 추진 이력(타임라인) 파싱
    timeline: List[Dict[str, Any]] = []
    seen_tl = set()

    def _add_tl(date_str: str, label: str, detail: str, step_hint: int):
        d_norm = re.sub(r'[./]', '-', date_str.strip())[:10]
        key = (d_norm, label)
        if key not in seen_tl and d_norm:
            seen_tl.add(key)
            timeline.append({
                "date": d_norm,
                "label": label,
                "detail": detail[:180],
                "step_hint": step_hint,
            })

    if m_p8:
        _add_tl(f"{m_p8.group(1)}-{m_p8.group(2)}-{m_p8.group(3)}", "사업기간 개시", f"공식 사업추진기간 개시 ({period})", 1)

    for pat, lbl, detail_txt, step_h in [
        (r'결정내용[\s\S]{0,80}?공고일\s*[:：]\s*(\d{4}[.\-]\d{2}[.\-]\d{2})', "평가항목 결정내용 공고", "평가항목·범위 결정내용 공람 및 의견수렴", 2),
        (r'공고일\s*[:：]\s*(\d{4}[.\-]\d{2}[.\-]\d{2})', "사전 공고·공람", "평가항목 결정내용 또는 사전 공람 공고", 2),
        (r'평가서\s*초안\s*[:：]\s*(\d{4}[.\-]\d{2}[.\-]\d{2})', "평가서 초안 접수", "전략/환경영향평가서 초안 접수 및 관계기관 검토", 3),
        (r'초안\s*공고일\s*[:：]\s*(\d{4}[.\-]\d{2}[.\-]\d{2})', "초안 공람·주민설명회", "주민공람 및 관계 시·군 설명회 개최", 3),
        (r'게시기간\s*[:：]\s*(\d{4}[.\-]\d{2}[.\-]\d{2})[\s\S]{0,120}?주민\s*등의\s*의견수렴결과', "주민의견 수렴결과 공개", "초안 주민의견 수렴 결과 및 반영여부 공식 공개", 3),
        (r'평가서\s*본안\s*[:：]\s*(\d{4}[.\-]\d{2}[.\-]\d{2})', "평가서 본안 접수(협의)", "전략/환경영향평가서 본안 접수 및 협의 진행", 3),
        (r'협의완료일\s*[:：]\s*(\d{4}[.\-]\d{2}[.\-]\d{2})', "환경영향평가 협의완료", "환경영향평가 협의 완료 통보", 5),
    ]:
        m = re.search(pat, t)
        if m:
            _add_tl(m.group(1), lbl, detail_txt, step_h)

    # 검토일/현재 공고 접수일
    if review_date and len(review_date) >= 10:
        _add_tl(review_date[:10], f"현재 공고 접수 ({eval_type or source})", f"{clean_name} — {status_now or '공식 공고 접수'}", 0)

    timeline.sort(key=lambda x: x["date"])

    return {
        "clean_name": clean_name,
        "biz_code": biz_code,
        "eval_type": eval_type,
        "status_now": status_now,
        "developer": developer,
        "approver": approver,
        "reviewer": reviewer,
        "dept": dept,
        "location_start": loc_start,
        "location_end": loc_end,
        "location_summary": location_summary,
        "scale": scale,
        "budget": budget,
        "period": period,
        "legal_basis": legal_basis,
        "hearing_places": hearing_places,
        "briefing_places": briefing_places,
        "notice_refs": notice_refs,
        "pdf_doc_names": pdf_names,
        "timeline": timeline,
    }


def build_source_access_links(item: Dict[str, Any], parsed: Dict[str, Any]) -> Dict[str, Any]:
    """기관별 직링크 유효성 판별 + 홈페이지 리다이렉트 시 바로 찾을 수 있는 검색·코드복사 링크 구성"""
    raw_url = (item.get("url") or "").strip()
    source = (item.get("source") or "").strip()
    notice_no = (item.get("notice_no") or "").strip()
    biz_code = (parsed.get("biz_code") or "").strip()
    clean_name = parsed.get("clean_name") or _clean_project_name(item.get("title") or "")
    q_name = urllib.parse.quote(clean_name)

    is_direct = True
    redirect_reason = ""
    primary_url = raw_url or "https://www.eiass.go.kr"
    primary_label = "공식 원본 공고 바로가기"
    copy_code = biz_code or (notice_no if notice_no and notice_no != "-" else clean_name)
    copy_label = "사업코드 복사"

    if "eiass.go.kr/biz/base/info/" in raw_url:
        is_direct = False
        redirect_reason = "EIASS(환경영향평가정보지원시스템) 보안정책상 외부 직링크 클릭 시 메인 화면으로 자동 이동됩니다. 아래 [사업코드 복사] 후 EIASS 사업정보 검색창에 붙여넣거나, 본 화면의 공식 원문 요약·PDF를 이용하세요."
        primary_url = "https://www.eiass.go.kr/biz/base/info/searchListNew.do"
        primary_label = "EIASS 사업정보 통합검색 열기"
        copy_code = biz_code or notice_no.split("-")[0]
        copy_label = f"사업코드({copy_code}) 복사"
    elif "g2b.go.kr" in raw_url and "bidPbancNo=" in raw_url:
        is_direct = False
        redirect_reason = "차세대 나라장터(G2B)는 외부 직링크 파라미터를 차단합니다. 공고번호를 복사한 뒤 나라장터 통합검색에 붙여넣어 조회하세요."
        primary_url = "https://www.g2b.go.kr"
        primary_label = "나라장터(G2B) 열기"
        copy_code = notice_no if notice_no and notice_no != "-" else clean_name
        copy_label = f"공고번호({copy_code}) 복사"
    elif raw_url.rstrip("/") in (
        "https://cleanup.seoul.go.kr",
        "https://www.gg.go.kr",
        "https://www.incheon.go.kr",
        "http://cleanup.seoul.go.kr",
        "https://www.molit.go.kr",
    ):
        is_direct = False
        if "molit.go.kr" in raw_url:
            redirect_reason = "국토교통부 국가계획(제5차 철도망·제3차 고속도로·제6차 국도/국지도) 마스터 연동 데이터입니다. 아래 노선명 복사 또는 네이버·구글·국토부 집중검색으로 최신 보도자료·노선도를 바로 확인하세요."
            primary_label = "국토교통부 누리집 열기"
            copy_code = clean_name
            copy_label = "노선·도로명 복사"
        else:
            redirect_reason = "지자체 정비사업 포털은 구역별 직링크를 제공하지 않아 메인 화면으로 연결됩니다. 구역명을 복사해 포털 검색창 또는 아래 공식 고시 검색을 이용해 주세요."
            primary_label = f"{source.split()[0]} 포털 열기"
            copy_code = clean_name
            copy_label = "구역·사업명 복사"

    # 연관 공식 공고·보도자료·노선도 바로검색 링크 (100% 실제 연관 결과 연결)
    google_q = urllib.parse.quote(f'"{clean_name}" 고시 OR 공고 OR 기본계획 OR 노선')
    naver_q = urllib.parse.quote(f"{clean_name} 고시 공고")
    molit_q = urllib.parse.quote(f'site:molit.go.kr OR site:eiass.go.kr "{clean_name}"')

    return {
        "is_direct_url": is_direct,
        "redirect_reason": redirect_reason,
        "raw_url": raw_url,
        "primary_url": primary_url,
        "primary_label": primary_label,
        "copy_code": copy_code,
        "copy_label": copy_label,
        "search_links": [
            {"label": "네이버 공식·기사 바로검색", "url": f"https://search.naver.com/search.naver?query={naver_q}", "icon": "fa-magnifying-glass"},
            {"label": "구글 고시·PDF 바로검색", "url": f"https://www.google.com/search?q={google_q}", "icon": "fa-file-lines"},
            {"label": "국토부·EIASS 집중검색", "url": f"https://www.google.com/search?q={molit_q}", "icon": "fa-landmark"},
        ],
    }


def _match_domain_infrastructure(
    conn: sqlite3.Connection,
    item: Dict[str, Any],
    parsed: Dict[str, Any],
    orig_text: str,
    tokens: List[str],
    track_key: str,
) -> Dict[str, Any]:
    """사업 유형별 핵심 입지 요소(도로→나들목IC / 철도→예정역사 / 재개발→정비구역 / 택지→지구·보상 / 산단→산단·업종) 교차 정리"""
    cur = conn.cursor()
    mdom = (item.get("map_domain") or "").upper()
    cat = (item.get("category") or "")
    title = item.get("title") or ""
    region = item.get("region") or ""
    full_text = f"{title}\n{item.get('description') or ''}\n{orig_text or ''}"

    # 세부 유형 결정: ROAD / RAIL / REDEV / HOUSING / INDUSTRIAL
    if mdom == "ROAD" or "도로" in cat or any(w in title for w in ("고속도로", "국도", "지방도", "나들목", "IC", "JCT", "도로")):
        focus_type = "ROAD"
    elif mdom == "RAIL" or "철도" in cat or any(w in title for w in ("철도", "지하철", "GTX", "도시철도", "전철", "트램", "호선", "선 ")):
        focus_type = "RAIL"
    elif mdom == "REDEV" or track_key == "REDEV" or "재개발" in cat or "재건축" in cat:
        focus_type = "REDEV"
    elif mdom == "INDUSTRIAL" or track_key == "INDUSTRIAL" or "산업" in cat or "산단" in title:
        focus_type = "INDUSTRIAL"
    elif mdom in ("PUBLIC_HOUSING", "URBAN_DEV") or track_key == "HOUSING" or "택지" in cat or "도시개발" in title:
        focus_type = "HOUSING"
    else:
        focus_type = "ROAD" if track_key == "SOC" else track_key

    primary_tokens = [tk for tk in tokens if len(tk) >= 2][:5]
    nodes: List[Dict[str, str]] = []
    extra_notes: List[str] = []

    if focus_type == "ROAD":
        # 0) 국가도로망 동기화 원문의 [예상 나들목(IC) · 분기점(JCT) · 주요 거점 목록] 최우선 파싱
        matched_ics = []
        seen_ic = set()
        m_ic_sec = re.search(r"\[예상 나들목\(IC\)[^\]]*\]\s*\n([\s\S]+)", orig_text or "")
        if m_ic_sec:
            for line in m_ic_sec.group(1).splitlines():
                m_li = re.match(r"^\s*(?:\d+\.|\-)\s*([^—\-\n]+?)\s*(?:—|\-)\s*(.+)$", line)
                if m_li:
                    ic_nm = m_li.group(1).strip()
                    ic_det = m_li.group(2).strip()
                    if ic_nm and ic_nm not in seen_ic:
                        seen_ic.add(ic_nm)
                        matched_ics.append({
                            "name": ic_nm,
                            "sub": "본 노선 예상 IC·거점",
                            "detail": ic_det,
                            "tag": "본노선 예정IC",
                        })

        # 1) highway_ic_locations 교차 조회 (1차: 사업 고유명 정확 매칭, 2차: 경유 지역 연계 IC 보강)
        try:
            for idx_tk, tk in enumerate(primary_tokens[:4]):
                tag_lbl = "본노선 IC" if idx_tk == 0 else "인근 연계 IC"
                rows = cur.execute(
                    "SELECT ic_name, tentative_name, road_name, ic_type, stage_detail, dong_name, completion_year "
                    "FROM highway_ic_locations "
                    "WHERE road_name LIKE ? OR ic_name LIKE ? OR tentative_name LIKE ? OR dong_name LIKE ? "
                    "LIMIT 10",
                    (f"%{tk}%", f"%{tk}%", f"%{tk}%", f"%{tk}%"),
                ).fetchall()
                for r in rows:
                    ic_nm = r[0] or r[1] or ""
                    key = (ic_nm, r[2] or "")
                    if ic_nm and key not in seen_ic:
                        seen_ic.add(key)
                        matched_ics.append({
                            "name": ic_nm,
                            "sub": f"{r[2] or '-'} · {r[3] or 'IC/JCT'}",
                            "detail": " / ".join([x for x in [r[5], r[4], (f"목표 {r[6]}" if r[6] else "")] if x]),
                            "tag": tag_lbl,
                        })
                if len(matched_ics) >= 10:
                    break
        except Exception:
            pass

        # 2) road_project_segments 교차 조회 (고유 사업명 우선, 보조 시 2개 이상 경유토큰 동시 일치만 허용)
        try:
            rsegs = []
            if primary_tokens:
                rsegs = cur.execute(
                    "SELECT project_name, road_name, section_name, stage, target_year, summary "
                    "FROM road_project_segments "
                    "WHERE project_name LIKE ? OR road_name LIKE ? OR section_name LIKE ? LIMIT 5",
                    (f"%{primary_tokens[0]}%", f"%{primary_tokens[0]}%", f"%{primary_tokens[0]}%"),
                ).fetchall()
            if not rsegs and len(primary_tokens) >= 2:
                cand_rows = cur.execute(
                    "SELECT project_name, road_name, section_name, stage, target_year, summary FROM road_project_segments"
                ).fetchall()
                for rs in cand_rows:
                    hay = f"{rs[0] or ''} {rs[1] or ''} {rs[2] or ''}"
                    hit_cnt = sum(1 for tk in primary_tokens[:4] if tk in hay)
                    if hit_cnt >= 2:
                        rsegs.append(rs)
                        if len(rsegs) >= 4:
                            break
            for rs in rsegs:
                extra_notes.append(
                    f"노선 DB 매칭: {rs[0] or rs[1]} ({rs[2] or '전구간'}) · 단계: {rs[3] or '-'} · 목표: {rs[4] or '-'}"
                )
        except Exception:
            pass

        # 3) 원문에서 직접 IC / JCT / 나들목 / 분기점 추출
        ic_mentions = sorted(set(re.findall(r'([가-힣A-Za-z0-9]{2,12}(?:IC|JCT|나들목|분기점))', full_text)))
        for m_ic in ic_mentions[:10]:
            if m_ic not in {x["name"] for x in matched_ics} and len(m_ic) <= 15:
                matched_ics.append({"name": m_ic, "sub": "공고 원문 언급", "detail": "원문 내 표기된 나들목/분기점", "tag": "원문추출"})

        # 4) 원문 공람장소·행정복지센터·시점/종점 기반 경유 거점(예상 나들목 후보 읍면동) 추출
        corridor_dongs = []
        if parsed.get("hearing_places"):
            # 괄호 안 행정복지센터 목록(예: 와부조안, 금곡양정, 호평평내, 진건퇴계원, 진접오남) 또는 읍/면/동 추출
            m_paren = re.findall(r'행정복지센터\s*\(([^)]+)\)', parsed["hearing_places"])
            for grp in m_paren:
                for tok in re.split(r'[,·/\s]+', grp):
                    tok = tok.strip()
                    if len(tok) >= 2:
                        corridor_dongs.append(tok)
            for d in re.findall(r'([가-힣]{2,6}(?:읍|면|동))', parsed["hearing_places"]):
                if d not in corridor_dongs and d not in ("행정동", "부동산"):
                    corridor_dongs.append(d)
        if parsed.get("location_start"):
            matched_ics.insert(0, {"name": "시점 접속부", "sub": "노선 기점", "detail": parsed["location_start"], "tag": "시점"})
        if parsed.get("location_end"):
            matched_ics.append({"name": "종점 접속부", "sub": "노선 종점", "detail": parsed["location_end"], "tag": "종점"})
        if corridor_dongs:
            extra_notes.append("원문 공람·경유 핵심 읍면동(예상 IC·접속 거점 후보): " + ", ".join(corridor_dongs[:12]))

        nodes = matched_ics[:14]
        return {
            "focus_type": "ROAD",
            "badge": "도로 · 나들목(IC) 특화 분석",
            "title": "🛣️ 도로 노선 및 나들목(IC) · 분기점(JCT) · 경유 거점 정리",
            "nodes_label": "연관 나들목(IC) · 분기점 · 시종점",
            "nodes": nodes,
            "extra_notes": extra_notes,
            "core_invest_points": [
                "【나들목(IC) 반경 1~3km 선점】 고속도로는 도로변 자체가 아니라 '나들목(IC) 진입 5분 이내' 생활권·물류/근생 토지가 실질 수혜지입니다.",
                "【경유 읍면동 공람거점 추적】 전략환평·기본계획 단계에서 주민설명회·공람이 개최되는 읍면동이 향후 IC 접속 유력 거점입니다.",
                "【편입 vs 비편입 구분】 노선 선형 직하부는 보상(편입) 관점, IC 접속 국도·지방도 변은 개발·시세차익 관점으로 경공매 전략을 분리하세요.",
            ],
            "risk_points": [
                "주민 민원(노선 우회·지하화 요구) 또는 환경영향평가 보완 시 기본설계·착공이 1~2년 지연될 수 있습니다.",
                "민자사업(BTO 등)은 실시협약·PF 조달 조건에 따라 착공 시점이 변동될 수 있습니다.",
            ],
        }

    elif focus_type == "RAIL":
        matched_st = []
        seen_st = set()
        # 0) 제5차 철도망·예정철도 원문의 [예정역사 · 환승거점 목록] 최우선 파싱
        m_st_sec = re.search(r"\[예정역사[^\]]*\]\s*\n([\s\S]+)", orig_text or "")
        if m_st_sec:
            for line in m_st_sec.group(1).splitlines():
                m_li = re.match(r"^\s*(?:\d+\.|\-)\s*([^—\n]+?)\s*—\s*(.+)$", line)
                if m_li:
                    st_nm = m_li.group(1).strip()
                    st_det = m_li.group(2).strip()
                    if st_nm and st_nm not in seen_st:
                        seen_st.add(st_nm)
                        matched_st.append({
                            "name": st_nm,
                            "sub": "본 노선 예정·연계역사",
                            "detail": st_det,
                            "tag": "본노선 예정역",
                        })

        # 1) 원문에서 예정역사/역명 추출
        for st_nm in sorted(set(re.findall(r'([가-힣0-9]{2,10}역)(?![사적지|할|량|전|대|학])', full_text))):
            if st_nm not in seen_st and st_nm not in ("지역역", "구역역", "전역역", "권역역"):
                seen_st.add(st_nm)
                matched_st.append({"name": st_nm, "sub": "원문 언급 역사", "detail": "공고·원문 내 명시된 역사/환승거점", "tag": "예정·연계역"})
        # 2) subways 테이블 교차 조회
        try:
            for tk in primary_tokens[:4]:
                rows = cur.execute(
                    "SELECT name, line, status, address FROM subways WHERE line LIKE ? OR name LIKE ? OR address LIKE ? LIMIT 15",
                    (f"%{tk}%", f"%{tk}%", f"%{tk}%"),
                ).fetchall()
                for r in rows:
                    nm = r[0] or ""
                    if nm and nm not in seen_st:
                        seen_st.add(nm)
                        matched_st.append({
                            "name": nm if nm.endswith("역") else f"{nm}역",
                            "sub": f"{r[1] or '-'} ({r[2] or '기존/예정'})",
                            "detail": r[3] or "",
                            "tag": "DB연동 역사",
                        })
                if len(matched_st) >= 14:
                    break
        except Exception:
            pass
        # 3) subway_lines 매칭
        try:
            for tk in primary_tokens[:3]:
                lrows = cur.execute("SELECT line, status FROM subway_lines WHERE line LIKE ? LIMIT 5", (f"%{tk}%",)).fetchall()
                for lr in lrows:
                    extra_notes.append(f"철도 노선 DB 매칭: {lr[0]} (현황: {lr[1] or '추진중'})")
                if lrows:
                    break
        except Exception:
            pass

        return {
            "focus_type": "RAIL",
            "badge": "지하철 · 철도 예정역사 특화 분석",
            "title": "🚇 철도·지하철 노선 및 예정역사 · 환승거점 정리",
            "nodes_label": "연관 예정역사 · 환승역 목록",
            "nodes": matched_st[:14],
            "extra_notes": extra_notes,
            "core_invest_points": [
                "【예정역사 300~500m 역세권】 기본계획·기본설계 단계에서 출입구 위치가 확정되면 도보 5~7분 이내 아파트·오피스텔·상가가 1차 수혜를 받습니다.",
                "【3대 가격 반영 타이밍】 ① 예타/기본계획 고시 → ② 착공 → ③ 개통 1년 전 순으로 3단계 시세 점프가 발생합니다.",
                "【환승역 더블 수혜】 기존 노선과 교차하는 환승역 및 서울 주요 업무지구(강남·여의도·광화문) 30분대 직결 정거장을 최우선 검토하세요.",
            ],
            "risk_points": [
                "차량기지 위치 갈등, 역사 신설 추가 비용(지자체 원인자부담) 협의 지연 시 개통이 순연될 수 있습니다.",
                "예비타당성조사·기본계획 단계에서는 역 위치가 최종 변경될 수 있으므로 확정 전 과도한 프리미엄 매수는 금물입니다.",
            ],
        }

    elif focus_type == "REDEV":
        matched_zones = []
        seen_z = set()
        try:
            for tk in primary_tokens[:4]:
                rows = cur.execute(
                    "SELECT name, propel_cd FROM redevelopment_zones WHERE name LIKE ? LIMIT 10",
                    (f"%{tk}%",),
                ).fetchall()
                for r in rows:
                    nm = r[0] or ""
                    if nm and nm not in seen_z:
                        seen_z.add(nm)
                        matched_zones.append({
                            "name": nm,
                            "sub": f"추진단계 코드: {r[1] or '정비구역'}",
                            "detail": "지도 정비구역 레이어 연동 확인",
                            "tag": "정비구역 DB",
                        })
                if len(matched_zones) >= 8:
                    break
        except Exception:
            pass

        # 원문 세대수/용적률/면적 보강
        m_hh = re.search(r'([\d,]+)\s*(?:세대|가구)', full_text)
        m_far = re.search(r'용적률\s*[:：]?\s*([0-9\.]+%)', full_text)
        if m_hh:
            extra_notes.append(f"계획 세대수: 약 {m_hh.group(1)}세대")
        if m_far:
            extra_notes.append(f"계획 용적률: {m_far.group(1)}")

        return {
            "focus_type": "REDEV",
            "badge": "재개발 · 재건축 정비사업 특화 분석",
            "title": "🏗️ 재개발·재건축 정비구역 현황 및 권리·분담금 핵심 정리",
            "nodes_label": "연관 정비구역 · 사업지 정보",
            "nodes": matched_zones[:10],
            "extra_notes": extra_notes,
            "core_invest_points": [
                "【권리산정기준일 최우선 검증】 기준일 이후 지분 쪼개기·신축·분할 필지는 입주권이 불가(현금청산)하므로 건축물대장·등기부로 반드시 확인하세요.",
                "【경매 조합원 지위 승계】 투기과열지구 재건축(조합설립 이후)·재개발(관리처분 이후) 물건은 금융기관 경매 등 법정 예외 요건 충족 시에만 입주권 승계가 가능합니다.",
                "【사업성·분담금 체크】 일반분양 비율, 용적률, 최근 공사비(평당 800~1,000만 원대) 반영 추정 추가분담금을 총투자금에 반드시 합산하세요.",
            ],
            "risk_points": [
                "분양신청 기간 도과 미신청 물건은 경매 낙찰을 받아도 현금청산 처리되므로 반드시 조합에 분양신청 여부를 사전 조회해야 합니다.",
                "공사비 증액 갈등·조합 내 분쟁·문화재/일조권 심의로 사업기간이 2~3년 이상 늘어날 수 있습니다.",
            ],
        }

    elif focus_type == "INDUSTRIAL":
        matched_ind = []
        seen_i = set()
        try:
            for tk in primary_tokens[:4]:
                rows = cur.execute(
                    "SELECT name, lat, lng FROM industrial_complexes WHERE name LIKE ? LIMIT 10",
                    (f"%{tk}%",),
                ).fetchall()
                for r in rows:
                    nm = r[0] or ""
                    if nm and nm not in seen_i:
                        seen_i.add(nm)
                        matched_ind.append({
                            "name": nm,
                            "sub": "산업단지 DB 연동",
                            "detail": f"좌표 ({r[1]:.4f}, {r[2]:.4f})" if r[1] and r[2] else "지도 산단 레이어 확인",
                            "tag": "산업단지 DB",
                        })
                if len(matched_ind) >= 8:
                    break
        except Exception:
            pass

        ind_sectors = re.findall(r'(반도체|바이오|이차전지|2차전지|AI|데이터센터|물류|자동차|항공|방산|화학|기계|소부장|첨단)', full_text)
        if ind_sectors:
            extra_notes.append("추정 핵심 유치업종 키워드: " + ", ".join(sorted(set(ind_sectors))))

        return {
            "focus_type": "INDUSTRIAL",
            "badge": "산업단지(공단) 특화 분석",
            "title": "🏭 산업단지(공단) 조성 개요 및 배후 수요·물류 핵심 정리",
            "nodes_label": "연관 산업단지 · 클러스터",
            "nodes": matched_ind[:10],
            "extra_notes": extra_notes,
            "core_invest_points": [
                "【직주근접 배후 주거 수요】 산단 반경 3~8km(차량 10~15분) 내 아파트·오피스텔·다가구 주택은 근로자 유입으로 임대수익과 매매 하방 경직성이 강화됩니다.",
                "【앵커기업·분양률 확인】 대기업·첨단업종(반도체·바이오·물류) 앵커 유무와 산업용지 실제 분양률이 배후 부동산 가치 상승의 결정 변수입니다.",
                "【진입도로·IC 연계】 산단 진입도로 신설 및 고속도로 IC 연결 구간 인접 계획관리지역 공장·창고 경공매 물건의 실수요 매각가 상승을 노리세요.",
            ],
            "risk_points": [
                "경기 둔화 시 민간 산업단지 미분양·착공 지연 리스크가 있으므로 지자체 공영개발 여부 및 입주의향 기업 확보율을 확인해야 합니다.",
                "공해·악취·대형 화물차 통행 인접 주거지는 오히려 선호도가 낮아질 수 있어 주거지 이격거리를 고려하세요.",
            ],
        }

    else:  # HOUSING (택지개발 / 공공주택지구 / 도시개발)
        matched_du = []
        seen_d = set()
        try:
            for tk in primary_tokens[:4]:
                rows = cur.execute(
                    "SELECT name FROM district_units WHERE name LIKE ? LIMIT 10",
                    (f"%{tk}%",),
                ).fetchall()
                for r in rows:
                    nm = r[0] or ""
                    if nm and nm not in seen_d:
                        seen_d.add(nm)
                        matched_du.append({
                            "name": nm,
                            "sub": "지구단위·택지 DB 연동",
                            "detail": "지도 택지/지구단위 레이어 확인",
                            "tag": "지구단위 DB",
                        })
                if len(matched_du) >= 8:
                    break
        except Exception:
            pass

        m_hh = re.search(r'([\d,]+)\s*(?:세대|가구|호)', full_text)
        if m_hh:
            extra_notes.append(f"수용 계획 규모: 약 {m_hh.group(1)}세대/호")

        return {
            "focus_type": "HOUSING",
            "badge": "택지개발 · 도시개발 특화 분석",
            "title": "🏘️ 택지개발·도시개발 지구 현황 및 보상·배후지 핵심 정리",
            "nodes_label": "연관 지구·구역 정보",
            "nodes": matched_du[:10],
            "extra_notes": extra_notes,
            "core_invest_points": [
                "【수용(공공택지) vs 환지(도시개발) 구분】 공공택지는 보상금·대토보상·이주자택지 전략, 환지방식 도시개발은 감보율과 체비지·환지 예정지 가치 분석이 핵심입니다.",
                "【보상금 유입 배후지 공략】 토지보상 개시 전후 지구 경계 외곽 1~5km 인접 토지·꼬마빌딩·아파트로 대체 매수 자금이 집중됩니다.",
                "【광역교통·자족용지 체크】 신도시·택지지구는 철도/도로 광역교통개선대책 확정 여부와 자족시설 비율에 따라 장기 시세가 갈립니다.",
            ],
            "risk_points": [
                "공람공고일 이후 지구 내 매수 물건은 이주자택지·협의양도인택지 공급 자격이 제한될 수 있습니다.",
                "대규모 입주 집중기에는 일시적 공급 과잉(역전세)이 발생할 수 있어 입주 타임라인 점검이 필요합니다.",
            ],
        }


def _find_related_issues(conn: sqlite3.Connection, item: Dict[str, Any], tokens: List[str]) -> List[Dict[str, Any]]:
    """DB 내 동일 사업의 과거·연관 공고 이력 조회 (최대 10건)"""
    cur = conn.cursor()
    self_id = int(item.get("id") or 0)
    search_tokens = [tk for tk in tokens if len(tk) >= 2][:2]
    if not search_tokens:
        return []

    results = []
    seen_ids = {self_id}
    try:
        # 1차: 핵심 첫 토큰으로 검색 (가장 정확)
        first_tk = search_tokens[0]
        rows = cur.execute(
            "SELECT id, title, source, agency, notice_no, stage, map_domain, process_track, process_step, review_date, completion_date, url "
            "FROM detected_issues "
            "WHERE is_real = 1 AND id != ? AND title LIKE ? "
            "ORDER BY review_date ASC LIMIT 12",
            (self_id, f"%{first_tk}%"),
        ).fetchall()
        for r in rows:
            if r[0] in seen_ids:
                continue
            seen_ids.add(r[0])
            results.append({
                "id": r[0],
                "title": r[1],
                "source": r[2],
                "agency": r[3] or r[2],
                "notice_no": r[4] or "-",
                "stage": r[5],
                "map_domain": r[6],
                "process_track": r[7],
                "process_step": int(r[8] or 3),
                "review_date": r[9] or "",
                "completion_date": r[10] or "",
                "url": r[11] or "",
            })
    except Exception as e:
        logger.warning(f"Related issues lookup warning: {e}")
    return results[:10]


def _build_steps_dossier(
    proc_info: Dict[str, Any],
    item: Dict[str, Any],
    parsed: Dict[str, Any],
    related_issues: List[Dict[str, Any]],
    domain_focus: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """1~7단계 각각의 완료 이력 · 현재 진행 내용 · 향후 계획 · 실전 투자 포인트를 빠짐없이 채워 반환"""
    track_key = proc_info.get("track_key") or "SOC"
    cur_step = int(proc_info.get("current_step") or 3)
    steps = proc_info.get("steps") or []
    guide_map = STEP_INVEST_GUIDE.get(track_key, STEP_INVEST_GUIDE["SOC"])

    # 연관 DB 공고들을 단계별로 매핑
    rel_by_step: Dict[int, List[Dict[str, Any]]] = {}
    for rel in related_issues:
        st_no = int(rel.get("process_step") or 0)
        if 1 <= st_no <= 7:
            rel_by_step.setdefault(st_no, []).append(rel)

    # 원문 타임라인을 단계별로 매핑
    tl_by_step: Dict[int, List[Dict[str, Any]]] = {}
    for ev in (parsed.get("timeline") or []):
        h = int(ev.get("step_hint") or 0)
        target_s = cur_step if h == 0 else min(max(1, h), 7)
        tl_by_step.setdefault(target_s, []).append(ev)

    enriched_steps: List[Dict[str, Any]] = []
    for st in steps:
        no = int(st.get("no") or 1)
        status = st.get("status") or ("done" if no < cur_step else ("current" if no == cur_step else "upcoming"))
        g = guide_map.get(no, {})

        step_records: List[str] = []
        # 1) 원문에서 추출한 실제 날짜 이력
        for ev in tl_by_step.get(no, []):
            step_records.append(f"[{ev['date']}] {ev['label']} — {ev['detail']}")
        # 2) DB 내 동일 사업의 다른 공고
        for rel in rel_by_step.get(no, [])[:3]:
            step_records.append(f"[{rel['review_date'] or '-'}] ({rel['source']}) {rel['title']}")

        # 단계 상태별 핵심 요약 문구 작성
        if status == "done":
            if step_records:
                summary_text = (
                    f"현재 사업이 {cur_step}단계({proc_info.get('current_name')})에 도달함에 따라 선행 통과된 단계입니다. "
                    f"{g.get('role', '')}"
                )
            else:
                extra_basis = f" (협의근거: {parsed['legal_basis']})" if no == 1 and parsed.get("legal_basis") else ""
                summary_text = (
                    f"본 사업은 이미 {cur_step}단계({proc_info.get('current_name')})에 진입하여 본 선행 절차를 통과(또는 병행 충족)한 상태입니다. "
                    f"{g.get('role', '')}{extra_basis}"
                )
                if no == 1 and parsed.get("period"):
                    step_records.append(f"공식 사업기간: {parsed['period']} / 승인기관: {parsed.get('approver') or item.get('agency') or '-'}")
                if no == 2 and parsed.get("notice_refs"):
                    step_records.append("원문 확인 사전 고시·공고: " + ", ".join(parsed["notice_refs"][:3]))
        elif status == "current":
            cur_facts = []
            if parsed.get("status_now"):
                cur_facts.append(f"진행현황: {parsed['status_now']}")
            if item.get("review_date"):
                cur_facts.append(f"접수/검토일: {item['review_date']}")
            if item.get("completion_date"):
                cur_facts.append(f"완료예정일: {item['completion_date']} ({item.get('dday_label') or ''})")
            if parsed.get("developer"):
                cur_facts.append(f"사업시행자: {parsed['developer']}")
            if parsed.get("location_summary"):
                cur_facts.append(f"위치/구간: {parsed['location_summary']}")
            if parsed.get("scale"):
                cur_facts.append(f"규모: {parsed['scale']}")
            if parsed.get("hearing_places"):
                cur_facts.append(f"공람장소: {parsed['hearing_places'][:140]}")
            summary_text = (
                f"★ 현재 공식 공고가 감지된 핵심 진행 단계입니다. {g.get('role', '')}"
            )
            if cur_facts:
                step_records = cur_facts + step_records
        else:
            steps_ahead = no - cur_step
            summary_text = (
                f"현재 {cur_step}단계 완료 후 {steps_ahead}단계 뒤에 진행될 예정 절차입니다. {g.get('role', '')}"
            )
            if not step_records:
                step_records.append(f"예상 진행 시점: {g.get('eta', '후속 절차 진행 시 고시 예정')}")
                step_records.append(f"다음 공식 감지 시그널: {st.get('signal') or '-'} ({st.get('parallel') or '-'})")

        enriched_steps.append({
            "no": no,
            "name": st.get("name") or f"{no}단계",
            "short": st.get("short") or st.get("name") or f"{no}단계",
            "status": status,
            "status_label": "완료" if status == "done" else ("현재 진행 중" if status == "current" else "향후 예정"),
            "milestone": st.get("milestone") or "",
            "signal": st.get("signal") or "",
            "parallel": st.get("parallel") or "",
            "eta": g.get("eta") or "",
            "summary": summary_text,
            "records": step_records[:6],
            "invest_point": g.get("invest") or st.get("invest_tip") or "",
            "checks": g.get("checks") or [],
            "related_issues": rel_by_step.get(no, [])[:4],
        })

    return enriched_steps


def build_issue_dossier(issue_id: int, refresh: bool = False) -> Dict[str, Any]:
    """단일 이슈에 대한 완전 구조화 심층 분석 데이터(모달 + 단일 PDF 공용) 생성"""
    orig_resp = get_issue_original(issue_id=issue_id, refresh=refresh)
    if orig_resp.get("status") != "success":
        return orig_resp

    item = orig_resp["data"]
    orig_text = item.get("original_content") or ""
    proc_info = item.get("process_info") or classify_process_step(
        map_domain=item.get("map_domain") or "",
        category=item.get("category") or "",
        title=item.get("title") or "",
        description=item.get("description") or "",
        source=item.get("source") or "",
        stage=item.get("stage") or "",
        original_excerpt=orig_text[:2000],
    )
    parsed = parse_structured_original(
        orig_text=orig_text,
        title=item.get("title") or "",
        source=item.get("source") or "",
        notice_no=item.get("notice_no") or "",
        review_date=item.get("review_date") or "",
        completion_date=item.get("completion_date") or "",
    )
    tokens = _extract_core_tokens(item.get("title") or "", item.get("region") or "")
    source_access = build_source_access_links(item, parsed)

    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("PRAGMA busy_timeout=30000;")
    try:
        domain_focus = _match_domain_infrastructure(
            conn=conn,
            item=item,
            parsed=parsed,
            orig_text=orig_text,
            tokens=tokens,
            track_key=proc_info.get("track_key") or "SOC",
        )
        related_issues = _find_related_issues(conn, item, tokens)
    finally:
        conn.close()

    steps_detail = _build_steps_dossier(
        proc_info=proc_info,
        item=item,
        parsed=parsed,
        related_issues=related_issues,
        domain_focus=domain_focus,
    )

    return {
        "status": "success",
        "data": {
            "issue": item,
            "parsed": parsed,
            "source_access": source_access,
            "process_info": proc_info,
            "steps_detail": steps_detail,
            "domain_focus": domain_focus,
            "related_issues": related_issues,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        },
    }


def _build_single_decision_brief(
    item: Dict[str, Any],
    parsed: Dict[str, Any],
    proc: Dict[str, Any],
    dfocus: Dict[str, Any],
    related: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """단일 고시·보도자료 PDF 최상단에 수록되는 [종합 투자 의사결정 판정 카드] 생성"""
    score = int(item.get("importance_score") or 72)
    stars = int(item.get("importance_stars") or 3)
    cur_step = int(proc.get("current_step") or 3)
    tot_steps = int(proc.get("total_steps") or 7)
    track_key = str(proc.get("track_key") or "SOC")
    focus_type = str(dfocus.get("focus_type") or "SOC")
    src = str(item.get("source") or "")
    is_press = ("보도자료" in src)
    loc_txt = parsed.get("location_summary") or item.get("region") or "해당 사업권역"
    nodes = dfocus.get("nodes") or []
    top_nodes_txt = ", ".join(str(n.get("name") or "") for n in nodes[:4] if n.get("name")) or "원문 및 지형도면 고시 확인 필요"

    # 1) 투자 매력도 등급 & 진입 타이밍 판정
    if is_press:
        if score >= 82 or stars >= 4:
            grade, grade_lbl = "B+", "🟡 정책 선행 포착 · 공식고시 추적 권장 (보도자료)"
            grade_col, grade_bg = "#92400e", "#fffbeb"
            timing = "정책 발표·보도 단계 — 공식 공람·고시·지형도면 확정 전까지 추격매수 자제, 핵심 거점 후보지 리스트업 구간"
        else:
            grade, grade_lbl = "C+", "⚪ 동향 참고 · 중장기 모니터링 (보도자료)"
            grade_col, grade_bg = "#475569", "#f8fafc"
            timing = "언론·보도 참고 단계 — 지자체 공식 공고·타당성 용역 발주 전환 시점까지 관망 권장"
    else:
        if cur_step in (3, 4, 5, 6) and (score >= 82 or stars >= 4):
            grade, grade_lbl = "A+", "🟢 최우선 실전 검토 · 선점/보상 골든타임 (GO)"
            grade_col, grade_bg = "#065f46", "#ecfdf5"
            timing = (
                "구역·노선 윤곽 확정 및 인허가 본격화 구간 — 지형도면/착공 전 저평가 경공매 선점 또는 보상수익률 정밀 검토 적기"
                if cur_step <= 5 else
                "지형도면 확정·보상/관리처분 임박 구간 — 보상금 유입 인접지 및 확정 권리 물건 집중 공략 적기"
            )
        elif cur_step >= 5 or score >= 76:
            grade, grade_lbl = "A", "🟢 적극 검토 · 실전 매물 교차 검증 구간 (GO)"
            grade_col, grade_bg = "#065f46", "#f0fdf4"
            timing = "사업 가시성이 높아진 단계 — 현장 임장 및 인접 경공매·실거래가 괴리율 비교 후 선별 입찰 권장"
        elif cur_step == 2:
            grade, grade_lbl = "B+", "🟡 관문 통과 추적 · 선별적 선점 검토 (WATCH)"
            grade_col, grade_bg = "#1e40af", "#eff6ff"
            timing = "예타·구역지정·전략환평 관문 단계 — 통과 시 1차 시세 점프 예상, 탈락·지연 리스크 감안한 안전마진 필수"
        else:
            grade, grade_lbl = "B", "🔵 초기 구상 · 중장기 수혜 축 리스트업 (MONITOR)"
            grade_col, grade_bg = "#334155", "#f8fafc"
            timing = "초기 계획·발주 단계 — 단기 시세 차익보다 3~5년 이상 장기 보유 가능한 저평가 거점 모니터링 적합"

    # 2) 유형별 3대 실전 시나리오 전략 (경공매·NPL / 토지보상·인접지 / 회피·주의 조건)
    if focus_type == "ROAD" or track_key == "ROAD":
        sc_auction = f"[{loc_txt}] 예정 IC·JCT({top_nodes_txt}) 반경 1~3km 내 계획관리지역·준보전산지·4m↑ 접도 토지 및 배후 창고/근생 경공매 선별 공략"
        sc_comp = "노선 직하부 편입 필지는 표준지 공시지가 대비 감정가·잔여지 매수청구 수익률 분석, 비편입 IC 접속부 필지는 물류·근생 개발 수혜 집중"
        sc_avoid = "전략환평 대안노선 미확정 상태의 직하부 고가 매수, 접도구역·완충녹지·상수원/GB 저촉으로 건축 불가한 필지 회피"
    elif focus_type == "RAIL" or (track_key == "SOC" and any(k in str(item.get("title") or "") for k in ("철도", "지하철", "GTX", "역", "선"))):
        sc_auction = f"[{loc_txt}] 예정·환승 역사({top_nodes_txt}) 반경 300~500m 초역세권 아파트·오피스텔·상가 경공매 선점 (기본계획·착공 전 저평가 구간)"
        sc_comp = "역사 출입구 예정지 인접 용도지역 상향(준주거·상업·역세권 활성화) 가능 필지 및 철도지하화 상부 연계 구역 선제 검토"
        sc_avoid = "정거장(역사) 없이 선로만 통과하는 구간의 단순 인근 매물, 보도자료 건의 노선을 확정 개통으로 오인한 단기 고점 추격매수 회피"
    elif track_key == "REDEV":
        sc_auction = f"[{loc_txt}] 권리산정기준일 이전 적법 물건 중 법원 경매(토지거래허가 제외 특례·금융기관 채무불이행 승계 예외) 대상 집중 탐색"
        sc_comp = "대지지분·종전자산 추정가 대비 프리미엄(P) 및 평당 공사비(800~1,000만원+) 반영 추정 비례율·추가분담금을 반드시 역산 후 입찰가 결정"
        sc_avoid = "권리산정기준일 이후 신축·분할·지분쪼개기 물건(현금청산/물딱지), 분양신청 미신청 물건 및 투기과열지구 조합원 지위 승계 불가 물건 절대 회피"
    elif track_key == "HOUSING":
        sc_auction = f"[{loc_txt}] 지구 경계 바로 바깥 비편입 인접 생활권·역세권 아파트 및 상가·토지 경공매 공략 (토지보상금 재유입 대체투자 수요 수혜)"
        sc_comp = "지구 내 편입 필지는 공람공고일 이전 보유 요건(대토보상·이주자택지) 충족 여부 확인 후, 미충족 시 순수 현금보상 수익률 관점으로만 접근"
        sc_avoid = "개발행위허가 제한(최대 5년)으로 활용이 묶이는 지구 내 맹지·지분토지 고가 낙찰 및 대규모 입주장 직전 인근 구도심 고점 매수 회피"
    else:  # INDUSTRIAL / URBAN_DEV / 기타
        sc_auction = f"[{loc_txt}] 사업지 출퇴근 10~15분 배후 주거지(신축 아파트·오피스텔) 및 진입도로 인접 계획관리지역·물류/창고 부지 경공매 선별"
        sc_comp = "환지방식(감보율 40~55% 검증) vs 수용방식(보상금 풀림 효과)을 구분하고, 앵커기업 유치·분양률 70% 이상 확인 시 수익형 매물 진입"
        sc_avoid = "앵커기업 미확정·미분양 장기화 우려 외곽 산단 배후 수익형(공실 리스크) 및 상수원·수변·GB·공익용산지 규제 저촉 토지 회피"

    # 3) 입찰·매수 전 필수 검증 5대 체크리스트
    cur_guide = STEP_INVEST_GUIDE.get(track_key, STEP_INVEST_GUIDE["SOC"]).get(cur_step, {})
    base_checks = list(cur_guide.get("checks") or [])
    extra_checks = [
        f"공식 원문·지형도면({parsed.get('biz_code') or item.get('notice_no') or '고시번호'}) 기준 대상 지번의 편입·경계·행위제한 여부 직접 확인",
        "토지이음(eum.go.kr)에서 용도지역·산지구분(준보전/보전)·개발행위허가제한·토지거래허가구역 교차 검증",
        f"연관 감지 이력({len(related)}건) 및 최근 실거래가·경매 낙찰가율 대비 안전마진(최소 15~20%↑) 확보 여부 점검",
    ]
    if is_press:
        extra_checks.insert(0, "보도자료 발표 내용의 실제 지자체 고시·공람·국가계획 확정 고시 전환 여부 공식 확인")
    final_checks: List[str] = []
    for ck in (base_checks + extra_checks):
        if ck and ck not in final_checks:
            final_checks.append(ck)
        if len(final_checks) >= 5:
            break

    return {
        "grade": grade,
        "grade_label": grade_lbl,
        "grade_color": grade_col,
        "grade_bg": grade_bg,
        "is_press": is_press,
        "timing": timing,
        "target_summary": f"핵심 위치: {loc_txt} / 주요 거점: {top_nodes_txt} / 규모: {parsed.get('scale') or '원문 세부도서 참조'}",
        "sc_auction": sc_auction,
        "sc_comp": sc_comp,
        "sc_avoid": sc_avoid,
        "checklist": final_checks,
    }


def build_single_issue_pdf_bytes(issue_id: int) -> Tuple[bytes, str, Dict[str, Any]]:
    """개별 개발사업 의사결정형 심층 분석 A4 벡터 PDF 생성 (Playwright Chromium + 한글 폰트)"""
    res = build_issue_dossier(issue_id=issue_id, refresh=False)
    if res.get("status") != "success":
        raise ValueError(res.get("message") or "해당 이슈를 찾을 수 없습니다.")

    d = res["data"]
    item = d["issue"]
    parsed = d["parsed"]
    proc = d["process_info"]
    steps = d["steps_detail"]
    dfocus = d["domain_focus"]
    sacc = d["source_access"]
    related = d["related_issues"]
    decision = _build_single_decision_brief(item, parsed, proc, dfocus, related)

    def esc(v: Any) -> str:
        return html.escape(str(v or ""))

    clean_title = parsed.get("clean_name") or item.get("title") or f"이슈_{issue_id}"
    cur_step = proc.get("current_step", 3)
    tot_steps = proc.get("total_steps", 7)
    cur_name = proc.get("current_name", "")
    pct = proc.get("progress_pct", 0)
    now_str = d["generated_at"]

    # 1) 핵심 제원 표
    spec_rows = [
        ("공식 사업명", item.get("title") or "-"),
        ("사업 분야 / 절차", f"{dfocus.get('badge')} · {proc.get('track_name')} (현재 {cur_step}/{tot_steps}단계 · {cur_name} · {pct}%)"),
        ("사업코드 / 공고번호", f"{parsed.get('biz_code') or '-'} (원본번호: {item.get('notice_no') or '-'})"),
        ("시행자 / 승인·협의기관", f"시행자: {parsed.get('developer') or '-'}  |  승인: {parsed.get('approver') or item.get('agency') or '-'}  |  협의: {parsed.get('reviewer') or '-'}"),
        ("사업위치 / 시점·종점", parsed.get("location_summary") or item.get("region") or "-"),
        ("사업규모 / 총사업비", f"규모: {parsed.get('scale') or '원문 세부도서 참조'}  |  사업비: {parsed.get('budget') or '미공개/추후확정'}"),
        ("사업기간 / 검토·완료일", f"사업기간: {parsed.get('period') or '-'}  |  접수일: {item.get('review_date') or '-'}  |  단계완료예정: {item.get('completion_date') or '-'} ({item.get('dday_label') or ''})"),
        ("관련 법령·근거", parsed.get("legal_basis") or "-"),
    ]
    if parsed.get("hearing_places"):
        spec_rows.append(("공람·열람 장소", parsed["hearing_places"]))
    if parsed.get("briefing_places"):
        spec_rows.append(("주민설명회 장소", parsed["briefing_places"]))
    if parsed.get("notice_refs"):
        spec_rows.append(("확인 고시·공고번호", ", ".join(parsed["notice_refs"])))

    spec_html = "".join(
        f"<tr><th>{esc(k)}</th><td>{esc(v)}</td></tr>" for k, v in spec_rows
    )

    # 2) 유형별 핵심 입지 (나들목 / 예정역사 / 정비구역 / 택지 / 산단)
    nodes = dfocus.get("nodes") or []
    if nodes:
        nodes_html = "".join(
            f"""
            <tr>
                <td style="width:15%;"><span class="tag-pill">{esc(n.get('tag'))}</span></td>
                <td style="width:26%; font-weight:800; color:#0f172a;">{esc(n.get('name'))}</td>
                <td style="width:24%; color:#334155;">{esc(n.get('sub'))}</td>
                <td style="color:#475569;">{esc(n.get('detail'))}</td>
            </tr>
            """
            for n in nodes
        )
        nodes_table = f"""
        <table class="data-tbl">
            <thead>
                <tr><th>구분</th><th>{esc(dfocus.get('nodes_label') or '핵심 거점')}</th><th>노선·유형</th><th>세부 위치·현황</th></tr>
            </thead>
            <tbody>{nodes_html}</tbody>
        </table>
        """
    else:
        nodes_table = '<div class="empty-note">현재 원문·DB에 확정 표기된 개별 거점(IC·역사·구역)이 아직 공개 전 단계입니다. 향후 기본설계·공람 고시 시 자동 갱신됩니다.</div>'

    extra_notes_html = ""
    if dfocus.get("extra_notes"):
        extra_notes_html = "<ul class='bullet-list'>" + "".join(
            f"<li>{esc(x)}</li>" for x in dfocus["extra_notes"]
        ) + "</ul>"

    invest_pts_html = "<ul class='bullet-list invest-list'>" + "".join(
        f"<li>{esc(x)}</li>" for x in (dfocus.get("core_invest_points") or [])
    ) + "</ul>"
    risk_pts_html = "<ul class='bullet-list risk-list'>" + "".join(
        f"<li>{esc(x)}</li>" for x in (dfocus.get("risk_points") or [])
    ) + "</ul>"

    # 3) 1~7단계 전체 추진 이력 · 현재 단계 · 향후 계획 · 단계별 투자 포인트
    step_cards_html = []
    for st in steps:
        st_cls = "st-done" if st["status"] == "done" else ("st-cur" if st["status"] == "current" else "st-up")
        badge_txt = "✓ 완료" if st["status"] == "done" else ("★ 현재 진행 단계" if st["status"] == "current" else "향후 예정")
        rec_items = "".join(f"<li>{esc(r)}</li>" for r in (st.get("records") or []))
        chk_items = "".join(f"<li>{esc(c)}</li>" for c in (st.get("checks") or []))
        ms_badge = f'<span class="ms-pill">★ {esc(st["milestone"])}</span>' if st.get("milestone") else ""

        step_cards_html.append(f"""
        <div class="step-card {st_cls}">
            <div class="step-head">
                <div class="step-title-wrap">
                    <span class="step-num">{st['no']}</span>
                    <span class="step-name">{esc(st['name'])}</span>
                    <span class="step-badge {st_cls}-badge">{badge_txt}</span>
                    {ms_badge}
                </div>
                <div class="step-eta">{esc(st.get('eta') or '')}</div>
            </div>
            <div class="step-signal"><strong>공식 시그널:</strong> {esc(st.get('signal'))} &nbsp;|&nbsp; <strong>병행 절차:</strong> {esc(st.get('parallel'))}</div>
            <div class="step-summary">{esc(st.get('summary'))}</div>
            {f'<div class="step-subblock"><div class="sub-lbl">📌 확인된 진행 내역 · 추진 계획</div><ul class="mini-list">{rec_items}</ul></div>' if rec_items else ''}
            <div class="step-invest"><strong>💡 이 단계 투자 포인트:</strong> {esc(st.get('invest_point'))}</div>
            {f'<div class="step-checks"><strong>✓ 핵심 체크리스트:</strong> {" · ".join(esc(c) for c in st["checks"])}</div>' if chk_items else ''}
        </div>
        """)

    # 4) 연관 공고 이력 & 원문 요약
    rel_html = ""
    if related:
        rel_rows = "".join(
            f"<tr><td style='width:85px;'>{esc(r['review_date'])}</td><td style='width:120px;'>{esc(r['source'])}</td><td>{esc(r['title'])}</td><td style='width:55px; text-align:center;'>{r['process_step']}단계</td></tr>"
            for r in related
        )
        rel_html = f"""
        <div class="section-bar"><span>SECTION 4. DB 감지 동일·연관 사업 공고 이력 ({len(related)}건)</span></div>
        <table class="data-tbl">
            <thead><tr><th>검토일</th><th>기관</th><th>공고명</th><th>단계</th></tr></thead>
            <tbody>{rel_rows}</tbody>
        </table>
        """

    orig_excerpt = (item.get("original_content") or "").strip()[:2400]
    pdf_files_line = ", ".join(parsed.get("pdf_doc_names") or [])[:450]
    dec_chk_html = "".join(
        f'<div style="margin-bottom:3px; font-size:8.4px; color:#0f172a;">☐ &nbsp;{esc(ck)}</div>'
        for ck in (decision.get("checklist") or [])
    )
    press_warn_html = (
        '<div style="margin-top:5px; padding:5px 8px; background:#fff7ed; border:1px solid #fb923c; border-radius:5px; font-size:8.1px; color:#9a3412; font-weight:700;">'
        '⚠️ 본 건은 언론·기관 보도자료(인용)입니다. 실제 매수·입찰 의사결정은 반드시 공식 고시·지형도면·권리산정기준일 확인 후 실행하세요.'
        '</div>'
        if decision.get("is_press") else ""
    )

    html_doc = f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<style>
    @page {{ size: A4; margin: 13mm 10mm 14mm 10mm; }}
    * {{ box-sizing: border-box; }}
    body {{
        font-family: 'NanumGothic', 'NanumBarunGothic', 'Malgun Gothic', 'Apple SD Gothic Neo', sans-serif;
        color: #1e293b;
        font-size: 9.5px;
        line-height: 1.5;
        margin: 0;
        padding: 0;
    }}
    .cover {{
        background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%);
        color: #fff;
        border-radius: 10px;
        padding: 15px 18px;
        margin-bottom: 12px;
    }}
    .cover-kicker {{
        font-size: 8px;
        font-weight: 800;
        color: #38bdf8;
        letter-spacing: 0.6px;
        margin-bottom: 4px;
    }}
    .cover-title {{
        font-size: 16px;
        font-weight: 900;
        margin: 0 0 8px 0;
        line-height: 1.3;
    }}
    .cover-meta {{
        display: flex;
        flex-wrap: wrap;
        gap: 6px 14px;
        font-size: 8.6px;
        color: #cbd5e1;
    }}
    .cover-meta strong {{ color: #fff; }}
    .progress-strip {{
        margin-top: 9px;
        background: rgba(255,255,255,0.12);
        border-radius: 6px;
        padding: 6px 10px;
        font-size: 8.6px;
        display: flex;
        justify-content: space-between;
        align-items: center;
    }}
    .section-bar {{
        background: #0f172a;
        color: #fff;
        font-size: 10.5px;
        font-weight: 900;
        padding: 6px 11px;
        border-radius: 6px;
        margin: 12px 0 7px 0;
        display: flex;
        justify-content: space-between;
        align-items: center;
        page-break-after: avoid;
    }}
    table.spec-tbl, table.data-tbl {{
        width: 100%;
        border-collapse: collapse;
        margin-bottom: 8px;
        font-size: 8.8px;
    }}
    table.spec-tbl th {{
        width: 21%;
        background: #f1f5f9;
        color: #0f172a;
        border: 1px solid #cbd5e1;
        padding: 5px 7px;
        text-align: left;
        font-weight: 800;
        vertical-align: top;
    }}
    table.spec-tbl td {{
        border: 1px solid #cbd5e1;
        padding: 5px 8px;
        vertical-align: top;
    }}
    table.data-tbl th {{
        background: #e2e8f0;
        color: #0f172a;
        border: 1px solid #cbd5e1;
        padding: 5px 6px;
        text-align: left;
        font-weight: 800;
    }}
    table.data-tbl td {{
        border: 1px solid #cbd5e1;
        padding: 4.5px 6px;
        vertical-align: top;
    }}
    .tag-pill {{
        display: inline-block;
        background: #dbeafe;
        color: #1d4ed8;
        font-weight: 800;
        font-size: 7.8px;
        padding: 1px 6px;
        border-radius: 999px;
        white-space: nowrap;
    }}
    .two-col {{
        display: flex;
        gap: 8px;
        margin-top: 6px;
    }}
    .box-invest {{
        flex: 1.25;
        background: #fefce8;
        border: 1px solid #fde047;
        border-radius: 7px;
        padding: 8px 10px;
    }}
    .box-risk {{
        flex: 0.95;
        background: #fef2f2;
        border: 1px solid #fca5a5;
        border-radius: 7px;
        padding: 8px 10px;
    }}
    .box-title {{
        font-size: 9.2px;
        font-weight: 900;
        margin-bottom: 4px;
    }}
    ul.bullet-list {{
        margin: 4px 0 0 0;
        padding-left: 15px;
        font-size: 8.5px;
    }}
    ul.bullet-list li {{ margin-bottom: 3px; }}
    .step-card {{
        border: 1px solid #cbd5e1;
        border-left: 4px solid #94a3b8;
        border-radius: 7px;
        padding: 8px 10px;
        margin-bottom: 7px;
        page-break-inside: avoid;
        background: #ffffff;
    }}
    .step-card.st-done {{
        border-left-color: #10b981;
        background: #f0fdf4;
    }}
    .step-card.st-cur {{
        border: 1.5px solid #0284c7;
        border-left: 5px solid #0284c7;
        background: #f0f9ff;
    }}
    .step-head {{
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 8px;
        margin-bottom: 4px;
    }}
    .step-title-wrap {{
        display: flex;
        align-items: center;
        gap: 6px;
        flex-wrap: wrap;
    }}
    .step-num {{
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 18px;
        height: 18px;
        border-radius: 50%;
        background: #334155;
        color: #fff;
        font-weight: 900;
        font-size: 8.5px;
    }}
    .st-done .step-num {{ background: #10b981; }}
    .st-cur .step-num {{ background: #0284c7; }}
    .step-name {{ font-size: 10px; font-weight: 900; color: #0f172a; }}
    .step-badge {{
        font-size: 7.8px;
        font-weight: 800;
        padding: 1px 6px;
        border-radius: 999px;
    }}
    .st-done-badge {{ background: #dcfce7; color: #166534; }}
    .st-cur-badge {{ background: #0284c7; color: #fff; }}
    .st-up-badge {{ background: #e2e8f0; color: #475569; }}
    .ms-pill {{
        background: #fef3c7;
        color: #92400e;
        border: 1px solid #f59e0b;
        font-size: 7.5px;
        font-weight: 800;
        padding: 1px 5px;
        border-radius: 4px;
    }}
    .step-eta {{ font-size: 8px; color: #64748b; font-weight: 700; }}
    .step-signal {{ font-size: 8.2px; color: #0369a1; margin-bottom: 3px; }}
    .step-summary {{ font-size: 8.8px; color: #1e293b; margin-bottom: 4px; }}
    .step-subblock {{
        background: rgba(255,255,255,0.75);
        border: 1px dashed #cbd5e1;
        border-radius: 5px;
        padding: 4px 7px;
        margin-bottom: 4px;
    }}
    .sub-lbl {{ font-size: 8px; font-weight: 800; color: #334155; margin-bottom: 2px; }}
    ul.mini-list {{ margin: 0; padding-left: 14px; font-size: 8.2px; color: #334155; }}
    ul.mini-list li {{ margin-bottom: 1.5px; }}
    .step-invest {{
        background: #fffbeb;
        border-left: 3px solid #f59e0b;
        padding: 4px 7px;
        font-size: 8.4px;
        color: #78350f;
        border-radius: 3px;
    }}
    .step-checks {{ font-size: 8px; color: #475569; margin-top: 3px; }}
    .empty-note {{
        background: #f8fafc;
        border: 1px dashed #cbd5e1;
        padding: 8px 10px;
        border-radius: 6px;
        font-size: 8.6px;
        color: #64748b;
        margin-bottom: 6px;
    }}
    .orig-box {{
        background: #f8fafc;
        border: 1px solid #cbd5e1;
        border-radius: 6px;
        padding: 8px 10px;
        font-size: 8px;
        color: #334155;
        white-space: pre-wrap;
        word-break: break-all;
        line-height: 1.45;
    }}
    .access-guide {{
        background: #eff6ff;
        border: 1px solid #93c5fd;
        border-radius: 6px;
        padding: 7px 10px;
        font-size: 8.3px;
        color: #1e40af;
        margin-bottom: 7px;
    }}
</style>
</head>
<body>
    <div class="cover">
        <div class="cover-kicker">AI AUCTION EXPERTS · SINGLE-PROJECT DEEP INVESTMENT DOSSIER</div>
        <h1 class="cover-title">{esc(clean_title)}</h1>
        <div class="cover-meta">
            <div><strong>유형:</strong> {esc(dfocus.get('badge'))}</div>
            <div><strong>출처:</strong> {esc(item.get('source'))}</div>
            <div><strong>사업코드:</strong> {esc(parsed.get('biz_code') or item.get('notice_no') or '-')}</div>
            <div><strong>검토일:</strong> {esc(item.get('review_date') or '-')}</div>
            <div><strong>완료예정:</strong> {esc(item.get('completion_date') or '-')} ({esc(item.get('dday_label') or '')})</div>
            <div><strong>발행일시:</strong> {esc(now_str)} KST</div>
        </div>
        <div class="progress-strip">
            <span><strong>현재 진행 위치:</strong> {esc(proc.get('track_name'))} — <strong>{cur_step}/{tot_steps}단계 [{esc(cur_name)}]</strong></span>
            <span><strong>공정 진행도 {pct}%</strong> &nbsp;|&nbsp; 다음 단계: {esc(proc.get('next_step_name') or '-')}</span>
        </div>
    </div>

    <div class="section-bar" style="background:#1e3a8a; margin-top:4px;">
        <span>EXECUTIVE DECISION BRIEF · 종합 투자 의사결정 판정 및 실행 전략</span>
        <span style="font-size:8.4px; color:#fde68a;">등급 {esc(decision['grade'])}</span>
    </div>
    <div style="background:{decision['grade_bg']}; border:1.5px solid {decision['grade_color']}; border-left:5px solid {decision['grade_color']}; border-radius:8px; padding:9px 12px; margin-bottom:8px; page-break-inside:avoid;">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">
            <span style="font-size:10.3px; font-weight:900; color:{decision['grade_color']};">[{esc(decision['grade'])}] {esc(decision['grade_label'])}</span>
            <span style="font-size:8.2px; font-weight:800; color:#334155;">중요도 ★{item.get('importance_stars') or 3} ({item.get('importance_score') or 0}점) · 공정 {pct}%</span>
        </div>
        <div style="font-size:8.6px; color:#0f172a; margin-bottom:3px;"><strong>• 진입 타이밍 판정:</strong> {esc(decision['timing'])}</div>
        <div style="font-size:8.5px; color:#334155;"><strong>• 핵심 타깃 권역:</strong> {esc(decision['target_summary'])}</div>
        {press_warn_html}
    </div>

    <table class="spec-tbl" style="margin-bottom:8px; page-break-inside:avoid;">
        <tbody>
            <tr>
                <th style="background:#ecfdf5; color:#065f46; width:22%;">시나리오 A · 경공매/NPL</th>
                <td style="background:#f0fdf4; color:#064e3b;">{esc(decision['sc_auction'])}</td>
            </tr>
            <tr>
                <th style="background:#eff6ff; color:#1e40af;">시나리오 B · 보상/인접지</th>
                <td style="background:#f8fafc; color:#1e293b;">{esc(decision['sc_comp'])}</td>
            </tr>
            <tr>
                <th style="background:#fef2f2; color:#991b1b;">시나리오 C · 절대 회피조건</th>
                <td style="background:#fffafa; color:#7f1d1d; font-weight:700;">{esc(decision['sc_avoid'])}</td>
            </tr>
        </tbody>
    </table>

    <div style="background:#f8fafc; border:1px solid #cbd5e1; border-radius:7px; padding:8px 11px; margin-bottom:10px; page-break-inside:avoid;">
        <div style="font-size:9px; font-weight:900; color:#0f172a; border-bottom:1px solid #cbd5e1; padding-bottom:3px; margin-bottom:5px;">
            ✅ 입찰·매수 의사결정 전 필수 검증 5대 체크리스트
        </div>
        {dec_chk_html}
    </div>

    <div class="section-bar"><span>SECTION 1. 사업 핵심 제원 및 공식 원문 요약</span></div>
    <table class="spec-tbl"><tbody>{spec_html}</tbody></table>

    <div class="section-bar"><span>SECTION 2. {esc(dfocus.get('title'))}</span></div>
    {nodes_table}
    {extra_notes_html}
    <div class="two-col">
        <div class="box-invest">
            <div class="box-title" style="color:#92400e;">💡 핵심 투자 포인트 ({esc(dfocus.get('badge'))})</div>
            {invest_pts_html}
        </div>
        <div class="box-risk">
            <div class="box-title" style="color:#991b1b;">⚠️ 주요 리스크 및 유의사항</div>
            {risk_pts_html}
        </div>
    </div>

    <div class="section-bar"><span>SECTION 3. 1~7단계 전체 추진 이력(완료) · 현재 단계 · 향후 진행계획 &amp; 투자 포인트</span></div>
    {"".join(step_cards_html)}

    {rel_html}

    <div class="section-bar"><span>SECTION 5. 공식 원문 발췌 및 확인 가이드</span></div>
    <div class="access-guide">
        <strong>공식 출처 확인 안내:</strong> {esc(sacc.get('redirect_reason') or '공식 포털 원문 링크에서 상세 도서를 확인할 수 있습니다.')}<br>
        <strong>검색/조회 코드:</strong> {esc(sacc.get('copy_code') or '-')} &nbsp;|&nbsp; <strong>포털 주소:</strong> {esc(sacc.get('primary_url') or '-')}
        {f'<br><strong>원문 확인 주요 보고서 파일:</strong> {esc(pdf_files_line)}' if pdf_files_line else ''}
    </div>
    <div class="orig-box">{esc(orig_excerpt)}</div>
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
            header_template=f'<div style="font-size:8px;color:#64748b;width:100%;text-align:right;padding-right:10mm;">AI Auction Experts · 개별 사업 심층 투자 분석 리포트</div>',
            footer_template='<div style="font-size:8px;color:#64748b;width:100%;display:flex;justify-content:space-between;padding:0 10mm;"><span>출처: EIASS · 나라장터(G2B) · KDI PIMAC · 지자체 고시</span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>',
            margin={"top": "13mm", "bottom": "14mm", "left": "10mm", "right": "10mm"},
        )
        browser.close()
    gc.collect()

    safe_title = re.sub(r'[^\w가-힣\-]', '_', clean_title)[:28].strip("_") or f"issue_{issue_id}"
    today_compact = datetime.now().strftime("%Y%m%d")
    filename = f"심층리포트_{safe_title}_{today_compact}.pdf"
    meta = {
        "issue_id": issue_id,
        "title": clean_title,
        "focus_type": dfocus.get("focus_type"),
        "current_step": cur_step,
        "pdf_bytes_size": len(pdf_bytes),
    }
    return pdf_bytes, filename, meta
