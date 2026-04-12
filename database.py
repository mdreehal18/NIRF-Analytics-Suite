import sqlite3
import pandas as pd
from io import StringIO

DB_NAME = "nirf_data.db"

def get_db_connection():
    """Get a database connection with optimized settings."""
    conn = sqlite3.connect(DB_NAME)
    conn.execute("PRAGMA journal_mode=WAL")  # Write-Ahead Logging for better concurrency
    conn.execute("PRAGMA synchronous=NORMAL")  # Balance safety and speed
    conn.execute("PRAGMA cache_size=10000")  # Larger cache
    return conn


def init_db():
    """Initialize the database with proper schema and indexes."""
    conn = get_db_connection()
    cursor = conn.cursor()

    # Create main table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS nirf_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            college TEXT NOT NULL,
            year TEXT NOT NULL,
            category TEXT NOT NULL,
            data TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(college, year, category)
        )
    """)

    # Create indexes for faster queries
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_college_year_category 
        ON nirf_data(college, year, category)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_college 
        ON nirf_data(college)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_year 
        ON nirf_data(year)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_category 
        ON nirf_data(category)
    """)

    conn.commit()
    conn.close()


def save_to_db(college, year, category, df):
    """Save dataframe to database (insert or replace)."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        json_data = df.to_json()

        cursor.execute("""
            INSERT OR REPLACE INTO nirf_data (college, year, category, data)
            VALUES (?, ?, ?, ?)
        """, (college, year, category, json_data))

        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Error saving to database: {e}")
        return False


def fetch_from_db(college, year, category):
    """Fetch dataframe from database."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT data FROM nirf_data
            WHERE college=? AND year=? AND category=?
        """, (college, year, category))

        result = cursor.fetchone()
        conn.close()

        if result:
            return pd.read_json(StringIO(result[0]))

        return None
    except Exception as e:
        print(f"Error fetching from database: {e}")
        return None


def fetch_multiple_from_db(college, year, categories):
    """Fetch multiple categories for a given college and year in one query.

    Returns a dict mapping category -> DataFrame (or None if not found).
    """
    try:
        if not categories:
            return {}

        conn = get_db_connection()
        cursor = conn.cursor()

        # Build placeholders for IN clause
        placeholders = ",".join(["?" for _ in categories])
        query = f"SELECT category, data FROM nirf_data WHERE college=? AND year=? AND category IN ({placeholders})"
        params = [college, year] + list(categories)

        cursor.execute(query, params)
        rows = cursor.fetchall()
        conn.close()

        result = {cat: None for cat in categories}
        for cat, json_data in rows:
            try:
                result[cat] = pd.read_json(StringIO(json_data))
            except Exception:
                result[cat] = None

        return result
    except Exception as e:
        print(f"Error fetching multiple from database: {e}")
        return {cat: None for cat in categories}


def fetch_all_for_college(college):
    """Fetch all data for a specific college."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT category, year, data FROM nirf_data
            WHERE college=?
            ORDER BY year DESC
        """, (college,))

        results = cursor.fetchall()
        conn.close()

        result_dict = {}
        for category, year, json_data in results:
            if category not in result_dict:
                result_dict[category] = {}
            result_dict[category][year] = pd.read_json(StringIO(json_data))

        return result_dict
    except Exception as e:
        print(f"Error fetching all for college: {e}")
        return {}


def fetch_all_colleges():
    """Get list of all colleges in database."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT DISTINCT college FROM nirf_data
            ORDER BY college
        """)

        results = cursor.fetchall()
        conn.close()

        return [row[0] for row in results]
    except Exception as e:
        print(f"Error fetching colleges: {e}")
        return []


def clear_database():
    """Clear all data from the database."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM nirf_data")
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Error clearing database: {e}")
        return False


def get_database_stats():
    """Get database statistics."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM nirf_data")
        total_records = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(DISTINCT college) FROM nirf_data")
        total_colleges = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(DISTINCT category) FROM nirf_data")
        total_categories = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(DISTINCT year) FROM nirf_data")
        total_years = cursor.fetchone()[0]

        conn.close()

        return {
            "total_records": total_records,
            "total_colleges": total_colleges,
            "total_categories": total_categories,
            "total_years": total_years
        }
    except Exception as e:
        print(f"Error getting database stats: {e}")
        return {}
