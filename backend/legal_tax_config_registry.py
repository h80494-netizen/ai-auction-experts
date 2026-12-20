# -*- coding: utf-8 -*-
"""
법규·세무·대출·명도·소액임차인 동적 설정 레지스트리 (Dynamic Legal & Tax Config Registry)
- 하드코딩된 세율/대출한도/수리비/소액임차인 최우선변제 파라미터 사용을 금지하고,
  모든 권리·수익성·세무 산출 및 AI 모델 라우팅이 본 동적 레지스트리(JSON/환경변수 오버라이드 지원)를 참조합니다.
"""

import os
import json
import sqlite3
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Tuple, Optional


DEFAULT_LEGAL_TAX_REGISTRY: Dict[str, Any] = {
    "version": "2026.12.2",
    "ai_models": {
        "default_member_mode": "flash",
        "default_admin_mode": "flash",
        "allowed_member_modes": ["flash", "flash_search"],
        "allowed_admin_modes": ["flash", "flash_search", "pro", "deep_research"],
        "deep_research_agents": [
            "deep-research-max-preview-04-2026",
            "deep-research-pro-preview-12-2025",
        ],
        "flash_priority": [
            "gemini-3-flash-preview",
            "gemini-3.1-flash-lite",
            "gemini-flash-lite-latest",
            "gemini-3.8-flash",
            "gemini-flash-latest",
        ],
        "pro_priority": [
            "gemini-3.1-pro-preview",
            "gemini-pro-latest",
            "gemini-3-flash-preview",
            "gemini-3.1-flash-lite",
        ],
        "health_check_flash_models": [
            "gemini-3-flash-preview",
            "gemini-3.1-flash-lite",
            "gemini-flash-lite-latest",
        ],
        "health_check_pro_models": [
            "gemini-3.1-pro-preview",
        ],
        "gemini_priority": [
            "gemini-3-flash-preview",
            "gemini-3.1-flash-lite",
            "gemini-flash-lite-latest",
            "gemini-3.1-pro-preview",
            "gemini-pro-latest",
            "gemini-3.8-flash",
        ],
        "enable_google_search_grounding": False,
        "max_output_tokens": 16384,
        "temperature": 0.25,
        "api_base_url": "https://generativelanguage.googleapis.com/v1beta/models",
        "interactions_url": "https://generativelanguage.googleapis.com/v1beta/interactions",
        "timeout_seconds": 150,
        "deep_research_max_wait_seconds": 240,
    },
    "regulated_areas": {
        "effective_date": "2026년 7월",
        "seoul_all": True,
        "seoul_keywords": [
            "강남구", "강동구", "강북구", "강서구", "관악구",
            "광진구", "구로구", "금천구", "노원구", "도봉구",
            "동대문구", "동작구", "마포구", "서대문구", "서초구",
            "성동구", "성북구", "송파구", "양천구", "영등포구",
            "용산구", "은평구", "종로구", "중구", "중랑구",
        ],
        "gyeonggi_keywords": [
            "과천시",
            "광명시",
            "구리시",
            "성남시 분당구",
            "성남시 수정구",
            "성남시 중원구",
            "수원시 영통구",
            "수원시 장안구",
            "수원시 팔달구",
            "안양시 동안구",
            "용인시 기흥구",
            "용인시 수지구",
            "의왕시",
            "하남시",
            "화성시 동탄구",
        ],
        "dongtan_aliases": [
            "동탄구", "동탄", "반송동", "석우동", "능동", "청계동", "영천동",
            "오산동", "목동", "산척동", "신동", "송동", "장지동", "방교동",
            "금곡동", "여울동", "중동",
        ],
        "notes": "2026년 7월 현재 서울특별시 전 지역(25개 자치구) 및 경기도 15개 지역 조정대상지역(및 투기과열지구) 지정 기준",
        "overcrowding_control_keywords": [
            "서울", "과천", "성남", "분당", "수정구", "중원구", "수원", "고양",
            "안양", "부천", "의정부", "광명", "군포", "의왕", "하남", "구리",
        ],
    },
    "small_tenant_priority": {
        "residential": [
            {
                "effective_from": "2023-02-14",
                "seoul": {"deposit_max": 165000000, "priority_max": 55000000},
                "overcrowded": {"deposit_max": 145000000, "priority_max": 48000000},
                "metro": {"deposit_max": 85000000, "priority_max": 28000000},
                "other": {"deposit_max": 75000000, "priority_max": 25000000},
            },
            {
                "effective_from": "2021-05-11",
                "seoul": {"deposit_max": 150000000, "priority_max": 50000000},
                "overcrowded": {"deposit_max": 130000000, "priority_max": 43000000},
                "metro": {"deposit_max": 70000000, "priority_max": 23000000},
                "other": {"deposit_max": 60000000, "priority_max": 20000000},
            },
            {
                "effective_from": "2018-09-18",
                "seoul": {"deposit_max": 110000000, "priority_max": 37000000},
                "overcrowded": {"deposit_max": 100000000, "priority_max": 34000000},
                "metro": {"deposit_max": 60000000, "priority_max": 20000000},
                "other": {"deposit_max": 50000000, "priority_max": 17000000},
            },
        ],
        "commercial": [
            {
                "effective_from": "2019-04-02",
                "seoul": {"converted_limit": 900000000, "deposit_max": 65000000, "priority_max": 22000000},
                "overcrowded": {"converted_limit": 690000000, "deposit_max": 55000000, "priority_max": 19000000},
                "metro": {"converted_limit": 540000000, "deposit_max": 38000000, "priority_max": 13000000},
                "other": {"converted_limit": 370000000, "deposit_max": 30000000, "priority_max": 10000000},
            }
        ],
    },
    "acquisition_tax": {
        "non_residential_rate": 0.046,
        "officetel_rate": 0.046,
        "corporate_overcrowded_young_surtax_rate": 0.096,
        "corporate_residential_rate": 0.124,
        "residential_individual": {
            "non_regulated": {
                "0": {"under_600m": 0.011, "600m_to_900m": 0.022, "over_900m": 0.033},
                "1": {"under_600m": 0.011, "600m_to_900m": 0.022, "over_900m": 0.033},
                "2": {"flat": 0.011, "note": "비조정 2주택 기본세율(1~3%) 적용"},
                "3": {"flat": 0.084, "note": "비조정 3주택 이상 중과세율(8.4%) 적용"},
            },
            "regulated": {
                "0": {"under_600m": 0.011, "600m_to_900m": 0.022, "over_900m": 0.033},
                "1": {"flat": 0.011, "note": "일시적 2주택 요건 충족 시 기본세율(1~3%), 미충족 시 8.4%"},
                "2": {"flat": 0.084, "note": "조정대상지역 2주택 중과(8.4%)"},
                "3": {"flat": 0.124, "note": "조정대상지역 3주택 이상 중과(12.4%)"},
            },
        },
        "legal_and_registration_fee_rate": 0.008,
        "low_price_house_exemption": {
            "capital_area_max_krw": 100000000,
            "non_capital_area_max_krw": 200000000,
            "regulated_max_krw": 100000000,
            "non_regulated_max_krw": 200000000,
            "exempt_rate": 0.011,
            "exclude_redevelopment_zone": True,
            "effective_from": "2025-01-02",
            "capital_area_keywords": ["서울특별시", "서울시", "서울 ", "경기도", "경기 ", "인천광역시", "인천시", "인천 "],
            "legal_basis": "지방세법 시행령 제28조의2·제28조의4 (수도권 1억 이하·비수도권 2억 이하 저가주택 취득세 중과 제외, 2025.01.02 시행)",
        },
    },
    "exit_tax": {
        "individual_residential_short_under_1yr": 0.77,
        "individual_residential_1_to_2yr": 0.66,
        "individual_non_residential_short_under_1yr": 0.55,
        "individual_non_residential_1_to_2yr": 0.44,
        "individual_general_effective_rate": 0.24,
        "business_dealer_effective_rate": 0.264,
        "corporate_effective_rate": 0.209,
        "corporate_residential_surtax_rate": 0.20,
        "basic_deduction_krw": 2500000,
        "multi_home_cgt_surtax_2house_add": 0.20,
        "multi_home_cgt_surtax_3house_add": 0.30,
        "surtax_suspension_ended_date": "2026-05-09",
        "low_price_house_cgt_exemption": {
            "two_house_regulated_max_krw": 100000000,
            "three_house_1eok_exempt": False,
            "provincial_exclude_max_krw": 300000000,
            "exclude_redevelopment_zone": True,
            "long_term_deduction_eligible": True,
            "short_term_surtax_still_applies_under_2yr": True,
            "metro_city_keywords": [
                "부산광역시", "부산시", "부산 ",
                "대구광역시", "대구시", "대구 ",
                "대전광역시", "대전시", "대전 ",
                "광주광역시", "광주시", "광주 ",
                "울산광역시", "울산시", "울산 ",
                "세종특별자치시", "세종시", "세종 ",
            ],
            "metro_gun_exceptions": ["기장군", "달성군", "군위군", "울주군"],
            "legal_basis": "소득세법 제104조 제7항 · 시행령 제167조의3(3주택 이상, 지방 3억 이하)·제167조의10①9호(2주택, 기준시가 1억 이하) — 2026.05.09 중과 유예 종료 반영",
        },
    },
    "loan_policy": {
        "residential": {
            "non_regulated_ltv": 0.70,
            "regulated_ltv": 0.40,
            "multi_home_regulated_ltv": 0.30,
            "annual_interest_rate": 0.048,
            "dsr_limit": 0.40,
            "tier_caps_krw": {
                "under_15b": 600000000,
                "15b_to_25b": 400000000,
                "over_25b": 200000000,
            },
        },
        "non_residential": {
            "standard_ltv": 0.70,
            "corporate_ltv": 0.75,
            "annual_interest_rate": 0.052,
            "rti_commercial_min": 1.25,
            "rti_residential_rental_min": 1.50,
        },
    },
    "eviction_and_capex": {
        "eviction_per_pyeong_krw": 120000,
        "eviction_min_krw": 2500000,
        "eviction_special_risk_surcharge_krw": 5000000,
        "prompt_formula_base_repair_per_pyeong_krw": 1500000,
        "prompt_formula_age_ratios": {
            "under_10yr": 0.20,
            "under_25yr": 0.50,
            "under_35yr": 0.75,
            "over_35yr": 1.00,
        },
        "holding_months_short": 6,
        "holding_months_long": 36,
        "brokerage_fee_rate": 0.005,
    },
}


def get_legal_tax_config() -> Dict[str, Any]:
    """동적 설정 레지스트리 반환 (외부 JSON, DB system_settings, 환경변수 오버라이드 자동 병합)."""
    cfg = json.loads(json.dumps(DEFAULT_LEGAL_TAX_REGISTRY))
    base_dir = os.path.dirname(os.path.abspath(__file__))
    override_path = os.path.join(base_dir, "data", "legal_tax_config.json")
    if os.path.exists(override_path):
        try:
            with open(override_path, "r", encoding="utf-8") as f:
                custom = json.load(f)
            if isinstance(custom, dict):
                for k, v in custom.items():
                    if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                        cfg[k].update(v)
                    else:
                        cfg[k] = v
        except Exception as e:
            print(f"[ConfigRegistry] 설정 오버라이드 로드 경고: {e}")

    # DB system_settings의 조정대상지역 동적 오버라이드 반영 (해제/지정 시 재시작 없이 즉시 반영)
    db_path = os.path.join(base_dir, "data", "map_data.db")
    if os.path.exists(db_path):
        try:
            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            cur.execute("SELECT setting_value, updated_at FROM system_settings WHERE setting_key = 'regulated_areas_config'")
            row = cur.fetchone()
            conn.close()
            if row and row[0]:
                reg_override = json.loads(row[0])
                if isinstance(reg_override, dict):
                    cfg["regulated_areas"].update(reg_override)
                    if row[1]:
                        cfg["regulated_areas"]["updated_at"] = row[1]
        except Exception:
            pass

    env_models = os.getenv("GEMINI_MODEL_PRIORITY", "").strip()
    if env_models:
        cfg["ai_models"]["gemini_priority"] = [m.strip() for m in env_models.split(",") if m.strip()]

    return cfg


def save_regulated_areas_config(
    effective_date: str,
    seoul_all: bool,
    seoul_keywords: List[str],
    gyeonggi_keywords: List[str],
    notes: str = "",
) -> Dict[str, Any]:
    """관리자 센터 또는 API에서 조정대상지역 지정/해제 변경을 DB 동적 레지스트리에 저장합니다."""
    clean_seoul = [str(x).strip() for x in (seoul_keywords or []) if str(x).strip()]
    clean_gg = [str(x).strip() for x in (gyeonggi_keywords or []) if str(x).strip()]
    eff_dt = str(effective_date or "").strip() or "2026년 7월"
    payload = {
        "effective_date": eff_dt,
        "seoul_all": bool(seoul_all),
        "seoul_keywords": clean_seoul,
        "gyeonggi_keywords": clean_gg,
        "notes": str(notes or "").strip()
        or f"{eff_dt} 현재 서울({('전 지역 25개구' if seoul_all else str(len(clean_seoul)) + '개구')}) 및 경기 {len(clean_gg)}개 지역 조정대상지역(및 투기과열지구) 기준",
    }

    kst = timezone(timedelta(hours=9))
    now_str = datetime.now(kst).strftime("%Y-%m-%d %H:%M:%S")
    db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "map_data.db")
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS system_settings (
            setting_key TEXT PRIMARY KEY,
            setting_value TEXT NOT NULL,
            updated_at TEXT
        )
    """)
    cur.execute(
        "INSERT OR REPLACE INTO system_settings (setting_key, setting_value, updated_at) VALUES (?, ?, ?)",
        ("regulated_areas_config", json.dumps(payload, ensure_ascii=False), now_str),
    )
    conn.commit()
    conn.close()
    return get_legal_tax_config()["regulated_areas"]


def evaluate_regulated_area(address: str, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    동적 설정 레지스트리(regulated_areas)를 단일 진실 공급원(SSOT)으로 사용하여
    주어진 주소의 조정대상지역(및 투기과열지구) 해당 여부를 정확히 판정합니다.
    """
    cfg = cfg or get_legal_tax_config()
    reg = cfg.get("regulated_areas", {})
    addr = str(address or "").strip()
    eff_dt = str(reg.get("effective_date") or "2026년 7월")
    seoul_all = bool(reg.get("seoul_all", False))
    seoul_kws = [str(x).strip() for x in (reg.get("seoul_keywords") or []) if str(x).strip()]
    gg_kws = [str(x).strip() for x in (reg.get("gyeonggi_keywords") or []) if str(x).strip()]
    dongtan_aliases = [str(x).strip() for x in (reg.get("dongtan_aliases") or []) if str(x).strip()]

    is_regulated = False
    matched_region = ""

    if addr:
        # 1) 서울특별시 판정
        if any(s in addr for s in ("서울특별시", "서울시", "서울 ")):
            if seoul_all:
                matched_gu = next((gu for gu in seoul_kws if gu in addr), "")
                is_regulated = True
                matched_region = f"서울특별시 {matched_gu}".strip() if matched_gu else "서울특별시 전 지역"
            else:
                for gu in seoul_kws:
                    if gu in addr:
                        is_regulated = True
                        matched_region = f"서울특별시 {gu}"
                        break
        # 2) 경기도 판정 (시+구 단위 정밀 매칭으로 비규제 인접구 오매칭 방지)
        elif any(g in addr for g in ("경기도", "경기 ")):
            for rule in gg_kws:
                parts = rule.split()
                if len(parts) >= 2:
                    city_tok, gu_tok = parts[0], parts[1]
                    city_stem = city_tok[:-1] if city_tok.endswith("시") else city_tok
                    if (city_tok in addr or city_stem in addr) and gu_tok in addr:
                        is_regulated = True
                        matched_region = f"경기도 {rule}"
                        break
                    # 화성시 동탄구: 기존 지번/도로명(화성시 동탄.../청계동/영천동 등) 호환 매칭
                    if city_stem == "화성" and "동탄" in gu_tok and ("화성시" in addr or "화성 " in addr):
                        if any(alias in addr for alias in dongtan_aliases):
                            is_regulated = True
                            matched_region = f"경기도 {rule}"
                            break
                else:
                    city_tok = parts[0]
                    city_stem = city_tok[:-1] if city_tok.endswith("시") else city_tok
                    if city_tok in addr or f"경기 {city_stem}" in addr or f"경기도 {city_stem}" in addr:
                        is_regulated = True
                        matched_region = f"경기도 {rule}"
                        break

    label = "조정대상지역 (및 투기과열지구)" if is_regulated else "비조정대상지역"
    return {
        "is_regulated": is_regulated,
        "label": label,
        "short_label": "조정대상지역" if is_regulated else "비조정대상지역",
        "matched_region": matched_region,
        "effective_date": eff_dt,
    }


def format_regulated_areas_prompt_block(address: str = "", cfg: Optional[Dict[str, Any]] = None) -> str:
    """권리분석 프롬프트 주입용 최신 조정대상지역(및 투기과열지구) 공식 기준 안내 블록을 생성합니다."""
    cfg = cfg or get_legal_tax_config()
    reg = cfg.get("regulated_areas", {})
    eff_dt = str(reg.get("effective_date") or "2026년 7월")
    seoul_all = bool(reg.get("seoul_all", False))
    seoul_kws = [str(x).strip() for x in (reg.get("seoul_keywords") or []) if str(x).strip()]
    gg_kws = [str(x).strip() for x in (reg.get("gyeonggi_keywords") or []) if str(x).strip()]

    seoul_desc = (
        f"서울특별시 전 지역 ({len(seoul_kws)}개 자치구 전체 — 마포구 등 서울 전 자치구 포함)"
        if seoul_all
        else (f"서울특별시 {len(seoul_kws)}개 자치구 ({', '.join(seoul_kws)})" if seoul_kws else "서울특별시 지정 지역 없음(전면 해제)")
    )
    gg_desc = (
        f"경기도 {len(gg_kws)}개 지역 ({', '.join(gg_kws)})"
        if gg_kws
        else "경기도 지정 지역 없음(전면 해제)"
    )

    verdict_line = ""
    if address:
        ev = evaluate_regulated_area(address, cfg=cfg)
        if ev["is_regulated"]:
            verdict_line = f"\n- **본 대상 물건 판정**: `{ev['matched_region']}` ➔ **조정대상지역 및 투기과열지구 해당** (과거 기준인 '강남 3구·용산구만 규제지역' 등 구버전 서술 절대 금지!)"
        else:
            verdict_line = "\n- **본 대상 물건 판정**: **비조정대상지역 (비규제지역)** 해당"

    return (
        f"### 📌 [최신 조정대상지역 및 투기과열지구 지정 현황 ({eff_dt} 현재 — 동적 설정 레지스트리 기준, 필수 준수)]\n"
        f"- **서울특별시**: {seoul_desc}\n"
        f"- **경기도**: {gg_desc}\n"
        f"- **작성 원칙**: AI 사전 학습 시점의 과거 규제지역 기준(예: '서울 강남·서초·송파·용산 4구만 조정대상지역' 등)을 절대 사용하지 말고, 반드시 위 `{eff_dt}` 현재 동적 설정 레지스트리 기준에 맞추어 취득세 중과·양도세 2년 거주요건·LTV 40%·조합원 지위양도 제한 여부를 정확히 서술하십시오."
        f"{verdict_line}"
    )


def _format_krw_short_korean(amount_krw: float) -> str:
    """금액(원)을 한국어 요약 표기(예: 1억 원, 1억 3,500만 원, 8,500만 원)로 포맷합니다."""
    try:
        val = int(round(float(amount_krw or 0)))
    except Exception:
        return "정보없음"
    if val <= 0:
        return "정보없음"
    eok = val // 100_000_000
    man = (val % 100_000_000) // 10_000
    if eok > 0 and man > 0:
        return f"{eok:,}억 {man:,}만 원"
    if eok > 0:
        return f"{eok:,}억 원"
    if man > 0:
        return f"{man:,}만 원"
    return f"{val:,}원"


def _is_residential_house_for_tax(property_type: str) -> Tuple[bool, bool]:
    """물건종류가 취득세·양도세 저가주택 중과 면제 대상 '주택'인지와 오피스텔 여부를 반환합니다."""
    pt = str(property_type or "").strip()
    if "오피스텔" in pt:
        return False, True
    non_house_kws = [
        "상가", "근린", "토지", "임야", "전", "답", "대지", "잡종지", "구거", "도로", "하천",
        "공장", "창고", "지식산업", "아파트형공장", "숙박", "모텔", "호텔", "업무", "사무실", "종교", "차량", "선박",
    ]
    if any(k in pt for k in non_house_kws) and not any(h in pt for h in ["주택", "아파트", "다세대", "연립", "빌라", "단독", "다가구", "도시형생활"]):
        return False, False
    house_kws = ["아파트", "다세대", "연립", "빌라", "단독", "다가구", "주택", "주상복합", "도시형생활", "주거"]
    if any(k in pt for k in house_kws):
        return True, False
    return False, False


def classify_tax_region(address: str, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    주소의 세법상 권역을 동적 레지스트리 기준으로 분류합니다.
    - is_regulated: 조정대상지역 여부 (서울 25구 + 경기 15개 지역)
    - is_capital_area: 수도권(서울·경기·인천) 여부 (지방세법 시행령 제28조의2 취득세 1억 vs 비수도권 2억 구분)
    - is_cgt_provincial_3eok_area: 소득세법 시행령 제167조의3①1호·제167조의10①1호 지방 저가주택(3억 이하) 적용 권역
      (수도권 및 광역시·세종시 제외, 단 광역시 소속 군 지역 기장군·달성군·군위군·울주군 포함)
    """
    cfg = cfg or get_legal_tax_config()
    addr = str(address or "").strip()
    reg_eval = evaluate_regulated_area(addr, cfg=cfg)
    acq_ex_cfg = (cfg.get("acquisition_tax") or {}).get("low_price_house_exemption") or {}
    cgt_ex_cfg = (cfg.get("exit_tax") or {}).get("low_price_house_cgt_exemption") or {}

    cap_kws = acq_ex_cfg.get("capital_area_keywords") or ["서울특별시", "서울시", "서울 ", "경기도", "경기 ", "인천광역시", "인천시", "인천 "]
    metro_kws = cgt_ex_cfg.get("metro_city_keywords") or [
        "부산광역시", "부산시", "부산 ", "대구광역시", "대구시", "대구 ",
        "대전광역시", "대전시", "대전 ", "광주광역시", "광주시", "광주 ",
        "울산광역시", "울산시", "울산 ", "세종특별자치시", "세종시", "세종 ",
    ]
    metro_guns = cgt_ex_cfg.get("metro_gun_exceptions") or ["기장군", "달성군", "군위군", "울주군"]

    is_capital_area = bool(addr and any(k in addr for k in cap_kws))
    is_metro_city = bool(addr and not is_capital_area and any(k in addr for k in metro_kws))
    is_metro_gun = bool(is_metro_city and any(g in addr for g in metro_guns))
    # 수도권·광역시(군 제외)·세종시(동 지역) 외의 지방 = 소득세법 지방 3억 이하 주택수 제외 대상 권역
    is_sejong = bool(addr and any(s in addr for s in ("세종특별자치시", "세종시", "세종 ")))
    is_sejong_eup_myeon = bool(is_sejong and any(em in addr for em in ("읍", "면")))
    is_cgt_provincial_3eok_area = bool(
        addr and (
            (not is_capital_area and not is_metro_city)
            or is_metro_gun
            or is_sejong_eup_myeon
        )
    )

    if is_capital_area:
        region_zone_label = "수도권(조정대상지역)" if reg_eval["is_regulated"] else "수도권(비조정대상지역)"
    elif is_metro_city and not is_metro_gun and not is_sejong_eup_myeon:
        region_zone_label = "비수도권(광역시·세종 동지역)"
    else:
        region_zone_label = "비수도권(지방 · 도/군/읍·면)"

    return {
        **reg_eval,
        "is_capital_area": is_capital_area,
        "is_metro_city": is_metro_city,
        "is_metro_gun": is_metro_gun,
        "is_cgt_provincial_3eok_area": is_cgt_provincial_3eok_area,
        "region_zone_label": region_zone_label,
    }


def evaluate_low_price_house_tax_exemption(
    address: str,
    official_land_price_krw: Optional[float],
    property_type: str = "",
    in_redevelopment_zone: bool = False,
    price_source: str = "db",
    cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    2026년 현행 법령(지방세법 시행령 제28조의2·제28조의4 / 소득세법 제104조⑦ · 시행령 제167조의3·제167조의10,
    2026.05.09 다주택자 양도세 중과 유예 종료 반영) 동적 레지스트리 기준으로
    다주택자 취득세 중과 면제와 양도소득세 중과 배제·주택수 제외 여부를 엄격히 분리 판정합니다.
    """
    cfg = cfg or get_legal_tax_config()
    reg_info = classify_tax_region(address, cfg=cfg)
    is_reg = bool(reg_info["is_regulated"])
    is_cap = bool(reg_info["is_capital_area"])
    is_prov_3eok_area = bool(reg_info["is_cgt_provincial_3eok_area"])

    acq_ex_cfg = (cfg.get("acquisition_tax") or {}).get("low_price_house_exemption") or {}
    cgt_ex_cfg = (cfg.get("exit_tax") or {}).get("low_price_house_cgt_exemption") or {}
    susp_ended = str((cfg.get("exit_tax") or {}).get("surtax_suspension_ended_date") or "2026-05-09")

    cap_max_acq = int(acq_ex_cfg.get("capital_area_max_krw", acq_ex_cfg.get("regulated_max_krw", 100_000_000)))
    non_cap_max_acq = int(acq_ex_cfg.get("non_capital_area_max_krw", acq_ex_cfg.get("non_regulated_max_krw", 200_000_000)))
    exempt_rate = float(acq_ex_cfg.get("exempt_rate", 0.011))
    acq_exclude_redev = bool(acq_ex_cfg.get("exclude_redevelopment_zone", True))

    cgt_2h_max = int(cgt_ex_cfg.get("two_house_regulated_max_krw", 100_000_000))
    cgt_3h_1eok_exempt = bool(cgt_ex_cfg.get("three_house_1eok_exempt", False))
    prov_max_cgt = int(cgt_ex_cfg.get("provincial_exclude_max_krw", 300_000_000))
    cgt_exclude_redev = bool(cgt_ex_cfg.get("exclude_redevelopment_zone", True))

    # 취득세 중과 면제 한도: 지방세법 시행령 제28조의2 (수도권 1억 이하 / 비수도권 2억 이하)
    acq_threshold = cap_max_acq if is_cap else non_cap_max_acq

    try:
        price_val = int(round(float(official_land_price_krw or 0)))
    except Exception:
        price_val = 0

    is_house, is_officetel = _is_residential_house_for_tax(property_type)
    src_labels = {
        "db": "경공매 DB 시가표준액",
        "vworld": "V-World 공시가격 기반",
        "estimated": "감정가 기반 추정 시가표준액(참고)",
        "manual": "입력 시가표준액",
        "unknown": "미확인",
    }
    price_source_label = src_labels.get(str(price_source or "db"), "DB 기준")

    cap_max_disp = _format_krw_short_korean(cap_max_acq)
    non_cap_max_disp = _format_krw_short_korean(non_cap_max_acq)
    cgt_2h_disp = _format_krw_short_korean(cgt_2h_max)
    prov_3eok_disp = _format_krw_short_korean(prov_max_cgt)
    acq_th_disp = f"{'수도권' if is_cap else '비수도권'} {_format_krw_short_korean(acq_threshold)} 이하"
    price_disp = _format_krw_short_korean(price_val)

    under_acq = price_val > 0 and price_val <= acq_threshold
    under_cgt_1eok = price_val > 0 and price_val <= cgt_2h_max
    under_cgt_3eok_prov = bool(is_prov_3eok_area and price_val > 0 and price_val <= prov_max_cgt)

    acq_exempt = bool(is_house and under_acq and not (acq_exclude_redev and in_redevelopment_zone))

    # 양도소득세 판정 (소득세법 제104조⑦ · 시행령 제167조의3 · 제167조의10 현행 기준)
    cgt_2house_exempt = False
    cgt_3house_exempt = False
    cgt_house_count_excluded = False
    cgt_status_code = "not_applicable"
    cgt_badge = ""
    cgt_threshold_display = ""

    if is_officetel:
        status_code = "officetel"
        cgt_status_code = "officetel"
        cgt_threshold_display = f"업무용 제외 / 주거용 {cgt_2h_disp} 체크"
        if price_val > 0 and price_val <= cap_max_acq:
            status_badge = f"🏢 오피스텔 취득세 4.6% (시가표준액 {cap_max_disp} 이하 취득세 주택수 제외 체크)"
        else:
            status_badge = "🏢 오피스텔 표준 취득세 4.6% 적용"
        acq_detail = f"오피스텔 표준 취득세율 4.6% (단, 시가표준액 {cap_max_disp} 이하 오피스텔은 타 주택 취득 시 취득세 주택수 합산 제외 특례 확인)"
        cgt_detail = "업무용 유지 시 주택수 제외; 주거용 사용 시 양도세 주택수 포함(조정지역 2주택자는 기준시가 1억 이하 중과배제 여부 검토)"
        cgt_badge = "🏢 오피스텔 — 업무/주거 용도별 양도세 주택수 별도 판정"
        summary_text = acq_detail + " " + cgt_detail
        caveat_text = "※ 오피스텔은 재산세 주택분 과세 여부 및 실제 주거용 사용 여부에 따라 양도세 주택수 산정이 달라집니다."
    elif not is_house:
        status_code = "not_house"
        cgt_status_code = "not_house"
        cgt_threshold_display = "주택 중과 비대상"
        status_badge = "ℹ️ 비주거용 물건 (취득세 4.6% · 다주택 중과 비대상)"
        acq_detail = "비주거용(상가·토지·공장 등) 표준 취득세율 4.6% 적용 (과밀억제권역 5년 이내 법인 9.6% 유의)"
        cgt_detail = "비주거용 양도세율 적용 (1년 미만 55%, 1~2년 미만 44%, 2년 이상 기본세율 6~45%, 지방소득세 별도)"
        cgt_badge = "ℹ️ 비주거용 — 다주택 양도세 중과 비대상"
        summary_text = acq_detail
        caveat_text = "※ 토지·상가는 시가표준액(개별공시지가/건물시가표준액)이 재산세·이행강제금·보상기준 참고지표로 활용됩니다."
    elif price_val <= 0:
        status_code = "no_price"
        cgt_status_code = "no_price"
        cgt_threshold_display = f"조정 2주택 {cgt_2h_disp} / 지방 {prov_3eok_disp}"
        status_badge = "❓ 시가표준액 미확인 (부동산공시가격알리미 확인 필요)"
        acq_detail = f"지방세법 시행령 제28조의2 기준 {acq_th_disp} 충족 시(정비구역 제외) 다주택자 취득세 중과 면제({exempt_rate*100:.1f}%)"
        cgt_detail = (
            f"소득세법({susp_ended} 유예 종료 현행): 조정지역 2주택은 기준시가 {cgt_2h_disp} 이하만 중과배제(3주택+ 미적용·주택수 포함), "
            f"비조정은 원래 양도세 중과 비대상, 지방(수도권·광역시(군 제외)·세종 외) {prov_3eok_disp} 이하는 중과 주택수 제외"
        )
        cgt_badge = "❓ 시가표준액 확인 후 양도세 중과배제 판정"
        summary_text = acq_detail
        caveat_text = f"※ 취득세 기준: 수도권 {cap_max_disp} 이하 / 비수도권 {non_cap_max_disp} 이하 (정비구역 제외). 양도세 기준: 조정 2주택 {cgt_2h_disp} 이하 / 지방 주택수 제외 {prov_3eok_disp} 이하."
    else:
        # 1) 취득세 상세 문구
        if in_redevelopment_zone and under_acq:
            acq_detail = (
                f"⚠️ 정비구역 편입으로 취득세 저가주택 중과 면제 제외 유의 — 시가표준액 {price_disp}({acq_th_disp})이나 "
                f"「도시정비법」 정비구역·소규모주택정비 사업시행구역 내 주택은 다주택 중과(조정 2주택 8.4%·3주택 12.4%, 비조정 3주택 8.4%) 적용"
            )
        elif acq_exempt:
            acq_detail = (
                f"✅ 다주택자 취득세 중과 면제 → 일반 기본세율 {exempt_rate*100:.1f}% 및 타 주택 취득 시 취득세 주택수 제외 "
                f"(지방세법 시행령 제28조의2·제28조의4: {acq_th_disp} 충족, 중과 8.4%·12.4% 대비 7.3~11.3%p 절감)"
            )
        else:
            acq_detail = (
                f"⛔ 취득세 저가주택 중과 면제 기준 초과 ({acq_th_disp}, 현재 {price_disp}) → "
                f"{'조정 2주택 8.4% / 3주택 이상 12.4%' if is_reg else '비조정 2주택 1~3% / 3주택 이상 8.4%'} 적용"
                + (" (※ 수도권 비조정지역은 지방세법상 2억이 아닌 1억 원 이하 기준 적용)" if (is_cap and not is_reg) else "")
            )

        # 2) 양도소득세 상세 판정 (현행 소득세법 제104조⑦ · 시행령 제167조의3 · 제167조의10 엄격 적용)
        if is_reg:
            cgt_threshold_display = f"2주택만 {cgt_2h_disp} 이하 (3주택+ 미면제)"
            if in_redevelopment_zone and under_cgt_1eok:
                cgt_status_code = "excluded_redev"
                cgt_badge = "⚠️ 정비구역 내 주택 — 2주택 1억 이하 양도세 중과배제 제외"
                cgt_detail = (
                    f"⚠️ 정비구역·사업시행구역 지정 고시 지역 내 주택은 기준시가 {price_disp}({cgt_2h_disp} 이하)라도 "
                    f"소득세법 시행령 제167조의10①9호 중과배제에서 제외되어 다주택 양도세 중과(2주택 +20%p, 3주택+ +30%p, 장특공제 배제 · {susp_ended} 유예 종료) 적용"
                )
            elif under_cgt_1eok:
                cgt_2house_exempt = True
                cgt_3house_exempt = cgt_3h_1eok_exempt  # False (제167조의3에 1억 이하 3주택 면제 규정 없음)
                cgt_house_count_excluded = False  # 수도권/조정지역 1억 이하는 타 주택 양도 시 주택수 포함!
                cgt_status_code = "exempt_2house_only"
                cgt_badge = "⚠️ 양도세: 2주택만 본 주택 중과배제 (3주택+ 중과 · 타 주택 양도 시 주택수 포함)"
                cgt_detail = (
                    f"[2주택자] 본 주택 양도 시 기준시가 {price_disp}({cgt_2h_disp} 이하, 정비구역 제외)로 소득세법 시행령 제167조의10①9호에 따라 "
                    f"양도세 중과(+20%p) 배제 · 기본세율(6~45%) + 장기보유특별공제 적용. "
                    f"[⚠️ 3주택 이상자] 소득세법 시행령 제167조의3에는 '전국 기준시가 1억 이하 중과배제' 규정이 없어 3주택+ 중과(+30%p · {susp_ended} 유예 종료) 적용 유의! "
                    f"[⚠️ 주택수 산정] 다른 주택 양도 시에는 양도세 주택수에 포함됨(1세대 1주택 비과세 및 타 주택 중과 판정 시 주택수 합산)."
                )
            else:
                cgt_status_code = "surtax_applied"
                cgt_badge = f"⛔ 양도세: 조정지역 다주택 중과 대상 ({susp_ended} 유예 종료)"
                cgt_detail = (
                    f"조정대상지역 소재 + 기준시가 {price_disp}({cgt_2h_disp} 초과)으로 저가주택 양도세 중과배제 비대상 → "
                    f"{susp_ended} 중과 유예 종료에 따라 2주택(+20%p)·3주택 이상(+30%p) 중과 및 장기보유특별공제 배제 적용 유의 "
                    f"(단, 2년 미만 단기매도는 66~77% 단기중과 별도 적용)."
                )
        else:
            # 비조정대상지역 주택
            if is_prov_3eok_area:
                cgt_threshold_display = f"비조정 기본세율 / 지방 {prov_3eok_disp} 이하 주택수 제외"
                if under_cgt_3eok_prov and not (cgt_exclude_redev and in_redevelopment_zone):
                    cgt_2house_exempt = True
                    cgt_3house_exempt = True
                    cgt_house_count_excluded = True
                    cgt_status_code = "provincial_3eok_excluded"
                    cgt_badge = f"✅ 양도세: 비조정 기본세율 + 지방 {prov_3eok_disp} 이하 중과 주택수 제외"
                    cgt_detail = (
                        f"① 본 주택 양도 시: 비조정대상지역이므로 원래부터 다주택 양도세 중과 비대상(2년 이상 보유 시 기본세율 6~45% + 장특공제). "
                        f"② 타 조정지역 주택 양도 시: 수도권·광역시(군 제외)·세종시 외 지방 소재 기준시가 {price_disp}({prov_3eok_disp} 이하)으로 "
                        f"소득세법 시행령 제167조의3①1호·제167조의10①1호에 따라 다주택 중과 주택수 산정에서 제외됨(단, 1세대 1주택 비과세 주택수 포함 여부는 별도 확인)."
                    )
                else:
                    cgt_2house_exempt = True
                    cgt_3house_exempt = True
                    cgt_house_count_excluded = False
                    cgt_status_code = "non_regulated_but_counted"
                    cgt_badge = "ℹ️ 양도세: 본 주택은 비조정 기본세율 (단, 타 조정주택 양도 시 주택수 포함)"
                    cgt_detail = (
                        f"① 본 주택 양도 시: 비조정대상지역이므로 다주택 양도세 중과 비대상(2년 이상 보유 시 기본세율 6~45%). "
                        f"② 타 조정지역 주택 양도 시: {'정비구역 편입 또는 ' if in_redevelopment_zone else ''}기준시가 {price_disp}({prov_3eok_disp} 초과)으로 "
                        f"지방 저가주택 중과 주택수 제외 미적용(타 조정지역 주택 양도 시 주택수에 포함)."
                    )
            else:
                # 비조정대상지역이지만 수도권(인천·경기 비규제) 또는 광역시 구 지역·세종 동 지역!
                cgt_threshold_display = "본 주택 비조정 기본세율 (타 주택 양도 시 주택수 포함)"
                cgt_2house_exempt = True
                cgt_3house_exempt = True
                cgt_house_count_excluded = False
                cgt_status_code = "non_regulated_but_counted"
                cgt_badge = "ℹ️ 양도세: 본 주택 비조정 기본세율 (⚠️ 수도권·광역시로 타 주택 양도 시 주택수 포함)"
                cgt_detail = (
                    f"① 본 주택 양도 시: 비조정대상지역이므로 시가표준액과 무관하게 원래부터 다주택자 양도세 중과 비대상(2년 이상 보유 시 기본세율 6~45% + 장특공제, 2년 미만 단기매도 66~77% 별도). "
                    f"② ⚠️ 주의(양도세 중과 면제·주택수 제외 아님): 소득세법상 '비조정 2억 이하 양도세 중과 면제' 규정은 없으며, "
                    f"본 물건은 {reg_info['region_zone_label']} 소재이므로 다른 조정대상지역(서울·경기 규제지역) 주택을 양도할 때 양도세 다주택 중과 주택수에 그대로 포함됩니다(중과 주택수 제외는 수도권·광역시(군 제외)·세종 외 지방 3억 이하만 해당)."
                )

        # 3) 종합 status_code 및 상단 통합 status_badge (취득세·양도세를 절대 혼동하지 않도록 병기!)
        if in_redevelopment_zone and (under_acq or (is_reg and under_cgt_1eok)):
            status_code = "excluded_redev"
            status_badge = "⚠️ 정비구역 내 저가주택 — 취득세·양도세 저가주택 특례 제외 유의"
        elif acq_exempt and cgt_status_code == "provincial_3eok_excluded":
            status_code = "exempt"
            status_badge = f"✅ 취득세 중과 면제({exempt_rate*100:.1f}%, 비수도권 2억 이하) | 양도세 비조정·지방 3억 이하 주택수 제외"
        elif acq_exempt and cgt_status_code == "exempt_2house_only":
            status_code = "partial_exempt"
            status_badge = f"✅ 취득세 중과 면제({exempt_rate*100:.1f}%) | ⚠️ 양도세: 2주택만 본 주택 중과배제 (3주택+ 중과·주택수 포함)"
        elif acq_exempt:
            status_code = "partial_exempt"
            status_badge = f"✅ 취득세 중과 면제({exempt_rate*100:.1f}%) | ℹ️ 양도세: 본 주택 비조정 기본세율 (타 조정주택 양도 시 주택수 포함)"
        else:
            status_code = "exceeded"
            if is_reg:
                status_badge = f"⛔ 취득세({acq_th_disp})·양도세 중과 면제 기준 초과 ({reg_info['region_zone_label']})"
            elif cgt_status_code == "provincial_3eok_excluded":
                status_badge = f"⛔ 취득세 면제 초과({acq_th_disp}) | ✅ 양도세: 비조정·지방 {prov_3eok_disp} 이하 중과 주택수 제외"
            else:
                status_badge = f"⛔ 취득세 면제 초과({acq_th_disp}) | ℹ️ 양도세: 본 주택 비조정 기본세율 (타 주택 양도 시 주택수 포함)"

        summary_text = f"{acq_detail} / {cgt_detail}"
        caveat_text = (
            f"※ 2026년 현행 법령 기준: [취득세] 지방세법 시행령 제28조의2·4(수도권 {cap_max_disp} 이하 / 비수도권 {non_cap_max_disp} 이하, 정비구역 제외) | "
            f"[양도세] 소득세법 시행령 제167조의10①9호(조정 2주택만 {cgt_2h_disp} 이하 본 주택 중과배제·3주택+ 미적용·주택수 포함), "
            f"제167조의3①1호(수도권·광역시(군 제외)·세종 외 지방 {prov_3eok_disp} 이하 중과 주택수 제외), {susp_ended} 다주택 양도세 중과 유예 종료 반영."
        )

    return {
        "official_land_price_krw": price_val,
        "official_land_price_display": price_disp,
        "price_source": str(price_source or "db"),
        "price_source_label": price_source_label,
        "is_regulated": is_reg,
        "is_capital_area": is_cap,
        "is_cgt_provincial_3eok_area": is_prov_3eok_area,
        "region_zone_label": reg_info["region_zone_label"],
        "regulated_label": reg_info["label"],
        "regulated_short_label": reg_info["short_label"],
        "matched_region": reg_info["matched_region"],
        "effective_date": reg_info["effective_date"],
        "is_residential_house": is_house,
        "is_officetel": is_officetel,
        "in_redevelopment_zone": bool(in_redevelopment_zone),
        "acq_threshold_krw": acq_threshold,
        "acq_threshold_display": acq_th_disp,
        "cgt_threshold_krw": cgt_2h_max if is_reg else (prov_max_cgt if is_prov_3eok_area else 0),
        "cgt_threshold_display": cgt_threshold_display,
        "regulated_max_krw": cap_max_acq,
        "non_regulated_max_krw": non_cap_max_acq,
        "regulated_max_display": cap_max_disp,
        "non_regulated_max_display": non_cap_max_disp,
        "provincial_cgt_max_krw": prov_max_cgt,
        "provincial_cgt_max_display": prov_3eok_disp,
        "exempt_rate": exempt_rate,
        "exempt_rate_pct": round(exempt_rate * 100, 1),
        "under_acq_threshold": under_acq,
        "under_cgt_threshold": under_cgt_1eok if is_reg else under_cgt_3eok_prov,
        "acq_surcharge_exempt": acq_exempt,
        "cgt_surcharge_exempt": bool(cgt_2house_exempt and cgt_3house_exempt),
        "cgt_2house_exempt": cgt_2house_exempt,
        "cgt_3house_exempt": cgt_3house_exempt,
        "cgt_house_count_excluded": cgt_house_count_excluded,
        "cgt_status_code": cgt_status_code,
        "cgt_badge": cgt_badge,
        "status_code": status_code,
        "status_badge": status_badge,
        "summary_text": summary_text,
        "acq_detail": acq_detail,
        "cgt_detail": cgt_detail,
        "caveat_text": caveat_text,
        "acq_legal_basis": str(acq_ex_cfg.get("legal_basis") or ""),
        "cgt_legal_basis": str(cgt_ex_cfg.get("legal_basis") or ""),
    }


def format_low_price_tax_exemption_prompt_block(
    address: str = "",
    official_land_price_krw: Optional[float] = None,
    property_type: str = "",
    in_redevelopment_zone: bool = False,
    price_source: str = "db",
    cfg: Optional[Dict[str, Any]] = None,
) -> str:
    """권리분석 프롬프트 주입용 2026년 현행 지방세법·소득세법 시가표준액 중과 면제 자동 판정 블록을 생성합니다."""
    cfg = cfg or get_legal_tax_config()
    ev = evaluate_low_price_house_tax_exemption(
        address=address,
        official_land_price_krw=official_land_price_krw,
        property_type=property_type,
        in_redevelopment_zone=in_redevelopment_zone,
        price_source=price_source,
        cfg=cfg,
    )
    return (
        f"### 💰 [시가표준액 기준 다주택자 취득세·양도소득세 중과 면제(배제) 자동 판정 — 2026년 현행 법령·동적 설정 레지스트리 기준, 필수 준수]\n"
        f"- **현행 법령 분리 기준 (취득세 vs 양도세 혼동 절대 금지)**:\n"
        f"  1. **취득세 (`지방세법 시행령 제28조의2·제28조의4`, 2025.01.02 시행)**: **수도권(서울·경기·인천) 시가표준액 {ev['regulated_max_display']} 이하** / **비수도권(지방) 시가표준액 {ev['non_regulated_max_display']} 이하** 주택(정비구역·사업시행구역 제외) → 다주택자 중과 면제(일반 {ev['exempt_rate_pct']:.1f}%) 및 취득세 주택수 제외.\n"
        f"  2. **양도소득세 (`소득세법 제104조⑦ · 시행령 제167조의3·제167조의10`, 2026.05.09 중과 유예 종료 현행)**:\n"
        f"     - **조정대상지역 기준시가 {ev['regulated_max_display']} 이하 주택(정비구역 제외)**: `제167조의10①9호`에 따라 **1세대 2주택자가 본 주택을 양도할 때만** 양도세 중과(+20%p) 배제(기본세율+장특공제). **⚠️ 3주택 이상자(`제167조의3`)는 1억 이하 중과배제 규정 없음(+30%p 중과 유의)**, 또한 **다른 주택 양도 시 양도세 주택수에 포함됨**!\n"
        f"     - **비조정대상지역 주택**: 시가표준액(2억 이하 여부)과 무관하게 **원래부터 다주택 양도세 중과 비대상**(2년 이상 보유 시 기본세율). 단, **수도권·광역시(구)·세종(동)** 소재 주택은 다른 조정대상지역 주택 양도 시 **양도세 중과 주택수에 포함됨**.\n"
        f"     - **지방 저가주택 중과 주택수 제외 (`제167조의3①1호·제167조의10①1호`)**: **수도권·광역시(군 제외)·세종시(동 제외) 외 지방 소재 기준시가 {ev['provincial_cgt_max_display']} 이하** 주택만 다주택 양도세 중과 주택수 산정에서 제외.\n"
        f"- **본 건 시가표준액**: **{ev['official_land_price_display']}** ({ev['price_source_label']}) | 권역: **{ev['region_zone_label']}** | 정비구역 편입: **{'편입 감지(예외 유의)' if ev['in_redevelopment_zone'] else '미해당'}**\n"
        f"- **시스템 통합 판정**: **{ev['status_badge']}**\n"
        f"- **취득세 판정**: {ev['acq_detail']}\n"
        f"- **양도세 판정**: {ev['cgt_detail']}\n"
        f"- **작성 원칙**: `# 2. 기본정보`에 시가표준액을 기재하고, `# 5. 시세 및 수익성 현황`과 `# 9. 대출절세전략`에서 취득세(지방세법: 수도권 1억/비수도권 2억)와 양도세(소득세법: 2026.05.09 유예 종료, 조정 2주택만 1억 이하 중과배제·3주택+ 중과·주택수 포함, 지방 3억 이하 주택수 제외)를 **절대 혼동하지 말고** 정확히 구분하여 서술하십시오."
    )


def compute_acquisition_tax_rate(
    is_residential: bool,
    investor_type: str,
    house_count: int,
    is_regulated: bool,
    bid_price_krw: int,
    cfg: Dict[str, Any] = None,
    property_type: str = "",
    address: str = "",
    official_land_price_krw: float = 0,
    in_redevelopment_zone: bool = False,
) -> Tuple[float, str]:
    """동적 레지스트리 기준 취득세율(지방교육세·농특세 포함) 및 근거 설명을 반환합니다."""
    cfg = cfg or get_legal_tax_config()
    acq = cfg["acquisition_tax"]

    if "오피스텔" in (property_type or ""):
        rate = float(acq.get("officetel_rate", 0.046))
        ex_cfg = acq.get("low_price_house_exemption") or {}
        off_lim = _format_krw_short_korean(ex_cfg.get("capital_area_max_krw", 100_000_000))
        return rate, f"오피스텔 표준 취득세율 {rate*100:.1f}% (주택수·법인 무관, 단 시가표준액 {off_lim} 이하 취득세 주택수 합산 제외 특례 확인)"

    if not is_residential:
        rate = float(acq["non_residential_rate"])
        overcrowded_kws = cfg.get("regulated_areas", {}).get("overcrowding_control_keywords", [])
        is_overcrowded = any(kw in (address or "") for kw in overcrowded_kws)
        if "법인" in (investor_type or "") and is_overcrowded:
            surtax = float(acq.get("corporate_overcrowded_young_surtax_rate", 0.096))
            return rate, (
                f"일반 법인 상가·토지 기본 취득세율 {rate*100:.1f}% 적용 "
                f"(단, 과밀억제권역 내 설립 5년 이내 법인 취득 시 {surtax*100:.1f}% 중과 유의)"
            )
        return rate, f"비주거용(상가·근린시설·숙박·토지·공장 등) 표준 취득세율 {rate*100:.1f}%"

    # 저가주택 취득세 중과 면제 여부 사전 판정 (지방세법 시행령 제28조의2: 수도권 1억 이하 / 비수도권 2억 이하)
    ex_cfg = acq.get("low_price_house_exemption") or {}
    exempt_rate = float(ex_cfg.get("exempt_rate", 0.011))
    low_ev = None
    if official_land_price_krw and float(official_land_price_krw) > 0:
        low_ev = evaluate_low_price_house_tax_exemption(
            address=address,
            official_land_price_krw=official_land_price_krw,
            property_type=property_type or "주택",
            in_redevelopment_zone=in_redevelopment_zone,
            cfg=cfg,
        )

    if "법인" in (investor_type or ""):
        if low_ev and low_ev["acq_surcharge_exempt"]:
            return exempt_rate, (
                f"법인 저가주택 취득세 중과 면제 적용 ({low_ev['acq_threshold_display']} 기준, "
                f"시가표준액 {low_ev['official_land_price_display']} → 일반세율 {exempt_rate*100:.1f}%, 정비구역 제외)"
            )
        rate = float(acq["corporate_residential_rate"])
        redev_warn = " (시가표준액 기준 이하나 정비구역 편입으로 면제 제외 유의)" if (low_ev and low_ev["under_acq_threshold"] and in_redevelopment_zone) else ""
        return rate, f"법인 주택 취득 중과세율 {rate*100:.1f}% (규제지역·주택수 무관){redev_warn}"

    reg_key = "regulated" if is_regulated else "non_regulated"
    hc_num = max(int(house_count or 0), 0)
    hc_key = str(min(hc_num, 3))
    table = acq["residential_individual"][reg_key].get(hc_key, {})

    if "flat" in table:
        rate = float(table["flat"])
        note = table.get("note", "주택수·규제지역 기준 세율")
        # 다주택 중과 구간(rate > exempt_rate)에서 저가주택 중과 면제 충족 시 일반세율(1.1%) 적용
        if rate > exempt_rate and low_ev:
            if low_ev["acq_surcharge_exempt"]:
                return exempt_rate, (
                    f"다주택자 저가주택 취득세 중과 면제 적용 (지방세법 시행령 제28조의2 · {low_ev['acq_threshold_display']}, "
                    f"시가표준액 {low_ev['official_land_price_display']} → 기존 {rate*100:.1f}% 중과 면제, 일반 기본세율 {exempt_rate*100:.1f}%)"
                )
            elif low_ev["under_acq_threshold"] and in_redevelopment_zone:
                return rate, f"{note} ({rate*100:.1f}%) — 단, 시가표준액 {low_ev['official_land_price_display']}이나 정비구역 편입으로 중과 면제 제외 유의"
        return rate, f"{note} ({rate*100:.1f}%)"

    if bid_price_krw <= 600_000_000:
        rate = float(table.get("under_600m", 0.011))
    elif bid_price_krw <= 900_000_000:
        rate = float(table.get("600m_to_900m", 0.022))
    else:
        rate = float(table.get("over_900m", 0.033))
    return rate, f"{investor_type} {hc_key}주택({'조정' if is_regulated else '비조정'}) 가액구간 취득세율 ({rate*100:.1f}%)"


def compute_exit_tax_rates(
    is_residential: bool,
    investor_type: str,
    investment_duration: str,
    cfg: Dict[str, Any] = None,
    house_count: int = 0,
    is_regulated: bool = False,
    official_land_price_krw: float = 0,
    in_redevelopment_zone: bool = False,
    address: str = "",
    property_type: str = "",
) -> Dict[str, Any]:
    """
    2026년 현행 소득세법(2026.05.09 다주택자 양도세 중과 유예 종료, 시행령 제167조의3·제167조의10) 기준
    단기/장기 출구 세율(지방소득세 포함) 및 다주택자 양도세 중과/배제 여부를 반환합니다.
    """
    cfg = cfg or get_legal_tax_config()
    ex = cfg["exit_tax"]

    if "법인" in (investor_type or ""):
        base_corp = float(ex["corporate_effective_rate"])
        surtax = float(ex["corporate_residential_surtax_rate"]) if is_residential else 0.0
        eff = base_corp + surtax
        return {
            "effective_rate": eff,
            "short_rate_pct": int(round(eff * 100)),
            "long_rate_pct": int(round(base_corp * 100)),
            "deduction_krw": 0,
            "cgt_surcharge_exempt": False,
            "label": (
                f"법인세 실효세율 약 {eff*100:.1f}% (기본 법인세 + 지방소득세"
                f"{' + 주택/비사업용토지 추가과세 20%p 반영' if is_residential else ''})"
            ),
        }

    if "매매사업자" in (investor_type or ""):
        eff = float(ex["business_dealer_effective_rate"])
        return {
            "effective_rate": eff,
            "short_rate_pct": int(round(eff * 100)),
            "long_rate_pct": int(round(eff * 100)),
            "deduction_krw": int(ex["basic_deduction_krw"]),
            "cgt_surcharge_exempt": False,
            "label": f"부동산 매매사업자 종합소득세 기본세율 구간 (실효 약 {eff*100:.1f}%, 필요경비 폭넓게 인정)",
        }

    is_short = any(k in (investment_duration or "") for k in ["단기", "6개월", "1년"])
    hc_num = max(int(house_count or 0), 0)
    cgt_exempt = False
    cgt_note = ""
    if is_residential:
        short_r = float(ex["individual_residential_short_under_1yr"])
        base_long_r = float(ex["individual_general_effective_rate"])
        add_2h = float(ex.get("multi_home_cgt_surtax_2house_add", 0.20)) * 1.1  # 지방소득세 10% 포함
        add_3h = float(ex.get("multi_home_cgt_surtax_3house_add", 0.30)) * 1.1
        cgt_cfg = ex.get("low_price_house_cgt_exemption") or {}
        cgt_2h_max = int(cgt_cfg.get("two_house_regulated_max_krw", 100_000_000))
        exclude_redev = bool(cgt_cfg.get("exclude_redevelopment_zone", True))
        susp_ended = str(ex.get("surtax_suspension_ended_date") or "2026-05-09")

        long_r = base_long_r
        if is_regulated and hc_num >= 2:
            olp_int = int(round(float(official_land_price_krw or 0)))
            if hc_num == 2 and olp_int > 0 and olp_int <= cgt_2h_max and not (exclude_redev and in_redevelopment_zone):
                cgt_exempt = True
                long_r = base_long_r
                cgt_note = (
                    f" — 조정지역 2주택 저가주택 중과배제 적용(소득세법 시행령 제167조의10①9호: 기준시가 "
                    f"{_format_krw_short_korean(olp_int)} ≤ {_format_krw_short_korean(cgt_2h_max)}, 2년 이상 보유 시 기본세율·장특공제; 단 타 주택 양도 시 주택수 포함)"
                )
            elif hc_num == 2:
                long_r = min(0.75, round(base_long_r + add_2h, 3))
                if olp_int > 0 and olp_int <= cgt_2h_max and in_redevelopment_zone:
                    cgt_note = f" — 조정 2주택 중과(+20%p·지방세 포함, {susp_ended} 유예 종료; 정비구역 내 1억 이하 배제 제외)"
                else:
                    cgt_note = f" — 조정 2주택 다주택 중과(+20%p·지방세 포함, 장특공제 배제, {susp_ended} 유예 종료)"
            else:
                # 3주택 이상: 소득세법 시행령 제167조의3에 1억 이하 중과배제 규정 없음!
                long_r = min(0.825, round(base_long_r + add_3h, 3))
                cgt_note = f" — 조정 3주택 이상 다주택 중과(+30%p·지방세 포함, 장특공제 배제, {susp_ended} 유예 종료; 제167조의3상 1억 이하 3주택 면제 미적용)"
        elif not is_regulated:
            cgt_exempt = True
            long_r = base_long_r
            reg_info = classify_tax_region(address, cfg=cfg)
            prov_3eok = int(cgt_cfg.get("provincial_exclude_max_krw", 300_000_000))
            olp_int = int(round(float(official_land_price_krw or 0)))
            if reg_info["is_cgt_provincial_3eok_area"] and olp_int > 0 and olp_int <= prov_3eok and not in_redevelopment_zone:
                cgt_note = f" — 비조정 기본세율 + 지방 {_format_krw_short_korean(prov_3eok)} 이하 중과 주택수 제외(시행령 제167조의3①1호)"
            else:
                cgt_note = " — 비조정지역 주택 양도(원래 다주택 양도세 중과 비대상 · 단 타 조정지역 주택 양도 시 주택수 포함)"
    else:
        short_r = float(ex["individual_non_residential_short_under_1yr"])
        long_r = float(ex["individual_general_effective_rate"])

    eff = short_r if is_short else long_r
    return {
        "effective_rate": eff,
        "short_rate_pct": int(round(short_r * 100)),
        "long_rate_pct": int(round(long_r * 100)),
        "deduction_krw": int(ex["basic_deduction_krw"]),
        "cgt_surcharge_exempt": cgt_exempt,
        "label": (
            f"개인 {'1년 내 단기양도 중과세율' if is_short else ('조정지역 다주택 중과 실효세율' if (is_residential and is_regulated and hc_num >= 2 and not cgt_exempt) else '2년 이상 보유 일반과세 실효세율')} "
            f"약 {eff*100:.1f}% (지방소득세 10% 포함){cgt_note}"
        ),
    }


def get_small_tenant_threshold(address: str, is_residential: bool = True, cfg: Dict[str, Any] = None) -> Dict[str, Any]:
    """주소 권역에 따른 소액임차인 보증금 상한 및 최우선변제금 기준을 동적 레지스트리에서 반환합니다."""
    cfg = cfg or get_legal_tax_config()
    addr = address or ""
    overcrowded = cfg.get("regulated_areas", {}).get("overcrowding_control_keywords", [])
    if "서울" in addr:
        region_key, region_label = "seoul", "서울특별시"
    elif any(k in addr for k in overcrowded):
        region_key, region_label = "overcrowded", "수도권 과밀억제권역"
    elif any(k in addr for k in ["인천", "부산", "대구", "대전", "광주", "울산", "세종", "용인", "화성", "김포", "파주", "안산"]):
        region_key, region_label = "metro", "광역시·용인·화성·세종·김포 등"
    else:
        region_key, region_label = "other", "기타 지역"

    if is_residential:
        latest = cfg["small_tenant_priority"]["residential"][0]
        tier = latest.get(region_key, latest["other"])
        return {
            "region_label": region_label,
            "effective_from": latest["effective_from"],
            "deposit_max": tier["deposit_max"],
            "priority_max": tier["priority_max"],
            "converted_limit": 0,
        }
    else:
        latest = cfg["small_tenant_priority"]["commercial"][0]
        tier = latest.get(region_key, latest["other"])
        return {
            "region_label": region_label,
            "effective_from": latest["effective_from"],
            "deposit_max": tier["deposit_max"],
            "priority_max": tier["priority_max"],
            "converted_limit": tier["converted_limit"],
        }
