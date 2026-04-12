import streamlit as st
import pdfplumber
import pandas as pd
import io
import re

def extract_college_info(text):
    """Extracts college name and ID from text."""
    college_name_match = re.search(r"Institute Name:\s*(.*?)\s*\[", text)
    college_code_match = re.search(r"\[(IR-[^\]]+)\]", text)
    college_name = college_name_match.group(1).strip() if college_name_match else "Not Found"
    college_code = college_code_match.group(1).strip() if college_code_match else "Not Found"
    return college_name, college_code

def extract_phd_pursuing_data(pdf_file):
    """
    Extracts data on pursuing Ph.D. students by finding and parsing the
    'Ph.D (Student pursuing doctoral program...)' table.
    """
    try:
        with pdfplumber.open(pdf_file) as pdf:
            # Get College Info from the first page
            first_page_text = pdf.pages[0].extract_text()
            if not first_page_text: first_page_text = ""
            college_name, college_code = extract_college_info(first_page_text)

            full_time_students = {}
            part_time_students = {}
            years = []
            table_found = False

            # Find the specific table on any page
            for page in pdf.pages:
                if table_found:
                    break
                tables = page.extract_tables()
                if not tables: continue

                for table in tables:
                    if not table or len(table) < 2: continue

                    # 1. MODIFIED: Look for the new target table identifier
                    table_text = " ".join([" ".join(map(str, row)) for row in table])
                    if "Ph.D (Student pursuing doctoral program" not in table_text:
                        continue

                    # Find the header row with academic years
                    header_row = []
                    for row in table:
                        # Find a row that contains cells matching the year format 'YYYY-YY'
                        if any(re.match(r'\d{4}-\d{2}', str(cell)) for cell in row):
                            header_row = [str(cell).replace('\n', ' ') for cell in row]
                            years = [h for h in header_row if re.match(r'\d{4}-\d{2}', h)]
                            break

                    if not years: continue

                    # Extract data for "Full Time" and "Part Time" rows
                    for row in table:
                        row_title = str(row[0]).strip() if row and row[0] else ""
                        if "Full Time" in row_title:
                            # The data columns start after the title column
                            data_values = row[1:]
                            for i, year in enumerate(years):
                                try:
                                    full_time_students[year] = int(data_values[i])
                                except (ValueError, IndexError, TypeError):
                                    full_time_students[year] = 0
                        elif "Part Time" in row_title:
                            data_values = row[1:]
                            for i, year in enumerate(years):
                                try:
                                    part_time_students[year] = int(data_values[i])
                                except (ValueError, IndexError, TypeError):
                                    part_time_students[year] = 0

                    table_found = True # Mark as found and exit loops
                    break

            if not table_found:
                st.warning(f"Could not find the pursuing Ph.D. students table in {pdf_file.name}.")
                return pd.DataFrame()

            # 2. NEW: Structure the extracted data into a DataFrame
            output_data = []
            for year in years:
                ft_count = full_time_students.get(year, 0)
                pt_count = part_time_students.get(year, 0)
                total = ft_count + pt_count
                output_data.append({
                    "CollegeName": college_name,
                    "CollegeCode": college_code,
                    "Academic Year": year,
                    "Full Time": ft_count,
                    "Part Time": pt_count,
                    "Total Students": total
                })

            return pd.DataFrame(output_data)

    except Exception as e:
        st.error(f"An error occurred while processing {pdf_file.name}: {e}")
        return pd.DataFrame()