"""Abstract base for outreach channel providers."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional


@dataclass
class SendResult:
	"""Result of a send attempt."""
	success: bool
	message_id: Optional[str] = None
	error: Optional[str] = None
	provider: str = ""


class ChannelProvider(ABC):
	"""Abstract base for outreach channels."""

	@abstractmethod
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
		"""Send a message on this channel.

		Args:
			to_address: Recipient (email, phone, etc.)
			subject: Message subject (email only)
			body: Message body (HTML or plain text)
			from_address: Sender address
			from_name: Sender display name
			reply_to: Reply-to address (optional)
			**kwargs: Channel-specific options

		Returns:
			SendResult with success flag and message_id or error
		"""
		...

	@abstractmethod
	def is_configured(self) -> bool:
		"""Return True if this channel has valid credentials."""
		...

	def fail_closed_msg(self) -> str:
		"""Return error message if not configured."""
		return f"{self.__class__.__name__} is not configured."
