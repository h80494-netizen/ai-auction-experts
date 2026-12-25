# -*- coding: utf-8 -*-
"""
제5차 국가철도망 구축계획 + 주요 예정·연장·복복선 철도 노선,
제3차 고속도로 건설계획 + 제6차 국도·국지도 건설계획 + 수도권 광역도로 신설·확장 계획을
이슈보기(detected_issues)에 멱등(UPSERT) 통합 동기화하는 엔진.

- 도로번호(고속도로·광역도로·국도·국대도·국지도)와 공식 노선명을 제목·키워드·원문에 표준화 수록
- 예정역사(철도) / 예상 나들목(IC)·분기점(JCT)(도로) 전체 목록을 원문에 구조화하여
  이슈 상세 모달(1~7단계 클릭 아코디언)과 개별 심층 리포트 PDF와 100% 자동 연동
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

RAIL_PLAN_SOURCE = "국토부 · 제5차 철도망·예정철도"
ROAD_PLAN_SOURCE = "국토부 · 도로망(고속·광역·국도·국지도)"
PRESS_MASTER_SOURCE = "국토부 · 국가상위계획(확정·고시)"

# 국토 전체 국가상위계획 국토교통부 공식 마스터 (1단계 상위계획 고시 · 검색 누락 원천 차단)
NATIONAL_MASTER_PRESS_PLANS: List[Dict[str, Any]] = [
    {
        "key": "RAIL_UG_1ST_MASTER",
        "title": "[국토교통부 국가상위계획] 제1차 철도지하화 통합개발 종합계획 최종 확정·고시 (전국 12개 구간)",
        "region": "전국(서울·경기·인천·부산·대전·광주)",
        "category": "철도·광역교통",
        "map_domain": "RAIL",
        "proc_track": "SOC",
        "proc_step": 1,
        "review_date": "2026-12-22",
        "comp_date": "2035-12-31",
        "lat": 37.5547,
        "lng": 126.9707,
        "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156794889",
        "keywords": "제1차 철도지하화 통합개발 종합계획,철도지하화,지하화,상부개발,선도사업,경부선,경원선,경인선,안산선,부산역,대전조차장,광주역,서정리역,안양,파주,운정역,국토교통부,보도자료,상위계획",
        "desc": "국토교통부 제1차 철도지하화 통합개발 종합계획 공식 발표 · 선도사업 3곳(부산·대전·안산) + 신규선정 9곳(서울 경부·경원, 경인선, 구포~가야, 광주, 대전, 평택, 안양, 파주) 총 12개 구간 확정",
        "content": (
            "■ 상위계획명: 제1차 철도지하화 통합개발 종합계획 (국토교통부 공식 보도자료)\n"
            "■ 발표일자: 2026-12-22 (대한민국 정책브리핑 newsId=156794889)\n"
            "■ 승인기관: 국토교통부 (철도지하화통합개발기획단)\n"
            "■ 사업규모: 전국 12개 구간 (선도사업 3곳 + 신규선정 9곳 · 총 연장 약 122km)\n"
            "■ 사업기간: 2026.12.22 ~ 2035.12.31 (단계별 예타·기본계획·상부부지 통합개발)\n\n"
            "[1. 선도사업 구간 (3곳 · 기본계획 우선 착수 → 2027년 공공기관 예타)]\n"
            "  1. 부산권(데크화) — 부산역 ~ 부산진역 (연장 2.8km, 선로 상부 인공지반 조성)\n"
            "  2. 대전권(데크화) — 대전조차장 일원 (연장 2.4km, 상부 복합개발·철도 재배치)\n"
            "  3. 경기권(지하화) — 안산선 초지역 ~ 중앙역 (연장 5.1km, 상부 역세권 통합개발)\n\n"
            "[2. 신규 선정 사업 구간 (9곳 · 사전타당성·기본계획 추진)]\n"
            "  4. 서울 경부선 — 서울역 ~ 금천구청역 (34.7km, 지하화)\n"
            "  5. 서울 경원선 — 서빙고역 ~ 도봉산역 (32.9km, 지하화)\n"
            "  6. 경인선(인천·부천) — 온수역 ~ 인천역 (22.8km, 지하화)\n"
            "  7. 부산 경부선 — 구포역 ~ 가야차량기지 (8.9km, 지하화)\n"
            "  8. 광주선 — 광주역 일대 (2.1km, 지하화)\n"
            "  9. 대전 경부선 — 대전역 일대 (0.4km, 데크화)\n"
            "  10. 평택 경부선 — 서정리역 일대 (0.3km, 데크화)\n"
            "  11. 안양 경부선(조건부) — 석수역 ~ 명학역 (7.5km, 지하화 · 2년 내 계획조정 조건)\n"
            "  12. 파주 경의선(조건부) — 운정역 일대 (2.5km, 지하화 · 2년 내 계획조정 조건)\n"
        ),
    },
    {
        "key": "RAIL_UG_1ST_BUSAN_LEAD",
        "title": "[제1차 철도지하화 · 선도사업] 부산역 ~ 부산진역 구간 철도지하화(데크화) 통합개발 (2.8km)",
        "region": "부산광역시",
        "category": "철도·광역교통",
        "map_domain": "RAIL",
        "proc_track": "SOC",
        "proc_step": 3,
        "review_date": "2026-12-22",
        "comp_date": "2033-12-31",
        "lat": 35.1152,
        "lng": 129.0422,
        "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156794889",
        "keywords": "제1차 철도지하화 통합개발 종합계획,철도지하화,선도사업,부산역,부산진역,북항재개발,데크화,부산광역시,보도자료",
        "desc": "제1차 철도지하화 선도사업 · 부산역~부산진역 2.8km 선로 상부 인공지반(데크) 조성 및 북항재개발 연계 복합개발 (2027년 공공기관 예타 진입)",
        "content": "■ 사업명: 부산역~부산진역 철도지하화(데크화) 통합개발 선도사업\n■ 상위계획: 제1차 철도지하화 통합개발 종합계획 (선도사업)\n■ 사업위치: 부산광역시 동구 초량동 부산역 ~ 부산진역 일원\n■ 사업규모: 연장 2.8km (선로 상부 인공지반 조성)\n■ 추진단계: 기본계획 우선 착수 → 2027년 공공기관 예비타당성조사\n\n[예정역사 · 환승거점 목록]\n  1. 부산역 — 부산 동구 초량동 (KTX·도시철도1호선·북항 연계)\n  2. 부산진역 — 부산 동구 수정동 (도시철도1호선·상부 복합개발)\n",
    },
    {
        "key": "RAIL_UG_1ST_DAEJEON_LEAD",
        "title": "[제1차 철도지하화 · 선도사업] 대전조차장 일원 철도지하화(데크화) 통합개발 (2.4km)",
        "region": "대전광역시",
        "category": "철도·광역교통",
        "map_domain": "RAIL",
        "proc_track": "SOC",
        "proc_step": 3,
        "review_date": "2026-12-22",
        "comp_date": "2033-12-31",
        "lat": 36.3642,
        "lng": 127.4198,
        "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156794889",
        "keywords": "제1차 철도지하화 통합개발 종합계획,철도지하화,선도사업,대전조차장,대전광역시,데크화,보도자료",
        "desc": "제1차 철도지하화 선도사업 · 대전조차장 2.4km 이전·데크화 및 상부 신성장 복합거점 개발 (2027년 공공기관 예타 진입)",
        "content": "■ 사업명: 대전조차장 철도지하화(데크화) 통합개발 선도사업\n■ 상위계획: 제1차 철도지하화 통합개발 종합계획 (선도사업)\n■ 사업위치: 대전광역시 대덕구 읍내동 대전조차장 일원\n■ 사업규모: 연장 2.4km (인공지반 데크화·철도 재배치)\n■ 추진단계: 기본계획 우선 착수 → 2027년 공공기관 예타\n\n[예정역사 · 환승거점 목록]\n  1. 대전조차장역 일원 — 대전 대덕구 읍내동 (상부 철도부지 복합개발)\n",
    },
    {
        "key": "RAIL_UG_1ST_ANSAN_LEAD",
        "title": "[제1차 철도지하화 · 선도사업] 안산선 초지역 ~ 중앙역 구간 철도지하화 통합개발 (5.1km)",
        "region": "경기도 안산시",
        "category": "철도·광역교통",
        "map_domain": "RAIL",
        "proc_track": "SOC",
        "proc_step": 3,
        "review_date": "2026-12-22",
        "comp_date": "2034-12-31",
        "lat": 37.3168,
        "lng": 126.8285,
        "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156794889",
        "keywords": "제1차 철도지하화 통합개발 종합계획,철도지하화,선도사업,안산선,초지역,고잔역,중앙역,안산시,경기도,보도자료",
        "desc": "제1차 철도지하화 선도사업 · 경기도 안산선 초지역~고잔역~중앙역 5.1km 전면 지하화 및 상부 도심 통합개발 (2027년 공공기관 예타)",
        "content": "■ 사업명: 안산선(초지역~중앙역) 철도지하화 통합개발 선도사업\n■ 상위계획: 제1차 철도지하화 통합개발 종합계획 (선도사업)\n■ 사업위치: 경기도 안산시 단원구 초지역 ~ 고잔역 ~ 중앙역 일원\n■ 사업규모: 연장 5.1km (지하화 + 상부 역세권 복합개발)\n■ 추진단계: 기본계획 우선 착수 → 2027년 공공기관 예타\n\n[예정역사 · 환승거점 목록]\n  1. 초지역 — 경기 안산시 단원구 (4호선·수인분당·서해선·KTX 환승)\n  2. 고잔역 — 경기 안산시 단원구 (4호선·상부 공원/상업개발)\n  3. 중앙역 — 경기 안산시 단원구 (4호선·신안산선 환승 예정)\n",
    },
    {
        "key": "RAIL_UG_1ST_SEOUL_GB",
        "title": "[제1차 철도지하화 · 신규선정] 서울 경부선 서울역 ~ 금천구청역 구간 철도지하화 통합개발 (34.7km)",
        "region": "서울특별시",
        "category": "철도·광역교통",
        "map_domain": "RAIL",
        "proc_track": "SOC",
        "proc_step": 1,
        "review_date": "2026-12-22",
        "comp_date": "2036-12-31",
        "lat": 37.5155,
        "lng": 126.9076,
        "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156794889",
        "keywords": "제1차 철도지하화 통합개발 종합계획,철도지하화,경부선,서울역,용산역,노량진역,영등포역,신도림역,구로역,가산디지털단지역,금천구청역,서울특별시,보도자료",
        "desc": "제1차 철도지하화 종합계획 반영 · 서울 경부선 서울역~용산~영등포~구로~금천구청역 34.7km 지하화 및 상부 부지 통합개발",
        "content": "■ 사업명: 서울 경부선(서울역~금천구청역) 철도지하화 통합개발\n■ 상위계획: 제1차 철도지하화 통합개발 종합계획 (신규선정)\n■ 사업위치: 서울특별시 용산구·동작구·영등포구·구로구·금천구 경부선 지상구간\n■ 사업규모: 연장 34.7km (지하화 및 역세권 상부 복합개발)\n\n[예정역사 · 환승거점 목록]\n  1. 서울역 — 서울 중구/용산구 (1·4·공항·GTX-A)\n  2. 용산역 — 서울 용산구 (1·경의중앙·신분당·GTX-B)\n  3. 노량진역 — 서울 동작구 (1·9호선)\n  4. 영등포역 — 서울 영등포구 (1호선·신안산선)\n  5. 신도림역 — 서울 구로구 (1·2호선·GTX-B)\n  6. 구로역 — 서울 구로구 (1호선·경인선 분기)\n  7. 가산디지털단지역 — 서울 금천구 (1·7호선)\n  8. 금천구청역 — 서울 금천구 (1호선·신안산선 연계)\n",
    },
    {
        "key": "RAIL_UG_1ST_SEOUL_GW",
        "title": "[제1차 철도지하화 · 신규선정] 서울 경원선 서빙고역 ~ 도봉산역 구간 철도지하화 통합개발 (32.9km)",
        "region": "서울특별시",
        "category": "철도·광역교통",
        "map_domain": "RAIL",
        "proc_track": "SOC",
        "proc_step": 1,
        "review_date": "2026-12-22",
        "comp_date": "2036-12-31",
        "lat": 37.6050,
        "lng": 127.0480,
        "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156794889",
        "keywords": "제1차 철도지하화 통합개발 종합계획,철도지하화,경원선,서빙고역,청량리역,광운대역,창동역,도봉산역,서울특별시,보도자료",
        "desc": "제1차 철도지하화 종합계획 반영 · 서울 경원선 서빙고~왕십리~청량리~광운대~창동~도봉산역 32.9km 지하화 및 동북권 단절 해소",
        "content": "■ 사업명: 서울 경원선(서빙고역~도봉산역) 철도지하화 통합개발\n■ 상위계획: 제1차 철도지하화 통합개발 종합계획 (신규선정)\n■ 사업위치: 서울특별시 용산구·성동구·동대문구·노원구·도봉구 경원선 구간\n■ 사업규모: 연장 32.9km (지하화 및 상부 도심 연계개발)\n\n[예정역사 · 환승거점 목록]\n  1. 서빙고역 — 서울 용산구 (경의중앙선·용산공원 연계)\n  2. 청량리역 — 서울 동대문구 (1·경의중앙·수인분당·GTX-B/C)\n  3. 광운대역 — 서울 노원구 (1·6호선·GTX-C·역세권 개발)\n  4. 창동역 — 서울 도봉구 (1·4호선·GTX-C·서울아레나 연계)\n  5. 도봉산역 — 서울 도봉구 (1·7호선 환승)\n",
    },
    {
        "key": "RAIL_UG_1ST_GYEONGIN",
        "title": "[제1차 철도지하화 · 신규선정] 경인선 온수역 ~ 인천역 구간 철도지하화 통합개발 (22.8km · 인천·부천)",
        "region": "인천광역시·경기도 부천시",
        "category": "철도·광역교통",
        "map_domain": "RAIL",
        "proc_track": "SOC",
        "proc_step": 1,
        "review_date": "2026-12-22",
        "comp_date": "2036-12-31",
        "lat": 37.4895,
        "lng": 126.7245,
        "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156794889",
        "keywords": "제1차 철도지하화 통합개발 종합계획,철도지하화,경인선,온수역,부천역,송내역,부평역,주안역,동인천역,인천역,인천광역시,부천시,보도자료",
        "desc": "제1차 철도지하화 종합계획 반영 · 경인선 온수역~부천~부평~주안~동인천~인천역 22.8km 전면 지하화 및 원도심 남북 단절 해소",
        "content": "■ 사업명: 경인선(온수역~인천역) 철도지하화 통합개발\n■ 상위계획: 제1차 철도지하화 통합개발 종합계획 (신규선정)\n■ 사업위치: 경기도 부천시 온수역 ~ 인천광역시 부평·미추홀·동구·중구 인천역\n■ 사업규모: 연장 22.8km (지하화 + 상부 공원·복합개발)\n\n[예정역사 · 환승거점 목록]\n  1. 온수역 — 서울 구로/경기 부천 (1·7호선)\n  2. 부천역 — 경기 부천시 (1호선 중심상권)\n  3. 부평역 — 인천 부평구 (1·인천1·GTX-B 환승)\n  4. 주안역 — 인천 미추홀구 (1·인천2호선)\n  5. 동인천역 — 인천 중구/동구 (제물포 르네상스 연계)\n  6. 인천역 — 인천 중구 (1·수인분당선)\n",
    },
    {
        "key": "RAIL_UG_1ST_BUSAN_GUPO",
        "title": "[제1차 철도지하화 · 신규선정] 부산 경부선 구포역 ~ 가야차량기지 구간 철도지하화 통합개발 (8.9km)",
        "region": "부산광역시",
        "category": "철도·광역교통",
        "map_domain": "RAIL",
        "proc_track": "SOC",
        "proc_step": 1,
        "review_date": "2026-12-22",
        "comp_date": "2036-12-31",
        "lat": 35.1755,
        "lng": 128.9975,
        "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156794889",
        "keywords": "제1차 철도지하화 통합개발 종합계획,철도지하화,부산 경부선,구포역,사상역,가야차량기지,부산광역시,보도자료",
        "desc": "제1차 철도지하화 종합계획 반영 · 부산 경부선 구포역~사상역~가야차량기지 8.9km 지하화 및 서부산 도심 재생",
        "content": "■ 사업명: 부산 경부선(구포역~가야차량기지) 철도지하화 통합개발\n■ 상위계획: 제1차 철도지하화 통합개발 종합계획 (신규선정)\n■ 사업위치: 부산광역시 북구 구포역 ~ 사상구 사상역 ~ 부산진구 가야차량기지\n■ 사업규모: 연장 8.9km (지하화)\n\n[예정역사 · 환승거점 목록]\n  1. 구포역 — 부산 북구 구포동 (경부선·도시철도3호선)\n  2. 사상역 — 부산 사상구 (경부선·2호선·김해경전철·부전마산선)\n  3. 가야차량기지 — 부산 부산진구 (상부 복합개발)\n",
    },
    {
        "key": "RAIL_UG_1ST_GWANGJU",
        "title": "[제1차 철도지하화 · 신규선정] 광주선 광주역 일대 철도지하화 통합개발 (2.1km)",
        "region": "광주광역시",
        "category": "철도·광역교통",
        "map_domain": "RAIL",
        "proc_track": "SOC",
        "proc_step": 1,
        "review_date": "2026-12-22",
        "comp_date": "2035-12-31",
        "lat": 35.1653,
        "lng": 126.9092,
        "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156794889",
        "keywords": "제1차 철도지하화 통합개발 종합계획,철도지하화,광주선,광주역,광주광역시,보도자료",
        "desc": "제1차 철도지하화 종합계획 반영 · 광주선 광주역 일대 2.1km 지하화 및 광주역 도시재생 혁신지구 연계 개발",
        "content": "■ 사업명: 광주선(광주역 일대) 철도지하화 통합개발\n■ 상위계획: 제1차 철도지하화 통합개발 종합계획 (신규선정)\n■ 사업위치: 광주광역시 북구 중흥동 광주역 일원\n■ 사업규모: 연장 2.1km (지하화)\n\n[예정역사 · 환승거점 목록]\n  1. 광주역 — 광주 북구 중흥동 (달빛철도·도시재생 혁신지구 연계)\n",
    },
    {
        "key": "RAIL_UG_1ST_DAEJEON_ST",
        "title": "[제1차 철도지하화 · 신규선정] 대전 경부선 대전역 일대 철도지하화(데크화) 통합개발 (0.4km)",
        "region": "대전광역시",
        "category": "철도·광역교통",
        "map_domain": "RAIL",
        "proc_track": "SOC",
        "proc_step": 1,
        "review_date": "2026-12-22",
        "comp_date": "2035-12-31",
        "lat": 36.3325,
        "lng": 127.4342,
        "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156794889",
        "keywords": "제1차 철도지하화 통합개발 종합계획,철도지하화,대전역,경부선,데크화,대전광역시,보도자료",
        "desc": "제1차 철도지하화 종합계획 반영 · 대전역 일대 0.4km 데크화 및 대전역세권 복합환승센터 연계 개발",
        "content": "■ 사업명: 대전 경부선(대전역 일대) 철도지하화(데크화) 통합개발\n■ 상위계획: 제1차 철도지하화 통합개발 종합계획 (신규선정)\n■ 사업위치: 대전광역시 동구 정동 대전역 일원\n■ 사업규모: 연장 0.4km (데크화)\n\n[예정역사 · 환승거점 목록]\n  1. 대전역 — 대전 동구 (KTX·SRT·도시철도1호선·충청권광역철도·트램2호선)\n",
    },
    {
        "key": "RAIL_UG_1ST_PYEONGTAEK",
        "title": "[제1차 철도지하화 · 신규선정] 평택 경부선 서정리역 일대 철도지하화(데크화) 통합개발 (0.3km)",
        "region": "경기도 평택시",
        "category": "철도·광역교통",
        "map_domain": "RAIL",
        "proc_track": "SOC",
        "proc_step": 1,
        "review_date": "2026-12-22",
        "comp_date": "2035-12-31",
        "lat": 37.0565,
        "lng": 127.0532,
        "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156794889",
        "keywords": "제1차 철도지하화 통합개발 종합계획,철도지하화,평택시,서정리역,고덕국제신도시,데크화,경기도,보도자료",
        "desc": "제1차 철도지하화 종합계획 반영 · 평택시 경부선 서정리역 일대 0.3km 데크화 및 고덕신도시·구도심 동서 연결",
        "content": "■ 사업명: 평택 경부선(서정리역 일대) 철도지하화(데크화) 통합개발\n■ 상위계획: 제1차 철도지하화 통합개발 종합계획 (신규선정)\n■ 사업위치: 경기도 평택시 서정동 서정리역 일원\n■ 사업규모: 연장 0.3km (데크화 · 고덕국제신도시 연계)\n\n[예정역사 · 환승거점 목록]\n  1. 서정리역 — 경기 평택시 서정동 (1호선·수원발 KTX 직결·고덕신도시 관문)\n",
    },
    {
        "key": "RAIL_UG_1ST_ANYANG",
        "title": "[제1차 철도지하화 · 조건부 선정] 안양 경부선 석수역 ~ 명학역 구간 철도지하화 통합개발 (7.5km)",
        "region": "경기도 안양시",
        "category": "철도·광역교통",
        "map_domain": "RAIL",
        "proc_track": "SOC",
        "proc_step": 1,
        "review_date": "2026-12-22",
        "comp_date": "2036-12-31",
        "lat": 37.4015,
        "lng": 126.9225,
        "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156794889",
        "keywords": "제1차 철도지하화 통합개발 종합계획,철도지하화,안양시,경부선,석수역,관악역,안양역,명학역,조건부,경기도,보도자료",
        "desc": "제1차 철도지하화 종합계획 조건부 반영 · 안양 경부선 석수~관악~안양~명학역 7.5km 지하화 (고시 후 2년 내 사업계획 조정 조건)",
        "content": "■ 사업명: 안양 경부선(석수역~명학역) 철도지하화 통합개발 (조건부 선정)\n■ 상위계획: 제1차 철도지하화 통합개발 종합계획 (고시 후 2년 내 사업계획 조정 조건)\n■ 사업위치: 경기도 안양시 만안구 석수역 ~ 관악역 ~ 안양역 ~ 명학역\n■ 사업규모: 연장 7.5km (지하화)\n\n[예정역사 · 환승거점 목록]\n  1. 석수역 — 경기 안양시 만안구 (1호선·신안산선)\n  2. 관악역 — 경기 안양시 만안구 (1호선)\n  3. 안양역 — 경기 안양시 만안구 (1호선·월곶판교선 환승)\n  4. 명학역 — 경기 안양시 만안구 (1호선)\n",
    },
    {
        "key": "RAIL_UG_1ST_PAJU",
        "title": "[제1차 철도지하화 · 조건부 선정] 파주 경의선 운정역 일대 철도지하화 통합개발 (2.5km)",
        "region": "경기도 파주시",
        "category": "철도·광역교통",
        "map_domain": "RAIL",
        "proc_track": "SOC",
        "proc_step": 1,
        "review_date": "2026-12-22",
        "comp_date": "2036-12-31",
        "lat": 37.7258,
        "lng": 126.7672,
        "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156794889",
        "keywords": "제1차 철도지하화 통합개발 종합계획,철도지하화,파주시,경의선,운정역,운정신도시,조건부,경기도,보도자료",
        "desc": "제1차 철도지하화 종합계획 조건부 반영 · 파주 경의선 운정역 일대 2.5km 지하화 (고시 후 2년 내 사업계획 조정 조건)",
        "content": "■ 사업명: 파주 경의선(운정역 일대) 철도지하화 통합개발 (조건부 선정)\n■ 상위계획: 제1차 철도지하화 통합개발 종합계획 (고시 후 2년 내 사업계획 조정 조건)\n■ 사업위치: 경기도 파주시 와동동 운정역 일원\n■ 사업규모: 연장 2.5km (지하화 · 운정신도시 동서 연계)\n\n[예정역사 · 환승거점 목록]\n  1. 운정역 — 경기 파주시 와동동 (경의중앙선·운정신도시 중심)\n",
    },
    {
        "key": "RAIL_5TH_MASTER_PLAN",
        "title": "[국토교통부 국가상위계획] 제5차 국가철도망 구축계획 (2026~2035) 최종 확정 (신규·연장 38개 노선)",
        "region": "전국",
        "category": "철도·광역교통",
        "map_domain": "RAIL",
        "proc_track": "SOC",
        "proc_step": 1,
        "review_date": "2026-12-04",
        "comp_date": "2035-12-31",
        "lat": 37.5665,
        "lng": 126.9780,
        "url": "https://www.molit.go.kr",
        "keywords": "제5차 국가철도망 구축계획,5차 철도망계획,5차철도망,국가철도망,수도권 광역철도,GTX,경기남부광역철도,8호선 의정부연장,6호선 남양주연장,고양은평선,국토교통부,보도자료,상위계획",
        "desc": "국토교통부 제5차 국가철도망 구축계획(2026~2035) 전국 종합 발표 · 수도권 11개·지방권 27개 신규·연장 노선 및 GTX·복복선화 반영",
        "content": "■ 상위계획명: 제5차 국가철도망 구축계획 (2026~2035)\n■ 승인기관: 국토교통부 (철도정책과)\n■ 사업규모: 전국 38개 신규·연장 노선 + 기존 GTX·광역철도 30개 노선 (이슈보기 내 개별 68개 노선 상세 연동)\n■ 주요 반영 노선: 8호선(의정부연장), 6호선(남양주연장), 고양은평선(일산연장), 경기남부광역철도, 광명시흥선, 경원선(연천~백마고지) 전철화, 고속철도 세종연결선, 대구-경북 순환철도, CTX-진해선, 광주-화순 광역철도 등\n",
    },
    {
        "key": "ROAD_2026_MASTER_PLAN",
        "title": "[국토교통부 국가상위계획] 제2차 국가도로망 수정 · 제3차 고속도로(35건) · 제6차 국도·국지도 건설계획 종합 확정",
        "region": "전국",
        "category": "도로·IC",
        "map_domain": "ROAD",
        "proc_track": "SOC",
        "proc_step": 1,
        "review_date": "2026-12-17",
        "comp_date": "2035-12-31",
        "lat": 36.5041,
        "lng": 127.2495,
        "url": "https://www.molit.go.kr",
        "keywords": "제2차 국가도로망종합계획,제3차 고속도로 건설계획,제6차 국도 국지도 건설계획,도로망 확충계획,국도,국지도,국대도,고속도로,광역도로,국토교통부,보도자료,상위계획",
        "desc": "국토교통부 2026.12.17 조간 도로망 확충계획 종합 발표 · 제3차 고속도로 신설 23건+확장 12건(69.1조) 및 제6차 국도·국지도 신설·확장 확정",
        "content": "■ 상위계획명: 제2차 국가도로망종합계획('21~'30) 수정 · 제3차 고속도로 건설계획('26~'30) · 제6차 국도·국지도 건설계획('26~'30)\n■ 발표일자: 2026-12-17 조간 (국토교통부 도로정책과)\n■ 사업규모: 고속도로 신규 35건(신설 23건 + 확장 12건, 총 69.1조 원) + 제6차 국도·국지도(국대도 7건 + 국도/국지도 신설·확장 다수)\n■ 이슈보기 연동: 개별 69개 도로 노선(도로번호·예상IC·목표시기 포함) 검색 및 지도보기 레이어 100% 연동\n",
    },
    {
        "key": "METRO_TRANSIT_5TH_MASTER",
        "title": "[국토부 대광위 국가상위계획] 제5차 대도시권 광역교통시행계획 (2026~2030) 종합 추진",
        "region": "전국 대도시권(수도권·부산울산·대구·대전·광주권)",
        "category": "철도·광역교통",
        "map_domain": "RAIL",
        "proc_track": "SOC",
        "proc_step": 1,
        "review_date": "2026-12-15",
        "comp_date": "2030-12-31",
        "lat": 37.5000,
        "lng": 127.0365,
        "url": "https://www.molit.go.kr",
        "keywords": "제5차 대도시권 광역교통시행계획,광역교통시행계획,대광위,광역철도,광역도로,환승센터,BRT,국토교통부,보도자료,상위계획",
        "desc": "국토부 대도시권광역교통위원회 제5차 광역교통시행계획('26~'30) · 수도권·지방 5대 대도시권 광역철도·광역도로·복합환승센터 확충",
        "content": "■ 상위계획명: 제5차 대도시권 광역교통시행계획 (2026~2030)\n■ 승인기관: 국토교통부 대도시권광역교통위원회\n■ 대상권역: 수도권, 부산·울산권, 대구권, 대전권, 광주권 5대 대도시권\n■ 주요 내용: 신도시·거점 간 광역철도·광역도로·간선급행버스(BRT)·복합환승센터 법정계획 반영\n",
    },
    {
        "key": "OLD_NEWTOWN_1ST_MASTER",
        "title": "[국토부·경기도 국가상위계획] 1기 신도시(분당·일산·평촌·중동·산본) 노후계획도시 정비 선도지구 및 기본계획",
        "region": "경기도(성남·고양·안양·부천·군포)",
        "category": "재개발재건축",
        "map_domain": "REDEV",
        "proc_track": "REDEV",
        "proc_step": 1,
        "review_date": "2026-12-10",
        "comp_date": "2032-12-31",
        "lat": 37.3826,
        "lng": 127.1188,
        "url": "https://www.molit.go.kr",
        "keywords": "1기 신도시,노후계획도시,선도지구,분당,일산,평촌,중동,산본,특별정비구역,재건축,성남시,고양시,안양시,부천시,국토교통부,경기도,보도자료,상위계획",
        "desc": "국토부·경기도·5개 지자체 1기 신도시(분당·일산·평촌·중동·산본) 노후계획도시 정비기본계획 및 선도지구 특별정비구역 지정 추진",
        "content": "■ 상위계획명: 1기 신도시 노후계획도시 정비기본계획 및 선도지구 추진계획\n■ 승인기관: 국토교통부 · 경기도 · 성남시·고양시·안양시·부천시·군포시\n■ 핵심 내용: 분당·일산·평촌·중동·산본 선도지구 특별정비계획 수립, 용적률 상향 및 통합 재건축·이주대책 추진\n",
    },
    {
        "key": "NAT_HITECH_IND_15_MASTER",
        "title": "[국토부·지자체 국가상위계획] 전국 국가첨단산업단지 15개소 조성계획 (용인 반도체 국가산단 등)",
        "region": "전국(용인·대전·천안·오송·광주·대구·창원 등)",
        "category": "산업단지",
        "map_domain": "INDUSTRIAL",
        "proc_track": "INDUSTRIAL",
        "proc_step": 1,
        "review_date": "2026-12-12",
        "comp_date": "2031-12-31",
        "lat": 37.1450,
        "lng": 127.1980,
        "url": "https://www.molit.go.kr",
        "keywords": "국가첨단산업단지,국가산단 15개소,용인 반도체,용인특례시,이동 남사,대전 나노반도체,천안,청주 오송,창원,대구,광주,포항,국토교통부,보도자료,상위계획",
        "desc": "국토교통부 전국 15개 국가첨단산업단지(용인 반도체·대전 나노·천안 미래모빌리티·오송 철도·창원 방산원자력 등) 지정·보상·착공 추진",
        "content": "■ 상위계획명: 전국 15개 국가첨단산업단지 조성계획\n■ 승인기관: 국토교통부 · 관계 광역시·도 및 50만+ 대도시(용인특례시·천안시·청주시·창원특례시·대전시·대구시·광주시 등)\n■ 주요 단지: 용인 이동·남사 첨단시스템반도체 국가산단(728만㎡), 대전 나노·반도체, 천안 미래모빌리티, 오송 철도클러스터, 대구 미래스마트기술, 창원 방위·원자력 융합, 광주 미래차, 전주 탄소소재, 안동 바이오, 경주 SMR 등\n",
    },
]


def _norm_key(text: str) -> str:
    return re.sub(r"[\s\(\)\[\]·,/\-~～]+", "", str(text or "")).lower()


def _extract_region_from_text(text: str) -> str:
    s = str(text or "")
    sido_pats = [
        ("서울특별시", r"서울|강남|송파|강동|서초|강서|양천|영등포|마포|용산|노원|은평|중랑|위례|신사"),
        ("인천광역시", r"인천|계양|검단|송도|영종|청라|강화"),
        ("경기도", r"경기|수원|용인|성남|분당|판교|화성|동탄|평택|안성|이천|여주|광주|하남|남양주|구리|의정부|양주|포천|파주|김포|고양|일산|부천|광명|시흥|안산|안양|과천|군포|의왕|오산|연천|가평|양평"),
        ("강원특별자치도", r"강원|춘천|원주|강릉|속초|태백|삼척|동해|홍천|횡성|철원|영월|정선|평창"),
        ("충청북도", r"충북|청주|충주|제천|음성|진천|괴산|보은|옥천|영동|단양|증평"),
        ("충청남도", r"충남|천안|아산|당진|서산|보령|논산|공주|계룡|태안|홍성|예산|부여|서천|청양|금산"),
        ("대전광역시", r"대전|유성"),
        ("세종특별자치시", r"세종"),
        ("전북특별자치도", r"전북|전주|익산|군산|완주|김제|정읍|남원|순창|임실|고창|부안|무주|진안|장수|새만금"),
        ("전라남도", r"전남|여수|순천|광양|목포|나주|고흥|보성|화순|담양|무안|해남|영광|장성|완도|진도|신안"),
        ("광주광역시", r"광주(?![\s·]*(?:도척|곤지암|초월|오포|퇴촌|태전|성남|용인|이천))"),
        ("경상북도", r"경북|포항|구미|경주|안동|김천|영천|영주|상주|문경|경산|의성|칠곡|성주|고령|청도|울진|영덕|봉화|예천|청송|영양"),
        ("대구광역시", r"대구|달성|군위"),
        ("경상남도", r"경남|창원|진해|김해|양산|진주|거제|통영|사천|밀양|함안|창녕|거창|합천|하동|남해|산청|함양|의령|고성"),
        ("부산광역시", r"부산|녹산|가덕도|기장"),
        ("울산광역시", r"울산|언양|온산"),
        ("제주특별자치도", r"제주|서귀포"),
    ]
    found = []
    for sido, pat in sido_pats:
        if re.search(pat, s):
            short = sido.replace("특별자치도", "").replace("특별자치시", "").replace("특별시", "").replace("광역시", "")
            if short not in found:
                found.append(short)
        if len(found) >= 3:
            break
    if not found:
        return "전국"
    return "·".join(found)


def _infer_road_kind_and_no(project_name: str, road_name: str, section_name: str, stage: str, road_type: str) -> Tuple[str, str, str, str]:
    """
    도로종류, 도로번호, 신설/확장 구분, 표시용 표준 제목 접두어 반환.
    예: ("국도", "국도 38호선", "국대도 신설", "[제6차 국도·국지도 · 국대도 신설]")
    """
    hay = f"{project_name} {road_name} {section_name} {stage}"
    # 신설/확장 구분
    if "지하신설" in hay or "지하화" in hay:
        action = "지하신설"
    elif road_type == "확장예정" or "확장" in hay or "확포장" in hay or "개량" in hay:
        action = "확장"
    elif "국대도" in hay or "국도대체우회" in hay or "우회도로" in hay:
        action = "국대도 신설"
    elif "공사중" in hay:
        action = "신설·공사중"
    else:
        action = "신설"

    # 도로종류 + 도로번호 추출
    m_gukjido = re.search(r"국지도\s*(\d+)\s*호?선?", hay)
    m_gukdo = re.search(r"국도\s*(\d+)\s*호?선?", hay)
    m_jibang = re.search(r"지방도\s*(\d+)\s*호?선?", hay)
    m_exp_no = re.search(r"고속도로\s*제?\s*(\d+)\s*호?선?", hay)

    if m_gukjido:
        rkind = "국지도"
        rno = f"국지도 {m_gukjido.group(1)}호선"
    elif m_gukdo:
        rkind = "국도(국대도)" if ("국대도" in hay or "우회" in hay) else "국도"
        rno = f"국도 {m_gukdo.group(1)}호선"
    elif m_jibang:
        rkind = "지방도"
        rno = f"지방도 {m_jibang.group(1)}호선"
    elif "고속도로" in hay or "고속화" in hay or "순환" in hay or "제3차 고속도로" in hay:
        rkind = "고속도로"
        rno = f"고속도로 제{m_exp_no.group(1)}호선" if m_exp_no else "고속도로(광역)"
    else:
        rkind = "광역도로"
        rno = "광역도로"

    # 상위 계획 배지
    if "제3차 고속도로" in stage:
        if "중점" in stage:
            plan_tag = f"제3차 고속도로 중점 · {action}"
        else:
            plan_tag = f"제3차 고속도로 · {action}"
    elif "제6차 국도·국지도" in stage:
        plan_tag = f"제6차 국도·국지도 · {action}"
    elif rkind in ("국도", "국도(국대도)", "국지도", "지방도"):
        plan_tag = f"{rkind} · {action}"
    else:
        plan_tag = f"광역·고속도로 · {action}"

    return rkind, rno, action, plan_tag


def _map_road_stage_to_db(stage: str) -> Tuple[str, int, int, int]:
    """도로 stage 문구 → (stage_db, process_step_1to7, importance_score, importance_stars)"""
    s = str(stage or "")
    if "공사중" in s or "착공" in s:
        return "4단계_설계보상", 7, 96, 5
    if "지형도면" in s or "보상" in s or "구역결정" in s:
        return "4단계_설계보상", 6, 94, 5
    if "실시설계" in s or "환경영향평가" in s:
        return "4단계_설계보상", 5, 92, 5
    if "기본설계" in s or "설계·공사" in s or "설계·확장" in s or "설계·추진" in s or "민자적격성 통과" in s:
        return "3단계_입안열람", 4, 90, 5
    if "예타 통과" in s or "예타 면제" in s or "타당성" in s:
        return "2단계_타당성환경", 2, 92 if ("면제" in s or "통과" in s) else 86, 5 if ("면제" in s or "통과" in s) else 4
    if "중점" in s:
        return "1단계_구상발주", 1, 92, 5
    if "확정" in s:
        return "1단계_구상발주", 1, 88, 4
    return "2단계_타당성환경", 2, 85, 4


def _map_rail_stage_to_db(line_name: str, status: str, is_5th: bool) -> Tuple[str, int, int, int, str]:
    """철도 노선 → (stage_db, process_step, imp_score, imp_stars, target_year_hint)"""
    ln = f"{line_name} {status}"
    if any(w in ln for w in ("GTX-A", "신안산선", "동탄인덕원선", "동북선", "위례선")):
        return "4단계_설계보상", 7, 96, 5, "2026~2029 개통 목표"
    if any(w in ln for w in ("GTX-B", "GTX-C", "월곶판교", "여주원주", "송파하남", "대장홍대", "고양은평", "서울7호선", "서울9호선")):
        if is_5th:
            return "1단계_구상발주", 1, 90, 5, "2032~2036 목표 (5차 철도망)"
        return "4단계_설계보상", 6, 94, 5, "2029~2031 개통 목표"
    if any(w in ln for w in ("서부경전철", "서부선", "위례신사선", "위례과천선", "서울5호선", "서해선", "신분당선")):
        return "3단계_입안열람", 3, 92, 5, "2030~2033 목표"
    if any(w in ln for w in ("GTX-D", "GTX-E", "GTX-F")):
        return "2단계_타당성환경", 2, 95, 5, "2035 목표 (1단계 우선 추진)"
    if is_5th:
        return "1단계_구상발주", 1, 90, 5, "제5차 국가철도망 (2026~2035)"
    return "2단계_타당성환경", 2, 88, 4, "2030~2035 목표"


def _target_year_to_comp_date(target_year: str, fallback: str = "2032-12-31") -> str:
    years = re.findall(r"(20\d{2})", str(target_year or ""))
    if years:
        return f"{years[-1]}-12-31"
    return fallback


def _load_5th_rail_master() -> Dict[str, Dict[str, Any]]:
    """scripts/sync_5th_rail_from_excel.py의 38개 제5차 철도망 마스터 로드 (임포트 실패 시 빈 딕셔너리)"""
    out: Dict[str, Dict[str, Any]] = {}
    try:
        from scripts.sync_5th_rail_from_excel import FIFTH_RAIL_NEW_LINES
        for item in FIFTH_RAIL_NEW_LINES:
            out[_norm_key(item.get("line", ""))] = item
    except Exception:
        try:
            import importlib.util
            import os
            p = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts", "sync_5th_rail_from_excel.py"))
            if os.path.exists(p):
                spec = importlib.util.spec_from_file_location("_sync_5th_rail_master", p)
                if spec and spec.loader:
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    for item in getattr(mod, "FIFTH_RAIL_NEW_LINES", []):
                        out[_norm_key(item.get("line", ""))] = item
        except Exception as e:
            logger.warning(f"[NationalInfraSync] 5th rail master load fallback: {e}")
    return out


def sync_national_infra_plans_to_issues(conn: sqlite3.Connection) -> Dict[str, int]:
    """
    제5차 국가철도망·예정철도 + 제3차 고속도로·제6차 국도/국지도·광역도로 신설/확장 계획을
    detected_issues 테이블에 멱등(UPSERT) 동기화합니다.
    """
    cur = conn.cursor()
    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    stats = {"rail_synced": 0, "road_synced": 0, "master_press_synced": 0}

    existing_map: Dict[str, int] = {}
    for row_id, dk in cur.execute(
        "SELECT id, dedup_key FROM detected_issues WHERE dedup_key LIKE 'RAIL_PLAN::%' OR dedup_key LIKE 'ROAD_PLAN::%' OR dedup_key LIKE 'MASTER_PLAN::%'"
    ).fetchall():
        if dk:
            existing_map[dk] = row_id

    inserts: List[Tuple[Any, ...]] = []
    updates: List[Tuple[Any, ...]] = []

    def _queue_upsert(
        dkey: str,
        title: str,
        source: str,
        review_date: str,
        keywords: str,
        status_label: str,
        description: str,
        url: str,
        region: str,
        category: str,
        imp_stars: int,
        lat: float,
        lng: float,
        stage_db: str,
        comp_date: str,
        comp_type: str,
        imp_score: int,
        agency: str,
        notice_no: str,
        orig_content: str,
        map_domain: str,
        proc_track: str,
        proc_step: int,
    ) -> None:
        if dkey in existing_map:
            updates.append((
                title, source, review_date, keywords, status_label,
                description, url, region, category, imp_stars,
                lat, lng, stage_db, review_date, comp_date,
                comp_type, imp_score, agency, notice_no, orig_content,
                map_domain, proc_track, proc_step, now_ts, existing_map[dkey],
            ))
        else:
            inserts.append((
                title, source, review_date, keywords, status_label,
                description, url, region, category, imp_stars,
                lat, lng, 1, stage_db, review_date,
                comp_date, comp_type, imp_score, agency, notice_no,
                orig_content, "[]", dkey, map_domain, proc_track, proc_step, now_ts,
            ))

    # =========================================================================
    # 1. 제5차 국가철도망 구축계획 + 주요 예정·연장·복복선 철도 노선 동기화
    # =========================================================================
    fifth_master = _load_5th_rail_master()
    tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

    # subways 테이블에서 노선별 예정역사 사전 인덱싱
    stations_by_line: Dict[str, List[Tuple[str, str, float, float, str]]] = {}
    if "subways" in tables:
        for nm, ln, addr, lat, lng, st in cur.execute(
            "SELECT name, line, address, lat, lng, status FROM subways"
        ).fetchall():
            st_s = str(st or "")
            if "정상" in st_s or st_s == "운영중":
                continue
            key = _norm_key(ln or "")
            if key:
                stations_by_line.setdefault(key, []).append((nm or "", addr or "", float(lat or 0), float(lng or 0), st_s))

    rail_entries: Dict[str, Dict[str, Any]] = {}
    # 1-a) 제5차 철도망 마스터 38개 우선 등록
    for nkey, m in fifth_master.items():
        ln = m.get("line") or ""
        sts = m.get("stations") or []
        rail_entries[nkey] = {
            "line": ln,
            "is_5th": True,
            "status": "개발 예정 (5차 철도망)",
            "category_sub": m.get("category") or "제5차 국가철도망",
            "route_summary": m.get("route_summary") or "",
            "note": m.get("note") or "",
            "stations": [(s[0], s[1], float(s[2]), float(s[3]), s[4]) for s in sts],
        }

    # 1-b) subway_lines 테이블의 모든 예정 노선 병합 (GTX-A~F, 신안산선, 위례신사선, 의왕~천안 3복선 등)
    if "subway_lines" in tables:
        for ln, st, coords_json in cur.execute(
            "SELECT line, status, coordinates_json FROM subway_lines WHERE status IS NOT NULL AND status != '정상 운영 중' AND status != '운영중'"
        ).fetchall():
            nkey = _norm_key(ln or "")
            if not nkey:
                continue
            is_5th = ("5차" in str(st or "")) or (nkey in rail_entries)
            db_sts = stations_by_line.get(nkey, [])
            if nkey not in rail_entries:
                # 좌표 중심 추출
                fallback_lat, fallback_lng = 37.5665, 126.9780
                if not db_sts and coords_json:
                    try:
                        pts = json.loads(coords_json)
                        if pts and isinstance(pts[0], list) and len(pts[0]) >= 2:
                            mid = pts[len(pts) // 2]
                            fallback_lat, fallback_lng = float(mid[0]), float(mid[1])
                    except Exception:
                        pass
                rail_entries[nkey] = {
                    "line": ln,
                    "is_5th": is_5th,
                    "status": str(st or "개발 예정"),
                    "category_sub": "제5차 국가철도망" if is_5th else "광역·도시철도 예정노선",
                    "route_summary": " ~ ".join([s[0] for s in db_sts[:8]]) + (f" 외 {len(db_sts)-8}개역" if len(db_sts) > 8 else "") if db_sts else ln,
                    "note": f"지도보기 철도 노선 DB({st}) 연동 예정·신설·연장 노선",
                    "stations": db_sts,
                    "fallback_coord": (fallback_lat, fallback_lng),
                }
            else:
                if db_sts and not rail_entries[nkey]["stations"]:
                    rail_entries[nkey]["stations"] = db_sts

    for nkey, entry in sorted(rail_entries.items(), key=lambda kv: (0 if kv[1]["is_5th"] else 1, kv[1]["line"])):
        ln = entry["line"]
        is_5th = bool(entry["is_5th"])
        sts = entry.get("stations") or []
        route_sum = entry.get("route_summary") or ln
        note = entry.get("note") or ""
        cat_sub = entry.get("category_sub") or ("제5차 국가철도망" if is_5th else "예정철도")
        stage_db, proc_step, imp_score, imp_stars, target_hint = _map_rail_stage_to_db(ln, entry.get("status") or "", is_5th)
        # 국토부 공식 철도망 계획 자료는 통합 채점 기준에 따라 ★5 확정
        from crawler.importance_scorer import compute_calibrated_importance
        imp_score, imp_stars = compute_calibrated_importance(
            title=f"[{cat_sub}] {ln}",
            category="철도·광역교통",
            stage=stage_db,
            source=RAIL_PLAN_SOURCE,
            agency="국토교통부 (철도정책과·대광위)",
            map_domain="RAIL",
            dedup_key=f"RAIL_PLAN::{nkey}",
            description=f"{route_sum} {note}",
        )

        valid_pts = [(s[2], s[3]) for s in sts if s[2] > 30 and s[3] > 120]
        if valid_pts:
            mid = valid_pts[len(valid_pts) // 2]
            lat, lng = mid[0], mid[1]
        else:
            lat, lng = entry.get("fallback_coord", (37.5665, 126.9780))

        st_names_short = [s[0] for s in sts]
        region_str = _extract_region_from_text(f"{ln} {route_sum} {note} {' '.join(s[1] for s in sts[:6])}")

        badge_prefix = f"제5차 국가철도망 · {cat_sub}" if is_5th else f"예정철도 · {entry.get('status') or '신설·연장'}"
        short_route = route_sum if len(route_sum) <= 44 else (route_sum[:44] + "…")
        title = f"[{badge_prefix}] {ln}" + (f" ({short_route})" if short_route and short_route != ln else "")

        st_lines = "\n".join(
            f"  {idx+1}. {s[0]} — {s[1] or '위치추정'} ({s[4] or '예정'})"
            for idx, s in enumerate(sts[:35])
        )
        orig_content = (
            f"■ 사업명(노선명): {ln}\n"
            f"■ 상위 계획 구분: {'제5차 국가철도망 구축계획 (2026-12-04 공개 · 2026~2035)' if is_5th else '국가·광역·도시철도 예정 노선'}\n"
            f"■ 노선 유형: {cat_sub} ({entry.get('status') or '예정'})\n"
            f"■ 승인기관: 국토교통부 (대도시권광역교통위원회·국가철도공단)\n"
            f"■ 사업위치(경유 구간): {route_sum}\n"
            f"■ 사업규모: 예정·연계 역사 총 {len(sts)}개역\n"
            f"■ 사업기간: 2026.01.01 ~ {_target_year_to_comp_date(target_hint).replace('-', '.')}\n"
            f"■ 목표 개통시기: {target_hint}\n"
            f"■ 핵심 요약: {note or route_sum}\n\n"
            f"[예정역사 · 환승거점 목록 ({len(sts)}개역)]\n"
            f"{st_lines if st_lines else '  - 세부 역사 위치는 기본계획·기본설계 단계에서 확정 예정'}\n"
        )
        desc = f"[{region_str}] {ln} · {cat_sub} · 경유: {route_sum[:85]} · 예정역사 {len(sts)}개역 · {target_hint}"

        # 띄어쓰기 없는 검색어까지 모두 포함
        ln_nospace = re.sub(r"\s+", "", ln)
        kw_parts = [
            "제5차철도망" if is_5th else "예정철도",
            "5차철도망" if is_5th else "철도노선",
            "제5차 국가철도망" if is_5th else "광역철도",
            ln, ln_nospace, cat_sub, region_str,
        ] + st_names_short[:15]
        keywords = ",".join(dict.fromkeys([k for k in kw_parts if k]))[:500]

        dkey = f"RAIL_PLAN::{nkey}"
        notice_no = f"RAIL5-{hashlib.md5(nkey.encode('utf-8')).hexdigest()[:8].upper()}"
        review_date = "2026-12-04" if is_5th else "2026-12-17"
        comp_date = _target_year_to_comp_date(target_hint, "2035-12-31")

        _queue_upsert(
            dkey=dkey,
            title=title,
            source=RAIL_PLAN_SOURCE,
            review_date=review_date,
            keywords=keywords,
            status_label=entry.get("status") or "개발 예정",
            description=desc,
            url="https://www.molit.go.kr",
            region=region_str,
            category="철도·광역교통",
            imp_stars=imp_stars,
            lat=lat,
            lng=lng,
            stage_db=stage_db,
            comp_date=comp_date,
            comp_type="개통목표",
            imp_score=imp_score,
            agency="국토교통부 (철도정책과·대광위)",
            notice_no=notice_no,
            orig_content=orig_content,
            map_domain="RAIL",
            proc_track="SOC",
            proc_step=proc_step,
        )
        stats["rail_synced"] += 1

    # =========================================================================
    # 2. 제3차 고속도로 + 제6차 국도·국지도 + 수도권 광역도로 신설·확장 계획 동기화
    # =========================================================================
    if "road_project_segments" in tables:
        # highway_ic_locations 사전 로드 (도로명별 예정·연계 IC 매칭)
        ics_by_road: Dict[str, List[Tuple[str, str, str, str]]] = {}
        if "highway_ic_locations" in tables:
            for ic_nm, tent_nm, r_nm, ic_t, dong, cyear in cur.execute(
                "SELECT ic_name, tentative_name, road_name, ic_type, dong_name, completion_year FROM highway_ic_locations"
            ).fetchall():
                rk = _norm_key(r_nm or "")
                if rk:
                    ics_by_road.setdefault(rk, []).append((ic_nm or tent_nm or "", ic_t or "IC", dong or "", cyear or ""))

        road_rows = cur.execute(
            "SELECT id, project_name, road_name, section_name, road_type, stage, target_year, summary, coordinates_json, points_json "
            "FROM road_project_segments "
            "WHERE road_type != '기존' "
            "ORDER BY id ASC"
        ).fetchall()

        for rid, pname, rname, sec, rtype, stage, tyear, summary, coords_json, pts_json in road_rows:
            pname = (pname or "").strip()
            rname = (rname or "").strip()
            sec = (sec or "").strip()
            stage = (stage or "").strip()
            tyear = (tyear or "").strip()
            summary = (summary or "").strip()

            rkind, rno, action, plan_tag = _infer_road_kind_and_no(pname, rname, sec, stage, rtype or "")
            stage_db, proc_step, imp_score, imp_stars = _map_road_stage_to_db(stage)
            from crawler.importance_scorer import compute_calibrated_importance
            imp_score, imp_stars = compute_calibrated_importance(
                title=f"[{plan_tag}] {pname or rname}",
                category="도로·IC",
                stage=stage_db,
                source=ROAD_PLAN_SOURCE,
                agency="국토교통부 (도로정책과)",
                map_domain="ROAD",
                dedup_key=f"ROAD_PLAN::{rid}",
                description=f"{sec} {summary}",
            )

            # 포인트(예상 IC/분기점/시종점) 파싱
            pts_list: List[Dict[str, Any]] = []
            try:
                raw_pts = json.loads(pts_json or "[]")
                for pt in raw_pts:
                    if isinstance(pt, dict):
                        pts_list.append(pt)
                    elif isinstance(pt, (list, tuple)) and len(pt) >= 4:
                        pts_list.append({
                            "name": pt[0], "dong": pt[1], "lat": pt[2], "lng": pt[3],
                            "note": pt[4] if len(pt) >= 5 else "",
                        })
            except Exception:
                pts_list = []

            # 중심 좌표 산출
            lat, lng = 37.45, 127.10
            if pts_list:
                mid_p = pts_list[len(pts_list) // 2]
                if float(mid_p.get("lat") or 0) > 30:
                    lat, lng = float(mid_p["lat"]), float(mid_p["lng"])
            elif coords_json:
                try:
                    cpts = json.loads(coords_json)
                    if cpts and isinstance(cpts[0], list) and len(cpts[0]) >= 2:
                        mid_c = cpts[len(cpts) // 2]
                        lat, lng = float(mid_c[0]), float(mid_c[1])
                except Exception:
                    pass

            # 도로번호가 제목에 분명히 드러나도록 정규화
            base_label = pname or rname
            if rno.startswith(("국도 ", "국지도 ", "지방도 ")) and (rno.replace(" ", "") not in base_label.replace(" ", "")):
                display_road = f"{rno} · {base_label}"
            else:
                display_road = base_label
            short_sec = sec if len(sec) <= 46 else (sec[:46] + "…")
            title = f"[{plan_tag}] {display_road}" + (f" ({short_sec})" if short_sec and short_sec not in display_road else "")

            # 시점 / 종점
            loc_start = f"{pts_list[0].get('name', '')} ({pts_list[0].get('dong', '')})" if pts_list else ""
            loc_end = f"{pts_list[-1].get('name', '')} ({pts_list[-1].get('dong', '')})" if len(pts_list) >= 2 else ""

            # 연장(km) / 사업비 추출
            m_km = re.search(r"(\d+(?:\.\d+)?\s*km)", f"{sec} {summary}", re.I)
            m_cost = re.search(r"(\d+조\s*[\d,]*억|[\d,]+\s*억)", f"{sec} {summary}")
            scale_str = m_km.group(1) if m_km else sec
            cost_str = (m_cost.group(1) + "원") if m_cost else "미공개/단계별 확정"

            # 예상 IC / 경유 거점 목록
            ic_lines_list = []
            for idx_p, pt in enumerate(pts_list):
                p_nm = pt.get("name") or f"거점{idx_p+1}"
                p_dg = pt.get("dong") or ""
                p_nt = pt.get("note") or ""
                ic_lines_list.append(f"  {idx_p+1}. {p_nm} — {p_dg}" + (f" ({p_nt})" if p_nt else ""))

            # highway_ic_locations 추가 보강
            p_norm = _norm_key(pname)
            r_norm = _norm_key(rname)
            extra_ics = ics_by_road.get(p_norm, []) or ics_by_road.get(r_norm, [])
            existing_pt_names = {str(pt.get("name") or "") for pt in pts_list}
            for e_nm, e_t, e_dg, e_cy in extra_ics:
                if e_nm and e_nm not in existing_pt_names:
                    ic_lines_list.append(f"  - {e_nm} [{e_t}] — {e_dg}" + (f" (목표 {e_cy})" if e_cy else ""))

            region_str = _extract_region_from_text(f"{pname} {rname} {sec} {summary} {loc_start} {loc_end}")
            comp_date = _target_year_to_comp_date(tyear, "2033-12-31")

            orig_content = (
                f"■ 사업명(노선명): {display_road}\n"
                f"■ 도로종류 및 도로번호: {rkind} · {rno} ({action})\n"
                f"■ 상위 계획 및 단계: {stage}\n"
                f"■ 승인기관: 국토교통부 (도로정책과)\n"
                f"■ 세부 구간: {sec or rname}\n"
                + (f"* 시점 : {loc_start}\n* 종점 : {loc_end}\n" if loc_start and loc_end else f"■ 사업위치: {region_str} · {sec}\n")
                + f"■ 사업규모: {scale_str}\n"
                f"■ 사업비: {cost_str}\n"
                f"■ 사업기간: 2026.01.01 ~ {comp_date.replace('-', '.')}\n"
                f"■ 완공 목표시기: {tyear or '2031~2035 목표'}\n"
                f"■ 핵심 요약: {summary or sec}\n\n"
                f"[예상 나들목(IC) · 분기점(JCT) · 주요 거점 목록]\n"
                + ("\n".join(ic_lines_list) if ic_lines_list else "  - 세부 IC 위치는 기본설계·실시설계 단계에서 확정 예정")
                + "\n"
            )
            desc = f"[{region_str}] {rkind} {rno} ({action}) · {sec or rname} · {stage} · {tyear or '목표추진'}"

            # 도로번호 검색 변형어 총망라 (예: "국도 38호선", "국도38호선", "국도38", "38번국도")
            num_variants = []
            m_num = re.search(r"(국도|국지도|지방도)\s*(\d+)", f"{rno} {pname} {rname}")
            if m_num:
                kind_w, num_w = m_num.group(1), m_num.group(2)
                num_variants.extend([
                    f"{kind_w} {num_w}호선", f"{kind_w}{num_w}호선",
                    f"{kind_w} {num_w}", f"{kind_w}{num_w}", f"{num_w}번{kind_w}",
                ])
            kw_parts = [
                "광역도로", rkind, rno, action,
                "제3차고속도로" if "제3차" in stage else "",
                "제6차국도국지도" if "제6차" in stage else "",
                "국도" if "국도" in rkind else "",
                "국지도" if "국지도" in rkind else "",
                "국대도" if "국대도" in action else "",
                pname, rname, re.sub(r"\s+", "", pname), region_str,
            ] + num_variants + [str(pt.get("name") or "") for pt in pts_list[:10]]
            keywords = ",".join(dict.fromkeys([k for k in kw_parts if k]))[:500]

            dkey_raw = f"{pname}|{rname}|{sec}"
            dkey = f"ROAD_PLAN::{hashlib.sha1(dkey_raw.encode('utf-8')).hexdigest()[:16]}"
            notice_no = f"ROAD-{rid:03d}"

            _queue_upsert(
                dkey=dkey,
                title=title,
                source=ROAD_PLAN_SOURCE,
                review_date="2026-12-17",
                keywords=keywords,
                status_label=f"{action} · {tyear or '예정'}",
                description=desc,
                url="https://www.molit.go.kr",
                region=region_str,
                category="도로·IC",
                imp_stars=imp_stars,
                lat=lat,
                lng=lng,
                stage_db=stage_db,
                comp_date=comp_date,
                comp_type="완공목표",
                imp_score=imp_score,
                agency="국토교통부 (도로정책과)",
                notice_no=notice_no,
                orig_content=orig_content,
                map_domain="ROAD",
                proc_track="SOC",
                proc_step=proc_step,
            )
            stats["road_synced"] += 1

    # =========================================================================
    # 3. 국토 전체 국가상위계획 공식 마스터 (제1차 철도지하화 13건 + 5차 철도망·도로망·광역교통·1기신도시·국가산단)
    # =========================================================================
    from crawler.importance_scorer import compute_calibrated_importance
    for mp in NATIONAL_MASTER_PRESS_PLANS:
        dkey = f"MASTER_PLAN::{mp['key']}"
        mp_score, mp_stars = compute_calibrated_importance(
            title=mp["title"],
            category=mp["category"],
            stage="1단계_구상발주" if int(mp["proc_step"]) <= 1 else "3단계_입안열람",
            source=PRESS_MASTER_SOURCE,
            review_date=mp["review_date"],
            completion_date=mp["comp_date"],
            agency="국토교통부 (국가상위계획)",
            map_domain=mp["map_domain"],
            dedup_key=dkey,
            status_label="국가상위계획 고시·확정",
            description=mp["desc"],
            url=mp["url"],
            process_step=int(mp["proc_step"]),
        )
        _queue_upsert(
            dkey=dkey,
            title=mp["title"],
            source=PRESS_MASTER_SOURCE,
            review_date=mp["review_date"],
            keywords=mp["keywords"],
            status_label="국가상위계획 고시·확정",
            description=mp["desc"],
            url=mp["url"],
            region=mp["region"],
            category=mp["category"],
            imp_stars=mp_stars,
            lat=float(mp["lat"]),
            lng=float(mp["lng"]),
            stage_db="1단계_구상발주" if int(mp["proc_step"]) <= 1 else "3단계_입안열람",
            comp_date=mp["comp_date"],
            comp_type="상위계획목표",
            imp_score=mp_score,
            agency="국토교통부 (국가상위계획)",
            notice_no=mp["key"][:18],
            orig_content=mp["content"],
            map_domain=mp["map_domain"],
            proc_track=mp["proc_track"],
            proc_step=int(mp["proc_step"]),
        )
        stats["master_press_synced"] += 1

    if inserts:
        cur.executemany(
            """
            INSERT INTO detected_issues (
                title, source, scanned_date, keywords, status_label,
                description, url, region, category, importance_stars,
                latitude, longitude, is_real, stage, review_date,
                completion_date, completion_type, importance_score,
                agency, notice_no, original_content, attachments_json,
                dedup_key, map_domain, process_track, process_step, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            inserts,
        )
    if updates:
        cur.executemany(
            """
            UPDATE detected_issues
            SET title=?, source=?, scanned_date=?, keywords=?, status_label=?,
                description=?, url=?, region=?, category=?, importance_stars=?,
                latitude=?, longitude=?, is_real=1, stage=?, review_date=?,
                completion_date=?, completion_type=?, importance_score=?,
                agency=?, notice_no=?, original_content=?,
                map_domain=?, process_track=?, process_step=?, updated_at=?
            WHERE id=?
            """,
            updates,
        )

    conn.commit()
    logger.info(f"[NationalInfraSync] synced: {stats}")
    return stats


if __name__ == "__main__":
    import os
    import sys
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
    from crawler.early_detection_crawler import DB_PATH, ensure_detected_issues_schema
    from crawler.issue_scanner import ensure_map_domain_column_and_backfill

    conn = sqlite3.connect(DB_PATH, timeout=60)
    ensure_detected_issues_schema(conn)
    ensure_map_domain_column_and_backfill(conn)
    res = sync_national_infra_plans_to_issues(conn)
    conn.close()
    print("SYNC_RESULT:", res)
