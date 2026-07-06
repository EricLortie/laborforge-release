import { describeFields, type SurfaceDescriptor } from '../surface'
import type { EditorContext, EditorSchema } from './types'
import { visibleSections } from './validation'

/**
 * The editor's half of the agent-interaction contract: emit a machine-readable
 * `SurfaceDescriptor` of the fields an agent can fill on this editor, given the
 * current context (so hidden-by-variant sections aren't advertised). Stays in
 * lock-step with what actually renders by reusing `visibleSections`.
 */
export function describeEditorSchema<V, E>(
  schema: EditorSchema<V, E>,
  ctx: EditorContext<E>,
  entity: string,
): SurfaceDescriptor {
  const fields = visibleSections(schema, ctx).flatMap((s) => s.fields ?? [])
  return { kind: 'editor', entity, fields: describeFields(fields) }
}
