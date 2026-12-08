from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from models import Report, User
from routes.admin import admin_required
from utils.email_sender import send_report_reply_email

reports_bp = Blueprint('reports', __name__)

@reports_bp.route('/reports/submit', methods=['GET', 'POST'])
@login_required
def submit_report():
    if request.method == 'POST':
        subject = request.form.get('subject')
        message = request.form.get('message')
        
        if not subject or not message:
            flash('Please fill in all fields', 'error')
        else:
            Report.create(current_user.id, subject, message)
            flash('Report submitted successfully', 'success')
            return redirect(url_for('reports.my_reports'))
            
    return render_template('reports/submit.html')

@reports_bp.route('/reports')
@login_required
def my_reports():
    reports = Report.get_user_reports(current_user.id)
    return render_template('reports/list.html', reports=reports)

@reports_bp.route('/admin/reports')
@login_required
@admin_required
def admin_reports():
    reports = Report.get_all()
    return render_template('admin/reports.html', reports=reports)

@reports_bp.route('/admin/reports/reply/<int:report_id>', methods=['GET', 'POST'])
@login_required
@admin_required
def reply_report(report_id):
    report = Report.get_by_id(report_id)
    if not report:
        flash('Report not found', 'error')
        return redirect(url_for('reports.admin_reports'))

    if request.method == 'POST':
        admin_reply = request.form.get('reply')
        if not admin_reply:
            flash('Please provide a reply', 'error')
        else:
            if report.add_reply(admin_reply):
                # Get user details for email
                user = User.get_by_id(report.user_id)
                if user:
                    send_report_reply_email(
                        user_email=user.email,
                        username=user.username,
                        subject=report.subject,
                        message=report.message,
                        admin_reply=admin_reply
                    )
                flash('Reply sent successfully', 'success')
                return redirect(url_for('reports.admin_reports'))
            else:
                flash('Error sending reply', 'error')

    return render_template('admin/reply_report.html', report=report)
