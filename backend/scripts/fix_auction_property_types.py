import argparse
import os
import re
import sqlite3
from collections import Counter

DEFAULT_DB_PATH = os.path.join(os.path.dirname(__file__), '..', 'data', 'map_data.db')
MULTI_UNIT_ADDR_RE = re.compile(r'(제?\s*[A-Za-z가-힣]?\d+(?:-\d+)?호|다세대|연립|빌라|도시형생활주택)')
TARGET_RESIDENTIAL_TYPES = ('기타주거용건물', '다중주택', '이동식주택')
LODGING_KEYWORDS = ('숙박', '모텔', '호텔', '펜션', '여관', '콘도', '리조트')


def classify_property_type(raw_type: str, address: str) -> str:
    t = str(raw_type or '').strip()
    addr = str(address or '').strip()
    if t in TARGET_RESIDENTIAL_TYPES:
        return '다세대' if MULTI_UNIT_ADDR_RE.search(addr) else '단독'
    if t != '숙박' and any(w in t for w in LODGING_KEYWORDS):
        return '숙박'
    return t


def fix_db(db_path: str, dry_run: bool = False) -> dict:
    db_path = os.path.abspath(db_path)
    if not os.path.exists(db_path):
        print(f"[SKIP] DB not found: {db_path}")
        return {"skipped": True}

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if 'auctions' not in tables:
        conn.close()
        print(f"[SKIP] No auctions table in: {db_path}")
        return {"skipped": True}

    rows = cur.execute(
        "SELECT id, sale_type, property_type, address FROM auctions"
    ).fetchall()

    updates = []
    transition_counts = Counter()
    for row_id, sale_type, prop_type, address in rows:
        new_type = classify_property_type(prop_type, address)
        if new_type != prop_type:
            updates.append((new_type, row_id))
            transition_counts[(sale_type, prop_type, new_type)] += 1

    print(f"=== DB: {db_path} (dry_run={dry_run}) ===")
    print(f"Total rows scanned: {len(rows)} | Rows to update: {len(updates)}")
    for (st, old_t, new_t), cnt in sorted(transition_counts.items()):
        print(f"  - [{st}] {old_t} -> {new_t}: {cnt}건")

    if not dry_run and updates:
        cur.executemany("UPDATE auctions SET property_type = ? WHERE id = ?", updates)
        conn.commit()

    # Post-check counts
    remaining_target = cur.execute(
        "SELECT COUNT(*) FROM auctions WHERE property_type IN ('기타주거용건물', '다중주택', '이동식주택')"
    ).fetchone()[0]
    lodging_cnt = cur.execute(
        "SELECT COUNT(*) FROM auctions WHERE property_type = '숙박'"
    ).fetchone()[0]
    etc_cnt = cur.execute(
        "SELECT COUNT(*) FROM auctions WHERE property_type NOT IN "
        "('아파트', '다세대', '오피스텔', '단독', '지산', '집합', '일반', '토지', '공장', '숙박')"
    ).fetchone()[0]
    dasedae_cnt = cur.execute("SELECT COUNT(*) FROM auctions WHERE property_type = '다세대'").fetchone()[0]
    dandok_cnt = cur.execute("SELECT COUNT(*) FROM auctions WHERE property_type = '단독'").fetchone()[0]
    conn.close()

    print(f"Post-check -> 잔여 기타주거용/다중/이동식: {remaining_target}건 | 다세대: {dasedae_cnt}건 | 단독: {dandok_cnt}건 | 숙박: {lodging_cnt}건 | 기타(숙박제외): {etc_cnt}건")
    return {
        "updated": len(updates),
        "remaining_target": remaining_target,
        "dasedae": dasedae_cnt,
        "dandok": dandok_cnt,
        "lodging": lodging_cnt,
        "etc": etc_cnt,
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Reclassify 기타주거용건물/다중주택/이동식주택 into 다세대/단독 in auctions DB')
    parser.add_argument('--db', action='append', help='Path(s) to SQLite DB file(s)')
    parser.add_argument('--dry-run', action='store_true', help='Preview changes without committing')
    args = parser.parse_args()

    db_paths = args.db if args.db else [DEFAULT_DB_PATH]
    for p in db_paths:
        fix_db(p, dry_run=args.dry_run)
