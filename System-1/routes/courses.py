from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user
from models import (Course, CourseContent, CourseEnrollment, User,
                    _append_transaction, _next_id)
from utils.db import db
from utils.email_sender import send_email
from utils.security import admin_required, safe_redirect_target
from datetime import datetime
import logging
import math
import os

courses_bp = Blueprint('courses', __name__)
logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'pdf'}
UPLOAD_FOLDER = 'static/course_uploads'

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def save_course_file(file):
    """Save uploaded course file and return the filename"""
    if file and allowed_file(file.filename):
        from werkzeug.utils import secure_filename
        import time
        filename = secure_filename(file.filename)
        timestamp = str(int(time.time()))
        name, ext = os.path.splitext(filename)
        filename = f"{name}_{timestamp}{ext}"
        os.makedirs(UPLOAD_FOLDER, exist_ok=True)
        filepath = os.path.join(UPLOAD_FOLDER, filename)
        file.save(filepath)
        return f"course_uploads/{filename}"
    return None

@courses_bp.route('/courses')
def list_courses():
    """List all available courses"""
    courses = Course.get_all()
    enrolled_course_ids = set()
    if current_user.is_authenticated:
        enrollments = CourseEnrollment.get_user_enrollments(current_user.id)
        enrolled_course_ids = {e.course_id for e in enrollments}
    
    return render_template('courses/list.html', courses=courses, enrolled_course_ids=enrolled_course_ids)

@courses_bp.route('/courses/my')
@login_required
def my_courses():
    """List user's created and enrolled courses"""
    created = Course.get_user_courses(current_user.id)
    enrollments = CourseEnrollment.get_user_enrollments(current_user.id)
    
    return render_template('courses/my_courses.html', 
                         created_courses=created,
                         enrollments=enrollments)

@courses_bp.route('/courses/create', methods=['GET', 'POST'])
@login_required
def create_course():
    """Create a new course"""
    if request.method == 'POST':
        name = request.form.get('name')
        description = request.form.get('description')
        price = request.form.get('price', '0')
        
        try:
            price = float(price) if price else 0.0
            if not math.isfinite(price) or price < 0:
                flash('Price must be a valid non-negative number', 'error')
                return render_template('courses/create.html')
        except ValueError:
            flash('Invalid price', 'error')
            return render_template('courses/create.html')
        
        if not name or not description:
            flash('Name and description are required', 'error')
        else:
            # Handle thumbnail upload
            thumbnail = None
            if 'thumbnail' in request.files:
                file = request.files['thumbnail']
                if file.filename:
                    thumbnail = save_course_file(file)
            
            course = Course.create(name, description, current_user.id, price, thumbnail)
            flash('Course created successfully!', 'success')
            return redirect(url_for('courses.view_course', course_id=course.id))
    
    return render_template('courses/create.html')

@courses_bp.route('/courses/<int:course_id>')
def view_course(course_id):
    """View course details"""
    course = Course.get_by_id(course_id)
    if not course:
        flash('Course not found', 'error')
        return redirect(url_for('courses.list_courses'))
    
    content = course.get_content()
    is_enrolled = False
    
    if current_user.is_authenticated:
        is_enrolled = CourseEnrollment.check_enrollment(current_user.id, course_id)
    
    return render_template('courses/view.html', 
                         course=course,
                         content=content,
                         is_enrolled=is_enrolled)

@courses_bp.route('/courses/<int:course_id>/add-content', methods=['GET', 'POST'])
@login_required
def add_content(course_id):
    """Add content to course"""
    course = Course.get_by_id(course_id)
    if not course or course.creator_id != current_user.id:
        flash('Unauthorized', 'error')
        return redirect(url_for('courses.my_courses'))
    
    if request.method == 'POST':
        content_type = request.form.get('content_type')
        title = request.form.get('title')
        
        if content_type == 'video':
            # YouTube video link
            url = request.form.get('video_url')
            if not url:
                flash('YouTube URL is required', 'error')
                return render_template('courses/add_content.html', course=course)
            CourseContent.create(course_id, 'video', title, url)
        
        elif content_type == 'pdf':
            # PDF file upload
            if 'pdf_file' not in request.files:
                flash('PDF file is required', 'error')
                return render_template('courses/add_content.html', course=course)
            file = request.files['pdf_file']
            if file.filename.endswith('.pdf'):
                file_url = save_course_file(file)
                CourseContent.create(course_id, 'pdf', title, file_url)
            else:
                flash('Only PDF files are allowed', 'error')
                return render_template('courses/add_content.html', course=course)
        
        elif content_type == 'image':
            # Image upload
            if 'image_file' not in request.files:
                flash('Image file is required', 'error')
                return render_template('courses/add_content.html', course=course)
            file = request.files['image_file']
            if allowed_file(file.filename):
                file_url = save_course_file(file)
                CourseContent.create(course_id, 'image', title, file_url)
            else:
                flash('Invalid image file', 'error')
                return render_template('courses/add_content.html', course=course)
        
        elif content_type == 'link':
            # External link
            url = request.form.get('link_url', '').strip()
            if not url:
                flash('Link URL is required', 'error')
                return render_template('courses/add_content.html', course=course)
            if not url.startswith('http://') and not url.startswith('https://'):
                url = 'https://' + url
            CourseContent.create(course_id, 'link', title, url)

        elif content_type == 'html':
            # Raw HTML snippet
            html_code = request.form.get('html_code', '').strip()
            if not html_code:
                flash('HTML snippet cannot be empty', 'error')
                return render_template('courses/add_content.html', course=course)
            CourseContent.create(course_id, 'html', title, html_code)
        
        flash('Content added successfully!', 'success')
        return redirect(url_for('courses.view_course', course_id=course_id))
    
    return render_template('courses/add_content.html', course=course)

@courses_bp.route('/courses/<int:course_id>/enroll', methods=['POST'])
@login_required
def enroll_course(course_id):
    """Enroll in a free course"""
    course = Course.get_by_id(course_id)
    if not course:
        flash('Course not found', 'error')
        return redirect(url_for('courses.list_courses'))
    
    if course.price > 0:
        flash('This is a paid course. Please add it to cart to purchase.', 'error')
        return redirect(url_for('courses.view_course', course_id=course_id))
    
    # Check if already enrolled
    if CourseEnrollment.check_enrollment(current_user.id, course_id):
        flash('You are already enrolled in this course', 'info')
        return redirect(url_for('courses.view_course', course_id=course_id))
    
    # Create enrollment for free course
    CourseEnrollment.create(current_user.id, course_id, paid=False)
    
    # Send email notification
    try:
        creator = course.get_creator()
        html_content = f"""
        <html><body style="font-family: Arial, sans-serif; background-color: #0d1117; color: white;">
            <div style="max-width: 600px; margin: 30px auto; padding: 20px; background: linear-gradient(135deg, #101530 0%, #1d2951 100%); border-radius: 10px; border: 1px solid #4a90e2;">
                <h2 style="color: #4a90e2;">📚 Course Enrollment Confirmation</h2>
                <p>Hi {current_user.username},</p>
                <p>You have successfully enrolled in <strong>{course.name}</strong></p>
                <p>Start learning now! Access the course from your dashboard.</p>
                <p style="color: #90EE90; margin-top: 20px;">Happy Learning! 🎉</p>
            </div>
        </body></html>
        """
        send_email(current_user.email, f"Enrolled in {course.name}", html_content)
    except Exception as e:
        pass
    
    flash('Successfully enrolled in course!', 'success')
    return redirect(url_for('courses.view_course', course_id=course_id))


@courses_bp.route('/courses/<int:course_id>/checkout', methods=['GET', 'POST'])
@login_required
def checkout_course(course_id):
    """Checkout page for course purchase with payment options"""
    course = Course.get_by_id(course_id)
    if not course or course.is_disabled:
        flash('Course not found or is disabled', 'error')
        return redirect(url_for('courses.list_courses'))
    
    if request.method == 'POST':
        payment_method = request.form.get('payment_method')
        if payment_method != 'account_balance':
            flash('Card payments are not available for courses yet. Pay from your account balance.', 'error')
            return render_template('courses/checkout.html', course=course, user_cards=[])
        if course.creator_id == current_user.id:
            flash('You cannot purchase your own course.', 'error')
            return redirect(url_for('courses.view_course', course_id=course_id))
        if CourseEnrollment.check_enrollment(current_user.id, course_id):
            flash('You are already enrolled in this course.', 'info')
            return redirect(url_for('courses.view_course', course_id=course_id))

        price = round(float(course.price or 0), 2)
        if not math.isfinite(price) or price < 0:
            flash('This course has an invalid price.', 'error')
            return render_template('courses/checkout.html', course=course, user_cards=[])
        with db.atomic() as data:
            buyer = next((u for u in data.get('users', []) if u.get('id') == current_user.id), None)
            creator = next((u for u in data.get('users', []) if u.get('id') == course.creator_id), None)
            if buyer is None or creator is None or buyer.get('is_frozen'):
                flash('Account unavailable.', 'error')
                return render_template('courses/checkout.html', course=course, user_cards=[])
            buyer_balance = float(buyer.get('balance', 0))
            creator_balance = float(creator.get('balance', 0))
            if not math.isfinite(buyer_balance) or not math.isfinite(creator_balance):
                flash('Account balance is invalid.', 'error')
                return render_template('courses/checkout.html', course=course, user_cards=[])
            if price > 0 and buyer_balance < price:
                flash('Insufficient balance', 'error')
                return render_template('courses/checkout.html', course=course, user_cards=[])
            if price > 0:
                buyer['balance'] = round(buyer_balance - price, 2)
                creator['balance'] = round(creator_balance + price, 2)
                _append_transaction(data, buyer['id'], 'debit', price, buyer['balance'],
                                    f'Course purchase: {course.name}')
                _append_transaction(data, creator['id'], 'credit', price, creator['balance'],
                                    f'Course sale earnings: {course.name}')
            enrollments = data.setdefault('course_enrollments', [])
            enrollments.append({'id': _next_id(enrollments), 'user_id': buyer['id'],
                                'course_id': course_id,
                                'enrolled_at': datetime.utcnow().isoformat(),
                                'paid': price > 0})
            current_user.balance = buyer['balance']

        # Send confirmation emails
        try:
            html_content = f"""
            <html><body style="font-family: Arial, sans-serif; background-color: #0d1117; color: white;">
                <div style="max-width: 600px; margin: 30px auto; padding: 20px; background: linear-gradient(135deg, #101530 0%, #1d2951 100%); border-radius: 10px; border: 1px solid #4a90e2;">
                    <h2 style="color: #4a90e2;">✅ Course Purchase Successful</h2>
                    <p>Hi {current_user.username},</p>
                    <p>You have successfully purchased <strong>{course.name}</strong></p>
                    <p>Amount: <strong>{course.price} BRAD</strong></p>
                    <p>Start learning now from your dashboard!</p>
                    <p style="color: #90EE90; margin-top: 20px;">Thank you for learning with us! 🎓</p>
                </div>
            </body></html>
            """
            send_email(current_user.email, f"Course Purchase: {course.name}", html_content)
            
            if creator:
                html_content = f"""
                <html><body style="font-family: Arial, sans-serif; background-color: #0d1117; color: white;">
                    <div style="max-width: 600px; margin: 30px auto; padding: 20px; background: linear-gradient(135deg, #101530 0%, #1d2951 100%); border-radius: 10px; border: 1px solid #4a90e2;">
                        <h2 style="color: #4a90e2;">💰 Course Sale Notification</h2>
                        <p>Hi {creator.get('username', 'there')},</p>
                        <p>{current_user.username} has purchased your course <strong>{course.name}</strong></p>
                        <p>Amount Received: <strong>{course.price} BRAD</strong></p>
                        <p style="color: #90EE90; margin-top: 20px;">New student enrolled! 🎉</p>
                    </div>
                </body></html>
                """
                send_email(creator.get('email'), f"Course Sale: {course.name}", html_content)
        except Exception as exc:
            logger.warning("Course purchase email failed: %s", exc)
        
        flash('Course purchased successfully!', 'success')
        return redirect(url_for('courses.view_course', course_id=course_id))
    
    # GET request - show checkout page
    user_cards = []
    return render_template('courses/checkout.html', course=course, user_cards=user_cards)

@courses_bp.route('/courses/<int:course_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_course(course_id):
    """Edit course (owner only)"""
    course = Course.get_by_id(course_id)
    if not course or course.creator_id != current_user.id:
        flash('Unauthorized', 'error')
        return redirect(url_for('courses.my_courses'))
    
    if request.method == 'POST':
        name = request.form.get('name')
        description = request.form.get('description')
        price = request.form.get('price', str(course.price))
        
        try:
            price = float(price) if price else 0.0
            if price < 0:
                flash('Price cannot be negative', 'error')
                return render_template('courses/edit_course.html', course=course)
        except ValueError:
            flash('Invalid price', 'error')
            return render_template('courses/edit_course.html', course=course)
        
        thumbnail = course.thumbnail
        if 'thumbnail' in request.files:
            file = request.files['thumbnail']
            if file.filename:
                thumbnail = save_course_file(file)
        
        course.update(name, description, price, thumbnail)
        flash('Course updated successfully!', 'success')
        return redirect(url_for('courses.view_course', course_id=course_id))
    
    return render_template('courses/edit_course.html', course=course)

@courses_bp.route('/courses/<int:course_id>/delete', methods=['POST'])
@login_required
def delete_course(course_id):
    """Delete course (owner only)"""
    course = Course.get_by_id(course_id)
    if not course or course.creator_id != current_user.id:
        flash('Unauthorized', 'error')
        return redirect(url_for('courses.my_courses'))
    
    course.delete_permanently()
    flash('Course deleted successfully!', 'success')
    return redirect(url_for('courses.my_courses'))

@courses_bp.route('/courses/<int:course_id>/content/<int:content_id>/delete', methods=['POST'])
@login_required
def delete_content(course_id, content_id):
    """Delete course content (owner only)"""
    course = Course.get_by_id(course_id)
    if not course or course.creator_id != current_user.id:
        flash('Unauthorized', 'error')
        return redirect(url_for('courses.my_courses'))
    
    content = CourseContent.get_by_id(content_id)
    if content and content.course_id == course_id:
        content.delete()
        flash('Content deleted successfully!', 'success')
    
    return redirect(url_for('courses.view_course', course_id=course_id))

@courses_bp.route('/admin/courses/<int:course_id>/disable', methods=['POST'])
@login_required
@admin_required
def admin_disable_course(course_id):
    """Admin disable course"""
    course = Course.get_by_id(course_id)
    if course:
        course.disable()
        flash('Course disabled successfully!', 'success')
    
    return redirect(safe_redirect_target(request.referrer) or url_for('admin.admin_dashboard'))
