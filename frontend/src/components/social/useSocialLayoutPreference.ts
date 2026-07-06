import { useCallback, useEffect, useMemo, useState } from 'react'


export type SocialLayoutWidth = 'narrow' | 'wide'

const STORAGE_KEY = 'lf_social_layout_width'

export function useSocialLayoutPreference(defaultValue: SocialLayoutWidth = 'narrow') {
  const [layoutWidth, setLayoutWidth] = useState<SocialLayoutWidth>(defaultValue)

  useEffect(() => {
    try {
      const raw = localStorage.getItem(STORAGE_KEY)
      if (raw === 'narrow' || raw === 'wide') {
        setLayoutWidth(raw)
      }
    } catch {
      // ignore
    }
  }, [])

  const update = useCallback((next: SocialLayoutWidth) => {
    setLayoutWidth(next)
    try {
      localStorage.setItem(STORAGE_KEY, next)
    } catch {
      // ignore
    }
  }, [])

  return useMemo(
    () => ({
      layoutWidth,
      setLayoutWidth: update,
      storageKey: STORAGE_KEY,
    }),
    [layoutWidth, update]
  )
}


