import { createContext, useContext, useState, type ReactNode } from 'react'
import { useCachedQuery } from '../api/cache'
import { useI18n } from '../i18n'
import type { Settings } from '../types'

export const skillRoles = ['analysis', 'translation', 'archive'] as const
type Role = typeof skillRoles[number]
type Choices = Partial<Record<Role, string>>
interface Skill {
  id: string
  label: string
  label_en: string
  description: string
  description_en: string
  is_default: boolean
}
type Catalog = Record<Role, Skill[]>
interface Selection {
  catalog?: Catalog
  error: string
  retry: () => void
  settings: Settings | null
  choices: Choices
  choose: (role: Role, id: string) => void
}
const Context = createContext<Selection | null>(null)

export function SkillsProvider({ settings, children }: { settings: Settings | null; children: ReactNode }) {
  const { data: catalog, error, retry } = useCachedQuery<Catalog>('/api/skills')
  const [choices, setChoices] = useState<Choices>({})
  return <Context.Provider value={{ catalog, error, retry, settings, choices,
    choose: (role, id) => setChoices(previous => ({ ...previous, [role]: id })),
  }}>{children}</Context.Provider>
}

function useSkills() {
  const context = useContext(Context)
  if (!context) throw new Error('SkillsProvider is required')
  return context
}

export function useSkillSelection(role: Role): [string, (id: string) => void] {
  const { catalog, settings, choices, choose } = useSkills()
  const options = catalog?.[role]
  const preferred = choices[role] || settings?.[`${role}_skill`]
  const active = options?.find(item => item.id === preferred)
  const fallback = settings ? options?.find(item => item.is_default) : undefined
  return [active?.id ?? fallback?.id ?? '', id => choose(role, id)]
}

export function SkillSelector({ role, value, onChange, disabled, allowDefault }: {
  role: Role; value: string; onChange: (id: string) => void; disabled?: boolean; allowDefault?: boolean
}) {
  const { locale, t } = useI18n()
  const roleLabel = t(`skills.${role}`)
  const { catalog, error, retry } = useSkills()
  const options = catalog?.[role] ?? []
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
