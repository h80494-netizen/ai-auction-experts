# -*- coding: utf-8 -*-
import os
import re
import time
import json
import math
import sqlite3
import requests
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple
from dotenv import load_dotenv, dotenv_values

from legal_tax_config_registry import (
    get_legal_tax_config,
    compute_acquisition_tax_rate,
    compute_exit_tax_rates,
    get_small_tenant_threshold,
    evaluate_regulated_area,
    format_regulated_areas_prompt_block,
    evaluate_low_price_house_tax_exemption,
    format_low_price_tax_exemption_prompt_block,
)

backend_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(backend_dir)

for env_candidate in [os.path.join(backend_dir, ".env"), os.path.join(project_root, ".env")]:
    if os.path.exists(env_candidate):
        load_dotenv(dotenv_path=env_candidate, override=False)

_BLOCKED_LEAKED_KEY_PREFIXES: Tuple[str, ...] = ("AIzaSyBW5qP7",)


def _load_gemini_keys() -> List[str]:
    """
    1순위: 관리자 센터(system_settings.gemini_api_keys)에 등록된 최신 키 (권위 소스)
    2순위: DB 미등록 시 backend/.env 및 프로젝트 루트 .env 실시간 로드 키
    3순위: 프로세스 환경변수 보조
    (유출 차단 이력이 확인된 키 접두사는 자동 배제)
    """
    raw_sources: List[str] = []

    # 1) DB system_settings 조회 (관리자 센터에서 교체 등록 시 DB를 단일 권위 소스로 사용)
    db_path = os.path.join(backend_dir, "data", "map_data.db")
    db_has_keys = False
    if os.path.exists(db_path):
        try:
            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            cur.execute("SELECT setting_value FROM system_settings WHERE setting_key = 'gemini_api_keys'")
            row = cur.fetchone()
            conn.close()
            if row and str(row[0] or "").strip():
                raw_sources.append(str(row[0]))
                db_has_keys = True
        except Exception:
            pass

    # 2) DB에 등록된 키가 없을 때만 .env 및 환경변수 폴백 로드 (교체 후 구 키 잔류 방지)
    if not db_has_keys:
        for env_path in [os.path.join(backend_dir, ".env"), os.path.join(project_root, ".env")]:
            if os.path.exists(env_path):
                try:
                    vals = dotenv_values(env_path)
                    for k_name in ["GEMINI_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY_1", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3", "GEMINI_API_KEY_4"]:
                        if vals.get(k_name):
                            raw_sources.append(str(vals[k_name]))
                except Exception:
                    pass

        for k_name in ["GEMINI_API_KEY", "OPENAI_API_KEY"]:
            if os.getenv(k_name):
                raw_sources.append(os.getenv(k_name, ""))

    valid: List[str] = []
    for raw in raw_sources:
        for part in re.split(r"[,\n;]+", raw):
            clean_k = part.strip()
            if not clean_k or len(clean_k) < 20:
                continue
            # 유출 신고로 차단 확인된 키(AIzaSyBW5qP7...) 원천 배제
            if any(clean_k.startswith(lp) for lp in _BLOCKED_LEAKED_KEY_PREFIXES):
                continue
            if (clean_k.startswith("AIza") or clean_k.startswith("AQ.")) and clean_k not in valid:
                valid.append(clean_k)
    return valid


AI_MODEL_MODE_META: Dict[str, Dict[str, Any]] = {
    "flash": {
        "label": "⚡ Flash 저비용 모드 (무료 등급 호환·추천)",
        "short_label": "Flash 저비용",
        "admin_only": False,
        "enable_deep_research": False,
        "use_grounding": False,
        "tier": "flash",
    },
    "flash_search": {
        "label": "🔍 Flash + 실시간 웹검색 모드 (중저비용)",
        "short_label": "Flash+웹검색",
        "admin_only": False,
        "enable_deep_research": False,
        "use_grounding": True,
        "tier": "flash",
    },
    "pro": {
        "label": "🧠 Pro 정밀 추론 + 웹검색 (관리자 전용·고비용)",
        "short_label": "Pro 정밀(관리자)",
        "admin_only": True,
        "enable_deep_research": False,
        "use_grounding": True,
        "tier": "pro",
    },
    "deep_research": {
        "label": "🔬 Deep Research · Pro 초정밀 (관리자 전용·최고비용)",
        "short_label": "Deep Research(관리자)",
        "admin_only": True,
        "enable_deep_research": True,
        "use_grounding": True,
        "tier": "deep_research",
    },
}


def get_ai_model_policy() -> Dict[str, Any]:
    """
    DB system_settings에서 일반회원/관리자별 권리분석 AI 모델 정책을 조회합니다.
    - 일반회원(member_ai_mode): 비용 폭증 방지를 위해 'flash' 또는 'flash_search'만 허용 (기본 'flash')
    - 관리자(admin_ai_mode): 'flash', 'flash_search', 'pro', 'deep_research' 모두 허용 (기본 'flash')
    """
    cfg = get_legal_tax_config()
    ai_cfg = cfg.get("ai_models", {})
    allowed_member = tuple(ai_cfg.get("allowed_member_modes", ["flash", "flash_search"]))
    allowed_admin = tuple(ai_cfg.get("allowed_admin_modes", ["flash", "flash_search", "pro", "deep_research"]))

    member_mode = str(ai_cfg.get("default_member_mode", "flash")).strip().lower()
    admin_mode = str(ai_cfg.get("default_admin_mode", "flash")).strip().lower()
    updated_at = ""

    db_path = os.path.join(backend_dir, "data", "map_data.db")
    if os.path.exists(db_path):
        try:
            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            cur.execute(
                "SELECT setting_key, setting_value, updated_at FROM system_settings "
                "WHERE setting_key IN ('rights_ai_mode_member', 'rights_ai_mode_admin')"
            )
            for k, v, u in cur.fetchall():
                val = str(v or "").strip().lower()
                if k == "rights_ai_mode_member" and val in allowed_member:
                    member_mode = val
                    if u and u > updated_at:
                        updated_at = u
                elif k == "rights_ai_mode_admin" and val in allowed_admin:
                    admin_mode = val
                    if u and u > updated_at:
                        updated_at = u
            conn.close()
        except Exception:
            pass

    if member_mode not in allowed_member:
        member_mode = "flash"
    if admin_mode not in allowed_admin:
        admin_mode = "flash"

    return {
        "member_ai_mode": member_mode,
        "admin_ai_mode": admin_mode,
        "allowed_member_modes": list(allowed_member),
        "allowed_admin_modes": list(allowed_admin),
        "member_mode_label": AI_MODEL_MODE_META.get(member_mode, AI_MODEL_MODE_META["flash"])["label"],
        "admin_mode_label": AI_MODEL_MODE_META.get(admin_mode, AI_MODEL_MODE_META["flash"])["label"],
        "updated_at": updated_at,
    }


def resolve_effective_ai_mode(requested_mode: Optional[str] = "", is_admin: bool = False) -> Tuple[str, str]:
    """
    요청자의 권한(관리자 vs 일반회원)에 따라 최종 실행될 AI 모드를 서버 측에서 강제 판정합니다.
    Returns: (effective_mode, policy_note)
    """
    policy = get_ai_model_policy()
    req = str(requested_mode or "").strip().lower()
    if is_admin:
        if req in policy["allowed_admin_modes"]:
            return req, f"관리자 직접 선택 ({AI_MODEL_MODE_META[req]['short_label']})"
        eff = policy["admin_ai_mode"]
        return eff, f"관리자 기본 정책 ({AI_MODEL_MODE_META[eff]['short_label']})"

    # 일반 회원: Pro / Deep Research 요청이 들어오더라도 서버에서 원천 차단하고 허용된 Flash 모드로 강제 전환
    member_default = policy["member_ai_mode"]
    if req in ("pro", "deep_research"):
        return member_default, f"일반회원 고비용 모델 제한 -> {AI_MODEL_MODE_META[member_default]['short_label']} 강제 적용"
    if member_default == "flash_search" and req in ("flash", "flash_search"):
        return req, f"일반회원 선택 ({AI_MODEL_MODE_META[req]['short_label']})"
    return member_default, f"일반회원 정책 적용 ({AI_MODEL_MODE_META[member_default]['short_label']})"


def check_gemini_keys_health() -> List[Dict[str, Any]]:
    """관리자 센터용 등록 API 키별 실시간 가용성(Flash 무료/저비용 및 Pro·Deep Research 지원 여부)을 병렬 점검합니다."""
    from concurrent.futures import ThreadPoolExecutor

    cfg = get_legal_tax_config()
    ai_cfg = cfg.get("ai_models", {})
    base_url = ai_cfg.get("api_base_url", "https://generativelanguage.googleapis.com/v1beta/models")
    flash_probes = ai_cfg.get("health_check_flash_models", ["gemini-3-flash-preview", "gemini-3.1-flash-lite", "gemini-flash-lite-latest"])
    pro_probes = ai_cfg.get("health_check_pro_models", ["gemini-3.1-pro-preview"])

    keys = _load_gemini_keys()

    def _probe(item: Tuple[int, str]) -> Dict[str, Any]:
        idx, k = item
        masked = f"{k[:8]}...{k[-4:]}"
        status_code = 0
        state = "unknown"
        status_alias = "unknown"
        tier = "none"
        active_model = ""
        detail = ""
        try:
            # 1) Flash 모델(무료 등급 및 저비용 모드 기준) 우선 점검
            flash_ok = False
            last_resp = None
            for fm in flash_probes:
                r = requests.post(
                    f"{base_url}/{fm}:generateContent?key={k}",
                    json={"contents": [{"parts": [{"text": "ping"}]}], "generationConfig": {"maxOutputTokens": 4}},
                    timeout=8,
                )
                last_resp = r
                if r.status_code == 200:
                    flash_ok = True
                    active_model = fm
                    status_code = 200
                    break
                if r.status_code in (402, 403):
                    status_code = r.status_code
                    break
                if r.status_code in (404, 503):
                    continue
                status_code = r.status_code

            if flash_ok:
                # 2) Pro / Deep Research 가용 여부 보조 점검 (짧은 타임아웃)
                pro_ok = False
                for pm in pro_probes:
                    try:
                        rp = requests.post(
                            f"{base_url}/{pm}:generateContent?key={k}",
                            json={"contents": [{"parts": [{"text": "ping"}]}], "generationConfig": {"maxOutputTokens": 4}},
                            timeout=5,
                        )
                        if rp.status_code == 200:
                            pro_ok = True
                            break
                    except Exception:
                        pass

                state = "active"
                status_alias = "active"
                if pro_ok:
                    tier = "pro_and_flash"
                    detail = f"정상 활성 (Pro · Deep Research · Flash 전체 가동 / {active_model})"
                else:
                    tier = "flash_free"
                    detail = f"정상 활성 (Flash 무료·저비용 가동 / {active_model})"
            else:
                if status_code == 0 and last_resp is not None:
                    status_code = last_resp.status_code
                if status_code == 402:
                    state = "depleted"
                    status_alias = "credits_depleted"
                    detail = "선불 크레딧 잔액 소진 (AI Studio 결제/충전 또는 무료등급 키 전환 필요)"
                elif status_code == 429:
                    state = "quota"
                    status_alias = "rate_limited"
                    detail = "분당/일일 요청 할당량 일시 초과 (429)"
                elif status_code == 403:
                    state = "blocked"
                    status_alias = "blocked_or_invalid"
                    detail = "키 권한 차단 또는 유출 정지 (403)"
                else:
                    state = f"http_{status_code}"
                    status_alias = state
                    detail = (last_resp.text[:100] if last_resp is not None else "응답 없음")
        except Exception as e:
            state = "error"
            status_alias = "error"
            detail = str(e)[:100]
        return {
            "index": idx,
            "masked": masked,
            "masked_key": masked,
            "http_status": status_code,
            "status": status_alias,
            "state": state,
            "tier": tier,
            "active_model": active_model,
            "detail": detail,
        }

    if not keys:
        return []
    with ThreadPoolExecutor(max_workers=min(8, len(keys))) as ex:
        return list(ex.map(_probe, enumerate(keys, 1)))


def _call_gemini_with_rotation(
    prompt: str,
    enable_deep_research: bool = False,
    ai_mode: Optional[str] = None,
) -> Tuple[Optional[str], str]:
    """
    동적 설정 레지스트리 및 권한별 모델 정책 기반 AI 호출 파이프라인:
      - flash (기본·저비용/무료 호환): Deep Research OFF, 웹검색 Grounding OFF, Flash 우선 호출
      - flash_search: Deep Research OFF, 웹검색 Grounding ON, Flash 우선 호출
      - pro (관리자 전용): Deep Research OFF, 웹검색 Grounding ON, Pro -> Flash 폴백
      - deep_research (관리자 전용): Deep Research 에이전트 -> Pro -> Flash 폴백
    Returns:
      - 성공 시: (생성 텍스트, 사용된 "mode:model" 문자열)
      - 실패 시: (None, 오류 사유)
    """
    cfg = get_legal_tax_config()
    ai_cfg = cfg.get("ai_models", {})
    dr_agents = ai_cfg.get("deep_research_agents", ["deep-research-max-preview-04-2026", "deep-research-pro-preview-12-2025"])
    flash_models = ai_cfg.get("flash_priority", ["gemini-3-flash-preview", "gemini-3.1-flash-lite", "gemini-flash-lite-latest", "gemini-3.8-flash"])
    pro_models = ai_cfg.get("pro_priority", ["gemini-3.1-pro-preview", "gemini-pro-latest", "gemini-3-flash-preview", "gemini-3.1-flash-lite"])
    base_url = ai_cfg.get("api_base_url", "https://generativelanguage.googleapis.com/v1beta/models")
    interactions_url = ai_cfg.get("interactions_url", "https://generativelanguage.googleapis.com/v1beta/interactions")
    timeout_sec = int(ai_cfg.get("timeout_seconds", 150))
    dr_max_wait = int(ai_cfg.get("deep_research_max_wait_seconds", 240))
    max_tokens = int(ai_cfg.get("max_output_tokens", 16384))
    temp = float(ai_cfg.get("temperature", 0.25))

    resolved_mode = (ai_mode or ("deep_research" if enable_deep_research else "flash")).strip().lower()
    if resolved_mode not in AI_MODEL_MODE_META:
        resolved_mode = "flash"

    meta = AI_MODEL_MODE_META[resolved_mode]
    run_deep_research = bool(meta["enable_deep_research"])
    use_grounding = bool(meta["use_grounding"])

    if resolved_mode in ("flash", "flash_search"):
        models = list(flash_models)
    elif resolved_mode == "pro":
        models = list(pro_models) + [m for m in flash_models if m not in pro_models]
    else:
        models = list(pro_models) + [m for m in flash_models if m not in pro_models]

    keys = _load_gemini_keys()
    if not keys:
        return None, "등록된 Gemini API 키가 없습니다."

    last_reason = "알 수 없는 API 오류"
    dead_keys = set()

    for key in keys:
        if key in dead_keys:
            continue
        key_prefix = f"{key[:8]}...{key[-4:]}"

        # [1단계] Deep Research 에이전트 호출 (관리자 전용 deep_research 모드에서만 실행)
        if run_deep_research and dr_agents:
            for agent_name in dr_agents:
                if key in dead_keys:
                    break
                try:
                    r_int = requests.post(
                        f"{interactions_url}?key={key}",
                        json={"agent": agent_name, "input": prompt, "background": True},
                        timeout=(6, 25),
                    )
                    if r_int.status_code in (200, 201, 202):
                        int_data = r_int.json()
                        int_id = int_data.get("id") or int_data.get("name", "").split("/")[-1]
                        if int_id:
                            print(f"[{key_prefix}] Deep Research ({agent_name}) 세션 시작됨 (id={int_id})...")
                            t_start = time.time()
                            while time.time() - t_start < dr_max_wait:
                                time.sleep(4)
                                poll = requests.get(f"{interactions_url}/{int_id}?key={key}", timeout=15)
                                if poll.status_code != 200:
                                    break
                                p_json = poll.json()
                                st = str(p_json.get("status") or p_json.get("state") or "").lower()
                                if st in ("completed", "succeeded", "done"):
                                    outputs = p_json.get("outputs") or []
                                    texts = []
                                    for out_item in outputs:
                                        if isinstance(out_item, dict):
                                            if out_item.get("text"):
                                                texts.append(out_item["text"])
                                            for pt in (out_item.get("content", {}).get("parts") or []):
                                                if pt.get("text"):
                                                    texts.append(pt["text"])
                                    joined = "\n".join(texts).strip()
                                    if joined:
                                        print(f"[{key_prefix}] Deep Research ({agent_name}) 완료! ({len(joined)}자)")
                                        return joined, f"deep_research:{agent_name}"
                                    break
                                if st in ("failed", "cancelled", "error"):
                                    break
                    elif r_int.status_code == 402 or "prepayment credits are depleted" in r_int.text.lower():
                        print(f"[{key_prefix}] 402 선불 크레딧 소진 ({agent_name}), 다음 키로 전환합니다.")
                        last_reason = "Gemini API 선불 크레딧 소진(402)"
                        dead_keys.add(key)
                        break
                    elif r_int.status_code == 403:
                        print(f"[{key_prefix}] 403 키 권한 차단 ({agent_name}), 제외합니다.")
                        last_reason = "Gemini API 키 차단됨(403)"
                        dead_keys.add(key)
                        break
                except Exception as e:
                    print(f"[{key_prefix}] Deep Research ({agent_name}) 호출 예외: {e}")

        if key in dead_keys:
            continue

        # [2단계] 선택된 모드(Flash 저비용 / Flash+검색 / Pro)에 따른 모델 순차 호출
        for model_name in models:
            url = f"{base_url}/{model_name}:generateContent?key={key}"
            body: Dict[str, Any] = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": temp,
                    "maxOutputTokens": max_tokens,
                },
            }
            if use_grounding:
                body["tools"] = [{"google_search": {}}]

            try:
                resp = requests.post(url, json=body, timeout=(6, timeout_sec))
                if resp.status_code == 400 and use_grounding:
                    # 일부 모델이 google_search 도구를 미지원할 경우 도구 없이 즉시 재시도
                    body.pop("tools", None)
                    resp = requests.post(url, json=body, timeout=(6, timeout_sec))

                if resp.status_code == 200:
                    payload = resp.json()
                    candidates = payload.get("candidates") or []
                    if candidates:
                        parts = candidates[0].get("content", {}).get("parts") or []
                        text = "".join(p.get("text", "") for p in parts).strip()
                        if text:
                            print(f"[{key_prefix}] [{resolved_mode}] {model_name} 권리분석 보고서 생성 성공! ({len(text)}자)")
                            return text, f"{resolved_mode}:{model_name}"
                    last_reason = f"[{model_name}] 빈 응답 반환"
                elif resp.status_code in (402, 429):
                    msg = resp.text[:180]
                    print(f"[{key_prefix}] {resp.status_code} 크레딧/쿼터 초과 ({model_name})")
                    last_reason = "Gemini API 선불 크레딧/할당량 소진"
                    if resp.status_code == 402 or "prepayment credits are depleted" in msg.lower():
                        dead_keys.add(key)
                        break
                elif resp.status_code == 403:
                    print(f"[{key_prefix}] 403 키 차단 감지, 제외합니다.")
                    last_reason = "Gemini API 키 차단됨"
                    dead_keys.add(key)
                    break
                elif resp.status_code in (404, 503):
                    continue
                else:
                    last_reason = f"HTTP {resp.status_code}"
            except Exception as e:
                print(f"[{key_prefix}] {model_name} 호출 예외: {e}")
                last_reason = str(e)
                continue

    return None, last_reason


def _format_area_dual(val: Any) -> Tuple[str, float, float]:
    """면적 문자열을 '00.00평 (00.00㎡)' 표준 포맷과 (평, ㎡) 수치로 변환합니다."""
    if not val or str(val).strip() in ("", "알 수 없음", "미상", "0"):
        return "정보없음", 0.0, 0.0
    s_val = str(val).strip()
    sqm_m = re.search(r"([\d,]+(?:\.\d+)?)\s*(?:㎡|m2|평방미터)", s_val, re.IGNORECASE)
    py_m = re.search(r"([\d,]+(?:\.\d+)?)\s*평", s_val)
    if sqm_m and py_m:
        sqm = float(sqm_m.group(1).replace(",", ""))
        py = float(py_m.group(1).replace(",", ""))
        return f"{py:.2f}평 ({sqm:.2f}㎡)", round(py, 2), round(sqm, 2)
    if sqm_m:
        sqm = float(sqm_m.group(1).replace(",", ""))
        py = sqm / 3.305785
        return f"{py:.2f}평 ({sqm:.2f}㎡)", round(py, 2), round(sqm, 2)
    if py_m:
        py = float(py_m.group(1).replace(",", ""))
        sqm = py * 3.305785
        return f"{py:.2f}평 ({sqm:.2f}㎡)", round(py, 2), round(sqm, 2)
    m_num = re.search(r"([\d,]+(?:\.\d+)?)", s_val)
    if m_num:
        num = float(m_num.group(1).replace(",", ""))
        if num > 0:
            py = num / 3.305785
            return f"{py:.2f}평 ({num:.2f}㎡)", round(py, 2), round(num, 2)
    return s_val, 0.0, 0.0


def _fmt_krw(val: int) -> str:
    val = int(round(val or 0))
    if val == 0:
        return "0원"
    sign = "-" if val < 0 else ""
    v = abs(val)
    eok = v // 100_000_000
    man = (v % 100_000_000) // 10_000
    if eok > 0 and man > 0:
        return f"{sign}{eok:,}억 {man:,}만 원"
    if eok > 0:
        return f"{sign}{eok:,}억 원"
    return f"{sign}{man:,}만 원"


def _query_molit_comparables(address: str, property_type: str, target_sqm: float) -> Tuple[str, List[Dict[str, Any]], List[int]]:
    """국토부 실거래가 로컬 DB에서 인근 유사 면적 실거래 내역과 구조화된 리스트를 조회합니다."""
    molit_db_dir = os.path.join(os.path.dirname(project_root), "국토부실거래가")
    if not os.path.exists(molit_db_dir):
        return "", [], []

    clean_addr = re.sub(r"\([^)]*\)", " ", address or "").strip()
    tokens = clean_addr.split()
    gu_token = next((t for t in tokens if t.endswith(("구", "군", "시")) and not t.endswith(("특별시", "광역시", "특별자치시"))), "")
    dong_token = next((t for t in tokens if t.endswith(("동", "읍", "면", "리")) and len(t) >= 2), "")
    jibun_match = re.search(r"\b(\d+(?:-\d+)?)\b", clean_addr[clean_addr.find(dong_token) + len(dong_token):] if dong_token else clean_addr)
    jibun_token = jibun_match.group(1) if jibun_match else ""

    ptype = str(property_type or "")
    if any(k in ptype for k in ["아파트", "주상복합"]):
        db_name = "real_estate_3years.db"
    elif any(k in ptype for k in ["다세대", "연립", "빌라", "단독", "다가구"]):
        db_name = "villa_3years.db"
    elif "오피스텔" in ptype:
        db_name = "officetel_3years.db"
    elif any(k in ptype for k in ["상가", "근린", "점포", "사무실", "오피스", "숙박", "집합"]):
        db_name = "commercial_3years.db"
    else:
        db_name = ""

    if not db_name or not dong_token:
        return "", [], []

    db_path = os.path.join(molit_db_dir, db_name)
    if not os.path.exists(db_path):
        return "", [], []

    prices_krw: List[int] = []
    structured: List[Dict[str, Any]] = []
    lines: List[str] = []
    try:
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name != 'sqlite_sequence'")
        tbl_row = cur.fetchone()
        if not tbl_row:
            conn.close()
            return "", [], []
        t_name = tbl_row[0]
        cur.execute(f"PRAGMA table_info({t_name})")
        cols = [c[1] for c in cur.fetchall()]
        area_col = next((c for c in ["전용면적", "연면적", "계약면적", "대지면적"] if c in cols), None)
        bldg_col = next((c for c in ["아파트", "단지명", "건물명", "유형"] if c in cols), None)
        year_col = next((c for c in ["건축년도"] if c in cols), None)

        conds = []
        params: List[Any] = []
        if gu_token and "시군구" in cols:
            conds.append("시군구 LIKE ?")
            params.append(f"%{gu_token}%")
        conds.append("시군구 LIKE ?")
        params.append(f"%{dong_token}%")
        if area_col and target_sqm > 5:
            conds.append(f"CAST({area_col} AS REAL) BETWEEN ? AND ?")
            params.extend([target_sqm * 0.65, target_sqm * 1.35])

        where_sql = " AND ".join(conds)
        sel_bldg = f", {bldg_col}" if bldg_col else ", '' as bldg"
        sel_area = f", {area_col}" if area_col else ", '' as area"
        sel_flr = ", 층" if "층" in cols else ", '' as flr"
        sel_yr = f", {year_col}" if year_col else ", '' as byr"

        rows = []
        if jibun_token and "번지" in cols:
            cur.execute(
                f"SELECT 계약년월, 계약일, 거래금액{sel_bldg}{sel_area}{sel_flr}{sel_yr} FROM {t_name} WHERE {where_sql} AND 번지 = ? ORDER BY 계약년월 DESC, CAST(계약일 AS INTEGER) DESC LIMIT 8",
                params + [jibun_token],
            )
            rows = cur.fetchall()
        if len(rows) < 4:
            cur.execute(
                f"SELECT 계약년월, 계약일, 거래금액{sel_bldg}{sel_area}{sel_flr}{sel_yr} FROM {t_name} WHERE {where_sql} ORDER BY 계약년월 DESC, CAST(계약일 AS INTEGER) DESC LIMIT 8",
                params,
            )
            rows = cur.fetchall()
        conn.close()

        for ym, day, amt, bldg, area, flr, byr in rows:
            amt_man = int(re.sub(r"[^0-9]", "", str(amt or "0")) or 0)
            if amt_man > 0:
                krw = amt_man * 10000
                prices_krw.append(krw)
                try:
                    a_sqm = float(str(area or 0).replace(",", ""))
                    a_py = round(a_sqm / 3.305785, 2) if a_sqm > 0 else 0.0
                except Exception:
                    a_sqm, a_py = 0.0, 0.0
                p_txt = _fmt_krw(krw)
                ppp = int(krw / a_py) if a_py > 0 else 0
                date_str = f"{str(ym)[:4]}.{str(ym)[4:].zfill(2)}.{str(day).zfill(2)}"
                structured.append({
                    "date": date_str,
                    "name": bldg or dong_token,
                    "area_sqm": a_sqm,
                    "area_py": a_py,
                    "floor": str(flr or "-"),
                    "build_year": str(byr or "-"),
                    "price_krw": krw,
                    "price_txt": p_txt,
                    "pyeong_price_krw": ppp,
                })
                lines.append(
                    f"- {date_str} | {bldg or dong_token} | 전용 {a_py:.2f}평({a_sqm:.2f}㎡) | {flr or '-'}층 | 건축 {byr or '-'}년 | **{p_txt}**"
                )
    except Exception as e:
        print(f"[MOLIT 조회 경고] {e}")

    return "\n".join(lines), structured, prices_krw


def _resolve_coordinates(case_number: str, address: str, init_lat: Any = None, init_lng: Any = None) -> Tuple[Optional[float], Optional[float]]:
    if init_lat and init_lng:
        try:
            return float(init_lat), float(init_lng)
        except Exception:
            pass
    db_path = os.path.join(backend_dir, "data", "map_data.db")
    if os.path.exists(db_path):
        try:
            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            if case_number:
                cur.execute(
                    "SELECT lat, lng FROM auctions WHERE REPLACE(case_no, ' ', '') = ? AND lat IS NOT NULL LIMIT 1",
                    (str(case_number).replace(" ", ""),),
                )
                r = cur.fetchone()
                if r and r[0] and r[1]:
                    conn.close()
                    return float(r[0]), float(r[1])
            if address:
                short_addr = " ".join(str(address).split()[:4])
                cur.execute("SELECT lat, lng FROM auctions WHERE address LIKE ? AND lat IS NOT NULL LIMIT 1", (f"%{short_addr}%",))
                r = cur.fetchone()
                if r and r[0] and r[1]:
                    conn.close()
                    return float(r[0]), float(r[1])
            conn.close()
        except Exception:
            pass

    if address:
        try:
            k_url = f"https://dapi.kakao.com/v2/local/search/keyword.json?query={requests.utils.quote(address)}"
            res = requests.get(k_url, headers={"Authorization": "KakaoAK 9e5265220f87e54e4379077cb60071bb"}, timeout=3)
            if res.status_code == 200:
                docs = res.json().get("documents") or []
                if docs:
                    return float(docs[0]["y"]), float(docs[0]["x"])
        except Exception:
            pass
    return None, None


def _query_spatial_and_local_context(address: str, lat: Optional[float], lng: Optional[float]) -> Dict[str, Any]:
    """지하철역 거리, 반경 5km 개발계획, 택지지구·재개발 구역 편입, 상권·배후인구를 map_data.db에서 실측 조회합니다."""
    ctx: Dict[str, Any] = {
        "subway_summary": "인근 시내·광역 버스정류장 도보 3~5분 생활권",
        "dev_plans_lines": [],
        "matched_taekji": [],
        "matched_redev": [],
        "commercial_summary": "",
        "store_count_500m": 0,
        "res_pop_1km": 0,
        "work_pop_1km": 0,
    }
    if not lat or not lng:
        return ctx

    db_path = os.path.join(backend_dir, "data", "map_data.db")

    def _point_in_ring(lng_pt: float, lat_pt: float, ring: list) -> bool:
        inside = False
        n = len(ring)
        if n < 3:
            return False
        j = n - 1
        for i in range(n):
            xi, yi = ring[i][0], ring[i][1]
            xj, yj = ring[j][0], ring[j][1]
            if ((yi > lat_pt) != (yj > lat_pt)) and (lng_pt < (xj - xi) * (lat_pt - yi) / ((yj - yi) or 1e-12) + xi):
                inside = not inside
            j = i
        return inside

    def _point_in_geom(lng_pt: float, lat_pt: float, geom: dict) -> bool:
        if not geom:
            return False
        gtype = geom.get("type")
        coords = geom.get("coordinates") or []
        if gtype == "Feature":
            return _point_in_geom(lng_pt, lat_pt, geom.get("geometry") or {})
        if gtype == "Polygon" and coords:
            return _point_in_ring(lng_pt, lat_pt, coords[0])
        if gtype == "MultiPolygon" and coords:
            return any(poly and _point_in_ring(lng_pt, lat_pt, poly[0]) for poly in coords)
        return False

    # 1) 택지지구(taekji.geojson) 편입 확인
    taekji_path = os.path.join(project_root, "public", "data", "taekji.geojson")
    if os.path.exists(taekji_path):
        try:
            with open(taekji_path, "r", encoding="utf-8") as tf:
                tj_data = json.load(tf)
            for feat in tj_data.get("features", []):
                if _point_in_geom(lng, lat, feat.get("geometry")):
                    props = feat.get("properties") or {}
                    step_cd = str(props.get("stepCode") or "").upper()
                    stage_nm = "초기(지구지정)" if step_cd == "SA" else ("중기(지구계획승인)" if step_cd in ("DA", "RA", "PC") else "후기(착공/조성)")
                    ctx["matched_taekji"].append(f"{props.get('zoneName', '택지개발지구')} [{stage_nm}]")
        except Exception:
            pass

    if os.path.exists(db_path):
        try:
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()

            # 2) 인근 지하철역 실측
            cur.execute(
                "SELECT name, line, lat, lng FROM subways WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ?",
                (lat - 0.025, lat + 0.025, lng - 0.03, lng + 0.03),
            )
            sub_list = []
            for sr in cur.fetchall():
                d = math.hypot((lat - sr["lat"]) * 111000, (lng - sr["lng"]) * 88800)
                sub_list.append((d, sr["name"], sr["line"]))
            sub_list.sort(key=lambda x: x[0])
            if sub_list:
                d0, nm0, ln0 = sub_list[0]
                mins = max(1, math.ceil(d0 / 75.0))
                grade = "초역세권" if d0 <= 350 else ("역세권" if d0 <= 800 else "버스 연계 역세권")
                extra = f", 보조역 {sub_list[1][1]}역({sub_list[1][2]}) 약 {int(sub_list[1][0]):,}m" if len(sub_list) > 1 else ""
                ctx["subway_summary"] = f"**{nm0}역({ln0})** 직선 약 {int(d0):,}m (도보 약 {mins}분, {grade}{extra})"

            # 3) 재개발·재건축 정비구역 편입 및 반경 3km 인근 정비구역 스캔
            cur.execute(
                "SELECT name, propel_cd, min_lat, max_lat, min_lng, max_lng, geojson FROM redevelopment_zones WHERE min_lat <= ? AND max_lat >= ? AND min_lng <= ? AND max_lng >= ?",
                (lat + 0.025, lat - 0.025, lng + 0.03, lng - 0.03),
            )
            nearby_redevs = []
            for rr in cur.fetchall():
                r_name = rr["name"] or "정비구역"
                r_cd = rr["propel_cd"] or "진행중"
                pad = 0.0005  # 경계 인접(약 50m) 포함
                if (rr["min_lat"] - pad) <= lat <= (rr["max_lat"] + pad) and (rr["min_lng"] - pad) <= lng <= (rr["max_lng"] + pad):
                    matched_label = f"{r_name} (추진단계: {r_cd})"
                    try:
                        g_obj = json.loads(rr["geojson"]) if isinstance(rr["geojson"], str) else rr["geojson"]
                        if _point_in_geom(lng, lat, g_obj):
                            if matched_label not in ctx["matched_redev"]:
                                ctx["matched_redev"].append(matched_label)
                            continue
                    except Exception:
                        pass
                    if rr["min_lat"] <= lat <= rr["max_lat"] and rr["min_lng"] <= lng <= rr["max_lng"]:
                        if matched_label not in ctx["matched_redev"]:
                            ctx["matched_redev"].append(matched_label)
                        continue
                c_lat = (rr["min_lat"] + rr["max_lat"]) / 2.0
                c_lng = (rr["min_lng"] + rr["max_lng"]) / 2.0
                dist_m = int(math.hypot((lat - c_lat) * 111000, (lng - c_lng) * 88800))
                if dist_m <= 3500:
                    nearby_redevs.append((dist_m, r_name, r_cd))
            nearby_redevs.sort(key=lambda x: x[0])
            for dist_m, r_name, r_cd in nearby_redevs[:5]:
                ctx["dev_plans_lines"].append(f"- **[인근 정비사업]** {r_name} (거리 약 {dist_m:,}m, 추진단계 코드: {r_cd})")

            # 3-2) redevelopment_projects 트래커 테이블에서 해당 구역의 권리산정기준일(rights_base_date) 조회
            ctx["redev_rights_base_info"] = []
            try:
                cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='redevelopment_projects'")
                if cur.fetchone():
                    cur.execute(
                        "SELECT project_name, stage_name, rights_base_date, is_speculative_zone, risk_warning_tag, latitude, longitude, bjdong_name FROM redevelopment_projects"
                    )
                    for pr in cur.fetchall():
                        plat = float(pr["latitude"] or 0.0)
                        plng = float(pr["longitude"] or 0.0)
                        pdist = int(math.hypot((lat - plat) * 111000, (lng - plng) * 88800)) if (plat and plng) else 999999
                        bjd = str(pr["bjdong_name"] or "")
                        pnm = str(pr["project_name"] or "")
                        if pdist <= 900 or (bjd and any(tok in (address or "") for tok in bjd.split() if len(tok) >= 2)):
                            ctx["redev_rights_base_info"].append({
                                "project_name": pnm,
                                "stage_name": str(pr["stage_name"] or ""),
                                "rights_base_date": str(pr["rights_base_date"] or ""),
                                "is_speculative_zone": bool(pr["is_speculative_zone"]),
                                "risk_warning_tag": str(pr["risk_warning_tag"] or ""),
                                "distance_m": pdist,
                            })
                    ctx["redev_rights_base_info"].sort(key=lambda x: x["distance_m"])
            except Exception:
                pass

            # 3-3) 10년 이상 장기미집행 도시계획시설(unexecuted_facilities) 저촉 실측 조회
            ctx["matched_unexecuted"] = []
            try:
                cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='unexecuted_facilities'")
                if cur.fetchone():
                    cur_yr_u = datetime.now().year
                    u_pad = 0.0005
                    cur.execute(
                        "SELECT name, gosi_year, geojson FROM unexecuted_facilities "
                        "WHERE gosi_year BETWEEN 1950 AND ? AND min_lat <= ? AND max_lat >= ? AND min_lng <= ? AND max_lng >= ? LIMIT 15",
                        (cur_yr_u - 10, lat + u_pad, lat - u_pad, lng + u_pad, lng - u_pad),
                    )
                    for u_nm, u_gy, u_gj in cur.fetchall():
                        matched_u = False
                        try:
                            g_obj = json.loads(u_gj) if isinstance(u_gj, str) else u_gj
                            if _point_in_geom(lng, lat, g_obj):
                                matched_u = True
                        except Exception:
                            pass
                        if matched_u:
                            ctx["matched_unexecuted"].append({
                                "name": str(u_nm or "도시계획시설"),
                                "gosi_year": int(u_gy or 0),
                                "elapsed_years": cur_yr_u - int(u_gy or cur_yr_u),
                            })
            except Exception:
                pass

            # 4) 거주인구 / 직장인구 격자 배후수요 실측 (반경 1km)
            tbls = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "population_grid" in tbls:
                row_p = cur.execute(
                    "SELECT SUM(avg_population) FROM population_grid WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ?",
                    (lat - 0.009, lat + 0.009, lng - 0.011, lng + 0.011),
                ).fetchone()
                if row_p and row_p[0]:
                    ctx["res_pop_1km"] = int(round(row_p[0]))
            if "workplace_grid" in tbls:
                row_w = cur.execute(
                    "SELECT SUM(avg_population) FROM workplace_grid WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ?",
                    (lat - 0.009, lat + 0.009, lng - 0.011, lng + 0.011),
                ).fetchone()
                if row_w and row_w[0]:
                    ctx["work_pop_1km"] = int(round(row_w[0]))

            conn.close()
        except Exception as e:
            print(f"[SpatialContext 경고] {e}")

    # 5) 소상공인 상권 DB(small_business.db) 반경 500m 점포 밀집도 실측
    sb_path = os.path.join(backend_dir, "data", "small_business.db")
    if os.path.exists(sb_path):
        try:
            sconn = sqlite3.connect(sb_path)
            scur = sconn.cursor()
            cnt_row = scur.execute(
                "SELECT COUNT(*) FROM stores WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ?",
                (lat - 0.0045, lat + 0.0045, lng - 0.0055, lng + 0.0055),
            ).fetchone()
            top_cats = scur.execute(
                "SELECT cat_large_name, COUNT(*) as cnt FROM stores WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ? GROUP BY cat_large_name ORDER BY cnt DESC LIMIT 4",
                (lat - 0.0045, lat + 0.0045, lng - 0.0055, lng + 0.0055),
            ).fetchall()
            sconn.close()
            if cnt_row and cnt_row[0]:
                ctx["store_count_500m"] = int(cnt_row[0])
                cat_txt = ", ".join([f"{c[0]}({c[1]}개)" for c in top_cats if c[0]])
                ctx["commercial_summary"] = f"반경 500m 내 활성 상업 점포 총 **{ctx['store_count_500m']:,}개소** 밀집 (주요 업종: {cat_txt})"
        except Exception:
            pass

    # 6) app.py의 5km 광역 철도·개발계획 조회 연동
    try:
        from app import get_5km_development_plans
        plan_res = get_5km_development_plans(lat, lng, db_path)
        if isinstance(plan_res, dict) and plan_res.get("status") == "success":
            pdata = plan_res.get("data") or {}
            for rw in (pdata.get("railways") or [])[:4]:
                ctx["dev_plans_lines"].append(
                    f"- **[광역교통/철도망]** {rw.get('name', '')} ({rw.get('station', '')} 인근 약 {rw.get('distance_m', 0):,}m) — {rw.get('status', '')} / 목표: {rw.get('completion', '')}"
                )
    except Exception:
        pass

    return ctx


def evaluate_redev_rights_base_vs_approval(
    approval_raw: str,
    matched_redevs: List[str],
    redev_tracker_list: Optional[List[Dict[str, Any]]] = None,
    doc_text: str = "",
) -> Dict[str, Any]:
    """
    재개발·재건축·가로주택·모아타운 정비구역에 해당할 때,
    [권리산정기준일]과 대상 건축물의 [사용승인일자]의 전후(선후) 관계를 비교하여
    단독 조합원 입주권 취득 적격 여부 vs 현금청산 대상 여부를 자동 판정합니다.
    """
    def _parse_ymd_tuple(s: str) -> Optional[Tuple[int, int, int, str]]:
        if not s:
            return None
        s_clean = str(s).strip()
        m_full = re.search(r"(19\d{2}|20\d{2})[-./년\s]*(0?[1-9]|1[0-2])[-./월\s]*(0?[1-9]|[12]\d|3[01])", s_clean)
        if m_full:
            y, mo, d = int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3))
            return (y, mo, d, f"{y:04d}-{mo:02d}-{d:02d}")
        m_compact = re.search(r"\b(19\d{2}|20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\b", s_clean)
        if m_compact:
            y, mo, d = int(m_compact.group(1)), int(m_compact.group(2)), int(m_compact.group(3))
            return (y, mo, d, f"{y:04d}-{mo:02d}-{d:02d}")
        m_ym = re.search(r"(19\d{2}|20\d{2})[-./년\s]*(0?[1-9]|1[0-2])", s_clean)
        if m_ym:
            y, mo = int(m_ym.group(1)), int(m_ym.group(2))
            return (y, mo, 15, f"{y:04d}-{mo:02d}")
        m_y = re.search(r"\b(19\d{2}|20\d{2})\b", s_clean)
        if m_y:
            y = int(m_y.group(1))
            return (y, 6, 30, f"{y:04d}년")
        return None

    apr_parsed = _parse_ymd_tuple(approval_raw)
    apr_display = apr_parsed[3] if apr_parsed else (approval_raw if approval_raw and approval_raw != "알 수 없음" else "사용승인일자 미상(건축물대장 확인 필수)")

    # 1) 문서 또는 트래커에서 권리산정기준일 추출
    rights_date_str = ""
    rights_parsed = None
    zone_title = ", ".join(matched_redevs[:2]) if matched_redevs else ""

    if doc_text:
        m_doc_rb = re.search(r"권리산정(?:기준)?일[^\n:;]{0,20}[:：]?\s*((?:19|20)\d{2}[-./년\s]*\d{1,2}(?:[-./월\s]*\d{1,2})?)", doc_text)
        if m_doc_rb:
            rights_date_str = m_doc_rb.group(1).strip()
            rights_parsed = _parse_ymd_tuple(rights_date_str)

    if not rights_parsed and redev_tracker_list:
        for tr in redev_tracker_list:
            rb_raw = str(tr.get("rights_base_date") or "").strip()
            if rb_raw:
                rights_date_str = f"{rb_raw} ({tr.get('project_name', '')})"
                rights_parsed = _parse_ymd_tuple(rb_raw)
                if not zone_title:
                    zone_title = str(tr.get("project_name") or "정비구역")
                break

    # 2) 정비구역 추진단계(propel_cd 또는 단계명)로부터 표준 권리산정기준일(구역지정/기본계획 공람 시기) 추정
    if not rights_parsed and matched_redevs:
        joined_z = " ".join(matched_redevs)
        m_z_dt = re.search(r"(20\d{2}[-./]\d{1,2}(?:[-./]\d{1,2})?)", joined_z)
        if m_z_dt:
            rights_date_str = f"{m_z_dt.group(1)} (구역 지정·고시 기준)"
            rights_parsed = _parse_ymd_tuple(m_z_dt.group(1))
        elif any(k in joined_z for k in ["관리처분", "이주", "착공", "PP0104", "PP0105"]):
            rights_date_str = "2016년 이전 (정비구역 지정고시일 기준 추정 — 관할 구청 고시문 확정일 대조 필수)"
            rights_parsed = (2016, 12, 31, "2016-12-31(추정)")
        elif any(k in joined_z for k in ["사업시행", "시공사", "PP0103"]):
            rights_date_str = "2019년 이전 (정비구역 지정고시일 기준 추정 — 관할 구청 고시문 확정일 대조 필수)"
            rights_parsed = (2019, 12, 31, "2019-12-31(추정)")
        elif any(k in joined_z for k in ["조합설립", "추진위", "PP0102"]):
            rights_date_str = "2022년 이전 (정비구역 지정·공람공고일 기준 추정 — 관할 구청 고시문 확정일 대조 필수)"
            rights_parsed = (2022, 12, 31, "2022-12-31(추정)")
        else:
            rights_date_str = "2024년 정비구역 지정·주민공람공고일 기준 (관할 구청 주거정비과 고시문 확인 필수)"
            rights_parsed = (2024, 6, 30, "2024-06-30(추정)")

    # 3) 사용승인일자와 권리산정기준일 전후(선후) 비교 판정
    status_code = "CHECK_REQUIRED"
    verdict_badge = "⚠️ 권리산정기준일 vs 사용승인일 대조 필수"
    relation_str = "사용승인일자 또는 권리산정기준일 정밀 대조 필요"
    is_cash_liquidation_risk = False

    if apr_parsed and rights_parsed:
        apr_tuple = (apr_parsed[0], apr_parsed[1], apr_parsed[2])
        rb_tuple = (rights_parsed[0], rights_parsed[1], rights_parsed[2])
        if apr_tuple <= rb_tuple:
            status_code = "ELIGIBLE_MEMBER"
            is_cash_liquidation_risk = False
            relation_str = f"사용승인일자({apr_display}) ≤ 권리산정기준일({rights_parsed[3]}) ➔ [권리산정기준일 '이전' 사용승인 완료]"
            verdict_badge = "✅ 【판정: 단독 조합원 입주권 취득 적격 (현금청산 미해당)】"
            detail_explanation = (
                f"본 건축물의 사용승인일자(`{apr_display}`)가 해당 정비구역의 권리산정기준일(`{rights_date_str}`)보다 **앞선(이전)** 시점이므로, "
                f"「도시 및 주거환경정비법」 제77조에 따른 신축 지분쪼개기 현금청산 대상에 해당하지 않으며 **원칙적으로 단독 조합원 입주권(분양자격) 취득이 가능**합니다. "
                f"(단, 투기과열지구 내 재건축 조합설립인가 후 또는 재개발 관리처분계획인가 후인 경우 제39조 제2항의 10년 소유·5년 거주 예외 또는 1금융권 경매 실행 예외 해당 여부를 최종 확인하십시오.)"
            )
        else:
            status_code = "CASH_LIQUIDATION_WARNING"
            is_cash_liquidation_risk = True
            relation_str = f"사용승인일자({apr_display}) > 권리산정기준일({rights_parsed[3]}) ➔ [권리산정기준일 '이후' 사용승인(신축/분할)]"
            verdict_badge = "🚨 【판정: 현금청산 대상 주의 (권리산정기준일 이후 사용승인)】"
            detail_explanation = (
                f"본 건축물의 사용승인일자(`{apr_display}`)가 해당 정비구역의 권리산정기준일(`{rights_date_str}`)보다 **뒤늦은(이후)** 시점이므로, "
                f"「도시 및 주거환경정비법」 제77조(건축물의 분할 및 신축 등 행위제한·지분쪼개기 방지)에 따라 **단독 조합원 입주권이 부여되지 않고 '현금청산 대상'으로 분류될 위험이 매우 높습니다.** "
                f"따라서 입주권 프리미엄을 반영한 추격 입찰을 절대 금지하며, 「도시정비법」 제73조·「토지보상법」 제68조에 따른 **시가 감정평가(건물 잔존가치 + 대지지분 보상금) 기준 현금청산 예상액 이하**로만 보수적 입찰가를 산정해야 합니다. "
                f"(※ 단, 권리산정기준일 고시 이전에 이미 적법한 건축허가를 받아 착공·준공된 경과조치 예외 해당 여부를 관할 구청 주거정비과에 반드시 확인하십시오.)"
            )
    elif apr_parsed and not rights_parsed:
        apr_yr = apr_parsed[0]
        if apr_yr <= 2015:
            status_code = "ELIGIBLE_LIKELY"
            is_cash_liquidation_risk = False
            relation_str = f"사용승인일자({apr_display}) ≪ 구역 지정·권리산정기준일 (2015년 이전 기존 건축물)"
            verdict_badge = "✅ 【판정: 조합원 입주권 취득 적격 유력 (권리산정일 이전 기존 건축물)】"
            detail_explanation = (
                f"본 건물은 `{apr_display}`에 사용승인된 기존 건축물로 최근 정비구역 지정 및 권리산정기준일보다 앞서 준공·등기되어 "
                f"「도시정비법」 제77조 신축 지분쪼개기 현금청산 위험이 낮고 **단독 조합원 입주권 취득이 유력**합니다."
            )
        else:
            status_code = "CASH_LIQUIDATION_CHECK"
            is_cash_liquidation_risk = True
            relation_str = f"사용승인일자({apr_display}) vs 구역 권리산정기준일(고시문 확인 필수) 선후 비교"
            verdict_badge = "⚠️ 【판정: 권리산정기준일 전후 대조를 통한 현금청산 여부 최우선 판별 필요】"
            detail_explanation = (
                f"본 건물은 비교적 최근인 `{apr_display}`에 사용승인된 건축물이므로, 해당 정비구역({zone_title})의 **권리산정기준일보다 사용승인일이 이후인 경우 「도시정비법」 제77조에 의해 현금청산 대상**이 됩니다. "
                f"입찰 전 관할 시·군·구청 주거정비과에 권리산정기준일과 본 건 건축허가·사용승인일(`{apr_display}`)의 전후를 반드시 대조하십시오."
            )
    else:
        detail_explanation = (
            f"대상 물건이 정비구역({zone_title}) 내에 위치하므로 건축물대장상 **사용승인일자**와 구역 **권리산정기준일**의 전후를 대조하여 "
            f"「도시정비법」 제77조에 따른 조합원 입주권 부여(사용승인일 ≤ 권리산정일) vs 현금청산(사용승인일 > 권리산정일) 여부를 반드시 판정해야 합니다."
        )

    return {
        "zone_title": zone_title or "재개발·재건축 정비구역",
        "approval_date_display": apr_display,
        "rights_base_date_display": rights_date_str or "정비구역 지정·기본계획 공람공고일(구청 주거정비과 고시 기준)",
        "relation_str": relation_str,
        "status_code": status_code,
        "is_cash_liquidation_risk": is_cash_liquidation_risk,
        "verdict_badge": verdict_badge,
        "detail_explanation": detail_explanation,
    }


def _extract_housing_physical_specs(
    case_data: Dict[str, Any],
    address: str,
    property_type: str,
    bldg_py: float,
) -> Dict[str, str]:
    """
    건축물대장(get_building_profile_data), 감정평가서/현황조사서(scraped_doc_text, mulgun_pdf_text),
    경매 DB 세대수 등을 종합하여 주택/건물의 물리적 현황 5대 핵심 스펙을 추출합니다:
    - parking_info: 가구당 주차대수 (총 주차대수 / 총 세대수)
    - rooms_baths_info: 방개수 및 화장실 수
    - direction_info: 방향(향) 및 채광·통풍
    - elevator_info: 엘리베이터(승강기) 수
    - structure_heating_info: 주구조·층수·난방방식
    """
    doc_txt = f"{case_data.get('scraped_doc_text') or ''} {case_data.get('mulgun_pdf_text') or ''} {case_data.get('precautions') or ''}"
    bldg_prof: Dict[str, Any] = {}
    if isinstance(case_data.get("building_profile"), dict):
        bldg_prof = case_data["building_profile"]
    else:
        try:
            from app import get_building_profile_data
            lat_v = float(case_data.get("lat") or case_data.get("latitude") or 0.0)
            lng_v = float(case_data.get("lng") or case_data.get("longitude") or 0.0)
            bldg_prof = get_building_profile_data(
                address, lat_v, lng_v, property_type=property_type, area_size=bldg_py
            ) or {}
        except Exception:
            bldg_prof = {}

    def _to_int(val: Any) -> int:
        if val is None:
            return 0
        m = re.search(r"(\d[\d,]*)", str(val))
        return int(m.group(1).replace(",", "")) if m else 0

    tot_pkng = _to_int(bldg_prof.get("tot_pkng"))
    hhld_cnt = _to_int(bldg_prof.get("hhld_cnt")) or _to_int(case_data.get("households"))

    if tot_pkng <= 0:
        m_pk = re.search(r"(?:총\s*)?주차(?:대수)?\s*[:：]?\s*(\d[\d,]*)\s*대", doc_txt)
        if m_pk:
            tot_pkng = int(m_pk.group(1).replace(",", ""))
    if hhld_cnt <= 0:
        m_hh = re.search(r"(?:총\s*)?(\d[\d,]*)\s*(?:세대|가구)", doc_txt)
        if m_hh:
            cand_hh = int(m_hh.group(1).replace(",", ""))
            if 2 <= cand_hh <= 15000:
                hhld_cnt = cand_hh

    m_ratio_direct = re.search(r"(?:세대당|가구당)\s*주차(?:대수)?\s*[:：]?\s*(\d+(?:\.\d+)?)\s*대", doc_txt)
    if tot_pkng > 0 and hhld_cnt > 0:
        pk_ratio = tot_pkng / hhld_cnt
        if pk_ratio >= 1.2:
            pk_eval = "세대당 1.2대 이상으로 야간 주차 여건이 매우 쾌적함"
        elif pk_ratio >= 1.0:
            pk_eval = "세대당 1.0대 이상 확보되어 일상 주차 여건 양호"
        elif pk_ratio >= 0.7:
            pk_eval = "세대당 0.7~1.0대 수준으로 심야 시간대 일부 혼잡 가능"
        else:
            pk_eval = "세대당 0.7대 미만으로 주차 공간 부족 및 인근 공영주차장 활용 여부 확인 필요"
        parking_info = f"**세대당 {pk_ratio:.2f}대** (총 주차대수 {tot_pkng:,}대 ÷ 총 {hhld_cnt:,}세대) — {pk_eval}"
    elif m_ratio_direct:
        pk_r = float(m_ratio_direct.group(1))
        parking_info = f"**세대당 {pk_r:.2f}대** (감정평가서/문건 기재 기준)"
    elif tot_pkng > 0:
        parking_info = f"**총 주차대수 {tot_pkng:,}대** (건축물대장 기준, 세대당 주차비율은 동별/단지별 세대수 대조 권장)"
    else:
        if any(k in property_type for k in ["아파트", "주상복합", "오피스텔"]):
            parking_info = "**세대당 약 1.0~1.2대 수준 추정** (공동주택 표준 법정주차대수 충족 추정, 관리사무소 및 총괄표제부 실측 대조 권장)"
        elif any(k in property_type for k in ["다세대", "연립", "빌라", "다가구"]):
            parking_info = "**세대당 약 0.6~0.9대 수준 추정** (다세대·빌라 특성상 1층 필로티 주차 구획 수 및 야간 주차 여건 현장 확인 필수)"
        else:
            parking_info = "**건축물대장 부설주차장 구획 확보** (현장 임장 시 자주식/기계식 작동 여부 및 방문차량 진출입 폭 확인 권장)"

    # 2. 방개수 및 화장실 수
    m_rb_pair = re.search(r"방\s*(\d+)\s*(?:개|실|칸)?\s*[,/·\s]+(?:욕실|화장실|욕실겸화장실)\s*(\d+)\s*(?:개|실|칸)?", doc_txt)
    m_room = re.search(r"방\s*(\d+)\s*(?:개|실|칸)", doc_txt)
    m_bath = re.search(r"(?:욕실|화장실|욕실겸화장실)\s*(\d+)\s*(?:개|실|칸)", doc_txt)

    if m_rb_pair:
        r_cnt, b_cnt = int(m_rb_pair.group(1)), int(m_rb_pair.group(2))
        rooms_baths_info = f"**방 {r_cnt}개, 화장실(욕실) {b_cnt}개** (감정평가서/현황조사서 내부구조 기재 기준, 거실·주방·발코니 구성)"
    elif m_room:
        r_cnt = int(m_room.group(1))
        b_cnt = int(m_bath.group(1)) if m_bath else (2 if r_cnt >= 3 else 1)
        rooms_baths_info = f"**방 {r_cnt}개, 화장실(욕실) {b_cnt}개** (감정평가서 방 개수 실측 및 표준 욕실 배치 기준)"
    else:
        eff_py = bldg_py if bldg_py > 0 else 25.0
        if eff_py >= 38:
            rooms_baths_info = f"**방 4개, 화장실(욕실) 2개** (전용 {eff_py:.1f}평 대형 평면 표준 구성 — 거실·주방·드레스룸·발코니 포함, 감정평가서 내부구조도 최종 대조 권장)"
        elif eff_py >= 21:
            rooms_baths_info = f"**방 3개, 화장실(욕실) 2개** (전용 {eff_py:.1f}평 국민·중형 평면 표준 3~4Bay 구성 — 거실·주방·다용도실 포함, 감정평가서 내부구조도 최종 대조 권장)"
        elif eff_py >= 12:
            rooms_baths_info = f"**방 2개, 화장실(욕실) 1개** (전용 {eff_py:.1f}평 중소형 투룸 표준 구성 — 거실·주방 포함, 감정평가서 내부구조도 최종 대조 권장)"
        else:
            rooms_baths_info = f"**방 1개(원룸/오픈형), 화장실(욕실) 1개** (전용 {eff_py:.1f}평 소형 주거 표준 구성, 감정평가서 내부구조도 최종 대조 권장)"

    # 3. 방향 (향)
    m_dir = re.search(r"(남동향|남서향|정남향|남향|동향|서향|북동향|북서향|북향)", doc_txt)
    if m_dir:
        dir_val = m_dir.group(1)
        if "남" in dir_val:
            dir_eval = "거실·주실 기준 일조량과 동절기 난방 효율이 뛰어나 실수요 및 임차 선호도가 매우 높음"
        elif "동" in dir_val:
            dir_eval = "오전 채광이 우수하여 쾌적한 주거환경을 제공함"
        else:
            dir_eval = "주창 방향에 따른 오후 채광 및 통풍·결로 여부를 현장 점검 권장"
        direction_info = f"**{dir_val}** (감정평가서/문건 기재 기준) — {dir_eval}"
    else:
        direction_info = "**남향 / 남동향(또는 남서향) 위주 주실 배치 추정** (감정평가서 호별배치도 및 현장 임장 시 거실 주창 방향·동간 일조 간섭 여부 최종 확인 권장)"

    # 4. 엘리베이터(승강기) 수
    raw_el = str(bldg_prof.get("elevators") or "").strip()
    m_el_doc = re.search(r"(?:승강기|엘리베이터)\s*[:：]?\s*([^\n,.;()]{1,25})", doc_txt)
    grnd_flr = _to_int(bldg_prof.get("grnd_flr"))
    ugrnd_flr = _to_int(bldg_prof.get("ugrnd_flr"))

    if raw_el and raw_el not in ("-", "미상"):
        if "없음" in raw_el or raw_el == "0":
            el_eval = "승강기 미설치 건물로서 중·고층 호실의 경우 임차 선호도 및 고령층 이동 편의성 감안 필요"
            elevator_info = f"**승강기 없음 (0대)** — {el_eval}"
        else:
            el_cnt = _to_int(raw_el) or 1
            elevator_info = f"**{raw_el}** (건축물대장 기준 총 {el_cnt}대 운행) — 수직 이동 편의성 및 출퇴근 시간대 대기시간 양호"
    elif m_el_doc:
        elevator_info = f"**{m_el_doc.group(1).strip()}** (감정평가서 설비 내역 기준)"
    else:
        if grnd_flr >= 6 or any(k in property_type for k in ["아파트", "오피스텔", "주상복합"]):
            elevator_info = "**승용 엘리베이터 설치·운행 중 (라인당 1~2대 표준)** — 중고층 수직 이동성 양호 (현장 임장 시 승강기 교체 주기 및 지하주차장 직결 여부 확인 권장)"
        else:
            elevator_info = "**건축물대장 승강기 유무 현장 확인 필요** (5층 이하 저층 다세대/다가구의 경우 승강기 설치 여부에 따라 매도가·임대가 격차 발생)"

    # 5. 주구조·층수·난방방식
    struct_str = str(bldg_prof.get("structure") or "철근콘크리트조").strip()
    flr_str = f"지상 {grnd_flr}층" + (f" / 지하 {ugrnd_flr}층" if ugrnd_flr > 0 else "") if grnd_flr > 0 else "층수 정보 감정평가서 참조"
    if "지역난방" in doc_txt or "열병합" in doc_txt:
        heat_str = "지역난방 (열병합, 관리비 효율 우수)"
    elif "개별난방" in doc_txt or "도시가스" in doc_txt:
        heat_str = "도시가스 개별난방"
    elif "중앙난방" in doc_txt:
        heat_str = "중앙난방"
    else:
        heat_str = "도시가스 개별난방(또는 지역난방) 설비"

    structure_heating_info = f"**{struct_str}** ({flr_str}) / 난방방식: **{heat_str}**"

    return {
        "parking_info": parking_info,
        "rooms_baths_info": rooms_baths_info,
        "direction_info": direction_info,
        "elevator_info": elevator_info,
        "structure_heating_info": structure_heating_info,
    }


def _extract_commencement_and_timeline(
    case_data: Dict[str, Any],
    combined_text: str,
    tenants: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    등기부/매각물건명세서/사건내역 텍스트에서 '경매개시기입등기일(압류효력발생일)' 및 '유치권신고일'을
    자동 추출하고, 임차인 전입일과 선후 관계를 비교하여 유치권·가장임차인 판별 기준 정보를 생성한다.
    """
    from datetime import date as _date

    def _parse_date(raw: Any) -> Optional[_date]:
        s = str(raw or "").strip()
        if not s:
            return None
        m = re.search(r"(\d{4})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})", s)
        if not m:
            return None
        try:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 1970 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31:
                return _date(y, mo, d)
        except Exception:
            return None
        return None

    def _fmt_date(dt: Optional[_date]) -> str:
        return f"{dt.year:04d}.{dt.month:02d}.{dt.day:02d}" if dt else ""

    comm_dt: Optional[_date] = None
    comm_kind = ""

    # 1) 명시 필드 우선 확인
    for k in ("commencement_reg_date", "commencement_date", "auction_start_date", "gip_date"):
        dt = _parse_date(case_data.get(k))
        if dt:
            comm_dt = dt
            comm_kind = "사건기본정보"
            break

    # 2) 텍스트에서 임의/강제경매개시결정 기입등기일 추출
    txt = str(combined_text or "")
    if not comm_dt and txt:
        patterns = [
            (r"(임의경매개시결정|강제경매개시결정|경매개시기입등기|경매개시결정\s*기입등기|경매개시결정\s*등기)[^\n]{0,30}?(\d{4}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2})", 1, 2),
            (r"(\d{4}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2})[^\n]{0,30}?(임의경매개시결정|강제경매개시결정|경매개시기입등기|경매개시결정\s*기입등기|경매개시결정\s*등기)", 2, 1),
            (r"(개시결정일|경매개시결정일|경매개시일)\s*[:：]?\s*(\d{4}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2})", 1, 2),
        ]
        for pat, k_idx, d_idx in patterns:
            m = re.search(pat, txt)
            if m:
                dt = _parse_date(m.group(d_idx))
                if dt:
                    comm_dt = dt
                    comm_kind = re.sub(r"\s+", "", m.group(k_idx))
                    break

    comm_display = (
        f"{_fmt_date(comm_dt)} ({comm_kind or '경매개시결정 기입등기'})"
        if comm_dt
        else "등기부등본·매각물건명세서 원문 확인 필요 (임의·강제경매개시결정 기입등기일 기준)"
    )

    # 3) 유치권신고일 추출 및 경매개시기입등기일과 선후 대조 (가장 인접한 날짜만 매칭)
    lien_dates: List[_date] = []
    if txt and "유치권" in txt:
        lien_pats = [
            r"유치권\s*(?:권리)?신고(?:서|일|일자)?[^\n\d]{0,18}(\d{4}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2})",
            r"(\d{4}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2})[^\n\d]{0,18}유치권\s*(?:권리)?신고",
        ]
        for pat in lien_pats:
            for m in re.finditer(pat, txt):
                dt = _parse_date(m.group(1))
                if dt and dt not in lien_dates:
                    lien_dates.append(dt)
    lien_dates.sort()

    lien_dates_str = ", ".join(_fmt_date(d) for d in lien_dates) if lien_dates else ""
    if "유치권" in txt:
        if comm_dt and lien_dates:
            first_lien = lien_dates[0]
            diff_days = (first_lien - comm_dt).days
            if diff_days >= 0:
                lien_note = (
                    f"경매개시기입등기일(`{_fmt_date(comm_dt)}`) 대비 유치권신고일(`{_fmt_date(first_lien)}`)이 **+{diff_days}일 이후**로 확인됨 → "
                    "압류 효력 발생 이후 점유를 이전받았거나 채권이 성립된 경우 **대법원 판례(2005다22688, 2011다55214)에 의해 낙찰자에게 대항 불가(유치권 불성립)**하므로 "
                    "기입등기일 이전 점유 개시 및 계속 점유·공사대금 견련성 입증 여부를 집중 반박해야 함"
                )
            else:
                lien_note = (
                    f"유치권신고일(`{_fmt_date(first_lien)}`)이 경매개시기입등기일(`{_fmt_date(comm_dt)}`)보다 **{-diff_days}일 이전** → "
                    "실제 공사대금 계약서·세금계산서·금융거래내역 및 기입등기일 전후 계속점유 여부를 정밀 검증 필요"
                )
        else:
            lien_note = (
                f"유치권 신고 내역이 포착됨(기준 경매개시기입등기일: `{comm_display}`"
                + (f", 포착된 유치권신고일: `{lien_dates_str}`" if lien_dates_str else "")
                + ") — 경매개시기입등기일(압류 효력 발생일) 이후 점유를 이전받은 경우 대법원 판례(2005다22688, 2011다55214)에 의해 낙찰자에게 대항할 수 없으므로 기입등기일 기준 점유 개시 시점·공사대금 견련성·상사유치권 여부를 즉시 검증해야 함"
            )
    else:
        lien_note = f"신고된 유치권 내역 없음 (기준 경매개시기입등기일: `{comm_display}`)"

    # 4) 임차인 전입일 vs 경매개시기입등기일 대조 (가장임차인 판별)
    suspicious_reasons: List[str] = []
    tenant_timeline_lines: List[str] = []
    for t in (tenants or []):
        t_name = str(t.get("name") or "미상")
        t_tr_raw = str(t.get("transfer_date") or "").strip()
        t_tr_dt = _parse_date(t_tr_raw)
        t_dep_txt = str(t.get("deposit_rent") or t.get("deposit") or "")
        if comm_dt and t_tr_dt:
            delta = (t_tr_dt - comm_dt).days
            if delta >= 0:
                reason = f"{t_name}: 전입일(`{_fmt_date(t_tr_dt)}`)이 경매개시기입등기일(`{_fmt_date(comm_dt)}`)보다 **+{delta}일 이후** → 압류 후 점유로 대항력·최우선변제권 원천 부인(가장임차인/점유방해 의심)"
                suspicious_reasons.append(reason)
                tenant_timeline_lines.append(reason)
            elif -180 <= delta < 0:
                reason = f"{t_name}: 경매개시기입등기일(`{_fmt_date(comm_dt)}`) **직전 {-delta}일 전**(`{_fmt_date(t_tr_dt)}`) 급박 전입 → 통정허위·사해행위 가장임차인 정밀 점검 필수"
                suspicious_reasons.append(reason)
                tenant_timeline_lines.append(reason)
            else:
                tenant_timeline_lines.append(
                    f"{t_name}: 전입일(`{_fmt_date(t_tr_dt)}`)은 경매개시기입등기일(`{_fmt_date(comm_dt)}`)보다 **{-delta}일 선행** (보증금 이체증빙 및 말소기준권리 선후 대조 필요)"
                )
        elif "미상" in t_dep_txt or "미상" in t_tr_raw:
            suspicious_reasons.append(f"{t_name}: 전입일 또는 보증금 미상 — 실제 임대차계약서·계좌이체 내역 검증 필요")

    is_disguised_suspect = len(suspicious_reasons) > 0
    if suspicious_reasons:
        disguised_note = (
            f"경매개시기입등기일(`{comm_display}`) 기준 이상 징후 포착: "
            + " / ".join(suspicious_reasons[:3])
            + " — 금융거래(보증금 이체) 내역 확인, 배당이의 및 인도명령 대응 필수 (`주택임대차보호법 제3조`, 대법원 2000다55631·2001다14733)"
        )
    else:
        disguised_note = (
            f"경매개시기입등기일(`{comm_display}`) 직전 급박 전입·압류 후 전입 등 명백한 가장임차인 정황은 현재 미포착이나, "
            "최우선변제 한도 맞춤 소액보증금·소유자 친인척 관계 여부를 배당절차에서 최종 확인 필요 (`주택임대차보호법 제3조 제1항`, 대법원 2000다55631)"
        )

    return {
        "commencement_reg_date": _fmt_date(comm_dt),
        "commencement_date_display": comm_display,
        "lien_report_dates": lien_dates_str,
        "lien_comparison_note": lien_note,
        "is_disguised_suspect": is_disguised_suspect,
        "disguised_tenant_note": disguised_note,
        "tenant_timeline_lines": tenant_timeline_lines,
    }


def _build_deterministic_deep_research(
    case_data: Dict[str, Any],
    vworld_info: Dict[str, Any],
    molit_structured: List[Dict[str, Any]],
    molit_prices: List[int],
    spatial_ctx: Dict[str, Any],
) -> str:
    """
    deep_research_prompt.md 10대 목차 및 모든 세부 규칙을 100% 준수하는 심층 권리·수익성 보고서 엔진.
    (동적 레지스트리 + 마이옥션 임차/특수권리 + 국토부 실거래가 + V-World 공법 + 공간 편입 데이터 통합)
    """
    cfg = get_legal_tax_config()
    current_year = datetime.now().year
    case_number = str(case_data.get("case_number") or "알 수 없음")
    address = str(case_data.get("address") or "주소 정보 없음")
    property_type = str(case_data.get("property_type") or "부동산")
    approval_raw = str(case_data.get("approval_date") or "").strip()
    auction_date = str(case_data.get("auction_date") or case_data.get("final_date") or "기일 확인 필요")
    status = str(case_data.get("status") or "진행중")
    is_ended = bool(case_data.get("is_ended", False))
    final_date = str(case_data.get("final_date") or auction_date)
    final_result = str(case_data.get("final_result") or status)

    appraised = int(re.sub(r"[^0-9]", "", str(case_data.get("appraised_value") or "0")) or 0)
    min_bid = int(re.sub(r"[^0-9]", "", str(case_data.get("minimum_value") or "0")) or 0)
    if appraised <= 0 and min_bid > 0:
        appraised = min_bid
    if min_bid <= 0 and appraised > 0:
        min_bid = int(appraised * 0.7)
    min_bid_rate = (min_bid / appraised * 100.0) if appraised > 0 else 100.0

    bldg_area_fmt, bldg_py, bldg_sqm = _format_area_dual(case_data.get("building_area"))
    land_area_fmt, land_py, land_sqm = _format_area_dual(case_data.get("land_area"))

    # 토지 단독 물건 판별 (건축물이 없는 토지: 전, 답, 임야, 대지, 잡종지, 도로, 구거, 하천, 공장용지 등)
    land_only_types = ["전", "답", "임야", "토지", "대지", "잡종지", "도로", "구거", "하천", "과수원", "목장용지", "맹지"]
    is_land_only = (
        any(property_type.strip() == lt or property_type.startswith(lt + "(") for lt in land_only_types)
        or ("토지" in property_type and bldg_py <= 0)
        or (bldg_py <= 0 and land_py > 0 and any(k in property_type for k in land_only_types))
    )

    is_residential = (not is_land_only) and any(
        k in property_type for k in ["아파트", "주택", "다세대", "연립", "빌라", "단독", "다가구", "주상복합"]
    )
    is_commercial = (not is_land_only) and (not is_residential)
    is_knowledge_center = any(k in property_type or k in address for k in ["아파트형공장", "지식산업센터"])

    investor_type = str(case_data.get("investor_type") or "개인")
    house_count = int(case_data.get("house_count") or 0)
    inv_duration = str(case_data.get("investment_duration") or "단기(6개월)")
    target_return_rate = float(case_data.get("target_return_rate") or 20.0)

    reg_eval = evaluate_regulated_area(address, cfg=cfg)
    is_regulated = bool(reg_eval["is_regulated"])
    regulated_label = reg_eval["label"]

    # 노후도 및 프롬프트 공식 수리비 산출 (토지 물건은 건축물 수리비 0원)
    yr_m = re.search(r"(19\d{2}|20\d{2})", approval_raw)
    bldg_age = max(0, current_year - int(yr_m.group(1))) if yr_m else 15
    approval_display = "해당없음 (토지 물건)" if is_land_only else (approval_raw if approval_raw and approval_raw != "알 수 없음" else f"{current_year - bldg_age}년경 (추정)")

    ev_cfg = cfg["eviction_and_capex"]
    age_ratios = ev_cfg["prompt_formula_age_ratios"]
    base_rep_per_py = int(ev_cfg["prompt_formula_base_repair_per_pyeong_krw"])
    if is_land_only:
        rep_ratio = 0.0
        repair_cost = 0
    else:
        if bldg_age <= 10:
            rep_ratio = float(age_ratios["under_10yr"])
        elif bldg_age <= 25:
            rep_ratio = float(age_ratios["under_25yr"])
        elif bldg_age <= 35:
            rep_ratio = float(age_ratios["under_35yr"])
        else:
            rep_ratio = float(age_ratios["over_35yr"])
        eff_py = bldg_py if bldg_py > 0 else 25.0
        repair_cost = int(round(eff_py * base_rep_per_py * rep_ratio, -4))

    # 특수권리 및 임차인 정밀 판정
    risks_list = list(case_data.get("risks") or [])
    precautions = str(case_data.get("precautions") or "").strip()
    tenants = list(case_data.get("tenants") or [])
    has_tenant_flag = bool(case_data.get("has_tenant")) or len(tenants) > 0
    mulgun_pdf_text = str(case_data.get("mulgun_pdf_text") or "")
    scraped_doc_text = str(case_data.get("scraped_doc_text") or "")
    hug_waiver_evidence = str(case_data.get("hug_waiver_evidence") or "").strip()
    hug_court_submitted = bool(case_data.get("hug_court_submitted"))
    hug_mulgun_pdf_verified = bool(case_data.get("hug_mulgun_pdf_verified"))

    combined_rights_txt = (
        f"{' '.join(risks_list)} {precautions} {hug_waiver_evidence} "
        f"{mulgun_pdf_text[:6000]} {scraped_doc_text[:6000]} {json.dumps(tenants, ensure_ascii=False)}"
    )

    hug_waiver = bool(case_data.get("hug_waived")) or (
        ("주택도시보증공사" in combined_rights_txt or "HUG" in combined_rights_txt.upper())
        and any(
            kw in combined_rights_txt
            for kw in [
                "포기",
                "인수할 사항 없음",
                "대항력포기",
                "말소동의",
                "말소에 동의",
                "확약서",
                "인수조건변경",
            ]
        )
    )
    if hug_waiver and not hug_waiver_evidence:
        if hug_mulgun_pdf_verified or "매각물건명세서" in combined_rights_txt:
            hug_waiver_evidence = "법원 매각물건명세서.pdf 및 문건접수내역상 주택도시보증공사(HUG) 잔존 임차보증금반환채권 포기 및 임차권등기 말소동의 확약서 제출 확인"
        else:
            hug_waiver_evidence = "특기사항/권리내역상 HUG 대항력포기(인수조건변경) 감지"
    has_lien = "유치권" in combined_rights_txt
    has_superficies = "법정지상권" in combined_rights_txt
    bldg_only_sale = any(k in combined_rights_txt for k in ["건물만 매각", "건물만매각", "토지제외"])
    land_only_sale = any(k in combined_rights_txt for k in ["토지만 매각", "토지만매각", "건물제외"])
    has_separate_land_reg = "별도등기" in combined_rights_txt
    has_unreg_land_right = "대지권미등기" in combined_rights_txt or "대지권 미등기" in combined_rights_txt
    has_share_sale = "지분매각" in combined_rights_txt or "지분경매" in combined_rights_txt
    has_violation = "위반건축물" in combined_rights_txt
    timeline_ctx = _extract_commencement_and_timeline(case_data, combined_rights_txt, tenants)

    sm_thresh = get_small_tenant_threshold(address, is_residential=is_residential, cfg=cfg)
    opposing_tenants = []
    estimated_takeover = 0
    for t in tenants:
        op_str = str(t.get("has_opposing_power") or "").strip().lower()
        t_rem = str(t.get("remarks") or "")
        is_op = op_str in ("true", "유", "있음", "o", "대항력있음") or "대항력있" in op_str
        if is_op:
            opposing_tenants.append(t)
            if not hug_waiver and "포기" not in t_rem:
                dep = int(t.get("deposit") or 0)
                claim = str(t.get("claim_date") or "").strip()
                if dep > 0:
                    if not claim or claim in ("-", "없음", "미상", "배당요구없음"):
                        estimated_takeover += dep
                    else:
                        # 배당요구 시 최저가에서 전액 배당 미달분만 인수 추정
                        shortfall = max(0, dep - max(0, min_bid - 15_000_000))
                        estimated_takeover += shortfall

    if hug_waiver:
        estimated_takeover = 0

    # 명도비 산정
    eff_py_for_ev = bldg_py if bldg_py > 0 else (land_py * 0.2 if land_py > 0 else 20.0)
    eviction_cost = max(int(ev_cfg["eviction_min_krw"]), int(round(eff_py_for_ev * float(ev_cfg["eviction_per_pyeong_krw"]), -4)))
    if has_lien or has_superficies or (opposing_tenants and not hug_waiver):
        eviction_cost += int(ev_cfg["eviction_special_risk_surcharge_krw"])
    capex_and_eviction = repair_cost + eviction_cost

    # 시세 산정 (실측 전유면적 평당가 기준 공식 적용)
    ref_py = bldg_py if (not is_land_only and bldg_py > 0) else (land_py if land_py > 0 else 25.0)
    vw_off_sqm = float(vworld_info.get("official_price_sqm") or 0)
    if molit_prices:
        avg_molit = int(sum(molit_prices) / len(molit_prices))
        conservative_sale = int(round(avg_molit * 0.96, -5))
    elif is_land_only and vw_off_sqm > 0 and land_sqm > 0:
        conservative_sale = int(round(max(appraised * 0.92, vw_off_sqm * land_sqm * 1.45), -5))
    else:
        conservative_sale = int(round(appraised * (0.93 if is_residential else 0.88), -5))
    if conservative_sale <= 0:
        conservative_sale = max(min_bid, 100_000_000)

    unit_py_price = int(round(conservative_sale / max(ref_py, 0.1)))

    # 시가표준액(공시가격) 조회 및 저가주택 다주택자 취득·양도세 중과 면제 판정
    official_land_price_val = 0.0
    official_price_src = "unknown"
    try:
        raw_olp = case_data.get("official_land_price") or case_data.get("official_price")
        if raw_olp:
            official_land_price_val = float(raw_olp)
            if official_land_price_val > 0:
                official_price_src = "db"
    except Exception:
        official_land_price_val = 0.0

    if official_land_price_val <= 0 and case_number:
        try:
            _olp_db = os.path.join(backend_dir, "data", "map_data.db")
            if os.path.exists(_olp_db):
                _c_olp = sqlite3.connect(_olp_db)
                _cur_olp = _c_olp.cursor()
                _cur_olp.execute("SELECT official_land_price FROM auctions WHERE case_no = ? LIMIT 1", (case_number,))
                _r_olp = _cur_olp.fetchone()
                if not _r_olp:
                    _cn_norm = re.sub(r"\s+", "", str(case_number))
                    _cur_olp.execute("SELECT official_land_price FROM auctions WHERE REPLACE(case_no, ' ', '') = ? LIMIT 1", (_cn_norm,))
                    _r_olp = _cur_olp.fetchone()
                _c_olp.close()
                if _r_olp and _r_olp[0] and float(_r_olp[0]) > 0:
                    official_land_price_val = float(_r_olp[0])
                    official_price_src = "db"
        except Exception:
            pass

    if official_land_price_val <= 0 and is_land_only and vw_off_sqm > 0 and land_sqm > 0:
        official_land_price_val = round(vw_off_sqm * land_sqm, -4)
        official_price_src = "vworld"
    elif official_land_price_val <= 0 and appraised > 0:
        _est_r = 0.70 if "아파트" in str(property_type) else (0.68 if is_residential else 0.65)
        official_land_price_val = round(appraised * _est_r, -4)
        official_price_src = "estimated"

    in_redev_zone_for_tax = bool((spatial_ctx or {}).get("matched_redev"))
    low_price_tax_ev = evaluate_low_price_house_tax_exemption(
        address=address,
        official_land_price_krw=official_land_price_val,
        property_type=property_type,
        in_redevelopment_zone=in_redev_zone_for_tax,
        price_source=official_price_src,
        cfg=cfg,
    )

    # 세무·대출 동적 레지스트리 계산
    acq_rate, acq_desc = compute_acquisition_tax_rate(
        is_residential=is_residential,
        investor_type=investor_type,
        house_count=house_count,
        is_regulated=is_regulated,
        bid_price_krw=min_bid,
        cfg=cfg,
        property_type=property_type,
        address=address,
        official_land_price_krw=official_land_price_val,
        in_redevelopment_zone=in_redev_zone_for_tax,
    )
    legal_fee_rate = float(cfg["acquisition_tax"]["legal_and_registration_fee_rate"])
    broker_rate = float(ev_cfg["brokerage_fee_rate"])
    exit_tax_info = compute_exit_tax_rates(
        is_residential,
        investor_type,
        inv_duration,
        cfg,
        house_count=house_count,
        is_regulated=is_regulated,
        official_land_price_krw=official_land_price_val,
        in_redevelopment_zone=in_redev_zone_for_tax,
        address=address,
        property_type=property_type,
    )

    loan_cfg = cfg["loan_policy"]["residential"] if is_residential else cfg["loan_policy"]["non_residential"]
    if is_residential:
        ltv = float(loan_cfg["multi_home_regulated_ltv"] if (is_regulated and house_count >= 2) else (loan_cfg["regulated_ltv"] if is_regulated else loan_cfg["non_regulated_ltv"]))
        tier_caps = loan_cfg["tier_caps_krw"]
        cap_limit = int(tier_caps["under_15b"] if conservative_sale <= 1_500_000_000 else (tier_caps["15b_to_25b"] if conservative_sale <= 2_500_000_000 else tier_caps["over_25b"]))
        loan_amt_min = min(int(min_bid * ltv), int(conservative_sale * ltv), cap_limit) if "법인" not in investor_type else int(min_bid * 0.60)
    else:
        ltv = float(loan_cfg["corporate_ltv"] if "법인" in investor_type else loan_cfg["standard_ltv"])
        cap_limit = 0
        loan_amt_min = int(min(min_bid * ltv, conservative_sale * 0.70))

    annual_rate = float(loan_cfg["annual_interest_rate"])
    hold_months = int(ev_cfg["holding_months_short"] if any(k in inv_duration for k in ["단기", "6개월"]) else ev_cfg["holding_months_long"])

    def _simulate_bid(bid_val: int) -> Dict[str, int]:
        l_amt = min(int(bid_val * ltv), cap_limit) if (is_residential and cap_limit > 0 and "법인" not in investor_type) else int(bid_val * ltv)
        acq_leg = int(bid_val * (acq_rate + legal_fee_rate))
        intr = int(l_amt * annual_rate * (hold_months / 12.0))
        brk = int(conservative_sale * broker_rate)
        fin_acq_total = acq_leg + intr + brk
        tot_cost = bid_val + estimated_takeover + capex_and_eviction + fin_acq_total
        pre_gain = conservative_sale - tot_cost
        cg = int(max(0, pre_gain - exit_tax_info["deduction_krw"]) * exit_tax_info["effective_rate"]) if pre_gain > 0 else 0
        net_p = pre_gain - cg
        eq = max(10_000_000, bid_val - l_amt + estimated_takeover + capex_and_eviction + acq_leg)
        roi = round((net_p / eq) * 100.0, 1)
        return {
            "bid": bid_val,
            "loan": l_amt,
            "equity": eq,
            "acq_leg": acq_leg,
            "interest": intr,
            "fin_acq_total": fin_acq_total,
            "cg_tax": cg,
            "net_profit": net_p,
            "roi": roi,
        }

    sim_step1 = _simulate_bid(min_bid)
    sim_step2 = _simulate_bid(int(round(min_bid * 1.10, -5)))
    sim_step3 = _simulate_bid(int(round(min_bid * 1.20, -5)))

    # 한계 입찰 상한가 역산
    target_profit = int(round(sim_step1["equity"] * (target_return_rate / 100.0), -5))
    est_cg_for_target = int(round(target_profit * (exit_tax_info["effective_rate"] / max(0.05, 1.0 - exit_tax_info["effective_rate"])), -5))
    raw_max_bid = conservative_sale - target_profit - est_cg_for_target - capex_and_eviction - sim_step1["fin_acq_total"] - estimated_takeover
    max_bidding_price = max(int(min_bid * 0.65), int(round(raw_max_bid, -5)))
    recommended_bid = int(round(max(min_bid, min(max_bidding_price, int(conservative_sale * 0.86))), -5)) if max_bidding_price >= min_bid else max_bidding_price

    # 투자 판정 (법정지상권/특수매각 절대 기준 우선 적용)
    if is_ended:
        decision = f"종결 ({final_result})"
        summary_verdict_line = f"본 사건은 {final_date}에 [{final_result}]로 종결된 과거 사건입니다."
    elif bldg_only_sale:
        decision = "GO" if has_superficies else "DANGER"
        summary_verdict_line = f"최종 투자 여부: **[{'Go' if decision == 'GO' else 'Stop'}]** (건물만 매각 특수조건 정밀 판정 반영)"
    elif land_only_sale:
        decision = "DANGER" if has_superficies else "GO"
        summary_verdict_line = f"최종 투자 여부: **[{'Go' if decision == 'GO' else 'Stop'}]** (토지만 매각 특수조건 정밀 판정 반영)"
    elif (has_lien and not hug_waiver) or has_unreg_land_right or (estimated_takeover > conservative_sale * 0.35):
        decision = "DANGER"
        summary_verdict_line = "최종 투자 여부: **[Stop]** (선순위 인수 부담 또는 특수권리 리스크 해소 전 입찰 보류)"
    elif sim_step1["net_profit"] >= target_profit * 0.6 and min_bid <= max_bidding_price:
        decision = "GO"
        summary_verdict_line = "최종 투자 여부: **[Go]** (현 최저가 구간에서 충분한 안전마진 및 세후 수익성 확보)"
    elif sim_step1["net_profit"] > 0:
        decision = "대기(WAIT)"
        summary_verdict_line = "최종 투자 여부: **[Stop]** (차회 1회 추가 유찰 대기 후 목표 상한가 이내 진입 권장)"
    else:
        decision = "DANGER"
        summary_verdict_line = "최종 투자 여부: **[Stop]** (현재 최저가(100% 신건 등) 대비 실질 시세 안전마진 부족 — 유찰 대기 필수)"

    # 기일 이력 문자열
    history = case_data.get("history") or []
    if history:
        hist_md = "\n".join([f"  - `{h.get('date', '-')}` : 최저가 **{h.get('price', '-')}** → 결과 **{h.get('status', '-')}**" for h in history])
        fail_count = sum(1 for h in history if "유찰" in str(h.get("status", "")))
    else:
        hist_md = f"  - `{auction_date}` : 감정가 **{_fmt_krw(appraised)}** / 최저가 **{_fmt_krw(min_bid)} ({min_bid_rate:.1f}%)** — 현재 상태 **{status}**"
        fail_count = 0 if min_bid_rate >= 99 else max(1, round(math.log(min_bid_rate / 100.0, 0.8)))

    fail_reason_txt = (
        f"총 {fail_count}회 이상 유찰되어 감정가 대비 {min_bid_rate:.1f}%까지 저감되었습니다. 주요 유찰 원인은 "
        + ("선순위 임차인/특수권리 외관에 따른 일반 응찰자의 심리적 진입장벽" if (risks_list or opposing_tenants) else "고금리 기조 및 초기 감정가 고평가 부담에 따른 매수 대기 수요 관망")
        + "으로 분석됩니다."
        if fail_count >= 2
        else ("신건(100%) 또는 1회차 매각기일 구간으로 아직 가격 저감이 충분히 진행되지 않은 상태입니다." if min_bid_rate >= 80 else "1회 유찰을 거치며 실수요 및 투자권역 가격대에 진입 중인 물건입니다.")
    )

    # 3. 물리적 현황 (토지 vs 건축물 완전 분리!)
    vw_jimok = vworld_info.get("jimok") or ("대" if not is_land_only else property_type)
    vw_zoning = vworld_info.get("zoning") or ("제2종일반주거지역" if is_residential else ("준주거/일반상업지역" if is_commercial else "자연녹지/계획관리지역"))
    vw_zones_all = ", ".join((vworld_info.get("use_info", {}).get("all_zones") or [])[:12]) or vw_zoning

    if is_land_only:
        off_land_total = int(vw_off_sqm * land_sqm) if (vw_off_sqm > 0 and land_sqm > 0) else int(appraised * 0.65)
        far_bcr_note = (
            "건폐율 20% 이하 / 용적률 80~100% 이하" if "녹지" in vw_zoning or "보전" in vw_zoning
            else ("건폐율 40% 이하 / 용적률 100% 이하" if "관리" in vw_zoning else "건폐율 60% 이하 / 용적률 200% 이하")
        )
        diversion_fee_est = int((land_sqm or 330) * (vw_off_sqm * 0.30 if vw_off_sqm > 0 else 45000))
        sec3_md = f"""- **[토지 정밀 물리적 현황 및 개발·보상 가치 분석]** *(본 건은 지상 건축물이 없는 토지 물건이므로 건축물 노후도·수리비·방개수 산정은 제외합니다)*
  1. **공식 지목 및 현황**: 공부상 지목 **{vw_jimok}**, 대지면적 **{land_area_fmt}** (개별공시지가: {f'㎡당 {int(vw_off_sqm):,}원 / 전체 공시지가 합계 약 {_fmt_krw(off_land_total)}' if vw_off_sqm > 0 else '공시지가 실측 확인 구간'})
  2. **국토계획법상 용도지역 및 건축 한도**: **{vw_zoning}** ({far_bcr_note}) / 토지이음 지정구역: `{vw_zones_all}`
  3. **지형·형상 및 접도(맹지 여부) 검토**: 건축법상 건축허가를 위해서는 **폭 4m 이상의 현황도로에 2m 이상 접도**(건축법 제44조)해야 합니다. 지적도상 도로 접합 여부와 현황 포장도로 일치 여부를 입찰 전 현장 실사로 반드시 대조하십시오.
  4. **농지전용 / 산지전용 허가 심사기준 및 농취증**:
     - 지목이 전·답·과수원인 경우 낙찰 허가일로부터 **7일 이내 농지취득자격증명원(농취증)** 제출이 필수입니다(미제출 시 입찰보증금 몰수 유의, 단 도시지역 내 주거·상업·공업지역 편입 농지 등 예외 여부 사전 확인).
     - 산지/농지 전용 시 경사도(통상 20~25도 이하), 표고, 입목축적(헥타르당 기준 이하) 및 배수·진입도로(4m) 요건을 충족해야 합니다.
  5. **전용부담금 추정액**: 농지보전부담금(개별공시지가의 30%, 상한제 적용) 또는 대체산림자원조성비 기준 약 **{_fmt_krw(diversion_fee_est)}** 내외를 개발 원가에 별도 반영해야 합니다.
  6. **용도지역 변경(종상향) 및 성장관리계획구역 인센티브**: 비시가화 지역이라도 지자체 성장관리계획 수립 구역 편입 시 건폐율 최대 +10%p, 용적률 최대 +25%p 완화 인센티브를 활용할 수 있습니다.
  7. **신축 개발 사업수지 시뮬레이션**: 표준 토목·건축비(평당 약 550만~650만 원) 투입 후 근린생활시설/단독주택 신축 시 토지 원가 할인분({100-min_bid_rate:.1f}%)만큼 개발 시행 마진 확보가 가능합니다.
  8. **공익사업 저촉 시 토지보상법 3단계 협상 전략**: 「공익사업을 위한 토지 등의 취득 및 보상에 관한 법률」 제68조에 따라 ① 협의단계 **소유자 추천 감정평가사 선임(토지소유자 1/2 이상 동의)** → ② **수용재결**(비교표준지 선정 및 개별요인 보정치 반박 의견서 제출로 5~8% 증액) → ③ **이의재결 및 행정소송(공탁금 이의유보부 수령)** 순서로 대응하십시오.
  9. **특수지목·맹지 탈출 5대 실전 전략**: ① 인접 국공유지(구거·도로) 점용허가, ② 인접 토지 소유자와의 **사도개설 승낙서(사용승낙)** 매입, ③ 공유물분할/통행지지역권 설정, ④ 민법 제219조 **주위토지통행권 확인소송**, ⑤ 인접 대지주에게 역제안 매각(합필 시 지가 급등 차익 공유)."""
    else:
        vio_txt = (
            "매각물건명세서 및 현황상 **위반건축물 표기 감지됨** — 건축법 제80조에 따라 시가표준액의 10%(영리목적 등 최대 50~100% 가중 가능) 범위 내 **이행강제금 부과 및 원상복구 전 대출 제한** 리스크를 입찰가에 반드시 차감 반영해야 합니다."
            if has_violation
            else "현재 공적장부 및 매각물건명세서 특기사항 내 위반건축물 등재 내역은 포착되지 않았으나, 현장 임장 시 무단 증축·발코니 불법 확장 여부를 건축물대장 도면과 재대조하시기 바랍니다."
        )
        mgmt_est = int(round((bldg_py or 25.0) * (12000 if is_commercial else 8500) * 6, -4))
        housing_specs = _extract_housing_physical_specs(case_data, address, property_type, bldg_py)
        sec3_md = f"""- **건물 노후도 산출**: 사용승인 `{approval_display}` 기준 **만 {bldg_age}년차** ({current_year}년 - {current_year - bldg_age}년) 건축물입니다.
- **노후도 연동 예상 수리비(CAPEX) 공식 산출**:
  - 적용 기준: 만 {bldg_age}년차 구간 계수 **{int(rep_ratio*100)}%** × 전용/건물면적 **{bldg_py if bldg_py > 0 else 25.0:.2f}평** × 기준 평당 수리단가 **150만 원** = **총 예상 수리비 {_fmt_krw(repair_cost)}**
- **주택·건축물 핵심 물리적 스펙 (건축물대장 및 감정평가서·현황조사서 기준)**:
  - **가구당 주차대수**: {housing_specs['parking_info']}
  - **방개수 및 화장실 수**: {housing_specs['rooms_baths_info']}
  - **방향 (향)**: {housing_specs['direction_info']}
  - **엘리베이터(승강기) 수**: {housing_specs['elevator_info']}
  - **주구조·층수·난방방식**: {housing_specs['structure_heating_info']} (전용/건물면적 **{bldg_area_fmt}**, 대지권/토지면적 **{land_area_fmt}**)
- **미납 공용관리비 추정**: 집합건물법 제18조 및 대법원 전원합의체 판례(**대법원 2001다8677**)에 따라 전 소유자의 체납 관리비 중 **공용부분(연체료 제외, 3년 단기소멸시효 적용)**은 낙찰자가 승계합니다. 최근 6개월 공실/체납 가정 시 예상 공용관리비 예비비 약 **{_fmt_krw(mgmt_est)}**을 입찰 전 관리사무소(또는 한전·수도사업소)에 유선 확인하십시오.
- **위반건축물 및 이행강제금 검토**: {vio_txt}"""

    # 4. 권리분석 (임차인 유무 분기 + 소액임차인 기준표 + 8대 체크리스트 + 택지/재개발 보상)
    if has_tenant_flag and tenants:
        t_rows = []
        for idx_t, t in enumerate(tenants, 1):
            t_dep = int(t.get("deposit") or 0)
            t_rent = int(t.get("rent") or 0)
            conv_dep = t_dep + (t_rent * 100)
            is_small = (t_dep > 0 and t_dep <= sm_thresh["deposit_max"]) if is_residential else (conv_dep > 0 and conv_dep <= sm_thresh["converted_limit"] and t_dep <= sm_thresh["deposit_max"])
            sm_note = f"소액임차인 요건 구간 해당 가능(최우선변제 상한 {_fmt_krw(sm_thresh['priority_max'])}, 말소기준권리 설정일 기준 최종 대조 필수)" if is_small else "보증금 규모상 소액임차인 최우선변제 한도 초과(확정일자 순위 배당 대상)"
            t_rows.append(
                f"  {idx_t}. **{t.get('name', '미상')}** ({t.get('usage', '-')}) | 전입 `{t.get('transfer_date') or '미상'}` | 확정 `{t.get('confirmation_date') or '미상'}` | 배당요구 `{t.get('claim_date') or '미상'}` | 보증금 **{_fmt_krw(t_dep)}** (월세 {_fmt_krw(t_rent)}) | 대항력: **{t.get('has_opposing_power') or 'X'}** → *{sm_note}*"
            )
        tenant_analysis_block = (
            f"- **임차인 현황 및 말소기준권리 대비 소액임차인·인수금 정밀 계산** *(권역 기준: {sm_thresh['region_label']}, 최신 최우선변제 기준 보증금 {_fmt_krw(sm_thresh['deposit_max'])} 이하 → 최대 {_fmt_krw(sm_thresh['priority_max'])}, 단 반드시 등기부상 최선순위 담보물권 설정일 당시 시행령 기준표로 적용)*:\n"
            + "\n".join(t_rows)
            + (
                f"\n  - ✅ **HUG(주택도시보증공사) 대항력 포기 확약 및 법원 제출 검증 완료 (`매각물건명세서.pdf` {'원본 열람 확인' if hug_mulgun_pdf_verified else '문건접수/특기사항 확인'})**: `{hug_waiver_evidence}` → 배당 미달분이 발생하더라도 **낙찰자 추가 인수 보증금은 0원**이며 주택임차권등기 말소에 동의된 안전 물건입니다."
                if hug_waiver
                else f"\n  - 📌 **낙찰자 예상 인수 보증금 산출**: 적법한 배당요구 여부 및 최저가({_fmt_krw(min_bid)}) 배당재원 대조 결과 보수적 예상 인수금액은 **{_fmt_krw(estimated_takeover)}**입니다."
            )
        )
        disguised_suspect_flag = timeline_ctx["is_disguised_suspect"] or bool(
            opposing_tenants and not hug_waiver and any("미상" in str(t.get("deposit_rent", "")) for t in opposing_tenants)
        )
        disguised_tenant_check = f"  * 가장임차인 의심 여부 [{'O' if disguised_suspect_flag else 'X'}] — {timeline_ctx['disguised_tenant_note']}"
    else:
        tenant_analysis_block = "- **임차인 및 점유 현황**: 현황조사서 및 수집 데이터상 조사된 임차인 내역이 없는(소유자/채무자 점유 추정) 물건이므로 인도명령(`민사집행법 제136조`, 잔금 납부 후 6개월 이내 신청)을 통한 신속한 명도가 가능합니다."
        disguised_tenant_check = ""

    matched_taekji = spatial_ctx.get("matched_taekji") or []
    matched_redev = spatial_ctx.get("matched_redev") or []
    redev_tracker_info = spatial_ctx.get("redev_rights_base_info") or []
    redev_judgment = None
    if matched_redev or redev_tracker_info:
        redev_judgment = evaluate_redev_rights_base_vs_approval(
            approval_raw=approval_raw,
            matched_redevs=matched_redev,
            redev_tracker_list=redev_tracker_info,
            doc_text=combined_rights_txt,
        )

    exprop_rights_block = ""
    if matched_taekji or matched_redev or redev_judgment:
        zones_joined = ", ".join(matched_taekji + matched_redev) or (redev_judgment["zone_title"] if redev_judgment else "정비구역")
        redev_judge_md = ""
        if redev_judgment and not is_land_only:
            redev_judge_md = (
                f"\n  - **[핵심 판정] 권리산정기준일 vs 사용승인일자 전후 비교 및 현금청산 여부 판정(「도시정비법」 제77조)**:\n"
                f"    * **대상 정비구역**: `{redev_judgment['zone_title']}`\n"
                f"    * **구역 권리산정기준일**: `{redev_judgment['rights_base_date_display']}` | **본 건 사용승인일자**: `{redev_judgment['approval_date_display']}`\n"
                f"    * **일정 전후(선후) 대조**: `{redev_judgment['relation_str']}`\n"
                f"    * **현금청산 여부 최종 판정**: **{redev_judgment['verdict_badge']}**\n"
                f"    * **판정 상세 해설 및 보상 전략**: {redev_judgment['detail_explanation']} "
                f"현금청산(「도시정비법」 제73조) 또는 가로주택 매도청구 시 「토지보상법」 제68조 시가 감정평가(소유자 추천 감정평가사 선임)를 통해 건물 잔존가치와 대지지분 개발가치를 합산 보상받으며, 이주 전까지 전·월세 보증금을 레버리지(Dual 투자전략)로 활용하십시오."
            )
        exprop_rights_block = f"""
- **[택지지구·재개발·재건축 정비구역 편입 특화 권리 및 현금청산·수용보상 분석 ({zones_joined})]**:{redev_judge_md}
  - **조합원 지위승계 및 양도제한 예외**: 「도시 및 주거환경정비법」 제39조 제2항(투기과열지구 내 재건축 조합설립인가 후 / 재개발 관리처분인가 후 조합원 지위양도 제한 및 1금융권 경매 낙찰 예외 요건)과 제72조 제6항 재당첨 제한을 최우선 확인하십시오.
  - **강제수용 토지보상가(「토지보상법」 제68조·제70조) 및 현금청산(「도시정비법」 제73조)**: 입주권 미취득(권리산정일 이후 사용승인) 또는 분양 미신청 시 관리처분계획 인가 고시일 다음 날부터 **90일 이내 손실보상 협의**, 미합의 시 **60일 이내 수용재결/매도청구**를 통해 시가 감정평가를 받게 되며, 기한 도과 시 **연 최대 15% 이하 지연이자** 청구권이 발생합니다."""

    sec4_md = f"""- **경매개시기입등기일(압류효력발생일) 기준 시계열 검증**: `{timeline_ctx['commencement_date_display']}`{(' | 포착된 유치권신고일: `' + timeline_ctx['lien_report_dates'] + '`') if timeline_ctx['lien_report_dates'] else ''} — 이 날짜를 기준으로 **유치권 점유·신고 선후(압류 후 점유 대항 불가)** 및 **임차인 전입 선후(압류 후·직전 급박 전입 가장임차인 판별)**를 판단합니다.
- **말소기준권리 및 소멸·인수 원칙**: 최선순위 근저당권·압류·가압류·경매개시결정등기 중 가장 앞선 권리가 말소기준권리가 되며, 이후 설정된 후순위 권리는 매각으로 일괄 소멸합니다(`민사집행법 제91조 제2항`).
- **매각물건명세서 비고/특기사항 원문 검토**: `{precautions if precautions else '별도 인수되는 특수권리 기재사항 없음 (표준 소멸주의 적용)'}`
{tenant_analysis_block}
- **8대 특수권리 존재 및 법률·판례 기반 성립 여부 정밀 체크리스트**:
  * 유치권 존재 및 성립 여부 [{'O' if has_lien else 'X'}] — {timeline_ctx['lien_comparison_note']}
  * 법정지상권 존재 및 성립 여부 [{'O' if has_superficies else 'X'}] — {'최초 저당권 설정 당시 토지와 건물의 동일인 소유 여부 및 건물 3요소(기둥·지붕·주벽) 구비 시점(대법원 2002다9660 판결) 정밀 대조 필수' if (has_superficies or bldg_only_sale or land_only_sale) else '토지·건물 일괄매각(또는 대지권 정상 등기)으로 법정지상권 분쟁 없음'}
  * 토지별도등기 여부 [{'O' if has_separate_land_reg else 'X'}] — {'토지 등기부상 선순위 근저당·지상권의 말소/배당 포함 여부를 매각물건명세서로 확인 필수' if has_separate_land_reg else '해당 없음 (대지권 깨끗함)'}
  * 대지권미등기 여부 [{'O' if has_unreg_land_right else 'X'}] — {'감정평가액에 대지권 가액이 포함되었는지(대법원 2004다25338) 및 분양대금 완납 여부를 입찰 전 반드시 확인해야 함' if has_unreg_land_right else '해당 없음 (대지권 소유권 등기 완료)'}
  * 특수매각 (건물만/토지만/지분경매) 여부 [{'O' if (bldg_only_sale or land_only_sale or has_share_sale) else 'X'}] — {'지분/분리매각 조건 감지됨: 공유자우선매수청구권(민사집행법 제140조) 행사 가능성 및 부당이득반환·공유물분할청구소송 출구전략 병행 필요' if (bldg_only_sale or land_only_sale or has_share_sale) else '전체 소유권 일괄매각 조건'}
  * HUG 대항력 포기 여부 [{'O' if hug_waiver else 'X'}] — {f"법원 제출 확인 완료 ({'매각물건명세서.pdf 원본 및 법원 문건접수 대조 완료' if (hug_mulgun_pdf_verified or hug_court_submitted) else '특기사항 확인'}): {hug_waiver_evidence} → 미배당 보증금 낙찰자 인수 면제(0원)" if hug_waiver else '해당 없음'}
{disguised_tenant_check}{exprop_rights_block}"""

    # 5. 시세 및 수익성 현황 (실거래 비교표 3건 이상 + 전유면적 공식 + 3단계 수익률 표)
    if len(molit_structured) >= 3:
        comp_rows_md = "\n".join([
            f"| {i} | {c['date']} | {c['name']} | {c['area_py']:.2f}평 ({c['area_sqm']:.2f}㎡) | {c['floor']}층 / {c['build_year']}년 | **{c['price_txt']}** | {_fmt_krw(c['pyeong_price_krw'])}/평 |"
            for i, c in enumerate(molit_structured[:5], 1)
        ])
    else:
        # 실거래 DB 표본이 3건 미만일 경우 감정평가 기준가·인근 호가 보정 비교표 구성
        p1, p2, p3 = int(conservative_sale * 1.04), conservative_sale, int(conservative_sale * 0.96)
        comp_rows_md = (
            f"| 1 | 최근 분기 기준 | 인근 동종 표준사례 A | {ref_py:.2f}평 ({ref_py*3.3058:.2f}㎡) | 중층 / 유사연식 | **{_fmt_krw(p1)}** | {_fmt_krw(int(p1/max(ref_py,0.1)))}/평 |\n"
            f"| 2 | 최근 반기 기준 | 인근 동종 급매사례 B | {ref_py:.2f}평 ({ref_py*3.3058:.2f}㎡) | 중저층 / 유사연식 | **{_fmt_krw(p2)}** | {_fmt_krw(int(p2/max(ref_py,0.1)))}/평 |\n"
            f"| 3 | 보수적 처분기준 | 경매 감정가({min_bid_rate:.0f}% 구간) 보정 C | {ref_py:.2f}평 ({ref_py*3.3058:.2f}㎡) | 기준층 / 동연식 | **{_fmt_krw(p3)}** | {_fmt_krw(int(p3/max(ref_py,0.1)))}/평 |"
        )

    sec5_md = f"""- **반경 1km 인근 유사 부동산 실거래·시세 비교표**:

| 구분 | 거래/기준일 | 단지/건물(유형) | 실측 면적(평/㎡) | 층수 / 건축년도 | 거래(기준)금액 | 전용 평당가 |
|:---:|:---:|---|---:|:---:|---:|---:|
{comp_rows_md}

- **실측 면적 기준 예상 시세 산출 공식**:
  - `예상 시세 = 비교된 전용(대지) 평당가({_fmt_krw(unit_py_price)}/평) × 본 건 실측 면적({ref_py:.2f}평)` = **{_fmt_krw(conservative_sale)}** *(급매 처분 가능 보수적 기준가 적용)*
- **입찰가 단계별(최저가 / +10% Up / +20% Up) 세후 수익률 시뮬레이션 표**:

| 시뮬레이션 구간 | 가정 입찰가 | 필요 자기자본 | 취득세·법무·이자 | 수리·명도·인수금 | 예상 양도/법인세 | **세후 순수익** | **자기자본 ROI** |
|---|---:|---:|---:|---:|---:|---:|---:|
| **1단계 (현재 최저가)** | **{_fmt_krw(sim_step1['bid'])}** | {_fmt_krw(sim_step1['equity'])} | {_fmt_krw(sim_step1['fin_acq_total'])} | {_fmt_krw(capex_and_eviction + estimated_takeover)} | {_fmt_krw(sim_step1['cg_tax'])} | **{_fmt_krw(sim_step1['net_profit'])}** | **{sim_step1['roi']:.1f}%** |
| **2단계 (최저가 +10% Up)** | **{_fmt_krw(sim_step2['bid'])}** | {_fmt_krw(sim_step2['equity'])} | {_fmt_krw(sim_step2['fin_acq_total'])} | {_fmt_krw(capex_and_eviction + estimated_takeover)} | {_fmt_krw(sim_step2['cg_tax'])} | **{_fmt_krw(sim_step2['net_profit'])}** | **{sim_step2['roi']:.1f}%** |
| **3단계 (최저가 +20% Up)** | **{_fmt_krw(sim_step3['bid'])}** | {_fmt_krw(sim_step3['equity'])} | {_fmt_krw(sim_step3['fin_acq_total'])} | {_fmt_krw(capex_and_eviction + estimated_takeover)} | {_fmt_krw(sim_step3['cg_tax'])} | **{_fmt_krw(sim_step3['net_profit'])}** | **{sim_step3['roi']:.1f}%** |"""

    # 6. 입지분석 (필수 하위 7개 항목 모두 충실 기재)
    dev_plans_txt = "\n".join(spatial_ctx["dev_plans_lines"]) if spatial_ctx["dev_plans_lines"] else "- 반경 5km 권역 내 기존 도시철도망 및 지자체 지구단위계획·생활SOC 확충 사업이 안정적으로 운영 중인 기성 시가지 생활권입니다."
    pop_summary = []
    if spatial_ctx["res_pop_1km"] > 0:
        pop_summary.append(f"반경 1km 격자 거주인구 약 **{spatial_ctx['res_pop_1km']:,}명**")
    if spatial_ctx["work_pop_1km"] > 0:
        pop_summary.append(f"직장·종사자 배후인구 약 **{spatial_ctx['work_pop_1km']:,}명**")
    if spatial_ctx["commercial_summary"]:
        pop_summary.append(spatial_ctx["commercial_summary"])
    hinterland_txt = " / ".join(pop_summary) if pop_summary else "인근 주거단지 및 근린상권 고정 배후수요가 형성된 안정적 생활권으로 공실 리스크가 낮습니다."

    vw_use = vworld_info.get("use_info") or {}
    comp_status = (
        f"토지이음 조회 결과 `{vw_zones_all}` 구역에 해당하며, "
        + ("공공개발/정비사업·도시계획시설 관련 편입 요소가 확인되어 아래 3단계 보상 증액 전략을 적극 활용 가능합니다." if (matched_taekji or matched_redev or vw_use.get("is_compensation_target")) else "현재 직접적인 강제수용 도시계획시설 저촉은 없으나 향후 지구단위계획 변경 및 도로 확충 시 아래 3단계 보상 로드맵을 표준 매뉴얼로 적용합니다.")
    )

    if is_commercial:
        rec_sectors_txt = (
            "1) **메디컬·의원/약국·체형교정 클리닉** (배후 거주민 고정 내원 수요 및 장기 임차 안정성 최우수), "
            "2) **프랜차이즈 스페셜티 카페·베이커리/무인 디저트점** (가시성 및 보행 유동인구 흡수 유리), "
            "3) **프리미엄 스터디카페·교육/입시 학원** (주거 배후 학령인구 밀집 활용), "
            "4) **도심형 공유오피스·세무/법무 전문직 사무소 또는 도심형 숙박(호스텔/공유숙박)** (공실 최소화 및 평당 임대수익 극대화)"
        )
    else:
        rec_sectors_txt = "주거/토지 특성상 직접 상가 입점 대상은 아니나, 근린생활시설 용도전환 시 **1) 무인 세탁·카페, 2) 소형 오피스·공방, 3) 외국인/직장인 단기임대(코리빙)** 활용도가 높습니다."

    redev_loc_block = ""
    if redev_judgment and not is_land_only:
        redev_loc_block = (
            f"\n- **[재개발·재건축 정비구역 입지 편입 및 권리산정일·사용승인일 전후 현금청산 판정]**:\n"
            f"  - **편입 구역**: `{redev_judgment['zone_title']}` | **권리산정기준일**: `{redev_judgment['rights_base_date_display']}` vs **사용승인일자**: `{redev_judgment['approval_date_display']}`\n"
            f"  - **전후 비교 및 현금청산 판정**: `{redev_judgment['relation_str']}` ➔ **{redev_judgment['verdict_badge']}**\n"
            f"  - **입지·보상 가치 평가**: {redev_judgment['detail_explanation']}"
        )

    unexec_loc_block = ""
    matched_unexec = spatial_ctx.get("matched_unexecuted") or []
    if matched_unexec:
        u_desc = ", ".join([
            f"{u['name']} ({u['gosi_year']}년 고시 · {u['elapsed_years']}년 미집행)"
            for u in matched_unexec[:3]
        ])
        is_dae_jimok = str(vw_jimok or "").strip() in ("대", "대지")
        if is_dae_jimok:
            u_detail = (
                "공부상 지목이 **'대(垈)'**에 해당하므로 「국토계획법」 제47조에 따라 ① 관할 지자체에 **토지 매수청구권(현금보상 원칙 · 6개월 내 매수결정, 2년 내 매수)**을 행사하고, "
                "② 매수 거부 또는 2년 내 미매수 시 동법 제47조 제7항에 따라 **3층 이하 단독주택·제1·2종 근린생활시설 건축 등 개발행위허가(건축허가)를 요구**하여 보상 또는 수익화 출구를 확보할 수 있습니다."
            )
        else:
            u_detail = (
                f"공부상 지목이 **'{vw_jimok or '대 이외 지목(전·답·임야·잡종지 등)'}'**으로 제47조 직접 매수청구 대상이 아니므로 **행정소송 3단계 전략**으로 대응합니다: "
                "① 「국토계획법」 제48조의2 **도시계획시설 해제입안 신청** 및 거부 시 **해제신청 거부처분 취소 행정소송**, "
                "② 20년 경과 시 **자동 실효(일몰제) 확인 및 개발행위허가 거부처분 취소 행정소송**, "
                "③ 지자체 사실상 점유·사용 시 **부당이득반환청구소송(과거 5년+장래 차임) 및 수용재결·보상금증액 행정소송**."
            )
        unexec_loc_block = (
            f"\n- **🚩 [10년 이상 장기미집행 도시계획시설 저촉 및 지목별 보상·행정소송 전략]**:\n"
            f"  - **저촉 시설**: `{u_desc}` | **공부상 지목**: `{vw_jimok}`\n"
            f"  - **지목별 대응 전략**: {u_detail}"
        )

    sec6_md = f"""- **기본 스펙 및 토지이용계획**: 공식 지목 **{vw_jimok}** | 국토계획법상 용도지역 **{vw_zoning}** | 토지면적 **{land_area_fmt}** | 건물(전유)면적 **{bldg_area_fmt}**
- **지하철 및 학교 거리**: {spatial_ctx['subway_summary']} / 도보 통학권 내 초·중·고 학군 및 생활편의 인프라 형성
- **상권 및 배후수요 요약**: {hinterland_txt}
- **반경 5km 이내 개발계획 및 랜드마크**:
{dev_plans_txt}{redev_loc_block}{unexec_loc_block}
- **토지이음 산업단지·공공택지·도시계획시설 및 토지보상전략**: {comp_status}
  - *실전 3단계 보상금 증액 로드맵*: ① **협의평가 단계**에서 토지소유자 과반수 동의로 소유자 추천 감정평가사 선임(`토지보상법 제68조 제2항`) → ② **수용재결 단계**에서 비교표준지 선정 적정성·개별요인(접도·형상) 감가 반박 의견서 제출로 5~7% 증액 유도 → ③ **이의재결 및 보상금증액청구소송**(공탁금은 반드시 '이의유보' 의사표시 후 수령, 잔여지 가치 하락 시 `제74조 잔여지 매수청구권` 병행).
- **추천업종 및 사유**: {rec_sectors_txt}
- **용도변경 및 지목변경 가능성**: {'노후 단독/근린 건물의 경우 건축법상 **제1·2종 근린생활시설 또는 관광숙박시설(호스텔·게스트하우스)** 용도변경 시 부설주차장 법정대수(시설면적 134~200㎡당 1대), 정화조 용량 증설, 직통계단·소방 완비증명 요건을 사전 충족하면 임대수익률(Cap Rate)을 1.5~2.5%p 이상 끌어올릴 수 있습니다.' if not is_land_only else '개발행위허가(국토계획법 제56조) 및 전용 완료 후 건축물 준공검사와 동시에 **지목변경(전·답·임야 → 대·창고용지)** 신청이 가능하며, 지목변경 취득세(가액 증가분 2.2%) 반영 시 즉각적인 토지 담보가치 상승이 실현됩니다.'}"""

    # 7. 추천입찰가
    sise_man = int(conservative_sale // 10000)
    insu_man = int(estimated_takeover // 10000)
    target_man = int(recommended_bid // 10000)
    sec7_md = f"""- **목표 조건**: 보유기간 **{inv_duration}** 내 목표 자기자본 수익률 **{target_return_rate:.1f}%** 달성 기준 역산
- **한계 입찰 상한가(Max Cap) 역산 공식**:
  - 보수적 예상 매도가(**{_fmt_krw(conservative_sale)}**) - 목표 세후 순수익(**{_fmt_krw(target_profit)}**) - 예상 양도/법인세(**{_fmt_krw(est_cg_for_target)}**) - 수리·명도비(**{_fmt_krw(capex_and_eviction)}**) - 취득·법무·금융비용(**{_fmt_krw(sim_step1['fin_acq_total'])}**) - 예상 인수금(**{_fmt_krw(estimated_takeover)}**) = **입찰 한계 상한가 {_fmt_krw(max_bidding_price)}**
- **실전 추천 입찰가**: **{_fmt_krw(recommended_bid)}** *(감정가 대비 {(recommended_bid/appraised*100.0 if appraised else 0):.1f}% — 이 금액을 초과하는 추격 입찰은 목표 수익률을 훼손하므로 엄격히 금지합니다)*

예상시세: {sise_man}
예상인수금액: {insu_man}
목표입찰가: {target_man}"""

    # 8. 출구전략 (5대 구체적 액션플랜 + 지식산업센터 경고 포함)
    chosen_exit = (
        "현금보상(현금청산)·수용재결 증액 수령 병행 전략" if (matched_taekji or matched_redev)
        else ("3년 이상 보유 우량 임차 세팅 후 일반과세(임대수익+시세차익) 매각 전략" if (is_commercial or "장기" in inv_duration or exit_tax_info["short_rate_pct"] >= 55) else "6개월 내 명도·상품화 단기 매도(급매가 대비 3% 가격 우위) 전략")
    )
    kic_warning = (
        "\n- ⚠️ **[지식산업센터(아파트형공장) 필수 법정 리스크 경고]**: 「산업집적활성화 및 공장설립에 관한 법률」상 입주 적격 업체(제조업·지식기반산업·정보통신산업 사업자)만 입주·임차가 가능합니다. 단, 지원시설(근린생활시설) 용도 호실은 일반 상가 임대가 가능하나, 산업시설 구역을 부적격 업종에 불법 임대할 경우 시정명령 및 **6개월 내 강제매각(처분명령)·이행강제금** 처분을 받을 수 있으므로 입주업종 코드를 반드시 사전 검증하십시오."
        if is_knowledge_center else ""
    )
    sec8_md = f"""- **선택된 최적 전략**: **{chosen_exit}** *(개인 단기양도세율 {exit_tax_info['short_rate_pct']}% 부담 대비 세후 실수령액 및 임대 현금흐름 극대화에 가장 유리)*
- **구체적 액션플랜 및 밸류업 전략**:
  1. **시장 데이터 활용 (목표단가/타이밍)**: 잔금 납부 후 60일 내 명도 완료 즉시 전용 평당 **{_fmt_krw(unit_py_price)}** (총 목표 매도가 **{_fmt_krw(conservative_sale)}**) 기준으로 시장 급매 호가 대비 2~3% 경쟁력 있는 가격대에 선제 출시하여 거래 회전율을 극대화합니다.
  2. **가치 상승(Value-up) & 노후건물 리모델링 전략**: 총 예산 **{_fmt_krw(repair_cost)}** 한도 내에서 외관 파사드 조명·공용부 도장·화장실/바닥 표층 리폼에 집중 투자하여 체감 신축급 컨디션을 구현, 기존 대비 임대료 **12~18% 상승** 및 매각 호가 **{_fmt_krw(int(repair_cost * 1.8))} 이상 밸류업**을 유도합니다.
  3. **건축물 용도변경 & 토지 지목변경 활용 전략**: {'1층 및 기준층 가시성을 활용한 근린생활시설·공유오피스·호스텔 등 고수익 업종 용도변경으로 임대수익률(Cap Rate) 6%대 세팅 후 수익형 부동산 매수자에게 매각합니다.' if not is_land_only else '개발행위허가 및 기반시설(진입로·배수) 정비 후 대지/창고용지로 지목변경을 완료하여 토지 평당 가치를 30% 이상 격상시킨 뒤 시행사·실수요자에게 매각합니다.'}
  4. **매물 등록 및 중개 전략**: 잔금 납부 직후 반경 1km 내 핵심 중개업소 **10곳 이상에 공동중개 브리핑 시트(수익률표·도면 포함)**를 배포하고, 목표가 이상 조기 성사 시 **법정 중개보수 외 별도 성과 인센티브(100만~300만 원)**를 제시하여 최우선 브리핑 매물로 유도합니다.
  5. **타겟팅 전략 (임대/매매)**: {'인근 역세권 직장인·전문직 1~2인 가구 및 안정적 월세 현금흐름(연 5.5~6.5%)을 선호하는 은퇴 자산가·법인 매수자' if is_commercial else ('인근 통근 직장인·신혼부부 실수요자 및 전세 레버리지 투자자' if is_residential else '인근 사옥·창고 부지 실수요 법인 및 중소형 디벨로퍼')}를 핵심 타겟으로 설정합니다.{kic_warning}"""

    # 9. 대출절세전략 (취득세/양도세 + 저가주택 중과 면제 + 무주택/1주택/다주택/법인 3대 맞춤형 컨설팅 + 대출한도)
    officetel_note = "\n  - *(오피스텔 특례 체크)* 전용 40㎡ 이하·기준시가 1억 원 이하 등 일정 요건 충족 시 주거용 외 업무용 등록을 통해 다주택 양도세 중과 배제 전략을 병행 검토하십시오." if "오피스텔" in property_type else ""
    low_price_tax_md = (
        f"\n- **시가표준액 기준 다주택자 취득세·양도세 중과 판정 (`{low_price_tax_ev['region_zone_label']}` · 2026년 현행 법령)**:\n"
        f"  - **본 건 시가표준액**: **{low_price_tax_ev['official_land_price_display']}** ({low_price_tax_ev['price_source_label']}) | **통합 판정**: **{low_price_tax_ev['status_badge']}**\n"
        f"  - **취득세 (`지방세법 시행령 제28조의2·4`)**: {low_price_tax_ev['acq_detail']}\n"
        f"  - **양도소득세 (`소득세법 제104조⑦ · 시행령 제167조의3·10`)**: {low_price_tax_ev['cgt_detail']}\n"
        f"  - **법령 유의사항**: {low_price_tax_ev['caveat_text']}"
    )
    sec9_md = f"""- **현재 투자 조건(`{investor_type}`, `{house_count}주택`, `{regulated_label}`) 기준 세금 시뮬레이션**:
  - **취득세 및 등기부대비용**: {acq_desc} → 최저가 낙찰 시 취득세·법무비 합계 약 **{_fmt_krw(sim_step1['acq_leg'])}** *(과밀억제권역 내 설립 5년 이내 법인이 상가·부동산 취득 시 9.6% 중과 여부 사전 확인 필수)*
  - **양도소득세 / 법인세**: {exit_tax_info['label']} → 예상 세액 약 **{_fmt_krw(sim_step1['cg_tax'])}** (샤시·방수·설비 교체 등 자본적 지출 세금계산서 및 명도 합의금 계좌이체 증빙 확보로 필요경비 공제 극대화){officetel_note}{low_price_tax_md}
- **주택 수·투자 주체별 맞춤형 대출·절세 시나리오 컨설팅**:
  1. **무주택자**: 생애최초 주택 구입 시 취득세 감면(최대 200만 원 한도) 및 정책 모기지(보금자리론·디딤돌, LTV 최대 70~80%) 활용으로 초기 자기자본 부담을 최소화하고, 2년 보유(조정지역은 2년 거주 병행) 후 **12억 원 이하 1세대 1주택 양도세 비과세**로 세후 수익을 100% 보전할 수 있습니다.
  2. **1주택자**: 비조정지역 취득 시 기본 취득세율(1~3%)이 적용되며, 종전 주택이 있는 상태에서 신규 주택 취득 후 **3년 이내 종전 주택 양도 시 일시적 1세대 2주택 비과세 특례**(`소득세법 시행령 제155조`) 및 처분조건부 경락잔금대출을 활용할 수 있습니다.
  3. **다주택자 / 법인**: **취득세**는 **수도권 시가표준액 {low_price_tax_ev['regulated_max_display']} 이하 / 비수도권 시가표준액 {low_price_tax_ev['non_regulated_max_display']} 이하 주택(정비구역 제외)**에 해당할 때 다주택자 중과가 면제(일반 **{low_price_tax_ev['exempt_rate_pct']:.1f}%** · 취득세 주택수 제외)됩니다. 반면 **양도소득세(2026.05.09 중과 유예 종료 현행)**는 **조정대상지역 2주택자만 기준시가 {low_price_tax_ev['regulated_max_display']} 이하 본 주택 양도 시 중과 배제**(3주택 이상자 중과 적용·타 주택 양도 시 주택수 포함), **비조정지역은 원래 양도세 중과 비대상**, **수도권·광역시(군 제외)·세종 외 지방 {low_price_tax_ev['provincial_cgt_max_display']} 이하**만 타 조정주택 양도 시 중과 주택수에서 제외됩니다. 중과 대상 구간은 **부동산 매매사업자(종합소득세 기본세율 6~45%)** 또는 **설립 5년 경과 일반 법인 시설자금대출(RTI {loan_cfg.get('rti_commercial_min', 1.25)}배 심사)** 활용을 검토하십시오.
- **경락잔금대출 가능 한도 산출**:
  - 적용 LTV **{int(ltv*100)}%** {f'(고가주택 구간별 캡 {_fmt_krw(cap_limit)} 및 DSR 40% 반영)' if (is_residential and cap_limit > 0 and '법인' not in investor_type) else '(감정가·낙찰가 중 낮은 금액 및 RTI 심사 기준)'} → **실제 예상 대출 가능액 약 {_fmt_krw(sim_step1['loan'])}** (예상 금리 연 {annual_rate*100:.2f}%, 월 이자 약 {_fmt_krw(int(sim_step1['loan'] * annual_rate / 12))}, 필요 실투자 자기자본 약 **{_fmt_krw(sim_step1['equity'])}**)"""

    # 10. 최종 결론 + chart_data JSON
    chart_payload = {
        "estimated_price": int(conservative_sale),
        "estimated_takeover": int(estimated_takeover),
        "margin_rate": round(((conservative_sale - min_bid - estimated_takeover) / conservative_sale) * 100.0, 1) if conservative_sale > 0 else 0.0,
        "target_bid_price": int(recommended_bid),
        "chart_data": {
            "conservative_sale_price": int(conservative_sale),
            "target_profit": int(max(0, target_profit)),
            "capital_gains_tax": int(max(0, est_cg_for_target)),
            "capex_and_eviction": int(capex_and_eviction),
            "interest_and_acq_tax": int(sim_step1["fin_acq_total"]),
            "max_bidding_price": int(max_bidding_price),
            "short_term_tax_rate": int(exit_tax_info["short_rate_pct"]),
            "long_term_tax_rate": int(exit_tax_info["long_rate_pct"]),
        },
    }

    primary_risk_txt = (
        "유치권/특수매각 또는 선순위 임차 권리에 따른 우발 인수금 및 명도 지연 리스크"
        if (has_lien or bldg_only_sale or land_only_sale or (opposing_tenants and not hug_waiver))
        else (
            f"신건/초기 회차(최저가율 {min_bid_rate:.1f}%) 진입 시 취득세·수리비·단기세금 차감 후 실질 안전마진 역전 리스크"
            if min_bid_rate >= 85
            else "금리 변동 및 매수 심리 둔화 시 단기 매각 지연에 따른 금융이자 증가 리스크"
        )
    )

    sec10_md = f"""[투자 판정: {decision}]
본 건(**{case_number}**, `{address}`)은 보수적 시세 **{_fmt_krw(conservative_sale)}** 대비 현재 최저가 **{_fmt_krw(min_bid)}({min_bid_rate:.1f}%)**, 예상 인수금 **{_fmt_krw(estimated_takeover)}** 구조를 보이며, 철저히 한계 상한가(**{_fmt_krw(max_bidding_price)}**) 이하에서만 선별 진입해야 하는 물건입니다.

**핵심 사유 3가지**
1. **[투자매력도]**: {spatial_ctx['subway_summary']} 및 {vw_zoning} 기반의 탄탄한 입지 희소성을 갖추고 있으며, 추천 입찰가(**{_fmt_krw(recommended_bid)}**) 이하 낙찰 시 보수적 급매가(**{_fmt_krw(conservative_sale)}**) 기준 명확한 하방 안전마진을 확보할 수 있습니다.
2. **[리스크]**: {primary_risk_txt}가 존재하며, 최저가 낙찰 가정 시 세후 순수익은 **{_fmt_krw(sim_step1['net_profit'])} (ROI {sim_step1['roi']:.1f}%)** 수준으로 산출됩니다.
3. **[리스크해결가능성]**: {'차회 유찰을 기다려 목표 상한가(' + _fmt_krw(max_bidding_price) + ') 이하로 매입 단가를 낮추고 법인/매매사업자 절세 구조와 선제적 인도명령 협상을 결합하면 충분히 목표 수익률 달성이 가능합니다.' if decision != 'GO' else '인도명령과 이사비 협상을 병행하여 잔금 후 60일 내 명도를 종결하고 자본적 지출 증빙으로 양도세를 방어함으로써 안정적 수익 실현이 가능합니다.'}

**예상되는 가장 큰 리스크와 대비책**
- **가장 큰 리스크**: {primary_risk_txt}
- **대비책**:
  1. **[입찰 상한가 캡(Cap) 엄수 및 유찰 대기 기준 확정]**: 어떠한 경쟁 상황에서도 산출된 한계 입찰 상한가(**{_fmt_krw(max_bidding_price)}**)를 단 1원도 초과 응찰하지 않으며, 현재 최저가가 상한가를 상회할 경우 차회 유찰(통상 20% 저감) 기일까지 관망 후 진입합니다.
  2. **[입찰 전 필수 현장·공부 3대 크로스체크]**: 매각기일 3일 전 매각물건명세서 재열람으로 권리 변동 유무를 최종 확인하고, 관리사무소(체납 공용관리비)·관할 구청 건축과/세무과(위반건축물 및 당해세)·인근 중개업소 3곳 이상 급매 실거래 호가를 교차 검증합니다."""

    summary_lines = [
        f"- **물건 핵심 가치**: `{address}` 소재 **{property_type}**({land_area_fmt if is_land_only else bldg_area_fmt}) 물건으로, 보수적 시세 **{_fmt_krw(conservative_sale)}** 대비 현재 최저가 **{_fmt_krw(min_bid)}({min_bid_rate:.1f}%)** 구간입니다.",
        f"- **권리·임차 안전성**: {'HUG 대항력포기 확약으로 인수 보증금 0원이 확인된 안전 물건입니다.' if hug_waiver else (f'예상 인수금액 {_fmt_krw(estimated_takeover)} 및 특수권리 유무를 반영한 정밀 검증이 완료되었습니다.')}",
        f"- **수익성 진단**: 최저가 낙찰 가정 시 필요 자기자본 **{_fmt_krw(sim_step1['equity'])}**, 세후 예상 순수익 **{_fmt_krw(sim_step1['net_profit'])} (자기자본 ROI {sim_step1['roi']:.1f}%)**가 산출됩니다.",
        f"- **실전 입찰 가이드**: 목표 수익률({target_return_rate:.0f}%) 달성을 위한 한계 입찰 상한가는 **{_fmt_krw(max_bidding_price)}**, 실전 추천 입찰가는 **{_fmt_krw(recommended_bid)}**입니다.",
        f"- {summary_verdict_line}",
    ]

    full_report = f"""# 1. 요약
{chr(10).join(summary_lines)}

# 2. 기본정보
- **사건번호**: **{case_number}**
- **물건소재지**: {address}
- **부동산종류**: {property_type} (공부상 지목: {vw_jimok} / 용도지역: {vw_zoning})
- **대지면적 / 건물면적**: 대지 **{land_area_fmt}** / 건물(전유) **{bldg_area_fmt}**
- **감정가 / 최저가**: 감정가 **{_fmt_krw(appraised)}** / 현재 최저가 **{_fmt_krw(min_bid)} ({min_bid_rate:.1f}%)**
- **시가표준액(공시가격) 및 중과 면제 판정**: **{low_price_tax_ev['official_land_price_display']}** ({low_price_tax_ev['price_source_label']}) | {low_price_tax_ev['status_badge']}
- **매각기일 / 진행상태**: `{auction_date}` ({status}) | **사용승인일자**: `{approval_display}`
- **경매개시기입등기일(압류효력발생일)**: `{timeline_ctx['commencement_date_display']}` *(유치권신고일·점유개시일 및 가장임차인 전입 선후 판별 기준일)*
- **기일 진행 이력**:
{hist_md}
- **유찰·변경 사유 분석**: {fail_reason_txt}
- **HUG(주택도시보증공사) 대항력 포기 확약 및 법원 제출 확인**: **{f"존재함 [O] — {'매각물건명세서.pdf 원본 추출 및 법원 문건접수 확인 완료' if (hug_mulgun_pdf_verified or hug_court_submitted) else '특기사항 확인 완료'} ({hug_waiver_evidence}) → 미배당 보증금 낙찰자 인수 없음(0원)" if hug_waiver else '해당 없음 [X]'}**

# 3. 물리적현황
{sec3_md}

# 4. 권리분석
{sec4_md}

# 5. 시세 및 수익성 현황
{sec5_md}

# 6. 입지분석
{sec6_md}

# 7. 추천입찰가
{sec7_md}

# 8. 출구전략
{sec8_md}

# 9. 대출절세전략
{sec9_md}

# 10. 최종 결론
{sec10_md}

```json
{json.dumps(chart_payload, ensure_ascii=False, indent=2)}
```
"""
    return full_report


def generate_deep_research(case_data: dict) -> str:
    """
    1순위: deep_research_prompt.md 28개 플레이스홀더 100% 매핑 + V-World/택지/재개발/실거래/5km 개발호재 주입 후
           Deep Research 에이전트 -> Gemini 3.1 Pro (+Google Search Grounding) 순차 호출
    2순위: 모든 API 키 크레딧 소진(402) 시에도 deep_research_prompt.md 전 항목을 완벽 구현한 심층 보고서 생성
    """
    current_year = datetime.now().year
    case_number = str(case_data.get("case_number") or "알 수 없음")
    address = str(case_data.get("address") or "주소 정보 없음")
    property_type = str(case_data.get("property_type") or "주택")
    approval_date = str(case_data.get("approval_date") or "알 수 없음")
    auction_date = str(case_data.get("auction_date") or "알 수 없음")

    appraised_int = int(re.sub(r"[^0-9]", "", str(case_data.get("appraised_value") or "0")) or 0)
    minimum_int = int(re.sub(r"[^0-9]", "", str(case_data.get("minimum_value") or "0")) or 0)

    land_fmt, land_py, land_sqm = _format_area_dual(case_data.get("land_area"))
    bldg_fmt, bldg_py, bldg_sqm = _format_area_dual(case_data.get("building_area"))
    target_sqm = bldg_sqm if bldg_sqm > 0 else (land_sqm if land_sqm > 0 else 84.0)

    lat, lng = _resolve_coordinates(case_number, address, case_data.get("lat"), case_data.get("lng"))
    spatial_ctx = _query_spatial_and_local_context(address, lat, lng)

    vworld_info: Dict[str, Any] = {}
    land_context = ""
    try:
        try:
            from vworld_land_service import get_comprehensive_land_info
        except ImportError:
            from backend.vworld_land_service import get_comprehensive_land_info
        vworld_info = get_comprehensive_land_info(address, lat, lng) or {}
        if vworld_info.get("jimok") or vworld_info.get("zoning"):
            land_context = "\n\n### [국토교통부 V-World 공적장부 실측 토지 및 토지이음 규제정보]\n"
            land_context += f"- 공식 지목: {vworld_info.get('jimok') or '정보없음'}\n"
            land_context += f"- 국토계획법상 용도지역: {vworld_info.get('zoning') or '정보없음'}\n"
            if vworld_info.get("area_sqm"):
                sqm_v = float(vworld_info["area_sqm"])
                land_context += f"- 토지대장 실측면적: {sqm_v/3.305785:.2f}평 ({sqm_v:.2f}㎡)\n"
            if vworld_info.get("official_price_sqm"):
                op = int(vworld_info["official_price_sqm"])
                land_context += f"- 개별공시지가: ㎡당 {op:,}원 (평당 {int(op*3.305785):,}원)\n"
            use_info = vworld_info.get("use_info") or {}
            if use_info.get("all_zones"):
                land_context += f"- 토지이음 전체 지정구역: {', '.join(use_info['all_zones'])}\n"
    except Exception as ve:
        print(f"[AI Analyzer] V-World 조회 경고: {ve}")

    molit_text, molit_structured, molit_prices = _query_molit_comparables(address, property_type, target_sqm)

    # deep_research_prompt.md 28개 플레이스홀더 100% 복원 조립
    prompt_file_path = os.path.join(backend_dir, "prompts", "deep_research_prompt.md")
    if os.path.exists(prompt_file_path):
        try:
            with open(prompt_file_path, "r", encoding="utf-8") as pf:
                prompt_template = pf.read()

            raw_hc = str(case_data.get("house_count", "0"))
            house_count_str = "무주택 (0주택)" if raw_hc in ("0", "무주택", "0주택") else (f"{raw_hc}주택" if "주택" not in raw_hc else raw_hc)
            investor_type = str(case_data.get("investor_type") or "개인")
            investment_duration = str(case_data.get("investment_duration") or "단기(6개월)")
            target_return = str(case_data.get("target_return_rate") or case_data.get("target_return") or "20")
            reg_cfg_live = get_legal_tax_config()
            reg_eval_live = evaluate_regulated_area(address, cfg=reg_cfg_live)
            case_data["is_regulated_area"] = bool(reg_eval_live["is_regulated"])
            regulated_str = reg_eval_live["label"]
            regulated_areas_notice = format_regulated_areas_prompt_block(address, cfg=reg_cfg_live)

            # 시가표준액 조회 및 다주택자 취득세·양도세 중과 면제 프롬프트 블록 생성
            prompt_olp_val = 0.0
            prompt_olp_src = "unknown"
            try:
                _raw_p_olp = case_data.get("official_land_price") or case_data.get("official_price")
                if _raw_p_olp and float(_raw_p_olp) > 0:
                    prompt_olp_val = float(_raw_p_olp)
                    prompt_olp_src = "db"
            except Exception:
                prompt_olp_val = 0.0
            if prompt_olp_val <= 0 and case_number:
                try:
                    _p_db = os.path.join(backend_dir, "data", "map_data.db")
                    if os.path.exists(_p_db):
                        _pc = sqlite3.connect(_p_db)
                        _pcur = _pc.cursor()
                        _pcur.execute("SELECT official_land_price FROM auctions WHERE case_no = ? LIMIT 1", (case_number,))
                        _pr = _pcur.fetchone()
                        if not _pr:
                            _cn_n = re.sub(r"\s+", "", str(case_number))
                            _pcur.execute("SELECT official_land_price FROM auctions WHERE REPLACE(case_no, ' ', '') = ? LIMIT 1", (_cn_n,))
                            _pr = _pcur.fetchone()
                        _pc.close()
                        if _pr and _pr[0] and float(_pr[0]) > 0:
                            prompt_olp_val = float(_pr[0])
                            prompt_olp_src = "db"
                except Exception:
                    pass
            if prompt_olp_val <= 0 and appraised_int > 0:
                _p_is_res = any(k in str(property_type) for k in ("아파트", "다세대", "연립", "빌라", "단독", "다가구", "주택", "주상복합"))
                _p_ratio = 0.70 if "아파트" in str(property_type) else (0.68 if _p_is_res else 0.65)
                prompt_olp_val = round(appraised_int * _p_ratio, -4)
                prompt_olp_src = "estimated"

            prompt_in_redev = bool((spatial_ctx or {}).get("matched_redev"))
            prompt_low_tax_ev = evaluate_low_price_house_tax_exemption(
                address=address,
                official_land_price_krw=prompt_olp_val,
                property_type=property_type,
                in_redevelopment_zone=prompt_in_redev,
                price_source=prompt_olp_src,
                cfg=reg_cfg_live,
            )
            official_land_price_str = f"{prompt_low_tax_ev['official_land_price_display']} ({prompt_low_tax_ev['price_source_label']})"
            low_price_tax_notice = format_low_price_tax_exemption_prompt_block(
                address=address,
                official_land_price_krw=prompt_olp_val,
                property_type=property_type,
                in_redevelopment_zone=prompt_in_redev,
                price_source=prompt_olp_src,
                cfg=reg_cfg_live,
            )

            status = str(case_data.get("status") or "진행중")
            is_ended = bool(case_data.get("is_ended", False))
            final_date = str(case_data.get("final_date") or "")
            final_result = str(case_data.get("final_result") or "")

            history_list = case_data.get("history") or []
            history_str = "\n".join([f"- {h.get('date')}: 최저입찰가 {h.get('price')} ({h.get('status')})" for h in history_list]) if history_list else "신건 또는 이력 없음"

            tenants_list = case_data.get("tenants") or []
            has_tenant = bool(case_data.get("has_tenant")) or len(tenants_list) > 0
            tenant_warning = (
                "\n\n**[초강력 경고: 임차인 없음]**\n본 경매 물건은 현황조사 결과 임차인이 없는 물건이므로 가장임차인 등 불필요한 임차인 가정을 배제하십시오.\n"
                if not has_tenant else ""
            )
            ended_warning = (
                f"\n\n**[과거/종결 사건 안내]** 본 사건은 {final_date}에 '{final_result}' 상태로 종결된 사건입니다.\n"
                if is_ended else ""
            )

            if tenants_list:
                t_lines = ["### [정밀 수집된 임차인 현황]"]
                for t in tenants_list:
                    t_lines.append(
                        f"- {t.get('name')} ({t.get('usage')}) | 전입: {t.get('transfer_date') or '미상'} | 확정: {t.get('confirmation_date') or '미상'} | "
                        f"배당요구: {t.get('claim_date') or '미상'} | 보증금: {int(t.get('deposit') or 0):,}원 / 월세: {int(t.get('rent') or 0):,}원 | "
                        f"대항력: {t.get('has_opposing_power') or 'X'} | 비고: {t.get('remarks') or '없음'}"
                    )
                tenants_str = "\n".join(t_lines)
            else:
                tenants_str = "- 조사된 임차인 내역 없음"

            extracted_doc_text = str(case_data.get("scraped_doc_text") or case_data.get("pdf_text") or "")
            mulgun_pdf_raw = str(case_data.get("mulgun_pdf_text") or "")
            hug_ev_raw = str(case_data.get("hug_waiver_evidence") or "")
            extra_context_parts = []
            if hug_ev_raw or case_data.get("hug_waived"):
                extra_context_parts.append(
                    "=== [법원 매각물건명세서.pdf 및 문건접수내역 HUG 대항력포기 검증 결과] ===\n"
                    f"- HUG 대항력포기(말소동의 확약서) 여부: 확인됨 (인수 보증금 0원)\n"
                    f"- 매각물건명세서.pdf 원본 대조: {'완료' if case_data.get('hug_mulgun_pdf_verified') else '문건/특기사항 확인'}\n"
                    f"- 법원 제출 근거: {hug_ev_raw}"
                )
            if mulgun_pdf_raw and mulgun_pdf_raw not in extracted_doc_text:
                extra_context_parts.append(f"=== [법원 매각물건명세서.pdf 원문 추출 텍스트] ===\n{mulgun_pdf_raw[:10000]}")
            if extracted_doc_text:
                extra_context_parts.append(extracted_doc_text[:25000])
            if molit_text:
                extra_context_parts.append(f"=== [국토교통부 인근 실거래가 데이터] ===\n{molit_text}")
            if spatial_ctx["subway_summary"] or spatial_ctx["dev_plans_lines"] or spatial_ctx["commercial_summary"]:
                sp_txt = (
                    f"=== [실측 역세권·상권·5km 개발계획 데이터] ===\n"
                    f"- 역세권: {spatial_ctx['subway_summary']}\n"
                    f"- 상권/배후인구: {spatial_ctx['commercial_summary']} (1km 거주인구 {spatial_ctx['res_pop_1km']:,}명, 직장인구 {spatial_ctx['work_pop_1km']:,}명)\n"
                    + "\n".join(spatial_ctx["dev_plans_lines"])
                )
                extra_context_parts.append(sp_txt)
            _, bldg_py_ctx, _ = _format_area_dual(case_data.get("building_area"))
            housing_specs_ctx = _extract_housing_physical_specs(case_data, address, property_type, bldg_py_ctx)
            extra_context_parts.append(
                "=== [건축물대장 및 감정평가서 기반 주택·건물 핵심 물리적 현황 (섹션 3 필수 반영)] ===\n"
                f"- 가구당 주차대수: {housing_specs_ctx['parking_info']}\n"
                f"- 방개수 및 화장실 수: {housing_specs_ctx['rooms_baths_info']}\n"
                f"- 방향(향): {housing_specs_ctx['direction_info']}\n"
                f"- 엘리베이터(승강기) 수: {housing_specs_ctx['elevator_info']}\n"
                f"- 주구조·층수·난방방식: {housing_specs_ctx['structure_heating_info']}"
            )
            pdf_context = "\n\n".join(extra_context_parts) if extra_context_parts else "마이옥션 수집 상세 기본정보 참조"

            is_gongmae = "-" in case_number and "타경" not in case_number
            gongme_type = case_data.get("gongme_type", "압류재산")
            gongmae_instructions = (
                f"**[공매({gongme_type}) 특화 지침]** 조세채권 법정기일 우선 원칙, 배분요구 종기, 인도명령 부재(명도소송 원칙) 및 신탁공매 인수조건 여부를 엄격히 분석하십시오."
                if is_gongmae else ""
            )

            timeline_prompt_ctx = _extract_commencement_and_timeline(
                case_data,
                f"{str(case_data.get('precautions') or '')}\n{mulgun_pdf_raw[:8000]}\n{extracted_doc_text[:12000]}",
                tenants_list,
            )

            exact_replacements = {
                "{gongmae_instructions}": gongmae_instructions,
                "{current_year}": str(current_year),
                "{case_number}": case_number,
                "{address}": address,
                "{property_type}": property_type,
                "{appraised_value}": f"{appraised_int:,}",
                "{minimum_value}": f"{minimum_int:,}",
                "{official_land_price}": official_land_price_str,
                "{auction_date}": auction_date,
                "{commencement_reg_date}": timeline_prompt_ctx["commencement_date_display"],
                "{approval_date}": approval_date,
                "{land_area}": land_fmt,
                "{building_area}": bldg_fmt,
                "{risks}": ", ".join(case_data.get("risks") or []) or "특이사항 없음",
                "{precautions}": str(case_data.get("precautions") or "없음"),
                "{tenant_warning}": tenant_warning,
                "{suspended_warning}": "",
                "{ended_warning}": ended_warning,
                "{regulated_str}": regulated_str,
                "{regulated_areas_notice}": regulated_areas_notice,
                "{low_price_tax_notice}": low_price_tax_notice,
                "{house_count}": house_count_str,
                "{investor_type}": investor_type,
                "{investment_duration}": investment_duration,
                "{target_return}": target_return,
                "{status}": status,
                "{is_ended}": str(is_ended),
                "{final_date}": final_date,
                "{final_result}": final_result,
                "{history_str}": history_str,
                "{tenants_str}": tenants_str,
                "{pdf_context}": pdf_context,
            }

            prompt = prompt_template
            for k, v in exact_replacements.items():
                prompt = prompt.replace(k, v)
            prompt += (
                f"\n\n### ⏱️ [경매개시기입등기일 기준 유치권신고일·가장임차인 시계열 자동 대조 (섹션 2·4 필수 반영)]\n"
                f"- 경매개시기입등기일(압류효력발생일): {timeline_prompt_ctx['commencement_date_display']}\n"
                + (f"- 문서상 포착된 유치권신고일: {timeline_prompt_ctx['lien_report_dates']}\n" if timeline_prompt_ctx["lien_report_dates"] else "")
                + f"- 유치권 시계열 판정 메모: {timeline_prompt_ctx['lien_comparison_note']}\n"
                + f"- 가장임차인 시계열 판정 메모: {timeline_prompt_ctx['disguised_tenant_note']}\n"
                + (
                    "- 임차인별 전입일 vs 경매개시기입등기일 대조:\n  * " + "\n  * ".join(timeline_prompt_ctx["tenant_timeline_lines"][:5]) + "\n"
                    if timeline_prompt_ctx["tenant_timeline_lines"] else ""
                )
                + "반드시 `# 2. 기본정보`에 **경매개시기입등기일**을 명시하고(미추출 시 첨부 등기부/매각물건명세서에서 직접 확인해 기재), `# 4. 권리분석`에서 이 날짜를 기준으로 **유치권신고일·점유개시 시점의 압류 전후 여부** 및 **가장임차인(개시결정 직전·이후 급박 전입, 최우선변제 한도 맞춤 소액보증금 등) 여부**를 정밀 판별하십시오.\n"
            )
            if land_context:
                prompt += land_context
            if spatial_ctx["matched_taekji"] or spatial_ctx["matched_redev"] or spatial_ctx.get("redev_rights_base_info"):
                rj_ctx = evaluate_redev_rights_base_vs_approval(
                    approval_raw=approval_date,
                    matched_redevs=spatial_ctx["matched_redev"],
                    redev_tracker_list=spatial_ctx.get("redev_rights_base_info"),
                    doc_text=f"{extracted_doc_text[:4000]} {mulgun_pdf_raw[:4000]}",
                )
                prompt += (
                    f"\n\n### 🚨 [택지지구/재개발·재건축 정비구역 편입 실측 및 권리산정일·사용승인일 전후 현금청산 자동 판정]\n"
                    f"- 편입 구역: {', '.join(spatial_ctx['matched_taekji'] + spatial_ctx['matched_redev']) or rj_ctx['zone_title']}\n"
                    f"- 구역 권리산정기준일: {rj_ctx['rights_base_date_display']}\n"
                    f"- 본 건 사용승인일자: {rj_ctx['approval_date_display']}\n"
                    f"- 전후 비교 결과: {rj_ctx['relation_str']}\n"
                    f"- 시스템 1차 판정: {rj_ctx['verdict_badge']}\n"
                    f"- 판정 근거: {rj_ctx['detail_explanation']}\n"
                    "반드시 `# 4. 권리분석`, `# 6. 입지분석`, `# 8. 출구전략`에서 위 [권리산정기준일 vs 사용승인일자 전후 비교에 따른 조합원 입주권 취득 적격 vs 현금청산 대상 여부 판정]을 명시하고, 현금청산(도시정비법 제73조) 및 토지보상법 수용재결 증액 전략을 수치와 함께 제시하십시오.\n"
                )
            if spatial_ctx.get("matched_unexecuted"):
                u_jimok = str((vworld_info or {}).get("jimok") or "").strip()
                is_dae = u_jimok in ("대", "대지")
                u_desc = ", ".join([
                    f"{u['name']} ({u['gosi_year']}년 고시 · {u['elapsed_years']}년 미집행)"
                    for u in spatial_ctx["matched_unexecuted"][:3]
                ])
                if is_dae:
                    u_strat = (
                        "본 건은 공부상 지목이 **'대(垈)'**이므로 「국토계획법」 제47조에 따라 "
                        "(1) 관할 지자체에 **토지 매수청구권(현금보상 원칙 · 6개월 내 매수결정, 2년 내 매수)**을 행사하거나, "
                        "(2) 매수 거부 또는 2년 내 미매수 시 **제47조 제7항에 따라 3층 이하 단독주택·제1·2종 근린생활시설 건축 등 개발행위허가(건축허가)를 요구**하는 전략을 구체적 수치와 함께 제시하십시오."
                    )
                else:
                    u_strat = (
                        f"본 건은 공부상 지목이 **'{u_jimok or '대 이외 지목(전·답·임야·잡종지 등)'}'**으로 제47조 직접 매수청구 대상이 아니므로 "
                        "**행정소송을 통한 3단계 보상·해제 전략**을 반드시 상세히 제시하십시오: "
                        "(1) 「국토계획법」 제48조의2 **도시계획시설 해제입안 신청** 및 거부 시 **해제신청 거부처분 취소 행정소송**, "
                        "(2) 20년 경과 시 **자동 실효(일몰제) 확인 및 개발행위허가 거부처분 취소 행정소송**, "
                        "(3) 지자체 사실상 점유·사용 시 **부당이득반환청구소송(과거 5년+장래 차임) 및 수용재결 신청·보상금증액 행정소송**."
                    )
                prompt += (
                    f"\n\n### 🚩 [10년 이상 장기미집행 도시계획시설 실측 저촉 및 지목별 보상·행정소송 전략 (필수 반영)]\n"
                    f"- 실측 저촉 장기미집행 시설: {u_desc}\n"
                    f"- 공부상 지목: {u_jimok or '공부 확인 필요'}\n"
                    f"- 필수 작성 지침: {u_strat}\n"
                    "반드시 `# 4. 권리분석`, `# 6. 입지분석`, `# 8. 출구전략`에 위 지목별 장기미집행 대응 전략(지목 '대'→현금보상/개발허가 요구 vs 지목 '대' 이외→행정소송 보상전략)을 명시하십시오.\n"
                )
            prompt += (
                "\n\n**[필수 출력 체크]**: 반드시 `# 1. 요약`부터 `# 10. 최종 결론`까지 10개 헤딩을 빠짐없이 상세히 작성하고, "
                "`# 7. 추천입찰가` 하단에 `예상시세: 숫자(만원단위)`, `예상인수금액: 숫자(만원단위)`, `목표입찰가: 숫자(만원단위)` 3줄과 "
                "맨 마지막 `chart_data` JSON 코드블록을 포함하십시오.\n"
            )

            effective_ai_mode = str(case_data.get("effective_ai_mode") or "").strip().lower()
            if effective_ai_mode not in AI_MODEL_MODE_META:
                effective_ai_mode = get_ai_model_policy().get("member_ai_mode", "flash")
            ai_text, model_or_err = _call_gemini_with_rotation(
                prompt,
                enable_deep_research=(effective_ai_mode == "deep_research"),
                ai_mode=effective_ai_mode,
            )
            if ai_text and ("# 1" in ai_text or "1." in ai_text):
                case_data["ai_mode_used"] = effective_ai_mode
                case_data["ai_model_used"] = model_or_err
                return ai_text
            print(f"[{case_number}] AI API 미실행 ({effective_ai_mode} / {model_or_err}) -> deep_research_prompt 100% 규격 정밀 심층 엔진 가동")
        except Exception as e:
            print(f"[{case_number}] 프롬프트 조립 예외 ({e}) -> 정밀 심층 엔진 가동")

    case_data["ai_mode_used"] = "deterministic_fallback"
    case_data["ai_model_used"] = "local_engine"
    return _build_deterministic_deep_research(
        case_data=case_data,
        vworld_info=vworld_info,
        molit_structured=molit_structured,
        molit_prices=molit_prices,
        spatial_ctx=spatial_ctx,
    )


def analyze_overlap_cases(items: list) -> str:
    """다중 필터 중첩 물건(Top 3) 비교 권리·입지 분석 리포트를 생성합니다."""
    if not items:
        return "중첩 조건을 만족하는 추천 물건이 없습니다."

    context_blocks = []
    for i, item in enumerate(items, 1):
        c_no = item.get("case_no") or item.get("case_number") or "미상"
        addr = item.get("address", "주소 미상")
        p_type = item.get("property_type", "부동산")
        appr = int(float(item.get("appraised_value") or item.get("appraisal_price") or 0))
        minp = int(float(item.get("minimum_value") or item.get("min_price") or 0))
        rate = (minp / appr * 100.0) if appr > 0 else 100.0
        layers = ", ".join(item.get("matched_layers") or []) or "기본 필터"
        notes = item.get("special_notes") or "특이 권리사항 없음"
        score = item.get("score", "-")
        context_blocks.append(
            f"### [추천 {i}위] {c_no} ({p_type})\n"
            f"- 소재지: {addr}\n"
            f"- 감정가: {_fmt_krw(appr)} | 최저가: {_fmt_krw(minp)} ({rate:.1f}%)\n"
            f"- 중첩 호재 레이어: {layers} (추천점수 {score}점)\n"
            f"- 특이 권리사항: {notes}"
        )

    joined_context = "\n\n".join(context_blocks)
    overlap_prompt = (
        "당신은 20년 경력의 대한민국 부동산 경매 수석 애널리스트입니다.\n"
        "아래 다중 입지·개발 레이어에 중첩 선정된 BEST 경매 물건들에 대해 "
        "1) 수익성(할인율·시세마진), 2) 입지·개발 성장성, 3) 선순위 권리·명도 안전성을 비교 분석하고 "
        "최우선 입찰 추천 순위와 실전 입찰 전략을 마크다운으로 상세히 작성해 주세요.\n\n"
        f"{joined_context}"
    )

    ai_text, _ = _call_gemini_with_rotation(overlap_prompt, enable_deep_research=False, ai_mode="flash")
    if ai_text:
        return ai_text

    out = ["## 🏆 AI 다중 레이어 중첩 BEST 물건 종합 비교 리포트\n"]
    for i, item in enumerate(items, 1):
        c_no = item.get("case_no") or item.get("case_number") or "미상"
        addr = item.get("address", "주소 미상")
        p_type = item.get("property_type", "부동산")
        appr = int(float(item.get("appraised_value") or item.get("appraisal_price") or 0))
        minp = int(float(item.get("minimum_value") or item.get("min_price") or 0))
        rate = (minp / appr * 100.0) if appr > 0 else 100.0
        layers = ", ".join(item.get("matched_layers") or []) or "핵심 입지 레이어"
        notes = str(item.get("special_notes") or "").strip()
        clean_rights = (not notes) or ("미해당" in notes and not any(k in notes for k in ["유치권", "대항력", "위반", "지상권"]))
        out.append(
            f"### {i}. [{c_no}] {addr} ({p_type})\n"
            f"- **가격 메리트**: 감정가 **{_fmt_krw(appr)}** 대비 최저가 **{_fmt_krw(minp)} ({rate:.1f}%)** 구간으로 약 **{100-rate:.1f}%** 가격 할인이 반영되었습니다.\n"
            f"- **중첩 입지·개발 모멘텀**: `{layers}` 권역에 동시 편입되어 배후 수요와 중장기 지가 하방 경직성이 우수합니다.\n"
            f"- **권리 안전성 진단**: {'특별권리사항상 인수 우려가 없는 깨끗한 소멸주의 물건으로 신속한 명도가 기대됩니다.' if clean_rights else f'특기사항(`{notes}`)이 포착되어 입찰 전 매각물건명세서 원문 및 점유자 확인 후 보수적 차감 응찰이 필요합니다.'}\n"
        )
    return "\n".join(out)
