def register(app):
    from api.routes import access, auth, dashboard, defects, equipment, major, operations, proposals, scheduled
    for module in (auth, dashboard, scheduled, major, operations, proposals, defects, access, equipment):
        app.register_blueprint(module.bp, url_prefix='/api')
