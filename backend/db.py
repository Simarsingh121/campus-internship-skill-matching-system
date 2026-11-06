import mysql.connector
from mysql.connector import Error
from dotenv import load_dotenv
import os

# Load database settings from .env file
load_dotenv()

def get_db_connection():
    try:
        connection = mysql.connector.connect(
            host=os.getenv("DB_HOST"),
            user=os.getenv("DB_USER"),
            password=os.getenv("DB_PASSWORD"),
            database=os.getenv("DB_NAME"),
            port=int(os.getenv("DB_PORT", 3306))
        )

        if connection.is_connected():
            return connection

    except Error as e:
        print("Database connection error:", e)

    return None