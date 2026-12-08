"""Email sender - disabled for performance. All functions are no-ops that return True."""

def get_email_credentials():
    return None, None

def send_email_with_retry(to_email, subject, html_content, retries=3):
    return True

def send_transaction_email(user_email, transaction_type, amount, balance, description):
    return True

def send_welcome_email(user_email, username, account_number, cif_number, ifsc_code):
    return True

def send_ticket_email(user_email, username, ticket_name, ticket_code, purchase_date):
    return True

def send_email(to_email, subject, html_content, attachments=None):
    return True

def send_report_reply_email(user_email, username, subject, message, admin_reply):
    return True

def send_stock_trade_email(user_email, username, transaction_type, stock_symbol,
                           stock_name, shares, price_per_share, total_amount, current_balance):
    return True

def send_piggy_bank_email(user_email, username, action_type, piggy_bank_name,
                          amount=None, current_amount=None, target_amount=None, is_completed=False):
    return True

def send_product_order_email(user_email, username, product_name, quantity,
                             total_price, order_date, seller_email=None, seller_username=None):
    return True

def send_notice_email(user_email, username, notice_title, notice_content):
    return True

def send_voucher_email(user_email, username, voucher_code, voucher_amount, created_date):
    return True

def send_loan_application_email(user_email, username, loan_amount, loan_term,
                                interest_rate, monthly_payment, application_date):
    return True

def send_loan_approval_email(user_email, username, loan_amount, loan_term,
                             interest_rate, monthly_payment, approval_date):
    return True

def send_loan_rejection_email(user_email, username, loan_amount, rejection_reason, rejection_date):
    return True

def send_loan_payment_email(user_email, username, payment_amount, remaining_balance, payment_date):
    return True

def send_loan_completion_email(user_email, username, loan_amount, completion_date):
    return True

def send_password_reset_email(user_email, username, reset_link):
    return True

def send_password_changed_email(user_email, username):
    return True

def create_smtp_connection():
    return None, "Email sending disabled"
