import type { GroupedSection, SidebarConvRow } from '../hooks/useSidebarConversationsFeed'

function rowSearchBlob(row: SidebarConvRow): string {
  return [
    row.title,
    row.agentName,
    row.firstMessage,
    row.ecosystemName,
    row.ecosystemSlug,
    row.slug,
    String(row.id),
  ]
    .filter((v): v is string => typeof v === 'string' && v.length > 0)
    .join('\n')
    .toLowerCase()
}

/** Client-side filter over already-loaded sidebar conversation rows. */
export function filterSidebarConvRows(rows: SidebarConvRow[], query: string): SidebarConvRow[] {
  const t = query.trim().toLowerCase()
  if (!t) return rows
  return rows.filter((row) => rowSearchBlob(row).includes(t))
}

/** Filter grouped sections; drops empty ecosystem groups. */
export function filterGroupedSections(
  sections: GroupedSection[],
  query: string
): GroupedSection[] {
  const t = query.trim().toLowerCase()
  if (!t) return sections
  return sections
    .map((s) => ({
      ...s,
      items: filterSidebarConvRows(s.items, query),
    }))
    .filter((s) => s.items.length > 0)
}
