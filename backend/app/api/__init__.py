from flask import Flask
from .businesses import businesses_bp
from .sites import sites_bp
from .employees import employees_bp
from .users import users_bp
from .work_cards import work_cards_bp
from .auth import auth_bp
from .public_portal import public_portal_bp
from .dashboard import dashboard_bp
from .employee_imports import employee_imports_bp
from .telegram_settings import telegram_settings_bp
from .whatsapp_settings import whatsapp_settings_bp
from .site_tariff_import import site_tariff_import_bp
from .site_hours_import import site_hours_import_bp
from .missing_cards import missing_cards_bp
from .analytics import analytics_bp
from .contractors import contractors_bp
from .absences import absences_bp
from .site_reports import site_reports_bp
from .drive import drive_bp
from .checkins import checkins_bp
from .apartments import apartments_bp

def register_blueprints(app: Flask):
    """Register all API blueprints."""
    app.register_blueprint(businesses_bp)
    app.register_blueprint(sites_bp)
    app.register_blueprint(employees_bp)
    app.register_blueprint(users_bp)
    app.register_blueprint(work_cards_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(public_portal_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(employee_imports_bp)
    app.register_blueprint(telegram_settings_bp)
    app.register_blueprint(whatsapp_settings_bp)
    app.register_blueprint(site_tariff_import_bp)
    app.register_blueprint(site_hours_import_bp)
    app.register_blueprint(missing_cards_bp)
    app.register_blueprint(analytics_bp)
    app.register_blueprint(contractors_bp)
    app.register_blueprint(absences_bp)
    app.register_blueprint(site_reports_bp)
    app.register_blueprint(drive_bp)
    app.register_blueprint(checkins_bp)
    app.register_blueprint(apartments_bp)
