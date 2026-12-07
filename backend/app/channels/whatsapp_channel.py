"""WhatsApp channel — disabled until Meta credentials exist."""

from typing import Optional

from app.channels.channel_provider import ChannelProvider, SendResult


class WhatsAppChannel(ChannelProvider):
	"""WhatsApp channel — disabled until Meta credentials exist."""

	def __init__(self, whatsapp_config: Optional[dict] = None):
		self.config = whatsapp_config or {}
		self.access_token = self.config.get("access_token")
		self.phone_number_id = self.config.get("phone_number_id")

	async def send(
		self,
		to_address: str,
		subject: str,
		body: str,
		from_address: str,
		from_name: str,
		reply_to: Optional[str] = None,
		**kwargs
	) -> SendResult:
		"""WhatsApp send is disabled until credentials exist."""
		if not self.is_configured():
			return SendResult(
				success=False,
				error="whatsapp_not_configured",
				provider="whatsapp"
			)
		raise NotImplementedError("WhatsApp outreach not yet implemented")

	def is_configured(self) -> bool:
		"""Check if Meta WhatsApp Business credentials are present."""
		return bool(self.access_token and self.phone_number_id)

	def fail_closed_msg(self) -> str:
		return "WhatsApp is not configured. Contact support to enable it."
