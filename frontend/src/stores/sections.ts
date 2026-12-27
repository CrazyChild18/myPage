export const sections = [
  { id: 'plan', label: '行程规划', icon: 'route' },
  { id: 'overview', label: '旅行总览', icon: 'calendar-days' },
  { id: 'expenses', label: '费用', icon: 'wallet' },
  { id: 'checklist', label: '清单', icon: 'list-checks' },
  { id: 'attachments', label: '附件', icon: 'paperclip' },
] as const
export type Section = (typeof sections)[number]['id']

export function initialSection(value?: string): Section {
  return sections.find((s) => s.id === value)?.id ?? 'plan'
}
export function legacySection(tab?: string): Section {
  return tab === '2' ? 'attachments' : tab === '1' ? 'checklist' : 'expenses'
}

// Keep a single workspace history entry. Reloading an H5 link restores its active section.
export function workspacePath(path: string, section: Section, owner = '') {
  const [base, query] = path.split('?')
  const params = new URLSearchParams(query)
  for (const key of ['owner', 'section', 'item', 'tab']) params.delete(key)
  if (section !== 'plan') params.set('section', section)
  if (section === 'attachments' && owner) params.set('owner', owner)
  return base + '?' + params.toString()
}
