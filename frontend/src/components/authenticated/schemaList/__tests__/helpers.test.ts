import { describe, expect, it } from 'vitest'
import type { ListContext, ListSchema } from '../types'
import {
  applyFilters,
  applySearch,
  applySort,
  deriveRows,
  paginate,
  visibleColumns,
} from '../helpers'
import { describeListSchema } from '../describe'

interface Invite {
  id: string
  email: string
  role: string
  age: number
  active: boolean
}

const ROWS: Invite[] = [
  { id: '1', email: 'zoe@x.org', role: 'admin', age: 30, active: true },
  { id: '2', email: 'amy@x.org', role: 'member', age: 22, active: false },
  { id: '3', email: 'bob@y.org', role: 'member', age: 40, active: true },
]

const schema: ListSchema<Invite> = {
  entity: 'invite',
  getRowKey: (r) => r.id,
  columns: [
    { key: 'email', label: 'Email', sortable: true },
    { key: 'role', label: 'Role', type: 'chip' },
    { key: 'age', label: 'Age', sortable: true },
    {
      key: 'secret',
      label: 'Secret',
      visibleWhen: (c) => !!c.viewer?.isSuperuser,
    },
  ],
  search: { fields: [(r) => r.email] },
  filters: [
    {
      key: 'role',
      label: 'Role',
      options: [
        { value: 'admin', label: 'Admin' },
        { value: 'member', label: 'Member' },
      ],
      predicate: (r, v) => r.role === v,
    },
  ],
  sort: { default: { key: 'email', dir: 'asc' } },
  pagination: { pageSize: 2 },
}

const ctx = (over: Partial<ListContext> = {}): ListContext => ({
  entity: null,
  mode: 'view',
  ...over,
})

describe('applySearch', () => {
  it('matches case-insensitively across search fields; empty query passes all', () => {
    expect(applySearch(ROWS, schema.search!.fields, 'AMY').map((r) => r.id)).toEqual(['2'])
    expect(applySearch(ROWS, schema.search!.fields, '  ')).toHaveLength(3)
  })
})

describe('applyFilters', () => {
  it('applies a predicate; empty value means all', () => {
    expect(applyFilters(ROWS, schema.filters, { role: 'member' }).map((r) => r.id)).toEqual(['2', '3'])
    expect(applyFilters(ROWS, schema.filters, { role: '' })).toHaveLength(3)
  })
})

describe('applySort', () => {
  it('sorts by a column ascending/descending and is stable on missing key', () => {
    const asc = applySort(ROWS, schema.columns, 'age', 'asc').map((r) => r.age)
    expect(asc).toEqual([22, 30, 40])
    const desc = applySort(ROWS, schema.columns, 'age', 'desc').map((r) => r.age)
    expect(desc).toEqual([40, 30, 22])
    expect(applySort(ROWS, schema.columns, null, 'asc')).toHaveLength(3)
  })
})

describe('paginate', () => {
  it('slices by page; no page size returns all', () => {
    expect(paginate(ROWS, 0, 2).map((r) => r.id)).toEqual(['1', '2'])
    expect(paginate(ROWS, 1, 2).map((r) => r.id)).toEqual(['3'])
    expect(paginate(ROWS, 0, undefined)).toHaveLength(3)
  })
})

describe('visibleColumns', () => {
  it('hides a column whose visibleWhen fails for the viewer', () => {
    expect(visibleColumns(schema, ctx()).map((c) => c.key)).not.toContain('secret')
    expect(
      visibleColumns(schema, ctx({ viewer: { isSuperuser: true } })).map((c) => c.key),
    ).toContain('secret')
  })
})

describe('deriveRows', () => {
  it('runs the full pipeline and reports counts + the page slice', () => {
    const out = deriveRows(schema, ctx(), ROWS, {
      query: '',
      filterValues: { role: 'member' },
      sortKey: 'age',
      sortDir: 'desc',
      page: 0,
    })
    expect(out.total).toBe(2)
    expect(out.totalPages).toBe(1)
    expect(out.page.map((r) => r.age)).toEqual([40, 22])
  })
})

describe('describeListSchema', () => {
  it('emits a list descriptor honouring visibility, with filters + sortable flags', () => {
    const d = describeListSchema(schema, ctx())
    expect(d.kind).toBe('list')
    expect(d.entity).toBe('invite')
    expect(d.columns?.map((c) => c.name)).toEqual(['email', 'role', 'age'])
    expect(d.columns?.find((c) => c.name === 'email')?.sortable).toBe(true)
    expect(d.columns?.find((c) => c.name === 'role')?.type).toBe('chip')
    expect(d.filters?.[0]?.options?.map((o) => o.value)).toEqual(['admin', 'member'])
  })

  it('advertises the superuser-only column when the viewer is a superuser', () => {
    const d = describeListSchema(schema, ctx({ viewer: { isSuperuser: true } }))
    expect(d.columns?.map((c) => c.name)).toContain('secret')
  })
})
