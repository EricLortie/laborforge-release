
/**
 * Truncate text to specified length with ellipsis
 * @param text - Text to truncate
 * @param maxLength - Maximum length before truncation
 * @returns Truncated text with ellipsis if needed
 */
export const truncateText = (text: string, maxLength: number = 100): string => {
  if (!text) return '';
  return text.length > maxLength ? text.substring(0, maxLength) + '...' : text;
};

/**
 * Capitalize first letter of each word
 * @param text - Text to capitalize
 * @returns Capitalized text
 */
export const capitalizeWords = (text: string): string => {
  if (!text) return '';
  return text.split(' ')
    .map(word => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(' ');
};

/**
 * Convert text to title case
 * @param text - Text to convert
 * @returns Title case text
 */
export const toTitleCase = (text: string): string => {
  if (!text) return '';
  return text.replace(/\w\S*/g, (txt) => 
    txt.charAt(0).toUpperCase() + txt.substr(1).toLowerCase()
  );
};

/**
 * Remove HTML tags from text
 * @param text - Text that may contain HTML
 * @returns Clean text without HTML tags
 */
export const stripHtml = (text: string): string => {
  if (!text) return '';
  return text.replace(/<[^>]*>/g, '');
};

/**
 * Extract words from text (useful for search indexing)
 * @param text - Text to extract words from
 * @returns Array of words
 */
export const extractWords = (text: string): string[] => {
  if (!text) return [];
  return text.toLowerCase()
    .replace(/[^\w\s]/g, '')
    .split(/\s+/)
    .filter(word => word.length > 2);
};

/**
 * Result from parsing speaker prefix from message text
 */
export interface SpeakerPrefixResult {
  /** Extracted speaker name, if found */
  speaker?: string;
  /** Message text with speaker prefix removed */
  cleanText: string;
}

/**
 * Parse a [Speaker]: prefix from message text.
 *
 * In multi-agent conversations (like onboarding), messages are tagged with
 * [Speaker Name]: prefixes to indicate who is speaking. This function extracts
 * that tag for visual display as a badge.
 *
 * Examples:
 *   "[Robopsychologist]: Hello!" → { speaker: "Robopsychologist", cleanText: "Hello!" }
 *   "[The Manager]: Welcome" → { speaker: "The Manager", cleanText: "Welcome" }
 *   "Regular message" → { speaker: undefined, cleanText: "Regular message" }
 *
 * @param text - Message text that may contain a speaker prefix
 * @returns Object with extracted speaker and clean text
 */
export const parseSpeakerPrefix = (text: string): SpeakerPrefixResult => {
  if (!text) return { cleanText: '' };

  // Match [Speaker Name]: at the start of the text
  // Handles names with spaces, hyphens, parentheses
  const match = text.match(/^\[([^\]]+)\]:\s*/);

  if (match) {
    return {
      speaker: match[1].trim(),
      cleanText: text.slice(match[0].length).trim(),
    };
  }

  return { cleanText: text };
}; 