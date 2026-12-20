# -*- coding: utf-8 -*-
"""
인수조건변경부경매목록(HUG 대항력포기 확약서 제출 목록)을
경공매데이터_업데이트_대항력추가.xlsx 의 [HUG포기] 컬럼에 안전하게 업데이트합니다.
- 원본 자동 백업 (backups/ 폴더)
- 사건번호 + 시·군·구 / 지번 교차 검증으로 타 법원 동명 사건 오매칭 차단
- 임시 파일 저장 후 원자적 교체(os.replace)로 파일 손상 방지
"""
import os
import re
import sys
import glob
import shutil
from datetime import datetime
import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

UPDATE_DIR = r"c:\Users\llll\Documents\두인경매\바이브코딩\data\경공매업데이트"
MAIN_EXCEL = os.path.join(UPDATE_DIR, "경공매데이터_업데이트_대항력추가.xlsx")


def detect_latest_hug_excel() -> str:
    cands = []
    for p in glob.glob(os.path.join(UPDATE_DIR, "*.xlsx")):
        bn = os.path.basename(p)
        if bn.startswith("~$") or bn.endswith(".tmp.xlsx"):
            continue
        if "인수조건변경" in bn or "대항력포기" in bn:
            cands.append((os.path.getmtime(p), p))
    if not cands:
        raise FileNotFoundError("인수조건변경부경매목록 엑셀 파일을 찾을 수 없습니다.")
    cands.sort(reverse=True)
    return cands[0][1]


def norm_case_full(s: str) -> str:
    t = str(s or "").strip()
    t = re.sub(r"^\[[^\]]+\]\s*", "", t)
    t = re.sub(r"\s+", "", t)
    m = re.match(r"^(\d{4}타경\d+)-(\d+)$", t)
    if m:
        t = f"{m.group(1)}({m.group(2)})"
    return t


def norm_case_base(s: str) -> str:
    f = norm_case_full(s)
    m = re.match(r"^(\d{4}타경\d+)", f)
    return m.group(1) if m else f


def extract_sigungu_token(addr: str) -> str:
    s = str(addr or "").strip()
    tokens = re.findall(r"([가-힣]{1,6}(?:시|군|구))", s)
    if not tokens:
        return ""
    filtered = [tk for tk in tokens if not tk.endswith(("특별시", "광역시", "특별자치시"))]
    return filtered[0] if filtered else tokens[0]


def extract_jibun_num(addr: str) -> str:
    s = str(addr or "").strip()
    m = re.search(r"([가-힣0-9]+(?:동|읍|면|가|리))\s+(?:산\s*)?(\d+(?:-\d+)?)", s)
    if m:
        return f"{m.group(1)} {m.group(2)}"
    return ""


def main():
    hug_path = sys.argv[1] if len(sys.argv) > 1 else detect_latest_hug_excel()
    print(f"[1/4] Main Excel : {MAIN_EXCEL}", flush=True)
    print(f"[1/4] HUG Excel  : {hug_path}", flush=True)

    # 1. 원본 백업 확인 (이미 오늘 백업이 있으면 덮지 않고 유지, 없으면 생성)
    backup_dir = os.path.join(UPDATE_DIR, "backups")
    os.makedirs(backup_dir, exist_ok=True)
    today_prefix = f"경공매데이터_업데이트_대항력추가_{datetime.now().strftime('%Y%m%d')}_"
    existing_today = [f for f in os.listdir(backup_dir) if f.startswith(today_prefix)]
    if not existing_today:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = os.path.join(backup_dir, f"경공매데이터_업데이트_대항력추가_{ts}.xlsx")
        shutil.copy2(MAIN_EXCEL, backup_path)
        print(f"[1/4] Backup saved: {backup_path}", flush=True)
    else:
        print(f"[1/4] Today's backup already exists: {existing_today[-1]}", flush=True)

    # 2. HUG 목록 파싱 (calamine Rust 초고속 읽기)
    df_raw = pd.read_excel(hug_path, header=None, engine="calamine")
    hdr_idx = 0
    for i in range(min(15, len(df_raw))):
        row_txt = " ".join(str(x) for x in df_raw.iloc[i].tolist())
        if "경매사건번호" in row_txt or "사건번호" in row_txt:
            hdr_idx = i
            break
    df_hug = pd.read_excel(hug_path, header=hdr_idx, engine="calamine")
    case_col = next((c for c in df_hug.columns if "사건번호" in str(c)), df_hug.columns[2])
    reg_col = next((c for c in df_hug.columns if "지역" in str(c)), df_hug.columns[3])
    addr_col = next((c for c in df_hug.columns if "주소" in str(c)), df_hug.columns[4])

    hug_by_full = {}
    hug_by_base = {}
    valid_hug_rows = 0
    for row in df_hug.to_dict("records"):
        c_raw = str(row.get(case_col) or "").strip()
        if "타경" not in c_raw:
            continue
        valid_hug_rows += 1
        cf = norm_case_full(c_raw)
        cb = norm_case_base(c_raw)
        reg_s = str(row.get(reg_col) or "").strip()
        addr_s = str(row.get(addr_col) or "").strip()
        sgg = extract_sigungu_token(addr_s) or extract_sigungu_token(reg_s)
        jib = extract_jibun_num(addr_s)
        hug_by_full.setdefault(cf, set()).add((sgg, jib))
        hug_by_base.setdefault(cb, set()).add((sgg, jib))
    print(f"[2/4] HUG list parsed: {valid_hug_rows:,} rows | full={len(hug_by_full):,} | base={len(hug_by_base):,}", flush=True)

    # 3. 메인 엑셀 초고속 로드(calamine) + 매칭 업데이트
    df_main = pd.read_excel(MAIN_EXCEL, header=0, engine="calamine")
    if "HUG포기" not in df_main.columns:
        df_main["HUG포기"] = "미해당"

    before_hug = int((df_main["HUG포기"].astype(str).str.strip() == "HUG").sum())
    new_hug_col = df_main["HUG포기"].astype(str).tolist()
    case_col_alt = "사건번호.1" if "사건번호.1" in df_main.columns else None

    matched_total = 0
    newly_added = 0
    for idx, row in enumerate(df_main.to_dict("records")):
        c1 = str(row.get("사건번호") or "").strip()
        c2 = str(row.get(case_col_alt) or "").strip() if case_col_alt else ""
        addr_m = str(row.get("주소") or "").strip()
        sgg_m = extract_sigungu_token(addr_m)
        jib_m = extract_jibun_num(addr_m)

        is_hit = False
        for c_cand in (c1, c2):
            if "타경" not in c_cand:
                continue
            cf = norm_case_full(c_cand)
            cb = norm_case_base(c_cand)
            if cf in hug_by_full:
                geo_set = hug_by_full[cf]
                if (not sgg_m) or any((not g[0]) or (g[0] == sgg_m) for g in geo_set):
                    is_hit = True
                    break
            if cb in hug_by_base:
                geo_set = hug_by_base[cb]
                if jib_m and any(g[1] and g[1] == jib_m for g in geo_set):
                    is_hit = True
                    break
                if sgg_m and any(g[0] and g[0] == sgg_m for g in geo_set):
                    is_hit = True
                    break

        if is_hit:
            matched_total += 1
            if str(new_hug_col[idx]).strip() != "HUG":
                newly_added += 1
            new_hug_col[idx] = "HUG"

    df_main["HUG포기"] = new_hug_col
    after_hug = int((df_main["HUG포기"].astype(str).str.strip() == "HUG").sum())
    print(f"[3/4] Matched {matched_total:,} / {len(df_main):,} rows | HUG: {before_hug:,} -> {after_hug:,} (+{newly_added:,})", flush=True)

    # 4. xlsxwriter 초고속 저장 (lxml 미사용, 15초 내 완료!)
    tmp_path = MAIN_EXCEL + ".tmp.xlsx"
    print(f"[4/4] Writing updated Excel via xlsxwriter...", flush=True)
    with pd.ExcelWriter(tmp_path, engine="xlsxwriter") as writer:
        df_main.to_excel(writer, index=False, sheet_name="Sheet1")
    os.replace(tmp_path, MAIN_EXCEL)
    shutil.rmtree(os.path.join(UPDATE_DIR, "_tmp_work"), ignore_errors=True)
    print(f"[4/4] DONE! Saved {MAIN_EXCEL} ({os.path.getsize(MAIN_EXCEL):,} bytes)", flush=True)


if __name__ == "__main__":
    main()
