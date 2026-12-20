# -*- coding: utf-8 -*-
"""
재개발·재건축, 예정산업단지, 공공/일반 택지지구 SHP(.zip) 양방향 변환 · 좌표계 자동보정 · 폴리곤 면적/버퍼 산출 엔진
- QGIS / 토지이음 / V-World / 국토정보플랫폼 ESRI Shapefile(.zip: .shp/.shx/.dbf/.prj/.cpg), GeoJSON, GPKG 입·출력
- 한국 표준 좌표계(EPSG:5186 / EPSG:5179 / EPSG:5174 / EPSG:5181 / EPSG:3857) <-> EPSG:4326(WGS84) 자동 재투영
"""

import io
import os
import re
import json
import uuid
import shutil
import zipfile
import tempfile
import logging
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

import geopandas as gpd
from pyproj import Transformer
from shapely.geometry import shape, mapping
from shapely.ops import transform as shp_transform, unary_union

logger = logging.getLogger(__name__)

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CUSTOM_SHP_DIR = os.path.join(BACKEND_DIR, "data", "gis_layers", "custom_shp")
os.makedirs(CUSTOM_SHP_DIR, exist_ok=True)

_TO_5186 = Transformer.from_crs("EPSG:4326", "EPSG:5186", always_xy=True).transform
_FROM_5186 = Transformer.from_crs("EPSG:5186", "EPSG:4326", always_xy=True).transform

NAME_CANDIDATE_COLS = [
    "NAME", "name", "NM", "nm", "ZONE_NM", "ZONENAME", "zoneName", "DANJI_NM", "DAN_NAME",
    "BIZ_NM", "PRJ_NM", "DIST_NM", "AREA_NM", "TITLE", "title", "구역명", "지구명", "단지명",
    "사업명", "명칭", "A1", "A2", "A3", "DGM_NM", "UNAME", "LABEL",
]


def _format_area_text(area_sqm: float) -> str:
    if area_sqm <= 0:
        return "면적 미상"
    py = area_sqm / 3.305785
    if area_sqm >= 10_000:
        return f"약 {area_sqm / 10_000:.1f}만㎡ (약 {py / 10_000:.1f}만 평)"
    return f"약 {area_sqm:,.0f}㎡ (약 {py:,.0f}평)"


def _guess_korean_crs(gdf: gpd.GeoDataFrame) -> str:
    """PRJ가 누락된 SHP 파일의 좌표 범위를 보고 한국 표준 좌표계를 자동 추정합니다."""
    try:
        minx, miny, maxx, maxy = gdf.total_bounds
        if 123.0 <= minx <= 133.0 and 32.0 <= miny <= 40.0 and 123.0 <= maxx <= 133.0 and 32.0 <= maxy <= 40.0:
            return "EPSG:4326"
        if minx > 700_000 and miny > 1_300_000:
            return "EPSG:5179"  # UTM-K
        if abs(minx) > 1_000_000 and abs(miny) > 1_000_000:
            return "EPSG:3857"  # Web Mercator
        if 0 <= minx <= 650_000 and 0 <= miny <= 900_000:
            return "EPSG:5186"  # Korea 2000 Central Belt 2010
    except Exception:
        pass
    return "EPSG:5186"


def compute_polygon_metrics_and_buffer(geom_dict: Dict[str, Any], buffer_m: int = 500) -> Dict[str, Any]:
    """WGS84 GeoJSON Geometry의 정확한 면적(㎡/평), BBOX, 중심좌표, 그리고 buffer_m(m) 버퍼 폴리곤을 산출합니다."""
    geom = shape(geom_dict)
    if not geom.is_valid:
        geom = geom.buffer(0)
    minx, miny, maxx, maxy = geom.bounds
    rep_pt = geom.representative_point()
    geom_5186 = shp_transform(_TO_5186, geom)
    area_sqm = float(getattr(geom_5186, "area", 0.0) or 0.0)
    buf_5186 = geom_5186.buffer(max(50, int(buffer_m or 500)))
    buf_4326 = shp_transform(_FROM_5186, buf_5186)

    return {
        "geometry": mapping(geom),
        "buffer_geometry": mapping(buf_4326),
        "area_sqm": round(area_sqm, 1),
        "area_pyeong": round(area_sqm / 3.305785, 1),
        "area_text": _format_area_text(area_sqm),
        "min_lat": round(float(miny), 6),
        "max_lat": round(float(maxy), 6),
        "min_lng": round(float(minx), 6),
        "max_lng": round(float(maxx), 6),
        "center_lat": round(float(rep_pt.y), 6),
        "center_lng": round(float(rep_pt.x), 6),
    }


def _read_gdf_with_korean_encoding(path: str) -> gpd.GeoDataFrame:
    """UTF-8 → CP949(EUC-KR) 순으로 한글 속성 깨짐 없이 SHP/GeoJSON/GPKG를 읽습니다."""
    last_err = None
    for enc in ("utf-8", "cp949", "euc-kr", None):
        try:
            if enc:
                return gpd.read_file(path, encoding=enc)
            return gpd.read_file(path)
        except Exception as e:
            last_err = e
    raise RuntimeError(f"GIS 파일 읽기 실패: {last_err}")


def parse_shp_or_gis_upload(file_bytes: bytes, filename: str, default_name: str = "") -> Dict[str, Any]:
    """
    업로드된 SHP(.zip 묶음) / GeoJSON / GPKG 파일을 파싱하여
    EPSG:4326(WGS84) 정규화 피처 목록, 면적, 중심좌표, Leaflet 미리보기용 GeoJSON을 반환합니다.
    """
    ext = Path(filename or "layer.zip").suffix.lower()
    tmp_dir = tempfile.mkdtemp(prefix="agy_shp_in_")
    try:
        target_path = ""
        if ext == ".zip":
            zpath = os.path.join(tmp_dir, "upload.zip")
            with open(zpath, "wb") as f:
                f.write(file_bytes)
            with zipfile.ZipFile(zpath, "r") as zf:
                zf.extractall(tmp_dir)
            # .shp 우선, 없으면 .gpkg / .geojson 탐색
            found_shp = []
            found_alt = []
            for root, _, files in os.walk(tmp_dir):
                for fn in files:
                    low = fn.lower()
                    if low.endswith(".shp"):
                        found_shp.append(os.path.join(root, fn))
                    elif low.endswith((".gpkg", ".geojson", ".json")):
                        found_alt.append(os.path.join(root, fn))
            if found_shp:
                target_path = found_shp[0]
            elif found_alt:
                target_path = found_alt[0]
            else:
                raise ValueError("ZIP 파일 내부에 .shp (또는 .geojson / .gpkg) 파일이 없습니다.")
        elif ext in (".geojson", ".json", ".gpkg", ".shp"):
            target_path = os.path.join(tmp_dir, f"upload{ext}")
            with open(target_path, "wb") as f:
                f.write(file_bytes)
        else:
            raise ValueError(f"지원하지 않는 GIS 형식입니다: {ext} (.zip(SHP), .geojson, .gpkg 지원)")

        gdf = _read_gdf_with_korean_encoding(target_path)
        if gdf is None or len(gdf) == 0:
            raise ValueError("GIS 파일에 유효한 도형(피처)이 없습니다.")

        source_crs = str(gdf.crs) if gdf.crs else ""
        if not gdf.crs:
            guessed = _guess_korean_crs(gdf)
            source_crs = f"{guessed} (자동 추정)"
            gdf = gdf.set_crs(guessed, allow_override=True)

        if str(gdf.crs).upper() != "EPSG:4326":
            gdf = gdf.to_crs("EPSG:4326")

        features: List[Dict[str, Any]] = []
        valid_geoms = []
        total_area = 0.0

        for idx, row in gdf.iterrows():
            geom = row.geometry
            if geom is None or geom.is_empty:
                continue
            if not geom.is_valid:
                geom = geom.buffer(0)
            if geom.is_empty:
                continue

            # 속성 딕셔너리 추출
            props = {}
            feat_name = ""
            for col in gdf.columns:
                if col == gdf.geometry.name:
                    continue
                val = row[col]
                if val is not None and str(val).strip() not in ("", "None", "nan"):
                    props[str(col)] = str(val).strip()
            for cand in NAME_CANDIDATE_COLS:
                if cand in props and props[cand]:
                    feat_name = props[cand]
                    break
            if not feat_name:
                feat_name = default_name or f"{Path(filename).stem}_{idx + 1}"

            geom_dict = mapping(geom)
            # 포인트가 들어온 경우 300m 원형 폴리곤으로 보강하지 않고 그대로 두되 면적만 0 처리
            metrics = compute_polygon_metrics_and_buffer(geom_dict, buffer_m=500)
            total_area += metrics["area_sqm"]
            valid_geoms.append(geom)

            features.append({
                "index": len(features),
                "name": feat_name,
                "geometry": metrics["geometry"],
                "area_sqm": metrics["area_sqm"],
                "area_pyeong": metrics["area_pyeong"],
                "area_text": metrics["area_text"],
                "min_lat": metrics["min_lat"],
                "max_lat": metrics["max_lat"],
                "min_lng": metrics["min_lng"],
                "max_lng": metrics["max_lng"],
                "center_lat": metrics["center_lat"],
                "center_lng": metrics["center_lng"],
                "props": props,
            })
            if len(features) >= 300:
                break

        if not features:
            raise ValueError("유효한 지오메트리를 추출하지 못했습니다.")

        # 대표 중심점 및 전체 통합 BBOX
        merged = unary_union(valid_geoms)
        rep = merged.representative_point()
        fc = {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "properties": {"name": f["name"], "area_text": f["area_text"]}, "geometry": f["geometry"]}
                for f in features
            ],
        }
        return {
            "status": "success",
            "source_filename": filename,
            "source_crs": source_crs,
            "feature_count": len(features),
            "primary_name": features[0]["name"],
            "primary_geometry": features[0]["geometry"],
            "merged_geometry": mapping(merged),
            "feature_collection": fc,
            "total_area_sqm": round(total_area, 1),
            "total_area_text": _format_area_text(total_area),
            "center_lat": round(float(rep.y), 6),
            "center_lng": round(float(rep.x), 6),
            "features": features,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def export_features_to_shp_zip(
    features: List[Dict[str, Any]],
    layer_name: str = "custom_zone",
    crs_epsg: int = 5186,
    archive_save: bool = False,
) -> Tuple[bytes, str, Optional[str]]:
    """
    GeoJSON Geometry 리스트를 QGIS 호환 ESRI Shapefile(.shp/.shx/.dbf/.prj/.cpg) ZIP으로 생성합니다.
    - crs_epsg=5186 (한국 중부원점, 연속지적도 중첩 표준) 또는 4326 (WGS84)
    - archive_save=True 시 backend/data/gis_layers/custom_shp/에 영구 보관하고 다운로드 URL 반환
    """
    if not features:
        raise ValueError("SHP로 내보낼 도형 데이터가 없습니다.")

    epsg = 4326 if int(crs_epsg or 5186) == 4326 else 5186
    safe_stem = re.sub(r"[^가-힣A-Za-z0-9_\-]", "_", (layer_name or "zone"))[:36] or "zone"
    now_tag = datetime.now(timezone(timedelta(hours=9))).strftime("%Y%m%d_%H%M%S")
    zip_filename = f"{safe_stem}_EPSG{epsg}_{now_tag}_shp.zip"

    records = []
    geoms = []
    for f in features:
        g_dict = f.get("geometry")
        if not g_dict:
            continue
        geom = shape(g_dict)
        if not geom.is_valid:
            geom = geom.buffer(0)
        geoms.append(geom)
        geom_5186 = shp_transform(_TO_5186, geom)
        area_val = round(float(getattr(geom_5186, "area", 0.0) or 0.0), 1)
        # DBF 필드명 10자 이내 규격 준수
        records.append({
            "NAME": str(f.get("name") or layer_name)[:80],
            "LAYER": str(f.get("layer") or "")[:30],
            "STAGE": str(f.get("stage") or "")[:40],
            "ADDR": str(f.get("address") or "")[:80],
            "AREA_SQM": area_val,
            "TARGET_YR": str(f.get("target_year") or "")[:16],
            "RIGHTS_DT": str(f.get("rights_base_date") or "")[:16],
            "NOTES": str(f.get("notes") or "")[:120],
        })

    if not geoms:
        raise ValueError("유효한 폴리곤 도형이 없습니다.")

    gdf = gpd.GeoDataFrame(records, geometry=geoms, crs="EPSG:4326")
    if epsg != 4326:
        gdf = gdf.to_crs(f"EPSG:{epsg}")

    tmp_dir = tempfile.mkdtemp(prefix="agy_shp_out_")
    try:
        # Shapefile 내부 파일명은 ASCII 안전명으로 생성해 QGIS/Windows 한글 경로 호환성 극대화
        ascii_stem = f"layer_{epsg}_{uuid.uuid4().hex[:6]}"
        shp_path = os.path.join(tmp_dir, f"{ascii_stem}.shp")
        gdf.to_file(shp_path, driver="ESRI Shapefile", encoding="utf-8")
        # .cpg 파일 명시 생성 (QGIS UTF-8 한글 자동 인식 보장)
        cpg_path = os.path.join(tmp_dir, f"{ascii_stem}.cpg")
        with open(cpg_path, "w", encoding="ascii") as cf:
            cf.write("UTF-8")

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for ext_s in (".shp", ".shx", ".dbf", ".prj", ".cpg"):
                fp = os.path.join(tmp_dir, f"{ascii_stem}{ext_s}")
                if os.path.exists(fp):
                    zf.write(fp, arcname=f"{safe_stem}_EPSG{epsg}{ext_s}")
        zip_bytes = buf.getvalue()

        saved_url = None
        if archive_save:
            save_path = os.path.join(CUSTOM_SHP_DIR, zip_filename)
            with open(save_path, "wb") as sf:
                sf.write(zip_bytes)
            import urllib.parse
            saved_url = f"/api/map/layers/custom_shp/{urllib.parse.quote(zip_filename)}"

        return zip_bytes, zip_filename, saved_url
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
