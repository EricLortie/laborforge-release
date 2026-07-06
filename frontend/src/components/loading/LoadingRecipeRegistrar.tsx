import { useEffect } from 'react'
import { useLocation } from 'react-router-dom'
import { matchLoadingRecipe } from '../../loading/loadingRecipes'
import { useLoadingLifecycleStore } from '../../stores/loadingLifecycleStore'

/**
 * Registers default page lifecycle rows for the current pathname.
 * Pages override specific rows via useLoadingStep.
 */
export function LoadingRecipeRegistrar() {
  const location = useLocation()
  const registerPageRows = useLoadingLifecycleStore((s) => s.registerPageRows)

  useEffect(() => {
    const recipe = matchLoadingRecipe(location.pathname)
    if (!recipe) {
      registerPageRows([])
      return
    }
    registerPageRows(
      recipe.rows.map((row) => ({
        ...row,
        status: 'pending' as const,
        subStatus: row.subLabel ? ('pending' as const) : undefined,
      })),
    )
  }, [location.pathname, registerPageRows])

  return null
}

export default LoadingRecipeRegistrar
