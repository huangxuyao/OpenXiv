import { createContext, useContext, useState, type ReactNode } from 'react'
import { useCachedQuery } from '../api/cache'
import { useI18n } from '../i18n'
import type { ArchiveFormat, Settings, SkillInfo } from '../types'

export const skillRoles = ['analysis', 'translation', 'archive'] as const
type Role = typeof skillRoles[number]
type ChoiceKey = Role | `archive/${ArchiveFormat}`
type Choices = Partial<Record<ChoiceKey, string>>
type Catalog = Record<Role, SkillInfo[]>
interface Selection {
  catalog?: Catalog
  error: string
  retry: () => void
  settings: Settings | null
  choices: Choices
  choose: (key: ChoiceKey, id: string) => void
}
const Context = createContext<Selection | null>(null)

export function SkillsProvider({ settings, children }: { settings: Settings | null; children: ReactNode }) {
  const { data: catalog, error, retry } = useCachedQuery<Catalog>('/api/skills')
  const [choices, setChoices] = useState<Choices>({})
  return <Context.Provider value={{ catalog, error, retry, settings, choices,
    choose: (key, id) => setChoices(previous => ({ ...previous, [key]: id })),
  }}>{children}</Context.Provider>
}

function useSkills() {
  const context = useContext(Context)
  if (!context) throw new Error('SkillsProvider is required')
  return context
}

function matchingSkills(catalog: Catalog | undefined, role: Role, format?: ArchiveFormat) {
  const skills = catalog?.[role] ?? []
  return role === 'archive' && format
    ? skills.filter(skill => !skill.formats?.length || skill.formats.includes(format))
    : skills
}

export function useSkillSelection(role: Role, format?: ArchiveFormat): [string, (id: string) => void] {
  const { catalog, settings, choices, choose } = useSkills()
  const options = matchingSkills(catalog, role, format)
  const key: ChoiceKey = role === 'archive' && format ? `archive/${format}` : role
  const preferred = choices[key] || (key === role ? settings?.[`${role}_skill`] : undefined)
  const active = options.find(item => item.id === preferred)
  const fallback = key !== role ? options[0] : settings ? options.find(item => item.is_default) : undefined
  return [active?.id ?? fallback?.id ?? '', id => choose(key, id)]
}

export function SkillSelector({ role, value, onChange, disabled, allowDefault, format }: {
  role: Role; value: string; onChange: (id: string) => void; disabled?: boolean; allowDefault?: boolean; format?: ArchiveFormat
}) {
  const { locale, t } = useI18n()
  const roleLabel = t(`skills.${role}`)
  const { catalog, error, retry } = useSkills()
  const options = matchingSkills(catalog, role, format)
  const selected = options.find(skill => skill.id === value)
  if (error) return <button type="button" className="btn" title={error} onClick={retry}>{t('skills.retry', { role: roleLabel })}</button>
  return <label className="skill-selector" title={locale === 'en' ? selected?.description_en ?? selected?.description : selected?.description}>
    <span>{roleLabel}</span>
    <select aria-label={roleLabel} value={selected?.id ?? ''} disabled={disabled || !options.length}
      onChange={event => onChange(event.target.value)}>
      {(allowDefault || !selected) && <option value="">{t(catalog ? 'skills.default' : 'skills.loading')}</option>}
      {options.map(skill => <option key={skill.id} value={skill.id}>{locale === 'en' ? skill.label_en ?? skill.label : skill.label}</option>)}
    </select>
  </label>
}
