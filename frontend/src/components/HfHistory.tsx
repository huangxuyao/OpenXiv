import { ChevronLeft, ChevronRight } from "lucide-react";

const periods = { day: "按天", week: "按周", month: "按月" } as const;
const sorts = { upvotes: "赞最多", trending: "热门", comments: "评论", stars: "Stars" } as const;

export interface HfFilter {
  period: keyof typeof periods;
  sort: keyof typeof sorts;
  day: string;
}

function today() {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

function periodLabel(period: HfFilter["period"], day: string) {
  if (period === "day") return day;
  if (period === "month") return day.slice(0, 7);
  // The Thursday of an ISO week determines its week-year, including at New Year.
  const thursday = new Date(day + "T00:00:00Z");
  thursday.setUTCDate(thursday.getUTCDate() + 4 - (thursday.getUTCDay() || 7));
  const year = thursday.getUTCFullYear();
  const week = 1 + Math.floor((thursday.getTime() - Date.UTC(year, 0, 1)) / 604800000);
  return year + "-W" + String(week).padStart(2, "0");
}

export function hfQuery({ period, sort, day }: HfFilter) {
  const params = new URLSearchParams({ period, sort, limit: "30" });
  // Omitting the date selects the current period and enables HF's trending ranking.
  if (day) params.set("date", periodLabel(period, day));
  return params.toString();
}

export default function HfHistory({ value, onChange }: { value: HfFilter; onChange: (v: HfFilter) => void }) {
  const currentDay = today();
  const { period, sort } = value;
  const anchor = value.day || currentDay;
  const label = periodLabel(period, anchor);
  const latest = periodLabel(period, currentDay);
  function step(amount: number) {
    const date = new Date(anchor + "T00:00:00Z");
    if (period === "month") date.setUTCMonth(date.getUTCMonth() + amount, 1);
    else date.setUTCDate(date.getUTCDate() + amount * (period === "week" ? 7 : 1));
    const next = date.toISOString().slice(0, 10);
    onChange({ ...value, day: periodLabel(period, next) >= latest ? "" : next });
  }
  return <div className="feed-filters">
    <div className="feed-pills" role="group" aria-label="HF 时间范围">
      {(Object.keys(periods) as HfFilter["period"][]).map(key => <button key={key} aria-pressed={period === key}
        onClick={() => onChange({ ...value, period: key })}>{periods[key]}</button>)}
    </div>
    <div className="period-stepper">
      <button className="icon-btn" aria-label="上一期" onClick={() => step(-1)}><ChevronLeft /></button>
      {period === "week" ? <span>{label}</span> :
        <input aria-label={period === "day" ? "选择日期" : "选择月份"} type={period === "day" ? "date" : "month"}
          value={label} max={latest} onChange={e => {
            const selected = e.target.value;
            if (selected && selected <= latest && e.target.validity.valid)
              onChange({ ...value, day: selected === latest ? "" : period === "month" ? selected + "-01" : selected });
          }} />}
      <button className="icon-btn" aria-label="下一期" disabled={label >= latest} onClick={() => step(1)}><ChevronRight /></button>
    </div>
    <div className="feed-pills" role="group" aria-label="HF 排序">
      {(Object.keys(sorts) as HfFilter["sort"][]).map(key => <button key={key} aria-pressed={sort === key}
        onClick={() => onChange({ ...value, sort: key })}>{sorts[key]}</button>)}
    </div>
  </div>;
}
