# -*- coding: utf-8 -*-
"""
이슈보기(조기감지) 조회·정렬·주제별/일자별 종합분석·원문보기 엔진
- 기존 더미/가짜 URL 생성(admin_user 등) 전면 제거
- early_detection_crawler.py가 수집한 100% 실제 공식 공고 기반 조회/분석
"""
import os
import re
import json
import sqlite3
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from crawler.early_detection_crawler import (
    DB_PATH,
    STAGE_META,
    VALID_CATEGORIES,
    ensure_detected_issues_schema,
    fetch_live_original_content,
    purge_legacy_dummy_rows,
    run_full_early_detection_crawl,
)
from crawler.redevelopment_pipeline import REGION_CENTER_COORDS, resolve_region_coords
from crawler.dev_plan_doc_analyzer import (
    DOMAIN_PROFILES,
    DevPlanPDFConfirmer,
    classify_6_domain,
    download_attachment_bytes,
    extract_structured_entities,
)
from crawler.process_pipeline import classify_process_step

logger = logging.getLogger(__name__)
REGION_COORDS = dict(REGION_CENTER_COORDS)

MAP_DOMAIN_LABELS = {
    "ROAD": "광역도로·IC",
    "RAIL": "지하철·철도노선",
    "REDEV": "재개발·재건축 지정",
    "INDUSTRIAL": "산업단지 지정",
    "PUBLIC_HOUSING": "공공택지지구",
    "URBAN_DEV": "일반택지·도시개발",
    "OTHER": "기타 환경·시설",
}

_MAP_DOMAIN_BACKFILLED = False
_METRO_REDEV_SYNCED = False
_NATIONAL_INFRA_SYNCED = False
_PROCESS_STEP_BACKFILLED = False


def ensure_map_domain_column_and_backfill(conn: sqlite3.Connection) -> None:
    """detected_issues 테이블에 map_domain·process_track·process_step 컬럼을 보장하고 미분류 행 백필 + 서울·경기·인천 정비구역 및 제5차 철도망·국토부 도로망 동기화를 1회 실행합니다."""
    global _MAP_DOMAIN_BACKFILLED, _METRO_REDEV_SYNCED, _NATIONAL_INFRA_SYNCED, _PROCESS_STEP_BACKFILLED
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(detected_issues)")
    cols = {r[1] for r in cur.fetchall()}
    if "map_domain" not in cols:
        cur.execute("ALTER TABLE detected_issues ADD COLUMN map_domain TEXT")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_detected_issues_map_domain ON detected_issues(map_domain, review_date)")
        conn.commit()
    if "process_track" not in cols:
        cur.execute("ALTER TABLE detected_issues ADD COLUMN process_track TEXT")
        conn.commit()
    if "process_step" not in cols:
        cur.execute("ALTER TABLE detected_issues ADD COLUMN process_step INTEGER")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_detected_issues_proc ON detected_issues(process_track, process_step)")
        conn.commit()

    if not _METRO_REDEV_SYNCED:
        try:
            from crawler.metro_redev_sync import sync_metro_redevelopment_to_issues
            sync_metro_redevelopment_to_issues(conn)
        except Exception as e:
            logger.warning(f"Metro redevelopment auto-sync warning: {e}")
        _METRO_REDEV_SYNCED = True

    if not _NATIONAL_INFRA_SYNCED:
        try:
            from crawler.national_infra_sync import sync_national_infra_plans_to_issues
            sync_national_infra_plans_to_issues(conn)
        except Exception as e:
            logger.warning(f"National infra (5th rail / road plan) auto-sync warning: {e}")
        _NATIONAL_INFRA_SYNCED = True

    if not _MAP_DOMAIN_BACKFILLED:
        cur.execute(
            "SELECT id, title, description, agency FROM detected_issues "
            "WHERE is_real = 1 AND (map_domain IS NULL OR map_domain = '')"
        )
        rows = cur.fetchall()
        if rows:
            updates = []
            for r_id, r_title, r_desc, r_agency in rows:
                dom = classify_6_domain(r_title or "", r_desc or "", r_agency or "")
                updates.append((dom, r_id))
            cur.executemany("UPDATE detected_issues SET map_domain = ? WHERE id = ?", updates)
            conn.commit()
        _MAP_DOMAIN_BACKFILLED = True

    if not _PROCESS_STEP_BACKFILLED:
        cur.execute(
            "SELECT id, map_domain, category, title, description, source, stage, substr(COALESCE(original_content, ''), 1, 320) "
            "FROM detected_issues "
            "WHERE is_real = 1 AND (process_track IS NULL OR process_track = '' OR process_step IS NULL)"
        )
        p_rows = cur.fetchall()
        if p_rows:
            p_updates = []
            for r_id, r_dom, r_cat, r_title, r_desc, r_src, r_stage, r_orig in p_rows:
                pinfo = classify_process_step(
                    map_domain=r_dom or "",
                    category=r_cat or "",
                    title=r_title or "",
                    description=r_desc or "",
                    source=r_src or "",
                    stage=r_stage or "",
                    original_excerpt=r_orig or "",
                )
                p_updates.append((pinfo["track_key"], int(pinfo["current_step"]), r_id))
            cur.executemany(
                "UPDATE detected_issues SET process_track = ?, process_step = ? WHERE id = ?",
                p_updates,
            )
            conn.commit()
        _PROCESS_STEP_BACKFILLED = True


def _compute_dday_info(completion_date: Optional[str]) -> Dict[str, Any]:
    if not completion_date:
        return {"dday_num": 9999, "dday_label": "일정미정", "is_urgent": False, "is_past": False}
    try:
        today = datetime.now().date()
        target = datetime.strptime(completion_date[:10], "%Y-%m-%d").date()
        diff = (target - today).days
        if diff == 0:
            return {"dday_num": 0, "dday_label": "D-Day", "is_urgent": True, "is_past": False}
        elif diff > 0:
            return {
                "dday_num": diff,
                "dday_label": f"D-{diff}",
                "is_urgent": diff <= 30,
                "is_past": False,
            }
        else:
            return {
                "dday_num": diff,
                "dday_label": f"종료(+{abs(diff)}일)",
                "is_urgent": False,
                "is_past": True,
            }
    except Exception:
        return {"dday_num": 9999, "dday_label": "-", "is_urgent": False, "is_past": False}


def _enrich_issue_row(item: Dict[str, Any]) -> Dict[str, Any]:
    stage = item.get("stage") or "3단계_입안열람"
    smeta = STAGE_META.get(stage, STAGE_META["3단계_입안열람"])
    review_date = item.get("review_date") or item.get("scanned_date") or datetime.now().strftime("%Y-%m-%d")
    completion_date = item.get("completion_date") or review_date
    dd = _compute_dday_info(completion_date)

    item["stage"] = stage
    item["stage_order"] = smeta["order"]
    item["stage_label"] = smeta["label"]
    item["stage_lead"] = smeta["lead"]
    item["review_date"] = review_date
    item["completion_date"] = completion_date
    item["completion_type"] = item.get("completion_type") or "단계예상일"
    item["importance_score"] = int(item.get("importance_score") or ((item.get("importance_stars") or 3) * 18))
    item["importance_stars"] = int(item.get("importance_stars") or 3)
    from crawler.importance_scorer import get_star_tier_meta
    _st_meta = get_star_tier_meta(item["importance_stars"])
    item["star_tier_label"] = _st_meta["label"]
    item["star_tier_color"] = _st_meta["color"]
    item["dday_num"] = dd["dday_num"]
    item["dday_label"] = dd["dday_label"]
    item["is_urgent"] = dd["is_urgent"]
    item["is_past"] = dd["is_past"]
    item["has_original"] = bool((item.get("original_content") or "").strip())

    try:
        item["attachments"] = json.loads(item.get("attachments_json") or "[]")
    except Exception:
        item["attachments"] = []

    # 목록 응답 경량화를 위해 원문 전문은 미리보기만 포함하고 전문은 /api/issues/original/{id}에서 제공
    orig = item.get("original_content") or ""
    item["original_preview"] = orig[:320] + ("..." if len(orig) > 320 else "")
    item.pop("original_content", None)

    # 6대 지도연동 도메인 및 핵심 개체(지정지역·예정역사·도로 IC·제원) 구조화 추출
    mdom = item.get("map_domain") or classify_6_domain(
        item.get("title") or "",
        f"{item.get('description') or ''} {item.get('original_preview') or ''}",
        item.get("agency") or "",
    )
    item["map_domain"] = mdom
    item["map_domain_label"] = MAP_DOMAIN_LABELS.get(mdom, "기타 환경·시설")
    item["extracted_entities"] = extract_structured_entities(
        f"{item.get('description') or ''}\n{item.get('original_preview') or ''}\n{item.get('region') or ''}",
        item.get("title") or "",
        mdom if mdom in DOMAIN_PROFILES else "URBAN_DEV",
    )
    # 4대 사업 분야별 7단계 법정 인허가 프로세스 현재 위치 자동 판정
    item["process_info"] = classify_process_step(
        map_domain=mdom,
        category=item.get("category") or "",
        title=item.get("title") or "",
        description=item.get("description") or "",
        source=item.get("source") or "",
        stage=stage,
        original_excerpt=item.get("original_preview") or "",
    )
    # 신규 여부 배지 (최근 7일 이내)
    try:
        d7_cut = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
        item["is_new_7d"] = bool((review_date or "")[:10] >= d7_cut)
    except Exception:
        item["is_new_7d"] = False

    if not item.get("latitude") or not item.get("longitude"):
        rlat, rlng, rlabel = resolve_region_coords(item.get("region"), item.get("title"), item.get("keywords"))
        item["latitude"] = rlat
        item["longitude"] = rlng
        item["resolved_region_label"] = rlabel
    else:
        item["resolved_region_label"] = item.get("region") or ""

    return item


def _sort_issues(items: List[Dict[str, Any]], sort_by: str = "importance") -> List[Dict[str, Any]]:
    mode = (sort_by or "importance").strip().lower()
    if mode in ("completion_asc", "completion", "deadline"):
        # 진행 중(dday >= 0) 항목 중 마감 임박 순 우선, 종료된 항목은 최근 종료 순으로 뒤쪽 배치
        return sorted(
            items,
            key=lambda x: (
                1 if x.get("is_past") else 0,
                x.get("dday_num", 9999) if not x.get("is_past") else abs(x.get("dday_num", 0)),
                -x.get("importance_score", 0),
            ),
        )
    elif mode in ("review_desc", "recent", "date"):
        return sorted(
            items,
            key=lambda x: (
                x.get("review_date") or "0000-00-00",
                x.get("importance_score", 0),
            ),
            reverse=True,
        )
    else:
        # importance (중요도순 기본)
        return sorted(
            items,
            key=lambda x: (
                x.get("importance_score", 0),
                x.get("importance_stars", 0),
                x.get("review_date") or "0000-00-00",
            ),
            reverse=True,
        )


def init_db():
    """스키마 초기화 및 더미 정리 후 실데이터 1회 수집"""
    return run_full_early_detection_crawl(purge_dummies=True)


def _apply_period_clause(clauses: List[str], params: List[Any], period: Optional[str]) -> None:
    p = (period or "all").strip().lower()
    if p in ("24h", "today", "1d", "당일", "24시간"):
        # 최근 24시간 + 전일 전체 포함 (자정 직후 0건 초기화 방지)
        d_cut = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        clauses.append("(COALESCE(review_date, scanned_date) >= ? OR COALESCE(scanned_date, '') >= ?)")
        params.extend([d_cut, d_cut])
    elif p in ("7d", "week", "1w"):
        d_cut = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
        clauses.append("COALESCE(review_date, scanned_date) >= ?")
        params.append(d_cut)
    elif p in ("30d", "month", "1m"):
        d_cut = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
        clauses.append("COALESCE(review_date, scanned_date) >= ?")
        params.append(d_cut)


# 통칭 <-> 공식 명칭 동의어/별칭 사전: (인식 트리거 별칭들, SQL 검색용 최소 핵심 어근들)
# 최소 핵심 어근(예: '제2순환', '제2외곽')만 LIKE 검색하면 모든 상위 문자열('수도권제2순환고속도로' 등)을 초고속으로 포괄
SEARCH_SYNONYM_RULES: List[Tuple[List[str], List[str]]] = [
    (["제2서울외곽순환도로", "제2서울외곽순환", "제2외곽순환도로", "제2외곽순환고속도로", "제2외곽순환", "제2외곽", "수도권제2순환고속도로", "수도권제2순환선", "수도권제2순환", "제2순환고속도로", "제2순환선", "제2순환", "400호선"], ["제2순환", "제2외곽", "400호선"]),
    (["서울외곽순환도로", "서울외곽순환고속도로", "서울외곽순환", "외곽순환도로", "수도권제1순환고속도로", "수도권제1순환선", "수도권제1순환", "제1순환고속도로", "제1순환", "100호선"], ["제1순환", "외곽순환"]),
    (["제2경부고속도로", "제2경부", "서울세종고속도로", "서울세종", "세종포천고속도로", "세종포천", "포천세종"], ["서울세종", "세종포천", "제2경부"]),
    (["반도체고속도로", "화성안성고속도로", "화성안성", "용인반도체고속도로"], ["반도체고속도로", "화성안성"]),
    (["서울양평고속도로", "서울양평", "양평고속도로", "송파하남고속도로", "송파하남"], ["서울양평", "양평고속도로", "송파하남"]),
    (["계양강화고속도로", "계양강화"], ["계양강화"]),
    (["광명서울고속도로", "광명서울"], ["광명서울"]),
    (["경부고속도로지하화", "경부지하화", "기흥양재지하", "기흥양재"], ["경부지하", "경부고속도로지하", "기흥양재"]),
    (["서부내륙고속도로", "평택부여고속도로", "서부내륙"], ["서부내륙", "평택부여"]),
    (["월판선", "월곶판교선", "월곶판교"], ["월판선", "월곶판교"]),
    (["인동선", "동탄인덕원선", "인덕원동탄선", "인덕원동탄"], ["인동선", "인덕원동탄", "동탄인덕원"]),
    (["서부선", "서부경전철"], ["서부선", "서부경전철"]),
    (["신안산선", "신안산"], ["신안산"]),
    (["위례신사선", "위례신사"], ["위례신사"]),
    (["대장홍대선", "부천대장홍대"], ["대장홍대"]),
    (["gtxa", "gtx-a", "수도권광역급행철도a"], ["gtxa", "광역급행철도a"]),
    (["gtxb", "gtx-b", "수도권광역급행철도b"], ["gtxb", "광역급행철도b"]),
    (["gtxc", "gtx-c", "수도권광역급행철도c"], ["gtxc", "광역급행철도c"]),
    (["gtxd", "gtx-d", "수도권광역급행철도d"], ["gtxd", "광역급행철도d"]),
    (["gtxe", "gtx-e", "수도권광역급행철도e"], ["gtxe", "광역급행철도e"]),
    (["gtxf", "gtx-f", "수도권광역급행철도f"], ["gtxf", "광역급행철도f"]),
    (["신분당선", "신분당"], ["신분당"]),
    (["용인반도체", "남사반도체", "원삼반도체", "반도체클러스터"], ["용인반도체", "반도체클러스터", "남사반도체"]),
    # 국가균형발전 · 공공기관/공기업 지방이전 · 혁신도시 · 신공항 · 그린벨트 · 철도지하화 동의어
    (["공기업", "공공기관", "공기업이전", "공공기관이전", "공공기관2차이전", "2차이전"], ["공공기관", "공기업", "혁신도시", "지방이전"]),
    (["지방이전", "공기업지방이전", "공공기관지방이전", "본사이전", "수도권이전"], ["지방이전", "공공기관이전", "2차이전", "혁신도시"]),
    (["혁신도시", "균형발전", "국가균형발전", "지방시대"], ["혁신도시", "균형발전", "지방이전", "지방시대"]),
    (["행정수도", "세종이전", "세종의사당", "국회세종의사당", "대통령제2집무실"], ["행정수도", "세종의사당", "집무실", "세종"]),
    (["신공항", "가덕도신공항", "대구경북신공항", "새만금신공항", "제주제2공항", "경기국제공항"], ["신공항", "국제공항", "제2공항"]),
    (["그린벨트", "개발제한구역", "gb해제"], ["그린벨트", "개발제한구역"]),
    (["철도지하화", "지하화통합개발", "지하화선도사업"], ["철도지하화", "지하화"]),
    (["기회발전특구", "교육발전특구", "규제자유특구", "기업혁신파크"], ["기회발전특구", "특구", "기업혁신파크"]),
    # 3기 신도시 · 공공분양 · 임대주택 · 토지보상 · 산업공단 · 공공기관 동의어
    (["고양창릉", "창릉신도시", "창릉지구", "창릉공공주택"], ["고양창릉", "창릉"]),
    (["하남교산", "교산신도시", "교산지구"], ["하남교산", "교산"]),
    (["남양주왕숙", "왕숙신도시", "왕숙지구"], ["남양주왕숙", "왕숙"]),
    (["부천대장", "대장신도시", "대장지구"], ["부천대장", "대장"]),
    (["인천계양", "계양신도시", "계양테크노밸리"], ["인천계양", "계양"]),
    (["공공분양", "분양주택", "본청약", "사전청약", "지분적립형", "신혼희망타운", "뉴홈"], ["공공분양", "분양주택", "본청약", "지분적립"]),
    (["임대주택", "공공임대", "국민임대", "행복주택", "영구임대", "장기전세", "미리내집", "매입임대", "전세임대", "든든전세", "통합공공임대"], ["임대주택", "공공임대", "국민임대", "행복주택", "장기전세", "미리내집", "매입임대", "전세임대", "든든전세"]),
    (["산업공단", "산업단지", "국가산단", "일반산단", "첨단산단"], ["산업단지", "산단", "산업공단"]),
    (["토지보상", "보상계획", "손실보상", "협의보상", "보상열람"], ["토지보상", "보상계획", "보상", "감정평가"]),
    (["lh", "한국토지주택공사", "토지주택공사"], ["lh", "한국토지주택공사"]),
    (["sh", "서울주택도시공사", "에스에이치"], ["sh", "서울주택도시"]),
    (["gh", "경기주택도시공사"], ["gh", "경기주택도시"]),
    (["ih", "인천도시공사"], ["ih", "인천도시공사"]),
    (["hug", "주택도시보증공사", "허그"], ["hug", "주택도시보증공사"]),
    (["부동산원", "한국부동산원", "청약홈", "reb"], ["한국부동산원", "청약홈", "부동산원"]),
]

# 복수 지역 OR 검색 인식용 광역·기초 행정구역 사전 및 약칭 확장
REGION_ALIAS_MAP: Dict[str, List[str]] = {
    "서울": ["서울"],
    "서울시": ["서울"],
    "서울특별시": ["서울"],
    "경기": ["경기"],
    "경기도": ["경기"],
    "인천": ["인천"],
    "인천시": ["인천"],
    "인천광역시": ["인천"],
    "부산": ["부산"],
    "부산시": ["부산"],
    "부산광역시": ["부산"],
    "대구": ["대구"],
    "대구시": ["대구"],
    "대구광역시": ["대구"],
    "광주": ["광주"],
    "광주시": ["광주"],
    "광주광역시": ["광주"],
    "대전": ["대전"],
    "대전시": ["대전"],
    "대전광역시": ["대전"],
    "울산": ["울산"],
    "울산시": ["울산"],
    "울산광역시": ["울산"],
    "세종": ["세종"],
    "세종시": ["세종"],
    "세종특별자치시": ["세종"],
    "강원": ["강원"],
    "강원도": ["강원"],
    "강원특별자치도": ["강원"],
    "충북": ["충북", "충청북"],
    "충청북도": ["충북", "충청북"],
    "충남": ["충남", "충청남"],
    "충청남도": ["충남", "충청남"],
    "전북": ["전북", "전라북"],
    "전라북도": ["전북", "전라북"],
    "전북특별자치도": ["전북", "전라북"],
    "전남": ["전남", "전라남"],
    "전라남도": ["전남", "전라남"],
    "경북": ["경북", "경상북"],
    "경상북도": ["경북", "경상북"],
    "경남": ["경남", "경상남"],
    "경상남도": ["경남", "경상남"],
    "제주": ["제주"],
    "제주도": ["제주"],
    "제주특별자치도": ["제주"],
    "수도권": ["서울", "경기", "인천", "수도권"],
    "충청": ["충북", "충남", "대전", "세종", "충청"],
    "충청권": ["충북", "충남", "대전", "세종", "충청"],
    "호남": ["전북", "전남", "광주", "호남"],
    "호남권": ["전북", "전남", "광주", "호남"],
    "영남": ["부산", "대구", "울산", "경북", "경남", "영남"],
    "영남권": ["부산", "대구", "울산", "경북", "경남", "영남"],
}

KNOWN_CITY_TOKENS = {
    "용인", "수원", "성남", "화성", "고양", "부천", "남양주", "안산", "평택", "안양",
    "시흥", "파주", "김포", "의왕", "군포", "과천", "하남", "구리", "광명", "오산",
    "이천", "안성", "여주", "양주", "의정부", "포천", "동두천", "양평", "가평", "연천",
    "창원", "청주", "천안", "전주", "김해", "포항", "원주", "춘천", "강릉", "속초",
    "아산", "당진", "서산", "충주", "제천", "구미", "경산", "경주", "안동", "진주",
    "양산", "거제", "통영", "순천", "여수", "목포", "광양", "나주", "익산", "군산",
    "정읍", "서귀포", "강남", "서초", "송파", "강동", "마포", "용산", "성동", "광진",
    "영등포", "동작", "관악", "강서", "양천", "구로", "금천", "은평", "서대문", "종로",
    "중구", "동대문", "중랑", "성북", "강북", "도봉", "노원", "분당", "판교", "일산",
    "동탄", "광교", "위례", "검단", "송도", "청라", "영종", "부평", "계양", "미추홀",
    "연수", "남동", "해운대", "수영", "동래", "사하", "강서구", "기장", "수성", "달서",
    "유성", "서구", "북구", "남구", "동구",
}

_SCHEMA_READY_CACHE = False


def _ensure_issues_schema_once(conn: sqlite3.Connection) -> None:
    global _SCHEMA_READY_CACHE
    if _SCHEMA_READY_CACHE:
        return
    ensure_detected_issues_schema(conn)
    ensure_map_domain_column_and_backfill(conn)
    _SCHEMA_READY_CACHE = True


def _is_region_token(tok: str) -> bool:
    t = _norm_q(tok)
    if not t:
        return False
    if t in REGION_ALIAS_MAP or t in KNOWN_CITY_TOKENS:
        return True
    if len(t) >= 2 and t.endswith(("특별시", "광역시", "특별자치시", "특별자치도")):
        return True
    if len(t) >= 3 and t.endswith(("시", "군", "구", "읍", "면", "동")):
        # '신도시', '혁신도시', '계획도시' 등은 지역명이 아니라 사업 키워드
        if t.endswith(("신도시", "혁신도시", "계획도시", "기업도시", "행정도시", "복합도시")):
            return False
        return True
    return False


def _parse_multi_region_tokens(raw_region: str) -> List[str]:
    """
    '서울 경기 인천', '서울, 경기, 인천', '수원/용인/화성' 등 복수 지역 입력을 인식해 토큰 목록을 반환한다.
    지역명이 아닌 일반 사업명/정책 키워드(예: '공기업 지방이전')는 빈 리스트를 반환해 일반 스마트 검색으로 넘긴다.
    """
    q = str(raw_region or "").strip()
    if not q:
        return []
    parts = [p.strip() for p in re.split(r"[\s,;/|·]+", q) if p.strip()]
    if not parts:
        return []
    if all(_is_region_token(p) for p in parts):
        return parts
    return []


def _build_region_search_clause(raw_region: str, all_search_cols: List[str]) -> Tuple[str, List[str], bool]:
    """
    지역 검색창 전용 SQL 절 생성.
    - 단일/복수 행정구역 입력(예: '서울 경기 인천', '수원, 용인') -> 각 지역 토큰을 OR 결합 (고속 메타컬럼 매칭)
    - 사업명·정책 키워드 입력(예: '공기업 지방이전', '제2외곽순환') -> 일반 스마트 검색(AND + 동의어)으로 자동 처리
    반환: (sql_clause, params, is_pure_region)
    """
    reg_tokens = _parse_multi_region_tokens(raw_region)
    if not reg_tokens:
        sql, prm = _build_smart_search_clause(raw_region, all_search_cols)
        return sql, prm, False

    reg_cols = ["region", "title", "agency", "keywords"]
    concat_expr = " || ' ' || ".join(f"COALESCE({c}, '')" for c in reg_cols)
    norm_expr = f"LOWER(REPLACE(REPLACE({concat_expr}, ' ', ''), '·', ''))"

    or_sqls: List[str] = []
    params: List[str] = []
    seen_stems = set()
    for tok in reg_tokens:
        nt = _norm_q(tok)
        stems = REGION_ALIAS_MAP.get(nt)
        if not stems:
            # '용인시' -> '용인', '화성시' -> '화성' 등으로 유연 매칭
            stem = nt
            for suf in ("특례시", "특별시", "광역시", "특별자치시", "특별자치도"):
                if stem.endswith(suf) and len(stem) > len(suf) + 1:
                    stem = stem[: -len(suf)]
                    break
            if len(stem) >= 3 and stem.endswith(("시", "군", "구")) and stem[:-1] in KNOWN_CITY_TOKENS:
                stem = stem[:-1]
            stems = [stem]
        for s in stems:
            sn = _norm_q(s)
            if sn and sn not in seen_stems:
                seen_stems.add(sn)
                or_sqls.append(f"({norm_expr} LIKE ?)")
                params.append(f"%{sn}%")

    if not or_sqls:
        return "", [], True
    return "(" + " OR ".join(or_sqls) + ")", params, True


def _norm_q(text: str) -> str:
    return re.sub(r"[\s\-~·•·()\[\]{},./]+", "", str(text or "")).lower()


def _expand_token_variants(token: str) -> List[str]:
    """단일 검색어 토큰을 최소 핵심 어근(최대 3~4개)으로 확장합니다."""
    raw = str(token or "").strip()
    if not raw:
        return []
    n = _norm_q(raw)
    variants: List[str] = []

    def _add(v: str):
        vn = _norm_q(v)
        if vn and len(vn) >= 2 and vn not in variants:
            variants.append(vn)

    matched_rule = False
    for triggers, stems in SEARCH_SYNONYM_RULES:
        t_norms = [_norm_q(x) for x in triggers]
        if any((n == g or (len(n) >= 3 and (n in g or g in n))) for g in t_norms):
            matched_rule = True
            for st in stems:
                _add(st)

    if not matched_rule:
        _add(raw)
        for suf in ("지하고속도로", "고속도로", "우회도로", "대체우회도로", "광역도로", "순환도로", "도로", "철도", "전철", "노선", "사업"):
            if n.endswith(suf) and len(n) - len(suf) >= 3:
                _add(n[: -len(suf)])
                break

    return variants or ([n] if n else [])


def _build_smart_search_clause(raw_query: str, columns: List[str]) -> Tuple[str, List[str]]:
    """
    고속 정규화 검색 SQL 절 생성:
    - 메타데이터 컬럼(title/region/keywords/agency/notice_no/description)은 1개 문자열로 결합 후 공백·기호 정규화 LIKE
    - 대용량 original_content는 중첩 REPLACE 없이 직접 LIKE (1만 건 이상에서도 0.2~0.4초 내 응답)
    """
    q = str(raw_query or "").strip()
    if not q:
        return "", []
    tokens = [t for t in re.split(r"\s+", q) if t.strip()]
    if not tokens:
        return "", []

    meta_cols = [c for c in columns if c != "original_content"]
    has_orig = "original_content" in columns
    concat_expr = " || ' ' || ".join(f"COALESCE({c}, '')" for c in meta_cols)
    norm_meta = f"LOWER(REPLACE(REPLACE(REPLACE(REPLACE({concat_expr}, ' ', ''), '-', ''), '~', ''), '·', ''))"

    token_sqls: List[str] = []
    params: List[str] = []

    for tok in tokens:
        variants = _expand_token_variants(tok)
        var_sqls: List[str] = []
        for v in variants:
            like_v = f"%{v}%"
            if has_orig:
                var_sqls.append(f"({norm_meta} LIKE ? OR original_content LIKE ?)")
                params.extend([like_v, like_v])
            else:
                var_sqls.append(f"({norm_meta} LIKE ?)")
                params.append(like_v)
        if var_sqls:
            token_sqls.append("(" + " OR ".join(var_sqls) + ")")

    return " AND ".join(token_sqls), params


def search_matched_map_plans(query: str, limit: int = 12) -> List[Dict[str, Any]]:
    """
    이슈보기에서 사업명·도로명·철도명·IC명을 검색했을 때,
    지도보기 DB(road_project_segments, highway_ic_locations, subways)에 등록된 확정/예정 노선을 함께 매칭 반환합니다.
    """
    q = str(query or "").strip()
    if not q or len(_norm_q(q)) < 2:
        return []

    tokens = [t for t in re.split(r"\s+", q) if t.strip()]
    token_var_sets = [_expand_token_variants(t) for t in tokens]
    if not token_var_sets:
        return []

    def _matches(hay: str) -> bool:
        nh = _norm_q(hay)
        return all(any(v in nh for v in vset) for vset in token_var_sets)

    results: List[Dict[str, Any]] = []
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # 1) 고속·광역도로 사업노선 (road_project_segments)
    try:
        rows = cur.execute(
            "SELECT id, project_name, road_name, section_name, road_type, stage, target_year, summary, points_json "
            "FROM road_project_segments ORDER BY CASE WHEN road_type IN ('예정','확장예정') THEN 0 ELSE 1 END, id"
        ).fetchall()
        for r in rows:
            hay = f"{r['project_name']} {r['road_name']} {r['section_name']} {r['stage']} {r['summary']}"
            if not _matches(hay):
                continue
            pts = []
            try:
                pts = json.loads(r["points_json"] or "[]")
            except Exception:
                pts = []
            mid = pts[len(pts) // 2] if pts else {}
            results.append({
                "kind": "road_project",
                "badge": "🛣️ 고속·광역도로" + (f" ({r['road_type']})" if r["road_type"] else ""),
                "name": r["road_name"] or r["project_name"],
                "project_name": r["project_name"] or "",
                "section": r["section_name"] or "",
                "stage": r["stage"] or "",
                "target_year": r["target_year"] or "",
                "summary": r["summary"] or "",
                "lat": float(mid.get("lat")) if mid.get("lat") is not None else None,
                "lng": float(mid.get("lng")) if mid.get("lng") is not None else None,
            })
            if len(results) >= limit:
                break
    except Exception:
        pass

    # 2) 고속·예정도로 IC (highway_ic_locations)
    if len(results) < limit:
        try:
            rows = cur.execute(
                "SELECT id, ic_name, tentative_name, road_name, ic_type, stage_detail, dong_name, completion_year, lat, lng, notes "
                "FROM highway_ic_locations ORDER BY CASE WHEN ic_type='예정' THEN 0 ELSE 1 END, id"
            ).fetchall()
            for r in rows:
                hay = f"{r['ic_name']} {r['tentative_name']} {r['road_name']} {r['dong_name']} {r['notes']}"
                if not _matches(hay):
                    continue
                results.append({
                    "kind": "highway_ic",
                    "badge": f"🚧 {'예정IC' if r['ic_type'] == '예정' else '기존IC'}",
                    "name": f"{r['ic_name']} ({r['road_name']})",
                    "project_name": r["road_name"] or "",
                    "section": r["dong_name"] or "",
                    "stage": r["stage_detail"] or "",
                    "target_year": r["completion_year"] or "",
                    "summary": r["notes"] or "",
                    "lat": float(r["lat"]) if r["lat"] is not None else None,
                    "lng": float(r["lng"]) if r["lng"] is not None else None,
                })
                if len(results) >= limit:
                    break
        except Exception:
            pass

    # 3) 철도·지하철 노선 (subways)
    if len(results) < limit:
        try:
            rows = cur.execute(
                "SELECT line, name, status, AVG(lat) AS lat, AVG(lng) AS lng, COUNT(*) AS cnt "
                "FROM subways GROUP BY line, status"
            ).fetchall()
            for r in rows:
                hay = f"{r['line']} {r['name']} {r['status']}"
                if not _matches(hay):
                    continue
                results.append({
                    "kind": "subway",
                    "badge": f"🚆 철도노선 ({r['status'] or '예정/운영'})",
                    "name": r["line"] or "",
                    "project_name": r["line"] or "",
                    "section": f"등록 역사 {r['cnt']}개소",
                    "stage": r["status"] or "",
                    "target_year": "",
                    "summary": f"{r['line']} 노선 · 지도보기 철도 레이어에서 확인",
                    "lat": float(r["lat"]) if r["lat"] is not None else None,
                    "lng": float(r["lng"]) if r["lng"] is not None else None,
                })
                if len(results) >= limit:
                    break
        except Exception:
            pass

    conn.close()
    return results[:limit]


_PRESS_SQL = "(source LIKE '%보도자료%' OR COALESCE(dedup_key, '') LIKE 'PRESS::%')"
_NOT_PRESS_SQL = "(source NOT LIKE '%보도자료%' AND COALESCE(dedup_key, '') NOT LIKE 'PRESS::%')"
_G2B_SQL = "source LIKE '%나라장터%'"
_EIASS_SQL = "(source LIKE '%EIASS%' OR source LIKE '%환경영향평가%')"
_MOLIT_SQL = (
    f"({_NOT_PRESS_SQL} AND ("
    "source LIKE '국토부%' OR source LIKE '%국토교통부%' OR source LIKE '%제5차 철도망%' "
    "OR source LIKE '%국토부 · 도로망%' OR source LIKE '%국가상위계획%' "
    "OR COALESCE(dedup_key, '') LIKE 'RAIL_PLAN::%' "
    "OR COALESCE(dedup_key, '') LIKE 'ROAD_PLAN::%' "
    "OR COALESCE(dedup_key, '') LIKE 'MASTER_PLAN::%'))"
)
_KDI_SQL = "source LIKE '%KDI%'"
_LOCAL_SQL = (
    f"({_NOT_PRESS_SQL} AND ("
    "source LIKE '%서울특별시%' OR source LIKE '%서울시%' OR source LIKE '%인천광역시%' "
    "OR source LIKE '%경기도%' OR source LIKE '%구청%' OR source LIKE '%시청%' "
    "OR source LIKE '%정비사업%' OR source LIKE '%정비구역%'))"
)
_CORP_LH_SQL = (
    f"({_NOT_PRESS_SQL} AND ("
    "source LIKE '%LH%' OR source LIKE '%한국토지주택공사%' "
    "OR agency LIKE '%한국토지주택공사%' OR agency LIKE '%LH%'))"
)
_CORP_SH_SQL = (
    f"({_NOT_PRESS_SQL} AND ("
    "source LIKE '%SH%' OR source LIKE '%서울주택도시%' OR agency LIKE '%서울주택도시%'))"
)
_CORP_GH_SQL = (
    f"({_NOT_PRESS_SQL} AND ("
    "source LIKE '%GH%' OR source LIKE '%경기주택도시%' OR agency LIKE '%경기주택도시%'))"
)
_CORP_IH_SQL = (
    f"({_NOT_PRESS_SQL} AND ("
    "source LIKE '%인천도시공사%' OR source LIKE '%iH%' OR agency LIKE '%인천도시공사%'))"
)
_CORP_REB_SQL = (
    f"({_NOT_PRESS_SQL} AND ("
    "source LIKE '%한국부동산원%' OR source LIKE '%청약홈%' "
    "OR agency LIKE '%한국부동산원%' OR agency LIKE '%청약홈%'))"
)
_CORP_HUG_SQL = (
    f"({_NOT_PRESS_SQL} AND ("
    "source LIKE '%HUG%' OR source LIKE '%주택도시보증공사%' "
    "OR agency LIKE '%주택도시보증공사%' OR agency LIKE '%HUG%'))"
)
_CORP_ETC_SQL = (
    f"({_NOT_PRESS_SQL} AND ("
    "agency LIKE '%산업단지공단%' OR agency LIKE '%도시공사%' OR agency LIKE '%개발공사%' "
    "OR agency LIKE '%국가철도공단%' OR agency LIKE '%한국도로공사%' OR agency LIKE '%한국수자원공사%') "
    "AND NOT (agency LIKE '%한국토지주택공사%' OR agency LIKE '%서울주택도시%' "
    "OR agency LIKE '%경기주택도시%' OR agency LIKE '%인천도시공사%'))"
)
_PUBLIC_CORP_SQL = (
    f"({_NOT_PRESS_SQL} AND ("
    "source LIKE '공공기관%' OR COALESCE(dedup_key, '') LIKE 'PUBCORP::%' "
    f"OR {_CORP_LH_SQL} OR {_CORP_SH_SQL} OR {_CORP_GH_SQL} OR {_CORP_IH_SQL} "
    f"OR {_CORP_REB_SQL} OR {_CORP_HUG_SQL} OR {_CORP_ETC_SQL}))"
)


def _apply_source_filter_clause(clauses: List[str], params: List[Any], source_filter: Optional[str]) -> None:
    if not source_filter or not source_filter.strip() or source_filter.strip() == "all":
        return
    sf = source_filter.strip()
    if sf == "official":
        clauses.append(_NOT_PRESS_SQL)
    elif sf == "g2b":
        clauses.append(_G2B_SQL)
    elif sf == "kdi":
        clauses.append(_KDI_SQL)
    elif sf == "molit":
        clauses.append(_MOLIT_SQL)
    elif sf == "rail_plan":
        clauses.append("source LIKE '%제5차 철도망%'")
    elif sf == "road_plan":
        clauses.append("source LIKE '%국토부 · 도로망%'")
    elif sf == "master_plan":
        clauses.append("(source LIKE '%국가상위계획%' OR COALESCE(dedup_key, '') LIKE 'MASTER_PLAN::%')")
    elif sf == "press":
        clauses.append(_PRESS_SQL)
    elif sf == "local":
        clauses.append(_LOCAL_SQL)
    elif sf == "public_corp":
        clauses.append(_PUBLIC_CORP_SQL)
    elif sf == "corp_lh":
        clauses.append(_CORP_LH_SQL)
    elif sf == "corp_sh":
        clauses.append(_CORP_SH_SQL)
    elif sf == "corp_gh":
        clauses.append(_CORP_GH_SQL)
    elif sf == "corp_ih":
        clauses.append(_CORP_IH_SQL)
    elif sf == "corp_reb":
        clauses.append(_CORP_REB_SQL)
    elif sf == "corp_hug":
        clauses.append(_CORP_HUG_SQL)
    elif sf == "corp_etc":
        clauses.append(_CORP_ETC_SQL)
    elif sf == "eiass_all":
        clauses.append(_EIASS_SQL)
    elif sf == "환경영향평가":
        clauses.append("(source LIKE '%· 환경영향평가%' OR source LIKE '%협의결과%')")
    else:
        clauses.append("source LIKE ?")
        params.append(f"%{sf}%")


def get_all_issues(
    region: Optional[str] = None,
    category: Optional[str] = None,
    stage: Optional[str] = None,
    sort_by: str = "review_desc",
    keyword: Optional[str] = None,
    source_filter: Optional[str] = None,
    star5_only: bool = False,
    min_stars: Optional[int] = None,
    limit: int = 0,
    offset: int = 0,
    map_domain: Optional[str] = None,
    period: Optional[str] = "all",
    core_only: bool = False,
    process_track: Optional[str] = None,
    process_step: Optional[int] = None,
) -> List[Dict[str, Any]]:
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA busy_timeout=60000;")
    _ensure_issues_schema_once(conn)
    cur = conn.cursor()

    cur.execute("SELECT COUNT(*) FROM detected_issues WHERE is_real = 1")
    real_cnt = cur.fetchone()[0]
    if real_cnt == 0:
        conn.close()
        try:
            run_full_early_detection_crawl(purge_dummies=True, include_eiass_full=False)
        except Exception as e:
            logger.error(f"Auto initial crawl failed: {e}")
        conn = sqlite3.connect(DB_PATH, timeout=60)
        conn.execute("PRAGMA busy_timeout=60000;")
        _ensure_issues_schema_once(conn)
        cur = conn.cursor()

    clauses = ["is_real = 1", "dedup_key IS NOT NULL", "dedup_key != ''"]
    params: List[Any] = []

    search_cols = ["region", "title", "description", "keywords", "agency", "notice_no", "original_content"]
    is_pure_region = False
    if region and region.strip():
        r_sql, r_params, is_pure_region = _build_region_search_clause(region.strip(), search_cols)
        if r_sql:
            clauses.append(r_sql)
            params.extend(r_params)

    has_non_region_query = bool((keyword and keyword.strip()) or (region and region.strip() and not is_pure_region))
    is_press_source = bool(source_filter and source_filter.strip() == "press")

    if map_domain and map_domain.strip() and map_domain.strip() != "all":
        clauses.append("map_domain = ?")
        params.append(map_domain.strip().upper())
    elif core_only and not has_non_region_query and not is_press_source:
        clauses.append("map_domain IN ('ROAD', 'RAIL', 'REDEV', 'INDUSTRIAL', 'PUBLIC_HOUSING', 'URBAN_DEV')")

    _apply_period_clause(clauses, params, period)

    if category and category.strip() and category.strip() != "all":
        clauses.append("category = ?")
        params.append(category.strip())

    if stage and stage.strip() and stage.strip() != "all":
        clauses.append("stage = ?")
        params.append(stage.strip())

    if process_track and process_track.strip() and process_track.strip().upper() in ("SOC", "REDEV", "HOUSING", "INDUSTRIAL"):
        clauses.append("process_track = ?")
        params.append(process_track.strip().upper())
        if process_step is not None and 1 <= int(process_step) <= 7:
            clauses.append("process_step = ?")
            params.append(int(process_step))
    elif process_step is not None and 1 <= int(process_step) <= 7:
        clauses.append("process_step = ?")
        params.append(int(process_step))

    _apply_source_filter_clause(clauses, params, source_filter)

    if star5_only:
        clauses.append("importance_stars >= 5")
    elif min_stars is not None and 1 <= int(min_stars) <= 5:
        clauses.append("importance_stars >= ?")
        params.append(int(min_stars))

    if keyword and keyword.strip():
        k_sql, k_params = _build_smart_search_clause(keyword.strip(), search_cols)
        if k_sql:
            clauses.append(k_sql)
            params.extend(k_params)

    # SQL 레벨 정렬 (1만 건 이상에서도 초고속 응답)
    mode = (sort_by or "review_desc").strip().lower()
    today_str = datetime.now().strftime("%Y-%m-%d")
    if mode in ("completion_asc", "completion", "deadline"):
        order_sql = f"CASE WHEN completion_date >= '{today_str}' THEN 0 ELSE 1 END ASC, CASE WHEN completion_date >= '{today_str}' THEN completion_date ELSE '' END ASC, completion_date DESC, importance_score DESC"
    elif mode in ("review_desc", "recent", "date"):
        order_sql = "COALESCE(review_date, scanned_date) DESC, importance_score DESC, id DESC"
    else:
        order_sql = "importance_score DESC, importance_stars DESC, COALESCE(review_date, scanned_date) DESC, id DESC"

    where_sql = " AND ".join(clauses)
    sql = f"""
        SELECT id, title, source, scanned_date, keywords, status_label, description, url,
               region, category, importance_stars, latitude, longitude, stage,
               review_date, completion_date, completion_type, importance_score,
               agency, notice_no, attachments_json, map_domain,
               substr(COALESCE(original_content, ''), 1, 320) AS original_content
        FROM detected_issues
        WHERE {where_sql}
        ORDER BY {order_sql}
    """
    if limit and limit > 0:
        sql += f" LIMIT {int(limit)} OFFSET {max(0, int(offset))}"

    cur.execute(sql, tuple(params))
    rows = cur.fetchall()
    cols = [c[0] for c in cur.description]
    conn.close()

    items = [_enrich_issue_row(dict(zip(cols, row))) for row in rows]
    return items


def get_issues_summary_counts(
    region: Optional[str] = None,
    keyword: Optional[str] = None,
    source_filter: Optional[str] = None,
    period: Optional[str] = "all",
    core_only: bool = False,
    map_domain: Optional[str] = None,
) -> Dict[str, Any]:
    """1만 건 이상 DB에서도 10ms 내에 전체 KPI·6대 지도연동 도메인·신규(7일)·단계별·출처별 건수 집계"""
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA busy_timeout=60000;")
    _ensure_issues_schema_once(conn)
    cur = conn.cursor()

    clauses = ["is_real = 1", "dedup_key IS NOT NULL", "dedup_key != ''"]
    params: List[Any] = []
    _apply_period_clause(clauses, params, period)
    search_cols = ["region", "title", "description", "keywords", "agency", "notice_no", "original_content"]
    is_pure_region = False
    if region and region.strip():
        r_sql, r_params, is_pure_region = _build_region_search_clause(region.strip(), search_cols)
        if r_sql:
            clauses.append(r_sql)
            params.extend(r_params)
    if keyword and keyword.strip():
        k_sql, k_params = _build_smart_search_clause(keyword.strip(), search_cols)
        if k_sql:
            clauses.append(k_sql)
            params.extend(k_params)
    dom_clean = (map_domain or "").strip().upper()
    has_valid_domain = dom_clean in ("ROAD", "RAIL", "REDEV", "INDUSTRIAL", "PUBLIC_HOUSING", "URBAN_DEV")

    # 검색어·지역·기간·선택테마를 반영한 기관별 건수 집계용 조건 (탑다운 Step 1 테마 선택 시 Step 2 출처 건수 즉시 갱신)
    src_base_clauses = ["is_real = 1", "dedup_key IS NOT NULL", "dedup_key != ''"]
    src_base_params: List[Any] = []
    _apply_period_clause(src_base_clauses, src_base_params, period)
    if region and region.strip():
        r_sql2, r_params2, _ = _build_region_search_clause(region.strip(), search_cols)
        if r_sql2:
            src_base_clauses.append(r_sql2)
            src_base_params.extend(r_params2)
    if keyword and keyword.strip():
        k_sql2, k_params2 = _build_smart_search_clause(keyword.strip(), search_cols)
        if k_sql2:
            src_base_clauses.append(k_sql2)
            src_base_params.extend(k_params2)
    if has_valid_domain:
        src_base_clauses.append("map_domain = ?")
        src_base_params.append(dom_clean)
    elif core_only:
        src_base_clauses.append("map_domain IN ('ROAD', 'RAIL', 'REDEV', 'INDUSTRIAL', 'PUBLIC_HOUSING', 'URBAN_DEV')")
    src_where_sql = " AND ".join(src_base_clauses)

    # 6대 테마 카드 자체 건수는 출처 무관(또는 검색어·지역·기간 반영)으로 전체 6대 테마 비교 유지
    domain_card_clauses = list(clauses)
    domain_card_params = list(params)
    _apply_source_filter_clause(clauses, params, source_filter)

    has_non_region_query = bool((keyword and keyword.strip()) or (region and region.strip() and not is_pure_region))
    is_press_source = bool(source_filter and source_filter.strip() == "press")
    base_where = " AND ".join(domain_card_clauses)
    core_clauses = list(clauses)
    core_params = list(params)
    if has_valid_domain:
        core_clauses.append("map_domain = ?")
        core_params.append(dom_clean)
    elif core_only and not has_non_region_query and not is_press_source:
        core_clauses.append("map_domain IN ('ROAD', 'RAIL', 'REDEV', 'INDUSTRIAL', 'PUBLIC_HOUSING', 'URBAN_DEV')")
    where_sql = " AND ".join(core_clauses)

    today_str = datetime.now().strftime("%Y-%m-%d")
    d7_str = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    d30_str = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")

    cur.execute(
        f"""
        SELECT
            COUNT(*),
            SUM(CASE WHEN importance_stars >= 5 THEN 1 ELSE 0 END),
            SUM(CASE WHEN completion_date >= ? AND completion_date <= ? THEN 1 ELSE 0 END),
            SUM(CASE WHEN map_domain IN ('RAIL', 'ROAD') THEN 1 ELSE 0 END),
            SUM(CASE WHEN map_domain = 'REDEV' THEN 1 ELSE 0 END),
            SUM(CASE WHEN COALESCE(review_date, scanned_date) >= ? THEN 1 ELSE 0 END),
            SUM(CASE WHEN importance_stars = 4 THEN 1 ELSE 0 END),
            SUM(CASE WHEN importance_stars = 3 THEN 1 ELSE 0 END),
            SUM(CASE WHEN importance_stars = 2 THEN 1 ELSE 0 END),
            SUM(CASE WHEN importance_stars <= 1 THEN 1 ELSE 0 END)
        FROM detected_issues WHERE {where_sql}
        """,
        tuple([today_str, d30_str, d7_str] + core_params),
    )
    r = cur.fetchone() or (0, 0, 0, 0, 0, 0, 0, 0, 0, 0)

    # 6대 지도연동 도메인별 전체 및 최근 7일 신규 건수 집계
    cur.execute(
        f"""
        SELECT
            COALESCE(map_domain, 'OTHER'),
            COUNT(*),
            SUM(CASE WHEN COALESCE(review_date, scanned_date) >= ? THEN 1 ELSE 0 END)
        FROM detected_issues WHERE {base_where}
        GROUP BY COALESCE(map_domain, 'OTHER')
        """,
        tuple([d7_str] + domain_card_params),
    )
    map_domain_counts: Dict[str, Dict[str, int]] = {
        k: {"total": 0, "new_7d": 0}
        for k in ["ROAD", "RAIL", "REDEV", "INDUSTRIAL", "PUBLIC_HOUSING", "URBAN_DEV", "OTHER"]
    }
    for d_code, d_tot, d_new in cur.fetchall():
        key = d_code if d_code in map_domain_counts else "OTHER"
        map_domain_counts[key] = {"total": int(d_tot or 0), "new_7d": int(d_new or 0)}

    core_total = sum(
        map_domain_counts[k]["total"]
        for k in ["ROAD", "RAIL", "REDEV", "INDUSTRIAL", "PUBLIC_HOUSING", "URBAN_DEV"]
    )
    core_new_7d = sum(
        map_domain_counts[k]["new_7d"]
        for k in ["ROAD", "RAIL", "REDEV", "INDUSTRIAL", "PUBLIC_HOUSING", "URBAN_DEV"]
    )

    cur.execute(f"SELECT stage, COUNT(*) FROM detected_issues WHERE {where_sql} GROUP BY stage", tuple(core_params))
    st_map = {row[0]: row[1] for row in cur.fetchall() if row[0]}

    # 4대 개발유형(SOC/REDEV/HOUSING/INDUSTRIAL) × 7단계별 실시간 건수 집계
    process_counts: Dict[str, Dict[str, int]] = {
        tk: {"total": 0, "1": 0, "2": 0, "3": 0, "4": 0, "5": 0, "6": 0, "7": 0}
        for tk in ("SOC", "REDEV", "HOUSING", "INDUSTRIAL")
    }
    cur.execute(
        f"SELECT process_track, process_step, COUNT(*) FROM detected_issues WHERE {where_sql} AND process_track IS NOT NULL AND process_step IS NOT NULL GROUP BY process_track, process_step",
        tuple(core_params),
    )
    for pt, ps, pcnt in cur.fetchall():
        pt_u = str(pt or "").upper()
        ps_s = str(int(ps)) if ps is not None else ""
        if pt_u in process_counts and ps_s in process_counts[pt_u]:
            process_counts[pt_u][ps_s] = int(pcnt or 0)
            process_counts[pt_u]["total"] += int(pcnt or 0)

    cur.execute(f"SELECT category, COUNT(*) FROM detected_issues WHERE {where_sql} GROUP BY category", tuple(core_params))
    cat_map = {row[0]: row[1] for row in cur.fetchall() if row[0]}

    cur.execute(
        f"""
        SELECT
            SUM(CASE WHEN {_NOT_PRESS_SQL} THEN 1 ELSE 0 END),
            SUM(CASE WHEN {_G2B_SQL} THEN 1 ELSE 0 END),
            SUM(CASE WHEN {_EIASS_SQL} THEN 1 ELSE 0 END),
            SUM(CASE WHEN source LIKE '%전략환경영향평가%' THEN 1 ELSE 0 END),
            SUM(CASE WHEN source LIKE '%소규모환경영향평가%' THEN 1 ELSE 0 END),
            SUM(CASE WHEN source LIKE '%· 환경영향평가%' OR source LIKE '%협의결과%' THEN 1 ELSE 0 END),
            SUM(CASE WHEN source LIKE '%사후환경영향조사%' THEN 1 ELSE 0 END),
            SUM(CASE WHEN source LIKE '%사전환경성검토%' THEN 1 ELSE 0 END),
            SUM(CASE WHEN source LIKE '%기후변화영향평가%' THEN 1 ELSE 0 END),
            SUM(CASE WHEN {_MOLIT_SQL} THEN 1 ELSE 0 END),
            SUM(CASE WHEN source LIKE '%제5차 철도망%' THEN 1 ELSE 0 END),
            SUM(CASE WHEN source LIKE '%국토부 · 도로망%' THEN 1 ELSE 0 END),
            SUM(CASE WHEN source LIKE '%국가상위계획%' OR COALESCE(dedup_key, '') LIKE 'MASTER_PLAN::%' THEN 1 ELSE 0 END),
            SUM(CASE WHEN {_KDI_SQL} THEN 1 ELSE 0 END),
            SUM(CASE WHEN {_LOCAL_SQL} THEN 1 ELSE 0 END),
            SUM(CASE WHEN {_PRESS_SQL} THEN 1 ELSE 0 END),
            SUM(CASE WHEN {_PUBLIC_CORP_SQL} THEN 1 ELSE 0 END),
            SUM(CASE WHEN {_CORP_LH_SQL} THEN 1 ELSE 0 END),
            SUM(CASE WHEN {_CORP_SH_SQL} THEN 1 ELSE 0 END),
            SUM(CASE WHEN {_CORP_GH_SQL} THEN 1 ELSE 0 END),
            SUM(CASE WHEN {_CORP_IH_SQL} THEN 1 ELSE 0 END),
            SUM(CASE WHEN {_CORP_REB_SQL} THEN 1 ELSE 0 END),
            SUM(CASE WHEN {_CORP_HUG_SQL} THEN 1 ELSE 0 END),
            SUM(CASE WHEN {_CORP_ETC_SQL} THEN 1 ELSE 0 END)
        FROM detected_issues WHERE {src_where_sql}
        """,
        tuple(src_base_params),
    )
    sr = cur.fetchone() or (0,) * 24

    # Step 3 핵심지역 빠른 선택 칩용: 현재 [테마 × 출처 × 기간] 내 상위 12개 지역 집계
    reg_clauses = ["is_real = 1", "dedup_key IS NOT NULL", "dedup_key != ''", "region IS NOT NULL", "TRIM(region) != ''", "TRIM(region) NOT IN ('전국', '미상', '-')"]
    reg_params: List[Any] = []
    _apply_period_clause(reg_clauses, reg_params, period)
    if keyword and keyword.strip():
        k_sql3, k_params3 = _build_smart_search_clause(keyword.strip(), search_cols)
        if k_sql3:
            reg_clauses.append(k_sql3)
            reg_params.extend(k_params3)
    _apply_source_filter_clause(reg_clauses, reg_params, source_filter)
    if has_valid_domain:
        reg_clauses.append("map_domain = ?")
        reg_params.append(dom_clean)
    elif core_only and not is_press_source:
        reg_clauses.append("map_domain IN ('ROAD', 'RAIL', 'REDEV', 'INDUSTRIAL', 'PUBLIC_HOUSING', 'URBAN_DEV')")
    cur.execute(
        f"SELECT TRIM(region) AS rg, COUNT(*) AS cnt FROM detected_issues WHERE {' AND '.join(reg_clauses)} GROUP BY TRIM(region) ORDER BY cnt DESC LIMIT 12",
        tuple(reg_params),
    )
    top_regions = [{"region": row[0], "count": int(row[1] or 0)} for row in cur.fetchall() if row[0]]
    conn.close()

    return {
        "total": int(r[0] or 0),
        "core_total": int(core_total),
        "core_new_7d": int(core_new_7d),
        "new_7d": int(r[5] or 0),
        "star5": int(r[1] or 0),
        "star4plus": int((r[1] or 0) + (r[6] or 0)),
        "star_counts": {
            "5": int(r[1] or 0),
            "4": int(r[6] or 0),
            "3": int(r[7] or 0),
            "2": int(r[8] or 0),
            "1": int(r[9] or 0),
        },
        "urgent30": int(r[2] or 0),
        "transit": int(r[3] or 0),
        "redev": int(r[4] or 0),
        "map_domains": map_domain_counts,
        "process_counts": process_counts,
        "stages": st_map,
        "categories": cat_map,
        "sources": {
            "official": int(sr[0] or 0),
            "g2b": int(sr[1] or 0),
            "eiass_all": int(sr[2] or 0),
            "전략환경영향평가": int(sr[3] or 0),
            "소규모환경영향평가": int(sr[4] or 0),
            "환경영향평가": int(sr[5] or 0),
            "사후환경영향조사": int(sr[6] or 0),
            "사전환경성검토": int(sr[7] or 0),
            "기후변화영향평가": int(sr[8] or 0),
            "molit": int(sr[9] or 0),
            "rail_plan": int(sr[10] or 0),
            "road_plan": int(sr[11] or 0),
            "master_plan": int(sr[12] or 0),
            "kdi": int(sr[13] or 0),
            "local": int(sr[14] or 0),
            "press": int(sr[15] or 0),
            "public_corp": int(sr[16] or 0),
            "corp_lh": int(sr[17] or 0),
            "corp_sh": int(sr[18] or 0),
            "corp_gh": int(sr[19] or 0),
            "corp_ih": int(sr[20] or 0),
            "corp_reb": int(sr[21] or 0),
            "corp_hug": int(sr[22] or 0),
            "corp_etc": int(sr[23] or 0),
        },
        "top_regions": top_regions,
    }


def analyze_issue_attachments(issue_id: int) -> Dict[str, Any]:
    """
    이슈의 공식 원문과 첨부파일(PDF/HWP/HWPX)을 자동 수집·파싱하여
    정확한 지정지역·예정역사·도로 나들목(IC)·확정 도면 PDF·지도 반영 후보(좌표 포함)를 반환합니다.
    """
    orig = get_issue_original(issue_id, refresh=True)
    if orig.get("status") != "success":
        return orig

    orig_data = orig.get("data") or orig
    title = orig_data.get("title") or ""
    url = orig_data.get("url") or ""
    orig_text = orig_data.get("original_content") or orig_data.get("description") or ""
    attachments = orig_data.get("attachments") or []

    confirmer = DevPlanPDFConfirmer(score_threshold=55)
    analyzed_files = []
    primary_result = None

    # 첨부파일 중 PDF / HWP / HWPX 우선 다운로드 및 분석 시도
    doc_atts = []
    for att in attachments:
        a_url = str(att.get("url") or "").strip()
        a_name = str(att.get("name") or "").strip()
        if not a_url or not a_url.startswith(("http://", "https://")):
            continue
        low = f"{a_name} {a_url}".lower()
        if any(ext in low for ext in (".pdf", ".hwp", ".hwpx", "download", "file")):
            doc_atts.append((a_name, a_url))

    for a_name, a_url in doc_atts[:3]:
        try:
            data, fname = download_attachment_bytes(a_url, referer=url, timeout=18)
            ext = os.path.splitext(fname)[1].lower()
            if ext in (".pdf", ".hwp", ".hwpx") and len(data) >= 512:
                res = confirmer.analyze_file_bytes(data, fname or a_name or "attachment.pdf", title_hint=title, source_url=url)
                analyzed_files.append({
                    "name": a_name or fname,
                    "url": a_url,
                    "file_type": res.get("file_type"),
                    "confirmed_pdf_url": res.get("confirmed_pdf_url"),
                    "extracted_page_count": res.get("extracted_page_count", 0),
                })
                if primary_result is None:
                    primary_result = res
        except Exception as e:
            logger.warning(f"Attachment auto-analyze failed ({a_url}): {e}")
            analyzed_files.append({"name": a_name, "url": a_url, "error": str(e)[:120]})

    if primary_result is None:
        primary_result = confirmer.analyze_text_only(title, f"{orig_data.get('region') or ''}\n{orig_text}", source_url=url)
        primary_result["attachment_note"] = (
            "공식 포털에 직접 다운로드 가능한 HWP/PDF 링크가 없거나 로그인이 필요하여 공고 원문 텍스트를 정밀 분석했습니다. "
            "원본 사이트에서 HWP/PDF를 내려받아 상단 '📎 HWP·PDF 도면 분석기'에 올리시면 노선도·지구지정계 확정 PDF까지 추출할 수 있습니다."
        )

    primary_result["issue_id"] = issue_id
    primary_result["title"] = title
    primary_result["source"] = orig_data.get("source")
    primary_result["url"] = url
    primary_result["attachments"] = attachments
    primary_result["analyzed_files"] = analyzed_files
    if orig_data.get("process_info"):
        primary_result["process_info"] = orig_data["process_info"]
    return primary_result


def scan_region_issues(
    region_name: str,
    category: Optional[str] = None,
    stage: Optional[str] = None,
    sort_by: str = "importance",
) -> List[Dict[str, Any]]:
    return get_all_issues(region=region_name, category=category, stage=stage, sort_by=sort_by)


def get_issue_original(issue_id: int, refresh: bool = False) -> Dict[str, Any]:
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA busy_timeout=60000;")
    ensure_detected_issues_schema(conn)
    cur = conn.cursor()
    cur.execute("SELECT * FROM detected_issues WHERE id = ?", (issue_id,))
    row = cur.fetchone()
    if not row:
        conn.close()
        return {"status": "error", "message": "해당 이슈 공고를 찾을 수 없습니다."}
    cols = [c[0] for c in cur.description]
    item = dict(zip(cols, row))

    orig_text = (item.get("original_content") or "").strip()
    atts = []
    try:
        atts = json.loads(item.get("attachments_json") or "[]")
    except Exception:
        atts = []

    fetched_live = False
    needs_live = refresh or len(orig_text) < 280 or (
        "eiass.go.kr/biz/base/info/" in (item.get("url") or "") and "[상세 원문]" not in orig_text
    )
    if needs_live:
        live_text, live_atts = fetch_live_original_content(item.get("url") or "", item.get("source") or "")
        if live_text and len(live_text) > 60:
            if "[상세 원문]" not in orig_text and len(orig_text) > 30:
                orig_text = f"{orig_text}\n\n[상세 원문]\n{live_text}"
            else:
                orig_text = live_text
            if live_atts:
                atts = live_atts
            cur.execute(
                "UPDATE detected_issues SET original_content = ?, attachments_json = ?, updated_at = ? WHERE id = ?",
                (orig_text, json.dumps(atts, ensure_ascii=False), datetime.now().strftime("%Y-%m-%d %H:%M:%S"), issue_id),
            )
            conn.commit()
            fetched_live = True

    conn.close()
    dd = _compute_dday_info(item.get("completion_date"))
    stage = item.get("stage") or "3단계_입안열람"
    mdom = item.get("map_domain") or classify_6_domain(
        item.get("title") or "",
        f"{item.get('description') or ''} {(orig_text or '')[:1500]}",
        item.get("agency") or "",
    )
    proc_info = classify_process_step(
        map_domain=mdom,
        category=item.get("category") or "",
        title=item.get("title") or "",
        description=item.get("description") or "",
        source=item.get("source") or "",
        stage=stage,
        original_excerpt=(orig_text or "")[:2000],
    )
    return {
        "status": "success",
        "data": {
            "id": item["id"],
            "title": item.get("title"),
            "source": item.get("source"),
            "agency": item.get("agency") or item.get("source"),
            "notice_no": item.get("notice_no") or "-",
            "category": item.get("category"),
            "map_domain": mdom,
            "map_domain_label": MAP_DOMAIN_LABELS.get(mdom, "기타 환경·시설"),
            "stage": stage,
            "stage_label": STAGE_META.get(stage, {}).get("label", stage),
            "stage_lead": STAGE_META.get(stage, {}).get("lead", ""),
            "process_info": proc_info,
            "region": item.get("region"),
            "review_date": item.get("review_date") or item.get("scanned_date"),
            "completion_date": item.get("completion_date"),
            "completion_type": item.get("completion_type") or "단계예상일",
            "dday_label": dd["dday_label"],
            "importance_score": item.get("importance_score") or 70,
            "importance_stars": item.get("importance_stars") or 3,
            "url": item.get("url"),
            "description": item.get("description"),
            "original_content": orig_text or "공고 원문이 아직 수집되지 않았습니다. 상단 [공식 원본 사이트 열기] 버튼을 눌러 확인해 주세요.",
            "attachments": atts,
            "fetched_live": fetched_live,
        },
    }


def build_issues_analytics(
    region: Optional[str] = None,
    category: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> Dict[str, Any]:
    """
    주제별·일자별 종합 분석자료 + 특화 분석 2종 생성:
    1) 도로·철도 노선계획 수립 시 분석자료 (transit_route_analysis)
    2) 재개발·재건축 지역 지정 시 분석자료 (redevelopment_zone_analysis)
    3) 주제별·일자별 종합 마스터 브리핑 (category_matrix + timeline + upcoming_completions)
    """
    items = get_all_issues(region=region, category=category, sort_by="importance")

    if date_from:
        items = [x for x in items if (x.get("review_date") or "") >= date_from]
    if date_to:
        items = [x for x in items if (x.get("review_date") or "") <= date_to]

    # 1) 주제별 집계
    cat_counts = {c: 0 for c in VALID_CATEGORIES}
    by_category: Dict[str, List[Dict[str, Any]]] = {c: [] for c in VALID_CATEGORIES}
    for it in items:
        c = it.get("category") if it.get("category") in cat_counts else "도시계획·시설"
        cat_counts[c] += 1
        by_category[c].append(it)

    # 2) 4단계 파이프라인별 집계
    stage_counts = {k: 0 for k in STAGE_META.keys()}
    for it in items:
        st = it.get("stage") if it.get("stage") in stage_counts else "3단계_입안열람"
        stage_counts[st] += 1

    # 3) 주제 × 단계 교차 매트릭스
    matrix = []
    for cat in VALID_CATEGORIES:
        row = {"category": cat, "total": cat_counts[cat]}
        for st_key in STAGE_META.keys():
            row[st_key] = sum(1 for x in by_category[cat] if x.get("stage") == st_key)
        row["avg_score"] = round(
            sum(x.get("importance_score", 0) for x in by_category[cat]) / max(1, len(by_category[cat])), 1
        )
        row["urgent_count"] = sum(1 for x in by_category[cat] if x.get("is_urgent"))
        matrix.append(row)

    # 4) 일자별(검토일자 기준 최신 역순) 그룹핑
    date_map: Dict[str, List[Dict[str, Any]]] = {}
    for it in sorted(items, key=lambda x: (x.get("review_date") or "", x.get("importance_score", 0)), reverse=True):
        d = it.get("review_date") or "미상"
        date_map.setdefault(d, []).append({
            "id": it["id"],
            "title": it["title"],
            "category": it["category"],
            "stage": it["stage"],
            "stage_label": it["stage_label"],
            "region": it["region"],
            "source": it["source"],
            "agency": it.get("agency"),
            "review_date": it["review_date"],
            "completion_date": it["completion_date"],
            "completion_type": it["completion_type"],
            "dday_label": it["dday_label"],
            "importance_score": it["importance_score"],
            "importance_stars": it["importance_stars"],
            "url": it["url"],
        })
    timeline_by_date = [{"date": d, "count": len(arr), "items": arr} for d, arr in date_map.items()]

    # 5) 완료일자 임박 일정 Top 15
    upcoming = [
        x for x in _sort_issues(items, "completion_asc") if not x.get("is_past")
    ][:15]

    # 6) 특화 분석 1: 도로·철도 노선계획 수립 시 분석자료
    transit_items = [x for x in items if x.get("category") in ("철도·광역교통", "도로·IC")]
    transit_by_stage = {k: [] for k in STAGE_META.keys()}
    for x in transit_items:
        transit_by_stage.setdefault(x.get("stage", "2단계_타당성환경"), []).append(x)

    transit_route_analysis = {
        "total_count": len(transit_items),
        "rail_count": sum(1 for x in transit_items if x.get("category") == "철도·광역교통"),
        "road_count": sum(1 for x in transit_items if x.get("category") == "도로·IC"),
        "stage_breakdown": [
            {
                "stage": k,
                "label": STAGE_META[k]["label"],
                "lead": STAGE_META[k]["lead"],
                "count": len(transit_by_stage.get(k, [])),
                "action_guide": {
                    "1단계_구상발주": "타당성조사·기본구상 용역 발주 단계(고시 2~5년 전). 시·종점 및 대안 노선축 반경 1km 이내 저평가 토지·경공매 물건 선제 모니터링 시점.",
                    "2단계_타당성환경": "KDI 예비타당성조사(B/C·AHP) 및 EIASS 전략환경영향평가 초안공람 단계(고시 1~2년 전). 초안 공람 도면에서 역사·IC 예정지 및 노선 선형 대안(1안/2안) 비교 필수.",
                    "3단계_입안열람": "도시관리계획(도로·철도) 열람공고 및 주민설명회 단계(고시 3~6개월 전). 노선 선형 윤곽 확정, 접도구역·맹지 탈출 수혜 필지와 직접 편입(수용) 필지 구분 착수.",
                    "4단계_설계보상": "지형도면 고시·실시계획인가·실시설계·보상계획 공고 단계. 수용 편입 필지는 감정평가·대토보상/잔여지 매수청구 전략, 비편입 인접 필지는 역세권/IC 프리미엄 밸류업 전략 적용.",
                }[k],
                "items": transit_by_stage.get(k, [])[:8],
            }
            for k in STAGE_META.keys()
        ],
        "investment_checklist": [
            {
                "step": "① 노선 대안 및 시·종점 검증 (EIASS 초안·KDI 예타)",
                "detail": "전략환경영향평가 초안 공람서와 KDI 예비타당성조사 보고서 원문에서 노선 1안/2안, 신설 역사(정거장) 및 IC·JCT 접속 위치를 반드시 대조하십시오.",
            },
            {
                "step": "② 편입(수용) vs 비편입(접도·역세권) 필지 분리",
                "detail": "도로구역/철도부지에 직접 편입되는 필지는 표준지공시지가 기준 보상평가(사업인정고시일 기준)가 적용되며, 도로에 새로 접하게 되는 인접 맹지·준주거지는 시세 급등 수혜가 집중됩니다.",
            },
            {
                "step": "③ 공람마감일(완료일자) 전 의견서 및 경매 입찰 타이밍",
                "detail": "완료일자(공람마감) 직전까지는 시장에 전면 반영되지 않는 경우가 많아, 지형도면 고시 이전 경·공매 저평가 구간에서 선점 시 안전마진이 극대화됩니다.",
            },
            {
                "step": "④ 장기미집행·미불용지 교차 확인",
                "detail": "기존 도시계획도로 중 10년 이상 미집행 구간 또는 현황 도로 개인소유(미불용지)는 노선 확장·신설 고시 시 보상 우선순위로 전환될 가능성이 높습니다.",
            },
        ],
        "top_signals": transit_items[:12],
    }

    # 7) 특화 분석 2: 재개발·재건축 지역 지정 시 분석자료
    redev_items = [
        x for x in items
        if x.get("category") == "재개발·재건축"
        or (x.get("category") == "도시계획·시설" and any(k in (x.get("title") or "") for k in ["지구단위", "역세권 활성화", "특별계획구역", "정비"]))
    ]
    redev_by_stage = {k: [] for k in STAGE_META.keys()}
    for x in redev_items:
        redev_by_stage.setdefault(x.get("stage", "3단계_입안열람"), []).append(x)

    redevelopment_zone_analysis = {
        "total_count": len(redev_items),
        "pure_redev_count": sum(1 for x in redev_items if x.get("category") == "재개발·재건축"),
        "district_plan_count": sum(1 for x in redev_items if x.get("category") != "재개발·재건축"),
        "stage_breakdown": [
            {
                "stage": k,
                "label": STAGE_META[k]["label"],
                "lead": STAGE_META[k]["lead"],
                "count": len(redev_by_stage.get(k, [])),
                "action_guide": {
                    "1단계_구상발주": "정비계획 수립 용역·기본계획 타당성 발주 단계. 권리산정기준일 고시 전후 지분 쪼개기 여부 확인 필수.",
                    "2단계_타당성환경": "EIASS 전략/소규모 환경영향평가 초안공람·협의 단계. 용적률 상향·층수 계획·기부채납 비율이 구체화되는 핵심 변곡점.",
                    "3단계_입안열람": "정비구역 지정(안)·지구단위계획 결정(안) 주민공람 및 공청회 단계. 개발행위허가 제한 및 토지거래허가구역 병행 지정 여부를 반드시 점검.",
                    "4단계_설계보상": "정비구역 지정·지형도면 고시 및 사업시행/보상 단계. 조합원 지위 양도 제한(투기과열지구)과 현금청산 예외 사유(경매 낙찰 특례 포함) 정밀 검토.",
                }[k],
                "items": redev_by_stage.get(k, [])[:8],
            }
            for k in STAGE_META.keys()
        ],
        "zone_designation_checklist": [
            {
                "step": "① 권리산정기준일 및 물딱지(현금청산) 사전 차단",
                "detail": "구역지정 공람공고일 또는 지자체 별도 고시 권리산정기준일 이후 신축·분할·지분쪼개기 물건은 입주권이 배제되고 현금청산 대상이 되므로 건축물대장·등기부 기준일 대조가 최우선입니다.",
            },
            {
                "step": "② EIASS 환경평가 및 도시계획위원회 심의 조건 확인",
                "detail": "EIASS 협의 의견(일조권·녹지축·기부채납·임대비율)은 사업성(비례율)과 조합원 분담금에 직결되므로 원문에서 용적률·건폐율·세대수 변경 조건을 확인하십시오.",
            },
            {
                "step": "③ 투기과열지구·조정대상지역 조합원 지위 양도 규제 점검",
                "detail": "서울 전역(25개 자치구) 및 경기 주요 규제지역 내 재건축(조합설립인가 후)·재개발(관리처분인가 후)은 승계 제한이 적용되나, 금융기관 채무불이행 경·공매 등 법정 예외 요건을 권리분석과 교차 검증해야 합니다.",
            },
            {
                "step": "④ 개발행위허가 제한 및 토지거래허가구역 확인",
                "detail": "정비구역 지정·공람과 동시에 개발행위허가 제한(3년+2년)이 고시되는 경우가 많으나, 법원 경매 취득 시 토지거래허가 적용 제외 특례를 전략적으로 활용할 수 있습니다.",
            },
        ],
        "top_signals": redev_items[:12],
    }

    avg_score = round(sum(x.get("importance_score", 0) for x in items) / max(1, len(items)), 1)
    urgent_cnt = sum(1 for x in items if x.get("is_urgent"))
    star5_cnt = sum(1 for x in items if (x.get("importance_stars") or 0) >= 5)

    return {
        "status": "success",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "filters": {
            "region": region or "전국 전체",
            "category": category or "전체 (6대 주제)",
            "date_from": date_from or "",
            "date_to": date_to or "",
        },
        "summary": {
            "total_count": len(items),
            "star5_count": star5_cnt,
            "urgent_30d_count": urgent_cnt,
            "avg_importance_score": avg_score,
            "category_counts": cat_counts,
            "stage_counts": stage_counts,
        },
        "category_matrix": matrix,
        "timeline_by_date": timeline_by_date[:30],
        "upcoming_completions": upcoming,
        "transit_route_analysis": transit_route_analysis,
        "redevelopment_zone_analysis": redevelopment_zone_analysis,
    }


if __name__ == "__main__":
    print(json.dumps(init_db(), ensure_ascii=False, indent=2))
