#!/usr/bin/env python3
"""
Migrate Sonder Uncertainly HTML documents to new package format.

Converts 313 HTML files from imports/ecosystems-to-migrate/sonder-uncertainly/documents/
to imports/packages/platform/ecosystems/sonder-uncertainly/documents/articles/
"""

import os
import re
import json
from pathlib import Path
from html.parser import HTMLParser
from html import unescape

# Paths
SOURCE_DIR = Path("imports/ecosystems-to-migrate/sonder-uncertainly/documents")
TARGET_DIR = Path("imports/packages/platform/ecosystems/sonder-uncertainly/documents")
ARTICLES_DIR = TARGET_DIR / "articles"


class HTMLToMarkdown(HTMLParser):
    """Simple HTML to Markdown converter."""

    def __init__(self):
        super().__init__()
        self.result = []
        self.current_tag = None
        self.list_type = None
        self.in_blockquote = False
        self.skip_content = False

    def handle_starttag(self, tag, attrs):
        self.current_tag = tag

        if tag in ('script', 'style', 'button', 'svg', 'picture', 'source'):
            self.skip_content = True
        elif tag == 'h1':
            self.result.append('\n# ')
        elif tag == 'h2':
            self.result.append('\n## ')
        elif tag == 'h3':
            self.result.append('\n### ')
        elif tag == 'h4':
            self.result.append('\n#### ')
        elif tag == 'p':
            self.result.append('\n\n')
        elif tag == 'br':
            self.result.append('\n')
        elif tag == 'strong' or tag == 'b':
            self.result.append('**')
        elif tag == 'em' or tag == 'i':
            self.result.append('*')
        elif tag == 'a':
            href = dict(attrs).get('href', '')
            if href and not href.startswith('#'):
                self.result.append('[')
                self._pending_href = href
            else:
                self._pending_href = None
        elif tag == 'ul':
            self.list_type = 'ul'
            self.result.append('\n')
        elif tag == 'ol':
            self.list_type = 'ol'
            self._ol_counter = 1
            self.result.append('\n')
        elif tag == 'li':
            if self.list_type == 'ol':
                self.result.append(f'{self._ol_counter}. ')
                self._ol_counter += 1
            else:
                self.result.append('- ')
        elif tag == 'blockquote':
            self.in_blockquote = True
            self.result.append('\n> ')
        elif tag == 'hr':
            self.result.append('\n---\n')
        elif tag == 'img':
            attrs_dict = dict(attrs)
            alt = attrs_dict.get('alt', '')
            src = attrs_dict.get('src', '')
            if src and 'substack' in src:
                # Keep Substack image references
                self.result.append(f'\n![{alt}]({src})\n')
        elif tag == 'code':
            self.result.append('`')
        elif tag == 'pre':
            self.result.append('\n```\n')

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'button', 'svg', 'picture', 'source'):
            self.skip_content = False
        elif tag in ('h1', 'h2', 'h3', 'h4'):
            self.result.append('\n')
        elif tag == 'strong' or tag == 'b':
            self.result.append('**')
        elif tag == 'em' or tag == 'i':
            self.result.append('*')
        elif tag == 'a':
            if hasattr(self, '_pending_href') and self._pending_href:
                self.result.append(f']({self._pending_href})')
                self._pending_href = None
        elif tag in ('ul', 'ol'):
            self.list_type = None
            self.result.append('\n')
        elif tag == 'li':
            self.result.append('\n')
        elif tag == 'blockquote':
            self.in_blockquote = False
            self.result.append('\n')
        elif tag == 'code':
            self.result.append('`')
        elif tag == 'pre':
            self.result.append('\n```\n')

        self.current_tag = None

    def handle_data(self, data):
        if self.skip_content:
            return

        text = data.strip()
        if not text:
            return

        # Skip TODO cleanup notes
        if text.startswith('<TODO:') or text.startswith('TODO:'):
            return

        if self.in_blockquote:
            text = text.replace('\n', '\n> ')

        self.result.append(text)

    def get_markdown(self):
        md = ''.join(self.result)
        # Clean up excessive newlines
        md = re.sub(r'\n{3,}', '\n\n', md)
        # Clean up spaces
        md = re.sub(r' +', ' ', md)
        return md.strip()


def html_to_markdown(html_content: str) -> str:
    """Convert HTML to Markdown."""
    # Unescape HTML entities
    html_content = unescape(html_content)

    parser = HTMLToMarkdown()
    try:
        parser.feed(html_content)
        return parser.get_markdown()
    except Exception as e:
        print(f"  Warning: HTML parsing error: {e}")
        # Fallback: strip tags crudely
        text = re.sub(r'<[^>]+>', '', html_content)
        return text.strip()


def slug_to_title(slug: str) -> str:
    """Convert kebab-case slug to Title Case."""
    # Handle special cases
    slug = slug.replace('-', ' ')
    slug = slug.replace('_', ' ')

    # Title case, but preserve some words
    words = slug.split()
    result = []
    for word in words:
        # Common lowercase words (unless first)
        if word.lower() in ('a', 'an', 'the', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for', 'of', 'vs', 'is') and result:
            result.append(word.lower())
        # Acronyms
        elif word.upper() in ('AI', 'AGI', 'UAP', 'GPT', 'LLM', 'API', 'CEO', 'DNA'):
            result.append(word.upper())
        else:
            result.append(word.capitalize())

    return ' '.join(result)


def count_words(text: str) -> int:
    """Count words in text."""
    # Remove markdown syntax
    text = re.sub(r'[#*`\[\]()>-]', ' ', text)
    words = text.split()
    return len(words)


def migrate_documents():
    """Migrate all documents."""
    print("Migrating Sonder Uncertainly documents...")
    print(f"Source: {SOURCE_DIR}")
    print(f"Target: {TARGET_DIR}")

    # Create target directories
    ARTICLES_DIR.mkdir(parents=True, exist_ok=True)

    # Get all HTML files
    html_files = sorted(SOURCE_DIR.glob("*.html"))
    print(f"Found {len(html_files)} HTML files")

    documents = []

    for i, html_file in enumerate(html_files, 1):
        filename = html_file.name

        # Parse filename: {substack_id}.{slug}.html
        match = re.match(r'^(\d+)\.(.+)\.html$', filename)
        if not match:
            print(f"  Skipping (bad format): {filename}")
            continue

        substack_id = match.group(1)
        slug = match.group(2)

        # Read HTML content
        with open(html_file, 'r', encoding='utf-8') as f:
            html_content = f.read()

        # Convert to Markdown
        markdown = html_to_markdown(html_content)

        # Generate title from slug
        title = slug_to_title(slug)

        # Count words
        word_count = count_words(markdown)

        # Skip very short articles (likely just images or errors)
        if word_count < 50:
            print(f"  Skipping (too short: {word_count} words): {filename}")
            continue

        # Create output filename
        output_filename = f"{slug}.md"
        output_path = ARTICLES_DIR / output_filename

        # Write Markdown file
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(markdown)

        # Add to index
        documents.append({
            "filename": output_filename,
            "title": title,
            "category": "articles",
            "tags": ["sonder-uncertainly", "philosophy"],
            "author_agent_slug": "uncertain-eric",
            "word_count": word_count,
            "rag_enabled": True,
            "featured": False,
            "metadata": {
                "substack_id": substack_id,
                "source": "substack-export"
            }
        })

        if i % 50 == 0:
            print(f"  Processed {i}/{len(html_files)} files...")

    # Create index.json
    index = {
        "default_category": "articles",
        "default_rag_enabled": True,
        "collection_name": "sonder-uncertainly",
        "collection_description": "Articles from Sonder Uncertainly - exploring collapse, cognition, and becoming",
        "documents": documents
    }

    index_path = TARGET_DIR / "index.json"
    with open(index_path, 'w', encoding='utf-8') as f:
        json.dump(index, f, indent=2)

    print(f"\nMigration complete!")
    print(f"  Converted: {len(documents)} articles")
    print(f"  Index: {index_path}")
    print(f"  Articles: {ARTICLES_DIR}")


if __name__ == "__main__":
    migrate_documents()
