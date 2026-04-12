"""
Database Check Wrapper Module

Optimized version:
- No cache spam messages
- Silent DB usage
- Proper fallback extraction
- Clean progress handling
"""

import streamlit as st
import pdfplumber
import pandas as pd
import re
from database import init_db, save_to_db, fetch_from_db, fetch_multiple_from_db


# ---------------------------------------------------
# METADATA EXTRACTION (FAST)
# ---------------------------------------------------

def extract_pdf_metadata(pdf_file):

    metadata = {
        "college_name": "Unknown",
        "college_code": "Unknown",
        "years": []
    }

    try:
        pdf_file.seek(0)

        with pdfplumber.open(pdf_file) as pdf:
            if not pdf.pages:
                return metadata

            first_page_text = pdf.pages[0].extract_text() or ""

            # College code
            college_code_match = re.search(r'\[(IR-[^\]]+)\]', first_page_text)
            if college_code_match:
                metadata["college_code"] = college_code_match.group(1).strip()

            # College name
            college_name_match = re.search(
                r'Institute Name:\s*([^\[]+?)\s*\[',
                first_page_text
            )
            if college_name_match:
                metadata["college_name"] = re.sub(
                    r'\s+', ' ',
                    college_name_match.group(1).strip()
                )

            # Year detection (first 3 pages only)
            year_pattern = re.compile(r'\d{4}-\d{2}')
            years_found = set()

            for page in pdf.pages[:3]:
                text = page.extract_text() or ""
                years_found.update(year_pattern.findall(text))

            if years_found:
                metadata["years"] = sorted(years_found, reverse=True)
            else:
                metadata["years"] = ["2023-24"]

    except Exception:
        pass

    return metadata


# ---------------------------------------------------
# CACHE + EXTRACTION WRAPPER
# ---------------------------------------------------

def extract_with_db_check(pdf_file, category, extraction_func):

    try:
        pdf_file.seek(0)
        metadata = extract_pdf_metadata(pdf_file)

        college = metadata["college_name"] or "Unknown"
        year = metadata["years"][0] if metadata["years"] else "2023-24"

        # --- CHECK CACHE ---
        cached_df = fetch_from_db(college, year, category)

        if cached_df is not None and not cached_df.empty:
            return cached_df, True

        # --- NOT IN CACHE → EXTRACT ---
        pdf_file.seek(0)
        df = extraction_func(pdf_file)

        if df is not None and not df.empty:
            try:
                save_to_db(college, year, category, df)
            except Exception:
                pass

        return df, False

    except Exception:
        pdf_file.seek(0)
        return extraction_func(pdf_file), False


# ---------------------------------------------------
# RUN ALL EXTRACTIONS
# ---------------------------------------------------

def run_extractions_with_db_check(pdf_files, extractors_list):

    init_db()

    if not pdf_files:
        return {}

    all_results = {name: [] for name, _ in extractors_list}

    total_steps = len(pdf_files) * len(extractors_list)
    current_step = 0

    progress_bar = st.progress(0)

    # Process each PDF, but extract metadata once per PDF and batch DB checks
    for pdf_file in pdf_files:
        # Extract metadata once
        try:
            pdf_file.seek(0)
            metadata = extract_pdf_metadata(pdf_file)
        except Exception:
            metadata = {"college_name": "Unknown", "years": ["2023-24"]}

        college = metadata.get("college_name", "Unknown") or "Unknown"
        year = metadata.get("years", ["2023-24"])[0]

        # Prepare list of categories to check
        categories = [name for name, _ in extractors_list]

        # Batch fetch cached entries for this college/year
        try:
            cached_map = fetch_multiple_from_db(college, year, categories)
        except Exception:
            cached_map = {cat: None for cat in categories}

        for name, func in extractors_list:
            current_step += 1
            progress_bar.progress(min(current_step / total_steps, 1.0))

            try:
                # If cached, use it directly
                cached_df = cached_map.get(name)
                if cached_df is not None and not cached_df.empty:
                    all_results[name].append(cached_df)
                    continue

                # Not cached: perform extraction once
                pdf_file.seek(0)
                df = func(pdf_file)

                if df is not None and not df.empty:
                    all_results[name].append(df)
                    # Save to DB asynchronously (best-effort)
                    try:
                        save_to_db(college, year, name, df)
                    except Exception:
                        pass

            except Exception:
                # Ignore extractor errors and continue
                continue

    progress_bar.empty()

    return all_results