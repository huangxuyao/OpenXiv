import { Library, Compass, Moon, Settings2, Sun, Upload } from "lucide-react";

interface Props {
  section: "explore" | "library" | "reader";
  light: boolean;
  busy: boolean;
  onExplore: () => void;
  onLibrary: () => void;
  onUpload: () => void;
  onTheme: () => void;
  onPreloadSettings: () => void;
  onSettings: () => void;
}

export default function IconRail({ section, light, busy, onExplore, onLibrary, onUpload, onTheme, onPreloadSettings, onSettings }: Props) {
  return <nav className="rail" aria-label="主导航">
    <button className="brand" title="OpenXiv 首页" aria-label="OpenXiv 首页" onClick={onExplore}>Ox</button>
    <div className="rail-group">
      <button aria-current={section === "explore" ? "page" : undefined} onClick={onExplore} title="探索" aria-label="探索"><Compass /></button>
      <button aria-current={section === "library" ? "page" : undefined} onClick={onLibrary} title="文献库" aria-label="文献库"><Library /></button>
      <button disabled={busy} onClick={onUpload} title="上传 PDF" aria-label="上传 PDF"><Upload /></button>
    </div>
    <div className="rail-group rail-bottom">
      <button onClick={onTheme} title={light ? "切换深色主题" : "切换浅色主题"} aria-label={light ? "切换深色主题" : "切换浅色主题"}>{light ? <Moon /> : <Sun />}</button>
      <button onPointerEnter={onPreloadSettings} onFocus={onPreloadSettings} onClick={onSettings} title="设置" aria-label="设置"><Settings2 /></button>
    </div>
  </nav>;
}
