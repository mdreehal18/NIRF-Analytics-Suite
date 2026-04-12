"""
Cache Management Utilities

Provides utilities for managing database cache and optimizing query performance.
"""

import streamlit as st
import pandas as pd
from datetime import datetime, timedelta
from database import get_db_connection, get_database_stats


def get_cache_info(college_name=None, category=None):
    """Get detailed cache information."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        query = "SELECT college, category, year, created_at FROM nirf_data"
        params = []
        
        if college_name:
            query += " WHERE college = ?"
            params.append(college_name)
        
        if category:
            if college_name:
                query += " AND category = ?"
            else:
                query += " WHERE category = ?"
            params.append(category)
        
        cursor.execute(query + " ORDER BY created_at DESC", params)
        results = cursor.fetchall()
        conn.close()
        
        return results
    except Exception as e:
        print(f"Error getting cache info: {e}")
        return []


def is_cache_fresh(college, year, category, days=7):
    """Check if cache entry is fresh (not older than specified days)."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute("""
            SELECT created_at FROM nirf_data 
            WHERE college=? AND year=? AND category=?
        """, (college, year, category))
        
        result = cursor.fetchone()
        conn.close()
        
        if not result:
            return False
        
        created_at = datetime.fromisoformat(result[0])
        return datetime.now() - created_at < timedelta(days=days)
    
    except Exception as e:
        print(f"Error checking cache freshness: {e}")
        return False


def optimize_database():
    """Optimize database performance by running VACUUM and ANALYZE."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # VACUUM: Optimize file size
        cursor.execute("VACUUM")
        
        # ANALYZE: Update statistics for query optimizer
        cursor.execute("ANALYZE")
        
        conn.commit()
        conn.close()
        
        return True
    except Exception as e:
        print(f"Error optimizing database: {e}")
        return False


def get_cache_usage():
    """Get cache storage usage information."""
    try:
        import os
        db_path = "nirf_data.db"
        
        if os.path.exists(db_path):
            size_bytes = os.path.getsize(db_path)
            size_mb = size_bytes / (1024 * 1024)
            return size_mb
        
        return 0
    except Exception as e:
        print(f"Error getting cache usage: {e}")
        return 0


def display_cache_dashboard():
    """Display cache statistics dashboard in Streamlit."""
    st.subheader("📊 Cache Dashboard")
    
    stats = get_database_stats()
    
    # Metrics
    col1, col2, col3, col4 = st.columns(4)
    
    with col1:
        st.metric("Total Records", stats.get("total_records", 0))
    
    with col2:
        st.metric("Colleges Cached", stats.get("total_colleges", 0))
    
    with col3:
        st.metric("Categories", stats.get("total_categories", 0))
    
    with col4:
        cache_size = get_cache_usage()
        st.metric("Cache Size (MB)", f"{cache_size:.2f}")
    
    # Recent cache entries
    st.write("**Recent Cached Entries:**")
    recent_entries = get_cache_info()
    
    if recent_entries:
        cache_df = pd.DataFrame(
            recent_entries,
            columns=["College", "Category", "Year", "Created At"]
        )
        cache_df["Created At"] = pd.to_datetime(cache_df["Created At"]).dt.strftime("%Y-%m-%d %H:%M")
        st.dataframe(cache_df, use_container_width=True, hide_index=True)
    else:
        st.info("No cached entries yet")


def benchmark_query_performance():
    """Benchmark database query performance."""
    import time
    
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Test query performance
        start = time.time()
        cursor.execute("SELECT COUNT(*) FROM nirf_data")
        result = cursor.fetchone()
        elapsed = time.time() - start
        
        conn.close()
        
        return {
            "query": "SELECT COUNT(*) FROM nirf_data",
            "result": result[0],
            "time_ms": elapsed * 1000
        }
    except Exception as e:
        print(f"Error in benchmark: {e}")
        return None


@st.cache_data(ttl=3600)
def cached_get_database_stats():
    """Cached version of get_database_stats (1 hour TTL)."""
    return get_database_stats()


@st.cache_data(ttl=1800)
def cached_get_all_colleges():
    """Cached version of get_all_colleges (30 min TTL)."""
    from database import fetch_all_colleges
    return fetch_all_colleges()
