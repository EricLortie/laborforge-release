"""
Unit tests for the Communication MCP Server.

Tests the 9 communication tools including:
- Server initialization and tool registration
- Email sending (send_email, send_notification)
- Bulk notifications (send_bulk_notifications)
- SMS messaging (send_sms)
- Phone calls (make_phone_call)
- Admin notifications (notify_ecosystem_admin)
- Template listing (list_notification_templates)
- Provider stats (get_email_provider_stats)
- Health check

Following MCP 2025-11-25 specification for annotations and titles.
"""

import pytest
from unittest.mock import Mock, patch, AsyncMock, MagicMock
from datetime import datetime, timezone
from typing import Dict, Any


class TestCommunicationServerImport:
    """Test that the server can be imported and instantiated."""

    def test_import_server(self):
        """Server module should be importable."""
        from modules.mcp_servers.communication.server import CommunicationServer
        assert CommunicationServer is not None

    def test_instantiate_server(self):
        """Server should instantiate without errors."""
        from modules.mcp_servers.communication.server import CommunicationServer
        server = CommunicationServer()
        assert server is not None
        assert server.SERVER_NAME == "communication-mcp-server"
        assert server.SERVER_VERSION == "1.0.0"

    def test_server_description(self):
        """Server should have a description."""
        from modules.mcp_servers.communication.server import CommunicationServer
        server = CommunicationServer()
        assert server.SERVER_DESCRIPTION is not None
        assert "communication" in server.SERVER_DESCRIPTION.lower() or "email" in server.SERVER_DESCRIPTION.lower()


class TestToolRegistration:
    """Test that all 9 tools are properly registered."""

    @pytest.fixture
    def server(self):
        """Create a CommunicationServer instance."""
        from modules.mcp_servers.communication.server import CommunicationServer
        return CommunicationServer()

    def test_tools_discovered(self, server):
        """Server should discover all tools on initialization."""
        # 9 tools + health_check = 10 total
        assert len(server._tool_definitions) >= 9
        # health_check is always present
        assert "health_check" in server._tool_definitions

    def test_send_email_registered(self, server):
        """send_email tool should be registered."""
        assert "send_email" in server._tool_definitions

    def test_send_notification_registered(self, server):
        """send_notification tool should be registered."""
        assert "send_notification" in server._tool_definitions

    def test_send_sms_registered(self, server):
        """send_sms tool should be registered."""
        assert "send_sms" in server._tool_definitions

    def test_make_phone_call_registered(self, server):
        """make_phone_call tool should be registered."""
        assert "make_phone_call" in server._tool_definitions

    def test_send_bulk_notifications_registered(self, server):
        """send_bulk_notifications tool should be registered."""
        assert "send_bulk_notifications" in server._tool_definitions

    def test_notify_ecosystem_admin_registered(self, server):
        """notify_ecosystem_admin tool should be registered."""
        assert "notify_ecosystem_admin" in server._tool_definitions

    def test_list_notification_templates_registered(self, server):
        """list_notification_templates tool should be registered."""
        assert "list_notification_templates" in server._tool_definitions

    def test_get_email_provider_stats_registered(self, server):
        """get_email_provider_stats tool should be registered."""
        assert "get_email_provider_stats" in server._tool_definitions

    def test_tool_definitions_have_descriptions(self, server):
        """All tools should have descriptions."""
        for name, tool_def in server._tool_definitions.items():
            assert tool_def.description, f"Tool {name} missing description"


class TestMCPSpecCompliance:
    """Test MCP 2025-11-25 specification compliance."""

    @pytest.fixture
    def server(self):
        """Create a CommunicationServer instance."""
        from modules.mcp_servers.communication.server import CommunicationServer
        return CommunicationServer()

    def test_tool_definitions_format(self, server):
        """Tool definitions should be in MCP format."""
        definitions = server.get_tool_definitions()
        assert isinstance(definitions, list)
        assert len(definitions) > 0

        for tool in definitions:
            assert "name" in tool
            assert "description" in tool
            assert "inputSchema" in tool

    def test_input_schemas_valid(self, server):
        """Input schemas should be valid JSON Schema."""
        for name, tool_def in server._tool_definitions.items():
            if tool_def.input_schema:
                assert isinstance(tool_def.input_schema, dict)
                assert tool_def.input_schema.get("type") == "object"

    def test_tools_have_titles(self, server):
        """Tools should have human-readable titles (MCP 2025-11-25)."""
        tools_with_titles = [
            "send_email",
            "send_notification",
            "send_sms",
            "make_phone_call",
            "send_bulk_notifications",
            "notify_ecosystem_admin",
            "list_notification_templates",
            "get_email_provider_stats",
        ]
        for tool_name in tools_with_titles:
            tool_def = server._tool_definitions.get(tool_name)
            if tool_def:
                assert tool_def.title is not None, f"Tool {tool_name} missing title"

    def test_tools_have_annotations(self, server):
        """Communication tools should have annotation hints."""
        # Email tools should have estimated duration
        tool_def = server._tool_definitions.get("send_notification")
        if tool_def and tool_def.annotations:
            assert tool_def.annotations.estimatedDuration is not None

        # Read-only tools should be marked
        stats_tool = server._tool_definitions.get("get_email_provider_stats")
        if stats_tool and stats_tool.annotations:
            assert stats_tool.annotations.readOnly is True

        templates_tool = server._tool_definitions.get("list_notification_templates")
        if templates_tool and templates_tool.annotations:
            assert templates_tool.annotations.readOnly is True


class TestHealthCheck:
    """Test the health_check tool."""

    @pytest.fixture
    def server(self):
        """Create a CommunicationServer instance."""
        from modules.mcp_servers.communication.server import CommunicationServer
        return CommunicationServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.execute = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_health_check_returns_healthy(self, server, mock_db):
        """health_check should return healthy status."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server.call_tool("health_check")

            assert result["status"] == "healthy"
            assert result["service"] == "communication-mcp-server"
            assert "version" in result
            assert "timestamp" in result
            assert "tools_count" in result

    @pytest.mark.asyncio
    async def test_health_check_handles_db_error(self, server):
        """health_check should return unhealthy on database error."""
        mock_db = Mock()
        mock_db.execute.side_effect = Exception("Database connection failed")
        mock_db.close = Mock()

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._health_check()

            assert result["status"] == "unhealthy"
            assert "error" in result


class TestSendNotificationTool:
    """Test the send_notification tool."""

    @pytest.fixture
    def server(self):
        """Create a CommunicationServer instance."""
        from modules.mcp_servers.communication.server import CommunicationServer
        return CommunicationServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_send_notification_requires_to_email(self, server, mock_db):
        """send_notification should require to_email parameter."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._send_notification(
                to_email="",
                subject="Test",
                message="Test message",
                ecosystem_id=1
            )
            assert result["status"] == "error"
            assert "to_email is required" in result["error"]

    @pytest.mark.asyncio
    async def test_send_notification_requires_subject(self, server, mock_db):
        """send_notification should require subject parameter."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._send_notification(
                to_email="test@example.com",
                subject="",
                message="Test message",
                ecosystem_id=1
            )
            assert result["status"] == "error"
            assert "subject is required" in result["error"]

    @pytest.mark.asyncio
    async def test_send_notification_requires_message(self, server, mock_db):
        """send_notification should require message parameter."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._send_notification(
                to_email="test@example.com",
                subject="Test",
                message="",
                ecosystem_id=1
            )
            assert result["status"] == "error"
            assert "message is required" in result["error"]

    @pytest.mark.asyncio
    async def test_send_notification_requires_ecosystem_id(self, server, mock_db):
        """send_notification should require ecosystem_id parameter."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._send_notification(
                to_email="test@example.com",
                subject="Test",
                message="Test message",
                ecosystem_id=None
            )
            assert result["status"] == "error"
            assert "ecosystem_id is required" in result["error"]

    @pytest.mark.asyncio
    async def test_send_notification_success(self, server, mock_db):
        """send_notification should send email successfully."""
        mock_result = Mock()
        mock_result.message_id = "msg-12345"

        mock_email_service = Mock()
        mock_email_service.send_email = AsyncMock(return_value=mock_result)

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.EmailService', return_value=mock_email_service):
                result = await server._send_notification(
                    to_email="test@example.com",
                    subject="Test Subject",
                    message="Test message body",
                    ecosystem_id=1
                )

                assert result["status"] == "success"
                assert result["message_id"] == "msg-12345"
                assert result["to"] == "test@example.com"
                assert result["subject"] == "Test Subject"
                assert "sent_at" in result

    @pytest.mark.asyncio
    async def test_send_notification_with_html_content(self, server, mock_db):
        """send_notification should support HTML content."""
        mock_result = Mock()
        mock_result.message_id = "msg-12345"

        mock_email_service = Mock()
        mock_email_service.send_email = AsyncMock(return_value=mock_result)

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.EmailService', return_value=mock_email_service):
                result = await server._send_notification(
                    to_email="test@example.com",
                    subject="Test Subject",
                    message="Plain text",
                    html_content="<h1>HTML Content</h1>",
                    ecosystem_id=1
                )

                assert result["status"] == "success"
                mock_email_service.send_email.assert_called_once()
                call_kwargs = mock_email_service.send_email.call_args[1]
                assert call_kwargs["body_html"] == "<h1>HTML Content</h1>"

    @pytest.mark.asyncio
    async def test_send_notification_provider_not_configured(self, server, mock_db):
        """send_notification should handle unconfigured provider."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.EmailService') as mock_service:
                mock_service.side_effect = ValueError("No email provider configured")

                result = await server._send_notification(
                    to_email="test@example.com",
                    subject="Test",
                    message="Test message",
                    ecosystem_id=1
                )

                assert result["status"] == "error"
                assert "hint" in result

    @pytest.mark.asyncio
    async def test_send_notification_handles_exception(self, server, mock_db):
        """send_notification should handle exceptions gracefully."""
        mock_email_service = Mock()
        mock_email_service.send_email = AsyncMock(side_effect=Exception("SMTP connection failed"))

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.EmailService', return_value=mock_email_service):
                result = await server._send_notification(
                    to_email="test@example.com",
                    subject="Test",
                    message="Test message",
                    ecosystem_id=1
                )

                assert result["status"] == "error"
                assert "SMTP connection failed" in result["error"]


class TestSendEmailTool:
    """Test the send_email tool (alias for send_notification)."""

    @pytest.fixture
    def server(self):
        """Create a CommunicationServer instance."""
        from modules.mcp_servers.communication.server import CommunicationServer
        return CommunicationServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_send_email_calls_send_notification(self, server, mock_db):
        """send_email should delegate to send_notification."""
        mock_result = Mock()
        mock_result.message_id = "msg-12345"

        mock_email_service = Mock()
        mock_email_service.send_email = AsyncMock(return_value=mock_result)

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.EmailService', return_value=mock_email_service):
                result = await server._send_email(
                    to_email="test@example.com",
                    subject="Test Subject",
                    message="Test message",
                    ecosystem_id=1
                )

                assert result["status"] == "success"
                assert result["message_id"] == "msg-12345"


class TestSendBulkNotificationsTool:
    """Test the send_bulk_notifications tool."""

    @pytest.fixture
    def server(self):
        """Create a CommunicationServer instance."""
        from modules.mcp_servers.communication.server import CommunicationServer
        return CommunicationServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_send_bulk_requires_to_emails(self, server, mock_db):
        """send_bulk_notifications should require to_emails list."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._send_bulk_notifications(
                to_emails=[],
                subject="Test",
                message="Test message",
                ecosystem_id=1
            )
            assert result["status"] == "error"
            assert "to_emails list is required" in result["error"]

    @pytest.mark.asyncio
    async def test_send_bulk_requires_subject(self, server, mock_db):
        """send_bulk_notifications should require subject parameter."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._send_bulk_notifications(
                to_emails=["test@example.com"],
                subject="",
                message="Test message",
                ecosystem_id=1
            )
            assert result["status"] == "error"
            assert "subject is required" in result["error"]

    @pytest.mark.asyncio
    async def test_send_bulk_requires_message(self, server, mock_db):
        """send_bulk_notifications should require message parameter."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._send_bulk_notifications(
                to_emails=["test@example.com"],
                subject="Test",
                message="",
                ecosystem_id=1
            )
            assert result["status"] == "error"
            assert "message is required" in result["error"]

    @pytest.mark.asyncio
    async def test_send_bulk_requires_ecosystem_id(self, server, mock_db):
        """send_bulk_notifications should require ecosystem_id parameter."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._send_bulk_notifications(
                to_emails=["test@example.com"],
                subject="Test",
                message="Test message",
                ecosystem_id=None
            )
            assert result["status"] == "error"
            assert "ecosystem_id is required" in result["error"]

    @pytest.mark.asyncio
    async def test_send_bulk_all_success(self, server, mock_db):
        """send_bulk_notifications should report success when all emails sent."""
        mock_result = Mock()
        mock_result.message_id = "msg-12345"

        mock_email_service = Mock()
        mock_email_service.send_email = AsyncMock(return_value=mock_result)

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.EmailService', return_value=mock_email_service):
                result = await server._send_bulk_notifications(
                    to_emails=["a@example.com", "b@example.com", "c@example.com"],
                    subject="Test Subject",
                    message="Test message",
                    ecosystem_id=1
                )

                assert result["status"] == "success"
                assert result["total"] == 3
                assert result["success_count"] == 3
                assert result["fail_count"] == 0
                assert len(result["results"]) == 3

    @pytest.mark.asyncio
    async def test_send_bulk_partial_failure(self, server, mock_db):
        """send_bulk_notifications should report partial when some fail."""
        mock_result = Mock()
        mock_result.message_id = "msg-12345"

        mock_email_service = Mock()
        # First call succeeds, second fails, third succeeds
        mock_email_service.send_email = AsyncMock(
            side_effect=[
                mock_result,
                Exception("Invalid email"),
                mock_result,
            ]
        )

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.EmailService', return_value=mock_email_service):
                result = await server._send_bulk_notifications(
                    to_emails=["a@example.com", "invalid@", "c@example.com"],
                    subject="Test Subject",
                    message="Test message",
                    ecosystem_id=1
                )

                assert result["status"] == "partial"
                assert result["total"] == 3
                assert result["success_count"] == 2
                assert result["fail_count"] == 1

    @pytest.mark.asyncio
    async def test_send_bulk_handles_provider_error(self, server, mock_db):
        """send_bulk_notifications should handle provider configuration error."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.EmailService') as mock_service:
                mock_service.side_effect = ValueError("No email provider configured")

                result = await server._send_bulk_notifications(
                    to_emails=["test@example.com"],
                    subject="Test",
                    message="Test message",
                    ecosystem_id=1
                )

                assert result["status"] == "error"
                assert "hint" in result


class TestSendSmsTool:
    """Test the send_sms tool."""

    @pytest.fixture
    def server(self):
        """Create a CommunicationServer instance."""
        from modules.mcp_servers.communication.server import CommunicationServer
        return CommunicationServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_send_sms_requires_to_number(self, server, mock_db):
        """send_sms should require to_number parameter."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._send_sms(
                to_number="",
                message="Test message",
                ecosystem_id=1
            )
            assert result["status"] == "error"
            assert "to_number is required" in result["error"]

    @pytest.mark.asyncio
    async def test_send_sms_requires_message(self, server, mock_db):
        """send_sms should require message parameter."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._send_sms(
                to_number="+15551234567",
                message="",
                ecosystem_id=1
            )
            assert result["status"] == "error"
            assert "message is required" in result["error"]

    @pytest.mark.asyncio
    async def test_send_sms_requires_ecosystem_id(self, server, mock_db):
        """send_sms should require ecosystem_id parameter."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._send_sms(
                to_number="+15551234567",
                message="Test message",
                ecosystem_id=None
            )
            assert result["status"] == "error"
            assert "ecosystem_id is required" in result["error"]

    @pytest.mark.asyncio
    async def test_send_sms_requires_from_number(self, server, mock_db):
        """send_sms should require from_number when not configured."""
        mock_provider = Mock()
        mock_provider_cfg = Mock()
        mock_provider_cfg.provider_config = {}  # No default_from_number

        mock_phone_service = Mock()
        mock_phone_service.get_provider_instance = AsyncMock(
            return_value=(mock_provider, mock_provider_cfg)
        )

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.PhoneProviderService', return_value=mock_phone_service):
                result = await server._send_sms(
                    to_number="+15551234567",
                    message="Test message",
                    ecosystem_id=1
                )

                assert result["status"] == "error"
                assert "from_number is required" in result["error"]
                assert "hint" in result

    @pytest.mark.asyncio
    async def test_send_sms_success(self, server, mock_db):
        """send_sms should send SMS successfully."""
        mock_sms_result = Mock()
        mock_sms_result.success = True
        mock_sms_result.provider_id = "sms-12345"

        mock_provider = Mock()
        mock_provider.send_sms = AsyncMock(return_value=mock_sms_result)

        mock_provider_cfg = Mock()
        mock_provider_cfg.provider_config = {"default_from_number": "+15550001111"}

        mock_phone_service = Mock()
        mock_phone_service.get_provider_instance = AsyncMock(
            return_value=(mock_provider, mock_provider_cfg)
        )

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.PhoneProviderService', return_value=mock_phone_service):
                with patch('modules.mcp_servers.communication.server.OutboundSmsRequest'):
                    result = await server._send_sms(
                        to_number="+15551234567",
                        message="Test message",
                        ecosystem_id=1
                    )

                    assert result["status"] == "success"
                    assert result["message_id"] == "sms-12345"
                    assert result["to_number"] == "+15551234567"
                    assert "sent_at" in result

    @pytest.mark.asyncio
    async def test_send_sms_with_explicit_from_number(self, server, mock_db):
        """send_sms should use provided from_number."""
        mock_sms_result = Mock()
        mock_sms_result.success = True
        mock_sms_result.provider_id = "sms-12345"

        mock_provider = Mock()
        mock_provider.send_sms = AsyncMock(return_value=mock_sms_result)

        mock_provider_cfg = Mock()
        mock_provider_cfg.provider_config = {}

        mock_phone_service = Mock()
        mock_phone_service.get_provider_instance = AsyncMock(
            return_value=(mock_provider, mock_provider_cfg)
        )

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.PhoneProviderService', return_value=mock_phone_service):
                with patch('modules.mcp_servers.communication.server.OutboundSmsRequest'):
                    result = await server._send_sms(
                        to_number="+15551234567",
                        message="Test message",
                        from_number="+15559998888",
                        ecosystem_id=1
                    )

                    assert result["status"] == "success"
                    assert result["from_number"] == "+15559998888"

    @pytest.mark.asyncio
    async def test_send_sms_failure(self, server, mock_db):
        """send_sms should handle SMS send failure."""
        mock_sms_result = Mock()
        mock_sms_result.success = False
        mock_sms_result.error_message = "Invalid phone number"

        mock_provider = Mock()
        mock_provider.send_sms = AsyncMock(return_value=mock_sms_result)

        mock_provider_cfg = Mock()
        mock_provider_cfg.provider_config = {"default_from_number": "+15550001111"}

        mock_phone_service = Mock()
        mock_phone_service.get_provider_instance = AsyncMock(
            return_value=(mock_provider, mock_provider_cfg)
        )

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.PhoneProviderService', return_value=mock_phone_service):
                with patch('modules.mcp_servers.communication.server.OutboundSmsRequest'):
                    result = await server._send_sms(
                        to_number="+15551234567",
                        message="Test message",
                        ecosystem_id=1
                    )

                    assert result["status"] == "error"
                    assert "Invalid phone number" in result["error"]

    @pytest.mark.asyncio
    async def test_send_sms_provider_not_configured(self, server, mock_db):
        """send_sms should handle unconfigured provider."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.PhoneProviderService') as mock_service:
                mock_instance = Mock()
                mock_instance.get_provider_instance = AsyncMock(
                    side_effect=ValueError("No phone provider configured")
                )
                mock_service.return_value = mock_instance

                result = await server._send_sms(
                    to_number="+15551234567",
                    message="Test message",
                    ecosystem_id=1
                )

                assert result["status"] == "error"
                assert "hint" in result


class TestMakePhoneCallTool:
    """Test the make_phone_call tool."""

    @pytest.fixture
    def server(self):
        """Create a CommunicationServer instance."""
        from modules.mcp_servers.communication.server import CommunicationServer
        return CommunicationServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_make_phone_call_requires_to_number(self, server, mock_db):
        """make_phone_call should require to_number parameter."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._make_phone_call(
                to_number="",
                ecosystem_id=1
            )
            assert result["status"] == "error"
            assert "to_number is required" in result["error"]

    @pytest.mark.asyncio
    async def test_make_phone_call_requires_ecosystem_id(self, server, mock_db):
        """make_phone_call should require ecosystem_id parameter."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._make_phone_call(
                to_number="+15551234567",
                ecosystem_id=None
            )
            assert result["status"] == "error"
            assert "ecosystem_id is required" in result["error"]

    @pytest.mark.asyncio
    async def test_make_phone_call_requires_from_number(self, server, mock_db):
        """make_phone_call should require from_number when not configured."""
        mock_provider = Mock()
        mock_provider_cfg = Mock()
        mock_provider_cfg.provider_config = {}  # No default_from_number

        mock_phone_service = Mock()
        mock_phone_service.get_provider_instance = AsyncMock(
            return_value=(mock_provider, mock_provider_cfg)
        )

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.PhoneProviderService', return_value=mock_phone_service):
                result = await server._make_phone_call(
                    to_number="+15551234567",
                    ecosystem_id=1
                )

                assert result["status"] == "error"
                assert "from_number is required" in result["error"]

    @pytest.mark.asyncio
    async def test_make_phone_call_requires_webhook_url(self, server, mock_db):
        """make_phone_call should require webhook_base_url."""
        mock_provider = Mock()
        mock_provider_cfg = Mock()
        mock_provider_cfg.provider_config = {
            "default_from_number": "+15550001111"
            # No webhook_base_url
        }

        mock_phone_service = Mock()
        mock_phone_service.get_provider_instance = AsyncMock(
            return_value=(mock_provider, mock_provider_cfg)
        )

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.PhoneProviderService', return_value=mock_phone_service):
                result = await server._make_phone_call(
                    to_number="+15551234567",
                    ecosystem_id=1
                )

                assert result["status"] == "error"
                assert "webhook_base_url is required" in result["error"]

    @pytest.mark.asyncio
    async def test_make_phone_call_success(self, server, mock_db):
        """make_phone_call should initiate call successfully."""
        mock_call_result = Mock()
        mock_call_result.success = True
        mock_call_result.provider_id = "call-12345"

        mock_provider = Mock()
        mock_provider.start_outbound_call = AsyncMock(return_value=mock_call_result)

        mock_provider_cfg = Mock()
        mock_provider_cfg.provider_config = {
            "default_from_number": "+15550001111",
            "webhook_base_url": "https://api.example.com"
        }

        mock_phone_service = Mock()
        mock_phone_service.get_provider_instance = AsyncMock(
            return_value=(mock_provider, mock_provider_cfg)
        )

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.PhoneProviderService', return_value=mock_phone_service):
                with patch('modules.mcp_servers.communication.server.OutboundCallRequest'):
                    result = await server._make_phone_call(
                        to_number="+15551234567",
                        ecosystem_id=1
                    )

                    assert result["status"] == "success"
                    assert result["call_id"] == "call-12345"
                    assert result["to_number"] == "+15551234567"
                    assert "initiated_at" in result

    @pytest.mark.asyncio
    async def test_make_phone_call_with_explicit_params(self, server, mock_db):
        """make_phone_call should use provided from_number and webhook_url."""
        mock_call_result = Mock()
        mock_call_result.success = True
        mock_call_result.provider_id = "call-12345"

        mock_provider = Mock()
        mock_provider.start_outbound_call = AsyncMock(return_value=mock_call_result)

        mock_provider_cfg = Mock()
        mock_provider_cfg.provider_config = {}

        mock_phone_service = Mock()
        mock_phone_service.get_provider_instance = AsyncMock(
            return_value=(mock_provider, mock_provider_cfg)
        )

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.PhoneProviderService', return_value=mock_phone_service):
                with patch('modules.mcp_servers.communication.server.OutboundCallRequest'):
                    result = await server._make_phone_call(
                        to_number="+15551234567",
                        from_number="+15559998888",
                        webhook_base_url="https://custom.webhook.com",
                        ecosystem_id=1
                    )

                    assert result["status"] == "success"
                    assert result["from_number"] == "+15559998888"

    @pytest.mark.asyncio
    async def test_make_phone_call_failure(self, server, mock_db):
        """make_phone_call should handle call initiation failure."""
        mock_call_result = Mock()
        mock_call_result.success = False
        mock_call_result.error_message = "Call rejected"

        mock_provider = Mock()
        mock_provider.start_outbound_call = AsyncMock(return_value=mock_call_result)

        mock_provider_cfg = Mock()
        mock_provider_cfg.provider_config = {
            "default_from_number": "+15550001111",
            "webhook_base_url": "https://api.example.com"
        }

        mock_phone_service = Mock()
        mock_phone_service.get_provider_instance = AsyncMock(
            return_value=(mock_provider, mock_provider_cfg)
        )

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.PhoneProviderService', return_value=mock_phone_service):
                with patch('modules.mcp_servers.communication.server.OutboundCallRequest'):
                    result = await server._make_phone_call(
                        to_number="+15551234567",
                        ecosystem_id=1
                    )

                    assert result["status"] == "error"
                    assert "Call rejected" in result["error"]


class TestNotifyEcosystemAdminTool:
    """Test the notify_ecosystem_admin tool."""

    @pytest.fixture
    def server(self):
        """Create a CommunicationServer instance."""
        from modules.mcp_servers.communication.server import CommunicationServer
        return CommunicationServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_notify_admin_requires_subject(self, server, mock_db):
        """notify_ecosystem_admin should require subject parameter."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._notify_ecosystem_admin(
                subject="",
                message="Test message",
                ecosystem_id=1
            )
            assert result["status"] == "error"
            assert "subject is required" in result["error"]

    @pytest.mark.asyncio
    async def test_notify_admin_requires_message(self, server, mock_db):
        """notify_ecosystem_admin should require message parameter."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._notify_ecosystem_admin(
                subject="Test",
                message="",
                ecosystem_id=1
            )
            assert result["status"] == "error"
            assert "message is required" in result["error"]

    @pytest.mark.asyncio
    async def test_notify_admin_requires_ecosystem_id(self, server, mock_db):
        """notify_ecosystem_admin should require ecosystem_id parameter."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._notify_ecosystem_admin(
                subject="Test",
                message="Test message",
                ecosystem_id=None
            )
            assert result["status"] == "error"
            assert "ecosystem_id is required" in result["error"]

    @pytest.mark.asyncio
    async def test_notify_admin_ecosystem_not_found(self, server, mock_db):
        """notify_ecosystem_admin should handle missing ecosystem."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._notify_ecosystem_admin(
                subject="Test",
                message="Test message",
                ecosystem_id=999
            )

            assert result["status"] == "error"
            assert "not found" in result["error"]

    @pytest.mark.asyncio
    async def test_notify_admin_no_admin_users(self, server, mock_db):
        """notify_ecosystem_admin should handle no admin users."""
        mock_ecosystem = Mock()
        mock_ecosystem.id = 1
        mock_ecosystem.name = "Test Ecosystem"

        def query_side_effect(model):
            mock_q = Mock()
            mock_q.filter = Mock(return_value=mock_q)
            mock_q.first = Mock(return_value=mock_ecosystem)
            mock_q.all = Mock(return_value=[])  # No admin memberships
            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._notify_ecosystem_admin(
                subject="Test",
                message="Test message",
                ecosystem_id=1
            )

            assert result["status"] == "error"
            assert "No admin users found" in result["error"]

    @pytest.mark.asyncio
    async def test_notify_admin_success(self, server, mock_db):
        """notify_ecosystem_admin should send to all admins."""
        mock_ecosystem = Mock()
        mock_ecosystem.id = 1
        mock_ecosystem.name = "Test Ecosystem"

        mock_membership = Mock()
        mock_membership.user_id = 1
        mock_membership.role = "admin"

        mock_user = Mock()
        mock_user.id = 1
        mock_user.email = "admin@example.com"

        mock_email_result = Mock()
        mock_email_result.message_id = "msg-12345"

        mock_email_service = Mock()
        mock_email_service.send_email = AsyncMock(return_value=mock_email_result)

        def query_side_effect(model):
            model_name = getattr(model, '__name__', str(model))
            mock_q = Mock()
            mock_q.filter = Mock(return_value=mock_q)

            if model_name == "Ecosystem":
                mock_q.first = Mock(return_value=mock_ecosystem)
            elif model_name == "UserEcosystemMembership":
                mock_q.all = Mock(return_value=[mock_membership])
            elif model_name == "User":
                mock_q.all = Mock(return_value=[mock_user])
            else:
                mock_q.first = Mock(return_value=None)
                mock_q.all = Mock(return_value=[])

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.EmailService', return_value=mock_email_service):
                result = await server._notify_ecosystem_admin(
                    subject="Alert",
                    message="Something important happened",
                    ecosystem_id=1
                )

                assert result["status"] == "success"
                assert result["total_admins"] == 1
                assert result["success_count"] == 1
                assert result["fail_count"] == 0

    @pytest.mark.asyncio
    async def test_notify_admin_includes_agent_context(self, server, mock_db):
        """notify_ecosystem_admin should include agent info in message."""
        mock_ecosystem = Mock()
        mock_ecosystem.id = 1
        mock_ecosystem.name = "Test Ecosystem"

        mock_membership = Mock()
        mock_membership.user_id = 1
        mock_membership.role = "admin"

        mock_user = Mock()
        mock_user.id = 1
        mock_user.email = "admin@example.com"

        mock_agent = Mock()
        mock_agent.id = 5
        mock_agent.name = "Test Agent"

        mock_email_result = Mock()
        mock_email_result.message_id = "msg-12345"

        mock_email_service = Mock()
        mock_email_service.send_email = AsyncMock(return_value=mock_email_result)

        def query_side_effect(model):
            model_name = getattr(model, '__name__', str(model))
            mock_q = Mock()
            mock_q.filter = Mock(return_value=mock_q)

            if model_name == "Ecosystem":
                mock_q.first = Mock(return_value=mock_ecosystem)
            elif model_name == "UserEcosystemMembership":
                mock_q.all = Mock(return_value=[mock_membership])
            elif model_name == "User":
                mock_q.all = Mock(return_value=[mock_user])
            elif model_name == "Agent":
                mock_q.first = Mock(return_value=mock_agent)
            else:
                mock_q.first = Mock(return_value=None)
                mock_q.all = Mock(return_value=[])

            return mock_q

        mock_db.query.side_effect = query_side_effect

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.EmailService', return_value=mock_email_service):
                result = await server._notify_ecosystem_admin(
                    subject="Alert",
                    message="Something happened",
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "success"
                # Verify email was called with agent context in body
                call_kwargs = mock_email_service.send_email.call_args[1]
                assert "Test Agent" in call_kwargs["body"]


class TestListNotificationTemplates:
    """Test the list_notification_templates tool."""

    @pytest.fixture
    def server(self):
        """Create a CommunicationServer instance."""
        from modules.mcp_servers.communication.server import CommunicationServer
        return CommunicationServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_list_templates_empty(self, server, mock_db):
        """list_notification_templates should handle empty results."""
        mock_db.query.return_value.all.return_value = []

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._list_notification_templates()

            assert result["status"] == "success"
            assert result["count"] == 0
            assert result["templates"] == []

    @pytest.mark.asyncio
    async def test_list_templates_success(self, server, mock_db):
        """list_notification_templates should return templates."""
        mock_template = Mock()
        mock_template.type = "email"
        mock_template.name = "welcome"
        mock_template.description = "Welcome email template"
        mock_template.title_template = "Welcome to {{ecosystem_name}}"
        mock_template.message_template = "Hello {{user_name}}!"
        mock_template.email_subject_template = "Welcome!"
        mock_template.default_priority = "normal"

        mock_db.query.return_value.all.return_value = [mock_template]

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._list_notification_templates()

            assert result["status"] == "success"
            assert result["count"] == 1
            assert len(result["templates"]) == 1
            assert result["templates"][0]["type"] == "email"
            assert result["templates"][0]["name"] == "welcome"
            assert result["templates"][0]["has_email_template"] is True

    @pytest.mark.asyncio
    async def test_list_templates_truncates_long_messages(self, server, mock_db):
        """list_notification_templates should truncate long messages."""
        mock_template = Mock()
        mock_template.type = "email"
        mock_template.name = "long_template"
        mock_template.description = "Template with long message"
        mock_template.title_template = "Title"
        mock_template.message_template = "A" * 300  # Longer than 200 chars
        mock_template.email_subject_template = None
        mock_template.default_priority = "low"

        mock_db.query.return_value.all.return_value = [mock_template]

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._list_notification_templates()

            assert result["status"] == "success"
            assert len(result["templates"][0]["message_template"]) <= 203  # 200 + "..."

    @pytest.mark.asyncio
    async def test_list_templates_handles_exception(self, server, mock_db):
        """list_notification_templates should handle exceptions."""
        mock_db.query.side_effect = Exception("Database error")

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._list_notification_templates()

            assert result["status"] == "error"
            assert "error" in result


class TestGetEmailProviderStatsTool:
    """Test the get_email_provider_stats tool."""

    @pytest.fixture
    def server(self):
        """Create a CommunicationServer instance."""
        from modules.mcp_servers.communication.server import CommunicationServer
        return CommunicationServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_get_stats_requires_ecosystem_id(self, server, mock_db):
        """get_email_provider_stats should require ecosystem_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_email_provider_stats(ecosystem_id=None)

            assert result["status"] == "error"
            assert "ecosystem_id is required" in result["error"]

    @pytest.mark.asyncio
    async def test_get_stats_no_providers(self, server, mock_db):
        """get_email_provider_stats should handle no providers."""
        mock_db.query.return_value.filter.return_value.all.return_value = []

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_email_provider_stats(ecosystem_id=1)

            assert result["status"] == "success"
            assert result["providers"] == []
            assert "No email providers configured" in result["message"]

    @pytest.mark.asyncio
    async def test_get_stats_with_providers(self, server, mock_db):
        """get_email_provider_stats should return provider stats."""
        mock_provider = Mock()
        mock_provider.provider_name = "sendgrid"
        mock_provider.is_default = True
        mock_provider.daily_limit = 1000
        mock_provider.daily_sent_count = 250
        mock_provider.from_address = "noreply@example.com"
        mock_provider.from_name = "Example App"

        mock_db.query.return_value.filter.return_value.all.return_value = [mock_provider]

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_email_provider_stats(ecosystem_id=1)

            assert result["status"] == "success"
            assert result["count"] == 1
            assert len(result["providers"]) == 1

            stats = result["providers"][0]
            assert stats["provider_name"] == "sendgrid"
            assert stats["is_default"] is True
            assert stats["daily_limit"] == 1000
            assert stats["daily_sent_count"] == 250
            assert stats["remaining_today"] == 750

    @pytest.mark.asyncio
    async def test_get_stats_handles_null_counts(self, server, mock_db):
        """get_email_provider_stats should handle null sent counts."""
        mock_provider = Mock()
        mock_provider.provider_name = "ses"
        mock_provider.is_default = False
        mock_provider.daily_limit = None
        mock_provider.daily_sent_count = None
        mock_provider.from_address = "test@example.com"
        mock_provider.from_name = None

        mock_db.query.return_value.filter.return_value.all.return_value = [mock_provider]

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_email_provider_stats(ecosystem_id=1)

            assert result["status"] == "success"
            stats = result["providers"][0]
            assert stats["daily_sent_count"] == 0
            assert stats["remaining_today"] is None

    @pytest.mark.asyncio
    async def test_get_stats_handles_exception(self, server, mock_db):
        """get_email_provider_stats should handle exceptions."""
        mock_db.query.side_effect = Exception("Database error")

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_email_provider_stats(ecosystem_id=1)

            assert result["status"] == "error"
            assert "error" in result


class TestCallToolDispatcher:
    """Test the call_tool dispatcher."""

    @pytest.fixture
    def server(self):
        """Create a CommunicationServer instance."""
        from modules.mcp_servers.communication.server import CommunicationServer
        return CommunicationServer()

    @pytest.mark.asyncio
    async def test_call_tool_unknown_tool(self, server):
        """call_tool should return error for unknown tool."""
        result = await server.call_tool("unknown_tool_xyz")

        assert result["status"] == "error"
        assert "Unknown tool" in result["error"]
        assert "available_tools" in result

    @pytest.mark.asyncio
    async def test_call_tool_health_check(self, server):
        """call_tool should dispatch health_check correctly."""
        mock_db = Mock()
        mock_db.execute = Mock()
        mock_db.close = Mock()

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server.call_tool("health_check")

            assert result["status"] == "healthy"
            assert result["service"] == "communication-mcp-server"

    @pytest.mark.asyncio
    async def test_call_tool_with_context(self, server):
        """call_tool should pass context to tool handler."""
        from modules.mcp_servers._framework.models import MCPContext

        mock_db = Mock()
        mock_db.close = Mock()

        ctx = MCPContext(
            ecosystem_id=1,
            agent_id=5,
            user_id=10,
            conversation_id="conv-123"
        )

        with patch.object(server, '_get_db_session', return_value=mock_db):
            # Test with validation tool - send_notification will fail validation
            result = await server.call_tool(
                "send_notification",
                ctx=ctx,
                to_email="",  # Missing required param
                subject="Test",
                message="Test"
            )

            # Should still get validation error from our tool
            assert result["status"] == "error"


class TestErrorHandling:
    """Test error handling across all tools."""

    @pytest.fixture
    def server(self):
        """Create a CommunicationServer instance."""
        from modules.mcp_servers.communication.server import CommunicationServer
        return CommunicationServer()

    @pytest.mark.asyncio
    async def test_send_notification_db_error(self, server):
        """send_notification should handle database errors."""
        with patch.object(server, '_get_db_session') as mock_get_db:
            mock_get_db.side_effect = Exception("Database connection failed")

            result = await server._send_notification(
                to_email="test@example.com",
                subject="Test",
                message="Test message",
                ecosystem_id=1
            )

            assert result["status"] == "error"
            assert "error" in result

    @pytest.mark.asyncio
    async def test_send_sms_db_error(self, server):
        """send_sms should handle database errors."""
        with patch.object(server, '_get_db_session') as mock_get_db:
            mock_get_db.side_effect = Exception("Database connection failed")

            result = await server._send_sms(
                to_number="+15551234567",
                message="Test message",
                ecosystem_id=1
            )

            assert result["status"] == "error"
            assert "error" in result

    @pytest.mark.asyncio
    async def test_make_phone_call_db_error(self, server):
        """make_phone_call should handle database errors."""
        with patch.object(server, '_get_db_session') as mock_get_db:
            mock_get_db.side_effect = Exception("Database connection failed")

            result = await server._make_phone_call(
                to_number="+15551234567",
                ecosystem_id=1
            )

            assert result["status"] == "error"
            assert "error" in result

    @pytest.mark.asyncio
    async def test_get_email_provider_stats_db_error(self, server):
        """get_email_provider_stats should handle database errors."""
        with patch.object(server, '_get_db_session') as mock_get_db:
            mock_get_db.side_effect = Exception("Database connection failed")

            result = await server._get_email_provider_stats(ecosystem_id=1)

            assert result["status"] == "error"
            assert "error" in result

    @pytest.mark.asyncio
    async def test_list_templates_db_error(self, server):
        """list_notification_templates should handle database errors."""
        with patch.object(server, '_get_db_session') as mock_get_db:
            mock_get_db.side_effect = Exception("Database connection failed")

            result = await server._list_notification_templates()

            assert result["status"] == "error"
            assert "error" in result


class TestDbSessionManagement:
    """Test that database sessions are properly closed."""

    @pytest.fixture
    def server(self):
        """Create a CommunicationServer instance."""
        from modules.mcp_servers.communication.server import CommunicationServer
        return CommunicationServer()

    @pytest.mark.asyncio
    async def test_send_notification_closes_db(self, server):
        """send_notification should close db session on success."""
        mock_db = Mock()
        mock_db.close = Mock()

        mock_result = Mock()
        mock_result.message_id = "msg-123"

        mock_email_service = Mock()
        mock_email_service.send_email = AsyncMock(return_value=mock_result)

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.EmailService', return_value=mock_email_service):
                await server._send_notification(
                    to_email="test@example.com",
                    subject="Test",
                    message="Test",
                    ecosystem_id=1
                )

        mock_db.close.assert_called_once()

    @pytest.mark.asyncio
    async def test_send_notification_closes_db_on_error(self, server):
        """send_notification should close db session on error."""
        mock_db = Mock()
        mock_db.close = Mock()

        mock_email_service = Mock()
        mock_email_service.send_email = AsyncMock(side_effect=Exception("SMTP error"))

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.mcp_servers.communication.server.EmailService', return_value=mock_email_service):
                await server._send_notification(
                    to_email="test@example.com",
                    subject="Test",
                    message="Test",
                    ecosystem_id=1
                )

        mock_db.close.assert_called_once()

    @pytest.mark.asyncio
    async def test_get_email_provider_stats_closes_db(self, server):
        """get_email_provider_stats should close db session."""
        mock_db = Mock()
        mock_db.query.return_value.filter.return_value.all.return_value = []
        mock_db.close = Mock()

        with patch.object(server, '_get_db_session', return_value=mock_db):
            await server._get_email_provider_stats(ecosystem_id=1)

        mock_db.close.assert_called_once()

    @pytest.mark.asyncio
    async def test_health_check_closes_db(self, server):
        """health_check should close db session."""
        mock_db = Mock()
        mock_db.execute = Mock()
        mock_db.close = Mock()

        with patch.object(server, '_get_db_session', return_value=mock_db):
            await server._health_check()

        mock_db.close.assert_called_once()
