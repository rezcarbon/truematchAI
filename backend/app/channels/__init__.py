"""Channel provider registry and utilities."""

from typing import Optional

from app.channels.channel_provider import ChannelProvider, SendResult
from app.channels.email_channel import EmailChannel
from app.channels.whatsapp_channel import WhatsAppChannel
from app.config import settings


class ChannelRegistry:
	"""Registry of available channels."""

	def __init__(self):
		self.channels: dict[str, ChannelProvider] = {}
		self._register_default_channels()

	def _register_default_channels(self):
		"""Register channels from config."""
		from app.core.email_service import EmailService

		email_service = EmailService(settings)
		self.channels["email"] = EmailChannel(email_service)
		self.channels["whatsapp"] = WhatsAppChannel(
			getattr(settings, "WHATSAPP_CONFIG", None) or {}
		)

	def get(self, channel_name: str) -> Optional[ChannelProvider]:
		"""Get channel by name."""
		return self.channels.get(channel_name.lower())

	def register(self, name: str, channel: ChannelProvider) -> None:
		"""Register a channel."""
		self.channels[name.lower()] = channel


_registry = ChannelRegistry()


def get_channel(name: str) -> Optional[ChannelProvider]:
	"""Get channel by name from the global registry.

	Args:
		name: Channel name (e.g., 'email', 'whatsapp')

	Returns:
		ChannelProvider instance or None if not found
	"""
	return _registry.get(name)


__all__ = ["ChannelProvider", "SendResult", "get_channel", "ChannelRegistry"]
