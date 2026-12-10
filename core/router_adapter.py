from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from core.model_router import ModelRoute, build_role_routes, count_today_requests


@dataclass(frozen=True)
class CandidateCall:
    provider: str
    base_url: str
    model: str
    api_key: str
    max_output_tokens: int
    profile: str
    web_search: bool
    daily_free_limit_rpd: int
    used_today: int
    is_fallback: bool


def resolve_candidates(
    project_dir: Path,
    role: str,
    mode_override: str | None = None,
    base_url_override: str | None = None,
    api_key_override: str | None = None,
    env_overrides: dict[str, str] | None = None,
    require_web_search: bool = False,
    manual_provider: str | None = None,
    manual_model: str | None = None,
) -> list[CandidateCall]:
    merged_env = dict(env_overrides or {})
    if api_key_override and api_key_override.strip():
        merged_env["RELAYFORGE_API_KEY_OVERRIDE"] = api_key_override.strip()
    routes: list[ModelRoute] = build_role_routes(
        project_dir=project_dir,
        role=role,
        mode_override=mode_override,
        base_url_override=base_url_override,
        env_overrides=merged_env or None,
        require_web_search=require_web_search,
        manual_provider=manual_provider,
        manual_model=manual_model,
    )
    out: list[CandidateCall] = []
    for r in routes:
        key = api_key_override.strip() if (api_key_override and api_key_override.strip()) else r.api_key
        used = count_today_requests(project_dir, r.provider)
        out.append(
            CandidateCall(
                provider=r.provider,
                base_url=r.base_url,
                model=r.model,
                api_key=key,
                max_output_tokens=r.max_output_tokens,
                profile=r.profile,
                web_search=r.web_search,
                daily_free_limit_rpd=r.daily_free_limit_rpd,
                used_today=used,
                is_fallback=r.is_fallback,
            )
        )
    return out