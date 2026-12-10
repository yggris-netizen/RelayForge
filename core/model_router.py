from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class ModelRoute:
    role: str
    provider: str
    base_url: str
    model: str
    api_key: str
    max_output_tokens: int
    profile: str
    web_search: bool = False
    daily_free_limit_rpd: int = 0
    is_fallback: bool = False


DEFAULT_PROVIDERS: dict[str, dict[str, Any]] = {
    "ollama": {
        "base_url": "http://localhost:11434/v1",
        "api_key_env": "",
        "web_search": False,
        "daily_free_limit_rpd": 0,
    },
    "lmstudio": {
        "base_url": "http://localhost:1234/v1",
        "api_key_env": "",
        "web_search": False,
        "daily_free_limit_rpd": 0,
    },
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "api_key_env": "OPENROUTER_API_KEY",
        "web_search": True,
        "daily_free_limit_rpd": 50,
    },
        "openai": {
        "base_url": "https://api.openai.com/v1",
        "api_key_env": "OPENAI_API_KEY",
        "web_search": True,
        "daily_free_limit_rpd": 0,
    },
"deepseek": {
        "base_url": "https://api.deepseek.com/v1",
        "api_key_env": "DEEPSEEK_API_KEY",
        "web_search": True,
        "daily_free_limit_rpd": 200,
    },
    "qwen": {
        "base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        "api_key_env": "DASHSCOPE_API_KEY",
        "web_search": True,
        "daily_free_limit_rpd": 500,
    },
    "litellm": {
        "base_url": "http://localhost:4000/v1",
        "api_key_env": "LITELLM_MASTER_KEY",
        "web_search": False,
        "daily_free_limit_rpd": 0,
    },
    "nvidia": {
        "base_url": "https://integrate.api.nvidia.com/v1",
        "api_key_env": "NVIDIA_API_KEY",
        "web_search": False,
        "daily_free_limit_rpd": 1000,
    },
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "api_key_env": "GEMINI_API_KEY",
        "web_search": True,
        "daily_free_limit_rpd": 250,
    },
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "api_key_env": "GROQ_API_KEY",
        "web_search": False,
        "daily_free_limit_rpd": 1000,
    },
    "mistral": {
        "base_url": "https://api.mistral.ai/v1",
        "api_key_env": "MISTRAL_API_KEY",
        "web_search": False,
        "daily_free_limit_rpd": 500,
    },
}

SUGGESTED_MODELS: dict[str, list[str]] = {
    "deepseek": ["deepseek-chat", "deepseek-reasoner", "deepseek-coder"],
    "qwen": ["qwen-coder-plus", "qwen-plus", "qwen3-coder-plus", "qwen-max"],
    "openrouter": ["openrouter/free", "qwen/qwen3-coder:free", "deepseek/deepseek-r1:free"],
    "gemini": ["gemini-2.5-flash", "gemini-2.5-pro"],
    "groq": ["openai/gpt-oss-120b", "qwen/qwen3-32b", "llama-3.3-70b-versatile"],
    "mistral": ["codestral-latest", "devstral-small-latest"],
    "ollama": ["deepseek-r1:7b", "qwen2.5-coder:7b", "akdengi/saiga-llama3-8b:latest"],
    "lmstudio": ["local-model"],
    "litellm": ["default"],
}

LOCAL_PROVIDERS = {"ollama", "lmstudio"}
FREE_CLOUD_PROVIDERS = {"openrouter", "deepseek", "qwen", "gemini", "groq", "mistral", "litellm"}


def load_dotenv_file(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            values[key] = val
    return values


def load_project_config(project_dir: Path) -> dict[str, Any]:
    cfg_path = project_dir / "project.yaml"
    if not cfg_path.exists():
        return {}
    data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _resolve_api_key(
    provider_cfg: dict[str, Any],
    project_env: dict[str, str],
    env_overrides: dict[str, str] | None = None,
) -> str:
    env_name = str(provider_cfg.get("api_key_env") or "").strip()
    if not env_name:
        return "local-no-key"
    if env_overrides and env_overrides.get(env_name):
        return env_overrides[env_name].strip()
    if project_env.get(env_name):
        return project_env[env_name].strip()
    return os.environ.get(env_name, "").strip()


def count_today_requests(project_dir: Path, provider: str) -> int:
    db_path = project_dir / "memory" / "workspace.db"
    if not db_path.exists():
        return 0
    day_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT COUNT(*)
            FROM usage_log
            WHERE provider = ? AND created_at LIKE ?
            """,
            (provider, f"{day_prefix}%"),
        ).fetchone()
    return int(row[0]) if row else 0


def _dedupe_pairs(pairs: list[tuple[str, str, bool]]) -> list[tuple[str, str, bool]]:
    seen: set[tuple[str, str]] = set()
    result: list[tuple[str, str, bool]] = []
    for prov, mdl, is_fb in pairs:
        key = (prov, mdl)
        if key in seen:
            continue
        seen.add(key)
        result.append((prov, mdl, len(result) > 0 or is_fb))
    return result


def _expand_fallback_entries(
    raw_entries: object,
    default_provider: str,
    default_model: str,
) -> list[tuple[str, str, bool]]:
    if not isinstance(raw_entries, list):
        return []
    out: list[tuple[str, str, bool]] = []
    for item in raw_entries:
        if isinstance(item, dict):
            prov = str(item.get("provider") or default_provider).strip()
            mdl = str(item.get("model") or default_model).strip()
            if prov and mdl:
                out.append((prov, mdl, True))
        elif isinstance(item, str) and item.strip():
            s = item.strip()
            if "/" in s and s.split("/", 1)[0] in DEFAULT_PROVIDERS:
                prov, mdl = s.split("/", 1)
                out.append((prov.strip(), mdl.strip(), True))
            else:
                out.append((default_provider, s, True))
    return out


def build_role_routes(
    project_dir: Path,
    role: str,
    mode_override: str | None = None,
    base_url_override: str | None = None,
    env_overrides: dict[str, str] | None = None,
    require_web_search: bool = False,
    manual_provider: str | None = None,
    manual_model: str | None = None,
) -> list[ModelRoute]:
    cfg = load_project_config(project_dir)
    project_env = load_dotenv_file(project_dir / ".env")
    routing = cfg.get("routing") or {}
    providers_cfg: dict[str, dict[str, Any]] = {
        k: {**v} for k, v in DEFAULT_PROVIDERS.items()
    }
    for k, v in (routing.get("providers") or {}).items():
        if isinstance(v, dict):
            providers_cfg[k] = {**providers_cfg.get(k, {}), **v}

    role_cfg: dict[str, Any] = (routing.get("roles") or {}).get(role) or {}
    mode = (mode_override or routing.get("mode") or "hybrid").strip().lower()

    manual_cfg = (routing.get("manual_selection") or {}) if isinstance(routing.get("manual_selection"), dict) else {}
    sel_provider = (manual_provider or manual_cfg.get("provider") or "").strip()
    sel_model = (manual_model or manual_cfg.get("model") or "").strip()

    primary_provider = sel_provider or str(role_cfg.get("provider") or "ollama").strip()
    primary_model = sel_model or str(role_cfg.get("model") or "deepseek-r1:7b").strip()
    fallback_provider = str(role_cfg.get("fallback_provider") or primary_provider).strip()
    fallback_model = str(role_cfg.get("fallback_model") or primary_model).strip()
    max_tokens = int(role_cfg.get("max_output_tokens") or 1200)
    default_profile = str((cfg.get("project") or {}).get("context_profile_default") or "compact").strip()
    profile = str(role_cfg.get("profile") or default_profile).strip()
    role_web_search = bool(role_cfg.get("web_search", False) or require_web_search)

    extra_fallbacks = _expand_fallback_entries(
        role_cfg.get("fallback_models") or role_cfg.get("fallbacks"),
        default_provider=fallback_provider,
        default_model=fallback_model,
    )

    primary_pair = (primary_provider, primary_model, False)
    fallback_pair = (fallback_provider, fallback_model, True)
    all_fallbacks = [fallback_pair, *extra_fallbacks]

    if sel_provider or sel_model:
        pairs = _dedupe_pairs([primary_pair, *all_fallbacks])
    elif mode == "local-first":
        ordered: list[tuple[str, str, bool]] = []
        if primary_provider in LOCAL_PROVIDERS:
            ordered.append(primary_pair)
        if fallback_provider in LOCAL_PROVIDERS:
            ordered.append((fallback_provider, fallback_model, False))
        for prov, mdl, _ in extra_fallbacks:
            if prov in LOCAL_PROVIDERS:
                ordered.append((prov, mdl, False))
        ordered.extend([primary_pair, *all_fallbacks])
        pairs = _dedupe_pairs(ordered)
    elif mode == "cloud-first":
        ordered = []
        if primary_provider in FREE_CLOUD_PROVIDERS:
            ordered.append(primary_pair)
        if fallback_provider in FREE_CLOUD_PROVIDERS:
            ordered.append((fallback_provider, fallback_model, False))
        for prov, mdl, _ in extra_fallbacks:
            if prov in FREE_CLOUD_PROVIDERS:
                ordered.append((prov, mdl, False))
        ordered.extend([primary_pair, *all_fallbacks])
        pairs = _dedupe_pairs(ordered)
    else:
        pairs = _dedupe_pairs([primary_pair, *all_fallbacks])

    within_quota: list[ModelRoute] = []
    quota_exceeded: list[ModelRoute] = []

    for prov, mdl, is_fb in pairs:
        p_cfg = providers_cfg.get(prov, DEFAULT_PROVIDERS["ollama"])
        raw_url = base_url_override or p_cfg.get("base_url") or DEFAULT_PROVIDERS["ollama"]["base_url"]
        url = str(raw_url).rstrip("/")
        api_key = _resolve_api_key(p_cfg, project_env=project_env, env_overrides=env_overrides)
        limit_rpd = int(p_cfg.get("daily_free_limit_rpd") or 0)
        used_today = count_today_requests(project_dir, prov)
        over_daily_quota = limit_rpd > 0 and used_today >= limit_rpd
        prov_web = bool(p_cfg.get("web_search", False))
        effective_web = bool(role_web_search and prov_web)

        route = ModelRoute(
            role=role,
            provider=prov,
            base_url=url,
            model=mdl,
            api_key=api_key,
            max_output_tokens=max_tokens,
            profile=profile,
            web_search=effective_web,
            daily_free_limit_rpd=limit_rpd,
            is_fallback=bool(is_fb or over_daily_quota),
        )
        if over_daily_quota:
            quota_exceeded.append(route)
        else:
            within_quota.append(route)

    return [*within_quota, *quota_exceeded]
