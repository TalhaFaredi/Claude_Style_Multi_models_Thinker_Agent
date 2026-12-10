"""Health, configuration, models, settings, usage, skills, tools and the cost estimate."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app import files, memory, prompts, skills, tools
from app.api.common import defaults
from app.api.schemas import EstimateRequest
from app.core import db, usage
from app.core.config import APP_VERSION, LIMITS
from app.llm import QUALITY_PRESETS, registry
from app.pipeline import estimate as estimator

router = APIRouter()


def reading_usage() -> dict:
    row = db.one("SELECT COALESCE(SUM(cost),0) usd FROM calls WHERE ts>=? AND (stage LIKE 'file:%' OR stage LIKE 'embed:%')", (usage.month_start(),))
    spent = float(row["usd"])
    budget = float(memory.get_settings()["monthBudget"])
    percent = round(spent / budget * 100) if budget > 0 else (100 if spent else 0)
    return {"readingUsd": round(spent, 6), "readingBudgetPercent": percent, "readingAlarm": percent >= 80}


@router.get("/health")
async def health():
    return {"ok": True, "version": APP_VERSION}


@router.get("/api/config")
async def get_config():
    return {
        "version": APP_VERSION, "defaults": defaults(), "qualityPresets": QUALITY_PRESETS,
        "limits": {"minAgents": LIMITS.min_agents, "maxAgents": LIMITS.max_agents, "minRounds": LIMITS.min_rounds, "maxRounds": LIMITS.max_rounds,
                   "maxToolCalls": LIMITS.max_tool_calls, "maxRetries": LIMITS.max_retries, "maxReplans": LIMITS.max_replans, "maxPlanSteps": LIMITS.max_plan_steps},
        "providers": registry.provider_status, "readers": files.reader_availability(), "tools": tools.availability(),
        "capabilities": {"codeSandbox": any(t["name"] == "run_code" and t["available"] for t in tools.availability()),
                         "zipPassword": True, "embeddings": bool(db.get_setting("embeddings", True)), "webSearch": True},
        "settings": memory.get_settings(), "monthUsd": round(usage.month_spent(), 6), **reading_usage(),
    }


@router.get("/api/models")
async def list_models(q: str = "", all: bool = False, provider: str = ""):
    # The full catalog is the default. Keep `all` accepted for older clients.
    return [m.to_api() for m in registry.list(q[:100], include_all=True, provider=provider)]


@router.get("/api/prompts")
async def list_prompts():
    """Static shipped templates for review; never the rendered messages of a private run."""
    return {"version": APP_VERSION, "templates": prompts.catalog()}


@router.get("/v1/prompts")
async def list_prompts_v1():
    """specs/contracts/14 /v1/prompts: shipped templates with role, layer, placeholders and version (sha256 of the file)."""
    import hashlib
    import re
    out = []
    for t in prompts.catalog():
        raw = (prompts.PROMPTS_DIR / f"{t['id']}.md").read_bytes()
        header = re.match(rb"\s*<!--(.*?)-->", raw, re.S)
        layer = re.search(r"Layer:\s*([^|]+)", header.group(1).decode("utf-8", "replace")) if header else None
        out.append({"name": t["id"], "role": t["role"], "layer": layer.group(1).strip() if layer else "",
                    "placeholders": sorted(prompts.placeholders(t["id"])), "version": hashlib.sha256(raw).hexdigest(), "text": t["content"]})
    return out


@router.post("/api/providers/refresh")
async def refresh_providers():
    await registry.load(force=True)
    return await registry.probe_providers()


@router.get("/api/settings")
async def get_settings():
    return memory.get_settings()


@router.put("/api/settings")
async def put_settings(patch: dict):
    try:
        return memory.update_settings(patch)
    except ValueError as error:
        raise HTTPException(422, str(error))


@router.get("/api/usage")
async def get_usage():
    return {**usage.report(), "monthBudget": memory.get_settings()["monthBudget"], **reading_usage()}


@router.get("/api/skills")
async def list_skills():
    return skills.catalog()


@router.get("/api/tools")
async def list_tools():
    return tools.availability()


@router.post("/api/estimate")
async def post_estimate(body: EstimateRequest):
    req = {"mode": body.mode, "prompt": body.prompt, "simple": body.simple.model_dump(), "team": body.team.clamped(), "runIn": body.runIn, "planModel": body.planModel}
    out = await estimator.estimate(req, body.chatId)
    if body.chatId and memory.get_chat(body.chatId):
        out["context"] = await memory.meter(body.chatId, body.simple.model)
    return out
