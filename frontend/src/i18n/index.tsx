import { createContext, useCallback, useContext, useLayoutEffect, useMemo, useState, type ReactNode } from 'react'
import { libraryMessages } from './library'
import { readerMessages } from './reader'
import { settingsMessages } from './settings'

export type Locale = 'zh' | 'en'

const messages = {
  ...libraryMessages, ...readerMessages, ...settingsMessages,
  'library.archived': ['已归档到飞书 / Lark', 'Archived to Lark / Feishu'],
  'nav.main': ['主导航', 'Main navigation'],
  'nav.home': ['OpenXiv 首页', 'OpenXiv home'],
  'nav.explore': ['探索', 'Explore'],
  'nav.library': ['文献库', 'Library'],
  'nav.upload': ['上传 PDF', 'Upload PDF'],
  'nav.dark': ['切换深色主题', 'Switch to dark theme'],
  'nav.light': ['切换浅色主题', 'Switch to light theme'],
  'nav.settings': ['设置', 'Settings'],
  'nav.switchLanguage': ['Switch to English', '切换为中文'],
  'app.choosePdf': ['选择 PDF 文件', 'Choose a PDF file'],
  'app.dismiss': ['关闭提示', 'Dismiss notification'],
  'app.invalidArxiv': ['请输入有效的 arXiv ID 或论文链接。', 'Enter a valid arXiv ID or paper link.'],
  'app.settingsError': ['无法读取设置 · {detail}', 'Could not load settings · {detail}'],
  'app.uploading': ['正在导入并解析 PDF…', 'Importing and parsing PDF…'],
  'app.downloading': ['正在下载并解析 PDF…', 'Downloading and parsing PDF…'],
  'skills.analysis': ['分析技能', 'Analysis skill'],
  'skills.translation': ['翻译技能', 'Translation skill'],
  'skills.archive': ['归档技能', 'Archive skill'],
  'skills.retry': ['重新加载{role}', 'Reload skills · {role}'],
  'skills.default': ['跟随默认', 'Use default'],
  'skills.loading': ['正在加载…', 'Loading…'],
} as const satisfies Record<string, readonly [string, string]>

export type MessageKey = keyof typeof messages
export type Translate = (key: MessageKey, vars?: Record<string, string | number>) => string

function initialLocale(): Locale {
  try {
    const saved = localStorage.getItem('openxiv-locale')
    if (saved === 'zh' || saved === 'en') return saved
  } catch { /* Storage is optional. */ }
  return navigator.language?.toLowerCase().startsWith('zh') ? 'zh' : 'en'
}

interface I18n {
  locale: Locale
  setLocale: (locale: Locale) => void
  toggleLocale: () => void
  t: Translate
}
const Context = createContext<I18n | null>(null)

export function LocaleProvider({ children }: { children: ReactNode }) {
  const [locale, setLocale] = useState<Locale>(initialLocale)
  useLayoutEffect(() => {
    document.documentElement.lang = locale === 'zh' ? 'zh-CN' : 'en'
    try { localStorage.setItem('openxiv-locale', locale) } catch { /* In-memory switching still works. */ }
  }, [locale])

  const toggleLocale = useCallback(() => setLocale(previous => previous === 'zh' ? 'en' : 'zh'), [])
  const t = useCallback<Translate>((key, vars) => {
    const template = messages[key][locale === 'zh' ? 0 : 1]
    return vars ? template.replace(/\{(\w+)\}/g, (match, name) => String(vars[name] ?? match)) : template
  }, [locale])
  const value = useMemo(() => ({ locale, setLocale, toggleLocale, t }), [locale, toggleLocale, t])
  return <Context.Provider value={value}>{children}</Context.Provider>
}

export function useI18n() {
  const value = useContext(Context)
  if (!value) throw new Error('LocaleProvider is required')
  return value
}
