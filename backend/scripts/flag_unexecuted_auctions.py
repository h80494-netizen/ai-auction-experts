import sqlite3
import json
import os
import sys
from collections import Counter
from shapely.geometry import shape, Point
from shapely.strtree import STRtree
from datetime import datetime

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

DB_PATH = os.path.join(os.path.dirname(__file__), '../data/map_data.db')


def flag_auctions():
    print("Connecting to DB...", flush=True)
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.execute("PRAGMA busy_timeout = 30000;")
    cursor = conn.cursor()

    cursor.execute("PRAGMA table_info(auctions)")
    columns = [col[1] for col in cursor.fetchall()]
    if 'is_unexecuted' not in columns:
        print("Adding is_unexecuted column to auctions table...", flush=True)
        cursor.execute("ALTER TABLE auctions ADD COLUMN is_unexecuted BOOLEAN DEFAULT 0")
        conn.commit()
    if 'unexecuted_info' not in columns:
        print("Adding unexecuted_info column to auctions table...", flush=True)
        cursor.execute("ALTER TABLE auctions ADD COLUMN unexecuted_info TEXT DEFAULT ''")
        conn.commit()

    cursor.execute("UPDATE auctions SET is_unexecuted = 0, unexecuted_info = ''")
    conn.commit()

    current_year = datetime.now().year
    target_year = current_year - 10

    print(f"Loading 10yr+ unexecuted polygons (1950 <= gosi_year <= {target_year})...", flush=True)
    cursor.execute('''
        SELECT name, gosi_year, geojson FROM unexecuted_facilities
        WHERE gosi_year BETWEEN 1950 AND ?
    ''', (target_year,))

    unexecuted_rows = cursor.fetchall()

    polygons = []
    meta = []
    for name, gosi_yr, gj in unexecuted_rows:
        try:
            geom = shape(json.loads(gj))
            if not geom.is_valid:
                geom = geom.buffer(0)
            if not geom.is_empty:
                polygons.append(geom)
                elapsed = current_year - int(gosi_yr)
                meta.append(f"{name} ({gosi_yr}년 고시 · {elapsed}년 미집행)")
        except Exception:
            continue

    if not polygons:
        print("No valid 10yr+ unexecuted polygons found. Exiting.", flush=True)
        conn.close()
        return

    print(f"Building STRtree for {len(polygons):,} 10yr+ unexecuted polygons...", flush=True)
    tree = STRtree(polygons)

    print("Checking all auctions against 10yr+ unexecuted facilities...", flush=True)
    cursor.execute("SELECT id, sale_type, property_type, address, lat, lng FROM auctions WHERE lat IS NOT NULL AND lng IS NOT NULL AND lat > 30 AND lng > 120")
    auctions = cursor.fetchall()

    matched_updates = []  # (info, auct_id)
    by_sale = Counter()
    by_prop = Counter()
    by_sido = Counter()

    for auct_id, sale_type, prop_type, addr, lat, lng in auctions:
        pt = Point(lng, lat)
        indices = tree.query(pt)
        hit_info = None
        for idx in indices:
            if polygons[idx].contains(pt):
                hit_info = meta[idx]
                break
        if hit_info:
            matched_updates.append((hit_info, auct_id))
            by_sale[sale_type or "기타"] += 1
            by_prop[prop_type or "기타"] += 1
            sido = str(addr or "").split()[0][:2] if addr else "기타"
            by_sido[sido] += 1

    print(f"Found {len(matched_updates):,} auctions within 10yr+ unexecuted facilities!", flush=True)
    print(f"  - By sale_type: {dict(by_sale)}", flush=True)
    print(f"  - By property_type: {dict(by_prop.most_common(10))}", flush=True)
    print(f"  - By region: {dict(by_sido.most_common(10))}", flush=True)

    if matched_updates:
        chunk_size = 500
        for i in range(0, len(matched_updates), chunk_size):
            chunk = matched_updates[i:i + chunk_size]
            cursor.executemany(
                "UPDATE auctions SET is_unexecuted = 1, unexecuted_info = ? WHERE id = ?",
                chunk,
            )
        conn.commit()

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_auctions_is_unexecuted ON auctions(is_unexecuted)")
    conn.commit()
    print("Update complete.", flush=True)
    conn.close()


if __name__ == '__main__':
    flag_auctions()
