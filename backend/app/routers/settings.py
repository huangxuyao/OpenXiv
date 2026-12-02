from fastapi import APIRouter, HTTPException, Request

from ..config import masked
from ..schemas import Provider, ProviderTest, Settings, WikiTarget
from ..services import feishu, llm
from ..services.skills import SkillInfo, SkillRole

router = APIRouter()


@router.get("/skills", response_model=dict[SkillRole, list[SkillInfo]])
def get_skills(request: Request):
    return request.app.state.settings.skills.catalog()


@router.get("/settings")
def get_settings(request: Request):
    store = request.app.state.settings
    return store.public(store.read())


@router.put("/settings")
def put_settings(body: Settings, request: Request):
    return request.app.state.settings.update(body)


@router.post("/settings/test-provider")
async def test_provider(body: ProviderTest, request: Request):
    key = body.api_key.strip() if body.provider_type == "openai" else ""
    if body.provider_type == "openai" and (not key or key.startswith("sk-***")):
        # Only replay a stored credential to the URL that owns it.
        candidates = [p for p in request.app.state.settings.read().providers
                      if p.provider_type == "openai" and p.base_url.rstrip("/") == body.base_url.rstrip("/")
                      and p.key_matches_origin
                      and (not body.provider_id or p.id == body.provider_id)
                      and (not key or key == masked(p.api_key))]
        key = candidates[0].api_key if len(candidates) == 1 else ""
    try:
        provider = Provider(id="test", name="Test", provider_type=body.provider_type, base_url=body.base_url, api_key=key)
    except ValueError as exc:
        raise HTTPException(400, "Invalid provider base URL") from exc
    if provider.provider_type == "openai" and not key and not provider.is_loopback:
        raise HTTPException(400, "请在设置中填写此服务商的 API Key。")
    await llm.collect(provider, body.model, [llm.message("user", "Reply OK.")])
    return {"ok": True}


@router.post("/settings/test-feishu")
def test_feishu(body: WikiTarget):
    return feishu.resolve_wiki_target(body.wiki_url_or_token)
