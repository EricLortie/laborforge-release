"""
Analytics Module for Conversation Analysis and Meta-Agent Work

This module provides comprehensive analytics capabilities for conversations,
including sentiment analysis, topic extraction, complexity scoring, and
preparation for meta-agent analysis.
"""

import re
import json
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta, timezone
from collections import Counter
import statistics

from modules.database import SessionLocal
from modules.models import Conversation, Message, ConversationAnalytics, ProviderModel
from modules.log_handlers_utils import get_logger

logger = get_logger("analytics")

class ConversationAnalyzer:
    """Analyzes conversations for insights and meta-agent preparation."""
    
    def __init__(self):
        self.session = SessionLocal()
    
    def analyze_conversation(self, conversation_id: int, user_id: str = None, ecosystem_id: int = None) -> Dict:
        """Perform comprehensive analysis of a conversation."""
        try:
            conversation = self.session.query(Conversation).filter(
                Conversation.id == conversation_id
            ).first()
            
            if not conversation:
                raise ValueError(f"Conversation {conversation_id} not found")
            # Extract ecosystem_id from conversation if not provided
            if ecosystem_id is None and hasattr(conversation, "ecosystem_id"):
                ecosystem_id = conversation.ecosystem_id
            
            messages = self.session.query(Message).filter(
                Message.conversation_id == conversation_id
            ).order_by(Message.created_at).all()
            
            if not messages:
                logger.warning(f"No messages found in conversation", user_id=user_id, ecosystem_id=ecosystem_id)
                return {"error": "No messages found in conversation"}
            
            # Basic metrics
            basic_metrics = self._calculate_basic_metrics(messages)
            
            # Content analysis
            content_analysis = self._analyze_content(messages)
            
            # Engagement analysis
            engagement_metrics = self._analyze_engagement(messages)
            
            # Topic analysis
            topic_analysis = self._extract_topics(messages)
            
            # Sentiment analysis
            sentiment_analysis = self._analyze_sentiment(messages)
            
            # Complexity analysis
            complexity_analysis = self._analyze_complexity(messages)
            
            # Meta-analysis insights
            insights = self._generate_insights(
                basic_metrics, content_analysis, engagement_metrics, 
                topic_analysis, sentiment_analysis, complexity_analysis
            )
            
            # Update analytics record
            self._update_analytics_record(
                conversation_id, basic_metrics, content_analysis, 
                engagement_metrics, topic_analysis, sentiment_analysis, 
                complexity_analysis, insights
            )
            logger.info(f"Analyzed conversation {conversation_id}", user_id=user_id, ecosystem_id=ecosystem_id)
            return {
                "conversation_id": conversation_id,
                "basic_metrics": basic_metrics,
                "content_analysis": content_analysis,
                "engagement_metrics": engagement_metrics,
                "topic_analysis": topic_analysis,
                "sentiment_analysis": sentiment_analysis,
                "complexity_analysis": complexity_analysis,
                "insights": insights,
                "analyzed_at": datetime.now(timezone.utc).isoformat()
            }
            
        except Exception as e:
            logger.error(f"Error analyzing conversation {conversation_id}: {str(e)}", user_id=user_id, ecosystem_id=ecosystem_id)
            raise
        finally:
            self.session.close()
    
    def _calculate_basic_metrics(self, messages: List[Message]) -> Dict:
        """Calculate basic conversation metrics."""
        user_messages = [m for m in messages if m.sender == "user"]
        agent_messages = [m for m in messages if m.sender == "agent"]
        
        total_tokens = sum(m.tokens_used or 0 for m in messages)
        known_cost_usd = self._calculate_known_cost_usd(messages)
        
        response_times = [m.response_time_ms for m in agent_messages if m.response_time_ms]
        avg_response_time = statistics.mean(response_times) if response_times else None
        
        return {
            "total_messages": len(messages),
            "user_messages": len(user_messages),
            "agent_messages": len(agent_messages),
            "total_tokens": total_tokens,
            "known_cost_usd": known_cost_usd,
            "avg_response_time_ms": avg_response_time,
            "conversation_duration_minutes": self._calculate_duration(messages),
            "avg_message_length": self._calculate_avg_message_length(messages)
        }
    
    def _analyze_content(self, messages: List[Message]) -> Dict:
        """Analyze content characteristics."""
        all_text = " ".join([m.content for m in messages])
        
        # Word count analysis
        words = re.findall(r'\b\w+\b', all_text.lower())
        unique_words = set(words)
        
        # Character analysis
        total_chars = len(all_text)
        total_words = len(words)
        
        return {
            "total_words": total_words,
            "unique_words": len(unique_words),
            "total_characters": total_chars,
            "avg_words_per_message": total_words / len(messages) if messages else 0,
            "vocabulary_diversity": len(unique_words) / total_words if total_words > 0 else 0,
            "avg_word_length": sum(len(word) for word in words) / total_words if total_words > 0 else 0
        }
    
    def _analyze_engagement(self, messages: List[Message]) -> Dict:
        """Analyze user engagement patterns."""
        user_messages = [m for m in messages if m.sender == "user"]
        agent_messages = [m for m in messages if m.sender == "agent"]
        
        if not user_messages or not agent_messages:
            return {"engagement_score": 0, "interaction_pattern": "none"}
        
        # Calculate engagement score based on message frequency and length
        user_avg_length = statistics.mean([len(m.content) for m in user_messages])
        agent_avg_length = statistics.mean([len(m.content) for m in agent_messages])
        
        # Engagement score (0-1): higher for balanced, longer conversations
        engagement_score = min(1.0, (user_avg_length + agent_avg_length) / 1000)
        
        # Interaction pattern analysis
        pattern = self._analyze_interaction_pattern(messages)
        
        return {
            "engagement_score": engagement_score,
            "interaction_pattern": pattern,
            "user_avg_message_length": user_avg_length,
            "agent_avg_message_length": agent_avg_length,
            "message_ratio": len(user_messages) / len(agent_messages) if agent_messages else 0
        }
    
    def _extract_topics(self, messages: List[Message]) -> Dict:
        """Extract main topics from conversation."""
        all_text = " ".join([m.content for m in messages])
        
        # Simple keyword extraction (in production, use NLP libraries)
        words = re.findall(r'\b\w+\b', all_text.lower())
        
        # Remove common stop words
        stop_words = {
            'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for',
            'of', 'with', 'by', 'is', 'are', 'was', 'were', 'be', 'been', 'being',
            'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would', 'could',
            'should', 'may', 'might', 'can', 'this', 'that', 'these', 'those',
            'i', 'you', 'he', 'she', 'it', 'we', 'they', 'me', 'him', 'her',
            'us', 'them', 'my', 'your', 'his', 'her', 'its', 'our', 'their'
        }
        
        # Filter out stop words and short words
        keywords = [word for word in words if word not in stop_words and len(word) > 3]
        
        # Count frequency
        word_freq = Counter(keywords)
        top_keywords = word_freq.most_common(10)
        
        return {
            "top_keywords": [word for word, count in top_keywords],
            "keyword_frequencies": dict(top_keywords),
            "total_unique_keywords": len(word_freq)
        }
    
    def _analyze_sentiment(self, messages: List[Message]) -> Dict:
        """Analyze sentiment of conversation."""
        # Simple sentiment analysis based on keywords
        positive_words = {
            'good', 'great', 'excellent', 'amazing', 'wonderful', 'fantastic',
            'love', 'like', 'enjoy', 'happy', 'pleased', 'satisfied', 'helpful',
            'useful', 'effective', 'successful', 'positive', 'beneficial'
        }
        
        negative_words = {
            'bad', 'terrible', 'awful', 'horrible', 'disappointing', 'frustrated',
            'angry', 'upset', 'sad', 'unhappy', 'dissatisfied', 'useless',
            'ineffective', 'failed', 'negative', 'problem', 'issue', 'error'
        }
        
        all_text = " ".join([m.content for m in messages]).lower()
        words = set(re.findall(r'\b\w+\b', all_text))
        
        positive_count = len(words.intersection(positive_words))
        negative_count = len(words.intersection(negative_words))
        
        total_sentiment_words = positive_count + negative_count
        
        if total_sentiment_words == 0:
            sentiment_score = 0.5  # Neutral
        else:
            sentiment_score = positive_count / total_sentiment_words
        
        return {
            "sentiment_score": sentiment_score,
            "positive_words_count": positive_count,
            "negative_words_count": negative_count,
            "sentiment_label": self._get_sentiment_label(sentiment_score)
        }
    
    def _analyze_complexity(self, messages: List[Message]) -> Dict:
        """Analyze complexity of conversation."""
        all_text = " ".join([m.content for m in messages])
        
        # Calculate various complexity metrics
        sentences = re.split(r'[.!?]+', all_text)
        sentences = [s.strip() for s in sentences if s.strip()]
        
        words = re.findall(r'\b\w+\b', all_text)
        
        if not sentences or not words:
            return {"complexity_score": 0, "avg_sentence_length": 0}
        
        avg_sentence_length = len(words) / len(sentences)
        
        # Complexity score based on sentence length and vocabulary diversity
        unique_words = set(words)
        vocabulary_diversity = len(unique_words) / len(words) if words else 0
        
        complexity_score = min(1.0, (avg_sentence_length * 0.1 + vocabulary_diversity * 0.9))
        
        return {
            "complexity_score": complexity_score,
            "avg_sentence_length": avg_sentence_length,
            "vocabulary_diversity": vocabulary_diversity,
            "total_sentences": len(sentences),
            "complexity_level": self._get_complexity_level(complexity_score)
        }
    
    def _generate_insights(self, basic_metrics: Dict, content_analysis: Dict,
                          engagement_metrics: Dict, topic_analysis: Dict,
                          sentiment_analysis: Dict, complexity_analysis: Dict) -> Dict:
        """Generate insights for meta-agent analysis."""
        insights = []
        action_items = []

        # Engagement insights (with defensive checks for missing keys)
        if engagement_metrics.get("engagement_score", 0) < 0.3:
            insights.append("Low engagement detected - consider more interactive responses")
            action_items.append("Review agent response patterns for engagement improvement")

        if engagement_metrics.get("message_ratio", 0) > 2:
            insights.append("User is sending many short messages - may indicate confusion")
            action_items.append("Consider providing more comprehensive responses")
        
        # Sentiment insights
        if sentiment_analysis.get("sentiment_score", 0.5) < 0.3:
            insights.append("Negative sentiment detected - user may be frustrated")
            action_items.append("Review conversation for potential issues")

        # Complexity insights
        if complexity_analysis.get("complexity_score", 0) > 0.8:
            insights.append("High complexity conversation - may need simplification")
            action_items.append("Consider breaking down complex topics")

        # Topic insights
        if len(topic_analysis.get("top_keywords", [])) > 5:
            insights.append("Conversation covers multiple topics - good breadth")
            action_items.append("Consider topic clustering for better organization")

        # Performance insights
        avg_response = basic_metrics.get("avg_response_time_ms")
        if avg_response and avg_response > 5000:
            insights.append("Slow response times detected")
            action_items.append("Optimize agent response generation")
        
        return {
            "insights": insights,
            "action_items": action_items,
            "summary": self._generate_summary(basic_metrics, topic_analysis),
            "recommendations": self._generate_recommendations(engagement_metrics, sentiment_analysis)
        }
    
    def _update_analytics_record(self, conversation_id: int, basic_metrics: Dict,
                                content_analysis: Dict, engagement_metrics: Dict,
                                topic_analysis: Dict, sentiment_analysis: Dict,
                                complexity_analysis: Dict, insights: Dict):
        """Update the analytics record in the database."""
        analytics = self.session.query(ConversationAnalytics).filter(
            ConversationAnalytics.conversation_id == conversation_id
        ).first()
        
        if not analytics:
            analytics = ConversationAnalytics(conversation_id=conversation_id)
            self.session.add(analytics)
        
        # Update fields
        analytics.user_message_count = basic_metrics["user_messages"]
        analytics.agent_message_count = basic_metrics["agent_messages"]
        analytics.avg_response_time = basic_metrics["avg_response_time_ms"]
        analytics.total_tokens = basic_metrics["total_tokens"]
        analytics.total_cost = basic_metrics.get("known_cost_usd", 0.0)
        analytics.sentiment_score = sentiment_analysis["sentiment_score"]
        analytics.topic_keywords = topic_analysis["top_keywords"]
        analytics.complexity_score = complexity_analysis["complexity_score"]
        analytics.summary = insights["summary"]
        analytics.key_insights = insights["insights"]
        analytics.action_items = insights["action_items"]
        analytics.updated_at = datetime.now(timezone.utc)
        
        self.session.commit()
    
    def _calculate_duration(self, messages: List[Message]) -> float:
        """Calculate conversation duration in minutes."""
        if len(messages) < 2:
            return 0
        
        start_time = messages[0].created_at
        end_time = messages[-1].created_at
        duration = end_time - start_time
        return duration.total_seconds() / 60
    
    def _calculate_avg_message_length(self, messages: List[Message]) -> float:
        """Calculate average message length in characters."""
        if not messages:
            return 0
        total_length = sum(len(m.content) for m in messages)
        return total_length / len(messages)
    
    def _analyze_interaction_pattern(self, messages: List[Message]) -> str:
        """Analyze the pattern of user-agent interactions."""
        if len(messages) < 2:
            return "single_message"
        
        # Check for alternating pattern
        alternating = True
        for i in range(1, len(messages)):
            if messages[i].sender == messages[i-1].sender:
                alternating = False
                break
        
        if alternating:
            return "alternating"
        
        # Check for user dominance
        user_messages = [m for m in messages if m.sender == "user"]
        if len(user_messages) > len(messages) * 0.7:
            return "user_dominant"
        
        # Check for agent dominance
        agent_messages = [m for m in messages if m.sender == "agent"]
        if len(agent_messages) > len(messages) * 0.7:
            return "agent_dominant"
        
        return "mixed"
    
    def _calculate_known_cost_usd(self, messages: List[Message]) -> float:
        """
        Compute known USD cost for messages in this conversation using ProviderModel pricing.

        Unknown pricing is intentionally excluded (contributes 0.0 here).
        """
        try:
            # Build pricing map for (provider, model) pairs present in messages.
            pairs = {(m.provider_used, m.model_used) for m in messages if m.provider_used and m.model_used}
            if not pairs:
                return 0.0

            providers = sorted({p for p, _ in pairs if p})
            catalog = (
                self.session.query(ProviderModel)
                .filter(ProviderModel.provider.in_(providers), ProviderModel.is_available == True)  # noqa: E712
                .all()
            )
            pricing: Dict[Tuple[str, str], Tuple[Optional[float], Optional[float]]] = {}
            for pm in catalog:
                pricing[(pm.provider, pm.model_name)] = (
                    float(pm.input_price_per_1m_tokens) if pm.input_price_per_1m_tokens is not None else None,
                    float(pm.output_price_per_1m_tokens) if pm.output_price_per_1m_tokens is not None else None,
                )

            total = 0.0
            for m in messages:
                if not m.tokens_used or m.tokens_used <= 0:
                    continue
                if not m.provider_used or not m.model_used:
                    continue
                pr = pricing.get((m.provider_used, m.model_used))
                if not pr or pr[0] is None or pr[1] is None:
                    continue
                input_tokens = int(m.input_tokens if m.input_tokens is not None else int((m.tokens_used or 0) * 0.7))
                output_tokens = int(m.output_tokens if m.output_tokens is not None else int((m.tokens_used or 0) * 0.3))
                total += (input_tokens / 1_000_000.0) * pr[0] + (output_tokens / 1_000_000.0) * pr[1]

            return float(total)
        except Exception as e:
            logger.warning(f"Known-cost calculation failed: {e}")
            return 0.0
    
    def _get_sentiment_label(self, score: float) -> str:
        """Convert sentiment score to label."""
        if score >= 0.7:
            return "positive"
        elif score >= 0.4:
            return "neutral"
        else:
            return "negative"
    
    def _get_complexity_level(self, score: float) -> str:
        """Convert complexity score to level."""
        if score >= 0.8:
            return "high"
        elif score >= 0.5:
            return "medium"
        else:
            return "low"
    
    def _generate_summary(self, basic_metrics: Dict, topic_analysis: Dict) -> str:
        """Generate a summary of the conversation."""
        duration = basic_metrics["conversation_duration_minutes"]
        messages = basic_metrics["total_messages"]
        topics = topic_analysis["top_keywords"][:3]
        
        summary = f"Conversation with {messages} messages over {duration:.1f} minutes"
        if topics:
            summary += f", covering topics: {', '.join(topics)}"
        
        return summary
    
    def _generate_recommendations(self, engagement_metrics: Dict, sentiment_analysis: Dict) -> List[str]:
        """Generate recommendations based on analysis."""
        recommendations = []
        
        if engagement_metrics.get("engagement_score", 0.5) < 0.5:
            recommendations.append("Consider more interactive and engaging responses")

        if sentiment_analysis.get("sentiment_score", 0.5) < 0.4:
            recommendations.append("Focus on positive and helpful responses")

        avg_time = engagement_metrics.get("avg_response_time_ms")
        if avg_time and avg_time > 3000:
            recommendations.append("Optimize response generation for faster replies")

        return recommendations

# Global analyzer instance
conversation_analyzer = ConversationAnalyzer() 