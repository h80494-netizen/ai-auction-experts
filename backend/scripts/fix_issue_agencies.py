# -*- coding: utf-8 -*-
import os
import sys
import sqlite3

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from crawler.redevelopment_pipeline import resolve_local_gov_info, sanitize_agency_and_text

DB_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data", "map_data.db"))


def clean_detected_issues_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("SELECT id, title, source, description, url, region, keywords FROM detected_issues")
    rows = cur.fetchall()
    updated_count = 0
    for r in rows:
        rid = r["id"]
        region_raw = r["region"] or ""
        title_raw = r["title"] or ""
        source_raw = r["source"] or ""
        desc_raw = r["description"] or ""
        url_raw = r["url"]

        gov_info = resolve_local_gov_info(region_raw, title_raw, r["keywords"] or "")
        new_title = sanitize_agency_and_text(title_raw, region_raw)
        new_source = sanitize_agency_and_text(source_raw, region_raw)
        # 예: '동작구청 공식 홈페이지' -> '서울특별시 동작구청 공식 홈페이지'로 더 명확화
        if new_source == f"{gov_info['office_name']} 공식 홈페이지":
            new_source = f"{gov_info['full_office_name']} 공식 홈페이지"
        new_desc = sanitize_agency_and_text(desc_raw, region_raw)
        new_url = url_raw if (url_raw and str(url_raw).strip() not in ("", "None", "null")) else gov_info.get("portal_url", "https://www.eum.go.kr")

        new_region = region_raw
        # '공시 (양평고속도로)', '복합개발지구 (양평고속도로)', '서울특별시 용산구 (광주공항)', '서울특별시 용산구 (양촌읍)' 등 오매핑된 지역명 교정
        m_paren = __import__("re").search(r"\(([^)]+)\)", region_raw)
        inner_kw = m_paren.group(1).strip() if m_paren else region_raw.strip()
        kw_gov = resolve_local_gov_info(inner_kw, title_raw)
        if kw_gov.get("full_region"):
            full_reg = kw_gov["full_region"]
            if inner_kw and inner_kw not in full_reg:
                new_region = f"{full_reg} ({inner_kw})"
            else:
                new_region = full_reg
        elif region_raw and not any(x in region_raw for x in ("구", "시", "군", "전국")) and gov_info.get("full_region"):
            new_region = f"{gov_info['full_region']} ({region_raw})"

        if (
            new_title != title_raw
            or new_source != source_raw
            or new_desc != desc_raw
            or new_url != url_raw
            or new_region != region_raw
        ):
            cur.execute(
                """
                UPDATE detected_issues
                SET title = ?, source = ?, description = ?, url = ?, region = ?
                WHERE id = ?
                """,
                (new_title, new_source, new_desc, new_url, new_region, rid),
            )
            updated_count += 1

    conn.commit()
    conn.close()
    print(f"[clean_detected_issues_db] Updated {updated_count} / {len(rows)} rows in {DB_PATH}")


if __name__ == "__main__":
    clean_detected_issues_db()
