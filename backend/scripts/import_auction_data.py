import pandas as pd
import sqlite3
import os
import sys
import datetime
import re
import json
import urllib.parse
import urllib.request

DB_PATH = os.path.join(os.path.dirname(__file__), '../data/map_data.db')
KAKAO_REST_API_KEY = "9e5265220f87e54e4379077cb60071bb"

SIDO_BOUNDS = {
    "서울": (37.40, 37.72, 126.75, 127.20),
    "경기": (36.85, 38.35, 126.35, 127.90),
    "인천": (37.00, 37.85, 124.50, 126.85),
    "강원": (37.00, 38.65, 127.05, 129.40),
    "충북": (36.00, 37.30, 127.25, 128.70),
    "충남": (35.95, 37.05, 125.50, 127.65),
    "대전": (36.15, 36.52, 127.23, 127.58),
    "세종": (36.40, 36.75, 127.10, 127.45),
    "전북": (35.25, 36.18, 125.95, 127.95),
    "전남": (33.85, 35.55, 125.05, 127.95),
    "광주": (35.03, 35.30, 126.63, 127.03),
    "경북": (35.53, 37.56, 127.78, 129.65),
    "대구": (35.60, 36.35, 128.33, 128.88),
    "경남": (34.48, 35.92, 127.55, 129.25),
    "부산": (34.95, 35.42, 128.75, 129.35),
    "울산": (35.33, 35.75, 128.95, 129.50),
    "제주": (33.08, 34.02, 126.10, 127.00),
}


def normalize_sido_prefix(addr: str) -> str:
    a = str(addr or "").strip()
    if not a:
        return ""
    token = a.split()[0]
    mapping = {
        "서울특별시": "서울", "서울시": "서울", "서울": "서울",
        "경기도": "경기", "경기": "경기",
        "인천광역시": "인천", "인천시": "인천", "인천": "인천",
        "강원특별자치도": "강원", "강원도": "강원", "강원": "강원",
        "충청북도": "충북", "충북": "충북",
        "충청남도": "충남", "충남": "충남",
        "대전광역시": "대전", "대전시": "대전", "대전": "대전",
        "세종특별자치시": "세종", "세종시": "세종", "세종": "세종",
        "전북특별자치도": "전북", "전라북도": "전북", "전북": "전북",
        "전라남도": "전남", "전남": "전남",
        "광주광역시": "광주", "광주시": "광주", "광주": "광주",
        "경상북도": "경북", "경북": "경북",
        "대구광역시": "대구", "대구시": "대구", "대구": "대구",
        "경상남도": "경남", "경남": "경남",
        "부산광역시": "부산", "부산시": "부산", "부산": "부산",
        "울산광역시": "울산", "울산시": "울산", "울산": "울산",
        "제주특별자치도": "제주", "제주도": "제주", "제주": "제주",
    }
    return mapping.get(token, token[:2])


def is_coord_valid_for_address(addr: str, lat: float, lng: float) -> bool:
    if lat <= 30 or lng <= 120:
        return False
    sido = normalize_sido_prefix(addr)
    bounds = SIDO_BOUNDS.get(sido)
    if not bounds:
        return True
    min_lat, max_lat, min_lng, max_lng = bounds
    return (min_lat <= lat <= max_lat) and (min_lng <= lng <= max_lng)


def kakao_geocode_fallback(address: str):
    q = str(address or "").strip()
    if not q:
        return (0.0, 0.0)
    q_clean = re.sub(r"\s+외\s*\d*\s*필지.*$", "", q)
    q_clean = re.sub(r"\(.*?\)", "", q_clean).strip()
    headers = {"Authorization": f"KakaoAK {KAKAO_REST_API_KEY}"}
    for query_str in (q_clean, " ".join(q_clean.split()[:4]), " ".join(q_clean.split()[:3])):
        if not query_str:
            continue
        for ep in ("address", "keyword"):
            try:
                url = f"https://dapi.kakao.com/v2/local/search/{ep}.json?query={urllib.parse.quote(query_str)}"
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=4) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    docs = data.get("documents") or []
                    if docs:
                        lng, lat = float(docs[0]["x"]), float(docs[0]["y"])
                        if is_coord_valid_for_address(q, lat, lng):
                            return (lat, lng)
            except Exception:
                pass
    return (0.0, 0.0)


def get_base_data_dir():
    base_data_dir = os.path.join(os.path.dirname(__file__), '../../data')
    if not os.path.exists(base_data_dir):
        base_data_dir = 'data'
    return base_data_dir


def get_latest_excel_path():
    base_data_dir = get_base_data_dir()
    search_dirs = [
        os.path.join(base_data_dir, '경공매업데이트'),
        base_data_dir,
    ]
    excel_files = []
    for d in search_dirs:
        if os.path.exists(d):
            for f in os.listdir(d):
                if f.startswith('경공매데이터') and f.endswith('.xlsx') and not f.startswith('~$'):
                    path = os.path.join(d, f)
                    excel_files.append((os.path.getmtime(path), path))
    if excel_files:
        excel_files.sort(reverse=True)
        print(f"Detected latest Auction/Public Excel file: {excel_files[0][1]}")
        return excel_files[0][1]
    return os.path.join(base_data_dir, '경공매데이터_260515.xlsx')


def get_latest_npl_excel_path():
    base_data_dir = get_base_data_dir()
    update_dir = os.path.join(base_data_dir, '경공매업데이트')
    npl_files = []
    if os.path.exists(update_dir):
        for f in os.listdir(update_dir):
            if ('NPL' in f.upper() or '예정물건' in f) and f.endswith('.xlsx') and not f.startswith('~$'):
                path = os.path.join(update_dir, f)
                if os.path.getsize(path) > 50000:
                    npl_files.append((os.path.getmtime(path), path))
    if npl_files:
        npl_files.sort(reverse=True)
        print(f"Detected latest NPL Excel file: {npl_files[0][1]}")
        return npl_files[0][1]
    return ""


EXCEL_PATH = sys.argv[1] if len(sys.argv) > 1 else get_latest_excel_path()
NPL_EXCEL_PATH = sys.argv[2] if len(sys.argv) > 2 else get_latest_npl_excel_path()


MULTI_UNIT_ADDR_RE = re.compile(r'(제?\s*[A-Za-z가-힣]?\d+(?:-\d+)?호|다세대|연립|빌라|도시형생활주택)')


def normalize_auction_property_type(raw_type: str, address: str = "") -> str:
    """경공매 원본 물건유형 정규화:
    - '기타주거용건물', '다중주택', '이동식주택'은 주소상 구분건물(호수·다세대·연립·빌라·도시형생활주택)이면 '다세대',
      그 외 단독/통건물 형태는 '단독'으로 분류.
    - 숙박 관련 키워드(모텔/호텔/펜션/여관/콘도/리조트)는 '숙박'으로 통일.
    """
    t = str(raw_type or '').strip()
    if not t or t == 'nan':
        return '기타'
    addr = str(address or '').strip()
    if t in ('기타주거용건물', '다중주택', '이동식주택'):
        if MULTI_UNIT_ADDR_RE.search(addr):
            return '다세대'
        return '단독'
    if any(w in t for w in ('숙박', '모텔', '호텔', '펜션', '여관', '콘도', '리조트')):
        return '숙박'
    return t


def classify_npl_property_type(raw_kind: str, address: str = "") -> str:
    k = str(raw_kind or '').strip()
    if not k or k == 'nan':
        return '기타'
    if k in ('기타주거용건물', '다중주택', '이동식주택'):
        return normalize_auction_property_type(k, address)
    if '아파트' in k or '주상복합' in k:
        return '아파트'
    if any(w in k for w in ('다세대', '연립', '빌라', '도시형생활주택')):
        return '다세대'
    if '오피스텔' in k:
        return '오피스텔'
    if any(w in k for w in ('단독', '다가구', '농가주택', '전원주택')):
        return '단독'
    if any(w in k for w in ('지식산업', '아파트형공장', '지산')):
        return '지산'
    if any(w in k for w in ('근린상가', '구분상가', '상가', '점포', '상업용')):
        return '집합'
    if any(w in k for w in ('근린생활시설', '근린시설', '업무시설', '빌딩', '사옥', '의료', '교육', '종교', '문화')):
        return '일반'
    if any(w in k for w in ('임야', '전', '답', '대지', '토지', '잡종지', '과수원', '목장', '도로', '하천', '묘지', '염전', '양어장')):
        return '토지'
    if any(w in k for w in ('공장', '창고')):
        return '공장'
    if any(w in k for w in ('숙박', '모텔', '호텔', '펜션', '여관', '콘도', '리조트')):
        return '숙박'
    return k


def normalize_case_no(raw_cno: str) -> str:
    c = str(raw_cno or '').strip()
    if not c or c == 'nan':
        return ''
    m = re.match(r'^(\d{4})\s*타경\s*(\d+)(.*)$', c)
    if m:
        suffix = m.group(3).strip()
        return f"{m.group(1)} 타경 {m.group(2)}{suffix}"
    return c


def normalize_case_key_for_dedup(raw_cno: str) -> str:
    """중복 판별용 사건번호 정규화 (법원 접두사 [서울중앙] 및 공백 제거)."""
    c = str(raw_cno or '').strip()
    c = re.sub(r'^\[[^\]]+\]\s*', '', c)
    c = re.sub(r'\s+', '', c)
    return c.upper()


def normalize_addr_for_dedup(addr: str) -> str:
    """중복 판별용 주소 정규화 (시도 명칭 통일 + 다중 공백 제거)."""
    s = str(addr or '').strip()
    if not s or s == 'nan':
        return ''
    repl = [
        ('서울특별시', '서울'), ('서울시', '서울'),
        ('경기도', '경기'), ('인천광역시', '인천'), ('인천시', '인천'),
        ('강원특별자치도', '강원'), ('강원도', '강원'),
        ('충청북도', '충북'), ('충청남도', '충남'),
        ('대전광역시', '대전'), ('대전시', '대전'),
        ('세종특별자치시', '세종'), ('세종시', '세종'),
        ('전북특별자치도', '전북'), ('전라북도', '전북'),
        ('전라남도', '전남'), ('광주광역시', '광주'), ('광주시', '광주'),
        ('경상북도', '경북'), ('대구광역시', '대구'), ('대구시', '대구'),
        ('경상남도', '경남'), ('부산광역시', '부산'), ('부산시', '부산'),
        ('울산광역시', '울산'), ('울산시', '울산'),
        ('제주특별자치도', '제주'), ('제주도', '제주'),
    ]
    for src, dst in repl:
        if s.startswith(src):
            s = dst + s[len(src):]
            break
    s = re.sub(r'\s+', ' ', s).strip()
    return s


def extract_jibun_core_for_dedup(addr: str) -> str:
    """시도+시군구+읍면동/리+지번 핵심 키 추출 (호수/건물명 표기 차이를 흡수하면서 타 지역 오삭제 방지)."""
    s = normalize_addr_for_dedup(addr)
    if not s:
        return ''
    s = re.sub(r'\s+외\s*\d+\s*(?:필지|건).*$', '', s)
    s = re.sub(r'\(.*?\)', '', s).strip()
    m = re.match(
        r'^([가-힣]+\s+[가-힣0-9]+(?:시|군|구)(?:\s+[가-힣0-9]+구)?\s+[가-힣0-9]+(?:읍|면|동|가|리)\s+(?:산\s*)?\d+(?:-\d+)?)\b',
        s,
    )
    return m.group(1).strip() if m else s


def parse_sale_date_str(sale_date_val) -> str:
    if pd.isna(sale_date_val) or str(sale_date_val).strip() in ['0', '0.0', 'nan', 'None', '']:
        return ""
    if isinstance(sale_date_val, datetime.datetime):
        return sale_date_val.strftime('%Y-%m-%d')
    s_raw = str(sale_date_val).strip()
    m_yy = re.match(r'^(\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})$', s_raw)
    m_yyyy = re.match(r'^(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})', s_raw)
    if m_yy:
        yy, mm, dd = int(m_yy.group(1)), int(m_yy.group(2)), int(m_yy.group(3))
        return f"20{yy:02d}-{mm:02d}-{dd:02d}"
    if m_yyyy:
        yyyy, mm, dd = int(m_yyyy.group(1)), int(m_yyyy.group(2)), int(m_yyyy.group(3))
        return f"{yyyy:04d}-{mm:02d}-{dd:02d}"
    try:
        dt = pd.to_datetime(s_raw, yearfirst=True)
        if pd.notna(dt) and dt.year > 1970:
            return dt.strftime('%Y-%m-%d')
    except Exception:
        pass
    return s_raw


def import_auctions():
    print(f"[1/2] Reading Main Auction/Public Excel file: {EXCEL_PATH}")
    df = pd.read_excel(EXCEL_PATH, header=0, engine="calamine")
    if '사건번호' not in df.columns:
        df = pd.read_excel(EXCEL_PATH, header=1, engine="calamine")
    if '사건번호' not in df.columns:
        df = pd.read_excel(EXCEL_PATH, header=2, engine="calamine")

    print(f"Loaded {len(df)} rows from main Excel. Columns: {df.columns.tolist()[:10]}...")

    batch = []
    skipped = 0
    main_dup_removed = 0
    seen_main_exact = set()       # (case_key, norm_addr)
    seen_main_case_jibun = set()  # (case_key, jibun_core)

    for row in df.to_dict('records'):
        try:
            lat_val = row.get('위도')
            lng_val = row.get('경도')
            if pd.isna(lat_val) or pd.isna(lng_val):
                skipped += 1
                continue
            lat = float(str(lat_val).replace(',', '').strip())
            lng = float(str(lng_val).replace(',', '').strip())
            if lat == 0 or lng == 0:
                skipped += 1
                continue

            case_no = str(row.get('사건번호', '')).strip()
            if not case_no or case_no == 'nan':
                skipped += 1
                continue

            address = str(row.get('주소', '')).strip()
            case_key = normalize_case_key_for_dedup(case_no)
            norm_addr = normalize_addr_for_dedup(address)
            jibun_core = extract_jibun_core_for_dedup(address)
            main_exact_key = (case_key, norm_addr)
            if main_exact_key in seen_main_exact:
                main_dup_removed += 1
                continue

            raw_sale_type = str(row.get('구분', '')).strip()
            bid_status_str = str(row.get('입찰상황', '')).strip()
            notes_for_sale_type = " ".join([
                raw_sale_type,
                bid_status_str,
                str(row.get('특이사항', '')),
                str(row.get('특이사항1', '')),
                str(row.get('특이코드', ''))
            ])
            if 'NPL' in notes_for_sale_type.upper() or '경매예정' in notes_for_sale_type or '예정물건' in notes_for_sale_type:
                sale_type = 'NPL'
            elif '수의계약' in notes_for_sale_type:
                sale_type = '수의계약'
            else:
                sale_type = raw_sale_type

            property_type = str(row.get('형태', '')).strip()
            if not property_type or property_type == 'nan' or property_type == '대분류없음':
                property_type = str(row.get('종류', '')).strip()
            property_type = normalize_auction_property_type(property_type, address)

            if not is_coord_valid_for_address(address, lat, lng):
                fixed_lat, fixed_lng = kakao_geocode_fallback(address)
                if fixed_lat > 30 and fixed_lng > 120:
                    lat, lng = fixed_lat, fixed_lng
                else:
                    skipped += 1
                    continue

            try:
                appraisal_str = str(row.get('감정가(M)', '0')).replace(',', '').strip()
                min_price_str = str(row.get('최저가(M)', '0')).replace(',', '').strip()
                appraisal_price = float(appraisal_str) if appraisal_str and appraisal_str != 'nan' else 0
                min_price = float(min_price_str) if min_price_str and min_price_str != 'nan' else 0
            except ValueError:
                appraisal_price = 0
                min_price = 0

            if appraisal_price > 0:
                min_bid_rate = round((min_price / appraisal_price) * 100, 1)
            else:
                min_bid_rate = 0

            area_size = float(row.get('전용면적(평)', 0)) if pd.notna(row.get('전용면적(평)')) else 0
            subway_dist = float(row.get('역거리', 0)) if pd.notna(row.get('역거리')) else 0
            univ_dist = float(row.get('대학거리', 0)) if pd.notna(row.get('대학거리')) else 0
            ind_dist = float(row.get('산단거리', 0)) if pd.notna(row.get('산단거리')) else 0
            elite_school = str(row.get('학군', '')).strip()

            try:
                households = int(float(row.get('세대수', 0))) if pd.notna(row.get('세대수')) else 0
            except ValueError:
                households = 0

            try:
                land_size_str = str(row.get('대지권(평)', '0')).replace(',', '').strip()
                land_size = float(land_size_str) if land_size_str and land_size_str != 'nan' else 0
            except ValueError:
                land_size = 0

            try:
                mppp_str = str(row.get('평당최저가격', '0')).replace(',', '').strip()
                min_price_per_pyeong = float(mppp_str) if mppp_str and mppp_str != 'nan' else 0
            except ValueError:
                min_price_per_pyeong = 0

            notes = [
                str(row.get('특이사항', '')),
                str(row.get('특이사항1', '')),
                str(row.get('특이코드', '')),
                str(row.get('HUG포기', ''))
            ]
            special_notes = " ".join([n for n in notes if n != 'nan' and n.strip()])

            try:
                olp_str = str(row.get('시가표준액', '0')).replace(',', '').strip()
                official_land_price = float(olp_str) if olp_str and olp_str != 'nan' else 0
            except ValueError:
                official_land_price = 0

            if official_land_price <= 0 and appraisal_price > 0:
                prop_str = str(property_type)
                if '아파트' in prop_str or '오피스텔' in prop_str:
                    ratio = 0.70
                elif '다세대' in prop_str or '연립' in prop_str or '빌라' in prop_str or '단독' in prop_str:
                    ratio = 0.68
                else:
                    ratio = 0.65
                official_land_price = round(appraisal_price * ratio, -4)

            sale_date = parse_sale_date_str(row.get('입찰일'))

            batch.append((
                case_no, sale_type, property_type, address,
                appraisal_price, min_price, min_bid_rate, lat, lng,
                area_size, subway_dist, univ_dist, ind_dist, elite_school,
                households, land_size, min_price_per_pyeong, special_notes,
                official_land_price, sale_date, 0
            ))
            seen_main_exact.add(main_exact_key)
            if jibun_core:
                seen_main_case_jibun.add((case_key, jibun_core))
        except Exception as e:
            if len(batch) == 0 and skipped == 0:
                print(f"Error on first failed row: {e}")
            skipped += 1

    print(f"  -> Main Excel prepared: {len(batch)} valid rows (internal duplicates removed: {main_dup_removed}, skipped invalid: {skipped}).")

    # [2/2] 두인경매 NPL(경매예정) 물건 엑셀 통합 적재 (내부 중복 + 메인 경공매 중복 제거)
    npl_added = 0
    npl_skipped = 0
    npl_internal_dup = 0
    npl_cross_dup = 0
    seen_npl_tids = set()
    seen_npl_exact = set()
    if NPL_EXCEL_PATH and os.path.exists(NPL_EXCEL_PATH):
        print(f"[2/2] Reading NPL Scheduled Auction Excel file: {NPL_EXCEL_PATH}")
        try:
            df_npl = pd.read_excel(NPL_EXCEL_PATH, header=0, engine="calamine")
            print(f"Loaded {len(df_npl)} rows from NPL Excel. Columns: {df_npl.columns.tolist()[:12]}...")
            for row in df_npl.to_dict('records'):
                try:
                    lat_val = row.get('y(위도)') if 'y(위도)' in row else row.get('위도')
                    lng_val = row.get('x(경도)') if 'x(경도)' in row else row.get('경도')
                    if pd.isna(lat_val) or pd.isna(lng_val):
                        npl_skipped += 1
                        continue
                    lat = float(str(lat_val).replace(',', '').strip())
                    lng = float(str(lng_val).replace(',', '').strip())
                    if lat <= 30 or lng <= 120:
                        npl_skipped += 1
                        continue

                    raw_cno = row.get('사건번호') if '사건번호' in row else row.get('saNo', '')
                    case_no = normalize_case_no(raw_cno)
                    if not case_no:
                        npl_skipped += 1
                        continue

                    court_nm = str(row.get('법원') if '법원' in row else row.get('crtDpt', '') or '').strip()
                    if court_nm == 'nan':
                        court_nm = ''
                    # 서로 다른 법원에서 사건번호만 동일한 엉뚱한 물건과 혼동되지 않도록 법원 약칭(예: [서울중앙] 2026 타경 102308) 또는 고유 주소를 명확히 보존
                    court_short = court_nm.split()[0].replace('지방법원', '').replace('지원', '') if court_nm else ''
                    if court_short and f"[{court_short}]" not in case_no:
                        display_case_no = f"[{court_short}] {case_no}"
                    else:
                        display_case_no = case_no

                    addr = str(row.get('주소') or row.get('regnAdrs') or row.get('landAdrs') or row.get('roadAdrs') or '').strip()
                    if not addr or addr == 'nan':
                        npl_skipped += 1
                        continue

                    raw_kind = str(row.get('종류') if '종류' in row else row.get('ctgr', '')).strip()
                    property_type = classify_npl_property_type(raw_kind, addr)

                    # 2단계/3단계 정밀 중복 제거:
                    # (a) NPL 내부 중복: 동일 tid 또는 동일 (법원, 사건번호, 정규화 주소)
                    tid_str = str(row.get('tid') or '').strip()
                    if tid_str in ('nan', 'None', '0', '0.0'):
                        tid_str = ''
                    npl_case_key = normalize_case_key_for_dedup(case_no)
                    npl_norm_addr = normalize_addr_for_dedup(addr)
                    npl_jibun_core = extract_jibun_core_for_dedup(addr)
                    npl_exact_key = (court_short, npl_case_key, npl_norm_addr)

                    if (tid_str and tid_str in seen_npl_tids) or (npl_exact_key in seen_npl_exact):
                        npl_internal_dup += 1
                        continue

                    # (b) 메인 경공매 파일과의 중복: 동일 사건번호 + 동일 주소(또는 동일 지번핵심) -> 본 경매 우선 유지, NPL 삭제
                    if (npl_case_key, npl_norm_addr) in seen_main_exact or (
                        npl_jibun_core and (npl_case_key, npl_jibun_core) in seen_main_case_jibun
                    ):
                        npl_cross_dup += 1
                        continue

                    if not is_coord_valid_for_address(addr, lat, lng):
                        fixed_lat, fixed_lng = kakao_geocode_fallback(addr)
                        if fixed_lat > 30 and fixed_lng > 120:
                            lat, lng = fixed_lat, fixed_lng
                        else:
                            npl_skipped += 1
                            continue

                    try:
                        apsl_raw = row.get('apslAmt') if 'apslAmt' in row else row.get('감정가(M)', 0)
                        minb_raw = row.get('minbAmt') if 'minbAmt' in row else row.get('최저가(M)', 0)
                        claim_raw = row.get('채권청구액') if '채권청구액' in row else row.get('billAmt', 0)
                        appraisal_price = float(str(apsl_raw or '0').replace(',', '').strip()) if pd.notna(apsl_raw) else 0.0
                        min_price = float(str(minb_raw or '0').replace(',', '').strip()) if pd.notna(minb_raw) else 0.0
                        claim_price = float(str(claim_raw or '0').replace(',', '').strip()) if pd.notna(claim_raw) else 0.0
                    except Exception:
                        appraisal_price = 0.0
                        min_price = 0.0
                        claim_price = 0.0

                    if appraisal_price > 0 and min_price > 0:
                        min_bid_rate = round((min_price / appraisal_price) * 100, 1)
                    else:
                        min_bid_rate = 0.0

                    # 건물/토지 면적(㎡ -> 평 변환)
                    try:
                        bldg_sqm = float(str(row.get('건물') if '건물' in row else row.get('buildingArea(㎡)', 0) or 0).replace(',', '').strip())
                    except Exception:
                        bldg_sqm = 0.0
                    try:
                        land_sqm = float(str(row.get('토지') if '토지' in row else row.get('landArea(㎡)', 0) or 0).replace(',', '').strip())
                    except Exception:
                        land_sqm = 0.0

                    area_size = round(bldg_sqm / 3.305785, 2) if bldg_sqm > 0 else 0.0
                    land_size = round(land_sqm / 3.305785, 2) if land_sqm > 0 else 0.0

                    ini_dt = parse_sale_date_str(row.get('경매개시일') if '경매개시일' in row else row.get('iniDt', ''))
                    shr_dt = parse_sale_date_str(row.get('배당종기') if '배당종기' in row else row.get('shrDt', ''))
                    bid_dt = parse_sale_date_str(row.get('bidDt') if 'bidDt' in row else row.get('입찰일', ''))

                    sale_date = bid_dt
                    if not sale_date:
                        if shr_dt:
                            sale_date = f"배당종기 {shr_dt}"
                        elif ini_dt:
                            sale_date = f"개시일 {ini_dt}"
                        else:
                            sale_date = "경매예정(NPL)"

                    note_parts = ["NPL(경매예정)"]
                    if raw_kind and raw_kind != 'nan':
                        note_parts.append(f"분류:{raw_kind}")
                    if court_nm:
                        note_parts.append(f"법원:{court_nm}")
                    if ini_dt:
                        note_parts.append(f"개시일:{ini_dt}")
                    if shr_dt:
                        note_parts.append(f"배당종기:{shr_dt}")
                    if claim_price > 0:
                        note_parts.append(f"채권청구액:{int(claim_price):,}원")
                    special_notes = " | ".join(note_parts)

                    min_price_per_pyeong = 0.0
                    if min_price > 0 and area_size > 0:
                        min_price_per_pyeong = round((min_price / 10000.0) / area_size, 1)

                    batch.append((
                        display_case_no, 'NPL', property_type, addr,
                        appraisal_price, min_price, min_bid_rate, lat, lng,
                        area_size, 0.0, 0.0, 0.0, '',
                        0, land_size, min_price_per_pyeong, special_notes,
                        0.0, sale_date, 0
                    ))
                    if tid_str:
                        seen_npl_tids.add(tid_str)
                    seen_npl_exact.add(npl_exact_key)
                    npl_added += 1
                except Exception:
                    npl_skipped += 1
            print(
                f"  -> NPL Excel prepared: {npl_added} valid NPL rows "
                f"(NPL internal dup removed: {npl_internal_dup}, cross-dup with main removed: {npl_cross_dup}, skipped invalid: {npl_skipped})."
            )
            print(
                f"  -> [중복 제거 합계] 총 {main_dup_removed + npl_internal_dup + npl_cross_dup:,}건 삭제 "
                f"(경공매 내부 {main_dup_removed:,} + NPL 내부 {npl_internal_dup:,} + 경공매↔NPL 중복 {npl_cross_dup:,})"
            )
        except Exception as e:
            print(f"  [WARN] Failed to load NPL Excel {NPL_EXCEL_PATH}: {e}")
    else:
        print("[2/2] No separate NPL Excel file found; proceeding with main Excel only.")

    print(f"Total prepared rows: {len(batch)} (Auction/Public + NPL). Writing to DB...")
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.execute("PRAGMA busy_timeout = 30000;")
    cursor = conn.cursor()

    cursor.execute('DROP TABLE IF EXISTS auctions')
    cursor.execute('''
        CREATE TABLE auctions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            case_no TEXT,
            sale_type TEXT,
            property_type TEXT,
            address TEXT,
            appraisal_price REAL,
            min_price REAL,
            min_bid_rate REAL,
            lat REAL,
            lng REAL,
            area_size REAL,
            subway_dist REAL,
            univ_dist REAL,
            ind_dist REAL,
            elite_school TEXT,
            households INTEGER,
            land_size REAL,
            min_price_per_pyeong REAL,
            special_notes TEXT,
            official_land_price REAL,
            sale_date TEXT,
            is_unexecuted BOOLEAN DEFAULT 0
        )
    ''')

    cursor.executemany('''
        INSERT INTO auctions (
            case_no, sale_type, property_type, address,
            appraisal_price, min_price, min_bid_rate, lat, lng,
            area_size, subway_dist, univ_dist, ind_dist, elite_school,
            households, land_size, min_price_per_pyeong, special_notes,
            official_land_price, sale_date, is_unexecuted
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', batch)

    print("Creating DB indexes for high-speed queries...")
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_auctions_lat_lng ON auctions(lat, lng)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_auctions_sale_type ON auctions(sale_type)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_auctions_min_rate ON auctions(min_bid_rate)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_auctions_case_no ON auctions(case_no)')

    conn.commit()
    conn.close()
    print(f"Successfully inserted {len(batch)} total properties (including {npl_added} NPL items) into DB.")


if __name__ == '__main__':
    import_auctions()
