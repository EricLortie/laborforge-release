import React from 'react'
import AutoFixHigh from '@mui/icons-material/AutoFixHigh'
import Balance from '@mui/icons-material/Balance'
import Code from '@mui/icons-material/Code'
import Description from '@mui/icons-material/Description'
import Email from '@mui/icons-material/Email'
import Functions from '@mui/icons-material/Functions'
import NoteAdd from '@mui/icons-material/NoteAdd'
import Person from '@mui/icons-material/Person'
import Search from '@mui/icons-material/Search'
import Storage from '@mui/icons-material/Storage'
import type { SvgIconProps } from '@mui/material'

/** Map API icon ids (often lucide-style kebab-case) to MUI icons for discover cards. */
const SKILL_ICON_BY_ID: Record<string, React.ElementType<SvgIconProps>> = {
  code: Code,
  'file-plus': NoteAdd,
  'file-plus-2': NoteAdd,
  'git-commit': Storage,
  commit: Storage,
  scale: Balance,
  mail: Email,
  email: Email,
  user: Person,
  search: Search,
  function: Functions,
  functions: Functions,
  sparkles: AutoFixHigh,
  document: Description,
}

export function SkillDiscoveryIcon({
  iconId,
  sx,
}: {
  iconId: string | null | undefined
  sx?: SvgIconProps['sx']
}) {
  const key = (iconId || '').trim().toLowerCase()
  const Cmp = (key && SKILL_ICON_BY_ID[key]) || Code
  return <Cmp sx={{ fontSize: 22, flexShrink: 0, ...sx }} aria-hidden />
}
