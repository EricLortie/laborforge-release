"""
Email Provider Factory with graceful dependency handling

This factory registers email providers conditionally based on available dependencies.
Core providers (SMTP) are always available, while third-party providers are registered
only when their required packages are installed.
"""

import logging
from typing import Dict, Type, Optional
from modules.email_providers.base import BaseEmailProvider

logger = logging.getLogger(__name__)


class EmailProviderFactory:
    """Factory for creating email provider instances with optional dependency support."""
    
    _providers: Dict[str, Type[BaseEmailProvider]] = {}
    _available_providers: Dict[str, bool] = {}
    
    @classmethod
    def register_provider(cls, name: str, provider_class: Type[BaseEmailProvider]) -> None:
        """Register an email provider class."""
        cls._providers[name] = provider_class
        cls._available_providers[name] = True
        logger.info(f"Registered email provider: {name}")
    
    @classmethod
    def register_optional_provider(cls, name: str, provider_class: Type[BaseEmailProvider], 
                                  required_packages: list = None) -> None:
        """Register an email provider with optional dependency checking."""
        try:
            # Test if the provider can be instantiated
            if required_packages:
                for package in required_packages:
                    __import__(package)
            
            cls._providers[name] = provider_class
            cls._available_providers[name] = True
            logger.info(f"Registered email provider: {name}")
            
        except ImportError as e:
            cls._available_providers[name] = False
            logger.info(f"Email provider '{name}' not available (missing dependencies): {e}")
        except Exception as e:
            cls._available_providers[name] = False
            logger.warning(f"Failed to register email provider '{name}': {e}")
    
    @classmethod
    def get_provider(cls, name: str, config: dict) -> Optional[BaseEmailProvider]:
        """Get an email provider instance."""
        if name not in cls._providers:
            raise ValueError(f"Email provider '{name}' not registered")
        
        if not cls._available_providers.get(name, False):
            raise ValueError(f"Email provider '{name}' is not available (missing dependencies)")
        
        provider_class = cls._providers[name]
        provider_instance = provider_class()

        # IMPORTANT:
        # Do NOT schedule configure() in the background. It races with send_email() and can leave
        # providers in a partially initialized state (e.g., SMTP "please run connect() first").
        # Instead, call sites must await provider.ensure_configured().
        provider_instance.config = config or {}
        
        return provider_instance
    
    @classmethod
    def get_available_providers(cls) -> list:
        """Get list of available (dependency-satisfied) providers."""
        return [name for name, available in cls._available_providers.items() if available]
    
    @classmethod
    def get_all_providers(cls) -> list:
        """Get list of all registered providers (available and unavailable)."""
        return list(cls._providers.keys())
    
    @classmethod
    def is_provider_available(cls, name: str) -> bool:
        """Check if a specific provider is available."""
        return cls._available_providers.get(name, False)


# Register core providers (always available)
try:
    from modules.email_providers.smtp import SMTPEmailProvider
    EmailProviderFactory.register_provider("smtp", SMTPEmailProvider)
    logger.info("Registered SMTP email provider")
except ImportError as e:
    logger.warning(f"Could not register SMTP email provider: {e}")

try:
    from modules.email_providers.google_mail import GoogleMailEmailProvider
    EmailProviderFactory.register_provider("google_mail", GoogleMailEmailProvider)
    logger.info("Registered Google Mail provider")
except Exception as e:
    logger.info(f"Google Mail provider not available: {e}")

try:
    from modules.email_providers.microsoft_mail import MicrosoftMailEmailProvider
    EmailProviderFactory.register_provider("microsoft_mail", MicrosoftMailEmailProvider)
    logger.info("Registered Microsoft Mail provider")
except Exception as e:
    logger.info(f"Microsoft Mail provider not available: {e}")

# Register optional third-party providers with dependency checking
try:
    from modules.email_providers.sendgrid import SendGridEmailProvider
    EmailProviderFactory.register_optional_provider("sendgrid", SendGridEmailProvider, ["sendgrid"])
    logger.info("SendGrid provider registered (send + receive)")
except Exception as e:
    logger.info(f"SendGrid provider not available: {e}")

try:
    from modules.email_providers.mailgun import MailgunEmailProvider
    EmailProviderFactory.register_optional_provider("mailgun", MailgunEmailProvider, ["requests"])
    logger.info("Mailgun provider registered (send + receive)")
except Exception as e:
    logger.info(f"Mailgun provider not available: {e}")

try:
    from modules.email_providers.postmark import PostmarkEmailProvider
    EmailProviderFactory.register_optional_provider("postmark", PostmarkEmailProvider, ["requests"])
    logger.info("Postmark provider registered (send + receive)")
except Exception as e:
    logger.info(f"Postmark provider not available: {e}")

# AWS SES: not implemented yet. There is no modules/email_providers/aws_ses.py,
# so the old registration here only ever logged a misleading "not available" on
# every boot without offering the provider. Removed for an honest provider list.
# To add SES later: implement AWSSESEmailProvider(BaseEmailProvider) (boto3
# ses.send_email + verify) and re-register it here as an optional provider.

