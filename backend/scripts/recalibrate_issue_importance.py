# -*- coding: utf-8 -*-
"""
기존 detected_issues 전수 중요도 점수(0~100) 및 별점(★1~★5) 정밀 재산정 백필 스크립트.

- 국토부 국가상위계획(MASTER_PLAN::*) 18건의 출처/제목도 `국토부 · 국가상위계획(확정·고시)`로 최신화
- 국토부 공식 계획·고시 자료 → ★5 확정
- 보도자료·언론 인용자료(PRESS::* 및 source='보도자료 · ...') → 절대 ★5 금지 (최대 ★4)
- OTHER / 소규모환경영향평가 / 사후환경영향조사 / 부대·유지보수 공사 → 절대 ★5 금지 (최대 ★3)
"""
from __future__ import annotations

import os
import sqlite3
import sys
from collections import Counter

_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from crawler.early_detection_crawler import DB_PATH
from crawler.importance_scorer import (
    CORE_6_DOMAINS,
    compute_calibrated_importance,
    is_press_release_citation,
)


def recalibrate_db(db_path: str = DB_PATH, dry_run: bool = False) -> dict:
    conn = sqlite3.connect(db_path, timeout=60)
    conn.execute("PRAGMA busy_timeout=60000;")
    cur = conn.cursor()

    # 1) MASTER_PLAN::* 18건이 존재하면 최신 국가상위계획 출처·제목 동기화
    if not dry_run:
        try:
            from crawler.national_infra_sync import sync_national_infra_plans_to_issues
            sync_res = sync_national_infra_plans_to_issues(conn)
            print("[NATIONAL_INFRA_SYNC]", sync_res)
        except Exception as e:
            print("[NATIONAL_INFRA_SYNC WARN]", e)

    rows = cur.execute(
        """
        SELECT id, title, category, stage, source, review_date, completion_date, completion_type,
               agency, map_domain, dedup_key, status_label, description, url, process_step,
               importance_score, importance_stars
        FROM detected_issues
        WHERE is_real = 1
        """
    ).fetchall()

    before_all = Counter()
    after_all = Counter()
    after_core = Counter()
    press_after = Counter()
    star5_by_source = Counter()
    updates = []

    for r in rows:
        (
            rid, title, cat, stage, src, rdate, cdate, ctype,
            ag, dom, dk, slabel, desc, url, pstep, old_sc, old_st,
        ) = r
        before_all[int(old_st or 0)] += 1

        new_sc, new_st = compute_calibrated_importance(
            title=title or "",
            category=cat or "",
            stage=stage or "",
            source=src or "",
            review_date=rdate or "",
            completion_date=cdate or "",
            completion_type=ctype or "",
            agency=ag or "",
            map_domain=dom or "",
            dedup_key=dk or "",
            status_label=slabel or "",
            description=desc or "",
            url=url or "",
            process_step=pstep,
        )
        after_all[new_st] += 1
        if str(dom or "").upper() in CORE_6_DOMAINS:
            after_core[new_st] += 1
        if is_press_release_citation(source=src or "", title=title or "", dedup_key=dk or "", status_label=slabel or "", url=url or ""):
            press_after[new_st] += 1
        if new_st == 5:
            star5_by_source[src or ""] += 1

        if int(old_sc or -1) != new_sc or int(old_st or -1) != new_st:
            updates.append((new_sc, new_st, rid))

    if not dry_run and updates:
        cur.executemany(
            "UPDATE detected_issues SET importance_score = ?, importance_stars = ? WHERE id = ?",
            updates,
        )
        conn.commit()

    conn.close()

    total = len(rows)
    print(f"=== RECALIBRATION {'(DRY-RUN)' if dry_run else '(APPLIED)'} | total={total} | updated={len(updates)} ===")
    print("BEFORE ALL:", {k: before_all[k] for k in (5, 4, 3, 2, 1)})
    print("AFTER  ALL:", {k: after_all[k] for k in (5, 4, 3, 2, 1)})
    print("AFTER CORE:", {k: after_core[k] for k in (5, 4, 3, 2, 1)})
    print("PRESS AFTER (★5 must be 0):", dict(sorted(press_after.items(), reverse=True)))
    print("TOP ★5 SOURCES:")
    for s_nm, cnt in star5_by_source.most_common(15):
        print(f"  - {s_nm}: {cnt}")

    return {
        "total": total,
        "updated": len(updates),
        "before_all": dict(before_all),
        "after_all": dict(after_all),
        "after_core": dict(after_core),
        "press_after": dict(press_after),
    }


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    recalibrate_db(dry_run=dry)
