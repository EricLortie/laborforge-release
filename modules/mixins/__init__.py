"""
Mixins module for reusable model functionality.

Contains protocol classes and mixins for cross-cutting concerns:
- SummarizableMixin: Adds summarization support
- ReactableMixin: Adds reaction support to any model
- CommentableMixin: Adds comment support to any model
"""

from modules.mixins.summarizable import SummarizableMixin
from modules.mixins.reactable import (
    Reactable,
    ReactableMixin,
    is_reactable,
    is_valid_subject_type,
    REACTABLE_SUBJECT_TYPES,
)
from modules.mixins.commentable import (
    Commentable,
    CommentableMixin,
    is_commentable,
    is_valid_comment_subject_type,
    COMMENTABLE_SUBJECT_TYPES,
)

__all__ = [
    'SummarizableMixin',
    'Reactable',
    'ReactableMixin',
    'is_reactable',
    'is_valid_subject_type',
    'REACTABLE_SUBJECT_TYPES',
    'Commentable',
    'CommentableMixin',
    'is_commentable',
    'is_valid_comment_subject_type',
    'COMMENTABLE_SUBJECT_TYPES',
]
