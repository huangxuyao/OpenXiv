from fastapi import APIRouter, Request

from ..schemas import Chat, GenerationChoice, Translation
from ..services import llm

router = APIRouter(prefix="/papers/{paper_id}")


@router.post("/overview/generate")
async def overview(paper_id: str, request: Request, body: GenerationChoice = GenerationChoice()):
    state = request.app.state
    paper = state.library.get(paper_id)
    skill = state.settings.resolve_skill("analysis", body.skill_id)
    provider, model = state.settings.resolve("chat_model", body.model_ref)

    def save(text):
        state.library.save_overview(paper_id, text)
        return {"overview": text}

    return llm.stream_response(provider, model, llm.overview_prompt(paper, skill, body.output_lang), save)


@router.post("/translate")
async def translate(paper_id: str, body: Translation, request: Request):
    state = request.app.state
    state.library.get(paper_id)
    skill = state.settings.resolve_skill("translation", body.skill_id)
    needs_vision = bool(body.crop_id)
    try:
        provider, model = state.settings.resolve("translation_model", body.model_ref, vision=needs_vision)
    except Exception:
        if needs_vision and body.model_ref is None:
            provider, model = state.settings.resolve("chat_model", None, vision=True)
        else:
            raise

    def save(text):
        return {"translation": state.library.save_translation(paper_id, body, text, model)}

    return llm.stream_response(provider, model, llm.translation_prompt(state.library, paper_id, body, skill), save)


@router.post("/chat")
async def chat(paper_id: str, body: Chat, request: Request):
    state = request.app.state
    paper = state.library.detail(paper_id)
    skill = state.settings.resolve_skill("analysis", body.skill_id)
    provider, model = state.settings.resolve("chat_model", body.model_ref, vision=bool(body.crop_id))
    prompt = llm.chat_prompt(state.library, paper, body, skill)

    def save(text):
        return {"message_id": state.library.save_turn(paper_id, body, text)}

    return llm.stream_response(provider, model, prompt, save)
