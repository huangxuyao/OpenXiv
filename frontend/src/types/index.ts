export interface ModelRef {
  provider_id: string;
  model: string;
}
export interface Provider {
  provider_type: "openai" | "claude_cli" | "codex_cli" | "gemini_cli" | "agy_cli";
  id: string;
  name: string;
  base_url: string;
  api_key: string;
  has_api_key?: boolean;
  models: string[];
  supports_vision: boolean;
}
export interface FeishuConfig {
  wiki_url: string;
  parent_node_token: string;
  space_id: string;
  target_title: string;
}
export interface Settings {
  analysis_skill?: string | null;
  translation_skill?: string | null;
  archive_skill?: string | null;
  providers: Provider[];
  translation_model: ModelRef | null;
  chat_model: ModelRef | null;
  archive_model: ModelRef | null;
  feishu: FeishuConfig;
}

interface Metadata {
  arxiv_id: string | null;
  title: string;
  authors: string[];
  abstract: string;
}
export interface FeedItem extends Metadata {
  source: "alphaxiv" | "hf" | "semantic_scholar" | "openalex" | Paper["source"];
  summary: string;
  published_date?: string | null;
  venue?: string | null;
  topics?: string[];
  image_url?: string | null;
  github_url?: string | null;
  github_stars?: number | null;
  comments_count?: number | null;
  bookmarks_count?: number | null;
  votes?: number | null;
  views?: number | null;
  paper_id?: string | null;
  year?: number | null;
  citation_count?: number | null;
  pdf_url?: string | null;
  item_key?: string;
  local_paper_id?: string | null;
  collection_ids?: string[];
  collection_names?: string[];
}
export interface Feed {
  items: FeedItem[];
  total_count?: number | null;
  has_more?: boolean;
  degraded: boolean;
  message: string | null;
  stale: boolean;
}
export interface Paper extends Metadata {
  source_item?: FeedItem | null;
  id: string;
  source: "arxiv" | "upload" | "url";
  published_date: string | null;
  page_count: number;
  pdf_path: string;
  markdown_path: string;
  created_at: string;
  updated_at: string;
  message_count: number;
  translation_count?: number;
  highlight_count: number;
  crop_count: number;
  ppt_clip_count: number;
  feishu_url: string | null;
}
export type Rect = Record<string, number> | [number, number, number, number];
export interface Highlight {
  id: string;
  paper_id: string;
  page: number;
  rects: Rect[];
  text: string;
  note: string;
  color: string;
}
export interface Crop {
  id: string;
  paper_id: string;
  page: number;
  bbox: Rect;
  caption: string;
  is_ppt_clip: boolean;
}
export interface Attachment {
  quote_text?: string;
  quote_page?: number;
  crop_id?: string;
}
export type AssistantTab = "chat" | "translate";
export interface TranslationRequest {
  target_lang?: string;
  text?: string;
  crop_id?: string;
  page?: number;
}
export interface TranslationItem {
  id: string;
  paper_id: string;
  page: number | null;
  source_text: string;
  crop_id: string | null;
  translated_text: string;
  target_lang: string;
  model: string;
  created_at: string;
}
export interface Message {
  id: string;
  paper_id: string;
  role: "user" | "assistant";
  content: string;
  quote_text: string | null;
  quote_page: number | null;
  crop_id: string | null;
  attached_paper_ids: string[];
  created_at: string;
}
export interface PaperDetail extends Paper {
  overview: string;
  highlights: Highlight[];
  crops: Crop[];
  messages: Message[];
  translations: TranslationItem[];
}

export interface UrlImport {
  source_item?: FeedItem;
  url: string;
  title: string;
  authors: string[];
  abstract: string;
  published_date?: string | null;
}


export interface PaperPreview {
  source_item?: FeedItem;
  arxiv_id: string;
  title?: string;
  authors?: string[];
  abstract?: string;
  published_date?: string | null;
  cover_url?: string;
}
