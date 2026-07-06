"""
Vector Embedding Service

Processes extracted content and generates vector embeddings for integration
with vector databases (Chroma, Qdrant, Milvus) with performance monitoring.
"""

import asyncio
import logging
import hashlib
import json
import math
from typing import Dict, Any, List, Optional, Tuple, Union
from datetime import datetime, timezone
import numpy as np
from pathlib import Path
import os
from typing import Set
import re

from modules.services.file_performance_monitor import file_performance_monitor, OperationType
from modules.services.file_cache_service import get_file_cache_service
from modules.services.file_message_bus import file_message_bus, FileProcessingEvent
from modules.services.content_extraction_service import get_content_extraction_service
from modules.telemetry.spans import rag_processing_span

logger = logging.getLogger(__name__)

class TextChunker:
    """Text chunking strategies for different content types
    
    Key principles:
    - Prefer coherent chunks with semantic boundaries when possible
    - Avoid fragmenting content into many tiny chunks
    - Use overlap to preserve boundary context
    """
    
    def __init__(self, chunk_size: int = 512, chunk_overlap: int = 100, 
                 min_chunk_size: int = 200, max_chunk_size: int = 768,
                 tokenizer_config: Optional[Dict[str, Any]] = None):
        self.chunk_size = chunk_size  # Target size in tokens
        self.chunk_overlap = chunk_overlap
        self.min_chunk_size = min_chunk_size  # Minimum before allowing breaks
        self.max_chunk_size = max_chunk_size  # Emergency break threshold

        # Token counting:
        # - If tokenizer_config explicitly enables a tokenizer, we use it for accurate token counting and token-based slicing.
        # - Otherwise we use a provider-agnostic heuristic (chars-per-token) to avoid assuming any specific model family.
        self._tokenizer = None
        self._approx_chars_per_token = 4.0
        self._token_counter_mode = "approx"
        self._tokenizer_config = tokenizer_config or {}
        self._configure_token_counter(self._tokenizer_config)

        # For observability / debugging (used by callers for rag_metadata)
        self.last_strategy_reason: Optional[str] = None

    def _configure_token_counter(self, tokenizer_config: Dict[str, Any]) -> None:
        cfg = tokenizer_config or {}
        try:
            cfg_type = (cfg.get("type") or "approx").lower()
        except Exception:
            cfg_type = "approx"

        if cfg_type == "tiktoken":
            encoding = cfg.get("encoding")
            if not encoding:
                # Explicit opt-in required for token-accurate counting.
                self._token_counter_mode = "approx"
                return
            try:
                import tiktoken

                self._tokenizer = tiktoken.get_encoding(str(encoding))
                self._token_counter_mode = f"tiktoken:{encoding}"
                return
            except Exception:
                self._tokenizer = None
                self._token_counter_mode = "approx"
                return

        # Approx mode (default)
        try:
            cpt = cfg.get("chars_per_token")
            if cpt is not None:
                self._approx_chars_per_token = float(cpt)
        except Exception:
            self._approx_chars_per_token = 4.0
        self._token_counter_mode = "approx"

    def _count_tokens(self, text: str) -> int:
        """Count tokens in text using configured counter (tokenizer or heuristic)."""
        if not text:
            return 0

        if self._tokenizer is not None:
            try:
                return len(self._tokenizer.encode(text))
            except Exception:
                # Fall through to heuristic
                pass

        # Heuristic: approximate token count using chars-per-token (and floor a minimum of 1 token for non-empty).
        # This is intentionally model-agnostic and stable across providers.
        char_len = len(text)
        approx = int(math.ceil(char_len / max(self._approx_chars_per_token, 1.0)))
        if approx <= 0:
            return 1
        return approx
    
    def chunk_text(self, text: str, strategy: str = "smart", **kwargs) -> List[Dict[str, Any]]:
        """Chunk text using specified strategy or smart auto-selection"""
        logger.info(f"TextChunker: Starting chunking with strategy '{strategy}'")
        logger.info(f"TextChunker: Configuration parameters: {kwargs}")
        
        # Comprehensive null/empty text handling
        if not text or text is None:
            logger.warning("TextChunker: No text content provided, returning empty chunks")
            return []
        
        # Ensure text is a string and clean it
        text = str(text).strip()
        if not text:
            logger.warning("TextChunker: Empty text after cleaning, returning empty chunks")
            return []
        
        # Additional safety check for text content
        if text is None:
            logger.warning("TextChunker: Text is None after conversion, returning empty chunks")
            return []
        
        # Debug logging for text content
        logger.info(f"TextChunker: Text type: {type(text)}, length: {len(text) if text else 0}")
        logger.info(f"TextChunker: First 100 chars: {repr(text[:100]) if text else 'None'}")
        
        if strategy == "smart":
            strategy, reason = self._select_best_strategy_with_reason(text, **kwargs)
            self.last_strategy_reason = reason
            logger.info(f"TextChunker: Smart strategy selected: '{strategy}' (reason: {reason})")
        
        logger.info(f"TextChunker: Using strategy '{strategy}' for chunking")
        
        # Generate chunks based on strategy with error handling
        try:
            if strategy == "fixed_size":
                chunks = self._fixed_size_chunking(text)
            elif strategy == "semantic":
                chunks = self._semantic_chunking(text)
            elif strategy == "markdown_aware":
                chunks = self._markdown_aware_chunking(text, **kwargs)
            elif strategy == "paragraph":
                chunks = self._paragraph_chunking(text)
            elif strategy == "code_aware":
                chunks = self._code_aware_chunking(text, **kwargs)
            elif strategy == "table_aware":
                chunks = self._table_aware_chunking(text, **kwargs)
            elif strategy == "parent_child":
                chunks = self._parent_child_chunking(text, **kwargs)
            else:
                logger.warning(f"Unknown chunking strategy: {strategy}, using fixed_size")
                chunks = self._fixed_size_chunking(text)
        except Exception as e:
            logger.error(f"TextChunker: Error in chunking strategy '{strategy}': {e}")
            logger.error(f"TextChunker: Exception type: {type(e).__name__}")
            import traceback
            logger.error(f"TextChunker: Traceback: {traceback.format_exc()}")
            # Fallback to empty chunks to prevent downstream errors
            chunks = []
        
        # Log final chunking results
        logger.info(f"TextChunker: Generated {len(chunks)} chunks using '{strategy}' strategy")
        chunk_types = [chunk.get('chunk_type', 'unknown') for chunk in chunks]
        logger.info(f"TextChunker: Chunk types: {chunk_types}")
        
        return chunks
    
    def _fixed_size_chunking(self, text: str) -> List[Dict[str, Any]]:
        """
        Chunk text into fixed-size pieces with overlap.

        IMPORTANT:
        - `chunk_size` and `chunk_overlap` are treated as TOKENS when a tokenizer is available.
        - If tokenization is unavailable, falls back to character-based slicing (best-effort).
        """
        logger.info(f"TextChunker: Using fixed_size chunking strategy")
        if not text or text is None:
            return []

        # Token-accurate chunking path (explicit opt-in via tokenizer_config)
        if self._tokenizer is not None:
            try:
                token_ids = self._tokenizer.encode(text)
                if not token_ids:
                    return []

                # Decode each token to compute stable char offsets.
                pieces = [self._tokenizer.decode([tid]) for tid in token_ids]
                offsets = [0]
                for p in pieces:
                    offsets.append(offsets[-1] + len(p))

                chunks: List[Dict[str, Any]] = []
                start_tok = 0
                while start_tok < len(token_ids):
                    end_tok = min(start_tok + int(self.chunk_size), len(token_ids))
                    chunk_text = "".join(pieces[start_tok:end_tok])
                    if chunk_text:
                        chunks.append(
                            {
                                "text": chunk_text,
                                "start": offsets[start_tok],  # char offset (best-effort)
                                "end": offsets[end_tok],      # char offset (best-effort)
                                "length": end_tok - start_tok,  # token length
                                "chunk_id": len(chunks),
                                "chunk_type": "fixed_size",
                                "token_start": start_tok,
                                "token_end": end_tok,
                            }
                        )

                    # Move start position, accounting for overlap (in tokens)
                    overlap = int(self.chunk_overlap) if self.chunk_overlap is not None else 0
                    if overlap < 0:
                        overlap = 0
                    start_tok = max(start_tok + 1, end_tok - overlap)

                return chunks
            except Exception as e:
                logger.warning(f"TextChunker: Token-based fixed_size chunking failed, falling back to char slicing: {e}")

        # Fallback: character-based slicing (legacy best-effort)
        chunks: List[Dict[str, Any]] = []
        start = 0
        while start < len(text):
            end = start + int(self.chunk_size)
            if end < len(text):
                last_space = text.rfind(" ", start, end)
                if last_space > start:
                    end = last_space
            chunk_text = text[start:end]
            if chunk_text:
                chunks.append(
                    {
                        "text": chunk_text,
                        "start": start,
                        "end": end,
                        "length": self._count_tokens(chunk_text),
                        "chunk_id": len(chunks),
                        "chunk_type": "fixed_size",
                    }
                )
            start = max(start + 1, end - int(self.chunk_overlap))
        return chunks

    def _markdown_aware_chunking(self, text: str, **kwargs) -> List[Dict[str, Any]]:
        """
        Chunk markdown content while respecting:
        - heading boundaries
        - fenced code blocks

        This method tries hard to avoid splitting inside fenced code blocks.
        """
        if not text:
            return []

        # Split into blocks: fenced code blocks vs non-code segments
        blocks: List[Tuple[str, str]] = []  # (block_type, block_text)
        in_fence = False
        fence_delim = None
        current_lines: List[str] = []
        current_type = "prose"

        for line in text.splitlines():
            stripped = line.strip()
            is_fence = stripped.startswith("```") or stripped.startswith("~~~")
            if is_fence:
                delim = stripped[:3]
                if not in_fence:
                    # flush prose
                    if current_lines:
                        blocks.append((current_type, "\n".join(current_lines).strip("\n")))
                    current_lines = [line]
                    current_type = "code_fence"
                    in_fence = True
                    fence_delim = delim
                else:
                    # closing fence (best-effort: match delimiter)
                    current_lines.append(line)
                    if fence_delim == delim:
                        blocks.append((current_type, "\n".join(current_lines).strip("\n")))
                        current_lines = []
                        current_type = "prose"
                        in_fence = False
                        fence_delim = None
                continue

            current_lines.append(line)

        if current_lines:
            blocks.append((current_type, "\n".join(current_lines).strip("\n")))

        # Further split prose blocks by headings (best-effort)
        # KEY FIX: Only split on headings if accumulated content is substantial.
        # This prevents creating tiny chunks for documents with many headings/separators.
        sections: List[Tuple[str, str]] = []
        heading_re = re.compile(r"^\s{0,3}#{1,6}\s+")
        separator_re = re.compile(r"^\s*[-*_]{3,}\s*$")  # --- or *** or ___ separators

        for btype, btext in blocks:
            if btype != "prose" or not btext:
                sections.append((btype, btext))
                continue

            cur = []
            for line in btext.splitlines():
                # Skip empty lines and markdown separators (---, ***, etc.) when deciding to split
                is_separator = separator_re.match(line)
                is_heading = heading_re.match(line)

                if is_heading and cur:
                    # Only create a new section if current content is substantial enough
                    cur_text = "\n".join(cur).strip()
                    cur_tokens = self._count_tokens(cur_text)

                    # Threshold: don't split if current section would be too small
                    # Use min_chunk_size / 2 as the threshold (e.g., 100 tokens)
                    min_section_tokens = max(self.min_chunk_size // 2, 50)

                    if cur_tokens >= min_section_tokens:
                        # Sufficient content - flush as a section
                        sections.append(("prose", cur_text))
                        cur = [line]
                    else:
                        # Too small - keep accumulating
                        cur.append(line)
                elif is_separator and not cur:
                    # Skip leading separators
                    continue
                else:
                    cur.append(line)

            if cur:
                sections.append(("prose", "\n".join(cur).strip("\n")))

        # Pack sections into chunks up to max_chunk_size, preferring boundaries
        chunks: List[Dict[str, Any]] = []
        current = ""
        current_start = 0
        text_pos = 0

        def _flush(chunk_text: str, chunk_end_pos: int) -> None:
            ct = (chunk_text or "").strip()
            if not ct:
                return
            chunks.append(
                {
                    "text": ct,
                    "start": current_start,
                    "end": chunk_end_pos,
                    "length": self._count_tokens(ct),
                    "chunk_id": len(chunks),
                    "chunk_type": "markdown",
                }
            )

        for stype, stext in sections:
            if not stext:
                text_pos += 1
                continue

            candidate = (current + "\n\n" + stext).strip() if current else stext
            cand_tokens = self._count_tokens(candidate)

            # If adding this section would exceed max, flush current if it's substantial
            if current and cand_tokens > self.max_chunk_size and self._count_tokens(current) >= self.min_chunk_size:
                _flush(current, text_pos)
                current = stext
                current_start = text_pos
            else:
                current = candidate

            # If current becomes too large, fall back to fixed_size for the overflow portion
            if self._count_tokens(current) > self.max_chunk_size:
                # Use fixed_size chunking on the current chunk text, but keep chunk_type markdown
                fixed = self._fixed_size_chunking(current)
                if fixed:
                    # flush all but last into chunks; carry last forward
                    for fx in fixed[:-1]:
                        fx["chunk_type"] = "markdown"
                        fx["chunk_id"] = len(chunks)
                        chunks.append(fx)
                    current = fixed[-1]["text"]
                    current_start = text_pos

            text_pos += len(stext) + 2

        if current.strip():
            _flush(current, text_pos)

        return chunks
    
    def _analyze_document_structure(self, text: str, lines: List[str], section_breaks: Set[int]) -> Dict[str, Any]:
        """Analyze document structure to determine optimal chunking parameters.
        
        2024/2025 Best Practices:
        - Target 256-512 tokens for most content, up to 1024 for technical docs
        - NEVER break below min_chunk_size (350 tokens default) - prevents fragmentation
        - Break threshold should be ~70% of target chunk_size
        - Prefer combining small sections over creating tiny chunks
        - Semantic boundaries are valuable but not at the cost of coherence
        """
        total_tokens = self._count_tokens(text)
        num_sections = len(section_breaks) if section_breaks else 1
        avg_section_size = total_tokens / max(num_sections, 1)
        
        # Key insight: The break threshold determines when we ALLOW a break at a semantic boundary
        # Setting it higher = fewer, larger chunks (better for RAG retrieval)
        # The threshold should always be >= min_chunk_size to prevent tiny chunks
        
        # Use 70% of chunk_size as the minimum threshold for breaking
        # This ensures chunks are substantial before we consider breaking
        base_threshold = self.chunk_size * 0.7
        
        if avg_section_size < self.chunk_size * 0.3:  # Many very small sections
            # Document has lots of tiny sections - be very conservative about breaking
            # Force combining by using a high threshold
            break_threshold = max(self.min_chunk_size, self.chunk_size * 0.8)
            logger.info(f"Many tiny sections (avg={avg_section_size:.0f} tokens) - using high threshold: {break_threshold:.0f} tokens to combine sections")
        elif avg_section_size < self.chunk_size * 0.7:  # Small-to-medium sections
            # Still prefer combining - use min_chunk_size as floor
            break_threshold = max(self.min_chunk_size, base_threshold)
            logger.info(f"Small sections (avg={avg_section_size:.0f} tokens) - using threshold: {break_threshold:.0f} tokens")
        else:  # Large sections - natural chunking will work well
            # Use standard threshold
            break_threshold = max(self.min_chunk_size, base_threshold)
            logger.info(f"Large sections (avg={avg_section_size:.0f} tokens) - using threshold: {break_threshold:.0f} tokens")
        
        # Identify major heading breaks (H1, H2) for potential breaks
        major_heading_lines = set()
        for i, line in enumerate(lines):
            if line and line.strip():
                stripped = line.strip()
                # Match H1 (# ) or H2 (## ) headings
                if re.match(r'^#{1,2}\s', stripped):
                    major_heading_lines.add(i)
        
        return {
            'total_tokens': total_tokens,
            'num_sections': num_sections,
            'avg_section_size': avg_section_size,
            'break_threshold': break_threshold,
            'major_heading_lines': major_heading_lines
        }
    
    def _semantic_chunking(self, text: str) -> List[Dict[str, Any]]:
        """Chunk text based on semantic boundaries (sentences, paragraphs, sections)
        
        2024/2025 Best Practices:
        - Target substantial chunks (350-512+ tokens) for good retrieval context
        - Only break at semantic boundaries when chunk is large enough
        - Never fragment content into tiny chunks
        - Prefer larger, coherent chunks over many small ones
        """
        logger.info(f"TextChunker: Using semantic chunking strategy")
        if not text or text is None:
            return []
        
        # Split into lines first to analyze structure
        lines = text.split('\n')
        
        # Identify potential section breaks
        section_breaks = self._identify_section_breaks(lines)
        
        # Analyze document structure for adaptive thresholds
        doc_structure = self._analyze_document_structure(text, lines, section_breaks)
        break_threshold = doc_structure['break_threshold']
        major_headings = doc_structure['major_heading_lines']
        
        logger.info(f"Document analysis: {doc_structure['num_sections']} sections, "
                   f"avg {doc_structure['avg_section_size']:.0f} tokens/section, "
                   f"break threshold: {break_threshold:.0f} tokens, min: {self.min_chunk_size}")
        
        chunks = []
        current_chunk = ""
        current_start = 0
        text_position = 0
        
        for i, line in enumerate(lines):
            if line is None:
                continue
            line_length = len(line) + 1  # +1 for newline
            
            # Check if this line represents a section break
            is_section_break = i in section_breaks
            is_major_heading = i in major_headings
            
            # Determine if we should break here
            # KEY PRINCIPLE: Only break when chunk is SUBSTANTIAL (>= min_chunk_size)
            # This prevents fragmentation and ensures good retrieval context
            current_chunk_tokens = self._count_tokens(current_chunk.strip()) if current_chunk else 0
            should_break = False
            
            # Break conditions (in order of priority):
            # 1. Major headings (H1/H2) - but only if chunk meets min_chunk_size
            # 2. Section boundaries - but only if chunk exceeds break_threshold
            # The break_threshold is always >= min_chunk_size
            
            if is_major_heading and current_chunk and current_chunk_tokens >= self.min_chunk_size:
                # Break at H1/H2 headings - these are strong structural boundaries
                should_break = True
                logger.debug(f"Breaking at major heading (line {i}, {current_chunk_tokens} tokens >= min {self.min_chunk_size})")
            elif is_section_break and current_chunk and current_chunk_tokens >= break_threshold:
                # Break at other section boundaries only if we've accumulated enough content
                should_break = True
                logger.debug(f"Breaking at section boundary (line {i}, {current_chunk_tokens} tokens >= threshold {break_threshold:.0f})")
            
            if should_break:
                # Save current chunk
                chunks.append({
                    "text": current_chunk.strip(),
                    "start": current_start,
                    "end": text_position,
                    "length": current_chunk_tokens,
                    "chunk_id": len(chunks),
                    "chunk_type": "semantic"
                })
                
                # Start new chunk
                current_chunk = line + '\n'
                current_start = text_position
            else:
                current_chunk += line + '\n'
            
            text_position += line_length
            
            # Only force a break if we SIGNIFICANTLY exceed max_chunk_size
            # This allows flexibility for coherent large sections
            current_chunk_tokens = self._count_tokens(current_chunk)
            if current_chunk_tokens > self.max_chunk_size:
                # Find a good break point (prefer paragraph breaks, then sentence endings)
                chunk_lines = current_chunk.split('\n')
                
                # Find best break point that leaves a substantial chunk
                best_break = None
                best_break_tokens = 0
                
                cumulative_text = ""
                for j, chunk_line in enumerate(chunk_lines[:-1]):  # Don't break at the very end
                    cumulative_text += chunk_line + '\n'
                    cumulative_tokens = self._count_tokens(cumulative_text)
                    
                    # Only consider break points that would create a substantial chunk
                    if cumulative_tokens >= self.min_chunk_size:
                        if not chunk_line.strip():  # Empty line (paragraph break) - best
                            best_break = j + 1
                            best_break_tokens = cumulative_tokens
                            break
                        elif chunk_line.strip().endswith(('.', '!', '?', ':')):  # End of sentence
                            best_break = j + 1
                            best_break_tokens = cumulative_tokens
                            # Continue looking for a paragraph break
                
                # Use the best break point found, or fall back to midpoint
                if best_break and best_break_tokens >= self.min_chunk_size:
                    break_point = best_break
                else:
                    # Fall back to breaking at ~target chunk size
                    break_point = max(1, len(chunk_lines) // 2)
                
                # Create chunk up to break point
                chunk_text = '\n'.join(chunk_lines[:break_point])
                chunk_tokens = self._count_tokens(chunk_text.strip())
                
                chunks.append({
                    "text": chunk_text.strip(),
                    "start": current_start,
                    "end": current_start + len(chunk_text),
                    "length": chunk_tokens,
                    "chunk_id": len(chunks),
                    "chunk_type": "semantic"
                })
                
                # Continue with remaining text
                current_chunk = '\n'.join(chunk_lines[break_point:]) + '\n'
                current_start = current_start + len(chunk_text)
        
        # Add final chunk (regardless of size - it's the remainder)
        if current_chunk.strip():
            final_tokens = self._count_tokens(current_chunk.strip())
            
            # If final chunk is very small and we have previous chunks, consider merging
            if final_tokens < self.min_chunk_size * 0.5 and chunks:
                # Merge with previous chunk if combined size is reasonable
                prev_chunk = chunks[-1]
                combined_tokens = prev_chunk['length'] + final_tokens
                
                if combined_tokens <= self.max_chunk_size:
                    # Merge with previous chunk
                    chunks[-1] = {
                        "text": prev_chunk['text'] + '\n\n' + current_chunk.strip(),
                        "start": prev_chunk['start'],
                        "end": text_position,
                        "length": combined_tokens,
                        "chunk_id": prev_chunk['chunk_id'],
                        "chunk_type": "semantic"
                    }
                    logger.debug(f"Merged tiny final chunk ({final_tokens} tokens) with previous chunk")
                else:
                    # Keep as separate chunk
                    chunks.append({
                        "text": current_chunk.strip(),
                        "start": current_start,
                        "end": text_position,
                        "length": final_tokens,
                        "chunk_id": len(chunks),
                        "chunk_type": "semantic"
                    })
            else:
                chunks.append({
                    "text": current_chunk.strip(),
                    "start": current_start,
                    "end": text_position,
                    "length": final_tokens,
                    "chunk_id": len(chunks),
                    "chunk_type": "semantic"
                })
        
        # Log chunk statistics
        if chunks:
            avg_chunk_size = sum(c['length'] for c in chunks) / len(chunks)
            min_chunk = min(c['length'] for c in chunks)
            max_chunk = max(c['length'] for c in chunks)
            logger.info(f"Semantic chunking complete: {len(chunks)} chunks, "
                       f"avg={avg_chunk_size:.0f} tokens, min={min_chunk}, max={max_chunk}")
        
        return chunks
    
    def _paragraph_chunking(self, text: str) -> List[Dict[str, Any]]:
        """Chunk text based on paragraph boundaries"""
        logger.info(f"TextChunker: Using paragraph chunking strategy")
        if not text or text is None:
            return []
        
        paragraphs = text.split('\n\n')
        chunks = []
        
        for i, paragraph in enumerate(paragraphs):
            if paragraph is None:
                continue
            paragraph = paragraph.strip()
            if paragraph:
                chunks.append({
                    "text": paragraph,
                    "start": text.find(paragraph),
                    "end": text.find(paragraph) + len(paragraph),
                    "length": self._count_tokens(paragraph),
                    "chunk_id": i,
                    "chunk_type": "paragraph"
                })
        
        return chunks
    
    def _split_sentences(self, text: str) -> List[str]:
        """Split text into sentences"""
        import re
        
        # Simple sentence splitting - can be enhanced with NLP libraries
        sentence_endings = r'[.!?]+'
        sentences = re.split(sentence_endings, text)
        
        # Clean up sentences
        cleaned_sentences = []
        for sentence in sentences:
            sentence = sentence.strip()
            if sentence:
                cleaned_sentences.append(sentence)
        
        return cleaned_sentences
    
    def _select_best_strategy_with_reason(self, text: str, **kwargs) -> Tuple[str, str]:
        """Smart strategy selection with source-based routing and confidence scoring."""
        if not text or text is None:
            logger.warning("TextChunker: No text content provided, using fixed_size strategy")
            return "fixed_size", "empty_text"
            
        logger.info(f"TextChunker: Analyzing content for smart strategy selection")
        logger.info(f"TextChunker: Content length: {len(text)} characters")
        logger.info(f"TextChunker: Text type: {type(text)}")
        logger.info(f"TextChunker: First 200 chars: {repr(text[:200]) if text else 'None'}")
        
        # Get source information from metadata if available
        source_type = kwargs.get('source_type', 'unknown')
        mime_type = kwargs.get('mime_type', '')
        
        logger.info(f"TextChunker: Source type: {source_type}, MIME type: {mime_type}")
        
        # For very short text, use fixed_size
        # Use token count for accurate comparison with chunk_size
        text_tokens = self._count_tokens(text.strip())
        if text_tokens < self.chunk_size:
            logger.info(f"TextChunker: Very short text ({text_tokens} tokens < {self.chunk_size}), using 'fixed_size' strategy")
            return "fixed_size", "short_text"
        
        # Route by source first (most reliable)
        if source_type == 'pdf' or mime_type == 'application/pdf':
            logger.info("TextChunker: PDF source detected, using semantic strategy")
            return "semantic", "source_type_pdf"
        elif source_type in ('md', 'markdown'):
            logger.info("TextChunker: Markdown source detected, using markdown_aware strategy")
            return "markdown_aware", "source_type_markdown"
        elif source_type in ('html',):
            logger.info("TextChunker: HTML source detected, using semantic strategy")
            return "semantic", "source_type_html"
        elif source_type in ('code', 'ipynb', 'py', 'js', 'java', 'cpp', 'c', 'cs'):
            logger.info("TextChunker: Code source detected, using code_aware strategy")
            return "code_aware", "source_type_code"
        elif source_type in ('json', 'yaml', 'toml', 'xml'):
            logger.info("TextChunker: Structured data source detected, using semantic strategy")
            return "semantic", "source_type_structured"
        elif source_type in ('pptx', 'slides', 'presentation'):
            logger.info("TextChunker: Presentation source detected, using semantic strategy")
            return "semantic", "source_type_presentation"
        elif source_type in ('transcript', 'srt', 'vtt', 'meet_notes'):
            logger.info("TextChunker: Transcript source detected, using semantic strategy")
            return "semantic", "source_type_transcript"
        
        # Fall back to content analysis for unknown sources
        return self._analyze_content_for_strategy(text, **kwargs), "content_analysis"
    
    def _analyze_content_for_strategy(self, text: str, **kwargs) -> str:
        """Analyze content with confidence scores for strategy selection"""
        logger.info(f"TextChunker: Analyzing content for strategy selection")
        logger.info(f"TextChunker: Text type: {type(text)}, length: {len(text) if text else 0}")
        
        # Score different content types with error handling
        try:
            pdf_score = self._score_pdf_artifacts(text)
            logger.info(f"TextChunker: PDF score: {pdf_score}")
        except Exception as e:
            logger.error(f"TextChunker: Error in _score_pdf_artifacts: {e}")
            pdf_score = 0.0
            
        try:
            code_score = self._score_code_like(text)
            logger.info(f"TextChunker: Code score: {code_score}")
        except Exception as e:
            logger.error(f"TextChunker: Error in _score_code_like: {e}")
            code_score = 0.0
            
        try:
            table_score = self._score_table_like(text)
            logger.info(f"TextChunker: Table score: {table_score}")
        except Exception as e:
            logger.error(f"TextChunker: Error in _score_table_like: {e}")
            table_score = 0.0
            
        try:
            structure_score = self._score_structure(text)
            logger.info(f"TextChunker: Structure score: {structure_score}")
        except Exception as e:
            logger.error(f"TextChunker: Error in _score_structure: {e}")
            structure_score = 0.0
        
        logger.info(f"TextChunker: Content scores - PDF: {pdf_score:.2f}, Code: {code_score:.2f}, Table: {table_score:.2f}, Structure: {structure_score:.2f}")
        
        # Only pick code_aware if confident AND not PDF-like
        if code_score > 0.7 and pdf_score < 0.3:
            logger.info(f"TextChunker: High code confidence ({code_score:.2f}), low PDF artifacts ({pdf_score:.2f})")
            return "code_aware"
        
        # Check for tables
        if table_score > 0.6:
            logger.info(f"TextChunker: Table content detected ({table_score:.2f}), using table_aware strategy")
            return "table_aware"
        
        # Prefer semantic for most content
        if structure_score > 0.4:
            logger.info(f"TextChunker: Good structure detected ({structure_score:.2f}), using semantic strategy")
            return "semantic"
        
        # Default to semantic for text content
        logger.info("TextChunker: Defaulting to semantic strategy")
        return "semantic"
    
    def _contains_code(self, text: str) -> bool:
        """Check if text contains code patterns - backward compatibility method"""
        return self._score_code_like(text) > 0.7
    
    def _contains_tables(self, text: str) -> bool:
        """Check if text contains table patterns - backward compatibility method"""
        return self._score_table_like(text) > 0.6
    
    def _is_structured_text(self, text: str) -> bool:
        """Check if text has structured formatting - backward compatibility method"""
        return self._score_structure(text) > 0.4
    
    def _contains_pdf_artifacts(self, text: str) -> bool:
        """Check if text contains PDF artifacts - backward compatibility method"""
        return self._score_pdf_artifacts(text) > 0.5
    
    def _score_pdf_artifacts(self, text: str) -> float:
        """Better PDF artifact detection using line-shape features and confidence scoring"""
        if not text:
            return 0.0
        
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            return 0.0
        
        n = len(lines)
        
        # Hyphenation and line wrapping indicators
        hyphen_wraps = sum(1 for line in lines if line.endswith('-')) / n
        
        # Lines ending without punctuation followed by lowercase (hard-wrap signal)
        no_punct_wraps = 0
        for i in range(n - 1):
            current_line = lines[i]
            next_line = lines[i + 1]
            if (not current_line.endswith(('.', '?', '!', ':')) and 
                next_line and next_line[0].islower()):
                no_punct_wraps += 1
        no_punct_wraps /= n
        
        # Indent variance (PDFs often have inconsistent indentation)
        indent_lengths = [len(line) - len(line.lstrip()) for line in lines]
        indent_std = 0
        if len(indent_lengths) > 1:
            try:
                import statistics
                indent_std = statistics.stdev(indent_lengths)
            except ImportError:
                # Fallback for older Python versions
                mean = sum(indent_lengths) / len(indent_lengths)
                variance = sum((x - mean) ** 2 for x in indent_lengths) / len(indent_lengths)
                indent_std = variance ** 0.5
        
        # De-emphasize common symbols that aren't really artifacts
        common_symbols = sum(1 for line in lines if any(c in line for c in ('•', '–', '—', '…', '©'))) / n
        
        # Weighted score
        score = (0.2 * hyphen_wraps + 
                 0.5 * no_punct_wraps + 
                 0.2 * min(indent_std / 10, 1.0) + 
                 0.1 * common_symbols)
        
        return min(score, 1.0)
    
    def _score_code_like(self, text: str) -> float:
        """Score how much text looks like code using multiple indicators"""
        if not text:
            return 0.0
        
        text_lower = text.lower()
        
        # Language keywords (strong indicators)
        keywords = ['def ', 'class ', 'function ', 'import ', 'from ', 'return ', 
                   'public ', 'private ', 'protected ', 'namespace ', 'using ',
                   '#include', '<?php', '<script', 'console.log', 'System.out.println',
                   'async def ', 'export ', 'module.exports', 'require(']
        keyword_count = sum(1 for keyword in keywords if keyword in text_lower)
        
        # Code patterns (brackets, semicolons, etc.)
        code_patterns = ['{', '}', '(', ')', ';', '=>', '->', '::', '++', '--', '&&', '||']
        pattern_count = sum(1 for pattern in code_patterns if pattern in text)
        
        # Comment markers
        comment_markers = ['//', '/*', '*/', '# ']
        comment_count = sum(1 for marker in comment_markers if marker in text)
        
        # Line analysis
        lines = [line for line in text.splitlines() if line.strip()]
        if lines:
            # Indent uniformity (code tends to have consistent indentation)
            indent_lengths = [len(line) - len(line.lstrip()) for line in lines]
            indent_std = 0
            if len(indent_lengths) > 1:
                try:
                    import statistics
                    indent_std = statistics.stdev(indent_lengths)
                except ImportError:
                    mean = sum(indent_lengths) / len(indent_lengths)
                    variance = sum((x - mean) ** 2 for x in indent_lengths) / len(indent_lengths)
                    indent_std = variance ** 0.5
            
            avg_line_len = sum(len(line) for line in lines) / len(lines)
        else:
            indent_std = 0
            avg_line_len = 0
        
        # Calculate score
        score = (0.4 * min(keyword_count / 6, 1.0) + 
                 0.3 * min(pattern_count / 200, 1.0) + 
                 0.2 * min(comment_count / 50, 1.0) + 
                 0.1 * min(indent_std / 8, 1.0))
        
        # Prose penalty - if lines are very long and indentation is uniform, likely prose
        if avg_line_len > 95 and indent_std < 2:
            score *= 0.5
        
        return min(score, 1.0)
    
    def _score_table_like(self, text: str) -> float:
        """Score how much text looks like table content"""
        if not text:
            return 0.0
        
        lines = text.splitlines()
        table_indicators = 0
        consecutive_table_lines = 0
        total_lines = len([line for line in lines if line.strip()])
        
        if total_lines == 0:
            return 0.0
        
        for line in lines:
            line = line.strip()
            if not line:
                continue
                
            # Check for table-like patterns
            if '|' in line and line.count('|') >= 2:  # Markdown tables
                table_indicators += 1
                consecutive_table_lines += 1
            elif '\t' in line:  # Tab-separated values
                table_indicators += 1
                consecutive_table_lines += 1
            elif line.count('  ') >= 3:  # Multiple spaces suggest table structure
                table_indicators += 1
                consecutive_table_lines += 1
            elif any(keyword in line.lower() for keyword in ['csv', 'tsv', 'table', 'row', 'column', 'header']):
                table_indicators += 1
                consecutive_table_lines += 1
            else:
                # Reset consecutive count for non-table lines
                consecutive_table_lines = 0
            
            # If we have consecutive table lines, it's more likely a table
            if consecutive_table_lines >= 3:
                return 0.9  # High confidence for consecutive table lines
        
        # Score based on proportion of table indicators
        table_ratio = table_indicators / total_lines
        return min(table_ratio * 1.5, 1.0)  # Boost score for table-heavy content
    
    def _score_structure(self, text: str) -> float:
        """Score how structured the text is (headings, lists, etc.)"""
        if not text or text is None:
            return 0.0
        
        logger.info(f"TextChunker: _score_structure called with text type: {type(text)}, length: {len(text) if text else 0}")
        
        lines = text.splitlines()
        logger.info(f"TextChunker: _score_structure split into {len(lines)} lines")
        
        structured_lines = 0
        total_lines = len([line for line in lines if line and line.strip()])
        
        if total_lines == 0:
            return 0.0
        
        for i, line in enumerate(lines):
            if line is None:
                logger.warning(f"TextChunker: _score_structure found None line at index {i}")
                continue
            line_stripped = line.strip()
            if not line_stripped:
                continue
                
            # Check for structured formatting
            if (line_stripped.startswith(('#', '*', '-', '1.', '2.', '3.', '4.', '5.', '6.', '7.', '8.', '9.')) or
                line_stripped.startswith(('•', '◦', '▪', '▫', 'Chapter ', 'Section ', 'Part ')) or
                re.match(r'^[A-Z][A-Z\s]{2,}$', line_stripped) or  # ALL CAPS short lines
                re.match(r'^\d+(\.\d+)*\s', line_stripped) or  # Numbered sections
                ':' in line_stripped and len(line_stripped.split(':')) == 2 and len(line_stripped.split(':')[0]) < 50):  # Key-value pairs
                structured_lines += 1
        
        # Calculate structure ratio
        structure_ratio = structured_lines / total_lines
        
        # Boost score for documents with good structure
        if structure_ratio > 0.1:
            return min(structure_ratio * 2, 1.0)
        else:
            return structure_ratio
    
    def _code_aware_chunking(self, text: str, **kwargs) -> List[Dict[str, Any]]:
        """Code-aware chunking that preserves function and class boundaries"""
        logger.info(f"TextChunker: Using code_aware chunking strategy")
        logger.info(f"TextChunker: Code-aware config - preserve_functions: {kwargs.get('preserve_functions', True)}, preserve_classes: {kwargs.get('preserve_classes', True)}")
        if not text or text is None:
            return []
        
        # Get configuration parameters with defaults
        preserve_functions = kwargs.get('preserve_functions', True)
        preserve_classes = kwargs.get('preserve_classes', True)
        
        chunks = []
        lines = text.split('\n')
        current_chunk = ""
        current_start = 0
        text_position = 0
        
        for i, line in enumerate(lines):
            if line is None:
                continue
            line_length = len(line) + 1  # +1 for newline
            
            # Check for function/class definitions if preservation is enabled
            should_start_new_chunk = False
            
            if line is not None:
                line_stripped = line.strip()
                if preserve_functions and line_stripped.startswith(('def ', 'function ', 'async def ')):
                    should_start_new_chunk = True
                elif preserve_classes and line_stripped.startswith(('class ', 'interface ', 'trait ')):
                    should_start_new_chunk = True
            
            # If we should start a new chunk and current chunk is large enough
            if should_start_new_chunk and current_chunk and self._count_tokens(current_chunk) > self.chunk_size:
                # Save current chunk
                chunks.append({
                    "text": current_chunk.strip(),
                    "start": current_start,
                    "end": text_position,
                    "length": self._count_tokens(current_chunk.strip()),
                    "chunk_id": len(chunks),
                    "chunk_type": "code_aware"
                })
                
                # Start new chunk with current line
                current_chunk = line + '\n'
                current_start = text_position
            else:
                current_chunk += line + '\n'
            
            text_position += line_length
            
            # If current chunk exceeds size limit, force a break
            if self._count_tokens(current_chunk) > self.chunk_size * 2:
                # Find a good break point (end of a statement)
                chunk_lines = current_chunk.split('\n')
                break_point = len(chunk_lines) - 1
                
                # Look for statement endings
                for j, chunk_line in enumerate(chunk_lines):
                    if chunk_line.strip().endswith((';', ':', '}', ')')):
                        break_point = j + 1
                        break
                
                # Create chunk up to break point
                chunk_text = '\n'.join(chunk_lines[:break_point])
                chunks.append({
                    "text": chunk_text.strip(),
                    "start": current_start,
                    "end": current_start + len(chunk_text),
                    "length": self._count_tokens(chunk_text.strip()),
                    "chunk_id": len(chunks),
                    "chunk_type": "code_aware"
                })
                
                # Continue with remaining text
                current_chunk = '\n'.join(chunk_lines[break_point:]) + '\n'
                current_start = current_start + len(chunk_text)
        
        # Add final chunk
        if current_chunk.strip():
            chunks.append({
                "text": current_chunk.strip(),
                "start": current_start,
                "end": text_position,
                "length": self._count_tokens(current_chunk.strip()),
                "chunk_id": len(chunks),
                "chunk_type": "code_aware"
            })
        
        return chunks
    
    def _table_aware_chunking(self, text: str, **kwargs) -> List[Dict[str, Any]]:
        """Table-aware chunking that preserves table structure"""
        logger.info(f"TextChunker: Using table_aware chunking strategy")
        logger.info(f"TextChunker: Table-aware config - preserve_table_structure: {kwargs.get('preserve_table_structure', True)}")
        if not text or text is None:
            return []
        
        # Get configuration parameters with defaults
        preserve_table_structure = kwargs.get('preserve_table_structure', True)
        
        chunks = []
        lines = text.split('\n')
        current_chunk = ""
        current_start = 0
        text_position = 0
        
        for i, line in enumerate(lines):
            if line is None:
                continue
            line_length = len(line) + 1  # +1 for newline
            
            # Check if this line is part of a table
            is_table_line = (
                '|' in line and line.count('|') >= 2 or  # Markdown tables
                '\t' in line or  # Tab-separated values
                line.count('  ') >= 3 or  # Multiple spaces suggest table structure
                any(keyword in line.lower() for keyword in ['csv', 'tsv', 'table', 'row', 'column', 'header'])
            )
            
            # If we're switching between table and non-table content and preservation is enabled
            should_start_new_chunk = False
            if preserve_table_structure:
                # Check if previous line was table content
                prev_line = lines[i-1] if i > 0 else ""
                prev_is_table = (
                    '|' in prev_line and prev_line.count('|') >= 2 or
                    '\t' in prev_line or
                    prev_line.count('  ') >= 3 or
                    any(keyword in prev_line.lower() for keyword in ['csv', 'tsv', 'table', 'row', 'column', 'header'])
                )
                
                # Start new chunk when switching between table and non-table content
                if is_table_line != prev_is_table and current_chunk and self._count_tokens(current_chunk) > self.chunk_size:
                    should_start_new_chunk = True
            
            # If we should start a new chunk
            if should_start_new_chunk and current_chunk:
                # Save current chunk
                chunks.append({
                    "text": current_chunk.strip(),
                    "start": current_start,
                    "end": text_position,
                    "length": self._count_tokens(current_chunk.strip()),
                    "chunk_id": len(chunks),
                    "chunk_type": "table_aware"
                })
                
                # Start new chunk with current line
                current_chunk = line + '\n'
                current_start = text_position
            else:
                current_chunk += line + '\n'
            
            text_position += line_length
            
            # If current chunk exceeds size limit, force a break
            if self._count_tokens(current_chunk) > self.chunk_size * 2:
                # Find a good break point (end of table or paragraph)
                chunk_lines = current_chunk.split('\n')
                break_point = len(chunk_lines) - 1
                
                # Look for natural break points
                for j, chunk_line in enumerate(chunk_lines):
                    if not chunk_line.strip():  # Empty line
                        break_point = j + 1
                        break
                    elif preserve_table_structure and '|' in chunk_line and chunk_line.count('|') >= 2:
                        # End of table section
                        break_point = j + 1
                        break
                
                # Create chunk up to break point
                chunk_text = '\n'.join(chunk_lines[:break_point])
                chunks.append({
                    "text": chunk_text.strip(),
                    "start": current_start,
                    "end": current_start + len(chunk_text),
                    "length": self._count_tokens(chunk_text.strip()),
                    "chunk_id": len(chunks),
                    "chunk_type": "table_aware"
                })
                
                # Continue with remaining text
                current_chunk = '\n'.join(chunk_lines[break_point:]) + '\n'
                current_start = current_start + len(chunk_text)
        
        # Add final chunk
        if current_chunk.strip():
            chunks.append({
                "text": current_chunk.strip(),
                "start": current_start,
                "end": text_position,
                "length": self._count_tokens(current_chunk.strip()),
                "chunk_id": len(chunks),
                "chunk_type": "table_aware"
            })
        
        return chunks

    def _parent_child_chunking(
        self,
        text: str,
        parent_chunk_size: int = 1024,
        child_chunk_size: int = 256,
        child_overlap: int = 40,
        **kwargs
    ) -> List[Dict[str, Any]]:
        """
        Parent-child chunking strategy for improved RAG retrieval.

        Creates a two-tier hierarchy:
        - Parent chunks (~1024 tokens): Large chunks providing rich context
        - Child chunks (~256 tokens): Small chunks for precise retrieval

        At retrieval time:
        - Search uses child chunks (better precision)
        - Results return parent chunk content (better context)

        This combines the benefits of small-chunk precision with large-chunk context.

        Args:
            text: Text to chunk
            parent_chunk_size: Target size for parent chunks in tokens (~1024)
            child_chunk_size: Target size for child chunks in tokens (~256)
            child_overlap: Overlap between child chunks
            **kwargs: May contain 'strategies' dict with 'parent_child' config

        Returns:
            List of chunks with chunk_level='parent' or 'child' and parent references
        """
        # Check for strategy-specific config from cascading config system
        strategies = kwargs.get('strategies', {})
        if isinstance(strategies, dict) and 'parent_child' in strategies:
            pc_config = strategies['parent_child']
            parent_chunk_size = pc_config.get('parent_chunk_size', parent_chunk_size)
            child_chunk_size = pc_config.get('child_chunk_size', child_chunk_size)
            child_overlap = pc_config.get('child_overlap', child_overlap)

        logger.info(
            f"TextChunker: Using parent_child chunking strategy "
            f"(parent_size={parent_chunk_size}, child_size={child_chunk_size})"
        )

        if not text or text is None:
            return []

        all_chunks: List[Dict[str, Any]] = []
        parent_id_counter = 0
        child_id_counter = 0

        # Step 1: Create parent chunks using semantic chunking approach
        # Temporarily adjust chunk_size for parent chunking
        original_chunk_size = self.chunk_size
        original_max_chunk_size = self.max_chunk_size
        self.chunk_size = parent_chunk_size
        self.max_chunk_size = int(parent_chunk_size * 1.5)

        parent_chunks = self._semantic_chunking(text)

        # Restore original settings
        self.chunk_size = original_chunk_size
        self.max_chunk_size = original_max_chunk_size

        # Step 2: For each parent chunk, create child chunks
        for parent in parent_chunks:
            parent_text = parent["text"]
            parent_start = parent["start"]
            parent_tokens = parent["length"]

            # Create parent chunk record
            parent_chunk_id = f"parent_{parent_id_counter}"
            parent_record = {
                "text": parent_text,
                "start": parent_start,
                "end": parent["end"],
                "length": parent_tokens,
                "chunk_id": len(all_chunks),
                "chunk_type": "parent_child",
                "chunk_level": "parent",
                "parent_chunk_local_id": parent_chunk_id,
                "parent_chunk_id": None,  # Parents have no parent
                "child_chunk_ids": [],  # Will be populated below
            }
            parent_index_in_list = len(all_chunks)
            all_chunks.append(parent_record)
            parent_id_counter += 1

            # If parent is small enough, skip creating children
            if parent_tokens <= child_chunk_size * 1.5:
                # Mark as leaf (small parent, no children needed)
                parent_record["chunk_level"] = "leaf"
                continue

            # Step 3: Create child chunks within this parent
            # Use fixed_size chunking for children with child settings
            child_chunks = self._create_child_chunks(
                parent_text,
                parent_start,
                child_chunk_size,
                child_overlap,
                parent_chunk_id,
            )

            # Add children to parent's child list and to main list
            for child in child_chunks:
                child["chunk_id"] = len(all_chunks)
                child["chunk_type"] = "parent_child"
                child["chunk_level"] = "child"
                parent_record["child_chunk_ids"].append(len(all_chunks))
                all_chunks.append(child)
                child_id_counter += 1

        # Log statistics
        parents = [c for c in all_chunks if c.get("chunk_level") == "parent"]
        children = [c for c in all_chunks if c.get("chunk_level") == "child"]
        leaves = [c for c in all_chunks if c.get("chunk_level") == "leaf"]
        logger.info(
            f"Parent-child chunking complete: {len(parents)} parents, "
            f"{len(children)} children, {len(leaves)} leaves"
        )

        return all_chunks

    def _create_child_chunks(
        self,
        text: str,
        parent_start_offset: int,
        child_chunk_size: int,
        child_overlap: int,
        parent_chunk_local_id: str,
    ) -> List[Dict[str, Any]]:
        """Create child chunks within a parent chunk."""
        if not text:
            return []

        chunks: List[Dict[str, Any]] = []
        lines = text.split('\n')
        current_chunk = ""
        current_start = 0
        text_position = 0

        for line in lines:
            line_length = len(line) + 1  # +1 for newline
            current_chunk += line + '\n'
            text_position += line_length

            current_tokens = self._count_tokens(current_chunk.strip())

            # Check if we should emit a chunk
            if current_tokens >= child_chunk_size:
                # Find a good break point
                chunk_lines = current_chunk.split('\n')
                best_break = len(chunk_lines) - 1

                # Look for sentence/paragraph breaks
                cumulative = ""
                for j, cl in enumerate(chunk_lines[:-1]):
                    cumulative += cl + '\n'
                    cumulative_tokens = self._count_tokens(cumulative)
                    if cumulative_tokens >= child_chunk_size * 0.7:
                        # Good enough break point
                        if not cl.strip() or cl.strip().endswith(('.', '!', '?', ':')):
                            best_break = j + 1
                            break

                # Create chunk
                chunk_text = '\n'.join(chunk_lines[:best_break]).strip()
                if chunk_text:
                    chunks.append({
                        "text": chunk_text,
                        "start": parent_start_offset + current_start,
                        "end": parent_start_offset + current_start + len(chunk_text),
                        "length": self._count_tokens(chunk_text),
                        "parent_chunk_local_id": parent_chunk_local_id,
                    })

                # Handle overlap - keep last portion
                remaining = '\n'.join(chunk_lines[best_break:])
                remaining_tokens = self._count_tokens(remaining)
                if remaining_tokens > child_overlap:
                    # Keep only overlap amount
                    current_chunk = remaining[-child_overlap * 4:]  # Approximate chars
                    current_start = text_position - len(current_chunk)
                else:
                    current_chunk = remaining
                    current_start = text_position - len(remaining)

        # Final chunk
        if current_chunk.strip():
            chunks.append({
                "text": current_chunk.strip(),
                "start": parent_start_offset + current_start,
                "end": parent_start_offset + text_position,
                "length": self._count_tokens(current_chunk.strip()),
                "parent_chunk_local_id": parent_chunk_local_id,
            })

        return chunks

    def _identify_section_breaks(self, lines: List[str]) -> Set[int]:
        """Identify potential section breaks in text lines with enhanced detection"""
        section_breaks = set()
        
        for i, line in enumerate(lines):
            if line is None:
                continue
            line = line.strip()
            if not line:
                continue
            
            # 1. Heading patterns (Markdown, numbered, Roman numerals)
            if (re.match(r'^(#{1,6}\s|\d+(\.\d+){1,3}\s|[IVXLC]+\.\s)', line) or
                re.match(r'^[A-Z][A-Z\s]{2,}$', line)):  # ALL CAPS short lines
                section_breaks.add(i)
            
            # 2. Significant length changes between lines
            if i > 0 and i < len(lines) - 1:
                prev_line = lines[i-1].strip()
                next_line = lines[i+1].strip()
                if prev_line and next_line:
                    current_len = len(line)
                    prev_len = len(prev_line)
                    next_len = len(next_line)
                    if (current_len < prev_len * 0.5 or current_len > prev_len * 2.0 or
                        current_len < next_len * 0.5 or current_len > next_len * 2.0):
                        section_breaks.add(i)
            
            # 3. Numbering and bullet patterns
            if re.match(r'^(\d+\.\s|[•◦▪▫\-*]\s)', line):
                section_breaks.add(i)
            
            # 4. Caption/link blocks
            if re.match(r'^(Figure|Table|Algorithm|Section|Chapter)', line, re.IGNORECASE):
                section_breaks.add(i)
            
            # 5. All-caps short lines (≥80% letters uppercase) - common in PDFs
            if len(line) < 100 and len(line) > 5:
                letters = sum(1 for char in line if char.isalpha())
                if letters > 0:
                    uppercase_ratio = sum(1 for char in line if char.isupper()) / letters
                    if uppercase_ratio >= 0.8:
                        section_breaks.add(i)
            
            # 6. Left-indent analysis (if new line's indent << rolling median, likely header)
            if i > 0:
                current_indent = len(line) - len(line.lstrip())
                prev_indent = len(lines[i-1]) - len(lines[i-1].lstrip())
                if current_indent < prev_indent * 0.5 and current_indent < 10:
                    section_breaks.add(i)
        
        # 7. Vertical whitespace gaps (≥2 consecutive blank lines as section split)
        for i in range(len(lines) - 1):
            if not lines[i].strip() and not lines[i+1].strip():
                # Find the next non-blank line
                next_nonblank = i + 2
                while next_nonblank < len(lines) and not lines[next_nonblank].strip():
                    next_nonblank += 1
                if next_nonblank < len(lines):
                    section_breaks.add(next_nonblank)
        
        return section_breaks

class VectorEmbeddingService:
    """Service for generating and managing vector embeddings"""
    
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.cache_service = get_file_cache_service(ecosystem_id)
        self.content_extraction_service = get_content_extraction_service(ecosystem_id)
        
        # Load canonical chunking config (settings.chunking_config with cascading fallback).
        # The values below are last-resort fallbacks only — overridden by
        # `get_chunking_runtime_config` (which itself merges admin + ecosystem
        # `chunking_config` settings). They mirror the defaults in
        # `CascadingConfigManager.get_chunking_config` so behavior is
        # consistent if either path fails.
        chunk_size = 512
        chunk_overlap = 80
        min_chunk_size = 200
        max_chunk_size = 1024
        tokenizer_config: Dict[str, Any] = {}

        try:
            from modules.cascading_config import CascadingConfigManager

            config_manager = CascadingConfigManager()
            runtime_cfg = config_manager.get_chunking_runtime_config(ecosystem_id)
            chunk_size = int(runtime_cfg.get("chunk_size", chunk_size))
            chunk_overlap = int(runtime_cfg.get("chunk_overlap", chunk_overlap))
            min_chunk_size = int(runtime_cfg.get("min_chunk_size", min_chunk_size))
            max_chunk_size = int(runtime_cfg.get("max_chunk_size", max_chunk_size))
            tokenizer_config = runtime_cfg.get("tokenizer") or {}
            logger.info(
                "Loaded chunking config for ecosystem %s: strategy=%s size=%s overlap=%s min=%s max=%s",
                ecosystem_id,
                runtime_cfg.get("strategy"),
                chunk_size,
                chunk_overlap,
                min_chunk_size,
                max_chunk_size,
            )
        except Exception as e:
            logger.warning("Could not load chunking config for ecosystem %s, using defaults: %s", ecosystem_id, e)
        
        # Initialize text chunker with ecosystem-specific settings
        self.text_chunker = TextChunker(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            min_chunk_size=min_chunk_size,
            max_chunk_size=max_chunk_size,
            tokenizer_config=tokenizer_config,
        )
        
        # Embedding model configuration
        self.embedding_model = None
        self.embedding_dimensions = 1536  # Default for OpenAI embeddings
        
        # Vector database configuration
        self.vector_db_config = {
            "collection_name": f"ecosystem_{ecosystem_id}_embeddings",
            "distance_metric": "cosine",
            "index_type": "hnsw"
        }
    
    async def configure_embedding_model(self, model_name: str, config: Dict[str, Any]) -> bool:
        """Configure the embedding model to use"""
        try:
            # This would integrate with the existing provider system
            # For now, we'll use a mock configuration
            self.embedding_model = {
                "name": model_name,
                "config": config,
                "dimensions": config.get("dimensions", 1536)
            }
            
            self.embedding_dimensions = self.embedding_model["dimensions"]
            
            logger.info(f"Configured embedding model: {model_name}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to configure embedding model: {e}")
            return False
    
    async def generate_embeddings(self, text: str, metadata: Optional[Dict[str, Any]] = None) -> List[float]:
        """Generate embeddings for text using configured model"""
        # This would integrate with actual embedding models
        # For now, we'll generate mock embeddings
        
        if not self.embedding_model:
            raise RuntimeError("No embedding model configured")
        
        # Generate deterministic mock embeddings based on text hash
        text_hash = hashlib.sha256(text.encode()).hexdigest()
        np.random.seed(int(text_hash[:8], 16))
        
        # Generate random vector with specified dimensions
        embedding = np.random.normal(0, 1, self.embedding_dimensions)
        
        # Normalize to unit vector
        embedding = embedding / np.linalg.norm(embedding)
        
        return embedding.tolist()

    def _detect_content_type(self, file_path: str, mime_type: str = "") -> str:
        """
        Detect content type from file path and mime type for chunking optimization.

        Returns one of: faq, api_reference, code, documentation, narrative,
        research_papers, conversation, or 'general' if unknown.

        This enables content-type specific chunking where:
        - faq: Small chunks (128) for precise Q&A retrieval
        - code: Larger chunks (512) to preserve function context
        - documentation: Standard precision-optimized (384)
        etc.
        """
        filename = os.path.basename(file_path).lower()
        extension = Path(file_path).suffix.lower()

        # Code files
        code_extensions = {
            '.py', '.js', '.ts', '.jsx', '.tsx', '.java', '.cpp', '.c', '.h',
            '.cs', '.go', '.rs', '.rb', '.php', '.swift', '.kt', '.scala',
            '.vue', '.svelte', '.sql', '.sh', '.bash', '.ps1', '.yaml', '.yml', '.json'
        }
        if extension in code_extensions or mime_type in ['text/x-python', 'application/javascript']:
            return 'code'

        # API reference patterns
        api_patterns = ['api', 'swagger', 'openapi', 'reference', 'endpoint']
        if any(p in filename for p in api_patterns):
            return 'api_reference'

        # FAQ patterns
        faq_patterns = ['faq', 'qa', 'questions', 'answers', 'help']
        if any(p in filename for p in faq_patterns):
            return 'faq'

        # Research papers
        research_patterns = ['research', 'paper', 'study', 'analysis', 'journal', 'arxiv']
        if any(p in filename for p in research_patterns) or extension == '.pdf':
            return 'research_papers'

        # Conversation/chat logs
        conversation_patterns = ['chat', 'conversation', 'transcript', 'message', 'log']
        if any(p in filename for p in conversation_patterns):
            return 'conversation'

        # Documentation patterns
        doc_patterns = ['readme', 'docs', 'documentation', 'guide', 'tutorial', 'manual', 'howto']
        if any(p in filename for p in doc_patterns) or extension in ['.md', '.rst', '.txt']:
            return 'documentation'

        # Narrative content (blog, articles)
        narrative_patterns = ['blog', 'article', 'post', 'story', 'news']
        if any(p in filename for p in narrative_patterns):
            return 'narrative'

        # Default to documentation for markdown, general for others
        if extension in ['.md', '.mdx']:
            return 'documentation'

        return 'general'

    async def process_file_for_embeddings(
        self,
        file_path: str,
        mime_type: str,
        chunking_strategy: str = "smart",
        metadata: Optional[Dict[str, Any]] = None,
        content_type: Optional[str] = None,
        chunking_override: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Process file and generate embeddings for all chunks.

        Args:
            file_path: Path to the file to process
            mime_type: MIME type of the file
            chunking_strategy: Chunking strategy to use (smart, semantic, code_aware, etc.)
            metadata: Additional metadata (must include 'ecosystem_id' for config lookup)
            content_type: Optional content type override (faq, code, documentation, etc.)
                         If not provided, will be auto-detected from file path/mime type
            chunking_override: Optional dict to override chunking config
                              (chunk_size, chunk_overlap, strategy, min/max_chunk_size)

        Returns:
            Dict with success status, chunks, embeddings, and processing info
        """

        # Detect content type if not provided
        detected_content_type = content_type or self._detect_content_type(file_path, mime_type)

        # Check cache first (include content type in key)
        cache_key = f"vector_embeddings:{os.path.basename(file_path)}:{chunking_strategy}:{detected_content_type}"
        cached_result = await self.cache_service.get_cached_file_metadata(cache_key)
        if cached_result:
            logger.debug(f"Cache hit for vector embeddings: {file_path}")
            return cached_result

        # Extract content first
        extraction_result = await self.content_extraction_service.extract_content(
            file_path, mime_type, metadata
        )

        if not extraction_result["success"]:
            return {
                "success": False,
                "error": f"Content extraction failed: {extraction_result.get('error', 'Unknown error')}",
                "extraction_result": extraction_result
            }

        # Chunk the extracted text using enhanced chunking
        text_content = extraction_result.get("text_content", "") or ""

        # Get chunking configuration with content-type awareness
        chunking_config = {}
        ecosystem_id = self.ecosystem_id
        if metadata and 'ecosystem_id' in metadata:
            ecosystem_id = metadata['ecosystem_id']

        try:
            from modules.cascading_config import CascadingConfigManager
            config_manager = CascadingConfigManager()

            # If explicit override provided, use it
            if chunking_override:
                chunking_config = chunking_override
                logger.info(f"Using explicit chunking override for {file_path}")
            else:
                # Get content-type specific config (2026 best practice)
                chunking_config = config_manager.get_content_type_chunking_config(
                    ecosystem_id,
                    detected_content_type
                )
                logger.info(
                    f"Using content-type '{detected_content_type}' chunking for {file_path}: "
                    f"size={chunking_config.get('chunk_size')}, "
                    f"overlap={chunking_config.get('chunk_overlap')}, "
                    f"strategy={chunking_config.get('strategy')}"
                )

                # Override strategy from config if present
                if chunking_config.get('strategy'):
                    chunking_strategy = chunking_config['strategy']
        except Exception as e:
            logger.warning(f"Could not get chunking configuration: {e}")
        
        chunks = self.text_chunker.chunk_text(text_content, chunking_strategy, **chunking_config)
        
        if not chunks:
            return {
                "success": False,
                "error": "No text chunks generated from content",
                "extraction_result": extraction_result
            }
        
        # Generate embeddings for each chunk
        embeddings_result = await self._generate_chunk_embeddings(
            chunks, file_path, mime_type, metadata
        )
        
        # Combine results
        result = {
            "success": True,
            "file_path": file_path,
            "mime_type": mime_type,
            "chunking_strategy": chunking_strategy,
            "total_chunks": len(chunks),
            "chunks": chunks,
            "embeddings": embeddings_result["embeddings"],
            "processing_time": embeddings_result["processing_time"],
            "extraction_result": extraction_result,
            "metadata": metadata or {}
        }
        
        # Cache result
        await self.cache_service.cache_file_metadata(cache_key, result)
        
        # Publish embedding completion event
        file_message_bus.publish_event(
            FileProcessingEvent.EMBEDDINGS_GENERATED,
            {
                "file_path": file_path,
                "mime_type": mime_type,
                "total_chunks": len(chunks),
                "chunking_strategy": chunking_strategy,
                "processing_time": embeddings_result["processing_time"]
            },
            self.ecosystem_id
        )
        
        return result
    
    async def _generate_chunk_embeddings(self, chunks: List[Dict[str, Any]],
                                       file_path: str, mime_type: str,
                                       metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Generate embeddings for text chunks"""

        start_time = datetime.now(timezone.utc)
        embeddings = []

        # Monitor embedding generation performance with tracing
        async with rag_processing_span(
            operation_type="chunk_embedding_generation",
            provider=self.embedding_model["name"] if self.embedding_model else "unknown",
            ecosystem_id=self.ecosystem_id,
            file_size=len(chunks) * 1000,  # Approximate
            metadata={
                "total_chunks": len(chunks),
                "chunking_strategy": "smart",
                "file_path": file_path
            }
        ):
            async with file_performance_monitor.monitor_operation(
            operation_type=OperationType.EMBEDDING_GENERATION,
            provider=self.embedding_model["name"] if self.embedding_model else "unknown",
            ecosystem_id=self.ecosystem_id,
            file_size=len(chunks) * 1000,  # Approximate
            metadata={
                "operation": "chunk_embedding_generation",
                "total_chunks": len(chunks),
                "chunking_strategy": "smart",
                "file_path": file_path
            }
            ):
                # Generate embeddings for each chunk
                for i, chunk in enumerate(chunks):
                    try:
                        # Generate embedding
                        metadata_dict = {
                            "chunk_id": chunk["chunk_id"],
                            "chunk_type": chunk.get("chunk_type", "unknown"),
                            "file_path": file_path,
                            "mime_type": mime_type,
                            **(metadata or {})
                        }
                        embedding_vector = await self.generate_embeddings(chunk["text"], metadata_dict)

                        # Create embedding record
                        embedding_record = {
                            "chunk_id": chunk["chunk_id"],
                            "chunk_text": chunk["text"],
                            "chunk_metadata": {
                                "start": chunk["start"],
                                "end": chunk["end"],
                                "length": chunk["length"],
                                "chunk_type": chunk.get("chunk_type", "unknown")
                            },
                            "embedding_vector": embedding_vector,
                            "embedding_dimensions": len(embedding_vector),
                            "file_path": file_path,
                            "mime_type": mime_type,
                            "metadata": metadata or {},
                            "generated_at": datetime.now(timezone.utc).isoformat()
                        }

                        embeddings.append(embedding_record)

                        # Log progress for large files
                        if len(chunks) > 10 and (i + 1) % 10 == 0:
                            logger.info(f"Generated embeddings for {i + 1}/{len(chunks)} chunks")

                    except Exception as e:
                        logger.error(f"Failed to generate embedding for chunk {i}: {e}")
                        # Continue with other chunks
                        embeddings.append({
                            "chunk_id": chunk["chunk_id"],
                            "chunk_text": chunk["text"],
                            "error": str(e),
                            "file_path": file_path
                        })
        
        processing_time = (datetime.now(timezone.utc) - start_time).total_seconds()

        # Emit timeline event for embedding generation (best-effort, once per batch)
        try:
            from modules.database import SessionLocal
            from modules.timeline.emitters import emit_vector_event

            agent_id = (metadata or {}).get("agent_id")
            timeline_db = SessionLocal()
            try:
                emit_vector_event(
                    db=timeline_db,
                    ecosystem_id=self.ecosystem_id,
                    agent_id=agent_id,
                    operation_type="embedding_generated",
                    metadata={
                        "ecosystem_id": self.ecosystem_id,
                        "agent_id": agent_id,
                        "file_path": file_path,
                        "mime_type": mime_type,
                        "total_chunks": len(chunks),
                        "successful_embeddings": len([e for e in embeddings if "embedding_vector" in e]),
                        "failed_embeddings": len([e for e in embeddings if "error" in e]),
                        "status": "completed",
                    },
                    duration_ms=int(processing_time * 1000),
                    include_snapshot=False,
                )
            finally:
                timeline_db.close()
        except Exception as e:
            logger.debug("Could not emit timeline event for embedding generation: %s", e)
        
        return {
            "embeddings": embeddings,
            "processing_time": processing_time,
            "successful_embeddings": len([e for e in embeddings if "embedding_vector" in e]),
            "failed_embeddings": len([e for e in embeddings if "error" in e])
        }
    
    async def batch_process_files(self, files: List[Tuple[str, str, str, Optional[Dict[str, Any]]]]) -> List[Dict[str, Any]]:
        """Process multiple files for embeddings concurrently"""
        tasks = []
        for file_path, mime_type, chunking_strategy, metadata in files:
            task = self.process_file_for_embeddings(file_path, mime_type, chunking_strategy, metadata)
            tasks.append(task)
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Process results and handle exceptions
        processed_results = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                processed_results.append({
                    "success": False,
                    "error": str(result),
                    "file_path": files[i][0],
                    "mime_type": files[i][1]
                })
            else:
                processed_results.append(result)
        
        return processed_results
    
    async def search_similar_chunks(self, query_text: str, top_k: int = 10, 
                                  filters: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Search for similar text chunks using vector similarity"""
        
        # Generate embedding for query
        query_embedding = await self.generate_embeddings(query_text, {"query": True})
        
        # This would integrate with actual vector databases
        # For now, we'll return mock results
        
        mock_results = []
        for i in range(min(top_k, 5)):  # Mock top 5 results
            mock_results.append({
                "chunk_id": f"mock_chunk_{i}",
                "chunk_text": f"Mock similar text chunk {i}",
                "similarity_score": 0.9 - (i * 0.1),
                "file_path": f"mock_file_{i}.txt",
                "mime_type": "text/plain",
                "metadata": {"mock": True}
            })
        
        return mock_results
    
    async def store_embeddings_in_vector_db(self, embeddings_result: Dict[str, Any], 
                                          vector_db_name: str = "chroma") -> bool:
        """Store generated embeddings in specified vector database"""
        
        if not embeddings_result["success"]:
            logger.error("Cannot store embeddings from failed result")
            return False
        
        try:
            # This would integrate with actual vector databases
            # For now, we'll simulate storage
            
            total_embeddings = len(embeddings_result["embeddings"])
            successful_storage = 0
            
            for embedding_record in embeddings_result["embeddings"]:
                if "embedding_vector" in embedding_record:
                    # Simulate storage operation
                    await asyncio.sleep(0.01)  # Mock delay
                    successful_storage += 1
            
            logger.info(f"Stored {successful_storage}/{total_embeddings} embeddings in {vector_db_name}")
            
            # Publish storage completion event
            file_message_bus.publish_event(
                FileProcessingEvent.EMBEDDINGS_STORED,
                {
                    "vector_db": vector_db_name,
                    "total_embeddings": total_embeddings,
                    "successful_storage": successful_storage,
                    "file_path": embeddings_result["file_path"]
                },
                self.ecosystem_id
            )
            
            return successful_storage == total_embeddings
            
        except Exception as e:
            logger.error(f"Failed to store embeddings in {vector_db_name}: {e}")
            return False
    
    async def get_embedding_stats(self) -> Dict[str, Any]:
        """Get statistics about embedding generation and storage"""
        stats = {
            "ecosystem_id": self.ecosystem_id,
            "embedding_model": self.embedding_model,
            "vector_db_config": self.vector_db_config,
            "text_chunker_config": {
                "chunk_size": self.text_chunker.chunk_size,
                "chunk_overlap": self.text_chunker.chunk_overlap
            },
            "supported_chunking_strategies": ["fixed_size", "semantic", "paragraph", "code_aware", "table_aware", "parent_child", "smart"]
        }
        
        return stats
    
    async def cleanup_embeddings_cache(self) -> bool:
        """Clean up cached embedding results"""
        try:
            # This would clean up vector database caches
            # For now, we'll just log the operation
            logger.info("Cleaned up embeddings cache")
            return True
        except Exception as e:
            logger.error(f"Failed to cleanup embeddings cache: {e}")
            return False

# Global embedding service instances (one per ecosystem)
_ecosystem_embedding_services: Dict[int, VectorEmbeddingService] = {}

def get_vector_embedding_service(ecosystem_id: int) -> VectorEmbeddingService:
    """Get or create vector embedding service for ecosystem"""
    if ecosystem_id not in _ecosystem_embedding_services:
        _ecosystem_embedding_services[ecosystem_id] = VectorEmbeddingService(ecosystem_id)
    
    return _ecosystem_embedding_services[ecosystem_id] 