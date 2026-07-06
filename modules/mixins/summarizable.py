"""
Summarizable Mixin

Provides a generic interface for any model that can be summarized.
Models implementing this mixin just need to override to_summary_text()
to return a text blob that can be fed to the Summarizer agent.
"""

from typing import Optional


class SummarizableMixin:
    """
    Mixin that makes any model summarizable.
    
    Add this mixin to any SQLAlchemy model and implement to_summary_text()
    to enable generic summarization via the Summarizer agent.
    
    Example:
        class SocialPost(Base, SummarizableMixin):
            # ... columns ...
            
            def to_summary_text(self) -> str:
                return f'''
                Post Type: {self.post_type}
                Title: {self.title or 'Untitled'}
                Content: {self.content}
                '''
    """
    
    @classmethod
    def get_subject_type(cls) -> str:
        """
        Return the subject_type string for summaries.
        
        By default, derives from table name:
        - 'social_posts' -> 'social_post'
        - 'conversations' -> 'conversation'
        
        Override if you need a custom subject_type.
        """
        tablename = getattr(cls, '__tablename__', cls.__name__.lower())
        # Remove trailing 's' for plural table names
        if tablename.endswith('s') and not tablename.endswith('ss'):
            return tablename[:-1]
        return tablename
    
    def to_summary_text(self) -> str:
        """
        Serialize this model instance to a text blob for summarization.
        
        Override this method in your model to provide the content
        that should be analyzed by the Summarizer agent.
        
        Returns:
            str: A formatted text representation of the model's content.
            
        Raises:
            NotImplementedError: If not overridden by subclass.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} must implement to_summary_text() "
            "to be summarizable"
        )
    
    def get_summary_context(self) -> Optional[dict]:
        """
        Optional: Return additional context for summarization.
        
        This can include metadata like ecosystem_id, related entities,
        or hints for the summarizer.
        
        Returns:
            dict: Additional context, or None if no extra context needed.
        """
        # Try to get ecosystem_id if the model has it
        ecosystem_id = getattr(self, 'ecosystem_id', None)
        model_id = getattr(self, 'id', None)
        
        return {
            'ecosystem_id': ecosystem_id,
            'subject_id': model_id,
            'subject_type': self.get_subject_type(),
        }
