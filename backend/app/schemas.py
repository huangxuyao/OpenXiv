from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")]
Page = Annotated[int, Field(ge=1)]
Rect = dict[str, float] | Annotated[list[float], Field(min_length=4, max_length=4)]


class ModelRef(BaseModel):
    provider_id: Identifier
    model: Text


ProviderType = Literal["openai", "claude_cli", "codex_cli", "gemini_cli", "agy_cli"]
TEXT_ONLY_PROVIDERS = frozenset({"claude_cli", "gemini_cli"})


class Provider(BaseModel):
    id: Identifier
    name: Text
    provider_type: ProviderType = "openai"
    base_url: str = ""
    api_key: str = ""
    api_key_origin: str = ""
    models: list[Text] = Field(default_factory=list)
    supports_vision: bool = False

    @model_validator(mode="after")
    def validate_provider(self):
        if self.provider_type != "openai":
            if self.provider_type in TEXT_ONLY_PROVIDERS:
                self.supports_vision = False
            return self
        self.base_url = self.base_url.strip()
        url = urlsplit(self.base_url)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None or url.query or url.fragment:
            raise ValueError("Expected an HTTP(S) provider base URL")
        # Validate a nonnumeric or out-of-range port while parsing the settings form.
        _ = url.port
        return self

    @property
    def origin(self):
        if self.provider_type != "openai":
            return ""
        url = urlsplit(self.base_url)
        port = url.port if url.port is not None else (443 if url.scheme == "https" else 80)
        host = f"[{url.hostname}]" if ":" in url.hostname else url.hostname
        return f"{url.scheme}://{host}:{port}"

    @property
    def key_matches_origin(self):
        return not self.api_key_origin or self.api_key_origin == self.origin

    @property
    def is_loopback(self):
        host = urlsplit(self.base_url).hostname or ""
        return host.rstrip(".").lower() in {"localhost", "127.0.0.1", "::1"}


class FeishuConfig(BaseModel):
    wiki_url: str = ""
    parent_node_token: str = ""
    space_id: str = ""
    target_title: str = ""


class Settings(BaseModel):
    providers: list[Provider] = Field(default_factory=list)
    translation_model: ModelRef | None = None
    chat_model: ModelRef | None = None
    archive_model: ModelRef | None = None
    analysis_skill: Identifier | None = None
    translation_skill: Identifier | None = None
    archive_skill: Identifier | None = None
    feishu: FeishuConfig = Field(default_factory=FeishuConfig)

    @field_validator("providers")
    @classmethod
    def unique_ids(cls, value):
        if len({p.id for p in value}) != len(value):
            raise ValueError("Provider IDs must be unique")
        return value


class ProviderTest(BaseModel):
    provider_id: Identifier | None = None
    provider_type: ProviderType = "openai"
    base_url: str = ""
    api_key: str = ""
    model: Text


class WikiTarget(BaseModel):
    wiki_url_or_token: str


ItemKey = Annotated[str, StringConstraints(min_length=1, max_length=8192, pattern=r"^[^\x00-\x1f\x7f]+$")]


class UpdateCollection(BaseModel):
    name: str | None = None
    parent_id: Identifier | None = None


class SavedPaper(BaseModel):
    item_key: ItemKey
    paper_id: str | None = None
    arxiv_id: str | None = None
    source: Text
    title: Text
    authors: list[str] = Field(default_factory=list)
    abstract: str = ""
    summary: str = ""
    published_date: str | None = None
    year: int | None = None
    image_url: str | None = None
    pdf_url: str | None = None
    venue: str | None = None
    topics: list[str] = Field(default_factory=list)
    votes: int | None = None
    views: int | None = None
    citation_count: int | None = None
    github_stars: int | None = None
    comments_count: int | None = None


class CreateCollection(BaseModel):
    name: str
    parent_id: Identifier | None = None
    paper: SavedPaper | None = None


class IngestMetadata(BaseModel):
    source_item: SavedPaper | None = None
    title: str | None = None
    authors: list[str] | None = None
    abstract: str | None = None
    published_date: str | None = None


class ArxivInput(IngestMetadata):
    input: str


class UrlInput(IngestMetadata):
    url: Text


class Highlight(BaseModel):
    page: Page
    text: Text
    rects: list[Rect]
    note: str = ""
    color: str = "yellow"


class Crop(BaseModel):
    page: Page
    bbox: Rect
    image_base64: str
    caption: str = ""
    is_ppt_clip: bool = False


class CropEdit(BaseModel):
    caption: str | None = None
    is_ppt_clip: bool | None = None


class ModelChoice(BaseModel):
    model_ref: ModelRef | None = None
    skill_id: Identifier | None = None


class Translation(ModelChoice):
    text: str = ""
    crop_id: Identifier | None = None
    page: Page | None = None
    target_lang: Text = "zh"

    @model_validator(mode="after")
    def require_content(self):
        if not self.text.strip() and not self.crop_id:
            raise ValueError("Select text or a crop to translate")
        return self


class GenerationChoice(ModelChoice):
    output_lang: Literal["zh", "en"] = "zh"


class Chat(GenerationChoice):
    message: Text
    quote_text: str = ""
    quote_page: Page | None = None
    crop_id: Identifier | None = None
    attached_paper_ids: list[Identifier] = Field(default_factory=list, max_length=32)


ArchiveFormat = Literal["lark", "pptx", "docx", "markdown"]


class ArchiveDraft(GenerationChoice):
    format: ArchiveFormat = "lark"
    include_crop_ids: list[Identifier] | None = None


class ArchiveContent(BaseModel):
    title: Text
    markdown: str = ""
    deck: dict | None = None
    crop_ids: list[Identifier] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_content(self):
        if not self.markdown.strip() and not self.deck:
            raise ValueError("Provide Markdown or a slide deck to archive")
        return self


class ArchivePublish(ArchiveContent):
    parent_node_token: str | None = None
