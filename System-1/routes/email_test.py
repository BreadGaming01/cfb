from flask import Blueprint, flash, redirect, url_for, request, jsonify
from flask_login import login_required, current_user
from routes.admin import admin_required
from utils.email_sender import send_email_with_retry
import logging

# Configure logging
logger = logging.getLogger(__name__)

email_test_bp = Blueprint('email_test', __name__)

@email_test_bp.route('/test-email-api', methods=['GET'])
def test_email_api():
    """Simple API endpoint to test email without authentication"""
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
        recipient = request.form.get('recipient')
        subject = request.form.get('subject', 'Test Email from Chaddi Fun Bank')
        content = request.form.get('content', 'This is a test email to verify that the email system is working correctly.')
        
        logger.info(f"Attempting to send test email to {recipient}")
        
        html_content = f"""
        <html>
            <body style="font-family: Arial, sans-serif;">
                <div style="padding: 20px; background-color: #f8f9fa; border-radius: 5px; border: 1px solid #ddd;">
                    <h2 style="color: #4a90e2;">Test Email</h2>
                    <p>{content}</p>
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
    
    return '''
    <!DOCTYPE html>
    <html>
    <head>
        <title>Test Email Functionality</title>
        <style>
            body { font-family: Arial, sans-serif; margin: 0; padding: 20px; background-color: #f5f5f5; }
            .container { max-width: 600px; margin: 0 auto; background-color: white; padding: 20px; border-radius: 5px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }
            h1 { color: #333; }
            label { display: block; margin-top: 10px; font-weight: bold; }
            input[type="text"], input[type="email"], textarea { width: 100%; padding: 8px; margin-top: 5px; border: 1px solid #ddd; border-radius: 4px; }
            textarea { height: 100px; }
            button { background-color: #4CAF50; color: white; padding: 10px 15px; border: none; border-radius: 4px; cursor: pointer; margin-top: 20px; }
            button:hover { background-color: #45a049; }
            .flash { padding: 10px; margin: 10px 0; border-radius: 4px; }
            .success { background-color: #d4edda; color: #155724; }
            .error { background-color: #f8d7da; color: #721c24; }
            a { display: inline-block; margin-top: 20px; color: #007bff; text-decoration: none; }
            a:hover { text-decoration: underline; }
        </style>
    </head>
    <body>
        <div class="container">
            <h1>Test Email Functionality</h1>
            
            {% with messages = get_flashed_messages(with_categories=true) %}
                {% if messages %}
                    {% for category, message in messages %}
                        <div class="flash {{ category }}">{{ message }}</div>
                    {% endfor %}
                {% endif %}
            {% endwith %}
            
            <form method="POST">
                <label for="recipient">Recipient Email:</label>
                <input type="email" id="recipient" name="recipient" required>
                
                <label for="subject">Subject:</label>
                <input type="text" id="subject" name="subject" value="Test Email from Chaddi Fun Bank">
                
                <label for="content">Content:</label>
                <textarea id="content" name="content">This is a test email to verify that the email system is working correctly.</textarea>
                
                <button type="submit">Send Test Email</button>
            </form>
            
            <a href="{{ url_for('admin.admin_dashboard') }}">Back to Admin Dashboard</a>
        </div>
    </body>
    </html>
    '''