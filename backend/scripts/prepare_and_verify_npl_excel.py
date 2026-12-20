# -*- coding: utf-8 -*-
"""
1) 경공매데이터_업데이트_대항력추가.xlsx 복원 및 시도 경계 무결성 검증
2) 두인경매_NPL예정물건_20261127_222617.xlsx 의 위도/경도 좌표를
   사건번호(saNo) 매칭을 100% 배제하고 오직:
   - (tid + 주소 시군구 일치) 또는
   - 정확한 주소(regnAdrs / landAdrs / roadAdrs) 일치 + 시도 경계 검증
   - 미매칭 신규 주소는 Kakao Local API 지오코딩 + 시도 경계 검증
   으로 채워 넣어 사건번호만 같은 엉뚱한 지역 물건이 절대 표시되지 않도록 보장합니다.
"""
import os
import re
import sys
import json
import shutil
import sqlite3
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd
import requests

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

KAKAO_REST_API_KEY = "9e5265220f87e54e4379077cb60071bb"

UPDATE_DIR = r"c:\Users\llll\Documents\두인경매\바이브코딩\data\경공매업데이트"
ONBID_DIR = r"c:\Users\llll\Documents\두인경매\온비드크롤링"
DB_PATH = r"c:\Users\llll\Documents\두인경매\바이브코딩\backend\data\map_data.db"

MAIN_EXCEL = os.path.join(UPDATE_DIR, "경공매데이터_업데이트_대항력추가.xlsx")
MAIN_BACKUP = os.path.join(UPDATE_DIR, "backups", "경공매데이터_업데이트_대항력추가_20261128_020733.xlsx")


def detect_latest_npl_excel() -> str:
    cands = []
    if os.path.exists(UPDATE_DIR):
        for fn in os.listdir(UPDATE_DIR):
            if ("NPL" in fn.upper() or "예정물건" in fn) and fn.endswith(".xlsx") and not fn.startswith("~$") and not fn.endswith(".tmp.xlsx"):
                fp = os.path.join(UPDATE_DIR, fn)
                if os.path.getsize(fp) > 50000:
                    cands.append((os.path.getmtime(fp), fp))
    if cands:
        cands.sort(reverse=True)
        return cands[0][1]
    return os.path.join(UPDATE_DIR, "두인경매_NPL예정물건.xlsx")


NPL_LATEST = sys.argv[1] if len(sys.argv) > 1 else detect_latest_npl_excel()
NPL_PREV = os.path.join(ONBID_DIR, "두인경매_NPL예정물건_20261120_120228.xlsx")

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


def normalize_addr_key(addr: str) -> str:
    s = str(addr or "").strip()
    if not s or s == "nan":
        return ""
    s = (
        s.replace("서울특별시", "서울")
        .replace("서울시", "서울")
        .replace("경기도", "경기")
        .replace("인천광역시", "인천")
        .replace("인천시", "인천")
        .replace("충청남도", "충남")
        .replace("강원특별자치도", "강원")
        .replace("강원도", "강원")
        .replace("전라남도", "전남")
        .replace("광주광역시", "광주")
    )
    s = re.sub(r"\s+", " ", s).strip()
    return s


def extract_jibun_core(addr: str) -> str:
    """주소에서 동·호수/건물명을 제외한 '시도 + 시군구 + 읍면동/리 + 번지' 핵심 지번 키 추출"""
    s = normalize_addr_key(addr)
    if not s:
        return ""
    s = re.sub(r"\s+외\s*\d+\s*(?:필지|건).*$", "", s)
    s = re.sub(r"\(.*?\)", "", s).strip()
    m = re.match(
        r"^([가-힣]+\s+[가-힣0-9]+(?:시|군|구)(?:\s+[가-힣0-9]+구)?\s+[가-힣0-9]+(?:읍|면|동|가|리)\s+(?:산\s*)?\d+(?:-\d+)?)\b",
        s,
    )
    if m:
        return m.group(1).strip()
    return s


def is_coord_valid_for_address(addr: str, lat: float, lng: float) -> bool:
    if lat <= 30 or lng <= 120:
        return False
    sido = normalize_sido_prefix(addr)
    bounds = SIDO_BOUNDS.get(sido)
    if not bounds:
        return True
    min_lat, max_lat, min_lng, max_lng = bounds
    return (min_lat <= lat <= max_lat) and (min_lng <= lng <= max_lng)


def kakao_geocode_address(addr_tuple) -> tuple:
    """
    (regnAdrs, landAdrs, roadAdrs) 후보 주소들을 순서대로 Kakao Local API로 지오코딩하되,
    반드시 주소의 시·도 경계(is_coord_valid_for_address)를 통과하는 좌표만 반환합니다.
    """
    regn_a, land_a, road_a = addr_tuple
    primary_addr = regn_a or land_a or road_a
    if not primary_addr:
        return (0.0, 0.0)

    candidates = []
    for raw in (land_a, road_a, regn_a):
        s = str(raw or "").strip()
        if not s or s == "nan":
            continue
        s_clean = re.sub(r"\s+외\s*\d+\s*(?:필지|건).*$", "", s)
        s_clean = re.sub(r"\(.*?\)", "", s_clean).strip()
        if s_clean and s_clean not in candidates:
            candidates.append(s_clean)
        core = extract_jibun_core(s_clean)
        if core and core not in candidates:
            candidates.append(core)
        parts = s_clean.split()
        if len(parts) >= 4:
            p4 = " ".join(parts[:4])
            if p4 not in candidates:
                candidates.append(p4)

    headers = {"Authorization": f"KakaoAK {KAKAO_REST_API_KEY}"}
    for q in candidates:
        for ep in ("address", "keyword"):
            try:
                resp = requests.get(
                    f"https://dapi.kakao.com/v2/local/search/{ep}.json",
                    headers=headers,
                    params={"query": q, "size": 1},
                    timeout=5,
                )
                if resp.status_code == 200:
                    docs = resp.json().get("documents") or []
                    if docs:
                        lng = float(docs[0].get("x") or 0.0)
                        lat = float(docs[0].get("y") or 0.0)
                        if is_coord_valid_for_address(primary_addr, lat, lng):
                            return (lng, lat)
            except Exception:
                pass
    return (0.0, 0.0)


def main():
    # 1. 경공매 마스터 엑셀 복원 확인
    if (not os.path.exists(MAIN_EXCEL) or os.path.getsize(MAIN_EXCEL) < 100000) and os.path.exists(MAIN_BACKUP):
        print(f"[1] Restoring 0-byte {MAIN_EXCEL} from {MAIN_BACKUP}...", flush=True)
        shutil.copy2(MAIN_BACKUP, MAIN_EXCEL)

    df_main = pd.read_excel(MAIN_EXCEL, engine="calamine")
    print(f"[1] Main Auction/Public Excel verified: {len(df_main):,} rows ({MAIN_EXCEL})", flush=True)

    # 2. 기존 검증 좌표 사전 구축 (사건번호는 절대 키로 쓰지 않고 오직 tid+주소 및 정확한 주소만 사용!)
    coord_by_tid_addr = {}
    coord_by_exact_addr = {}
    coord_by_jibun_core = {}

    # 2-0. 기존 로컬 DB auctions 테이블에서 검증 완료된 주소->좌표 캐시 로드 (초고속 매칭, 사건번호 미사용)
    if os.path.exists(DB_PATH):
        try:
            conn = sqlite3.connect(DB_PATH)
            cur = conn.cursor()
            cur.execute("SELECT address, lat, lng FROM auctions WHERE lat > 30 AND lng > 120")
            db_loaded = 0
            for addr_db, lat_db, lng_db in cur.fetchall():
                addr_s = str(addr_db or "").strip()
                if not addr_s or not is_coord_valid_for_address(addr_s, float(lat_db), float(lng_db)):
                    continue
                norm_a = normalize_addr_key(addr_s)
                core_a = extract_jibun_core(addr_s)
                if norm_a and norm_a not in coord_by_exact_addr:
                    coord_by_exact_addr[norm_a] = (float(lng_db), float(lat_db))
                if core_a and core_a not in coord_by_jibun_core:
                    coord_by_jibun_core[core_a] = (float(lng_db), float(lat_db))
                db_loaded += 1
            conn.close()
            print(f"[2-0] Preloaded {db_loaded:,} verified coordinates from existing DB auctions.", flush=True)
        except Exception as e:
            print(f"[2-0] DB cache load warning: {e}", flush=True)

    if os.path.exists(NPL_PREV):
        print(f"[2] Loading verified coordinates from previous NPL file: {NPL_PREV}", flush=True)
        df_prev_npl = pd.read_excel(NPL_PREV, engine="calamine")
        for r in df_prev_npl.to_dict("records"):
            try:
                lng = float(r.get("x(경도)") or 0.0)
                lat = float(r.get("y(위도)") or 0.0)
            except Exception:
                continue
            addr = str(r.get("regnAdrs") or r.get("landAdrs") or r.get("roadAdrs") or "").strip()
            if not addr or not is_coord_valid_for_address(addr, lat, lng):
                continue

            tid = str(r.get("tid") or "").strip()
            norm_a = normalize_addr_key(addr)
            core_a = extract_jibun_core(addr)
            if tid and core_a:
                coord_by_tid_addr[f"{tid}|{core_a}"] = (lng, lat)
            if norm_a:
                coord_by_exact_addr[norm_a] = (lng, lat)
            if core_a:
                coord_by_jibun_core[core_a] = (lng, lat)

    # 메인 경공매 엑셀에서도 '정확한 주소' 기준 검증 좌표만 보조 등록 (사건번호는 절대 사용하지 않음!)
    for r in df_main.to_dict("records"):
        try:
            lng = float(r.get("경도") or 0.0)
            lat = float(r.get("위도") or 0.0)
        except Exception:
            continue
        addr = str(r.get("주소") or "").strip()
        if not addr or not is_coord_valid_for_address(addr, lat, lng):
            continue
        norm_a = normalize_addr_key(addr)
        core_a = extract_jibun_core(addr)
        if norm_a and norm_a not in coord_by_exact_addr:
            coord_by_exact_addr[norm_a] = (lng, lat)
        if core_a and core_a not in coord_by_jibun_core:
            coord_by_jibun_core[core_a] = (lng, lat)

    print(
        f"  -> Address caches built (NO case_no used): tid+core={len(coord_by_tid_addr):,}, exact_addr={len(coord_by_exact_addr):,}, jibun_core={len(coord_by_jibun_core):,}",
        flush=True,
    )

    # 3. 최신 NPL 파일 로드 및 좌표 매핑
    print(f"[3] Loading latest NPL Excel: {NPL_LATEST}", flush=True)
    df_npl = pd.read_excel(NPL_LATEST, engine="calamine")
    records = df_npl.to_dict("records")

    matched_cache = 0
    to_geocode_map = {}  # core_key -> (regnAdrs, landAdrs, roadAdrs)

    for idx, r in enumerate(records):
        regn_a = str(r.get("regnAdrs") or "").strip()
        land_a = str(r.get("landAdrs") or "").strip()
        road_a = str(r.get("roadAdrs") or "").strip()
        if regn_a == "nan":
            regn_a = ""
        if land_a == "nan":
            land_a = ""
        if road_a == "nan":
            road_a = ""
        primary_a = regn_a or land_a or road_a

        # 이미 파일에 유효한 좌표가 있고 시도 경계도 일치하는지 먼저 확인
        lng_cur, lat_cur = 0.0, 0.0
        try:
            if pd.notna(r.get("x(경도)")) and pd.notna(r.get("y(위도)")):
                lng_cur = float(str(r.get("x(경도)")).replace(",", "").strip())
                lat_cur = float(str(r.get("y(위도)")).replace(",", "").strip())
        except Exception:
            lng_cur, lat_cur = 0.0, 0.0

        if is_coord_valid_for_address(primary_a, lat_cur, lng_cur):
            r["x(경도)"] = lng_cur
            r["y(위도)"] = lat_cur
            matched_cache += 1
            continue

        tid = str(r.get("tid") or "").strip()
        norm_a = normalize_addr_key(primary_a)
        core_a = extract_jibun_core(primary_a)
        land_core = extract_jibun_core(land_a) if land_a else ""

        hit = (
            coord_by_tid_addr.get(f"{tid}|{core_a}")
            or coord_by_exact_addr.get(norm_a)
            or coord_by_jibun_core.get(core_a)
            or (coord_by_jibun_core.get(land_core) if land_core else None)
        )
        if hit and is_coord_valid_for_address(primary_a, hit[1], hit[0]):
            r["x(경도)"] = hit[0]
            r["y(위도)"] = hit[1]
            matched_cache += 1
        else:
            r["x(경도)"] = 0.0
            r["y(위도)"] = 0.0
            gk = core_a or norm_a
            if gk and gk not in to_geocode_map:
                to_geocode_map[gk] = (regn_a, land_a, road_a)

    print(
        f"  -> Matched strictly by verified address/tid: {matched_cache:,} / {len(records):,}. Remaining unique addresses to KakaoGeocode: {len(to_geocode_map):,}",
        flush=True,
    )

    geocoded_results = {}
    if to_geocode_map:
        items = list(to_geocode_map.items())
        done = 0
        with ThreadPoolExecutor(max_workers=12) as ex:
            fut_map = {ex.submit(kakao_geocode_address, addr_tup): gk for gk, addr_tup in items}
            for fut in as_completed(fut_map):
                gk = fut_map[fut]
                done += 1
                try:
                    lng, lat = fut.result()
                    if lng > 120 and lat > 30:
                        geocoded_results[gk] = (lng, lat)
                except Exception:
                    pass
                if done % 250 == 0 or done == len(items):
                    print(
                        f"    [NPL KakaoGeocode] {done:,}/{len(items):,} done (valid geocoded: {len(geocoded_results):,})",
                        flush=True,
                    )

    newly_filled = 0
    unmatched_final = 0
    for r in records:
        if float(r.get("x(경도)") or 0.0) > 120 and float(r.get("y(위도)") or 0.0) > 30:
            continue
        regn_a = str(r.get("regnAdrs") or "").strip()
        land_a = str(r.get("landAdrs") or "").strip()
        road_a = str(r.get("roadAdrs") or "").strip()
        primary_a = regn_a if regn_a != "nan" and regn_a else (land_a if land_a != "nan" and land_a else road_a)
        norm_a = normalize_addr_key(primary_a)
        core_a = extract_jibun_core(primary_a)
        gk = core_a or norm_a
        hit = geocoded_results.get(gk)
        if hit and is_coord_valid_for_address(primary_a, hit[1], hit[0]):
            r["x(경도)"] = hit[0]
            r["y(위도)"] = hit[1]
            newly_filled += 1
        else:
            r["x(경도)"] = ""
            r["y(위도)"] = ""
            unmatched_final += 1

    total_valid = matched_cache + newly_filled
    print(
        f"[4] NPL Coordinate Verification Complete: total_valid={total_valid:,} / {len(records):,} (cache={matched_cache:,}, new_kakao={newly_filled:,}, skipped_no_coord={unmatched_final:,})",
        flush=True,
    )

    import tempfile
    SAFE_E_TMP = r"E:\_agy_tmp"
    use_e = os.path.exists("E:\\")
    if use_e:
        os.makedirs(SAFE_E_TMP, exist_ok=True)
        tempfile.tempdir = SAFE_E_TMP
        os.environ["TMP"] = SAFE_E_TMP
        os.environ["TEMP"] = SAFE_E_TMP
        os.environ["TMPDIR"] = SAFE_E_TMP

    df_out = pd.DataFrame(records)
    tmp_npl = os.path.join(SAFE_E_TMP, os.path.basename(NPL_LATEST) + ".tmp.xlsx") if use_e else (NPL_LATEST + ".tmp.xlsx")
    with pd.ExcelWriter(tmp_npl, engine="xlsxwriter", engine_kwargs={"options": {"tmpdir": SAFE_E_TMP}} if use_e else {}) as writer:
        df_out.to_excel(writer, index=False, sheet_name="NPL_경매예정물건")
    if use_e:
        shutil.copy2(tmp_npl, os.path.join(SAFE_E_TMP, "npl_verified_latest.xlsx"))
    try:
        shutil.copy2(tmp_npl, NPL_LATEST)
        os.remove(tmp_npl)
        print(f"  ✅ Saved verified NPL Excel to: {NPL_LATEST} ({os.path.getsize(NPL_LATEST):,} bytes)", flush=True)
    except Exception as copy_err:
        print(f"  ⚠️ C: copy warning ({copy_err}), verified copy preserved at E:\\_agy_tmp\\npl_verified_latest.xlsx", flush=True)


if __name__ == "__main__":
    main()
