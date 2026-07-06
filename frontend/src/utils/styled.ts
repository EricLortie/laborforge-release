export const shouldForwardTransientProp = (prop: PropertyKey): boolean =>
  typeof prop !== 'string' || !prop.startsWith('$')
