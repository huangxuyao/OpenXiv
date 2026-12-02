import { Library, Compass, Moon, Settings2, Sun, Upload } from "lucide-react";

import BrandMark from "./BrandMark";
import { useI18n } from "../i18n";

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
  const { locale, toggleLocale, t } = useI18n();
  return <nav className="rail" aria-label={t("nav.main")}>
    <button className="brand" title={t("nav.home")} aria-label={t("nav.home")} onClick={onExplore}><BrandMark size={26} /></button>
    <div className="rail-group">
      <button aria-current={section === "explore" ? "page" : undefined} onClick={onExplore} title={t("nav.explore")} aria-label={t("nav.explore")}><Compass /></button>
      <button aria-current={section === "library" ? "page" : undefined} onClick={onLibrary} title={t("nav.library")} aria-label={t("nav.library")}><Library /></button>
      <button disabled={busy} onClick={onUpload} title={t("nav.upload")} aria-label={t("nav.upload")}><Upload /></button>
    </div>
    <div className="rail-group rail-bottom">
      <button className="rail-locale" onClick={toggleLocale} lang={locale === "zh" ? "en" : "zh-CN"}
        title={t("nav.switchLanguage")} aria-label={t("nav.switchLanguage")}>{locale === "zh" ? "EN" : "中"}</button>
      <button onClick={onTheme} title={t(light ? "nav.dark" : "nav.light")} aria-label={t(light ? "nav.dark" : "nav.light")}>{light ? <Moon /> : <Sun />}</button>
      <button onPointerEnter={onPreloadSettings} onFocus={onPreloadSettings} onClick={onSettings} title={t("nav.settings")} aria-label={t("nav.settings")}><Settings2 /></button>
    </div>
  </nav>;
}
