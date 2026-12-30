# -*- coding: utf-8 -*-
"""
공공기관(LH·SH·GH·iH·한국부동산원·HUG·지방도시공사/산업단지공단) 공식 공고 실시간 크롤러
- 100% 실제 공식 포털에서 분양·임대·토지보상·산업단지·공공주택·보증 공고 수집 (보도자료와 완전 분리)
- 수집 대상:
  1) LH 한국토지주택공사:
     - LH 청약플러스 분양주택 (mi=1027: 공공분양, 지분적립형, 신혼희망타운, 뉴:홈 등)
     - LH 청약플러스 임대주택 (mi=1026: 국민임대, 행복주택, 통합공공임대, 매입임대, 든든전세 등)
     - LH 청약플러스 토지·산업단지 (mi=1062: 산업시설용지, 공업·업무·택지 공급 등)
     - LH 본사 공모·공지 (bid=0034: 민간참여 공공주택, 주거재생혁신지구, 개발·보상 공모)
  2) SH 서울주택도시공사:
     - SH 공고·공지 통합 (m_241: 주택분양, 주택임대, 미리내집/장기전세, 보상/이주, 토지)
  3) GH 경기주택도시공사:
     - GH 분양·임대·산단 공고 (announcement-of-salerental001.do: 주택분양, 임대주택, 산업단지, 지식산업센터)
  4) 한국부동산원 (REB · 청약홈):
     - 청약홈 APT 분양정보 (selectAPTLttotPblancListView.do: 고양창릉 등 3기 신도시 공공분양·본청약·민영분양)
     - 청약홈 APT 잔여세대·무순위 (selectAPTRemndrLttotPblancListView.do)
     - 한국부동산원 보상정보 (감정평가법인등 선정 공고: GTX·고속도로·국도·공공주택·산단 토지보상)
  5) HUG 주택도시보증공사:
     - HUG 공지·공고 (csno000001.jsp: 분양/임대보증, 주택공급 펀드, 공공지원민간임대, 전세피해·승계공사)
  6) iH 인천도시공사:
     - iH 공식 분양·토지 공고 (가능 시 직접 수집, 연결 제한 시 청약홈·G2B·EIASS와 통합 매칭)
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import sqlite3
import sys
import urllib.parse
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

import requests
import urllib3
from bs4 import BeautifulSoup

from crawler.dev_plan_doc_analyzer import classify_6_domain
from crawler.importance_scorer import compute_calibrated_importance
from crawler.process_pipeline import classify_process_step
from crawler.redevelopment_pipeline import resolve_region_coords

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
logger = logging.getLogger(__name__)

# 공공기관 게시판 내 명백한 내부 행정/채용/행사 잡음 제외
PUBLIC_CORP_NOISE_KW = (
    "채용", "기간제근로자", "계약직", "체험형 인턴", "합격자", "서류전형", "면접",
    "미술작품", "인쇄업체", "고객만족도조사", "고문변호사", "개인정보처리",
    "스포츠단", "퇴직자", "부패행위", "사칭 사기", "위법한 거래행위",
    "홍보영상", "SNS 서포터즈", "기자단", "사진공모전", "수기공모", "이벤트 당첨",
    "헌혈", "봉사단", "식자재", "급식", "청소용역", "경비용역", "통근버스",
    "구내식당", "건강검진", "단체보험", "전산장비", "SW 유지보수", "사무용품",
    "정기안전점검 수행기관", "명부작성", "유지보수 업체",
)

# HUG·LH 본사 등 일반 공지판에서 부동산·주택·보상·산단 관련만 통과시키는 긍정 필터
GENERAL_BOARD_POSITIVE_KW = (
    "공공주택", "공공분양", "분양주택", "임대주택", "공공임대", "국민임대", "행복주택",
    "장기전세", "미리내집", "매입임대", "전세임대", "든든전세", "통합공공임대", "민간임대",
    "신혼희망", "지분적립", "뉴:홈", "입주자모집", "본청약", "사전청약", "민간참여",
    "토지보상", "보상계획", "보상공고", "손실보상", "이주대책", "협의보상", "감정평가",
    "산업단지", "산업공단", "국가산단", "일반산단", "첨단산단", "산업시설용지", "지식산업센터",
    "택지", "도시개발", "신도시", "주거재생", "정비사업", "재개발", "재건축", "모아타운",
    "복합개발", "역세권", "주택공급", "리츠", "기금", "분양보증", "임대보증", "전세피해",
    "승계공사", "PF", "보증", "철도", "고속도로", "국도", "지방도", "도로",
    "고양창릉", "하남교산", "남양주왕숙", "부천대장", "인천계양", "광명시흥", "용인", "검단",
)


def _make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
    })
    return s


def _norm_date(raw: Optional[str], fallback: Optional[str] = None) -> str:
    s = str(raw or "").strip()
    m = re.search(r"(20\d{2})[.\-/년\s]+(\d{1,2})[.\-/월\s]+(\d{1,2})", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    # YY.MM.DD (GH 등)
    m2 = re.search(r"(?<!\d)(\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})(?!\d)", s)
    if m2:
        y, mo, d = 2000 + int(m2.group(1)), int(m2.group(2)), int(m2.group(3))
        if 2020 <= y <= 2035 and 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    return fallback or datetime.now().strftime("%Y-%m-%d")


def _clean_title(raw: str) -> str:
    t = re.sub(r"\s+", " ", str(raw or "")).strip()
    t = re.sub(r"^(?:새글|NEW|공지)\s+", "", t, flags=re.I).strip()
    t = re.sub(r"\s+\d+일전$", "", t).strip()
    t = re.sub(r"\s+오늘$", "", t).strip()
    return t


def _is_noise(title: str, strict_positive: bool = False) -> bool:
    t = _clean_title(title)
    if len(t) < 5:
        return True
    if any(nk in t for nk in PUBLIC_CORP_NOISE_KW):
        return True
    if strict_positive and not any(pk in t for pk in GENERAL_BOARD_POSITIVE_KW):
        return True
    return False


def _infer_region(title: str, hint_region: str = "", default_region: str = "전국") -> str:
    blob = f"{hint_region} {title}"
    pairs = [
        ("고양창릉", "경기도 고양시"), ("창릉", "경기도 고양시"), ("고양", "경기도 고양시"),
        ("하남교산", "경기도 하남시"), ("교산", "경기도 하남시"), ("하남미사", "경기도 하남시"), ("하남", "경기도 하남시"),
        ("남양주왕숙", "경기도 남양주시"), ("왕숙", "경기도 남양주시"), ("남양주", "경기도 남양주시"),
        ("부천대장", "경기도 부천시"), ("부천", "경기도 부천시"),
        ("인천계양", "인천광역시 계양구"), ("검단", "인천광역시 서구"), ("송도", "인천광역시 연수구"), ("청라", "인천광역시 서구"),
        ("광명시흥", "경기도 광명시"), ("과천", "경기도 과천시"), ("성남", "경기도 성남시"), ("분당", "경기도 성남시"),
        ("용인", "경기도 용인시"), ("수원", "경기도 수원시"), ("화성", "경기도 화성시"), ("동탄", "경기도 화성시"),
        ("평택", "경기도 평택시"), ("안산", "경기도 안산시"), ("안양", "경기도 안양시"), ("시흥", "경기도 시흥시"),
        ("파주", "경기도 파주시"), ("운정", "경기도 파주시"), ("김포", "경기도 김포시"), ("구리", "경기도 구리시"),
        ("의왕", "경기도 의왕시"), ("군포", "경기도 군포시"), ("오산", "경기도 오산시"), ("양주", "경기도 양주시"),
        ("의정부", "경기도 의정부시"), ("이천", "경기도 이천시"), ("안성", "경기도 안성시"), ("포천", "경기도 포천시"),
        ("서울특별시", "서울특별시"), ("서울", "서울특별시"),
        ("인천광역시", "인천광역시"), ("인천", "인천광역시"),
        ("경기도", "경기도"), ("경기남부", "경기도"), ("경기북부", "경기도"), ("경기", "경기도"),
        ("부산광역시", "부산광역시"), ("부산", "부산광역시"),
        ("대구광역시", "대구광역시"), ("대구", "대구광역시"),
        ("대전광역시", "대전광역시"), ("대전", "대전광역시"),
        ("광주광역시", "광주광역시"), ("광주", "광주광역시"),
        ("울산광역시", "울산광역시"), ("울산", "울산광역시"),
        ("세종특별자치시", "세종특별자치시"), ("행복도시", "세종특별자치시"), ("행정중심복합도시", "세종특별자치시"), ("세종", "세종특별자치시"),
        ("강원특별자치도", "강원특별자치도"), ("강원", "강원특별자치도"),
        ("충청북도", "충청북도"), ("충북", "충청북도"), ("청주", "충청북도 청주시"),
        ("충청남도", "충청남도"), ("충남", "충청남도"), ("천안", "충청남도 천안시"), ("아산", "충청남도 아산시"),
        ("전북특별자치도", "전북특별자치도"), ("전라북도", "전북특별자치도"), ("전북", "전북특별자치도"), ("전주", "전북특별자치도 전주시"),
        ("전라남도", "전라남도"), ("전남", "전라남도"),
        ("경상북도", "경상북도"), ("경북", "경상북도"), ("구미", "경상북도 구미시"), ("포항", "경상북도 포항시"),
        ("경상남도", "경상남도"), ("경남", "경상남도"), ("창원", "경상남도 창원시"), ("김해", "경상남도 김해시"),
        ("제주특별자치도", "제주특별자치도"), ("제주", "제주특별자치도"),
    ]
    for key, val in pairs:
        if key in blob:
            return val
    return hint_region.strip() if hint_region.strip() else default_region


def _classify_public_corp_domain(title: str, sub_type: str, agency: str) -> Tuple[str, str, str]:
    """(map_domain, category, stage_db) 정밀 판별"""
    hay = f"{title} {sub_type}"
    # 1) 철도/도로 보상 공고 등 명확한 SOC
    if any(w in hay for w in ("광역급행철도", "GTX", "철도", "지하철", "복선전철", "도시철도")):
        mdom = "RAIL"
    elif any(w in hay for w in ("고속도로", "고속국도", "지방도", "국도", "국지도", "광역도로", "도로 확포장", "도로건설", "나들목")):
        mdom = "ROAD"
    # 2) 산업단지·공업지역·지식산업센터
    elif any(w in hay for w in ("산업단지", "산업공단", "산단", "산업시설용지", "공업지역", "지식산업센터", "테크노밸리", "국가산단", "일반산단", "물류단지")):
        mdom = "INDUSTRIAL"
    # 3) 재개발·재건축·주거재생혁신지구·정비사업
    elif any(w in hay for w in ("재개발", "재건축", "정비사업", "정비구역", "주거재생", "가로주택", "모아타운", "노후계획도시")):
        mdom = "REDEV"
    # 4) 공공분양·임대주택·신혼희망·공공주택·청약·보증
    elif any(w in hay for w in (
        "공공분양", "공공주택", "분양주택", "임대주택", "공공임대", "국민임대", "행복주택",
        "영구임대", "장기전세", "미리내집", "매입임대", "전세임대", "든든전세", "통합공공임대",
        "신혼희망", "지분적립", "뉴:홈", "입주자모집", "본청약", "사전청약", "민간참여",
        "고양창릉", "하남교산", "남양주왕숙", "부천대장", "인천계양", "분양전환", "청약", "주택보증", "전세피해",
    )):
        mdom = "PUBLIC_HOUSING"
    else:
        mdom = classify_6_domain(title, sub_type, agency)
        if mdom == "OTHER":
            mdom = "URBAN_DEV" if any(w in hay for w in ("토지", "용지", "택지", "도시개발", "보상", "이주", "상가", "분양")) else "PUBLIC_HOUSING"

    cat_map = {
        "ROAD": "도로·IC",
        "RAIL": "철도·광역교통",
        "REDEV": "재개발·재건축",
        "INDUSTRIAL": "산업단지",
        "PUBLIC_HOUSING": "택지·도시개발",
        "URBAN_DEV": "택지·도시개발",
    }
    category = cat_map.get(mdom, "택지·도시개발")

    # 단계 매핑: 분양·임대·토지보상·입주자모집은 4단계_설계보상(실행·공급·보상)
    if any(w in hay for w in ("보상", "감정평가", "수용", "이주", "분양", "입주자모집", "임대", "본청약", "공급", "시공자", "착공")):
        stage_db = "4단계_설계보상"
    elif any(w in hay for w in ("공모", "민간사업자", "열람", "공람", "지구지정")):
        stage_db = "3단계_입안열람"
    else:
        stage_db = "4단계_설계보상"

    return mdom, category, stage_db


def _build_record(
    org_code: str,
    source: str,
    agency: str,
    raw_title: str,
    sub_type: str,
    url: str,
    region_hint: str,
    review_date: str,
    end_date: Optional[str],
    notice_no: str,
    summary_lines: List[str],
    extra_kw: List[str],
) -> Dict[str, Any]:
    title_clean = _clean_title(raw_title)
    disp_title = title_clean if title_clean.startswith("[") else f"[{org_code} · {sub_type}] {title_clean}"
    region = _infer_region(title_clean, region_hint, "전국")
    mdom, category, stage_db = _classify_public_corp_domain(title_clean, sub_type, agency)

    rev_d = _norm_date(review_date)
    if end_date:
        comp_d = _norm_date(end_date)
        comp_type = "공고마감일"
    else:
        try:
            comp_d = (datetime.strptime(rev_d, "%Y-%m-%d") + timedelta(days=30)).strftime("%Y-%m-%d")
        except Exception:
            comp_d = rev_d
        comp_type = "단계예상일"

    desc = " | ".join([x for x in summary_lines if x])[:260]
    orig_content = (
        f"■ 공고명: {title_clean}\n"
        f"■ 공고기관: {agency} ({source})\n"
        f"■ 공고구분: {sub_type}\n"
        f"■ 공고번호: {notice_no}\n"
        f"■ 대상지역: {region}\n"
        f"■ 공고일(검토일): {rev_d}\n"
        f"■ 마감일(완료일): {comp_d} ({comp_type})\n"
        f"■ 공식 원문 URL: {url}\n\n"
        f"[공고 핵심 안내]\n{desc}\n"
    )

    proc_info = classify_process_step(
        map_domain=mdom,
        category=category,
        title=title_clean,
        description=desc,
        source=source,
        stage=stage_db,
        original_excerpt=orig_content[:500],
    )
    proc_track = proc_info.get("track_key") or ("INDUSTRIAL" if mdom == "INDUSTRIAL" else ("SOC" if mdom in ("ROAD", "RAIL") else "HOUSING"))
    proc_step = int(proc_info.get("current_step") or 7)
    # 토지보상·감정평가는 6단계(HOUSING) / 5단계(INDUSTRIAL), 분양·입주자모집·임대는 7단계(착공·분양/분양·준공) 보정
    if any(w in title_clean for w in ("보상", "감정평가", "손실보상", "이주대책")):
        proc_step = 5 if proc_track == "INDUSTRIAL" else (6 if proc_track == "HOUSING" else 7)
    elif any(w in title_clean for w in ("분양", "입주자모집", "임대", "본청약", "전세", "공급 공고")):
        proc_step = 7

    fp_raw = f"{org_code}::{notice_no or title_clean[:60]}"
    dkey = f"PUBCORP::{org_code}::{hashlib.sha1(fp_raw.encode('utf-8')).hexdigest()[:16]}"

    score, stars = compute_calibrated_importance(
        title=disp_title,
        category=category,
        stage=stage_db,
        source=source,
        review_date=rev_d,
        completion_date=comp_d,
        completion_type=comp_type,
        agency=agency,
        map_domain=mdom,
        dedup_key=dkey,
        status_label=f"공식공고 · {sub_type}",
        description=desc,
        url=url,
        process_step=proc_step,
    )

    lat, lng, _ = resolve_region_coords(region, title_clean, ",".join(extra_kw))
    kw_set = []
    for k in [org_code, agency, sub_type, region, category] + extra_kw:
        ks = str(k or "").strip()
        if ks and ks not in kw_set:
            kw_set.append(ks)

    return {
        "title": disp_title[:180],
        "source": source,
        "scanned_date": rev_d,
        "keywords": ",".join(kw_set)[:450],
        "status_label": f"공공기관 공식공고 · {sub_type}",
        "description": desc,
        "url": url,
        "region": region,
        "category": category,
        "importance_stars": stars,
        "latitude": lat,
        "longitude": lng,
        "stage": stage_db,
        "review_date": rev_d,
        "completion_date": comp_d,
        "completion_type": comp_type,
        "importance_score": score,
        "agency": agency,
        "notice_no": notice_no[:60],
        "original_content": orig_content,
        "attachments_json": "[]",
        "dedup_key": dkey,
        "map_domain": mdom,
        "process_track": proc_track,
        "process_step": proc_step,
    }


# =============================================================================
# 1. LH 한국토지주택공사 (청약플러스 분양·임대·토지/산단 + 본사 공모/공공주택/보상)
# =============================================================================
def crawl_lh_notices(session: requests.Session) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    seen = set()

    # 1-A. LH 청약플러스 (분양주택 mi=1027, 임대주택 mi=1026, 토지·산단 mi=1062) — GET 1페이지에 최대 50건 전체 반환
    lh_boards = [
        ("1027", "분양주택", ["LH", "한국토지주택공사", "공공분양", "분양주택", "입주자모집"]),
        ("1026", "임대주택", ["LH", "한국토지주택공사", "임대주택", "공공임대", "매입임대", "행복주택"]),
        ("1062", "토지·산단공급", ["LH", "한국토지주택공사", "토지공급", "산업단지", "택지", "토지보상"]),
    ]
    for mi, label, base_kw in lh_boards:
        try:
            r = session.get(
                f"https://apply.lh.or.kr/lhapply/apply/wt/wrtanc/selectWrtancList.do?mi={mi}",
                timeout=16,
                verify=False,
            )
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            rows = soup.select("table tbody tr")
            for tr in rows:
                tds = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
                if len(tds) < 6:
                    continue
                a = tr.find("a")
                sub_cat = tds[1] or label
                raw_title = (a.get_text(" ", strip=True) if a else tds[2]) or tds[2]
                if _is_noise(raw_title, strict_positive=False):
                    continue
                reg_col = tds[3] if len(tds) > 3 else ""
                rev_col = tds[5] if len(tds) > 5 else ""
                end_col = tds[6] if len(tds) > 6 else ""
                st_col = tds[7] if len(tds) > 7 else ""

                pan_id = (a.get("data-id1") if a else "") or ""
                id2 = (a.get("data-id2") if a else "") or ""
                id3 = (a.get("data-id3") if a else "") or ""
                id4 = (a.get("data-id4") if a else "") or ""
                uniq = pan_id or f"{mi}:{_clean_title(raw_title)[:45]}"
                if uniq in seen:
                    continue
                seen.add(uniq)

                if pan_id:
                    detail_url = (
                        f"https://apply.lh.or.kr/lhapply/apply/wt/wrtanc/selectWrtancInfo.do"
                        f"?panId={urllib.parse.quote(pan_id)}&ccrCnntSysDsCd={urllib.parse.quote(id2)}"
                        f"&uppAisTpCd={urllib.parse.quote(id3)}&aisTpCd={urllib.parse.quote(id4)}&mi={mi}"
                    )
                else:
                    detail_url = f"https://apply.lh.or.kr/lhapply/apply/wt/wrtanc/selectWrtancList.do?mi={mi}"

                items.append(_build_record(
                    org_code="LH",
                    source="공공기관 · LH 한국토지주택공사",
                    agency="한국토지주택공사(LH)",
                    raw_title=raw_title,
                    sub_type=sub_cat,
                    url=detail_url,
                    region_hint=reg_col,
                    review_date=rev_col,
                    end_date=end_col if re.search(r"20\d{2}", end_col) else None,
                    notice_no=f"LH-{pan_id}" if pan_id else f"LH-{mi}-{hashlib.md5(raw_title.encode('utf-8')).hexdigest()[:8]}",
                    summary_lines=[
                        f"LH 청약플러스 {label}({sub_cat})",
                        f"지역: {reg_col}" if reg_col else "",
                        f"상태: {st_col}" if st_col else "",
                        f"공고일: {rev_col}",
                        f"마감일: {end_col}" if end_col else "",
                    ],
                    extra_kw=base_kw + [sub_cat],
                ))
        except Exception as e:
            logger.warning(f"[PublicCorp LH mi={mi}] {e}")

    # 1-B. LH 본사 공모·공지 (bid=0034: 민간참여 공공주택, 주거재생혁신지구, 토지보상/산단 공모)
    for pg in range(1, 5):
        try:
            r = session.get(
                "https://www.lh.or.kr/board.es",
                params={"mid": "a10501000000", "bid": "0034", "nPage": str(pg)},
                timeout=12,
                verify=False,
            )
            if r.status_code != 200:
                break
            soup = BeautifulSoup(r.text, "html.parser")
            for tr in soup.select("table tbody tr"):
                tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                if len(tds) < 5:
                    continue
                dept = tds[1]
                raw_title = tds[3]
                rev_col = tds[4]
                if _is_noise(raw_title, strict_positive=True):
                    continue
                a = tr.find("a")
                onc = (a.get("onclick") if a else "") or ""
                m_no = re.search(r"goView3\('(\d+)'", onc)
                list_no = m_no.group(1) if m_no else ""
                uniq = f"lh34:{list_no or raw_title[:40]}"
                if uniq in seen:
                    continue
                seen.add(uniq)
                detail_url = (
                    f"https://www.lh.or.kr/board.es?mid=a10501000000&bid=0034&act=view&list_no={list_no}"
                    if list_no else "https://www.lh.or.kr/board.es?mid=a10501000000&bid=0034"
                )
                sub_t = "토지보상·산단" if any(k in raw_title for k in ("보상", "산업단지", "산단")) else "민간참여·공공주택공모"
                items.append(_build_record(
                    org_code="LH",
                    source="공공기관 · LH 한국토지주택공사",
                    agency=f"한국토지주택공사(LH {dept})" if dept else "한국토지주택공사(LH)",
                    raw_title=raw_title,
                    sub_type=sub_t,
                    url=detail_url,
                    region_hint=dept,
                    review_date=rev_col,
                    end_date=None,
                    notice_no=f"LH-B34-{list_no}" if list_no else f"LH-B34-{len(items)}",
                    summary_lines=[f"LH 본사 공식 공모·공고 ({dept})", f"게시일: {rev_col}", _clean_title(raw_title)],
                    extra_kw=["LH", "한국토지주택공사", "토지보상", "산업단지", "공공주택", sub_t],
                ))
        except Exception as e:
            logger.warning(f"[PublicCorp LH bid=0034 pg={pg}] {e}")
            break

    return items


# =============================================================================
# 2. SH 서울주택도시공사 (주택분양·임대·장기전세/미리내집·보상/이주·토지)
# =============================================================================
def crawl_sh_notices(session: requests.Session) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    seen = set()
    base_url = "https://www.i-sh.co.kr/main/lay2/program/S1T294C295/www/brd/m_241/list.do"

    for pg in range(1, 5):
        try:
            r = session.get(base_url, params={"page": str(pg)}, timeout=14, verify=False)
            if r.status_code != 200:
                break
            soup = BeautifulSoup(r.text, "html.parser")
            for tr in soup.select("table tbody tr"):
                tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                if len(tds) < 4:
                    continue
                if not re.match(r"^(\d+|공지)$", tds[0]):
                    continue
                a = tr.find("a")
                if not a:
                    continue
                raw_title = a.get_text(" ", strip=True)
                if _is_noise(raw_title, strict_positive=False):
                    continue
                onc = a.get("onclick") or ""
                m_seq = re.search(r"getDetailView\('(\d+)'\)", onc)
                seq = m_seq.group(1) if m_seq else ""
                uniq = f"sh:{seq or raw_title[:40]}"
                if uniq in seen:
                    continue
                seen.add(uniq)

                dept = tds[2] if len(tds) > 2 else "서울주택도시공사"
                rev_col = tds[3] if len(tds) > 3 else ""
                if not re.search(r"20\d{2}", rev_col):
                    for tdv in tds:
                        if re.search(r"20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2}", tdv):
                            rev_col = tdv
                            break
                detail_url = (
                    f"https://www.i-sh.co.kr/main/lay2/program/S1T294C295/www/brd/m_241/view.do?seq={seq}"
                    if seq else base_url
                )
                sub_t = "보상·이주" if any(k in raw_title for k in ("보상", "이주", "수용")) else (
                    "임대·장기전세" if any(k in raw_title for k in ("임대", "전세", "행복주택", "미리내집")) else (
                        "공공분양·토지" if any(k in raw_title for k in ("분양", "토지", "용지", "상가")) else "공고·공지"
                    )
                )
                items.append(_build_record(
                    org_code="SH",
                    source="공공기관 · SH 서울주택도시공사",
                    agency=f"서울주택도시공사(SH {dept})" if dept else "서울주택도시공사(SH)",
                    raw_title=raw_title,
                    sub_type=sub_t,
                    url=detail_url,
                    region_hint="서울특별시",
                    review_date=rev_col,
                    end_date=None,
                    notice_no=f"SH-{seq}" if seq else f"SH-{tds[0]}",
                    summary_lines=[f"SH 서울주택도시공사 공식 공고 ({dept})", f"구분: {sub_t}", f"게시일: {rev_col}"],
                    extra_kw=["SH", "서울주택도시공사", "서울", sub_t],
                ))
        except Exception as e:
            logger.warning(f"[PublicCorp SH pg={pg}] {e}")
            break

    return items


# =============================================================================
# 3. GH 경기주택도시공사 (분양·임대·산업단지·지식산업센터·토지)
# =============================================================================
def crawl_gh_notices(session: requests.Session) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    seen = set()
    base_url = "https://www.gh.or.kr/gh/announcement-of-salerental001.do"

    for offset in (0, 10, 20, 30, 40):
        try:
            r = session.get(base_url, params={"mode": "list", "article.offset": str(offset)}, timeout=14, verify=False)
            if r.status_code != 200:
                break
            soup = BeautifulSoup(r.text, "html.parser")
            for tr in soup.select("table tbody tr"):
                tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                if len(tds) < 5:
                    continue
                a = tr.find("a", href=True)
                if not a:
                    continue
                sub_cat = tds[1] or "분양·임대"
                raw_title = a.get_text(" ", strip=True)
                if _is_noise(raw_title, strict_positive=False):
                    continue
                href = a["href"]
                m_art = re.search(r"articleNo=(\d+)", href)
                art_no = m_art.group(1) if m_art else ""
                uniq = f"gh:{art_no or raw_title[:40]}"
                if uniq in seen:
                    continue
                seen.add(uniq)

                dept = tds[3] if len(tds) > 3 else "경기주택도시공사"
                rev_col = tds[4] if len(tds) > 4 else ""
                detail_url = f"{base_url}?mode=view&articleNo={art_no}" if art_no else urllib.parse.urljoin(base_url, href)

                items.append(_build_record(
                    org_code="GH",
                    source="공공기관 · GH 경기주택도시공사",
                    agency=f"경기주택도시공사(GH {dept})" if dept else "경기주택도시공사(GH)",
                    raw_title=raw_title,
                    sub_type=sub_cat,
                    url=detail_url,
                    region_hint="경기도",
                    review_date=rev_col,
                    end_date=None,
                    notice_no=f"GH-{art_no}" if art_no else f"GH-{tds[0]}",
                    summary_lines=[f"GH 경기주택도시공사 {sub_cat} 공고 ({dept})", f"게시일: {rev_col}"],
                    extra_kw=["GH", "경기주택도시공사", "경기도", sub_cat],
                ))
        except Exception as e:
            logger.warning(f"[PublicCorp GH offset={offset}] {e}")
            break

    return items


# =============================================================================
# 4. 한국부동산원 (청약홈 APT 분양·공공분양·잔여세대 + 부동산원 보상정보 감정평가)
# =============================================================================
def crawl_reb_and_applyhome(session: requests.Session) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    seen = set()

    # 4-A. 청약홈 APT 분양정보 (공공분양·민영분양·본청약 — 고양창릉 등 포함!)
    ah_url = "https://www.applyhome.co.kr/ai/aia/selectAPTLttotPblancListView.do"
    for pg in range(1, 6):
        try:
            r = session.post(ah_url, data={"pageIndex": str(pg)}, timeout=14, verify=False)
            if r.status_code != 200:
                break
            soup = BeautifulSoup(r.text, "html.parser")
            rows = soup.select("table tbody tr")
            if not rows:
                break
            for tr in rows:
                tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                if len(tds) < 8:
                    continue
                reg_col, house_se, supply_se, house_nm = tds[0], tds[1], tds[2], tds[3]
                builder = tds[4] if len(tds) > 4 else ""
                rev_col = tds[6] if len(tds) > 6 else ""
                period_col = tds[7] if len(tds) > 7 else ""
                if not house_nm or len(house_nm) < 3:
                    continue
                uniq = f"ah_apt:{house_nm}:{rev_col}"
                if uniq in seen:
                    continue
                seen.add(uniq)

                m_end = re.search(r"~\s*(20\d{2}-\d{2}-\d{2})", period_col)
                end_d = m_end.group(1) if m_end else None
                sub_t = f"청약홈 {house_se}·{supply_se}"
                items.append(_build_record(
                    org_code="한국부동산원",
                    source="공공기관 · 한국부동산원(청약·보상)",
                    agency="한국부동산원(청약홈)",
                    raw_title=f"[{house_se}·{supply_se}] {house_nm}",
                    sub_type=sub_t,
                    url=ah_url,
                    region_hint=reg_col,
                    review_date=rev_col,
                    end_date=end_d,
                    notice_no=f"AH-{rev_col.replace('-', '')}-{hashlib.md5(house_nm.encode('utf-8')).hexdigest()[:5].upper()}",
                    summary_lines=[
                        f"한국부동산원 청약홈 {house_se} {supply_se}",
                        f"지역: {reg_col}",
                        f"시공/시행: {builder[:45]}" if builder else "",
                        f"청약접수: {period_col}" if period_col else "",
                    ],
                    extra_kw=["한국부동산원", "청약홈", "공공분양" if "국민" in house_se or "공공" in house_nm else "분양주택", house_se, supply_se, reg_col],
                ))
        except Exception as e:
            logger.warning(f"[PublicCorp ApplyHome APT pg={pg}] {e}")
            break

    # 4-B. 청약홈 APT 잔여세대·무순위 (최근 2페이지)
    rem_url = "https://www.applyhome.co.kr/ai/aia/selectAPTRemndrLttotPblancListView.do"
    for pg in range(1, 3):
        try:
            r = session.post(rem_url, data={"pageIndex": str(pg)}, timeout=12, verify=False)
            if r.status_code != 200:
                break
            soup = BeautifulSoup(r.text, "html.parser")
            for tr in soup.select("table tbody tr"):
                tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                if len(tds) < 6:
                    continue
                reg_col, supply_se, house_nm, builder, rev_col, period_col = tds[0], tds[1], tds[2], tds[3], tds[4], tds[5]
                if not house_nm or len(house_nm) < 3:
                    continue
                uniq = f"ah_rem:{house_nm}:{rev_col}"
                if uniq in seen:
                    continue
                seen.add(uniq)
                m_end = re.search(r"~\s*(20\d{2}-\d{2}-\d{2})", period_col)
                end_d = m_end.group(1) if m_end else None
                items.append(_build_record(
                    org_code="한국부동산원",
                    source="공공기관 · 한국부동산원(청약·보상)",
                    agency="한국부동산원(청약홈)",
                    raw_title=f"[청약홈 {supply_se}] {house_nm}",
                    sub_type=f"청약홈 {supply_se}",
                    url=rem_url,
                    region_hint=reg_col,
                    review_date=rev_col,
                    end_date=end_d,
                    notice_no=f"AHR-{rev_col.replace('-', '')}-{hashlib.md5(house_nm.encode('utf-8')).hexdigest()[:5].upper()}",
                    summary_lines=[f"청약홈 {supply_se} 공급공고", f"지역: {reg_col}", f"사업주체: {builder[:40]}", f"접수기간: {period_col}"],
                    extra_kw=["한국부동산원", "청약홈", "무순위", "분양주택", reg_col],
                ))
        except Exception as e:
            logger.warning(f"[PublicCorp ApplyHome Remndr pg={pg}] {e}")
            break

    # 4-C. 한국부동산원 보상정보 (감정평가법인등 선정 공고 — GTX·고속도로·국도·택지·산단 보상!)
    reb_url = "https://www.reb.or.kr/reb/na/ntt/selectNttList.do"
    for pg in range(1, 4):
        try:
            r = session.get(
                reb_url,
                params={"mi": "9582", "bbsId": "1142", "currPage": str(pg)},
                timeout=12,
                verify=False,
            )
            if r.status_code != 200:
                break
            soup = BeautifulSoup(r.text, "html.parser")
            for tr in soup.select("table tbody tr"):
                tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                if len(tds) < 3:
                    continue
                seq_no = tds[0]
                raw_title = tds[1]
                rev_col = tds[2]
                if not raw_title or _is_noise(raw_title, strict_positive=False):
                    continue
                # 하천정비·소하천 등 비부동산 보상 제외
                if any(nw in raw_title for nw in ("하천정비", "소하천", "재해복구", "저수지", "배수개선")):
                    continue
                uniq = f"reb_bosang:{seq_no}:{raw_title[:35]}"
                if uniq in seen:
                    continue
                seen.add(uniq)
                items.append(_build_record(
                    org_code="한국부동산원",
                    source="공공기관 · 한국부동산원(청약·보상)",
                    agency="한국부동산원(보상수탁)",
                    raw_title=f"[토지보상 감정평가] {raw_title}",
                    sub_type="토지보상·감정평가",
                    url="https://www.reb.or.kr/reb/na/ntt/selectNttList.do?mi=9582&bbsId=1142",
                    region_hint=raw_title,
                    review_date=rev_col,
                    end_date=None,
                    notice_no=f"REB-BS-{seq_no}",
                    summary_lines=[f"한국부동산원 보상정보 (감정평가법인 선정 공고)", f"공고일: {rev_col}", raw_title],
                    extra_kw=["한국부동산원", "토지보상", "보상계획", "감정평가", "손실보상"],
                ))
        except Exception as e:
            logger.warning(f"[PublicCorp REB bosang pg={pg}] {e}")
            break

    return items


# =============================================================================
# 5. HUG 주택도시보증공사 (분양/임대보증·주택공급 펀드·전세피해·공공지원임대)
# =============================================================================
def crawl_hug_notices(session: requests.Session) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    seen = set()
    base_url = "https://www.khug.or.kr/hug/web/cs/no/csno000001.jsp"

    for pg in range(1, 4):
        try:
            r = session.get(base_url, params={"page": str(pg)}, timeout=14, verify=False)
            if r.status_code != 200:
                break
            soup = BeautifulSoup(r.text, "html.parser")
            for tr in soup.select("table tbody tr"):
                tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                if len(tds) < 4:
                    continue
                a = tr.find("a", href=True)
                if not a:
                    continue
                raw_title = a.get_text(" ", strip=True)
                if _is_noise(raw_title, strict_positive=True):
                    continue
                href = a["href"]
                detail_url = urllib.parse.urljoin("https://www.khug.or.kr", href)
                m_seq = re.search(r"(?:seq|no|b_idx|bbs_seq|ntt_id|article_no)=(\d+)", href, re.I)
                seq = m_seq.group(1) if m_seq else ""
                title_hash = hashlib.md5(_clean_title(raw_title).encode("utf-8")).hexdigest()[:8].upper()
                uniq = f"hug:{seq or title_hash}"
                if uniq in seen:
                    continue
                seen.add(uniq)

                rev_col = ""
                for tdv in tds:
                    if re.search(r"20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2}", tdv):
                        rev_col = tdv
                        break
                sub_t = "보증·주택공급" if any(k in raw_title for k in ("보증", "펀드", "리츠", "기금", "주택공급", "민간임대")) else "공고·안내"
                items.append(_build_record(
                    org_code="HUG",
                    source="공공기관 · HUG 주택도시보증공사",
                    agency="주택도시보증공사(HUG)",
                    raw_title=raw_title,
                    sub_type=sub_t,
                    url=detail_url,
                    region_hint="전국",
                    review_date=rev_col,
                    end_date=None,
                    notice_no=f"HUG-{seq}" if seq else f"HUG-{title_hash}",
                    summary_lines=[f"HUG 주택도시보증공사 공식 공고 ({sub_t})", f"게시일: {rev_col}", _clean_title(raw_title)],
                    extra_kw=["HUG", "주택도시보증공사", "분양보증", "임대보증", "공공주택", sub_t],
                ))
        except Exception as e:
            logger.warning(f"[PublicCorp HUG pg={pg}] {e}")
            break

    return items


# =============================================================================
# 통합 실행 및 DB 멱등 UPSERT
# =============================================================================
def crawl_public_corp_notices(conn: Optional[sqlite3.Connection] = None) -> Dict[str, Any]:
    """
    LH · SH · GH · 한국부동산원(청약홈·보상) · HUG 공식 공고 통합 수집 및 DB UPSERT.
    """
    session = _make_session()
    org_counts: Dict[str, int] = {}
    all_items: List[Dict[str, Any]] = []
    seen_dk = set()

    collectors = [
        ("LH", crawl_lh_notices),
        ("SH", crawl_sh_notices),
        ("GH", crawl_gh_notices),
        ("REB_ApplyHome", crawl_reb_and_applyhome),
        ("HUG", crawl_hug_notices),
    ]
    for cname, fn in collectors:
        try:
            batch = fn(session)
            org_counts[cname] = len(batch)
            for it in batch:
                dk = it["dedup_key"]
                if dk not in seen_dk:
                    seen_dk.add(dk)
                    all_items.append(it)
        except Exception as e:
            logger.warning(f"[PublicCorp {cname} failed] {e}")
            org_counts[cname] = 0

    inserted = 0
    updated = 0
    if conn is not None and all_items:
        cur = conn.cursor()
        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        existing = {
            dk: rid
            for rid, dk in cur.execute("SELECT id, dedup_key FROM detected_issues WHERE dedup_key LIKE 'PUBCORP::%'").fetchall()
            if dk
        }
        ins_rows = []
        upd_rows = []
        for it in all_items:
            if it["dedup_key"] in existing:
                upd_rows.append((
                    it["title"], it["source"], it["scanned_date"], it["keywords"], it["status_label"],
                    it["description"], it["url"], it["region"], it["category"], it["importance_stars"],
                    it["latitude"], it["longitude"], it["stage"], it["review_date"], it["completion_date"],
                    it["completion_type"], it["importance_score"], it["agency"], it["notice_no"],
                    it["original_content"], it["map_domain"], it["process_track"], it["process_step"],
                    now_ts, existing[it["dedup_key"]],
                ))
            else:
                ins_rows.append((
                    it["title"], it["source"], it["scanned_date"], it["keywords"], it["status_label"],
                    it["description"], it["url"], it["region"], it["category"], it["importance_stars"],
                    it["latitude"], it["longitude"], 1, it["stage"], it["review_date"],
                    it["completion_date"], it["completion_type"], it["importance_score"],
                    it["agency"], it["notice_no"], it["original_content"], it["attachments_json"],
                    it["dedup_key"], it["map_domain"], it["process_track"], it["process_step"], now_ts,
                ))
        if ins_rows:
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
                ins_rows,
            )
            inserted = len(ins_rows)
        if upd_rows:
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
                upd_rows,
            )
            updated = len(upd_rows)
        conn.commit()

    return {
        "total": len(all_items),
        "inserted": inserted,
        "updated": updated,
        "by_org": org_counts,
        "items": all_items,
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    from crawler.early_detection_crawler import DB_PATH, ensure_detected_issues_schema
    from crawler.issue_scanner import ensure_map_domain_column_and_backfill

    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=60000;")
    ensure_detected_issues_schema(conn)
    ensure_map_domain_column_and_backfill(conn)
    res = crawl_public_corp_notices(conn)
    conn.close()
    print(f"PUBCORP_TOTAL={res['total']} inserted={res['inserted']} updated={res['updated']} by_org={res['by_org']}")
    for x in res["items"][:15]:
        print(" ", x["review_date"], "|", x["source"], "|", x["map_domain"], "|", f"★{x['importance_stars']}", "|", x["title"][:65])
