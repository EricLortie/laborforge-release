import { matchPath } from 'react-router-dom'
import type { LoadingLifecycleRow } from '../stores/loadingLifecycleStore'

export interface LoadingRecipe {
  pattern: string
  rows: Array<Pick<LoadingLifecycleRow, 'id' | 'label' | 'subLabel' | 'order'>>
}

export const LOADING_RECIPES: LoadingRecipe[] = [
  {
    pattern: '/discover/ecosystem/:slug',
    rows: [
      { id: 'recipe-profile', label: 'Profile', order: 100 },
      { id: 'recipe-stream', label: 'Data', subLabel: 'Stream', order: 110 },
      { id: 'recipe-agents', label: 'Agents', order: 120 },
      { id: 'recipe-work', label: 'Work', order: 130 },
    ],
  },
  {
    pattern: '/discover',
    rows: [{ id: 'recipe-catalog', label: 'Catalog', order: 100 }],
  },
  {
    pattern: '/discover/agent/:slug',
    rows: [
      { id: 'recipe-agent', label: 'Agent', order: 100 },
      { id: 'recipe-thread', label: 'Thread', order: 110 },
    ],
  },
  {
    pattern: '/ecosystem/:slug/*',
    rows: [
      { id: 'recipe-workspace', label: 'Workspace', order: 100 },
      { id: 'recipe-policy', label: 'Policy', order: 110 },
    ],
  },
]

export function matchLoadingRecipe(pathname: string): LoadingRecipe | null {
  for (const recipe of LOADING_RECIPES) {
    const end = recipe.pattern === '/discover' ? false : recipe.pattern.endsWith('/*') ? false : true
    if (matchPath({ path: recipe.pattern, end }, pathname)) {
      return recipe
    }
  }
  return null
}
