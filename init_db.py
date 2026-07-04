# init_db.py - standalone database initializer
import os
import sys
from app import app, db, seed_lawyers

def init_database():
    with app.app_context():
        print("Creating database tables...")
        db.create_all()
        print("Seeding lawyers...")
        seed_lawyers()
        print("Database initialization complete!")

if __name__ == '__main__':
    init_database()