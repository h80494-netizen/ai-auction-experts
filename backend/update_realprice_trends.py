import os
import sys
import io
import glob
import time
import sqlite3
import traceback
import requests
import numpy as np
import pandas as pd
from python_calamine import CalamineWorkbook

if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', write_through=True)
    except Exception:
        pass

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, 'data', '실거래가')
DB_PATH = os.path.join(BASE_DIR, 'backend', 'data', 'map_data.db')
SB_DB_PATH = os.path.join(BASE_DIR, 'backend', 'data', 'small_business.db')
KAKAO_API_KEY = "9e5265220f87e54e4379077cb60071bb"

LAT_STEP = 0.00225
LNG_STEP = 0.0028


def normalize_prop_type(pt: str) -> str:
    p = str(pt or '').strip()
    if '연립다세대' in p or '연립/다세대' in p:
        return '다세대'
    if '단독다가구' in p:
        return '단독'
    return p


def geocode_address(address):
    """카카오 로컬 API를 통해 주소 좌표를 조회합니다."""
    url = "https://dapi.kakao.com/v2/local/search/address.json"
    headers = {"Authorization": f"KakaoAK {KAKAO_API_KEY}"}
    params = {"query": address}
    try:
        res = requests.get(url, headers=headers, params=params, timeout=4)
        if res.status_code == 200:
            docs = res.json().get("documents", [])
            if docs:
                return float(docs[0]["y"]), float(docs[0]["x"])
    except Exception:
        pass
    return None, None


def load_excel_with_mom(filepath, deal_type='매매'):
    """
    실거래가 분석 엑셀 파일을 고속(Calamine) 로드합니다.
    1) 종합 시트(또는 상세 시트 집계)에서 동별/유형별 평균·중앙값·거래건수를 추출하고,
    2) 각 개별 상세 시트의 '계약년월' 컬럼을 활용해 해당 동·유형의
       직전월 대비 최신월 변화율(mom_rate)까지 함께 계산합니다.
    """
    if not os.path.exists(filepath):
        print(f"File not found: {filepath}")
        return pd.DataFrame()

    t0 = time.time()
    print(f"Loading {deal_type} data from {os.path.basename(filepath)}...", flush=True)

    wb = CalamineWorkbook.from_path(filepath)
    summary_rows = []
    detail_chunks = []

    for sname in wb.sheet_names:
        sheet = wb.get_sheet_by_name(sname)
        data = sheet.to_python()
        if not data or len(data) < 2:
            continue
        header = [str(h).strip() if h is not None else '' for h in data[0]]

        if sname in ['종합매매', '종합전월세']:
            for r in data[1:]:
                if len(r) >= 4 and r[1] and r[2] and r[3]:
                    row_dict = {header[i]: r[i] for i in range(min(len(header), len(r)))}
                    row_dict['시트용_유형'] = normalize_prop_type(row_dict.get('시트용_유형', ''))
                    summary_rows.append(row_dict)
            continue

        prop_type = sname
        for suf in ('매매_1', '매매_2', '매매_3', '매매', '전월세_1', '전월세_2', '전월세_3', '전월세'):
            prop_type = prop_type.replace(suf, '')
        prop_type = normalize_prop_type(prop_type)

        col_idx = {h: idx for idx, h in enumerate(header)}
        i_sido = col_idx.get('시도', 0)
        i_sgg = col_idx.get('시군구명', 1)
        i_dong = col_idx.get('읍면동', 2)
        i_pp = col_idx.get('평당가격(만원)', col_idx.get('평당가격', -1))
        i_ym = col_idx.get('계약년월', -1)

        if i_pp < 0:
            continue

        sidos, sggs, dongs, pps, yms = [], [], [], [], []
        for r in data[1:]:
            if len(r) <= max(i_sgg, i_dong, i_pp):
                continue
            sgg_v = r[i_sgg]
            dong_v = r[i_dong]
            pp_v = r[i_pp]
            if not sgg_v or not dong_v or pp_v is None or pp_v == '':
                continue
            try:
                pp_flt = float(pp_v) if isinstance(pp_v, (int, float)) else float(str(pp_v).replace(',', ''))
            except Exception:
                continue
            if pp_flt <= 0 or np.isnan(pp_flt):
                continue
            ym_int = 0
            if i_ym >= 0 and len(r) > i_ym and r[i_ym] is not None:
                try:
                    ym_int = int(float(str(r[i_ym]).strip()))
                except Exception:
                    ym_int = 0
            sidos.append(str(r[i_sido] or '').strip())
            sggs.append(str(sgg_v).strip())
            dongs.append(str(dong_v).strip())
            pps.append(pp_flt)
            yms.append(ym_int)

        if pps:
            detail_chunks.append(pd.DataFrame({
                '시도': sidos,
                '시군구명': sggs,
                '읍면동': dongs,
                '시트용_유형': prop_type,
                'price_numeric': pps,
                'ym': yms,
            }))

    df_det = pd.concat(detail_chunks, ignore_index=True) if detail_chunks else pd.DataFrame()
    agg_col_mean = '환산평당가_평균' if deal_type == '전월세' else '평당가격_평균'
    agg_col_med = '환산평당가_중앙값' if deal_type == '전월세' else '평당가격_중앙값'

    frames = []
    if summary_rows:
        df_sum = pd.DataFrame(summary_rows)
        df_sum.columns = [c.strip() for c in df_sum.columns]
        frames.append(df_sum)

    if not df_det.empty:
        grouped = df_det.groupby(['시도', '시군구명', '읍면동', '시트용_유형'], observed=True)
        agg_df = grouped.agg(
            mean_val=('price_numeric', 'mean'),
            med_val=('price_numeric', 'median'),
            cnt=('price_numeric', 'count')
        ).reset_index()
        agg_df.rename(columns={
            'mean_val': agg_col_mean,
            'med_val': agg_col_med,
            'cnt': '거래건수'
        }, inplace=True)
        frames.append(agg_df)

    if not frames:
        return pd.DataFrame()

    combined = pd.concat(frames, ignore_index=True)
    combined['시도'] = combined['시도'].astype(str).str.strip()
    combined['시군구명'] = combined['시군구명'].astype(str).str.strip()
    combined['읍면동'] = combined['읍면동'].astype(str).str.strip()
    combined['시트용_유형'] = combined['시트용_유형'].apply(normalize_prop_type)
    combined = combined.drop_duplicates(subset=['시도', '시군구명', '읍면동', '시트용_유형'], keep='first')

    # 상세 시트의 계약년월 기반 직전월 대비 변화율(internal_mom_rate) 계산
    if not df_det.empty and (df_det['ym'] > 200000).any():
        ym_grp = df_det[df_det['ym'] > 200000].groupby(
            ['시도', '시군구명', '읍면동', '시트용_유형', 'ym'], observed=True
        )['price_numeric'].median().reset_index()
        ym_grp = ym_grp.sort_values(['시도', '시군구명', '읍면동', '시트용_유형', 'ym'])
        ym_grp['prev_pp'] = ym_grp.groupby(['시도', '시군구명', '읍면동', '시트용_유형'])['price_numeric'].shift(1)
        latest_ym = ym_grp.dropna(subset=['prev_pp']).drop_duplicates(
            subset=['시도', '시군구명', '읍면동', '시트용_유형'], keep='last'
        ).copy()
        latest_ym['internal_mom_rate'] = np.clip(
            ((latest_ym['price_numeric'] - latest_ym['prev_pp']) / latest_ym['prev_pp']) * 100.0,
            -60.0, 120.0
        )
        combined = pd.merge(
            combined,
            latest_ym[['시도', '시군구명', '읍면동', '시트용_유형', 'internal_mom_rate']],
            on=['시도', '시군구명', '읍면동', '시트용_유형'],
            how='left'
        )
    else:
        combined['internal_mom_rate'] = np.nan

    print(f"  -> Loaded {len(combined):,} dong/type records in {time.time()-t0:.1f}s", flush=True)
    return combined


def calculate_change_rate(df_old, df_new):
    """
    이전 분석 엑셀과 최신 분석 엑셀(20261126)을 병합하여
    평당가격 평균(및 중앙값)과 전월대비 변화율(change_rate)을 산출합니다.
    이전 엑셀에 없던 신규 지역(예: 전남광주통합특별시)도 누락 없이 outer/left 병합으로 포함하고,
    엑셀 내 계약년월 기준 전월대비 변화율(internal_mom_rate)을 폴백으로 사용합니다.
    """
    if df_new is None or df_new.empty:
        return pd.DataFrame()

    for df in [df_old, df_new]:
        if df is not None and not df.empty:
            df.columns = df.columns.str.strip()
            df['읍면동'] = df['읍면동'].astype(str).str.strip()
            df['시군구명'] = df['시군구명'].astype(str).str.strip()
            df['시도'] = df['시도'].astype(str).str.strip()
            df['시트용_유형'] = df['시트용_유형'].apply(normalize_prop_type)

    if df_old is None or df_old.empty:
        df_res = df_new.copy()
        df_res['change_rate'] = df_res.get('internal_mom_rate', np.nan)
        return df_res

    merged = pd.merge(
        df_new, df_old,
        on=['시도', '시군구명', '읍면동', '시트용_유형'],
        suffixes=('_new', '_old'),
        how='left'
    )

    col_name = '평당가격_평균'
    med_col_name = '평당가격_중앙값'
    for col in merged.columns:
        if ('환산평당가_평균' in col) and col.endswith('_new'):
            col_name = '환산평당가_평균'
            med_col_name = '환산평당가_중앙값'
            break

    col_new = f'{col_name}_new' if f'{col_name}_new' in merged.columns else col_name
    col_old = f'{col_name}_old'

    p_new = pd.to_numeric(merged.get(col_new), errors='coerce')
    p_old = pd.to_numeric(merged.get(col_old), errors='coerce') if col_old in merged.columns else pd.Series(np.nan, index=merged.index)

    file_diff_rate = ((p_new - p_old) / p_old) * 100.0
    file_diff_rate = file_diff_rate.replace([np.inf, -np.inf], np.nan)

    internal_mom = pd.to_numeric(
        merged.get('internal_mom_rate_new', merged.get('internal_mom_rate')),
        errors='coerce'
    )

    # 파일 간 증감률이 존재하고 0이 아니면 우선 사용, 그렇지 않으면 파일 내 계약년월 기준 전월대비 변화율 사용
    final_rate = np.where(
        file_diff_rate.notna() & (np.abs(file_diff_rate) > 0.001),
        np.clip(file_diff_rate, -60.0, 120.0),
        internal_mom
    )
    merged['change_rate'] = pd.Series(final_rate, index=merged.index).round(2)
    merged['price_mean_new'] = p_new
    med_new_col = f'{med_col_name}_new' if f'{med_col_name}_new' in merged.columns else med_col_name
    merged['price_med_new'] = pd.to_numeric(merged.get(med_new_col), errors='coerce').fillna(p_new)
    cnt_new_col = '거래건수_new' if '거래건수_new' in merged.columns else '거래건수'
    merged['tx_cnt_new'] = pd.to_numeric(merged.get(cnt_new_col), errors='coerce').fillna(1).astype(int)

    return merged


def map_dong_to_grids(conn):
    cursor = conn.cursor()
    dong_map = {}

    def add_entry(key, lat, lng):
        if not key or lat is None or lng is None:
            return
        try:
            lat_f, lng_f = float(lat), float(lng)
        except Exception:
            return
        if lat_f <= 30 or lng_f <= 120:
            return
        key = key.strip()
        if key not in dong_map:
            dong_map[key] = []
        lat_idx = int(lat_f / LAT_STEP)
        lng_idx = int(lng_f / LNG_STEP)
        dong_map[key].append((lat_idx, lng_idx))

    # 1. Load from auctions
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='auctions'")
    if cursor.fetchone():
        cursor.execute("SELECT address, lat, lng FROM auctions WHERE lat IS NOT NULL AND lng IS NOT NULL")
        for addr, lat, lng in cursor.fetchall():
            if not addr:
                continue
            parts = addr.split()
            if len(parts) >= 2:
                sido_raw = parts[0]
                sgg_name = parts[1]
                dong_name = ""
                for p in parts[2:]:
                    if p.endswith(('동', '읍', '면', '리', '가')):
                        dong_name = p.strip('(),')
                        break
                if dong_name:
                    add_entry(f"{sgg_name} {dong_name}", lat, lng)
                    add_entry(dong_name, lat, lng)
                    add_entry(f"{sido_raw} {sgg_name} {dong_name}", lat, lng)
                    if sido_raw in ('전남', '전라남도', '광주', '광주광역시'):
                        add_entry(f"전남광주통합특별시 {sgg_name} {dong_name}", lat, lng)

    # 2. Load from realprice_addr_cache if available
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='realprice_addr_cache'")
    if cursor.fetchone():
        cursor.execute("SELECT address, lat, lng FROM realprice_addr_cache WHERE lat IS NOT NULL AND lng IS NOT NULL")
        for addr, lat, lng in cursor.fetchall():
            if not addr:
                continue
            parts = addr.split()
            if len(parts) >= 2:
                sgg_name = parts[1]
                dong_name = ""
                for p in parts[2:]:
                    if p.endswith(('동', '읍', '면', '리', '가')):
                        dong_name = p.strip('(),')
                        break
                if dong_name:
                    add_entry(f"{sgg_name} {dong_name}", lat, lng)
                    add_entry(dong_name, lat, lng)
                    add_entry(f"{parts[0]} {sgg_name} {dong_name}", lat, lng)

    for k in dong_map:
        dong_map[k] = list(set(dong_map[k]))

    return dong_map


def update_db(conn, df_sales, df_rent, dong_map):
    cursor = conn.cursor()

    sales_updates = 0
    sales_inserts = 0
    if df_sales is not None and not df_sales.empty:
        for idx, row in df_sales.iterrows():
            sido = str(row.get('시도', '')).strip()
            sgg = str(row.get('시군구명', '')).strip()
            dong = str(row.get('읍면동', '')).strip()
            prop_type = normalize_prop_type(row.get('시트용_유형', ''))
            rate = row.get('change_rate')
            rate_val = float(rate) if (rate is not None and pd.notna(rate)) else None
            price_med = row.get('price_med_new')
            avg_p = float(price_med) if (price_med is not None and pd.notna(price_med) and price_med > 0) else 0.0
            tx_cnt = int(row.get('tx_cnt_new') or 1)

            keys = [f"{sido} {sgg} {dong}", f"{sgg} {dong}", dong]
            matched_grids = []
            for k in keys:
                if k in dong_map and dong_map[k]:
                    matched_grids = dong_map[k]
                    break

            if not matched_grids:
                q_sido = "" if sido == "전남광주통합특별시" else sido
                query_addr = f"{q_sido} {sgg} {dong}".strip()
                lat, lng = geocode_address(query_addr)
                if lat and lng:
                    lat_idx = int(lat / LAT_STEP)
                    lng_idx = int(lng / LNG_STEP)
                    matched_grids = [(lat_idx, lng_idx)]
                    dong_map[f"{sgg} {dong}"] = matched_grids

            if matched_grids:
                for (lat_idx, lng_idx) in matched_grids:
                    if rate_val is not None:
                        cursor.execute('''
                            UPDATE realprice_grids
                            SET sale_price_change_rate = ?,
                                avg_price_per_pyeong = CASE WHEN avg_price_per_pyeong <= 0 AND ? > 0 THEN ? ELSE avg_price_per_pyeong END
                            WHERE lat_idx = ? AND lng_idx = ? AND property_type = ?
                        ''', (rate_val, avg_p, avg_p, lat_idx, lng_idx, prop_type))
                    else:
                        cursor.execute('''
                            UPDATE realprice_grids
                            SET avg_price_per_pyeong = CASE WHEN avg_price_per_pyeong <= 0 AND ? > 0 THEN ? ELSE avg_price_per_pyeong END
                            WHERE lat_idx = ? AND lng_idx = ? AND property_type = ?
                        ''', (avg_p, avg_p, lat_idx, lng_idx, prop_type))

                    if cursor.rowcount > 0:
                        sales_updates += cursor.rowcount
                    elif avg_p > 0:
                        lat = (lat_idx + 0.5) * LAT_STEP
                        lng = (lng_idx + 0.5) * LNG_STEP
                        cursor.execute('''
                            INSERT OR IGNORE INTO realprice_grids (
                                lat_idx, lng_idx, property_type, lat, lng,
                                avg_price_per_pyeong, avg_deposit_per_pyeong, avg_rent,
                                jeonse_ratio, transaction_count, sale_count, rent_count,
                                age_premium_ratio, floor_sensitivity,
                                sales_count_under_10, sales_count_10_to_20, sales_count_20_to_30, sales_count_over_30,
                                sale_price_change_rate, rent_price_change_rate
                            ) VALUES (?, ?, ?, ?, ?, ?, 0, 0, 0, ?, ?, 0, 0, 0, 0, 0, 0, 0, ?, NULL)
                        ''', (lat_idx, lng_idx, prop_type, lat, lng, avg_p, tx_cnt, tx_cnt, rate_val))
                        sales_inserts += cursor.rowcount

    rent_updates = 0
    rent_inserts = 0
    if df_rent is not None and not df_rent.empty:
        for idx, row in df_rent.iterrows():
            sido = str(row.get('시도', '')).strip()
            sgg = str(row.get('시군구명', '')).strip()
            dong = str(row.get('읍면동', '')).strip()
            prop_type = normalize_prop_type(row.get('시트용_유형', ''))
            rate = row.get('change_rate')
            rate_val = float(rate) if (rate is not None and pd.notna(rate)) else None
            dep_med = row.get('price_med_new')
            avg_dep = float(dep_med) if (dep_med is not None and pd.notna(dep_med) and dep_med > 0) else 0.0
            tx_cnt = int(row.get('tx_cnt_new') or 1)

            keys = [f"{sido} {sgg} {dong}", f"{sgg} {dong}", dong]
            matched_grids = []
            for k in keys:
                if k in dong_map and dong_map[k]:
                    matched_grids = dong_map[k]
                    break

            if not matched_grids:
                q_sido = "" if sido == "전남광주통합특별시" else sido
                query_addr = f"{q_sido} {sgg} {dong}".strip()
                lat, lng = geocode_address(query_addr)
                if lat and lng:
                    lat_idx = int(lat / LAT_STEP)
                    lng_idx = int(lng / LNG_STEP)
                    matched_grids = [(lat_idx, lng_idx)]
                    dong_map[f"{sgg} {dong}"] = matched_grids

            if matched_grids:
                for (lat_idx, lng_idx) in matched_grids:
                    if rate_val is not None:
                        cursor.execute('''
                            UPDATE realprice_grids
                            SET rent_price_change_rate = ?,
                                avg_deposit_per_pyeong = CASE WHEN avg_deposit_per_pyeong <= 0 AND ? > 0 THEN ? ELSE avg_deposit_per_pyeong END
                            WHERE lat_idx = ? AND lng_idx = ? AND property_type = ?
                        ''', (rate_val, avg_dep, avg_dep, lat_idx, lng_idx, prop_type))
                    else:
                        cursor.execute('''
                            UPDATE realprice_grids
                            SET avg_deposit_per_pyeong = CASE WHEN avg_deposit_per_pyeong <= 0 AND ? > 0 THEN ? ELSE avg_deposit_per_pyeong END
                            WHERE lat_idx = ? AND lng_idx = ? AND property_type = ?
                        ''', (avg_dep, avg_dep, lat_idx, lng_idx, prop_type))

                    if cursor.rowcount > 0:
                        rent_updates += cursor.rowcount
                    elif avg_dep > 0:
                        lat = (lat_idx + 0.5) * LAT_STEP
                        lng = (lng_idx + 0.5) * LNG_STEP
                        cursor.execute('''
                            INSERT OR IGNORE INTO realprice_grids (
                                lat_idx, lng_idx, property_type, lat, lng,
                                avg_price_per_pyeong, avg_deposit_per_pyeong, avg_rent,
                                jeonse_ratio, transaction_count, sale_count, rent_count,
                                age_premium_ratio, floor_sensitivity,
                                sales_count_under_10, sales_count_10_to_20, sales_count_20_to_30, sales_count_over_30,
                                sale_price_change_rate, rent_price_change_rate
                            ) VALUES (?, ?, ?, ?, ?, 0, ?, 0, 0, ?, 0, ?, 0, 0, 0, 0, 0, 0, NULL, ?)
                        ''', (lat_idx, lng_idx, prop_type, lat, lng, avg_dep, tx_cnt, tx_cnt, rate_val))
                        rent_inserts += cursor.rowcount

    # 전세가율 재계산 보정
    cursor.execute('''
        UPDATE realprice_grids
        SET jeonse_ratio = MIN((avg_deposit_per_pyeong / avg_price_per_pyeong) * 100.0, 200.0)
        WHERE avg_price_per_pyeong > 0 AND avg_deposit_per_pyeong > 0 AND (jeonse_ratio IS NULL OR jeonse_ratio <= 0)
    ''')

    conn.commit()
    print(f"매매 격자 업데이트: {sales_updates:,}건 (신규 격자 추가: {sales_inserts:,}건)", flush=True)
    print(f"전월세 격자 업데이트: {rent_updates:,}건 (신규 격자 추가: {rent_inserts:,}건)", flush=True)


def get_target_files(prefix):
    """
    ~$ 임시 파일을 제외하고, 직전 유효 기준 파일과 가장 최신 파일을 반환합니다.
    """
    files = glob.glob(os.path.join(DATA_DIR, f'{prefix}*.xlsx'))
    files = [f for f in files if not os.path.basename(f).startswith('~$')]
    files.sort(reverse=True)

    if len(files) == 0:
        return None, None
    if len(files) == 1:
        return None, files[0]

    new_file = files[0]
    # 직전 유효 파일 선택 (004446 또는 new_file 바로 이전 파일 중 용량이 큰 유효 파일)
    old_file = None
    for f in files[1:]:
        if '20260903' in f or '004446' in f:
            old_file = f
            break
    if not old_file:
        old_file = files[1]

    return old_file, new_file


def main():
    print("=== 실거래가 격자 오버레이 최신 매매·전월세 분석 엑셀 반영 시작 ===", flush=True)

    file_sales_old, file_sales_new = get_target_files('부동산_실거래가_매매_분석_')
    file_rent_old, file_rent_new = get_target_files('부동산_실거래가_전월세_분석_')

    if file_sales_new:
        print(f"\n[매매] 비교 기준 파일: {os.path.basename(file_sales_old) if file_sales_old else 'None'}", flush=True)
        print(f"[매매] 최신 분석 파일: {os.path.basename(file_sales_new)}", flush=True)
        df_sales_old = load_excel_with_mom(file_sales_old, '매매') if file_sales_old else pd.DataFrame()
        df_sales_new = load_excel_with_mom(file_sales_new, '매매')
        df_sales_rate = calculate_change_rate(df_sales_old, df_sales_new)
    else:
        df_sales_rate = pd.DataFrame()

    if file_rent_new:
        print(f"\n[전월세] 비교 기준 파일: {os.path.basename(file_rent_old) if file_rent_old else 'None'}", flush=True)
        print(f"[전월세] 최신 분석 파일: {os.path.basename(file_rent_new)}", flush=True)
        df_rent_old = load_excel_with_mom(file_rent_old, '전월세') if file_rent_old else pd.DataFrame()
        df_rent_new = load_excel_with_mom(file_rent_new, '전월세')
        df_rent_rate = calculate_change_rate(df_rent_old, df_rent_new)
    else:
        df_rent_rate = pd.DataFrame()

    print(f"\n집계된 최신 매매 동·유형 건수: {len(df_sales_rate):,} (변화율 유효: {df_sales_rate['change_rate'].notna().sum() if not df_sales_rate.empty else 0:,}건)", flush=True)
    print(f"집계된 최신 전월세 동·유형 건수: {len(df_rent_rate):,} (변화율 유효: {df_rent_rate['change_rate'].notna().sum() if not df_rent_rate.empty else 0:,}건)", flush=True)

    conn = sqlite3.connect(DB_PATH, timeout=60.0)
    dong_map = map_dong_to_grids(conn)
    print(f"\n동 -> 그리드 매핑 완료 (총 {len(dong_map):,}개 동 매핑 사전)", flush=True)

    update_db(conn, df_sales_rate, df_rent_rate, dong_map)
    conn.close()

    print("\n✅ 최신 실거래가 매매·전월세 분석 엑셀 반영 및 전월대비 변화율 업데이트가 완료되었습니다.", flush=True)


if __name__ == '__main__':
    main()
