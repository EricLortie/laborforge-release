import { useCallback, useEffect, useRef, useState } from 'react'
import { AgentListItem, searchAgents } from '../api/a2a'
import { useOptionalEcosystem } from '../components/EcosystemProvider'
/**
 * useMentionAutocomplete Hook
 *
 * Provides @mention autocomplete functionality for agent tagging.
 * Uses A2A protocol for agent discovery.
 */



export interface MentionAutocompleteResult {
  // Autocomplete state
  isOpen: boolean;
  suggestions: AgentListItem[];
  selectedIndex: number;
  mentionQuery: string;
  isLoading: boolean;
  
  // Callbacks
  handleInputChange: (value: string, cursorPosition: number) => void;
  handleKeyDown: (event: React.KeyboardEvent) => boolean; // Returns true if handled
  handleSelect: (agent: AgentListItem) => void;
  close: () => void;
  
  // Helpers
  getMentionPosition: () => number | null;
}

export function useMentionAutocomplete(
  inputValue: string,
  onMentionInsert: (mention: string, startPos: number, endPos: number) => void
): MentionAutocompleteResult {
  const ecosystemSlug = useOptionalEcosystem()?.slug;
  const [isOpen, setIsOpen] = useState(false);
  const [suggestions, setSuggestions] = useState<AgentListItem[]>([]);
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [mentionQuery, setMentionQuery] = useState('');
  const [mentionStart, setMentionStart] = useState<number | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const searchTimeoutRef = useRef<NodeJS.Timeout>();

  // Close autocomplete
  const close = useCallback(() => {
    setIsOpen(false);
    setSuggestions([]);
    setSelectedIndex(0);
    setMentionQuery('');
    setMentionStart(null);
  }, []);

  // Search agents
  const searchForAgents = useCallback(async (query: string) => {
    if (!query) {
      setSuggestions([]);
      setIsLoading(false);
      return;
    }

    // Public /discover routes may not have an ecosystem context.
    // Mentions are an internal UX; degrade gracefully by disabling suggestions.
    if (!ecosystemSlug) {
      setSuggestions([]);
      setIsLoading(false);
      return;
    }

    setIsLoading(true);
    try {
      const results = await searchAgents(query, ecosystemSlug);
      setSuggestions(results);
      setIsLoading(false);
    } catch (error) {
      console.error('Failed to search agents:', error);
      setSuggestions([]);
      setIsLoading(false);
    }
  }, [ecosystemSlug]);

  // Debounced search
  useEffect(() => {
    if (searchTimeoutRef.current) {
      clearTimeout(searchTimeoutRef.current);
    }

    // If mention is active (mentionStart is set), keep popup open
    if (mentionStart !== null) {
      setIsOpen(true); // Open immediately when @ is detected
      
      if (mentionQuery) {
        // Debounce the search
        searchTimeoutRef.current = setTimeout(() => {
          searchForAgents(mentionQuery);
        }, 200); // 200ms debounce
      } else {
        // Show empty state immediately (no delay for @)
        setSuggestions([]);
        setIsLoading(false);
      }
    } else {
      // No active mention - close popup
      setIsOpen(false);
      setSuggestions([]);
      setIsLoading(false);
    }

    return () => {
      if (searchTimeoutRef.current) {
        clearTimeout(searchTimeoutRef.current);
      }
    };
  }, [mentionQuery, mentionStart, searchForAgents]);

  // Keep the highlighted index in range when the result set changes. Without
  // this, a shrinking result set (e.g. "@a" → "@al") leaves selectedIndex
  // pointing past the end — a stale/invisible highlight until the user arrows.
  // The slash-command hook already does this; the two had drifted.
  useEffect(() => {
    setSelectedIndex(0);
  }, [suggestions]);

  // Handle input change
  const handleInputChange = useCallback((value: string, cursorPosition: number) => {
    // Find @mention at cursor position
    const textBeforeCursor = value.substring(0, cursorPosition);
    const lastAtIndex = textBeforeCursor.lastIndexOf('@');

    if (lastAtIndex !== -1) {
      // Check if there's whitespace between @ and cursor
      const textAfterAt = textBeforeCursor.substring(lastAtIndex + 1);
      
      if (!/\s/.test(textAfterAt)) {
        // Valid @mention in progress
        setMentionStart(lastAtIndex);
        setMentionQuery(textAfterAt);
        return;
      }
    }

    // No valid @mention, close autocomplete
    close();
  }, [close]);

  // Handle keyboard navigation
  const handleKeyDown = useCallback((event: React.KeyboardEvent): boolean => {
    if (!isOpen || suggestions.length === 0) {
      return false;
    }

    switch (event.key) {
      case 'ArrowDown':
        event.preventDefault();
        setSelectedIndex((prev) => (prev + 1) % suggestions.length);
        return true;

      case 'ArrowUp':
        event.preventDefault();
        setSelectedIndex((prev) => (prev - 1 + suggestions.length) % suggestions.length);
        return true;

      case 'Enter':
      case 'Tab':
        event.preventDefault();
        if (suggestions[selectedIndex]) {
          handleSelect(suggestions[selectedIndex]);
        }
        return true;

      case 'Escape':
        event.preventDefault();
        close();
        return true;

      default:
        return false;
    }
  }, [isOpen, suggestions, selectedIndex, close]);

  // Handle agent selection
  const handleSelect = useCallback((agent: AgentListItem) => {
    if (mentionStart === null) return;

    // Display the slug (agent.id) but the backend will resolve using metadata.agent_id
    // The mention format is just "@slug" for display
    const mention = `@${agent.id}`;
    const endPos = mentionStart + 1 + mentionQuery.length;

    onMentionInsert(mention, mentionStart, endPos);
    close();
  }, [mentionStart, mentionQuery, onMentionInsert, close]);

  // Get current mention position
  const getMentionPosition = useCallback(() => mentionStart, [mentionStart]);

  return {
    isOpen,
    suggestions,
    selectedIndex,
    mentionQuery,
    isLoading,
    handleInputChange,
    handleKeyDown,
    handleSelect,
    close,
    getMentionPosition,
  };
}

