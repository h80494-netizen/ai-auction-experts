# -*- coding: utf-8 -*-
"""
지하철 노선 토폴로지 재구축 스크립트:
1. 동일 노선의 기존 운영 상태('정상 운영 중', '★이미 완공됨 ...')를 하나로 통합하여 노선 중복 쪼개짐 방지
2. 통합 최소 신장 트리(MST) 기반으로 분기점(차수 >= 3)을 자동 검출하고 다중 가지(MultiLineString) 생성
3. ITX, SRT, KTX를 제외한 모든 노선에서 역간 거리 50km 이상 간선 연결 절대 차단
4. 사용자가 직접 입력한 '송파하남선'은 입력 순서 그대로 유지
5. 분기점(branches_json)을 subway_lines 테이블에 함께 저장
"""
import os
import sys
import json
import math
import sqlite3

EXPRESS_LINES = {"ITX", "SRT", "KTX"}
MAX_NON_EXPRESS_GAP_KM = 50.0
# 입력 순서(선형) 그대로 연결해야 하는 단일 직선·연장·복복선·순환 노선
SEQUENTIAL_LINES = {
    "송파하남선",
    "위례신사선(하남연장)",
    "수서~평택 복복선",
    "의왕~천안 3복선",
    "삼동~부발 복복선",
}
CIRCULAR_SEQUENTIAL_LINES = {
    "GTX-F",
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(dlon / 2) ** 2
    )
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def build_paths_and_branches(nodes, edges):
    """간선 목록을 분기점(deg>=3)과 끝점(deg==1) 기준의 연속 경로 배열(MultiLineString)과 분기점 목록으로 분해."""
    if not edges:
        return [], []
    adj = {}
    for u, v in edges:
        adj.setdefault(u, []).append(v)
        adj.setdefault(v, []).append(u)

    visited_edges = set()
    paths = []

    def ekey(a, b):
        return (a, b) if a < b else (b, a)

    key_nodes = [u for u, nbrs in adj.items() if len(nbrs) != 2]
    for start in key_nodes:
        for nxt in adj[start]:
            ek = ekey(start, nxt)
            if ek in visited_edges:
                continue
            path = [start, nxt]
            visited_edges.add(ek)
            curr = nxt
            prev = start
            while len(adj[curr]) == 2:
                n1, n2 = adj[curr]
                cand = n2 if n1 == prev else n1
                ek2 = ekey(curr, cand)
                if ek2 in visited_edges:
                    break
                visited_edges.add(ek2)
                path.append(cand)
                prev, curr = curr, cand
            paths.append([[nodes[i]["lat"], nodes[i]["lng"]] for i in path])

    # 순환 고리 처리
    for u, nbrs in adj.items():
        for nxt in nbrs:
            ek = ekey(u, nxt)
            if ek in visited_edges:
                continue
            path = [u, nxt]
            visited_edges.add(ek)
            curr = nxt
            prev = u
            while True:
                nexts = [x for x in adj[curr] if x != prev]
                if not nexts:
                    break
                cand = nexts[0]
                ek2 = ekey(curr, cand)
                if ek2 in visited_edges:
                    break
                visited_edges.add(ek2)
                path.append(cand)
                prev, curr = curr, cand
                if curr == u:
                    break
            paths.append([[nodes[i]["lat"], nodes[i]["lng"]] for i in path])

    branches = [
        {"name": nodes[u]["name"], "lat": nodes[u]["lat"], "lng": nodes[u]["lng"]}
        for u, nbrs in adj.items()
        if len(nbrs) >= 3
    ]
    return paths, branches


def rebuild_db(db_path: str):
    if not os.path.exists(db_path):
        print(f"[SKIP] DB not found: {db_path}")
        return

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    # branches_json 컬럼 보장
    cols = [r[1] for r in cur.execute("PRAGMA table_info(subway_lines)").fetchall()]
    if "branches_json" not in cols:
        cur.execute("ALTER TABLE subway_lines ADD COLUMN branches_json TEXT")

    rows = cur.execute(
        "SELECT id, line, name, lat, lng, status FROM subways WHERE lat IS NOT NULL AND lng IS NOT NULL ORDER BY id"
    ).fetchall()

    by_line = {}
    for r in rows:
        ln = str(r[1] or "").strip()
        if not ln:
            continue
        lat, lng = float(r[3]), float(r[4])
        if lat == 0.0 or lng == 0.0:
            continue
        by_line.setdefault(ln, []).append(
            {
                "id": r[0],
                "line": ln,
                "name": str(r[2] or "").strip(),
                "lat": lat,
                "lng": lng,
                "status": str(r[5] or "").strip(),
                "is_planned": "예정" in str(r[5] or ""),
            }
        )

    cur.execute("DELETE FROM subway_lines")

    inserted = 0
    max_non_express_seen = 0.0
    total_branches = 0

    for ln, stations in sorted(by_line.items()):
        if len(stations) < 2:
            continue
        is_express = ln.upper() in EXPRESS_LINES

        if ln in SEQUENTIAL_LINES or ln in CIRCULAR_SEQUENTIAL_LINES:
            edges = []
            for i in range(len(stations) - 1):
                d = haversine_km(
                    stations[i]["lat"], stations[i]["lng"],
                    stations[i + 1]["lat"], stations[i + 1]["lng"],
                )
                if d < MAX_NON_EXPRESS_GAP_KM:
                    edges.append((i, i + 1))
            if ln in CIRCULAR_SEQUENTIAL_LINES and len(stations) >= 3:
                d_loop = haversine_km(
                    stations[-1]["lat"], stations[-1]["lng"],
                    stations[0]["lat"], stations[0]["lng"],
                )
                if d_loop < MAX_NON_EXPRESS_GAP_KM:
                    edges.append((len(stations) - 1, 0))
        else:
            n = len(stations)
            all_edges = []
            for i in range(n):
                for j in range(i + 1, n):
                    d = haversine_km(
                        stations[i]["lat"], stations[i]["lng"],
                        stations[j]["lat"], stations[j]["lng"],
                    )
                    all_edges.append((d, i, j))
            all_edges.sort()
            parent = list(range(n))

            def find(x):
                while parent[x] != x:
                    parent[x] = parent[parent[x]]
                    x = parent[x]
                return x

            edges = []
            for d, i, j in all_edges:
                if (not is_express) and d >= MAX_NON_EXPRESS_GAP_KM:
                    continue
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj
                    edges.append((i, j))

        reg_edges = [
            (u, v) for u, v in edges
            if (not stations[u]["is_planned"] and not stations[v]["is_planned"])
        ]
        pln_edges = [
            (u, v) for u, v in edges
            if (stations[u]["is_planned"] or stations[v]["is_planned"])
        ]

        # 통합 그래프 기준 분기점도 추출하여 각 상태 구간에 반영
        full_adj = {}
        for u, v in edges:
            full_adj.setdefault(u, []).append(v)
            full_adj.setdefault(v, []).append(u)

        for status_label, e_list in [("정상 운영 중", reg_edges), ("개발 예정 (예정)", pln_edges)]:
            if not e_list:
                continue
            paths, seg_branches = build_paths_and_branches(stations, e_list)
            if not paths:
                continue
            # 해당 세그먼트 노드 중 전체 그래프에서 차수 >= 3인 분기점 포함
            e_nodes = set()
            for u, v in e_list:
                e_nodes.add(u)
                e_nodes.add(v)
                d = haversine_km(
                    stations[u]["lat"], stations[u]["lng"],
                    stations[v]["lat"], stations[v]["lng"],
                )
                if not is_express and d > max_non_express_seen:
                    max_non_express_seen = d

            branch_map = {b["name"]: b for b in seg_branches}
            for u in e_nodes:
                if len(full_adj.get(u, [])) >= 3:
                    nm = stations[u]["name"]
                    if nm not in branch_map:
                        branch_map[nm] = {
                            "name": nm,
                            "lat": stations[u]["lat"],
                            "lng": stations[u]["lng"],
                        }
            branches = list(branch_map.values())
            total_branches += len(branches)

            # 단일 가지면 2D 호환 또는 통일된 3D MultiLineString 저장 (프론트/백엔드 모두 2D/3D 지원)
            coords_payload = paths if len(paths) > 1 else paths[0]
            cur.execute(
                "INSERT INTO subway_lines (line, status, coordinates_json, branches_json) VALUES (?, ?, ?, ?)",
                (ln, status_label, json.dumps(coords_payload), json.dumps(branches, ensure_ascii=False)),
            )
            inserted += 1

    conn.commit()
    conn.close()
    print(
        f"[REBUILT] {db_path}: inserted={inserted} line groups, "
        f"branches={total_branches}, max_non_express_gap={max_non_express_seen:.2f}km (<50km guaranteed)"
    )


if __name__ == "__main__":
    targets = sys.argv[1:] if len(sys.argv) > 1 else [
        r"c:\Users\llll\Documents\두인경매\바이브코딩\backend\data\map_data.db",
        r"c:\Users\llll\Documents\두인경매\바이브코딩\data\map_data.db",
    ]
    for p in targets:
        rebuild_db(p)
