"""Email channel using EmailService."""

from typing import Optional

from app.channels.channel_provider import ChannelProvider, SendResult
from app.core.email_service import EmailService, EmailServiceError


class EmailChannel(ChannelProvider):
	"""Email channel using EmailService."""

	def __init__(self, email_service: EmailService):
		self.email_service = email_service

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
		"""Send email via EmailService."""
		if not self.is_configured():
			return SendResult(
				success=False,
				error=self.fail_closed_msg(),
				provider="email"
			)

		try:
			message_id = await self.email_service.send_raw_email(
				to_address=to_address,
				subject=subject,
				html_body=body,
				from_address=from_address,
				from_name=from_name,
				reply_to=reply_to
			)
			return SendResult(
				success=True,
				message_id=message_id,
				provider="email"
			)
		except EmailServiceError as e:
			return SendResult(
				success=False,
				error=str(e),
				provider="email"
			)

	def is_configured(self) -> bool:
		"""Email is configured if EmailService provider is valid."""
		return self.email_service.provider in ("smtp", "sendgrid", "ses")
