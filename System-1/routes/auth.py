import os
from flask import Blueprint, render_template, redirect, url_for, flash, request, session, current_app
from flask_login import login_user, logout_user, login_required, current_user
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash
from models import User, PasswordResetToken
from utils.email_sender import send_welcome_email, send_password_reset_email, send_password_changed_email
from utils.db import db

auth_bp = Blueprint('auth', __name__)

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}
UPLOAD_FOLDER = 'static/profile_photos'

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))

    # Clear any existing messages when reaching login page
    session.clear()

    next_url = request.args.get('next') or request.form.get('next', '')

    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')

        if not email or not password:
            flash('Please enter both email and password', 'error')
            return render_template('auth/login.html', next=next_url)
        
        user = User.get_by_email(email)
        if user and user.check_password(password):
            login_user(user)
            flash('Successfully logged in!', 'success')
            # Redirect back to the page they were trying to visit
            if next_url and next_url.startswith('/'):
                return redirect(next_url)
            return redirect(url_for('dashboard'))
        flash('Invalid email or password', 'error')

    return render_template('auth/login.html', next=next_url)

@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        dob = request.form.get('dob', '')

        if not username or not email or not password:
            flash('Please fill in all required fields', 'error')
            return redirect(url_for('auth.register'))

        if User.get_by_email(email):
            flash('Email already registered', 'error')
            return redirect(url_for('auth.register'))

        # Handle profile photo upload
        profile_photo = None
        if 'profile_photo' in request.files:
            file = request.files['profile_photo']
            if file and file.filename and allowed_file(file.filename):
                os.makedirs(UPLOAD_FOLDER, exist_ok=True)
                filename = secure_filename(file.filename)
                file_path = os.path.join(UPLOAD_FOLDER, filename)
                file.save(file_path)
                profile_photo = file_path

        user = User.create(
            username=username,
            email=email,
            password=password,
            dob=dob,
            profile_photo=profile_photo
        )

        # Send welcome email
        send_welcome_email(
            user_email=email,
            username=username,
            account_number=user.account_number,
            cif_number=user.cif_number,
            ifsc_code=user.ifsc_code
        )

        flash('Registration successful! Please check your email for account details.', 'success')
        return redirect(url_for('auth.login'))

    return render_template('auth/register.html')

@auth_bp.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    if request.method == 'POST':
        # Get form data
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        dob = request.form.get('dob', '')
        current_password = request.form.get('current_password', '')
        new_password = request.form.get('new_password', '')
        confirm_password = request.form.get('confirm_password', '')
        
        # Handle profile photo upload
        profile_photo = current_user.profile_photo
        if 'profile_photo' in request.files:
            file = request.files['profile_photo']
            if file and file.filename and allowed_file(file.filename):
                os.makedirs(UPLOAD_FOLDER, exist_ok=True)
                filename = secure_filename(file.filename)
                file_path = os.path.join(UPLOAD_FOLDER, filename)
                file.save(file_path)
                profile_photo = file_path
                
        # Validate password confirmation if changing password
        if new_password and new_password != confirm_password:
            flash('New passwords do not match', 'error')
            return redirect(url_for('auth.profile'))
            
        # Update profile
        success, message = current_user.update_profile(
            username=username,
            email=email,
            dob=dob,
            profile_photo=profile_photo,
            current_password=current_password if new_password else None,
            new_password=new_password if current_password else None
        )
        
        if success:
            flash('Profile updated successfully', 'success')
        else:
            flash(f'Error updating profile: {message}', 'error')
            
        return redirect(url_for('auth.profile'))
        
    return render_template('auth/profile.html')

@auth_bp.route('/logout')
@login_required
def logout():
    logout_user()
    # Clear all session data including messages
    session.clear()
    flash('Successfully logged out!', 'success')
    return redirect(url_for('auth.login'))

@auth_bp.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        
        if not email:
            flash('Please enter your email address', 'error')
            return redirect(url_for('auth.forgot_password'))
        
        user = User.get_by_email(email)
        
        if user:
            try:
                PasswordResetToken.cleanup_expired()
                reset_token = PasswordResetToken.create(user.id)
                # Build reset link with dynamic base URL (works on Replit, local, and Pydroid 3)
                get_base_url = current_app.config.get('GET_BASE_URL')
                if get_base_url:
                    base_url = get_base_url()
                else:
                    base_url = request.url_root.rstrip('/')
                reset_path = url_for('auth.reset_password', token=reset_token.token)
                reset_link = f"{base_url}{reset_path}"
                send_password_reset_email(user.email, user.username, reset_link)
            except Exception as e:
                flash('Error sending password reset email. Please try again later.', 'error')
                return redirect(url_for('auth.forgot_password'))
        
        flash('If an account with that email exists, a password reset link has been sent.', 'info')
        return redirect(url_for('auth.login'))
    
    return render_template('auth/forgot_password.html')

@auth_bp.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    
    reset_token = PasswordResetToken.get_by_token(token)
    
    if not reset_token or not reset_token.is_valid():
        flash('This password reset link is invalid or has expired.', 'error')
        return redirect(url_for('auth.forgot_password'))
    
    if request.method == 'POST':
        new_password = request.form.get('new_password', '')
        confirm_password = request.form.get('confirm_password', '')
        
        if not new_password:
            flash('Please enter a new password', 'error')
            return redirect(url_for('auth.reset_password', token=token))
        
        if len(new_password) < 4:
            flash('Password must be at least 4 characters long', 'error')
            return redirect(url_for('auth.reset_password', token=token))
        
        if new_password != confirm_password:
            flash('Passwords do not match', 'error')
            return redirect(url_for('auth.reset_password', token=token))
        
        user = reset_token.get_user()
        if not user:
            flash('User not found', 'error')
            return redirect(url_for('auth.forgot_password'))
        
        data = db._read_encrypted()
        users = data.get('users', [])
        
        for user_data in users:
            if user_data['id'] == user.id:
                user_data['password_hash'] = generate_password_hash(new_password)
                break
        
        data['users'] = users
        db._write_encrypted(data)
        
        reset_token.mark_used()
        
        try:
            send_password_changed_email(user.email, user.username)
        except:
            pass
        
        flash('Your password has been reset successfully. You can now log in.', 'success')
        return redirect(url_for('auth.login'))
    
    return render_template('auth/reset_password.html', token=token)