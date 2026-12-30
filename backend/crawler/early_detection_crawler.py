# -*- coding: utf-8 -*-
"""
부동산·도시·철도·도로·택지·산단·재개발(EIASS/지정) 조기감지 실데이터 크롤러
- 100% 실제 공식 포털(KDI PIMAC, EIASS 환경영향평가, 서울시 고시공고/입찰용역, 인천시 고시공고,
  경기도/지자체, 나라장터 G2B)에서 실제 공고·원문·클릭 가능한 원본 URL 수집
- 4단계 조기감지 파이프라인:
    1단계_구상발주   (고시 2~5년 전: 타당성조사·기본구상·기본계획 용역발주/입찰)
    2단계_타당성환경 (고시 1~2년 전: KDI 예비타당성/타당성재조사, EIASS 전략·환경영향평가)
    3단계_입안열람   (고시 3~6개월 전: 도시관리계획/지구단위계획/정비구역 지정 열람공고·주민공람)
    4단계_설계보상   (고시 직후~착공: 지형도면 고시, 실시계획인가, 기본·실시설계, 보상계획)
- 6대 주제:
    철도·광역교통, 도로·IC, 도시계획·시설, 택지·도시개발, 산업단지, 재개발·재건축
"""
import os
import re
import ssl
import html as html_lib
import json
import time
import hashlib
import logging
import sqlite3
import urllib.request
import urllib.parse
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
DB_PATH = os.path.join(BASE_DIR, 'data', 'map_data.db')
ENV_PATH = os.path.join(BASE_DIR, '.env')


def _load_env_file():
    if not os.path.exists(ENV_PATH):
        return
    try:
        with open(ENV_PATH, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                k, v = line.split('=', 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception:
        pass


_load_env_file()

SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE

DEFAULT_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'ko-KR,ko;q=0.9,en-US;q=0.8',
}

# 6대 주제 정의
VALID_CATEGORIES = [
    "철도·광역교통",
    "도로·IC",
    "도시계획·시설",
    "택지·도시개발",
    "산업단지",
    "재개발·재건축",
]

# 4단계 파이프라인 정의
STAGE_META = {
    "1단계_구상발주": {"order": 1, "label": "1단계 [구상·용역발주]", "lead": "고시 2~5년 전", "default_days": 180},
    "2단계_타당성환경": {"order": 2, "label": "2단계 [타당성·환경평가]", "lead": "고시 1~2년 전", "default_days": 120},
    "3단계_입안열람": {"order": 3, "label": "3단계 [입안·열람공고]", "lead": "고시 3~6개월 전", "default_days": 60},
    "4단계_설계보상": {"order": 4, "label": "4단계 [설계·보상착수]", "lead": "고시 직후~착공", "default_days": 90},
}

# 잡음(유지보수·행정잡무) 제거 키워드
NEGATIVE_KEYWORDS = [
    "무연고", "사망자", "채용", "기간제", "공무직", "임기제", "합격자", "시험",
    "폐업신고", "등록말소", "행정처분", "영업정지", "과태료", "압류", "공매처분",
    "차선도색", "제설", "가로등", "보안등", "CCTV", "폐쇄회로", "청소", "방역",
    "소독", "급식", "식자재", "의약품", "물품구매", "전산유지보수", "SW 유지보수",
    "홈페이지 유지보수", "행사 대행", "축제", "홍보영상", "인쇄물", "포스터",
    "어린이집", "경로당", "요양원", "위탁운영", "입찰참가자격", "부정당업자",
    "상속인 없는", "분실", "습득", "유기동물", "현수막", "간판정비",
    "안전점검 수행기관", "감리자 모집", "표지판 정비", "보도블록 보수",
    "아스팔트 덧씌우기", "배수로 준설", "하수관로 준설", "수목 전지",
]

# 긍정 개발·SOC 핵심 키워드 (최소 1개 이상 매칭되어야 채택)
POSITIVE_CORE_KEYWORDS = [
    "철도", "지하철", "경전철", "트램", "GTX", "도시철도", "광역철도", "역세권", "환승", "신설역", "복선",
    "고속도로", "국도", "국지도", "광역도로", "도로개설", "도로확장", "도로기본계획", "도로구역", "나들목", "IC", "JCT", "지하도로", "우회도로", "교량", "터널", "도시계획도로",
    "도시관리계획", "도시군관리계획", "지구단위계획", "특별계획구역", "도시계획시설", "개발행위허가", "장기미집행", "용도지역", "복합개발", "수변공간", "공원조성", "도시기본계획",
    "택지", "공공주택지구", "도시개발", "신도시", "주거단지", "보금자리", "공공택지", "뉴타운", "재정비촉진",
    "공공주택", "공공분양", "분양주택", "임대주택", "공공임대", "국민임대", "행복주택", "영구임대", "장기전세", "미리내집",
    "매입임대", "전세임대", "든든전세", "통합공공임대", "신혼희망타운", "지분적립형", "뉴:홈", "입주자모집", "본청약", "사전청약",
    "민간참여 공공주택", "고양창릉", "하남교산", "남양주왕숙", "부천대장", "인천계양", "광명시흥",
    "산업단지", "산업공단", "일반산업단지", "국가산업단지", "첨단산업", "반도체", "클러스터", "물류단지", "경제자유구역", "지식산업", "데이터센터",
    "재개발", "재건축", "정비구역", "정비계획", "주택재개발", "주택재건축", "가로주택", "모아타운", "신속통합기획", "노후계획도시", "선도지구",
    "예비타당성", "타당성재조사", "전략환경영향평가", "환경영향평가", "시설사업 기본계획", "사업인정", "지형도면", "실시계획",
    "토지보상", "보상계획", "보상열람", "지장물", "이주대책", "협의보상", "수용재결", "손실보상",
    "한국토지주택공사", "LH", "서울주택도시공사", "SH", "경기주택도시공사", "GH", "인천도시공사", "iH", "한국부동산원", "청약홈", "주택도시보증공사", "HUG",
]


def http_fetch(url: str, data: Optional[bytes] = None, timeout: int = 14, headers: Optional[Dict[str, str]] = None) -> str:
    hdr = dict(DEFAULT_HEADERS)
    if headers:
        hdr.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdr)
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
        raw = resp.read()
        for enc in ('utf-8', 'cp949', 'euc-kr'):
            try:
                return raw.decode(enc)
            except Exception:
                continue
        return raw.decode('utf-8', errors='ignore')


def normalize_date(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    s = str(raw).strip()
    # YYYY-MM-DD or YYYY.MM.DD or YYYY/MM/DD
    m = re.search(r'(20\d{2})[.\-/년\s]+(\d{1,2})[.\-/월\s]+(\d{1,2})', s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    # YYYY.MM (e.g. KDI report 2026.09)
    m2 = re.search(r'(20\d{2})[.\-/년\s]+(\d{1,2})(?!\d)', s)
    if m2:
        y, mo = int(m2.group(1)), int(m2.group(2))
        if 1 <= mo <= 12:
            return f"{y:04d}-{mo:02d}-15"
    return None


def parse_date_range(text: str) -> Tuple[Optional[str], Optional[str]]:
    """'2026.11.24 ~ 2026.12.23' 등에서 (시작일, 종료일) 추출"""
    if not text:
        return None, None
    m = re.search(
        r'(20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2})\s*[~\-부터]\s*(20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2})',
        text
    )
    if m:
        return normalize_date(m.group(1)), normalize_date(m.group(2))
    return None, None


def is_noise_notice(title: str, body: str = "") -> bool:
    t = (title or "").strip()
    if len(t) < 6:
        return True
    for neg in NEGATIVE_KEYWORDS:
        if neg in t:
            return True
    # 긍정 핵심 키워드가 제목 또는 본문에 하나라도 있어야 채택
    hay = f"{t} {(body or '')[:500]}"
    if not any(pos in hay for pos in POSITIVE_CORE_KEYWORDS):
        return True
    return False


def classify_category(title: str, body: str = "", extra_hint: str = "") -> str:
    t = f"{title} {extra_hint}".strip()
    hay = f"{t} {(body or '')[:600]}"

    # 1) 철도·광역교통
    if any(k in t for k in ["철도", "지하철", "경전철", "트램", "GTX", "도시철도", "광역철도", "신설역", "복선전철", "위례신사", "서부선", "신분당", "광역급행", "환승센터", "복합환승"]):
        return "철도·광역교통"

    # 2) 도로·IC
    if any(k in t for k in ["고속도로", "국도", "국지도", "지방도", "광역도로", "도로기본계획", "도로개설", "도로확장", "도로구역", "농어촌도로", "도시계획도로", "나들목", "IC", "JCT", "지하도로", "우회도로", "교량", "터널", "연결도로", "진입도로"]):
        return "도로·IC"

    # 3) 재개발·재건축 (EIASS/공식 정비구역·정비계획·재정비촉진·노후계획도시)
    if any(k in t for k in ["재개발", "재건축", "정비구역", "정비계획", "주택정비", "재정비촉진", "모아타운", "가로주택", "신속통합기획", "노후계획도시", "선도지구", "특별정비구역", "시장정비"]):
        return "재개발·재건축"

    # 4) 산업단지
    if any(k in t for k in ["산업단지", "산업공단", "일반산업단지", "국가산업단지", "첨단산업", "반도체", "클러스터", "물류단지", "경제자유구역", "테크노밸리", "데이터센터", "농공단지", "산업유통", "지식산업센터"]):
        return "산업단지"

    # 5) 택지·도시개발
    if any(k in t for k in [
        "택지", "공공주택지구", "공공주택", "공공분양", "임대주택", "공공임대", "국민임대", "행복주택",
        "장기전세", "미리내집", "매입임대", "전세임대", "신혼희망타운", "지분적립형", "입주자모집", "본청약",
        "도시개발", "신도시", "보금자리", "주거단지", "공공지원민간임대", "주택건설사업", "복합용지", "택지개발",
        "고양창릉", "하남교산", "남양주왕숙", "부천대장", "인천계양",
    ]):
        return "택지·도시개발"

    # 6) 본문 2차 판별
    if any(k in hay for k in ["광역철도", "도시철도", "예비타당성조사: 철도"]):
        return "철도·광역교통"
    if any(k in hay for k in ["예비타당성조사: 도로", "고속국도", "도로건설"]):
        return "도로·IC"
    if any(k in hay for k in ["정비구역 지정", "주택재개발", "주택재건축"]):
        return "재개발·재건축"
    if any(k in hay for k in ["일반산업단지", "국가산업단지"]):
        return "산업단지"
    if any(k in hay for k in ["도시개발사업", "공공주택지구"]):
        return "택지·도시개발"

    return "도시계획·시설"


def classify_stage(title: str, source: str = "", body: str = "") -> str:
    t = f"{title} {source}".strip()
    hay = f"{t} {(body or '')[:400]}"

    # 4단계: 지형도면 고시, 실시계획인가, 실시설계, 보상계획, 사업인정
    if any(k in t for k in ["지형도면", "실시계획", "실시설계", "보상계획", "토지보상", "사업인정", "수용재결", "결정 고시", "결정(변경) 고시", "결정 및 지형도면", "지정 및 지형도면", "착공"]):
        return "4단계_설계보상"

    # 2단계: KDI 예비타당성/타당성재조사/민자고시, EIASS 환경영향평가
    if any(k in source for k in ["KDI", "PIMAC", "EIASS", "환경영향평가"]) or any(k in t for k in ["예비타당성", "타당성재조사", "전략환경영향평가", "환경영향평가", "소규모환경영향평가", "시설사업 기본계획 고시", "시설사업기본계획"]):
        return "2단계_타당성환경"

    # 1단계: 나라장터 / 서울시 입찰·용역발주 / 타당성조사·기본구상·기본계획 용역
    if any(k in source for k in ["나라장터", "G2B", "입찰·용역"]) or any(k in t for k in ["타당성조사", "타당성평가", "타당성 검토", "기본구상", "기본계획 수립 용역", "사전규격", "제안서 평가", "기술인평가서", "SOQ", "용역", "입찰공고"]):
        return "1단계_구상발주"

    # 3단계: 열람공고, 주민공람, 공청회, 결정(안), 지정(안), 개발행위허가 제한
    if any(k in hay for k in ["열람공고", "주민공람", "공람공고", "공청회", "주민설명회", "결정(안)", "지정(안)", "개발행위허가 제한", "입안", "행정예고"]):
        return "3단계_입안열람"

    # 기본값: 고시문은 4단계, 공고는 3단계
    if "고시" in t:
        return "4단계_설계보상"
    return "3단계_입안열람"


def compute_completion_date(
    review_date: str,
    explicit_end_date: Optional[str],
    stage: str,
    body: str = ""
) -> Tuple[str, str]:
    """(완료일자 YYYY-MM-DD, 유형: '확정마감일'|'단계예상일') 반환"""
    if explicit_end_date:
        return explicit_end_date, "확정마감일"

    # 본문에서 공람기간/열람기간/마감일 파싱 시도
    if body:
        _, end_dt = parse_date_range(body)
        if end_dt:
            return end_dt, "확정마감일"
        m = re.search(r'(?:마감일|종료일|완료예정|공람만료|열람기간)[^\d]{0,15}(20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2})', body)
        if m:
            dt = normalize_date(m.group(1))
            if dt:
                return dt, "확정마감일"

    # 명시적 마감일이 없으면 검토일 + 단계 표준 소요기간
    try:
        base_dt = datetime.strptime(review_date, "%Y-%m-%d")
    except Exception:
        base_dt = datetime.now()
    days = STAGE_META.get(stage, {}).get("default_days", 90)
    est = (base_dt + timedelta(days=days)).strftime("%Y-%m-%d")
    return est, "단계예상일"


def compute_importance(
    title: str,
    category: str,
    stage: str,
    source: str,
    review_date: str,
    completion_date: str,
    completion_type: str,
    agency: str = "",
    map_domain: str = "",
    dedup_key: str = "",
    status_label: str = "",
    description: str = "",
    url: str = "",
) -> Tuple[int, int]:
    """(importance_score 0~100, importance_stars 1~5) 통합 정밀 채점 엔진 위임"""
    from crawler.importance_scorer import compute_calibrated_importance
    return compute_calibrated_importance(
        title=title,
        category=category,
        stage=stage,
        source=source,
        review_date=review_date,
        completion_date=completion_date,
        completion_type=completion_type,
        agency=agency,
        map_domain=map_domain,
        dedup_key=dedup_key,
        status_label=status_label,
        description=description,
        url=url,
    )


def extract_region_text(title: str, body: str = "", default_region: str = "전국") -> str:
    hay = f"{title} {(body or '')[:300]}"
    # 구체적 시·도 + 시·군·구 패턴 탐색
    m = re.search(
        r'(서울특별시|부산광역시|대구광역시|인천광역시|광주광역시|대전광역시|울산광역시|세종특별자치시|경기도|강원특별자치도|강원도|충청북도|충청남도|전북특별자치도|전라북도|전라남도|경상북도|경상남도|제주특별자치도)\s*([가-힣]{1,5}[시군구])?',
        hay
    )
    if m:
        sido = m.group(1)
        sgg = m.group(2) or ""
        return f"{sido} {sgg}".strip()

    # 서울 자치구 또는 수도권 주요 시·군 단독 표기
    m2 = re.search(
        r'(강남구|서초구|송파구|강동구|용산구|성동구|광진구|동대문구|중랑구|성북구|강북구|도봉구|노원구|은평구|서대문구|마포구|양천구|강서구|구로구|금천구|영등포구|동작구|관악구|종로구|중구|'
        r'수원시|성남시|용인시|고양시|화성시|부천시|남양주시|안산시|평택시|안양시|시흥시|파주시|김포시|의정부시|광주시|하남시|광명시|군포시|양주시|오산시|이천시|안성시|구리시|의왕시|포천시|양평군|여주시|동두천시|과천시|가평군|연천군|'
        r'연수구|남동구|부평구|계양구|서구|미추홀구|중구|동구|강화군|옹진군|'
        r'청라|송도|영종|검단|분당|판교|동탄|위례|교산|왕숙|창릉|대장|계양|광교|목동|여의도|압구정|노량진|잠실|세종로|광화문|'
        r'대구|부산|대전|광주|울산|세종|충남|충북|전북|전남|경북|경남|강원|제주|[가-힣]{2,4}시|[가-힣]{2,4}군)',
        hay
    )
    if m2:
        token = m2.group(1)
        if token.endswith("구") and default_region.startswith("서울"):
            return f"서울특별시 {token}"
        if token.endswith("구") and default_region.startswith("인천"):
            return f"인천광역시 {token}"
        if token in ("청라", "송도", "영종", "검단"):
            return f"인천광역시 ({token})"
        if token in ("세종로", "광화문", "목동", "여의도", "압구정", "노량진", "잠실"):
            return f"서울특별시 ({token})"
        return token
    return default_region


def extract_keywords_str(title: str, category: str, stage: str, region: str) -> str:
    kws = []
    for k in [
        "GTX", "철도", "광역철도", "도시철도", "경전철", "고속도로", "국도", "도로기본계획", "IC",
        "예비타당성", "타당성재조사", "타당성조사", "기본계획", "전략환경영향평가", "환경영향평가",
        "초안공람", "협의결과", "도시관리계획", "지구단위계획", "특별계획구역", "역세권 활성화",
        "지형도면", "열람공고", "주민공람", "공공주택지구", "도시개발", "산업단지", "반도체",
        "재개발", "재건축", "정비구역", "정비계획", "실시계획", "실시설계", "보상계획", "장기미집행",
    ]:
        if k in title and k not in kws:
            kws.append(k)
    if category not in kws:
        kws.insert(0, category)
    if region and region != "전국" and region not in kws:
        kws.append(region.split()[-1])
    return ", ".join(kws[:7])


def make_dedup_key(source: str, notice_no: str, title: str, url: str) -> str:
    base = f"{source}|{notice_no or ''}|{re.sub(r'\\s+', '', title or '')}|{url or ''}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:32]


def clean_text(text: str, max_len: int = 8000) -> str:
    if not text:
        return ""
    text = re.sub(r'\r\n?', '\n', text)
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()[:max_len]


# =====================================================================
# 1. EIASS 환경영향평가정보지원시스템 (전략/환경영향평가 초안공람 + 협의결과)
# =====================================================================
def fetch_eiass_detail(url: str) -> Tuple[str, List[Dict[str, str]], Optional[str]]:
    """EIASS 상세 페이지 원문 + 첨부파일 + 상세위치 추출"""
    try:
        html = http_fetch(url, timeout=12)
        soup = BeautifulSoup(html, "html.parser")
        # 핵심 테이블 및 본문 영역 파싱
        lines = []
        location_hint = None
        for tr in soup.select("table tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            cells = [c for c in cells if c and c != "*"]
            if cells:
                row_txt = " : ".join(cells)
                if len(row_txt) > 3 and row_txt not in lines:
                    lines.append(row_txt)
                    if any(k in row_txt for k in ["시점", "사업위치", "위치", "소재지"]) and not location_hint:
                        location_hint = row_txt
        attachments = []
        for a in soup.select("a[href*='fileDown'], a[onclick*='fileDown'], a[href$='.pdf'], a[href$='.hwp'], a[href$='.hwpx']"):
            fname = a.get_text(" ", strip=True)
            href = a.get("href") or ""
            if fname and len(fname) > 2:
                full_u = urllib.parse.urljoin("https://www.eiass.go.kr", href) if href and not href.startswith("javascript") else url
                attachments.append({"name": fname[:120], "url": full_u})
        content = clean_text("\n".join(lines), 6000)
        if not content:
            main = soup.select_one("#contents, .contents, .sub_cont, main") or soup.body
            content = clean_text(main.get_text("\n", strip=True) if main else "", 5000)
        return content, attachments[:10], location_hint
    except Exception as e:
        logger.warning(f"[EIASS detail error] {url}: {e}")
        return "", [], None


def crawl_eiass(max_items: int = 40) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    endpoints = [
        ("https://www.eiass.go.kr/sys/main/getSperssChoanListNew.do", "전략환경영향평가 초안공람", "2단계_타당성환경"),
        ("https://www.eiass.go.kr/sys/main/getEiassChoanListNew.do", "환경영향평가 초안공람", "2단계_타당성환경"),
        ("https://www.eiass.go.kr/sys/main/getEiassResultListNew.do", "환경영향평가 협의결과", "2단계_타당성환경"),
    ]
    seen_urls = set()

    for ep_url, sub_label, default_stage in endpoints:
        try:
            html = http_fetch(ep_url, data=b"", timeout=14)
            soup = BeautifulSoup(html, "html.parser")
            for li in soup.select("li"):
                a = li.find("a")
                if not a:
                    continue
                href = (a.get("href") or "").strip()
                if not href or href.startswith("#"):
                    continue
                # jsessionid 제거하여 깔끔한 영구 URL 생성
                href_clean = re.sub(r';jsessionid=[^?]+', '', href)
                full_url = urllib.parse.urljoin("https://www.eiass.go.kr", href_clean)
                if full_url in seen_urls:
                    continue
                seen_urls.add(full_url)

                tit_el = a.select_one(".tit")
                cate_el = a.select_one(".cate")
                title_raw = tit_el.get_text(" ", strip=True) if tit_el else a.get_text(" ", strip=True)
                cate_hint = cate_el.get_text(" ", strip=True) if cate_el else ""
                if not title_raw or "없습니다" in title_raw:
                    continue

                meta_lines = [x.get_text(" ", strip=True) for x in a.select("ul li")]
                meta_text = " | ".join(meta_lines)

                agency = ""
                approver = ""
                review_dt = None
                end_dt = None
                for ml in meta_lines:
                    if "협의기관" in ml:
                        agency = ml.split(":", 1)[-1].strip()
                    elif "승인기관" in ml:
                        approver = ml.split(":", 1)[-1].strip()
                    elif "공고일" in ml:
                        review_dt = normalize_date(ml)
                    elif "공람기간" in ml:
                        s_dt, e_dt = parse_date_range(ml)
                        if s_dt and not review_dt:
                            review_dt = s_dt
                        if e_dt:
                            end_dt = e_dt

                # 상세 원문 및 실제 위치 수집
                detail_text, attachments, loc_hint = fetch_eiass_detail(full_url)
                full_title = f"[EIASS {sub_label}] {title_raw}"
                if cate_hint and cate_hint not in title_raw:
                    full_title = f"[EIASS {sub_label}·{cate_hint}] {title_raw}"

                if is_noise_notice(full_title, f"{cate_hint} {detail_text}"):
                    continue

                category = classify_category(f"{title_raw} {cate_hint}", detail_text, cate_hint)
                stage = default_stage
                review_date = review_dt or datetime.now().strftime("%Y-%m-%d")
                completion_date, completion_type = compute_completion_date(review_date, end_dt, stage, detail_text)
                region = extract_region_text(f"{title_raw} {approver} {loc_hint or ''}", detail_text, "전국")

                # 공고번호 추출 (PER_CD 또는 BIZ_CD)
                m_code = re.search(r'(?:PER_CD|BIZ_CD)=([A-Za-z0-9_\-]+)', full_url)
                notice_no = m_code.group(1) if m_code else ""

                source_name = "환경영향평가정보지원시스템 (EIASS)"
                score, stars = compute_importance(
                    full_title, category, stage, source_name, review_date, completion_date, completion_type
                )

                summary_parts = [f"구분: {sub_label}"]
                if cate_hint:
                    summary_parts.append(f"계획유형: {cate_hint}")
                if approver:
                    summary_parts.append(f"승인기관: {approver}")
                if agency:
                    summary_parts.append(f"협의기관: {agency}")
                if loc_hint:
                    summary_parts.append(loc_hint[:140])
                summary_parts.append(f"검토일(공고일): {review_date} / 완료일(공람마감): {completion_date} ({completion_type})")

                orig_body = f"■ 사업명: {title_raw}\n■ 구분: {sub_label} ({cate_hint or '환경평가'})\n■ 관리코드: {notice_no}\n■ 메타정보: {meta_text}\n■ 공식 원문 URL: {full_url}\n\n[상세 공고 원문]\n{detail_text}"

                results.append({
                    "title": full_title,
                    "source": source_name,
                    "agency": approver or agency or "환경부/유역환경청",
                    "notice_no": notice_no,
                    "review_date": review_date,
                    "completion_date": completion_date,
                    "completion_type": completion_type,
                    "scanned_date": review_date,
                    "stage": stage,
                    "status_label": f"{STAGE_META[stage]['label']} · {sub_label}",
                    "category": category,
                    "region": region,
                    "keywords": extract_keywords_str(f"{title_raw} {cate_hint} {sub_label}", category, stage, region),
                    "description": " | ".join(summary_parts),
                    "original_content": clean_text(orig_body, 8000),
                    "attachments_json": json.dumps(attachments, ensure_ascii=False),
                    "url": full_url,
                    "importance_score": score,
                    "importance_stars": stars,
                })
                if len(results) >= max_items:
                    break
        except Exception as e:
            logger.warning(f"[EIASS crawl error] {ep_url}: {e}")
    return results


# =====================================================================
# 1-B. EIASS 6대 평가정보조회 2025년 이후 전수 크롤러
#   (전략환경영향평가 S / 소규모환경영향평가 M / 환경영향평가 E /
#    사후환경영향조사 A / 사전환경성검토 P / 기후변화영향평가 W)
# =====================================================================
def _eiass_search_page(url_string: str, view_name: str, page_no: int, list_count: int = 200) -> Tuple[int, List[Dict[str, str]]]:
    """EIASS /searchApi/search.do 단일 페이지 호출 → (총건수, 행 목록)"""
    payload = urllib.parse.urlencode({
        "query": "",
        "collection": "business",
        "urlString": url_string,
        "viewName": view_name,
        "currentPage": page_no,
        "sort": "DATE/DESC",
        "listCount": list_count,
    }).encode("utf-8")
    html = http_fetch(
        "https://www.eiass.go.kr/searchApi/search.do",
        data=payload,
        timeout=25,
        headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8", "Referer": "https://www.eiass.go.kr/"},
    )
    soup = BeautifulSoup(html, "html.parser")
    m_cnt = re.search(r'([0-9,]+)\s*건', soup.get_text(" ", strip=True))
    total_cnt = int(m_cnt.group(1).replace(",", "")) if m_cnt else 0

    rows_out: List[Dict[str, str]] = []
    seen_codes = set()
    for tr in soup.select("tbody tr"):
        tds = tr.find_all("td")
        if len(tds) < 5:
            continue
        vals = [td.get_text(" ", strip=True) for td in tds]
        if not vals[0] or "등록된 내용이 없습니다" in vals[0]:
            continue
        a = tr.find("a")
        href = (a.get("href") or "") if a else ""
        onclick = (a.get("onclick") or "") if a else ""
        link_expr = f"{href} {onclick}"
        m_v = re.search(r"view\(\s*['\"](per|eia|after)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)", link_expr)
        gubn = m_v.group(1) if m_v else ""
        code = m_v.group(2) if m_v else vals[0]
        seq = m_v.group(3) if m_v else ""

        dedup_row = f"{gubn}|{code}|{seq}"
        if dedup_row in seen_codes:
            continue
        seen_codes.add(dedup_row)

        if gubn == "per":
            detail_url = f"https://www.eiass.go.kr/biz/base/info/perInfo.do?PER_CD={urllib.parse.quote(code)}&REVIRPT_SEQ={urllib.parse.quote(seq)}"
        elif gubn == "eia":
            detail_url = f"https://www.eiass.go.kr/biz/base/info/eiaInfo.do?EIA_CD={urllib.parse.quote(code)}&EIA_DISC_SEQ={urllib.parse.quote(seq)}"
        elif gubn == "after":
            detail_url = f"https://www.eiass.go.kr/biz/base/info/afterInfo.do?EIA_CD={urllib.parse.quote(code)}&AES_SEQ={urllib.parse.quote(seq)}"
        else:
            detail_url = "https://www.eiass.go.kr/biz/base/info/searchListNew.do"

        rows_out.append({
            "code": code,
            "seq": seq,
            "gubn": gubn,
            "biz_type": vals[1] if len(vals) > 1 else "",
            "title": vals[2] if len(vals) > 2 else "",
            "col3": vals[3] if len(vals) > 3 else "",
            "col4": vals[4] if len(vals) > 4 else "",
            "status": vals[5] if len(vals) > 5 else "",
            "url": detail_url,
        })
    return total_cnt, rows_out


def _map_eiass_biz_type_to_category(biz_type: str, title: str) -> str:
    bt = (biz_type or "").strip()
    t = f"{bt} {title}"
    if any(k in t for k in ["철도", "지하철", "경전철", "트램", "GTX", "도시철도", "광역철도", "역사", "철도의 건설"]):
        return "철도·광역교통"
    if any(k in t for k in ["도로", "고속도로", "국도", "국지도", "지방도", "나들목", "IC", "교량", "터널", "우회도로", "도로의 건설"]):
        return "도로·IC"
    if any(k in t for k in ["재개발", "재건축", "정비구역", "정비사업", "정비계획", "재정비촉진", "모아타운", "가로주택", "주거환경개선", "노후계획도시"]):
        return "재개발·재건축"
    if any(k in t for k in ["산업단지", "공업단지", "농공단지", "물류단지", "첨단산업", "반도체", "클러스터", "지식산업", "데이터센터", "산업입지", "경제자유구역"]):
        return "산업단지"
    if any(k in t for k in ["도시의 개발", "도시개발", "택지", "공공주택", "주택건설", "주거단지", "공공지원민간임대", "신도시", "대지조성", "보금자리", "마을정비"]):
        return "택지·도시개발"
    return "도시계획·시설"


def _eiass_stage_for_board(board_key: str, status_text: str) -> str:
    st = (status_text or "").strip()
    if board_key == "A":
        return "4단계_설계보상"
    if "완료" in st and board_key in ("E", "W_E"):
        return "4단계_설계보상"
    if "초안" in st:
        return "2단계_타당성환경"
    return "2단계_타당성환경"


def crawl_eiass_all_since(start_year: int = 2025, end_year: int = 2026, max_pages_per_board: int = 65) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    EIASS 6개 평가정보조회 전체(전략/소규모/환경/사후/사전/기후변화) 2025년 이후 전수 크롤링
    """
    boards = [
        ("S", "전략환경영향평가",
         f"&alias=2&completeFl=&openFl=&businessExquery=&whrChFl=&aSYear={start_year}&aEYear={end_year}&rSYear=&rEYear=&orgnCd=&nrvFl=&bizGubunCd=&perssGubn=S",
         "/eiass/user/biz/base/info/searchListPer_searchApi"),
        ("M", "소규모환경영향평가",
         f"&alias=2&completeFl=&openFl=&businessExquery=&whrChFl=&aSYear={start_year}&aEYear={end_year}&rSYear=&rEYear=&orgnCd=&nrvFl=&bizGubunCd=&perssGubn=M",
         "/eiass/user/biz/base/info/searchListPer_searchApi"),
        ("E", "환경영향평가",
         f"&alias=1&completeFl=&openFl=&businessExquery=&whrChFl=&aSYear={start_year}&aEYear={end_year}&rSYear=&rEYear=&orgnCd=&nrvFl=&bizGubunCd=",
         "/eiass/user/biz/base/info/searchListEia_searchApi"),
        ("A", "사후환경영향조사",
         f"&alias=3&approvFls=&ivgtSYear={start_year}&ivgtEYear={end_year}&openFl=&orgnCd=",
         "/eiass/user/biz/base/info/searchListAfter_searchApi"),
        ("P", "사전환경성검토",
         f"&alias=2&completeFl=&openFl=&businessExquery=&whrChFl=&aSYear={start_year}&aEYear={end_year}&rSYear=&rEYear=&orgnCd=&nrvFl=&bizGubunCd=&perssGubn=P",
         "/eiass/user/biz/base/info/searchListPer_searchApi"),
        ("W_S", "기후변화영향평가(전략)",
         f"&alias=2&completeFl=&openFl=&businessExquery=&whrChFl=Y&aSYear={start_year}&aEYear={end_year}&rSYear=&rEYear=&orgnCd=&nrvFl=&bizGubunCd=&perssGubn=S",
         "/eiass/user/biz/base/info/searchListPer_searchApi"),
        ("W_E", "기후변화영향평가(환경)",
         f"&alias=1&completeFl=&openFl=&businessExquery=&whrChFl=Y&aSYear={start_year}&aEYear={end_year}&rSYear=&rEYear=&orgnCd=&nrvFl=&bizGubunCd=",
         "/eiass/user/biz/base/info/searchListEia_searchApi"),
    ]

    all_items: List[Dict[str, Any]] = []
    board_stats: Dict[str, Any] = {}
    list_count = 100  # EIASS returns up to 100~200 rows per page cleanly

    for bkey, blabel, url_str, vname in boards:
        collected_board = 0
        total_reported = 0
        seen_in_board = set()
        try:
            total_reported, first_rows = _eiass_search_page(url_str, vname, 1, list_count=list_count)
            if total_reported == 0 or not first_rows:
                board_stats[blabel] = {"reported": total_reported, "collected": 0}
                continue

            # EIASS HTML sometimes repeats desktop+mobile rows; deduplicated count per page
            per_page = max(1, len(first_rows))
            total_pages = min(max_pages_per_board, (total_reported + per_page - 1) // per_page + 1)

            def _process_rows(rows: List[Dict[str, str]]):
                nonlocal collected_board
                for r in rows:
                    rkey = f"{r['code']}|{r['seq']}"
                    if rkey in seen_in_board:
                        continue
                    seen_in_board.add(rkey)

                    title_raw = (r["title"] or "").strip()
                    if not title_raw:
                        continue
                    biz_type = (r["biz_type"] or "").strip()
                    status_txt = (r["status"] or "").strip()

                    # 날짜 파싱: S/M/E/P/W는 col3=접수일, col4=완료일 / A(사후)는 col3=조사년도, col4=조사기간(YYYY.MM.DD ~ YYYY.MM.DD)
                    if bkey == "A":
                        s_dt, e_dt = parse_date_range(r["col4"])
                        yr = re.search(r'(20\d{2})', r["col3"] or "")
                        review_date = s_dt or (f"{yr.group(1)}-01-01" if yr else f"{start_year}-01-01")
                        explicit_end = e_dt
                    else:
                        review_date = normalize_date(r["col3"]) or f"{start_year}-01-01"
                        explicit_end = normalize_date(r["col4"])

                    stage = _eiass_stage_for_board(bkey, status_txt)
                    category = _map_eiass_biz_type_to_category(biz_type, title_raw)
                    completion_date, completion_type = compute_completion_date(review_date, explicit_end, stage)
                    if explicit_end:
                        completion_type = "협의완료일" if bkey != "A" else "조사종료일"
                    region = extract_region_text(title_raw, biz_type, "전국")
                    source_name = f"EIASS · {blabel}"
                    full_title = f"[{blabel}] {title_raw}"
                    if biz_type and biz_type not in full_title:
                        full_title = f"[{blabel}·{biz_type}] {title_raw}"

                    score, stars = compute_importance(
                        full_title, category, stage, source_name, review_date, completion_date, completion_type
                    )
                    # 소규모 태양광·단독주택 등 소형 안건은 중요도를 약간 낮추고 대형 SOC/도시개발/재개발은 상위 유지
                    if bkey == "M" and any(x in title_raw for x in ["태양광", "축사", "창고", "단독주택", "근린생활시설"]):
                        score = max(35, score - 18)
                        stars = 3 if score >= 58 else 2

                    desc = (
                        f"EIASS {blabel} | 사업구분: {biz_type or '-'} | 진행현황: {status_txt or '-'} | "
                        f"접수(검토)일: {review_date} | 완료일: {completion_date} ({completion_type})"
                    )
                    # 원문은 기본 메타 저장 후 사용자가 [원문 보기] 클릭 시 perInfo/eiaInfo/afterInfo에서 실시간 상세 원문 자동 캐시
                    stub_orig = (
                        f"■ 사업명: {title_raw}\n"
                        f"■ 평가유형: {blabel}\n"
                        f"■ 사업코드: {r['code']}\n"
                        f"■ 사업구분: {biz_type}\n"
                        f"■ 진행현황: {status_txt}\n"
                        f"■ 접수일(검토일자): {review_date}\n"
                        f"■ 완료일자: {completion_date} ({completion_type})\n"
                        f"■ 공식 원문 URL: {r['url']}\n"
                    )

                    all_items.append({
                        "title": full_title,
                        "source": source_name,
                        "agency": f"EIASS ({blabel})",
                        "notice_no": f"{r['code']}-{r['seq']}" if r["seq"] else r["code"],
                        "review_date": review_date,
                        "completion_date": completion_date,
                        "completion_type": completion_type,
                        "scanned_date": review_date,
                        "stage": stage,
                        "status_label": f"{STAGE_META[stage]['label']} · {status_txt or blabel}",
                        "category": category,
                        "region": region,
                        "keywords": extract_keywords_str(f"{title_raw} {biz_type} {blabel}", category, stage, region),
                        "description": desc,
                        "original_content": stub_orig,
                        "attachments_json": "[]",
                        "url": r["url"],
                        "importance_score": score,
                        "importance_stars": stars,
                    })
                    collected_board += 1

            _process_rows(first_rows)

            for pno in range(2, total_pages + 1):
                if collected_board >= total_reported:
                    break
                try:
                    _, p_rows = _eiass_search_page(url_str, vname, pno, list_count=list_count)
                    if not p_rows:
                        break
                    before_cnt = collected_board
                    _process_rows(p_rows)
                    if collected_board == before_cnt:
                        break
                except Exception as pe:
                    logger.warning(f"[EIASS {bkey} page={pno} err] {pe}")
                    time.sleep(0.5)
                    continue

            board_stats[blabel] = {"reported": total_reported, "collected": collected_board}
            logger.info(f"[EIASS {blabel}] reported={total_reported}, collected={collected_board}")
        except Exception as e:
            logger.warning(f"[EIASS board {bkey} error] {e}")
            board_stats[blabel] = {"error": str(e), "collected": collected_board}

    return all_items, board_stats


# =====================================================================
# 2. KDI PIMAC (예비타당성조사 F1 + 타당성재조사 F2 + 민자 시설사업 기본계획고시)
# =====================================================================
def fetch_kdi_detail(url: str) -> Tuple[str, List[Dict[str, str]]]:
    try:
        html = http_fetch(url, timeout=12)
        soup = BeautifulSoup(html, "html.parser")
        main = soup.select_one(".board_view, .view_wrap, .contents, #contents, main") or soup.body
        text = clean_text(main.get_text("\n", strip=True) if main else "", 7000)
        atts = []
        for a in soup.select("a[href*='fileDown'], a[href*='download'], a[href$='.pdf'], a[href$='.hwp'], a[href$='.hwpx']"):
            fn = a.get_text(" ", strip=True)
            hf = a.get("href") or ""
            if fn and len(fn) > 2:
                atts.append({"name": fn[:120], "url": urllib.parse.urljoin(url, hf)})
        return text, atts[:10]
    except Exception as e:
        logger.warning(f"[KDI detail error] {url}: {e}")
        return "", []


def crawl_kdi_pimac(max_per_board: int = 12) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    source_name = "KDI 공공투자관리센터 (PIMAC)"

    # A. 예비타당성조사(F1) & 타당성재조사(F2)
    for classcd, label in [("F1", "예비타당성조사 보고서"), ("F2", "타당성재조사 보고서")]:
        list_url = f"https://pimac.kdi.re.kr/study/study_list.jsp?classcd={classcd}"
        try:
            html = http_fetch(list_url, timeout=14)
            soup = BeautifulSoup(html, "html.parser")
            count = 0
            for a in soup.select("a[href*='study_view']"):
                href = a.get("href") or ""
                title_raw = a.get_text(" ", strip=True)
                if not title_raw or len(title_raw) < 4:
                    continue
                full_url = urllib.parse.urljoin("https://pimac.kdi.re.kr/study/", href)
                parent = a.find_parent("li") or a.find_parent("div")
                parent_txt = parent.get_text(" | ", strip=True) if parent else ""

                review_date = normalize_date(parent_txt) or datetime.now().strftime("%Y-%m-%d")
                # 너무 오래된 연구 제외 (최근 3년)
                if review_date < "2024-01-01":
                    continue

                full_title = f"[KDI {label}] {title_raw}"
                if is_noise_notice(full_title, parent_txt):
                    continue

                detail_text, atts = fetch_kdi_detail(full_url)
                category = classify_category(title_raw, f"{parent_txt} {detail_text}")
                stage = "2단계_타당성환경"
                completion_date, completion_type = compute_completion_date(review_date, None, stage, detail_text)
                region = extract_region_text(title_raw, f"{parent_txt} {detail_text}", "전국")

                m_pub = re.search(r'pub_no=(\d+)', full_url)
                notice_no = f"PIMAC-{classcd}-{m_pub.group(1)}" if m_pub else f"PIMAC-{classcd}"
                score, stars = compute_importance(
                    full_title, category, stage, source_name, review_date, completion_date, completion_type
                )

                # 요약 문장 추출
                desc_snippet = clean_text(parent_txt.replace(title_raw, "").strip(" |"), 320)
                orig_body = f"■ 보고서명: {title_raw}\n■ 구분: KDI PIMAC {label}\n■ 발행일(검토일): {review_date}\n■ 공식 원문 URL: {full_url}\n\n[보고서 목차 및 원문]\n{detail_text}"

                results.append({
                    "title": full_title,
                    "source": source_name,
                    "agency": "한국개발연구원(KDI) PIMAC",
                    "notice_no": notice_no,
                    "review_date": review_date,
                    "completion_date": completion_date,
                    "completion_type": completion_type,
                    "scanned_date": review_date,
                    "stage": stage,
                    "status_label": f"{STAGE_META[stage]['label']} · {label}",
                    "category": category,
                    "region": region,
                    "keywords": extract_keywords_str(f"{title_raw} {label}", category, stage, region),
                    "description": f"KDI PIMAC {label} 공식 공표. {desc_snippet}",
                    "original_content": clean_text(orig_body, 8000),
                    "attachments_json": json.dumps(atts, ensure_ascii=False),
                    "url": full_url,
                    "importance_score": score,
                    "importance_stars": stars,
                })
                count += 1
                if count >= max_per_board:
                    break
        except Exception as e:
            logger.warning(f"[KDI {classcd} error] {e}")

    # B. 민간투자 시설사업 기본계획 고시
    try:
        n_url = "https://pimac.kdi.re.kr/notice/notification_list.jsp"
        html = http_fetch(n_url, timeout=14)
        soup = BeautifulSoup(html, "html.parser")
        count = 0
        for a in soup.select("a[href*='notification_view']"):
            href = a.get("href") or ""
            title_raw = a.get_text(" ", strip=True)
            if not title_raw or len(title_raw) < 6:
                continue
            full_url = urllib.parse.urljoin("https://pimac.kdi.re.kr/notice/", href)
            parent = a.find_parent("li") or a.find_parent("div")
            parent_txt = parent.get_text(" | ", strip=True) if parent else ""
            review_date = normalize_date(parent_txt) or datetime.now().strftime("%Y-%m-%d")

            full_title = f"[민자사업 기본계획고시] {title_raw}"
            if is_noise_notice(full_title, parent_txt):
                continue

            detail_text, atts = fetch_kdi_detail(full_url)
            category = classify_category(title_raw, f"{parent_txt} {detail_text}")
            stage = "2단계_타당성환경"
            completion_date, completion_type = compute_completion_date(review_date, None, stage, detail_text)
            region = extract_region_text(title_raw, detail_text, "전국")
            m_seq = re.search(r'seq_no=(\d+)', full_url)
            notice_no = f"PIMAC-RFP-{m_seq.group(1)}" if m_seq else "PIMAC-RFP"
            score, stars = compute_importance(
                full_title, category, stage, source_name, review_date, completion_date, completion_type
            )

            results.append({
                "title": full_title,
                "source": source_name,
                "agency": "KDI PIMAC / 주무관청",
                "notice_no": notice_no,
                "review_date": review_date,
                "completion_date": completion_date,
                "completion_type": completion_type,
                "scanned_date": review_date,
                "stage": stage,
                "status_label": f"{STAGE_META[stage]['label']} · 시설사업기본계획(RFP)",
                "category": category,
                "region": region,
                "keywords": extract_keywords_str(f"{title_raw} 민자사업 기본계획", category, stage, region),
                "description": f"민간투자사업 시설사업기본계획(RFP) 공식 고시. 공고일: {review_date} | 완료예상: {completion_date}",
                "original_content": clean_text(f"■ 고시명: {title_raw}\n■ 공고일: {review_date}\n■ 공식 원문 URL: {full_url}\n\n{detail_text}", 8000),
                "attachments_json": json.dumps(atts, ensure_ascii=False),
                "url": full_url,
                "importance_score": score,
                "importance_stars": stars,
            })
            count += 1
            if count >= max_per_board:
                break
    except Exception as e:
        logger.warning(f"[KDI notice error] {e}")

    return results


# =====================================================================
# 3. 서울특별시 고시·공고 (bbsNo=277) & 입찰·용역발주 (bbsNo=163)
# =====================================================================
def fetch_seoul_detail(url: str) -> Tuple[str, List[Dict[str, str]]]:
    try:
        html = http_fetch(url, timeout=12)
        soup = BeautifulSoup(html, "html.parser")
        view = soup.select_one(".sib-viw-type-basic-content, .view-content, .board-view, #container") or soup.body
        text = clean_text(view.get_text("\n", strip=True) if view else "", 7000)
        atts = []
        for a in soup.select("a[href*='fileDown'], a[href*='download'], a[onclick*='fnFileDown']"):
            fn = a.get_text(" ", strip=True)
            hf = a.get("href") or ""
            if fn and len(fn) > 2:
                atts.append({
                    "name": fn[:120],
                    "url": urllib.parse.urljoin("https://www.seoul.go.kr", hf) if hf and not hf.startswith("javascript") else url
                })
        return text, atts[:10]
    except Exception as e:
        logger.warning(f"[Seoul detail error] {url}: {e}")
        return "", []


def crawl_seoul_notices(max_per_kw: int = 6) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    seen_ntt = set()

    # A. 서울시 고시·공고 (bbsNo=277) — 3단계 입안·열람 & 4단계 지형도면·보상
    notice_keywords = [
        "도시관리계획",
        "정비구역",
        "지구단위계획",
        "철도",
        "도로",
        "보상계획",
        "개발행위허가",
        "도시개발",
        "공공주택",
        "공공분양",
        "임대주택",
    ]
    for kw in notice_keywords:
        url = "https://www.seoul.go.kr/news/news_notice.do?" + urllib.parse.urlencode({"srchKey": "sj", "srchText": kw})
        try:
            html = http_fetch(url, timeout=12)
            soup = BeautifulSoup(html, "html.parser")
            picked = 0
            for tr in soup.select("table tbody tr"):
                a = tr.find("a")
                if not a:
                    continue
                href = a.get("href") or ""
                m = re.search(r"fnTbbsView\('(\d+)'\)", href)
                if not m:
                    continue
                ntt_no = m.group(1)
                if ("277", ntt_no) in seen_ntt:
                    continue

                tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                if len(tds) < 4:
                    continue
                title_raw = re.sub(r'\s*파일있음\s*$', '', a.get_text(" ", strip=True)).strip()
                dept = tds[2] if len(tds) > 2 else "서울특별시"
                review_date = normalize_date(tds[3]) or datetime.now().strftime("%Y-%m-%d")
                explicit_end = normalize_date(tds[4]) if len(tds) > 4 else None

                # 최근 1년 반 이내 공고 우선
                if review_date < "2025-01-01":
                    continue
                if is_noise_notice(title_raw):
                    continue

                seen_ntt.add(("277", ntt_no))
                detail_url = f"https://www.seoul.go.kr/news/news_notice.do?bbsNo=277&nttNo={ntt_no}"
                detail_text, atts = fetch_seoul_detail(detail_url)

                source_name = "서울특별시 고시·공고"
                category = classify_category(title_raw, detail_text)
                stage = classify_stage(title_raw, source_name, detail_text)
                completion_date, completion_type = compute_completion_date(review_date, explicit_end, stage, detail_text)
                region = extract_region_text(title_raw, detail_text, "서울특별시")
                score, stars = compute_importance(
                    title_raw, category, stage, source_name, review_date, completion_date, completion_type
                )

                results.append({
                    "title": f"[서울시 고시·공고] {title_raw}",
                    "source": source_name,
                    "agency": f"서울특별시 {dept}".strip(),
                    "notice_no": f"SEOUL-{ntt_no}",
                    "review_date": review_date,
                    "completion_date": completion_date,
                    "completion_type": completion_type,
                    "scanned_date": review_date,
                    "stage": stage,
                    "status_label": f"{STAGE_META[stage]['label']} · {dept}",
                    "category": category,
                    "region": region,
                    "keywords": extract_keywords_str(title_raw, category, stage, region),
                    "description": f"서울특별시 {dept} 공식 공고. 검토일(게시일): {review_date} | 완료일(열람마감): {completion_date} ({completion_type})",
                    "original_content": clean_text(f"■ 공고명: {title_raw}\n■ 담당부서: 서울특별시 {dept}\n■ 게시일(검토일): {review_date}\n■ 열람/완료일: {completion_date} ({completion_type})\n■ 공식 원문 URL: {detail_url}\n\n[공고 원문]\n{detail_text}", 8000),
                    "attachments_json": json.dumps(atts, ensure_ascii=False),
                    "url": detail_url,
                    "importance_score": score,
                    "importance_stars": stars,
                })
                picked += 1
                if picked >= max_per_kw:
                    break
        except Exception as e:
            logger.warning(f"[Seoul notice kw={kw} error] {e}")

    # B. 서울시 입찰·용역발주 (bbsNo=163) — 1단계 구상·용역발주
    tender_keywords = ["타당성", "기본계획", "도시관리계획", "철도", "도로", "정비계획", "실시설계"]
    for kw in tender_keywords:
        url = "https://www.seoul.go.kr/news/news_tender.do?" + urllib.parse.urlencode({"srchKey": "sj", "srchText": kw})
        try:
            html = http_fetch(url, timeout=12)
            soup = BeautifulSoup(html, "html.parser")
            picked = 0
            for tr in soup.select("table tbody tr"):
                a = tr.find("a")
                if not a:
                    continue
                href = a.get("href") or ""
                m = re.search(r"fnTbbsView\('(\d+)'\)", href)
                if not m:
                    continue
                ntt_no = m.group(1)
                if ("163", ntt_no) in seen_ntt:
                    continue

                tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                if len(tds) < 4:
                    continue
                title_raw = re.sub(r'\s*파일있음\s*$', '', a.get_text(" ", strip=True)).strip()
                dept = tds[2] if len(tds) > 2 else "서울특별시"
                review_date = normalize_date(tds[3]) or datetime.now().strftime("%Y-%m-%d")
                if review_date < "2025-01-01":
                    continue
                if is_noise_notice(title_raw):
                    continue

                seen_ntt.add(("163", ntt_no))
                detail_url = f"https://www.seoul.go.kr/news/news_tender.do?bbsNo=163&nttNo={ntt_no}"
                detail_text, atts = fetch_seoul_detail(detail_url)

                source_name = "서울특별시 입찰·용역발주"
                category = classify_category(title_raw, detail_text)
                stage = "4단계_설계보상" if "실시설계" in title_raw else "1단계_구상발주"
                completion_date, completion_type = compute_completion_date(review_date, None, stage, detail_text)
                region = extract_region_text(title_raw, detail_text, "서울특별시")
                score, stars = compute_importance(
                    title_raw, category, stage, source_name, review_date, completion_date, completion_type
                )

                results.append({
                    "title": f"[서울시 용역발주] {title_raw}",
                    "source": source_name,
                    "agency": f"서울특별시 {dept}".strip(),
                    "notice_no": f"SEOUL-TENDER-{ntt_no}",
                    "review_date": review_date,
                    "completion_date": completion_date,
                    "completion_type": completion_type,
                    "scanned_date": review_date,
                    "stage": stage,
                    "status_label": f"{STAGE_META[stage]['label']} · {dept}",
                    "category": category,
                    "region": region,
                    "keywords": extract_keywords_str(title_raw, category, stage, region),
                    "description": f"서울특별시 {dept} 선행 용역·입찰 공고. 검토일(발주일): {review_date} | 완료예상: {completion_date}",
                    "original_content": clean_text(f"■ 용역/공고명: {title_raw}\n■ 발주부서: 서울특별시 {dept}\n■ 발주일(검토일): {review_date}\n■ 완료예상일: {completion_date} ({completion_type})\n■ 공식 원문 URL: {detail_url}\n\n[공고 원문]\n{detail_text}", 8000),
                    "attachments_json": json.dumps(atts, ensure_ascii=False),
                    "url": detail_url,
                    "importance_score": score,
                    "importance_stars": stars,
                })
                picked += 1
                if picked >= 4:
                    break
        except Exception as e:
            logger.warning(f"[Seoul tender kw={kw} error] {e}")

    return results


# =====================================================================
# 4. 인천광역시 고시·공고 (CityNet SAPGosiBizProcess)
# =====================================================================
def fetch_incheon_detail(url: str) -> Tuple[str, List[Dict[str, str]]]:
    try:
        html = http_fetch(url, timeout=12)
        soup = BeautifulSoup(html, "html.parser")
        lines = []
        for tr in soup.select("table tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            cells = [c for c in cells if c]
            if cells:
                lines.append(" : ".join(cells))
        atts = []
        for a in soup.select("a[href*='file'], a[onclick*='fileDown'], a[onclick*='Download']"):
            fn = a.get_text(" ", strip=True)
            if fn and len(fn) > 2:
                atts.append({"name": fn[:120], "url": url})
        return clean_text("\n".join(lines), 7000), atts[:10]
    except Exception as e:
        logger.warning(f"[Incheon detail error] {url}: {e}")
        return "", []


def crawl_incheon_notices(max_pages: int = 8, max_items: int = 25) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    seen_sno = set()
    source_name = "인천광역시 고시·공고"

    for page in range(1, max_pages + 1):
        if len(results) >= max_items:
            break
        list_url = (
            f"http://announce.incheon.go.kr/citynet/jsp/sap/SAPGosiBizProcess.do"
            f"?command=searchList&flag=gosiGL&svp=Y&sido=ic&currPageNo={page}"
        )
        try:
            html = http_fetch(list_url, timeout=12)
            soup = BeautifulSoup(html, "html.parser")
            for tr in soup.select("table tbody tr"):
                onclick = tr.get("onclick") or ""
                m = re.search(r"viewData\('(\d+)','([^']+)'\)", onclick)
                if not m:
                    continue
                sno, gbn = m.group(1), m.group(2)
                if sno in seen_sno:
                    continue
                tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                if len(tds) < 4:
                    continue
                gosi_no = tds[0]
                title_raw = tds[1]
                dept = tds[2]
                review_date = normalize_date(tds[3]) or datetime.now().strftime("%Y-%m-%d")

                if is_noise_notice(title_raw):
                    continue

                seen_sno.add(sno)
                detail_url = (
                    f"http://announce.incheon.go.kr/citynet/jsp/sap/SAPGosiBizProcess.do"
                    f"?command=searchDetail&flag=gosiGL&svp=Y&sido=ic&sno={sno}&gosiGbn={gbn}"
                )
                detail_text, atts = fetch_incheon_detail(detail_url)
                category = classify_category(title_raw, detail_text)
                stage = classify_stage(title_raw, source_name, detail_text)
                completion_date, completion_type = compute_completion_date(review_date, None, stage, detail_text)
                region = extract_region_text(title_raw, detail_text, "인천광역시")
                score, stars = compute_importance(
                    title_raw, category, stage, source_name, review_date, completion_date, completion_type
                )

                results.append({
                    "title": f"[인천시 고시·공고] {title_raw}",
                    "source": source_name,
                    "agency": f"인천광역시 {dept}".strip(),
                    "notice_no": f"IC-{gosi_no}",
                    "review_date": review_date,
                    "completion_date": completion_date,
                    "completion_type": completion_type,
                    "scanned_date": review_date,
                    "stage": stage,
                    "status_label": f"{STAGE_META[stage]['label']} · {dept[:18]}",
                    "category": category,
                    "region": region,
                    "keywords": extract_keywords_str(title_raw, category, stage, region),
                    "description": f"인천광역시 {dept} 고시번호 {gosi_no}. 검토일: {review_date} | 완료일: {completion_date} ({completion_type})",
                    "original_content": clean_text(f"■ 공고명: {title_raw}\n■ 고시번호: {gosi_no}\n■ 담당부서: 인천광역시 {dept}\n■ 게재일(검토일): {review_date}\n■ 완료일: {completion_date} ({completion_type})\n■ 공식 원문 URL: {detail_url}\n\n[공고 원문]\n{detail_text}", 8000),
                    "attachments_json": json.dumps(atts, ensure_ascii=False),
                    "url": detail_url,
                    "importance_score": score,
                    "importance_stars": stars,
                })
                if len(results) >= max_items:
                    break
        except Exception as e:
            logger.warning(f"[Incheon page={page} error] {e}")
    return results


# =====================================================================
# 5. 나라장터 차세대 G2B (Playwright 브라우저 세션 기반 공식 입찰공고 JSON API 수집)
# =====================================================================
def crawl_g2b_notices(days_back: int = 90, max_per_kw: int = 25) -> List[Dict[str, Any]]:
    """
    Playwright로 차세대 나라장터(https://www.g2b.go.kr/) 세션을 1회 수립한 뒤,
    동일 브라우저 컨텍스트에서 공식 입찰공고 JSON API(selectBidPbacScrollTypeList.do)를 호출해
    10대 핵심 개발·SOC·정비 용역 공고를 수집합니다.
    """
    results: List[Dict[str, Any]] = []
    source_name = "나라장터 (조달청 G2B)"
    keywords = [
        "타당성조사",
        "기본계획",
        "도시관리계획",
        "지구단위계획",
        "정비계획",
        "실시설계",
        "광역철도",
        "도시철도",
        "도시개발",
        "산업단지",
        "공공주택",
        "토지보상",
        "공공분양",
        "임대주택",
    ]
    now = datetime.now()
    from_dt = (now - timedelta(days=days_back)).strftime("%Y%m%d")
    to_dt = now.strftime("%Y%m%d")

    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        logger.warning(f"[G2B Playwright unavailable] {e}")
        return results

    seen_nos = set()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context(
                ignore_https_errors=True,
                viewport={"width": 1440, "height": 900},
                user_agent=DEFAULT_HEADERS["User-Agent"],
            )
            page = ctx.new_page()
            captured_rows: List[Tuple[str, List[Dict[str, Any]]]] = []
            current_kw = {"val": ""}

            def _on_resp(r):
                if "selectBidPbacScrollTypeList.do" in r.url and r.status == 200:
                    try:
                        data = r.json()
                        rows = (data or {}).get("result") or []
                        if rows:
                            captured_rows.append((current_kw["val"], rows))
                    except Exception:
                        pass

            page.on("response", _on_resp)
            page.goto("https://www.g2b.go.kr/", wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(3000)
            # 입찰공고목록 메뉴 진입
            page.evaluate("""() => {
                const el = document.getElementById('mf_wfm_gnb_wfm_gnbMenu_genDepth1_1_genDepth2_0_genDepth3_0_btn_menuLvl3')
                    || document.getElementById('mf_wfm_gnb_wfm_gnbMenu_genMenu1_1_genMenu2_0_genMenu3_0_btnMenu3');
                if (el) el.click();
            }""")
            page.wait_for_selector("#mf_wfm_container_tacBidPbancLst_contents_tab2_body_bidPbancNm", timeout=15000)
            page.wait_for_timeout(1200)

            for kw in keywords:
                try:
                    current_kw["val"] = kw
                    page.fill("#mf_wfm_container_tacBidPbancLst_contents_tab2_body_bidPbancNm", kw, timeout=6000)
                    page.click("#mf_wfm_container_tacBidPbancLst_contents_tab2_body_btnS0004", timeout=6000)
                    page.wait_for_timeout(2000)
                except Exception as ke:
                    logger.warning(f"[G2B kw={kw} click err] {ke}")

            browser.close()

            for kw, rows in captured_rows:
                picked = 0
                for r in rows:
                    bid_no = (r.get("bidPbancUntyNoOrd") or r.get("bidPbancUntyNo") or "").strip()
                    title_raw = html_lib.unescape((r.get("bidPbancNm") or "").strip())
                    if not bid_no or not title_raw or bid_no in seen_nos:
                        continue
                    if is_noise_notice(title_raw):
                        continue
                    seen_nos.add(bid_no)

                    bsne_nm = (r.get("prcmBsneSeCdNm") or "용역").strip()
                    org_nm = (r.get("dmstNm") or r.get("oderInstUntyGrpNm") or "조달청 나라장터").strip()
                    stts_nm = (r.get("pbancSttsNm") or "등록공고").strip()
                    raw_dt = (r.get("pbancPstgDt") or "").replace("&lt;br/&gt;", " ").replace("&#40;", "(").replace("&#41;", ")")
                    dates_found = re.findall(r'(20\d{2}[./\-]\d{1,2}[./\-]\d{1,2})', raw_dt)
                    review_date = normalize_date(dates_found[0]) if dates_found else now.strftime("%Y-%m-%d")
                    explicit_end = normalize_date(dates_found[1]) if len(dates_found) > 1 else None

                    category = classify_category(title_raw, f"{org_nm} {bsne_nm}")
                    stage = "4단계_설계보상" if ("실시설계" in title_raw or "보상" in title_raw) else "1단계_구상발주"
                    completion_date, completion_type = compute_completion_date(review_date, explicit_end, stage)
                    if explicit_end:
                        completion_type = "입찰마감일"
                    region = extract_region_text(f"{title_raw} {org_nm}", "", "전국")
                    score, stars = compute_importance(
                        title_raw, category, stage, source_name, review_date, completion_date, completion_type
                    )

                    link_url = (r.get("linkInstPbancLnkUrl") or "").strip()
                    detail_url = link_url if link_url.startswith("http") else f"https://www.g2b.go.kr/?bidPbancNo={urllib.parse.quote(bid_no)}"

                    est_price = r.get("asignBdgtAmt") or r.get("presmptPrce") or r.get("bidPrspPrce") or ""
                    price_txt = f"{int(est_price):,}원" if str(est_price).isdigit() else (str(est_price) or "공고문 참조")

                    orig_body = (
                        f"■ 입찰공고명: {title_raw}\n"
                        f"■ 입찰공고번호: {bid_no}\n"
                        f"■ 업무구분: {bsne_nm} ({stts_nm})\n"
                        f"■ 공고기관: {r.get('oderInstUntyGrpNm') or org_nm}\n"
                        f"■ 수요기관: {org_nm}\n"
                        f"■ 게시일시(검토일자): {review_date}\n"
                        f"■ 입찰마감일(완료일자): {completion_date} ({completion_type})\n"
                        f"■ 원시 일시표기: {raw_dt}\n"
                        f"■ 추정/배정예산: {price_txt}\n"
                        f"■ 낙찰/계약방식: {r.get('bidCtrtMthdNm') or r.get('scsbdMthdNm') or '나라장터 공고 참조'}\n"
                        f"■ 조회 안내: 나라장터(https://www.g2b.go.kr) 입찰공고목록에서 공고번호 [{bid_no}]로 원문 및 과업지시서(HWP/PDF) 다운로드 가능"
                    )

                    results.append({
                        "title": f"[나라장터 {bsne_nm}] {title_raw}",
                        "source": source_name,
                        "agency": org_nm,
                        "notice_no": bid_no,
                        "review_date": review_date,
                        "completion_date": completion_date,
                        "completion_type": completion_type,
                        "scanned_date": review_date,
                        "stage": stage,
                        "status_label": f"{STAGE_META[stage]['label']} · G2B {bsne_nm}",
                        "category": category,
                        "region": region,
                        "keywords": extract_keywords_str(f"{title_raw} 나라장터 {bsne_nm} {kw}", category, stage, region),
                        "description": f"조달청 나라장터 [{bid_no}] {bsne_nm} | 수요기관: {org_nm} | 검토일: {review_date} | 마감(완료)일: {completion_date} ({completion_type})",
                        "original_content": clean_text(orig_body, 6000),
                        "attachments_json": "[]",
                        "url": detail_url,
                        "importance_score": score,
                        "importance_stars": stars,
                    })
                    picked += 1
                    if picked >= max_per_kw:
                        break
    except Exception as e:
        logger.warning(f"[G2B Playwright crawl error] {e}")

    return results


# =====================================================================
# 6. 기존 DB 공식 정비구역·지자체 고시 연동 (redevelopment_notices 실공고만)
# =====================================================================
def load_verified_redev_notices(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    try:
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='redevelopment_notices'")
        if not cur.fetchone():
            return results
        cur.execute("PRAGMA table_info(redevelopment_notices)")
        cols = [r[1] for r in cur.fetchall()]
        cur.execute("SELECT * FROM redevelopment_notices ORDER BY notice_date DESC LIMIT 30")
        for row in cur.fetchall():
            item = dict(zip(cols, row))
            title_raw = (item.get("title") or "").strip()
            url = (item.get("source_url") or item.get("url") or "").strip()
            if not title_raw or not url or not url.startswith("http"):
                continue
            # 가짜/예시 URL 배제
            if any(bad in url for bad in ["20260530999", "20260599", "20260588", "20260577", "view.do"]):
                continue
            review_date = normalize_date(item.get("notice_date")) or datetime.now().strftime("%Y-%m-%d")
            agency = item.get("agency") or item.get("source") or "관할 지자체"
            summary = item.get("ai_summary") or item.get("summary") or ""
            stage = classify_stage(title_raw, agency, summary)
            completion_date, completion_type = compute_completion_date(review_date, None, stage, summary)
            region = item.get("region") or extract_region_text(title_raw, summary, "수도권")
            category = "재개발·재건축"
            source_name = f"{agency} (정비구역 공식고시)"
            score, stars = compute_importance(
                title_raw, category, stage, source_name, review_date, completion_date, completion_type
            )
            results.append({
                "title": title_raw if title_raw.startswith("[") else f"[{agency}] {title_raw}",
                "source": source_name,
                "agency": agency,
                "notice_no": str(item.get("notice_no") or f"REDEV-{item.get('id', '')}"),
                "review_date": review_date,
                "completion_date": completion_date,
                "completion_type": completion_type,
                "scanned_date": review_date,
                "stage": stage,
                "status_label": f"{STAGE_META[stage]['label']} · 정비구역 지정검토",
                "category": category,
                "region": region,
                "keywords": extract_keywords_str(f"{title_raw} 재개발 재건축 정비구역", category, stage, region),
                "description": summary[:350] if summary else f"{agency} 공식 정비구역 지정·열람공고. 검토일: {review_date} | 완료일: {completion_date}",
                "original_content": clean_text(
                    f"■ 공고명: {title_raw}\n■ 관할기관: {agency}\n■ 고시번호: {item.get('notice_no') or '-'}\n■ 검토일(고시일): {review_date}\n■ 완료일: {completion_date} ({completion_type})\n■ 공식 원문 URL: {url}\n\n[핵심 분석 및 공고 내용]\n{summary}",
                    8000
                ),
                "attachments_json": "[]",
                "url": url,
                "importance_score": score,
                "importance_stars": stars,
            })
    except Exception as e:
        logger.warning(f"[redev notices load notice] {e}")
    return results


# =====================================================================
# DB 스키마 보장 & Upsert + 실시간 원문 재조회
# =====================================================================
def ensure_detected_issues_schema(conn: sqlite3.Connection):
    cur = conn.cursor()
    cur.execute('''
        CREATE TABLE IF NOT EXISTS detected_issues (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            source TEXT,
            scanned_date TEXT,
            keywords TEXT,
            status_label TEXT,
            description TEXT,
            url TEXT,
            region TEXT,
            category TEXT,
            importance_stars INTEGER,
            latitude REAL,
            longitude REAL,
            stage TEXT,
            review_date TEXT,
            completion_date TEXT,
            completion_type TEXT,
            importance_score INTEGER,
            agency TEXT,
            notice_no TEXT,
            original_content TEXT,
            attachments_json TEXT,
            dedup_key TEXT,
            is_real INTEGER DEFAULT 1,
            updated_at TEXT
        )
    ''')
    cur.execute("PRAGMA table_info(detected_issues)")
    existing_cols = {r[1] for r in cur.fetchall()}
    add_cols = [
        ("stage", "TEXT"),
        ("review_date", "TEXT"),
        ("completion_date", "TEXT"),
        ("completion_type", "TEXT"),
        ("importance_score", "INTEGER"),
        ("agency", "TEXT"),
        ("notice_no", "TEXT"),
        ("original_content", "TEXT"),
        ("attachments_json", "TEXT"),
        ("dedup_key", "TEXT"),
        ("is_real", "INTEGER DEFAULT 1"),
        ("updated_at", "TEXT"),
    ]
    for col_name, col_type in add_cols:
        if col_name not in existing_cols:
            cur.execute(f"ALTER TABLE detected_issues ADD COLUMN {col_name} {col_type}")
    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_detected_issues_dedup ON detected_issues(dedup_key)")
    conn.commit()


def purge_legacy_dummy_rows(conn: sqlite3.Connection) -> int:
    """기존 admin_user / 가짜 404 URL / 구버전 더미 행 전량 정리"""
    cur = conn.cursor()
    cur.execute("""
        DELETE FROM detected_issues
        WHERE is_real IS NULL
           OR is_real = 0
           OR title LIKE '%admin_user%'
           OR description LIKE '%admin_user%'
           OR url LIKE '%20260530999%'
           OR url LIKE '%20260599%'
           OR url LIKE '%20260588%'
           OR url LIKE '%20260577%'
           OR url LIKE '%w_study_view_report.pdf%'
           OR url LIKE '%jeonnam.go.kr/gosi/view.do%'
           OR url LIKE '%gwangju.go.kr/gosi/view.do%'
    """)
    deleted = cur.rowcount
    conn.commit()
    return deleted


def fetch_live_original_content(url: str, source: str = "") -> Tuple[str, List[Dict[str, str]]]:
    """저장된 원문이 없거나 사용자가 원문 새로고침 요청 시 공식 사이트에서 직접 원문 추출"""
    if not url or not url.startswith("http"):
        return "유효한 공식 원문 URL이 없습니다.", []
    if "eiass.go.kr" in url:
        txt, atts, _ = fetch_eiass_detail(url)
        return txt or "EIASS 상세 페이지에서 텍스트를 추출하지 못했습니다. 상단 [공식 원본 사이트 열기] 버튼을 이용해 주세요.", atts
    if "pimac.kdi.re.kr" in url:
        txt, atts = fetch_kdi_detail(url)
        return txt or "KDI PIMAC 상세 페이지에서 텍스트를 추출하지 못했습니다.", atts
    if "seoul.go.kr" in url:
        txt, atts = fetch_seoul_detail(url)
        return txt or "서울특별시 공고 상세 페이지에서 텍스트를 추출하지 못했습니다.", atts
    if "incheon.go.kr" in url:
        txt, atts = fetch_incheon_detail(url)
        return txt or "인천광역시 공고 상세 페이지에서 텍스트를 추출하지 못했습니다.", atts
    try:
        html = http_fetch(url, timeout=12)
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "nav", "footer"]):
            tag.decompose()
        main = soup.select_one("main, article, .view, .board_view, #contents, #content") or soup.body
        txt = clean_text(main.get_text("\n", strip=True) if main else "", 7000)
        return txt or "공식 페이지 본문을 자동 파싱하지 못했습니다. 상단 [공식 원본 사이트 열기]를 클릭해 원문을 확인해 주세요.", []
    except Exception as e:
        return f"공식 사이트 실시간 원문 조회 중 일시적 오류가 발생했습니다 ({e}). 상단 [공식 원본 사이트 열기] 버튼을 이용해 주세요.", []


def _open_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=60000;")
    return conn


def run_full_early_detection_crawl(purge_dummies: bool = True, include_eiass_full: bool = True) -> Dict[str, Any]:
    """모든 공식 포털(EIASS 6대 평가 2025+ 전수 + 나라장터 G2B Playwright + KDI + 서울/인천) 수집 및 DB 저장"""
    started_at = datetime.now()
    stats = {
        "started_at": started_at.strftime("%Y-%m-%d %H:%M:%S"),
        "sources": {},
        "eiass_boards": {},
        "purged_dummies": 0,
        "inserted_or_updated": 0,
        "total_real_in_db": 0,
    }

    try:
        from crawler.redevelopment_pipeline import resolve_region_coords
    except Exception:
        def resolve_region_coords(*args, **kwargs):
            return 37.5665, 126.9780, "서울특별시"

    # 1) 네트워크 크롤링을 DB 잠금 없이 먼저 완료
    all_items: List[Dict[str, Any]] = []
    collectors = [
        ("EIASS_초안공람_협의결과", lambda: crawl_eiass(max_items=40)),
        ("나라장터_G2B_Playwright", lambda: crawl_g2b_notices(days_back=90, max_per_kw=25)),
        ("KDI_PIMAC", lambda: crawl_kdi_pimac(max_per_board=12)),
        ("서울시_고시공고_용역", lambda: crawl_seoul_notices(max_per_kw=6)),
        ("인천시_고시공고", lambda: crawl_incheon_notices(max_pages=6, max_items=25)),
    ]

    for cname, fn in collectors:
        try:
            items = fn()
            stats["sources"][cname] = len(items)
            all_items.extend(items)
        except Exception as e:
            logger.error(f"[Collector {cname} failed] {e}")
            stats["sources"][cname] = f"error: {e}"

    if include_eiass_full:
        try:
            eiass_full_items, bstats = crawl_eiass_all_since(start_year=2025, end_year=datetime.now().year)
            stats["sources"]["EIASS_6대평가_2025이후_전수"] = len(eiass_full_items)
            stats["eiass_boards"] = bstats
            all_items.extend(eiass_full_items)
        except Exception as e:
            logger.error(f"[EIASS full crawl failed] {e}")
            stats["sources"]["EIASS_6대평가_2025이후_전수"] = f"error: {e}"

    # 2) DB 트랜잭션은 WAL + busy_timeout=60초로 짧게 실행
    conn = _open_db()
    ensure_detected_issues_schema(conn)
    if purge_dummies:
        stats["purged_dummies"] = purge_legacy_dummy_rows(conn)

    try:
        redev_items = load_verified_redev_notices(conn)
        stats["sources"]["정비구역_공식고시"] = len(redev_items)
        all_items.extend(redev_items)
    except Exception as e:
        stats["sources"]["정비구역_공식고시"] = f"error: {e}"

    try:
        from crawler.public_corp_crawler import crawl_public_corp_notices
        pub_res = crawl_public_corp_notices(conn)
        stats["sources"]["공공기관_LH_SH_GH_부동산원_HUG"] = pub_res.get("total", 0)
        stats["public_corp_by_org"] = pub_res.get("by_org", {})
    except Exception as e:
        stats["sources"]["공공기관_LH_SH_GH_부동산원_HUG"] = f"error: {e}"

    try:
        from crawler.press_release_crawler import crawl_national_press_releases
        press_items = crawl_national_press_releases(conn)
        stats["sources"]["국토부_시도_50만대도시_보도자료"] = len(press_items)
    except Exception as e:
        stats["sources"]["국토부_시도_50만대도시_보도자료"] = f"error: {e}"

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = conn.cursor()
    saved = 0
    from crawler.dev_plan_doc_analyzer import classify_6_domain
    for it in all_items:
        lat, lng, rlabel = resolve_region_coords(it.get("region"), it.get("title"), it.get("keywords"))
        dkey = make_dedup_key(it["source"], it.get("notice_no", ""), it["title"], it["url"])
        mdom_calc = it.get("map_domain") or classify_6_domain(
            it.get("title", ""), it.get("description", ""), it.get("agency", "")
        )
        cal_score, cal_stars = compute_importance(
            title=it["title"],
            category=it["category"],
            stage=it["stage"],
            source=it["source"],
            review_date=it["review_date"],
            completion_date=it["completion_date"],
            completion_type=it["completion_type"],
            agency=it.get("agency", ""),
            map_domain=mdom_calc,
            dedup_key=dkey,
            status_label=it.get("status_label", ""),
            description=it.get("description", ""),
            url=it.get("url", ""),
        )
        it["importance_score"] = cal_score
        it["importance_stars"] = cal_stars
        try:
            cur.execute("""
                INSERT INTO detected_issues (
                    title, source, scanned_date, keywords, status_label, description, url,
                    region, category, importance_stars, latitude, longitude,
                    stage, review_date, completion_date, completion_type, importance_score,
                    agency, notice_no, original_content, attachments_json, dedup_key, is_real, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                ON CONFLICT(dedup_key) DO UPDATE SET
                    title=excluded.title,
                    status_label=excluded.status_label,
                    description=excluded.description,
                    category=excluded.category,
                    stage=excluded.stage,
                    review_date=excluded.review_date,
                    completion_date=excluded.completion_date,
                    completion_type=excluded.completion_type,
                    importance_score=excluded.importance_score,
                    importance_stars=excluded.importance_stars,
                    original_content=CASE WHEN length(excluded.original_content) > length(COALESCE(detected_issues.original_content, '')) THEN excluded.original_content ELSE detected_issues.original_content END,
                    attachments_json=excluded.attachments_json,
                    latitude=excluded.latitude,
                    longitude=excluded.longitude,
                    is_real=1,
                    updated_at=excluded.updated_at
            """, (
                it["title"], it["source"], it["review_date"], it["keywords"], it["status_label"],
                it["description"], it["url"], it.get("region") or rlabel, it["category"],
                it["importance_stars"], lat, lng,
                it["stage"], it["review_date"], it["completion_date"], it["completion_type"],
                it["importance_score"], it.get("agency", ""), it.get("notice_no", ""),
                it.get("original_content", ""), it.get("attachments_json", "[]"),
                dkey, now_str
            ))
            saved += 1
        except Exception as e:
            logger.warning(f"[Upsert skip] {it.get('title', '')[:40]}: {e}")

    try:
        from crawler.metro_redev_sync import sync_metro_redevelopment_to_issues
        stats["metro_redev_sync"] = sync_metro_redevelopment_to_issues(conn)
    except Exception as e:
        logger.warning(f"[MetroRedevSync in crawl] {e}")

    conn.commit()
    cur.execute("SELECT COUNT(*) FROM detected_issues WHERE is_real = 1")
    stats["total_real_in_db"] = cur.fetchone()[0]
    stats["inserted_or_updated"] = saved
    stats["elapsed_sec"] = round((datetime.now() - started_at).total_seconds(), 2)
    conn.close()
    return stats


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    res = run_full_early_detection_crawl(purge_dummies=True)
    print(json.dumps(res, ensure_ascii=False, indent=2))
