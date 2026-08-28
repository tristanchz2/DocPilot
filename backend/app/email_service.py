import os
import smtplib
import ssl
from email.message import EmailMessage


def smtp_client() -> smtplib.SMTP:
    host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    port = int(os.getenv("SMTP_PORT", "587"))
    use_tls = os.getenv("SMTP_USE_TLS", "true").lower() == "true"
    username = os.getenv("SMTP_USERNAME", "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    if host.lower() == "smtp.gmail.com":
        password = password.replace(" ", "")

    client = smtplib.SMTP(host, port, timeout=10)
    client.ehlo()
    if use_tls:
        client.starttls(context=ssl.create_default_context())
        client.ehlo()
    if username:
        client.login(username, password)
    return client


def send_email(recipient: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = os.getenv("SMTP_FROM") or os.getenv("SMTP_USERNAME") or "noreply@knowledgehub.local"
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)

    with smtp_client() as client:
        client.send_message(message)


if __name__ == "__main__":
    with smtp_client():
        print("Gmail SMTP connection and authentication: OK")
