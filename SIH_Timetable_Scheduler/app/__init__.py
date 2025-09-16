# app/__init__.py
from flask import Flask
from app.routes import routes

def create_app():
    app = Flask(__name__)

    # ✅ Set a secret key (must be random and kept secret in production)
    app.secret_key = "supersecret123"  

    app.register_blueprint(routes)
    return app

#this is to test if git works fine or not
#changing form another laptop
#lol another change xd
