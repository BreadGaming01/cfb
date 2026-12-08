import os
import logging
from flask import Flask, redirect, url_for, render_template, request
from flask_login import LoginManager, current_user
from werkzeug.middleware.proxy_fix import ProxyFix
from models import User
from routes.savings import savings_bp

# Configure logging
logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)

def get_base_url():
    """Get the base URL for the application, works on Replit, local, and Pydroid 3"""
    # Check for environment variable override first (useful for Pydroid 3 or custom setups)
    public_url = os.environ.get('PUBLIC_BASE_URL')
    if public_url:
        return public_url.rstrip('/')

    # Check for Replit environment
    replit_dev_domain = os.environ.get('REPLIT_DEV_DOMAIN')
    if replit_dev_domain:
        return f'https://{replit_dev_domain}'

    # Fallback to request-based URL (works locally)
    try:
        return request.url_root.rstrip('/')
    except RuntimeError:
        # Outside request context, return localhost default
        return 'http://127.0.0.1:5000'

def create_app():
    app = Flask(__name__)
    # Use environment variable for secret key if available, otherwise use a default
    app.secret_key = os.environ.get("SESSION_SECRET", "default_secret_key_for_development_only")

    # Add ProxyFix middleware to handle reverse proxy headers (Replit, nginx, etc.)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1, x_prefix=1)

    # Make get_base_url available in templates and to other modules
    app.config['GET_BASE_URL'] = get_base_url

    # Initialize login manager
    login_manager = LoginManager()
    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'

    @login_manager.user_loader
    def load_user(user_id):
        logger.debug(f"Loading user with ID: {user_id}")
        user = User.get_by_id(int(user_id))
        logger.debug(f"User loaded: {user}")
        return user

    # Register blueprints
    from routes.auth import auth_bp
    from routes.admin import admin_bp, create_admin_user
    from routes.banking import banking_bp
    from routes.tickets import tickets_bp
    from routes.reports import reports_bp
    from routes.vouchers import vouchers_bp
    from routes.products import products_bp
    from routes.stocks import stocks_bp
    from routes.chat import chat_bp
    from routes.support import support_bp
    from routes.notices import notices_bp
    from routes.loans import loans_bp
    from routes.salary import salary_bp
    from routes.cards import cards_bp
    from routes.gamification import gamification_bp
    from routes.mini_games import mini_games_bp
    from routes.courses import courses_bp
    from routes.payment_api import payment_api_bp

    app.register_blueprint(auth_bp, url_prefix='/auth')
    app.register_blueprint(admin_bp)
    app.register_blueprint(banking_bp, url_prefix='/banking')
    app.register_blueprint(tickets_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(vouchers_bp)
    app.register_blueprint(products_bp)
    app.register_blueprint(stocks_bp)
    app.register_blueprint(savings_bp)
    app.register_blueprint(notices_bp)
    app.register_blueprint(chat_bp)
    app.register_blueprint(support_bp)
    app.register_blueprint(loans_bp)
    app.register_blueprint(salary_bp)
    app.register_blueprint(cards_bp)
    app.register_blueprint(gamification_bp)
    app.register_blueprint(mini_games_bp)
    app.register_blueprint(courses_bp)
    app.register_blueprint(payment_api_bp)

    # Create initial admin user
    create_admin_user()

    # Start automatic salary processor
    try:
        from salary_processor import start_salary_processor
        start_salary_processor()
        logger.info("Automatic salary processor started")
    except Exception as e:
        logger.error(f"Failed to start salary processor: {e}")

    @app.route('/')
    def index():
        if current_user.is_authenticated:
            if current_user.is_admin:
                return redirect(url_for('admin.admin_dashboard'))
            return redirect(url_for('dashboard'))
        return redirect(url_for('auth.login'))

    @app.route('/login')
    def login_redirect():
        """Convenience redirect from /login to /auth/login"""
        return redirect(url_for('auth.login'))

    @app.route('/dashboard')
    def dashboard():
        return render_template('dashboard.html')

    return app