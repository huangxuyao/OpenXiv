import { useI18n } from "../i18n";
import { memo, useState } from "react";
import { ArrowUpRight, Crop as CropIcon, LoaderCircle, FileCheck2, FileText, Bookmark, Eye, MessageCircle, Quote, Star, ThumbsUp, Presentation, Trash2 } from "lucide-react";
import CollectionPopover from "./CollectionPopover";
import { coverUrl } from "../api/arxiv";
import { paperPath } from "../api/client";
import type { FeedItem, Paper } from "../types";

export function sourceLink(item: FeedItem) {
  if (item.arxiv_id) return `https://arxiv.org/abs/${item.arxiv_id}`;
  if (item.pdf_url && /^https?:\/\//i.test(item.pdf_url)) return item.pdf_url;
  if (item.source === "openalex") return item.paper_id?.match(/^https:\/\/openalex\.org\/W\d+$/i)?.[0];
  if (item.source === "semantic_scholar" && item.paper_id) return `https://www.semanticscholar.org/paper/${encodeURIComponent(item.paper_id)}`;
}

function Popularity({ item, heat }: { item: FeedItem; heat: number }) {
  const { t, locale } = useI18n();
  const compact = new Intl.NumberFormat(locale, { notation: "compact", maximumFractionDigits: 1 });
  const metrics = [
    { label: t("library.upvotes"), Icon: ThumbsUp, count: item.votes },
    { label: t("library.viewCount"), Icon: Eye, count: item.views },
    { label: t("library.cites"), Icon: Quote, count: item.citation_count },
    { label: t("library.comments"), Icon: MessageCircle, count: item.comments_count },
    { label: t("library.githubStars"), Icon: Star, count: item.github_stars },
    { label: t("library.bookmarks"), Icon: Bookmark, count: item.bookmarks_count },
  ].filter(metric => (metric.count ?? 0) > 0);
  if (!metrics.length) return null;
  const high = heat >= 65 || (item.votes ?? 0) >= 100 || (item.citation_count ?? 0) >= 1000;
  return <div className="card-metrics">
    {metrics.map(({ label, Icon, count }, index) => {
      const badge = index === 0 && (Icon === ThumbsUp || heat > 0 || high);
      return <span key={label} title={label} aria-label={label + " " + count}
        className={badge ? "heat-badge " + (high ? "high" : heat >= 30 ? "medium" : "") : undefined}>
        <Icon aria-hidden="true" />{compact.format(count ?? 0)}
        {badge && <i className="heat-meter" aria-hidden="true"><i style={{ width: Math.max(heat, 3) + "%" }} /></i>}
      </span>;
    })}
  </div>;
}

function PaperCard<T extends FeedItem | Paper>({ item: source, busy, disabled, heat, onOpen, onDelete }: {
  item: T;
  busy: boolean;
  disabled: boolean;
  heat: number;
  onOpen: (item: T) => void;
  onDelete?: () => void;
}) {
  const { t, locale } = useI18n();
  const item: FeedItem | Paper = source;
  const local = "id" in item ? item : null;
  const feed = "summary" in item ? item : item.source_item;
  const link = feed ? sourceLink(feed) : item.arxiv_id ? `https://arxiv.org/abs/${item.arxiv_id}` : undefined;
  const summary = feed?.summary || item.abstract;
  const localId = local?.id ?? feed?.local_paper_id;
  const coverSrc = localId ? paperPath(localId, "/cover") : feed ? coverUrl(feed) : undefined;
  const [failedCover, setFailedCover] = useState<string>();
  const openable = Boolean(localId || link);
  const month = item.published_date?.replaceAll("/", "-").slice(0, 7);
  const published = month && /^\d{4}-(0[1-9]|1[0-2])$/.test(month)
    ? new Date(month + "-01T00:00:00Z").toLocaleDateString(locale, { month: "short", year: "numeric", timeZone: "UTC" })
    : month || feed?.year;
  const open = () => {
    if (openable && !disabled && !window.getSelection()?.toString().trim()) onOpen(source);
  };
  return <article className={`paper-card${openable ? " openable" : ""}`}
    tabIndex={openable ? 0 : undefined} aria-label={item.title} aria-busy={busy || undefined}
    onClick={openable ? open : undefined} onKeyDown={e => {
      if (openable && e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
        e.preventDefault(); if (!e.repeat) open();
      }
    }}>
    {coverSrc && coverSrc !== failedCover && <div className="card-cover">
      <img key={coverSrc} src={coverSrc} alt="" loading="lazy" decoding="async" onError={() => setFailedCover(coverSrc)} />
    </div>}
    <div className="card-meta">
      <div className="card-identity">
        {link ? <a className="paper-id" href={link} target="_blank" rel="noreferrer"
          title={t("library.originalLink")} onClick={e => e.stopPropagation()}>
          <span>{item.arxiv_id ? `arXiv ${item.arxiv_id}` : feed?.venue || (feed?.source === "openalex" ? "OpenAlex" : t("library.originalPaper"))}</span><ArrowUpRight />
        </a> : <span className="paper-id"><FileText /><span>{localId ? t("library.localPdf") : feed?.source === "upload" || feed?.source === "url" ? t("library.deletedPdf") : feed?.venue || t("library.paper")}</span></span>}
        {busy && <LoaderCircle aria-label={t("library.opening")} className="spin" />}
      </div>
      <div className="card-dateline">{published && <span>{published}</span>}{feed?.topics?.[0] && <span className="card-topic">{feed.topics[0]}</span>}</div>
    </div>
    <div className="card-body">
      <h2 title={item.title}>{item.title}</h2>
      {item.authors.length > 0 && <p className="card-authors" title={item.authors.join(", ")}>{item.authors.join(", ")}</p>}
      {summary && <p className="card-summary">{summary}</p>}
    </div>
    {local && <div className="library-stats">
      <span>{t(local.page_count === 1 ? "library.onePage" : "library.somePages", { count: local.page_count })}</span>
      {local.message_count > 0 && <span title={t("library.messages")}><MessageCircle />{local.message_count}</span>}
      {local.crop_count > 0 && <span title={t("library.screenshots")}><CropIcon />{local.crop_count}</span>}
      {local.ppt_clip_count > 0 && <span title={t("library.slides")}><Presentation />{local.ppt_clip_count}</span>}
      {local.feishu_url && <a onClick={e => e.stopPropagation()} href={local.feishu_url} target="_blank" rel="noreferrer"><FileCheck2 />{t("library.archived")}</a>}
    </div>}
    <div className="card-actions">
      <div className="card-save-actions">
        <CollectionPopover item={item} />
        {onDelete && <button className="icon-btn delete-paper" aria-label={t("library.deleteHistory", { title: item.title })} title={t("library.deleteLocal")} disabled={disabled}
          onClick={e => { e.stopPropagation(); onDelete(); }}><Trash2 /></button>}
      </div>
      {feed && <Popularity item={feed} heat={heat} />}
    </div>
  </article>;
}

export default memo(PaperCard) as typeof PaperCard;
