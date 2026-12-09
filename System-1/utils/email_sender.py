"""SMTP email delivery.

Email is optional. When SMTP is not configured every helper returns ``False``
instead of pretending a message was sent, so callers and the admin test page
can report the real state. Configure delivery with the SMTP_* variables in
``.env.example``.
"""

from __future__ import annotations

import html
import logging
import os
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formataddr

logger = logging.getLogger(__name__)


def _mask(address: str) -> str:
    address = str(address or "")
    local, _, domain = address.partition("@")
    if not domain:
        return "***"
    return f"{local[:2]}***@{domain}"


def get_email_credentials():
    return os.environ.get("SMTP_USERNAME") or None, os.environ.get("SMTP_PASSWORD") or None


def is_email_configured() -> bool:
    """Return True when an SMTP host is configured."""
    return bool((os.environ.get("SMTP_HOST") or "").strip())


def _smtp_settings():
    host = (os.environ.get("SMTP_HOST") or "").strip()
    if not host:
        return None
    try:
        port = int(os.environ.get("SMTP_PORT", "587"))
    except ValueError:
        port = 587
    username, password = get_email_credentials()
    sender = (os.environ.get("SMTP_FROM") or username or "no-reply@chaddifunbank.local").strip()
    use_tls = os.environ.get("SMTP_USE_TLS", "1") != "0"
    use_ssl = os.environ.get("SMTP_USE_SSL", "0") == "1"
    return host, port, sender, username, password, use_tls, use_ssl


def _html_to_text(content: str) -> str:
    import re
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", content or "", flags=re.I | re.S)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</p\s*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).strip() or "Please view this message in an HTML-capable email client."


def _deliver(to_email: str, subject: str, html_content: str, attachments=None) -> bool:
    to_email = (to_email or "").strip()
    if (not to_email or "@" not in to_email
            or any(char in to_email for char in "\r\n")):
        logger.warning("Refusing to send email to invalid recipient")
        return False
    if any(char in str(subject or "") for char in "\r\n"):
        logger.warning("Refusing to send email with an invalid subject")
        return False
    settings = _smtp_settings()
    if settings is None:
        logger.warning("SMTP is not configured; email to %s was not sent", _mask(to_email))
        return False
    host, port, sender, username, password, use_tls, use_ssl = settings
    message = EmailMessage()
    message["From"] = formataddr(("Chaddi Fun Bank", sender))
    message["To"] = to_email
    message["Subject"] = str(subject or "Chaddi Fun Bank")[:200]
    message.set_content(_html_to_text(html_content))
    message.add_alternative(html_content or "<p></p>", subtype="html")
    for attachment in attachments or []:
        try:
            filename, data, mimetype = attachment
            maintype, _, subtype = str(mimetype).partition("/")
            message.add_attachment(data, maintype=maintype or "application",
                                   subtype=subtype or "octet-stream", filename=filename)
        except (TypeError, ValueError):
            logger.warning("Skipping malformed email attachment")
    try:
        if use_ssl:
            with smtplib.SMTP_SSL(host, port, timeout=15,
                                  context=ssl.create_default_context()) as server:
                server.ehlo()
                if username:
                    server.login(username, password or "")
                server.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=15) as server:
                server.ehlo()
                if use_tls:
                    server.starttls(context=ssl.create_default_context())
                    server.ehlo()
                if username:
                    server.login(username, password or "")
                server.send_message(message)
        logger.info("Sent email to %s (subject=%s)", _mask(to_email), message["Subject"])
        return True
    except (OSError, smtplib.SMTPException) as exc:
        logger.error("SMTP delivery to %s failed: %s", _mask(to_email), exc)
        return False


def send_email(to_email, subject, html_content, attachments=None):
    return _deliver(to_email, subject, html_content, attachments)


def send_email_with_retry(to_email, subject, html_content, retries=3):
    attempts = max(1, int(retries or 1))
    for attempt in range(attempts):
        if _deliver(to_email, subject, html_content):
            return True
        if _smtp_settings() is None:
            return False
        if attempt + 1 < attempts:
            time.sleep(min(2 ** attempt, 5))
    return False


def _message(title: str, rows: list[tuple[str, object]], footer: str = "") -> str:
    body = "".join(
        f"<tr><th style='text-align:left;padding:6px 12px 6px 0'>{html.escape(str(label))}</th>"
        f"<td style='padding:6px 0'>{html.escape(str(value))}</td></tr>"
        for label, value in rows
    )
    footer_html = f"<p style='color:#666;font-size:12px'>{html.escape(footer)}</p>" if footer else ""
    return (
        "<html><body style='font-family:Arial,sans-serif;color:#222'>"
        f"<h2 style='color:#2a6ac2'>{html.escape(title)}</h2>"
        f"<table>{body}</table>{footer_html}"
        "<p style='color:#666;font-size:12px'>Chaddi Fun Bank</p>"
        "</body></html>"
    )


def send_transaction_email(user_email, transaction_type, amount, balance, description):
    return send_email(user_email, f"{transaction_type.title()} - Chaddi Fun Bank",
                      _message(f"{transaction_type.title()} notification", [
                          ("Amount", f"{amount} BRAD"), ("Balance", f"{balance} BRAD"),
                          ("Details", description)]))


def send_welcome_email(user_email, username, account_number, cif_number, ifsc_code):
    return send_email(user_email, "Welcome to Chaddi Fun Bank",
                      _message("Welcome to Chaddi Fun Bank", [
                          ("Username", username), ("Account number", account_number),
                          ("CIF number", cif_number), ("IFSC code", ifsc_code)],
                          "Keep your account details private."))


def send_ticket_email(user_email, username, ticket_name, ticket_code, purchase_date):
    return send_email(user_email, f"Ticket: {ticket_name}",
                      _message("Your ticket", [
                          ("Ticket", ticket_name), ("Code", ticket_code),
                          ("Purchased", purchase_date)]))


def send_report_reply_email(user_email, username, subject, message, admin_reply):
    return send_email(user_email, f"Re: {subject}",
                      _message("Support reply", [
                          ("Your message", message), ("Bank reply", admin_reply)]))


def send_stock_trade_email(user_email, username, transaction_type, stock_symbol,
                           stock_name, shares, price_per_share, total_amount, current_balance):
    return send_email(user_email, f"Stock {transaction_type}: {stock_symbol}",
                      _message(f"Stock {transaction_type}", [
                          ("Stock", f"{stock_name} ({stock_symbol})"), ("Shares", shares),
                          ("Price per share", f"{price_per_share} BRAD"),
                          ("Total", f"{total_amount} BRAD"), ("Balance", f"{current_balance} BRAD")]))


def send_piggy_bank_email(user_email, username, action_type, piggy_bank_name,
                          amount=None, current_amount=None, target_amount=None, is_completed=False):
    rows = [("Piggy bank", piggy_bank_name), ("Action", action_type)]
    if amount is not None:
        rows.append(("Amount", f"{amount} BRAD"))
    if current_amount is not None:
        rows.append(("Saved", f"{current_amount} BRAD"))
    if target_amount is not None:
        rows.append(("Target", f"{target_amount} BRAD"))
    if is_completed:
        rows.append(("Status", "Goal reached"))
    return send_email(user_email, f"Piggy bank {action_type}", _message("Piggy bank update", rows))


def send_product_order_email(user_email, username, product_name, quantity,
                             total_price, order_date, seller_email=None, seller_username=None):
    rows = [("Product", product_name), ("Quantity", quantity),
            ("Total", f"{total_price} BRAD"), ("Order date", order_date)]
    if seller_username:
        rows.append(("Seller", seller_username))
    return send_email(user_email, f"Order: {product_name}", _message("Order confirmation", rows))


def send_notice_email(user_email, username, notice_title, notice_content):
    return send_email(user_email, f"Notice: {notice_title}",
                      _message("Bank notice", [("Title", notice_title), ("Message", notice_content)]))


def send_voucher_email(user_email, username, voucher_code, voucher_amount, created_date):
    return send_email(user_email, f"Voucher {voucher_code}",
                      _message("Gift voucher", [
                          ("Code", voucher_code), ("Amount", f"{voucher_amount} BRAD"),
                          ("Created", created_date)]))


def send_loan_application_email(user_email, username, loan_amount, loan_term,
                                interest_rate, monthly_payment, application_date):
    return send_email(user_email, "Loan application received", _message("Loan application", [
        ("Amount", f"{loan_amount} BRAD"), ("Term", loan_term),
        ("Interest rate", interest_rate), ("Monthly payment", monthly_payment),
        ("Applied", application_date)]))


def send_loan_approval_email(user_email, username, loan_amount, loan_term,
                             interest_rate, monthly_payment, approval_date):
    return send_email(user_email, "Loan approved", _message("Loan approved", [
        ("Amount", f"{loan_amount} BRAD"), ("Term", loan_term),
        ("Interest rate", interest_rate), ("Monthly payment", monthly_payment),
        ("Approved", approval_date)]))


def send_loan_rejection_email(user_email, username, loan_amount, rejection_reason, rejection_date):
    return send_email(user_email, "Loan application update", _message("Loan application update", [
        ("Amount", f"{loan_amount} BRAD"), ("Reason", rejection_reason),
        ("Reviewed", rejection_date)]))


def send_loan_payment_email(user_email, username, payment_amount, remaining_balance, payment_date):
    return send_email(user_email, "Loan payment received", _message("Loan payment", [
        ("Paid", f"{payment_amount} BRAD"), ("Remaining", f"{remaining_balance} BRAD"),
        ("Date", payment_date)]))


def send_loan_completion_email(user_email, username, loan_amount, completion_date):
    return send_email(user_email, "Loan completed", _message("Loan completed", [
        ("Loan amount", f"{loan_amount} BRAD"), ("Completed", completion_date)]))


def send_password_reset_email(user_email, username, reset_link):
    return send_email(user_email, "Reset your Chaddi Fun Bank password",
                      _message("Password reset", [("Username", username), ("Reset link", reset_link)],
                               "This link expires in one hour. Ignore this email if you did not request it."))


def send_password_changed_email(user_email, username):
    return send_email(user_email, "Your Chaddi Fun Bank password changed",
                      _message("Password changed", [("Username", username)],
                               "If this was not you, contact the bank immediately."))


def create_smtp_connection():
    settings = _smtp_settings()
    if settings is None:
        return None, "SMTP is not configured"
    host, port, _sender, username, password, use_tls, use_ssl = settings
    try:
        if use_ssl:
            server = smtplib.SMTP_SSL(host, port, timeout=15, context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(host, port, timeout=15)
        server.ehlo()
        if use_tls and not use_ssl:
            server.starttls(context=ssl.create_default_context())
            server.ehlo()
        if username:
            server.login(username, password or "")
        return server, None
    except (OSError, smtplib.SMTPException) as exc:
        return None, str(exc)
