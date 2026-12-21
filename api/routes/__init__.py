def register(app):
    from api.routes import access, auth, calendar, dashboard, data, defects, equipment, landscaping, major, operations, proposals, scheduled
    for module in (auth, dashboard, data, scheduled, major, landscaping, operations, proposals, calendar, defects, access, equipment):
        app.register_blueprint(module.bp, url_prefix='/api')
