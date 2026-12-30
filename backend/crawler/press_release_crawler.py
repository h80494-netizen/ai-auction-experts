# -*- coding: utf-8 -*-
"""
국토교통부(대한민국 정책브리핑 korea.kr) · 17개 광역시·도 · 인구 50만 이상 대도시
공식 보도자료 실시간 조기감지 크롤러

수집 대상:
1) 중앙부처(국토교통부·대광위 등): 대한민국 정책브리핑 pressReleaseList.do 키워드 실시간 수집 (직링크 원문)
2) 수도권 광역지자체 직접 수집: 서울특별시(주택·도시/교통), 경기도(gnews), 인천광역시(IC010205) 공식 보도자료
3) 전국 17개 광역시·도 및 인구 50만 이상 대도시(용인·수원·고양·화성·성남·부천·남양주·안산·평택·안양·시흥·
   창원·청주·천안·전주·김해·포항·부산·대구·광주·대전·울산·세종·강원·충북·충남·전북·전남·경북·경남·제주)
   개발계획 공식 발표/보도자료 RSS 통합 수집 (중복 기사 자동 제거)
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import sqlite3
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Tuple

_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

import requests
import urllib3
from bs4 import BeautifulSoup

from crawler.dev_plan_doc_analyzer import classify_6_domain
from crawler.process_pipeline import classify_process_step
from crawler.redevelopment_pipeline import resolve_region_coords

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
logger = logging.getLogger(__name__)

# 부동산·SOC·도시개발·국가균형발전 핵심 키워드 (이 중 하나 이상 반드시 포함)
DEV_PLAN_KEYWORDS = (
    "철도지하화", "철도망", "국가철도망", "도시철도", "광역철도", "GTX", "지하철", "트램", "복선전철", "전철화",
    "도로망", "고속도로", "광역도로", "국도", "국지도", "나들목", "IC", "우회도로", "지하화",
    "광역교통", "대광위", "교통망", "순환도로", "순환철도",
    "재개발", "재건축", "정비구역", "정비계획", "노후계획도시", "선도지구", "신통기획", "신속통합기획", "모아타운", "공공재개발",
    "신규택지", "택지개발", "공공주택지구", "공공주택", "신도시", "도시개발구역", "도시개발사업", "지구단위계획", "역세권 개발", "복합환승센터",
    "공공분양", "임대주택", "공공임대", "국민임대", "행복주택", "장기전세", "미리내집", "매입임대", "전세임대", "든든전세",
    "입주자모집", "본청약", "사전청약", "뉴:홈", "신혼희망타운", "지분적립형", "민간참여 공공주택",
    "고양창릉", "하남교산", "남양주왕숙", "부천대장", "인천계양", "광명시흥",
    "토지보상", "보상계획", "손실보상", "지장물", "이주대책", "협의보상", "수용재결",
    "산업단지", "산업공단", "국가산단", "첨단산단", "일반산단", "반도체 클러스터", "테크노밸리", "경제자유구역",
    "LH", "한국토지주택공사", "SH", "서울주택도시공사", "GH", "경기주택도시공사", "iH", "인천도시공사",
    "한국부동산원", "청약홈", "HUG", "주택도시보증공사",
    "공공기관 이전", "공공기관 2차", "공공기관 지방이전", "지방이전", "공기업 이전", "공기업 지방이전", "혁신도시", "국가균형발전", "지방시대",
    "행정수도", "세종의사당", "제2집무실", "신공항", "국제공항", "제2공항", "신항만", "기회발전특구", "기업혁신파크", "그린벨트", "개발제한구역", "메가시티",
)

# 명백한 비개발 노이즈 제외어
NOISE_EXCLUDE_KEYWORDS = (
    "장애인 특별공급", "기관추천", "추천명단", "위생용품", "식중독", "예방접종", "독감",
    "농업인", "실용교육", "어린이집", "보육", "청년월세", "장학금", "문화축제", "콘서트",
    "도서관", "반려동물", "유기견", "마약류", "특사경", "음식점", "주차단속", "폭염", "한파",
    "인사발령", "동정", "부고", "채용공고", "모집안내", "공모전", "체험단", "캠페인",
)

# 17개 광역시·도 및 50만 이상 대도시 매핑 (기관명 정규화)
METRO_AND_MAJOR_CITIES: List[Tuple[str, str]] = [
    ("용인특례시", "용인"), ("수원특례시", "수원"), ("고양특례시", "고양"), ("화성특례시", "화성"),
    ("창원특례시", "창원"), ("성남시", "성남"), ("부천시", "부천"), ("남양주시", "남양주"),
    ("안산시", "안산"), ("평택시", "평택"), ("안양시", "안양"), ("시흥시", "시흥"),
    ("파주시", "파주"), ("김포시", "김포"), ("청주시", "청주"), ("천안시", "천안"),
    ("전주시", "전주"), ("김해시", "김해"), ("포항시", "포항"), ("제주시", "제주"),
    ("서울특별시", "서울"), ("부산광역시", "부산"), ("대구광역시", "대구"), ("인천광역시", "인천"),
    ("광주광역시", "광주"), ("대전광역시", "대전"), ("울산광역시", "울산"), ("세종특별자치시", "세종"),
    ("경기도", "경기"), ("강원특별자치도", "강원"), ("충청북도", "충북"), ("충청남도", "충남"),
    ("전북특별자치도", "전북"), ("전라남도", "전남"), ("경상북도", "경북"), ("경상남도", "경남"),
    ("제주특별자치도", "제주"),
]


def _make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
    })
    return s


def _is_relevant_dev_press(title: str, body: str = "") -> bool:
    t = str(title or "").strip()
    if len(t) < 6:
        return False
    if any(nw in t for nw in NOISE_EXCLUDE_KEYWORDS):
        return False
    hay = f"{t} {(body or '')[:220]}"
    return any(kw in hay for kw in DEV_PLAN_KEYWORDS)


def _detect_city_or_region(title: str, default_region: str = "전국", default_agency: str = "국토교통부") -> Tuple[str, str]:
    t = str(title or "")
    if "국토교통부" in t or "국토부" in t or "대광위" in t:
        agency = "국토교통부"
    else:
        agency = default_agency
    for full_nm, short_nm in METRO_AND_MAJOR_CITIES:
        if short_nm in t or full_nm in t:
            if agency == default_agency and default_agency in ("전국 지자체", "국토교통부"):
                # 제목 앞부분에 지자체명이 주어로 나온 경우 기관명 지정
                if t.startswith(short_nm) or t.startswith(full_nm) or f"{short_nm}시" in t[:16] or f"{short_nm}도" in t[:16]:
                    agency = full_nm
            return full_nm, agency
    return default_region, agency


def _map_domain_to_category(mdom: str) -> str:
    return {
        "ROAD": "도로·IC",
        "RAIL": "철도·광역교통",
        "REDEV": "재개발재건축",
        "INDUSTRIAL": "산업단지",
        "PUBLIC_HOUSING": "택지·도시개발",
        "URBAN_DEV": "택지·도시개발",
    }.get(mdom, "도시계획·시설")


def _norm_title_fingerprint(title: str) -> str:
    # 언론사 접미("- XXX신문") 및 기호 제거 후 핵심 22자 지문 생성 (동일 보도자료 중복 기사 차단)
    t = re.sub(r"\s*[-–|]\s*[^-–|]{2,20}$", "", str(title or "")).strip()
    t = re.sub(r"[\[\(【][^\]\)】]{1,18}[\]\)】]", "", t)
    t = re.sub(r"[^가-힣A-Za-z0-9]", "", t).lower()
    return t[:26]


def _make_press_record(
    title: str,
    url: str,
    source: str,
    agency: str,
    region: str,
    pub_date: str,
    summary_text: str,
    extra_keywords: str = "",
) -> Dict[str, Any]:
    clean_title = re.sub(r"\s+", " ", str(title or "")).strip()
    clean_title = re.sub(r"\s*[-–|]\s*[가-힣A-Za-z0-9\s]{2,18}(?:신문|일보|뉴스|경제|투데이|타임스|포스트|저널|방송|통신|미디어|TV|헤럴드|데일리)$", "", clean_title).strip()
    pub_d = (pub_date or datetime.now().strftime("%Y-%m-%d"))[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", pub_d):
        pub_d = datetime.now().strftime("%Y-%m-%d")

    mdom = classify_6_domain(clean_title, summary_text, agency)
    if mdom == "OTHER":
        # 철도지하화/철도망/도로망/택지/산단 보정
        if any(w in clean_title for w in ("철도", "지하철", "GTX", "트램", "전철")):
            mdom = "RAIL"
        elif any(w in clean_title for w in ("도로", "고속도로", "국도", "국지도", "IC", "나들목")):
            mdom = "ROAD"
        elif any(w in clean_title for w in ("재개발", "재건축", "정비", "노후계획도시", "선도지구", "모아타운", "신통기획")):
            mdom = "REDEV"
        elif any(w in clean_title for w in ("산업단지", "산단", "클러스터", "테크노밸리")):
            mdom = "INDUSTRIAL"
        elif any(w in clean_title for w in ("공공주택", "신규택지", "신도시")):
            mdom = "PUBLIC_HOUSING"
        else:
            mdom = "URBAN_DEV"

    category = _map_domain_to_category(mdom)
    stage_db = "1단계_구상발주"
    proc_info = classify_process_step(
        map_domain=mdom,
        category=category,
        title=clean_title,
        description=summary_text,
        source=source,
        stage=stage_db,
        original_excerpt=summary_text[:600],
    )
    # 보도자료가 국가 상위계획(종합계획·구축계획·건설계획·시행계획·선도사업·후보지) 발표이면 1단계(상위계획 고시) 우선 보장
    if any(w in clean_title for w in ("종합계획", "구축계획", "건설계획", "시행계획", "철도지하화", "상위계획", "후보지")):
        proc_step = 1
    else:
        proc_step = int(proc_info.get("current_step") or 1)
    proc_track = proc_info.get("track_key") or "SOC"

    lat, lng, _ = resolve_region_coords(region, clean_title, extra_keywords)

    fp = _norm_title_fingerprint(clean_title)
    dkey = f"PRESS::{hashlib.sha1(fp.encode('utf-8')).hexdigest()[:16]}"
    notice_no = f"PR-{pub_d.replace('-', '')}-{hashlib.md5(fp.encode('utf-8')).hexdigest()[:5].upper()}"

    try:
        comp_d = (datetime.strptime(pub_d, "%Y-%m-%d") + timedelta(days=180)).strftime("%Y-%m-%d")
    except Exception:
        comp_d = "2027-06-30"

    disp_title = clean_title if clean_title.startswith("[") else f"[보도자료 · {agency}] {clean_title}"

    from crawler.importance_scorer import compute_calibrated_importance
    imp_score, imp_stars = compute_calibrated_importance(
        title=disp_title,
        category=category,
        stage=stage_db,
        source=source,
        review_date=pub_d,
        completion_date=comp_d,
        completion_type="후속절차예상",
        agency=agency,
        map_domain=mdom,
        dedup_key=dkey,
        status_label="상위계획 보도자료",
        description=summary_text or clean_title,
        url=url,
        process_step=proc_step,
    )
    orig_content = (
        f"■ 보도자료 제목: {clean_title}\n"
        f"■ 발표 기관: {agency} ({source})\n"
        f"■ 대상 지역: {region}\n"
        f"■ 발표(보도)일자: {pub_d}\n"
        f"■ 상위계획 분류: {category} · {proc_track} {proc_step}단계\n"
        f"■ 공식 원문 URL: {url}\n\n"
        f"[보도자료 핵심 내용]\n{summary_text or clean_title}\n"
    )
    kw_list = [k for k in ["보도자료", "상위계획", agency, region, category, extra_keywords] if k]

    return {
        "title": disp_title[:180],
        "source": source,
        "scanned_date": pub_d,
        "keywords": ",".join(kw_list)[:450],
        "status_label": "상위계획 보도자료",
        "description": (summary_text or clean_title)[:260],
        "url": url,
        "region": region,
        "category": category,
        "importance_stars": imp_stars,
        "latitude": lat,
        "longitude": lng,
        "stage": stage_db,
        "review_date": pub_d,
        "completion_date": comp_d,
        "completion_type": "후속절차예상",
        "importance_score": imp_score,
        "agency": agency,
        "notice_no": notice_no,
        "original_content": orig_content,
        "attachments_json": "[]",
        "dedup_key": dkey,
        "map_domain": mdom,
        "process_track": proc_track,
        "process_step": proc_step,
    }


def crawl_korea_kr_molit_press(session: requests.Session, max_per_kw: int = 8) -> List[Dict[str, Any]]:
    """대한민국 정책브리핑(korea.kr)에서 국토교통부·대광위 주요 개발계획 공식 보도자료 수집"""
    results: List[Dict[str, Any]] = []
    seen_ids = set()
    keywords = [
        "철도지하화", "철도망", "도로망", "고속도로", "국도", "광역교통",
        "공공주택지구", "공공주택", "공공분양", "임대주택", "본청약", "고양창릉",
        "토지보상", "신규택지", "노후계획도시", "산업단지", "재건축", "GTX",
        "한국토지주택공사", "주택도시보증공사", "한국부동산원",
        "공공기관 이전", "지방이전", "혁신도시", "기회발전특구", "개발제한구역", "신공항", "행정수도",
    ]
    end_d = datetime.now().strftime("%Y-%m-%d")
    start_d = (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")

    for kw in keywords:
        try:
            r = session.get(
                "https://www.korea.kr/briefing/pressReleaseList.do",
                params={"srchWord": kw, "startDate": start_d, "endDate": end_d},
                timeout=12,
                verify=False,
            )
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            cnt = 0
            for li in soup.select("ul.list_type li, .list_type li"):
                a = li.find("a", href=True)
                if not a or "pressReleaseView.do" not in a["href"]:
                    continue
                m_nid = re.search(r"newsId=(\d+)", a["href"])
                nid = m_nid.group(1) if m_nid else a["href"]
                if nid in seen_ids:
                    continue

                raw_txt = li.get_text(" ", strip=True)
                # 국토교통부 / 대광위 / 지방시대위 / 산업부 / 해수부 / 행복청 등 국토·개발·균형발전 부처 필터
                if not any(dept in raw_txt for dept in (
                    "국토교통부", "대도시권광역교통위원회", "행정중심복합도시건설청", "새만금개발청",
                    "국무조정실", "기획재정부", "지방시대위원회", "산업통상자원부", "해양수산부", "행정안전부"
                )):
                    continue

                strong = li.find("strong") or li.find("span", class_=re.compile(r"tit|subject", re.I))
                if strong:
                    title = strong.get_text(" ", strip=True)
                else:
                    title = a.get_text(" ", strip=True).split("관련 보도자료")[0].split(" ... ")[0].strip()
                title = re.sub(r"\s*관련 보도자료.*$", "", title).strip()
                title = re.sub(r"\s+\.\.\.\s+.*$", "", title).strip()
                title = re.sub(r"\s+", " ", title).strip()[:110]
                if not _is_relevant_dev_press(title, raw_txt):
                    continue

                m_date = re.search(r"(20\d{2}-\d{2}-\d{2})", raw_txt)
                pub_date = m_date.group(1) if m_date else end_d
                full_url = f"https://www.korea.kr/briefing/pressReleaseView.do?newsId={nid}" if m_nid else urllib.parse.urljoin("https://www.korea.kr", a["href"])
                region, agency = _detect_city_or_region(title, default_region="전국", default_agency="국토교통부")

                seen_ids.add(nid)
                results.append(_make_press_record(
                    title=title,
                    url=full_url,
                    source="보도자료 · 국토교통부(정책브리핑)",
                    agency=agency,
                    region=region,
                    pub_date=pub_date,
                    summary_text=raw_txt[:350],
                    extra_keywords=f"국토교통부,{kw}",
                ))
                cnt += 1
                if cnt >= max_per_kw:
                    break
        except Exception as e:
            logger.warning(f"[PressCrawler] korea.kr kw={kw} warning: {e}")
    return results


def crawl_metro_official_press(session: requests.Session) -> List[Dict[str, Any]]:
    """서울특별시·경기도·인천광역시 공식 홈페이지 보도자료 직접 크롤링"""
    results: List[Dict[str, Any]] = []
    today_s = datetime.now().strftime("%Y-%m-%d")

    # 1) 경기도 보도자료 (gnews.gg.go.kr) — 주요 키워드 검색
    seen_gg = set()
    for kw in ("철도", "고속도로", "산업단지", "재건축", "택지", "도시개발"):
        try:
            r = session.get(
                "https://gnews.gg.go.kr/briefing/brief_gongbo.do",
                params={"keyword": kw, "search": "1"},
                timeout=12,
                verify=False,
            )
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "brief_gongbo_view.do" not in href:
                    continue
                m_num = re.search(r"number=(\d+)", href)
                num = m_num.group(1) if m_num else href
                if num in seen_gg:
                    continue
                title = a.get_text(" ", strip=True)
                if not _is_relevant_dev_press(title):
                    continue
                seen_gg.add(num)
                parent_txt = a.parent.parent.get_text(" ", strip=True) if a.parent and a.parent.parent else ""
                m_d = re.search(r"(20\d{2}[.\-]\d{2}[.\-]\d{2})", parent_txt)
                pub_d = m_d.group(1).replace(".", "-") if m_d else today_s
                clean_url = f"https://gnews.gg.go.kr/briefing/brief_gongbo_view.do?BS_CODE=s017&number={num}" if m_num else urllib.parse.urljoin("https://gnews.gg.go.kr", href)
                region, _ = _detect_city_or_region(title, default_region="경기도", default_agency="경기도")
                results.append(_make_press_record(
                    title=title,
                    url=clean_url,
                    source="보도자료 · 경기도",
                    agency="경기도",
                    region=region,
                    pub_date=pub_d,
                    summary_text=f"경기도 공식 보도자료 — {title}",
                    extra_keywords=f"경기도,{kw}",
                ))
        except Exception as e:
            logger.warning(f"[PressCrawler] GG kw={kw} warning: {e}")

    # 2) 인천광역시 보도자료 (incheon.go.kr/IC010205) — 최근 3페이지
    seen_ic = set()
    for pg in (1, 2, 3):
        try:
            r = session.get("https://www.incheon.go.kr/IC010205", params={"curPage": str(pg)}, timeout=12, verify=False)
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "/IC010205/view" not in href:
                    continue
                m_seq = re.search(r"repSeq=([^&]+)", href)
                seq = m_seq.group(1) if m_seq else href
                if seq in seen_ic:
                    continue
                raw_t = a.get_text(" ", strip=True)
                raw_t = re.sub(r"^이미지 없음\s*", "", raw_t).strip()
                title = raw_t[:120]
                if not _is_relevant_dev_press(title):
                    continue
                seen_ic.add(seq)
                parent_txt = a.parent.get_text(" ", strip=True) if a.parent else ""
                m_d = re.search(r"(20\d{2}[.\-]\d{2}[.\-]\d{2})", parent_txt)
                pub_d = m_d.group(1).replace(".", "-") if m_d else today_s
                full_url = urllib.parse.urljoin("https://www.incheon.go.kr", href)
                results.append(_make_press_record(
                    title=title,
                    url=full_url,
                    source="보도자료 · 인천광역시",
                    agency="인천광역시",
                    region="인천광역시",
                    pub_date=pub_d,
                    summary_text=raw_t[:300],
                    extra_keywords="인천광역시,인천",
                ))
        except Exception as e:
            logger.warning(f"[PressCrawler] Incheon pg={pg} warning: {e}")

    # 3) 서울특별시 보도자료 (seoul.go.kr/realmnews — 고속 3페이지)
    seen_sl = set()
    for pg in (1, 2, 3):
        realm_url = f"https://www.seoul.go.kr/realmnews/in/list.do?page={pg}"
        try:
            r = session.get(realm_url, timeout=10, verify=False)
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "news.seoul.go.kr" not in href or "/archives/" not in href:
                    continue
                if href in seen_sl:
                    continue
                title = a.get_text(" ", strip=True)
                if not _is_relevant_dev_press(title):
                    continue
                seen_sl.add(href)
                parent_txt = a.parent.get_text(" ", strip=True) if a.parent else ""
                m_d = re.search(r"(20\d{2}[.\-]\d{2}[.\-]\d{2})", parent_txt)
                pub_d = m_d.group(1).replace(".", "-") if m_d else today_s
                results.append(_make_press_record(
                    title=title,
                    url=href,
                    source="보도자료 · 서울특별시",
                    agency="서울특별시",
                    region="서울특별시",
                    pub_date=pub_d,
                    summary_text=f"서울특별시 공식 보도자료 — {title}",
                    extra_keywords="서울특별시,서울",
                ))
        except Exception as e:
            logger.warning(f"[PressCrawler] Seoul {realm_url} warning: {e}")

    return results


def crawl_nationwide_major_city_press_rss(session: requests.Session, max_per_query: int = 18) -> List[Dict[str, Any]]:
    """
    전국 17개 광역시·도 및 인구 50만 이상 대도시(용인·수원·고양·화성·성남·부천·남양주·안산·평택·안양·시흥·
    창원·청주·천안·전주·김해·포항·부산·대구·광주·대전·울산·세종·강원·충북·충남·전북·전남·경북·경남·제주) +
    국토교통부 상위계획 보도자료 통합 수집 (Google News KR RSS)
    """
    queries = [
        ("국토교통부", '("국토교통부" OR "대광위") ("철도지하화" OR "5차 철도망" OR "국가철도망" OR "국가도로망" OR "고속도로 건설계획" OR "국도 국지도" OR "신규택지")'),
        ("수도권 광역", '("서울시" OR "경기도" OR "인천시") ("철도지하화" OR "철도망" OR "신통기획" OR "모아타운" OR "노후계획도시" OR "고속도로" OR "산업단지")'),
        ("경기 50만 대도시(남부)", '("용인시" OR "용인특례시" OR "수원시" OR "화성시" OR "성남시" OR "평택시" OR "안산시" OR "안양시") ("철도" OR "고속도로" OR "국도" OR "국지도" OR "산업단지" OR "재건축" OR "도시개발" OR "지하화")'),
        ("경기 50만 대도시(북부·서부)", '("고양시" OR "부천시" OR "남양주시" OR "시흥시" OR "파주시" OR "김포시") ("철도" OR "GTX" OR "고속도로" OR "지하화" OR "신도시" OR "재개발" OR "재건축" OR "산업단지")'),
        ("비수도권 광역시·세종", '("부산시" OR "대구시" OR "대전시" OR "광주시" OR "울산시" OR "세종시") ("철도지하화" OR "철도망" OR "고속도로" OR "도시철도" OR "트램" OR "산업단지" OR "재개발")'),
        ("전국 도·50만 대도시", '("창원시" OR "청주시" OR "천안시" OR "전주시" OR "김해시" OR "포항시" OR "강원도" OR "충북도" OR "충남도" OR "전북도" OR "전남도" OR "경북도" OR "경남도") ("철도" OR "고속도로" OR "국도" OR "산업단지" OR "택지" OR "도시개발")'),
        ("공공기관 2차 이전·지방이전·혁신도시", '("국토교통부" OR "국토부" OR "지방시대위원회" OR "정부" OR "지자체") ("공공기관 2차 이전" OR "공공기관 지방이전" OR "공기업 지방이전" OR "공공기관 이전" OR "혁신도시" OR "기회발전특구" OR "기업혁신파크")'),
        ("국토부 신공항·그린벨트·행정수도", '("국토교통부" OR "국토부" OR "행복청" OR "지자체") ("가덕도신공항" OR "대구경북신공항" OR "경기국제공항" OR "그린벨트 해제" OR "개발제한구역 해제" OR "행정수도" OR "세종의사당")'),
        ("3기신도시·공공분양·임대주택", '("LH" OR "한국토지주택공사" OR "SH" OR "GH" OR "iH" OR "국토교통부") ("고양창릉" OR "하남교산" OR "남양주왕숙" OR "부천대장" OR "인천계양") ("공공분양" OR "임대주택" OR "본청약" OR "사전청약" OR "토지보상")'),
        ("LH 토지보상·산업공단·부동산원·HUG", '("LH" OR "한국토지주택공사" OR "한국부동산원" OR "HUG" OR "주택도시보증공사") ("토지보상" OR "보상계획" OR "산업단지" OR "산업공단" OR "공공주택" OR "공공임대" OR "미리내집" OR "전세피해")'),
    ]

    results: List[Dict[str, Any]] = []
    seen_fp = set()

    for grp_name, q_str in queries:
        try:
            url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q_str)}&hl=ko&gl=KR&ceid=KR:ko"
            r = session.get(url, timeout=12)
            if r.status_code != 200:
                continue
            root = ET.fromstring(r.content)
            cnt = 0
            for it in root.findall(".//item"):
                raw_title = (it.findtext("title") or "").strip()
                link = (it.findtext("link") or "").strip()
                pub_raw = (it.findtext("pubDate") or "").strip()
                if not raw_title or not link:
                    continue
                if not _is_relevant_dev_press(raw_title):
                    continue
                fp = _norm_title_fingerprint(raw_title)
                if not fp or fp in seen_fp:
                    continue
                seen_fp.add(fp)

                try:
                    dt = parsedate_to_datetime(pub_raw)
                    pub_d = dt.strftime("%Y-%m-%d")
                except Exception:
                    pub_d = datetime.now().strftime("%Y-%m-%d")

                region, agency = _detect_city_or_region(raw_title, default_region="전국", default_agency=grp_name)
                src_label = f"보도자료 · {agency}" if agency in ("국토교통부", "서울특별시", "경기도", "인천광역시") else f"보도자료 · 광역시·도·대도시({agency})"
                results.append(_make_press_record(
                    title=raw_title,
                    url=link,
                    source=src_label,
                    agency=agency,
                    region=region,
                    pub_date=pub_d,
                    summary_text=f"[{grp_name} 공식 발표·보도자료] {raw_title}",
                    extra_keywords=f"{grp_name},{agency},{region}",
                ))
                cnt += 1
                if cnt >= max_per_query:
                    break
        except Exception as e:
            logger.warning(f"[PressCrawler] RSS grp={grp_name} warning: {e}")

    return results


def crawl_national_press_releases(conn: Optional[sqlite3.Connection] = None) -> List[Dict[str, Any]]:
    """
    국토부(정책브리핑) + 서울·경기·인천 공식 보도자료 + 전국 17개 시도·50만+ 대도시 보도자료 통합 수집.
    conn이 주어지면 detected_issues 테이블에 멱등(UPSERT) 저장까지 수행합니다.
    """
    session = _make_session()
    all_items: List[Dict[str, Any]] = []
    seen_dk = set()

    for batch in (
        crawl_korea_kr_molit_press(session),
        crawl_metro_official_press(session),
        crawl_nationwide_major_city_press_rss(session),
    ):
        for item in batch:
            dk = item["dedup_key"]
            if dk not in seen_dk:
                seen_dk.add(dk)
                all_items.append(item)

    if conn is not None and all_items:
        cur = conn.cursor()
        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        existing = {
            dk: rid
            for rid, dk in cur.execute("SELECT id, dedup_key FROM detected_issues WHERE dedup_key LIKE 'PRESS::%'").fetchall()
            if dk
        }
        inserts = []
        updates = []
        for it in all_items:
            if it["dedup_key"] in existing:
                updates.append((
                    it["title"], it["source"], it["scanned_date"], it["keywords"], it["status_label"],
                    it["description"], it["url"], it["region"], it["category"], it["importance_stars"],
                    it["latitude"], it["longitude"], it["stage"], it["review_date"], it["completion_date"],
                    it["completion_type"], it["importance_score"], it["agency"], it["notice_no"],
                    it["original_content"], it["map_domain"], it["process_track"], it["process_step"],
                    now_ts, existing[it["dedup_key"]],
                ))
            else:
                inserts.append((
                    it["title"], it["source"], it["scanned_date"], it["keywords"], it["status_label"],
                    it["description"], it["url"], it["region"], it["category"], it["importance_stars"],
                    it["latitude"], it["longitude"], 1, it["stage"], it["review_date"],
                    it["completion_date"], it["completion_type"], it["importance_score"],
                    it["agency"], it["notice_no"], it["original_content"], it["attachments_json"],
                    it["dedup_key"], it["map_domain"], it["process_track"], it["process_step"], now_ts,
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
        logger.info(f"[PressCrawler] saved: inserted={len(inserts)}, updated={len(updates)}, total={len(all_items)}")

    return all_items


if __name__ == "__main__":
    import os
    import sys
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
    from crawler.early_detection_crawler import DB_PATH, ensure_detected_issues_schema
    from crawler.issue_scanner import ensure_map_domain_column_and_backfill

    conn = sqlite3.connect(DB_PATH, timeout=60)
    ensure_detected_issues_schema(conn)
    ensure_map_domain_column_and_backfill(conn)
    items = crawl_national_press_releases(conn)
    conn.close()
    print(f"PRESS_CRAWLED={len(items)}")
    for x in items[:12]:
        print(" ", x["review_date"], "|", x["source"], "|", x["title"])
