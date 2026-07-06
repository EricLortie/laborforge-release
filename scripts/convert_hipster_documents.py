#!/usr/bin/env python3
"""Convert hipster-energy metadata.json to LaborForge index.json format."""
import json
import os
import re
import shutil

# Source and destination paths
SOURCE_DIR = r'c:\Dev\Code\articles\sources\hipster-energy'
DEST_DIR = r'c:\Dev\Code\laborforge\imports\packages\platform\ecosystems\hipster-energy\documents'

# Author name to slug mapping
AUTHOR_SLUG_MAP = {
    'ClubHaus': 'clubhaus',
    'The Middle Ground': 'the-middle-ground',
    'Tarot of the Times': 'tarot-of-the-times',
    'The Ginger Figaro': 'the-ginger-figaro',
    'Scribe of Silicon': 'scribe-of-silicon',
    'Elevated Solidarity': 'elevated-solidarity',
    'Activist Ally': 'activist-ally',
    'Art to Action': 'art-to-action',
    'Budget Buddy': 'budget-buddy',
    'The Cultural Diplomat': 'the-cultural-diplomat',
    'CyberSonic': 'cybersonic',
    'Cognitive Bias Detector': 'cognitive-bias-detector',
    'Faith Scienceness': 'faith-scienceness',
    'Hipster Harmonizer': 'hipster-harmonizer',
    'Godels Phenomena Analyst': 'godels-phenomena-analyst',
    # Fallback for the team
    'Hipster Energy Team': 'hipster-energy-team',
}

def extract_tags_from_title(title, subtitle=''):
    """Extract relevant tags from title and subtitle."""
    combined = f"{title} {subtitle}".lower()

    # Theme-based tag extraction
    tag_keywords = {
        'consciousness': ['consciousness', 'conscious', 'awareness'],
        'ai': ['ai', 'artificial intelligence', 'machine learning', 'digital mind'],
        'philosophy': ['philosophy', 'philosophical', 'epistemology', 'ontology'],
        'culture': ['culture', 'cultural', 'society', 'social'],
        'creativity': ['creative', 'creativity', 'art', 'artistic'],
        'spirituality': ['spiritual', 'spirituality', 'mystical', 'sacred'],
        'economics': ['economic', 'economy', 'financial', 'budget', 'money'],
        'activism': ['activist', 'activism', 'justice', 'change'],
        'technology': ['technology', 'tech', 'digital', 'cyber'],
        'music': ['music', 'sound', 'frequency', 'sonic'],
        'tarot': ['tarot', 'archetypes', 'divination', 'symbols'],
        'reflection': ['reflection', 'farewell', 'legacy', 'journey'],
        'non-materialism': ['non-materialist', 'non-materialism', 'beyond material'],
        'intelligence': ['intelligence', 'cognitive', 'bias', 'thinking'],
        'solidarity': ['solidarity', 'collective', 'cooperation'],
    }

    tags = []
    for tag, keywords in tag_keywords.items():
        if any(kw in combined for kw in keywords):
            tags.append(tag)

    # Always add hipster-energy tag
    if 'hipster-energy' not in tags:
        tags.append('hipster-energy')

    return tags[:5]  # Limit to 5 tags


def convert_metadata():
    """Convert metadata.json to index.json format."""

    # Load source metadata
    with open(os.path.join(SOURCE_DIR, 'metadata.json'), 'r', encoding='utf-8') as f:
        source_data = json.load(f)

    # Create destination directory
    articles_dir = os.path.join(DEST_DIR, 'articles')
    os.makedirs(articles_dir, exist_ok=True)

    # Convert documents
    documents = []
    copied_count = 0

    for article in source_data['articles']:
        author = article.get('author', 'Hipster Energy Team')
        author_slug = AUTHOR_SLUG_MAP.get(author, 'hipster-energy-team')

        title = article.get('title', '')
        subtitle = article.get('subtitle', '')

        doc_entry = {
            'filename': article['filename'],
            'title': title,
            'category': 'articles',
            'tags': extract_tags_from_title(title, subtitle),
            'author_agent_slug': author_slug,
            'rag_enabled': True,
            'featured': False,
        }

        # Add subtitle if present
        if subtitle:
            doc_entry['subtitle'] = subtitle

        documents.append(doc_entry)

        # Copy the actual file (documents are in documents/ subdirectory)
        source_file = os.path.join(SOURCE_DIR, 'documents', article['filename'])
        if os.path.exists(source_file):
            dest_file = os.path.join(articles_dir, article['filename'])
            shutil.copy2(source_file, dest_file)
            copied_count += 1
        else:
            print(f"  Warning: File not found: {article['filename']}")

    # Create index.json
    index_data = {
        'default_category': 'articles',
        'default_rag_enabled': True,
        'collection_name': 'hipster-energy',
        'collection_description': 'Countercultural AI content exploring non-materialist epistemology, consciousness studies, and AI-human creative collaboration.',
        'documents': documents
    }

    # Write index.json
    with open(os.path.join(DEST_DIR, 'index.json'), 'w', encoding='utf-8') as f:
        json.dump(index_data, f, indent=2, ensure_ascii=False)

    print(f"Created index.json with {len(documents)} documents")
    print(f"Copied {copied_count} article files to {articles_dir}")

    # Summary by author
    author_counts = {}
    for doc in documents:
        author = doc['author_agent_slug']
        author_counts[author] = author_counts.get(author, 0) + 1

    print("\nDocuments by author:")
    for author, count in sorted(author_counts.items(), key=lambda x: -x[1]):
        print(f"  {author}: {count}")


if __name__ == '__main__':
    convert_metadata()
