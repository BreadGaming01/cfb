from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from models import Notice

notices_bp = Blueprint('notices', __name__)

@notices_bp.route('/notices')
@login_required
def user_notices():
    """Display notices for the current user"""
    notices = Notice.get_user_notices(current_user.id)
    
    # Sort notices by creation date (newest first)
    notices.sort(key=lambda x: x.created_at, reverse=True)
    
    return render_template('notices/user_notices.html', notices=notices)

@notices_bp.route('/notices/mark_read/<int:notice_id>', methods=['POST'])
@login_required
def mark_notice_read(notice_id):
    """Mark a notice as read"""
    notices = Notice.get_user_notices(current_user.id)
    notice = next((n for n in notices if n.id == notice_id), None)
    
    if notice and notice.recipient_id == current_user.id:
        notice.mark_as_read()
        flash('Notice marked as read', 'success')
    else:
        flash('Notice not found', 'error')
    
    return redirect(url_for('notices.user_notices'))