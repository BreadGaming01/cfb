import html
import logging

from flask import Blueprint, flash, redirect, render_template, request, url_for, jsonify
from flask_login import login_required

from routes.admin import admin_required
from utils.email_sender import is_email_configured, send_email_with_retry

# Configure logging
logger = logging.getLogger(__name__)

email_test_bp = Blueprint('email_test', __name__)

@email_test_bp.route('/test-email-api', methods=['POST'])
@login_required
@admin_required
def test_email_api():
    """Administrator-only email health check."""
    if not is_email_configured():
        return jsonify({
            "success": False,
            "message": "SMTP is not configured. Set SMTP_HOST and related variables.",
        }), 503

    success = send_email_with_retry(
        "test@example.com", 
        "Test Email from Chaddi Fun Bank API", 
        """
        <html>
            <body style="font-family: Arial, sans-serif;">
                <div style="padding: 20px; background-color: #f8f9fa; border-radius: 5px; border: 1px solid #ddd;">
                    <h2 style="color: #4a90e2;">API Test Email</h2>
                    <p>This is a test email from the API endpoint.</p>
                    <p style="color: #666; font-size: 12px;">Best regards,<br>Chaddi Fun Bank Team</p>
                </div>
            </body>
        </html>
        """
    )
    
    return jsonify({
        "success": success,
        "message": "Email sent successfully" if success else "Failed to send email. Check logs for details."
    })

@email_test_bp.route('/admin/test-email', methods=['GET', 'POST'])
@login_required
@admin_required
def test_email():
    """Test the email functionality"""
    if request.method == 'POST':
        recipient = (request.form.get('recipient') or '').strip()
        subject = (request.form.get('subject') or 'Test Email from Chaddi Fun Bank').strip()[:200]
        content = (request.form.get('content') or 'This is a test email to verify that the email system is working correctly.')[:5000]
        if not recipient:
            flash('Recipient email is required.', 'error')
            return redirect(url_for('email_test.test_email'))
        
        logger.info("Attempting to send test email to %s", recipient)
        
        html_content = f"""
        <html>
            <body style="font-family: Arial, sans-serif;">
                <div style="padding: 20px; background-color: #f8f9fa; border-radius: 5px; border: 1px solid #ddd;">
                    <h2 style="color: #4a90e2;">Test Email</h2>
                    <p>{html.escape(content)}</p>
                    <p style="color: #666; font-size: 12px;">Best regards,<br>Chaddi Fun Bank Team</p>
                </div>
            </body>
        </html>
        """
        
        success = send_email_with_retry(recipient, subject, html_content)
        
        if success:
            flash('Test email sent successfully!', 'success')
        else:
            flash('Failed to send test email. Check logs for details.', 'error')
        
        return redirect(url_for('email_test.test_email'))
    
    return render_template('admin/test_email.html', email_configured=is_email_configured())
