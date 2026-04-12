# phd_pursuing_tab.py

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
            first_page_text = pdf.pages[0].extract_text() or ""
            college_name, college_code = extract_college_info(first_page_text)

            full_time_students = {}
            part_time_students = {}
            years = []
            table_found = False

            for page in pdf.pages:
                if table_found: break
                tables = page.extract_tables()
                if not tables: continue

                for table in tables:
                    if not table or len(table) < 2: continue
                    
                    table_text = " ".join([" ".join(map(str, row)) for row in table])
                    if "Ph.D (Student pursuing doctoral program" not in table_text:
                        continue

                    header_row = []
                    for row in table:
                        if any(re.match(r'\d{4}-\d{2}', str(cell)) for cell in row):
                            header_row = [str(cell).replace('\n', ' ') for cell in row]
                            years = [h for h in header_row if re.match(r'\d{4}-\d{2}', h)]
                            break
                    
                    if not years: continue

                    for row in table:
                        row_title = str(row[0]).strip() if row and row[0] else ""
                        if "Full Time" in row_title:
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
                    
                    table_found = True
                    break
            
            if not table_found:
                return pd.DataFrame()

            output_data = []
            for year in years:
                ft_count = full_time_students.get(year, 0)
                pt_count = part_time_students.get(year, 0)
                output_data.append({
                    "CollegeName": college_name,
                    "CollegeCode": college_code,
                    "Academic Year": year,
                    "Full Time": ft_count,
                    "Part Time": pt_count,
                    "Total Students": ft_count + pt_count
                })
            return pd.DataFrame(output_data)

    except Exception:
        return pd.DataFrame()

def phd_pursuing_tab():
    """Streamlit UI for displaying Pursuing Ph.D. Student Data."""
    st.subheader("👨‍🔬 Ph.D. Pursuing Student Details")
    st.markdown("This tool extracts the total number of **Full-Time** and **Part-Time** Ph.D. students pursuing their doctoral program for each academic year.")
    
    uploaded_files = st.file_uploader(
        "Upload one or more NIRF PDFs",
        type=["pdf"],
        accept_multiple_files=True,
        key="phd_pursuing_uploader"
    )

    if uploaded_files:
        all_dfs = []
        with st.spinner("Extracting pursuing Ph.D. student data..."):
            for uploaded_file in uploaded_files:
                df = extract_phd_pursuing_data(uploaded_file)
                if not df.empty:
                    all_dfs.append(df)

        if all_dfs:
            st.success(f"✅ Extracted data from {len(all_dfs)} PDF(s)!")
            combined_df = pd.concat(all_dfs, ignore_index=True)
            st.dataframe(combined_df, use_container_width=True)

            output = io.BytesIO()
            with pd.ExcelWriter(output, engine='openpyxl') as writer:
                combined_df.to_excel(writer, index=False, sheet_name="PhD Pursuing Students")
            processed_data = output.getvalue()

            st.download_button(
                label="📥 Download Data as Excel",
                data=processed_data,
                file_name="phd_pursuing_student_data.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        else:
            st.warning("Could not find the 'Ph.D (Student pursuing doctoral program...)' table in the uploaded PDF(s).")