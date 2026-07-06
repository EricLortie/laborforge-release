import { useCallback, useEffect, useRef, useState } from 'react'
import {
  CommandCatalogItem,
  MessageCommandRef,
  searchChatCommands,
} from '../api/chatCommands'

/**
 * useSlashCommandAutocomplete
 *
 * Mirrors useMentionAutocomplete but triggers on `/` and resolves the
 * conversation-scoped command catalog. On selection, the partial `/<query>`
 * is removed from the input and the chosen item is pushed as a structured
 * MessageCommandRef onto the host component's chip list.
 */

const COMMAND_SCOPE_BREAK = /\s/

export interface SlashCommandAutocompleteResult {
  isOpen: boolean
  suggestions: CommandCatalogItem[]
  selectedIndex: number
  query: string
  isLoading: boolean
  handleInputChange: (value: string, cursorPosition: number) => void
  handleKeyDown: (event: React.KeyboardEvent) => boolean
  handleSelect: (item: CommandCatalogItem) => void
  close: () => void
  getSlashPosition: () => number | null
}

export function useSlashCommandAutocomplete(
  conversationSlug: string | undefined,
  onCommandPicked: (
    command: MessageCommandRef,
    startPos: number,
    endPos: number,
  ) => void,
): SlashCommandAutocompleteResult {
  const [isOpen, setIsOpen] = useState(false)
  const [suggestions, setSuggestions] = useState<CommandCatalogItem[]>([])
  const [selectedIndex, setSelectedIndex] = useState(0)
  const [query, setQuery] = useState('')
  const [slashStart, setSlashStart] = useState<number | null>(null)
  const [isLoading, setIsLoading] = useState(false)
  const searchTimeoutRef = useRef<ReturnType<typeof setTimeout>>()

  const close = useCallback(() => {
    setIsOpen(false)
    setSuggestions([])
    setSelectedIndex(0)
    setQuery('')
    setSlashStart(null)
  }, [])

  const fetchCatalog = useCallback(
    async (q: string) => {
      if (!conversationSlug) {
        setSuggestions([])
        setIsLoading(false)
        return
      }
      setIsLoading(true)
      try {
        const result = await searchChatCommands(conversationSlug, q, 50)
        setSuggestions(result.items)
      } catch (err) {
        console.error('Failed to load chat commands:', err)
        setSuggestions([])
      } finally {
        setIsLoading(false)
      }
    },
    [conversationSlug],
  )

  // Debounced search. We fetch unconditionally when slashStart is set so the
  // empty-query state shows the floated built-ins (/help, /clear, …).
  useEffect(() => {
    if (searchTimeoutRef.current) clearTimeout(searchTimeoutRef.current)
    if (slashStart === null) {
      setIsOpen(false)
      return
    }
    setIsOpen(true)
    searchTimeoutRef.current = setTimeout(() => {
      fetchCatalog(query)
    }, query ? 180 : 0)
    return () => {
      if (searchTimeoutRef.current) clearTimeout(searchTimeoutRef.current)
    }
  }, [query, slashStart, fetchCatalog])

  // Reset selection when the candidate list changes.
  useEffect(() => {
    setSelectedIndex(0)
  }, [suggestions])

  const handleInputChange = useCallback(
    (value: string, cursorPosition: number) => {
      const before = value.substring(0, cursorPosition)
      const lastSlash = before.lastIndexOf('/')
      if (lastSlash === -1) {
        close()
        return
      }
      // `/` only triggers when it starts the input or follows whitespace —
      // we don't want URLs or paths in the body opening the palette.
      const charBefore = lastSlash > 0 ? before[lastSlash - 1] : ''
      const atStart = lastSlash === 0
      const afterSpace = charBefore === '' || /\s/.test(charBefore)
      if (!atStart && !afterSpace) {
        close()
        return
      }
      const after = before.substring(lastSlash + 1)
      if (COMMAND_SCOPE_BREAK.test(after)) {
        // Whitespace between `/` and cursor closes the palette.
        close()
        return
      }
      setSlashStart(lastSlash)
      setQuery(after)
    },
    [close],
  )

  const handleSelect = useCallback(
    (item: CommandCatalogItem) => {
      if (slashStart === null) return
      const endPos = slashStart + 1 + query.length
      const command: MessageCommandRef = {
        kind: item.kind,
        ref: item.ref,
        id: item.id ?? undefined,
        params: {},
        label: item.name,
        source: item.source,
      }
      onCommandPicked(command, slashStart, endPos)
      close()
    },
    [slashStart, query, onCommandPicked, close],
  )

  const handleKeyDown = useCallback(
    (event: React.KeyboardEvent): boolean => {
      if (!isOpen || suggestions.length === 0) return false
      switch (event.key) {
        case 'ArrowDown':
          event.preventDefault()
          setSelectedIndex((prev) => (prev + 1) % suggestions.length)
          return true
        case 'ArrowUp':
          event.preventDefault()
          setSelectedIndex((prev) => (prev - 1 + suggestions.length) % suggestions.length)
          return true
        case 'Enter':
        case 'Tab':
          event.preventDefault()
          if (suggestions[selectedIndex]) handleSelect(suggestions[selectedIndex])
          return true
        case 'Escape':
          event.preventDefault()
          close()
          return true
        default:
          return false
      }
    },
    [isOpen, suggestions, selectedIndex, handleSelect, close],
  )

  const getSlashPosition = useCallback(() => slashStart, [slashStart])

  return {
    isOpen,
    suggestions,
    selectedIndex,
    query,
    isLoading,
    handleInputChange,
    handleKeyDown,
    handleSelect,
    close,
    getSlashPosition,
  }
}
