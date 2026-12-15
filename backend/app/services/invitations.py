import smtplib
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage
from urllib.parse import quote

from app.core.config import Settings, get_settings


class InvitationDeliveryError(RuntimeError):
    pass


def send_company_invitation(
    *,
    email: str,
    company_name: str,
    token: str,
    expires_at: datetime,
    settings: Settings | None = None,
) -> None:
    config = settings or get_settings()
    if not config.smtp_host or not config.smtp_from_email:
        raise InvitationDeliveryError("SMTP invitation delivery is not configured")

    invitation_url = (
        f"{config.frontend_base_url.rstrip('/')}/#invitation={quote(token, safe='')}"
    )
    message = EmailMessage()
    message["Subject"] = f"Invitation to join {company_name} on BidPilot"
    message["From"] = config.smtp_from_email
    message["To"] = email
    message.set_content(
        f"You have been invited to join {company_name} on BidPilot.\n\n"
        f"Sign in or create your account, then accept the invitation here:\n{invitation_url}\n\n"
        f"This invitation expires at {expires_at.astimezone(timezone.utc).isoformat()} UTC.\n\n"
        "If you were not expecting this invitation, you can ignore this message."
    )

    try:
        if config.smtp_use_ssl:
            with smtplib.SMTP_SSL(
                config.smtp_host,
                config.smtp_port,
                timeout=config.smtp_timeout_seconds,
                context=ssl.create_default_context(),
            ) as client:
                _send_message(client, message, config)
        else:
            with smtplib.SMTP(
                config.smtp_host,
                config.smtp_port,
                timeout=config.smtp_timeout_seconds,
            ) as client:
                client.ehlo()
                client.starttls(context=ssl.create_default_context())
                client.ehlo()
                _send_message(client, message, config)
    except (OSError, smtplib.SMTPException) as exc:
        raise InvitationDeliveryError("Invitation email could not be delivered") from exc


def _send_message(client: smtplib.SMTP, message: EmailMessage, settings: Settings) -> None:
    if settings.smtp_username and settings.smtp_password:
        client.login(settings.smtp_username, settings.smtp_password)
    client.send_message(message)
