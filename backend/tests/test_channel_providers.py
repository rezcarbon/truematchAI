"""Tests for channel providers (email, WhatsApp) and registry."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.channels import SendResult, get_channel
from app.channels.channel_provider import ChannelProvider
from app.channels.email_channel import EmailChannel
from app.channels.whatsapp_channel import WhatsAppChannel
from app.core.email_service import EmailServiceError


class TestEmailChannel:
	"""Tests for EmailChannel implementation."""

	async def test_email_send_success(self):
		"""Email channel successfully sends via EmailService."""
		mock_service = AsyncMock()
		mock_service.provider = "sendgrid"
		mock_service.send_raw_email = AsyncMock(return_value="msg-123")

		channel = EmailChannel(mock_service)
		result = await channel.send(
			to_address="recipient@example.com",
			subject="Test Subject",
			body="<p>Test body</p>",
			from_address="sender@example.com",
			from_name="Sender",
			reply_to="reply@example.com"
		)

		assert result.success is True
		assert result.message_id == "msg-123"
		assert result.provider == "email"
		assert result.error is None

		# Verify EmailService was called with correct arguments
		mock_service.send_raw_email.assert_called_once_with(
			to_address="recipient@example.com",
			subject="Test Subject",
			html_body="<p>Test body</p>",
			from_address="sender@example.com",
			from_name="Sender",
			reply_to="reply@example.com"
		)

	async def test_email_send_failure_from_service(self):
		"""Email channel handles EmailService errors gracefully."""
		mock_service = AsyncMock()
		mock_service.provider = "sendgrid"
		mock_service.send_raw_email = AsyncMock(
			side_effect=EmailServiceError("SendGrid API error")
		)

		channel = EmailChannel(mock_service)
		result = await channel.send(
			to_address="recipient@example.com",
			subject="Test",
			body="<p>Test</p>",
			from_address="sender@example.com",
			from_name="Sender"
		)

		assert result.success is False
		assert "SendGrid API error" in result.error
		assert result.provider == "email"
		assert result.message_id is None

	async def test_email_not_configured(self):
		"""Email channel returns failure when not configured."""
		mock_service = MagicMock()
		mock_service.provider = "unknown"  # Invalid provider

		channel = EmailChannel(mock_service)
		result = await channel.send(
			to_address="recipient@example.com",
			subject="Test",
			body="<p>Test</p>",
			from_address="sender@example.com",
			from_name="Sender"
		)

		assert result.success is False
		assert "is not configured" in result.error
		assert result.provider == "email"
		# Should NOT have called EmailService
		mock_service.send_raw_email.assert_not_called()

	def test_email_is_configured_valid_providers(self):
		"""Email channel is_configured returns True for valid providers."""
		for provider in ("sendgrid", "ses", "smtp"):
			mock_service = MagicMock()
			mock_service.provider = provider

			channel = EmailChannel(mock_service)
			assert channel.is_configured() is True

	def test_email_is_configured_invalid_provider(self):
		"""Email channel is_configured returns False for invalid provider."""
		mock_service = MagicMock()
		mock_service.provider = "invalid_provider"

		channel = EmailChannel(mock_service)
		assert channel.is_configured() is False


class TestWhatsAppChannel:
	"""Tests for WhatsAppChannel implementation."""

	async def test_whatsapp_send_not_configured(self):
		"""WhatsApp channel returns configured=False failure when no credentials."""
		channel = WhatsAppChannel(whatsapp_config={})
		result = await channel.send(
			to_address="+1234567890",
			subject="",
			body="Hello",
			from_address="",
			from_name=""
		)

		assert result.success is False
		assert result.error == "whatsapp_not_configured"
		assert result.provider == "whatsapp"
		assert result.message_id is None

	async def test_whatsapp_send_with_credentials_would_raise(self):
		"""WhatsApp channel with credentials would raise NotImplementedError."""
		config = {
			"access_token": "test-token",
			"phone_number_id": "123456"
		}
		channel = WhatsAppChannel(whatsapp_config=config)

		# Verify is_configured returns True when credentials present
		assert channel.is_configured() is True

		# But send raises NotImplementedError (not yet implemented)
		with pytest.raises(NotImplementedError, match="WhatsApp outreach not yet implemented"):
			await channel.send(
				to_address="+1234567890",
				subject="",
				body="Hello",
				from_address="",
				from_name=""
			)

	def test_whatsapp_is_configured_no_credentials(self):
		"""WhatsApp channel is_configured returns False with no credentials."""
		channel = WhatsAppChannel(whatsapp_config={})
		assert channel.is_configured() is False

	def test_whatsapp_is_configured_missing_access_token(self):
		"""WhatsApp channel is_configured returns False if only phone_number_id present."""
		channel = WhatsAppChannel(whatsapp_config={"phone_number_id": "123456"})
		assert channel.is_configured() is False

	def test_whatsapp_is_configured_missing_phone_number_id(self):
		"""WhatsApp channel is_configured returns False if only access_token present."""
		channel = WhatsAppChannel(whatsapp_config={"access_token": "test-token"})
		assert channel.is_configured() is False

	def test_whatsapp_is_configured_with_both_credentials(self):
		"""WhatsApp channel is_configured returns True when both credentials present."""
		config = {
			"access_token": "test-token",
			"phone_number_id": "123456"
		}
		channel = WhatsAppChannel(whatsapp_config=config)
		assert channel.is_configured() is True

	def test_whatsapp_fail_closed_msg(self):
		"""WhatsApp channel fail_closed_msg provides helpful error."""
		channel = WhatsAppChannel(whatsapp_config={})
		msg = channel.fail_closed_msg()
		assert "not configured" in msg.lower()
		assert "support" in msg.lower()


class TestChannelRegistry:
	"""Tests for ChannelRegistry lookup and resolution."""

	def test_get_channel_email(self):
		"""Registry can retrieve email channel."""
		from app.channels import _registry

		channel = _registry.get("email")
		assert channel is not None
		assert isinstance(channel, EmailChannel)

	def test_get_channel_whatsapp(self):
		"""Registry can retrieve WhatsApp channel."""
		from app.channels import _registry

		channel = _registry.get("whatsapp")
		assert channel is not None
		assert isinstance(channel, WhatsAppChannel)

	def test_get_channel_case_insensitive(self):
		"""Registry lookup is case-insensitive."""
		from app.channels import _registry

		# Test various cases
		assert _registry.get("EMAIL") is not None
		assert _registry.get("Email") is not None
		assert _registry.get("email") is not None
		assert _registry.get("WHATSAPP") is not None
		assert _registry.get("WhatsApp") is not None

	def test_get_channel_unknown_name(self):
		"""Registry returns None for unknown channel name."""
		from app.channels import _registry

		channel = _registry.get("telegram")
		assert channel is None

	def test_get_channel_via_helper_function(self):
		"""get_channel() helper function works correctly."""
		# Should return email channel
		email = get_channel("email")
		assert email is not None
		assert isinstance(email, EmailChannel)

		# Should return WhatsApp channel
		whatsapp = get_channel("whatsapp")
		assert whatsapp is not None
		assert isinstance(whatsapp, WhatsAppChannel)

		# Should return None for unknown
		unknown = get_channel("unknown")
		assert unknown is None


class TestChannelProviderAbstract:
	"""Tests for ChannelProvider abstract base class."""

	def test_channel_provider_is_abstract(self):
		"""ChannelProvider cannot be instantiated directly."""
		with pytest.raises(TypeError):
			ChannelProvider()

	def test_send_result_dataclass(self):
		"""SendResult dataclass works correctly."""
		# Success case
		result = SendResult(success=True, message_id="msg-123", provider="email")
		assert result.success is True
		assert result.message_id == "msg-123"
		assert result.error is None
		assert result.provider == "email"

		# Failure case
		result = SendResult(
			success=False,
			error="Failed to send",
			provider="whatsapp"
		)
		assert result.success is False
		assert result.error == "Failed to send"
		assert result.message_id is None
		assert result.provider == "whatsapp"


class TestEmailChannelIntegration:
	"""Integration tests for EmailChannel with real EmailService config."""

	def test_email_channel_with_smtp_configured(self):
		"""EmailChannel recognizes SMTP as valid."""
		mock_service = MagicMock()
		mock_service.provider = "smtp"

		channel = EmailChannel(mock_service)
		assert channel.is_configured() is True

	def test_email_channel_with_ses_configured(self):
		"""EmailChannel recognizes SES as valid."""
		mock_service = MagicMock()
		mock_service.provider = "ses"

		channel = EmailChannel(mock_service)
		assert channel.is_configured() is True


class TestSendResultDataclass:
	"""Additional tests for SendResult structure."""

	def test_send_result_default_values(self):
		"""SendResult has sensible defaults."""
		result = SendResult(success=True)
		assert result.success is True
		assert result.message_id is None
		assert result.error is None
		assert result.provider == ""

	def test_send_result_with_all_fields(self):
		"""SendResult can be created with all fields."""
		result = SendResult(
			success=True,
			message_id="id123",
			error="Some error",
			provider="email"
		)
		assert result.success is True
		assert result.message_id == "id123"
		assert result.error == "Some error"
		assert result.provider == "email"
