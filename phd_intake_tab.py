# phd_intake_tab.py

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

def extract_phd_intake_data(pdf_file):
    """
    Extracts the number of students admitted to the Ph.D. program each year.
    """
    try:
        with pdfplumber.open(pdf_file) as pdf:
            first_page_text = pdf.pages[0].extract_text() or ""
            college_name, college_code = extract_college_info(first_page_text)
            
            intake_data = []
            table_found = False

            for page in pdf.pages:
                if table_found:
                    break
                tables = page.extract_tables()
                if not tables:
                    continue

                for table in tables:
                    # Check for the specific header of the intake table
                    if table and "No. of students admitted in Ph.D. program" in str(table[0]):
                        # The data is usually in the second row onwards
                        for row in table[1:]:
                            if len(row) >= 2 and row[0] and row[1]:
                                year = row[0]
                                try:
                                    intake = int(row[1])
                                    intake_data.append({
                                        "CollegeName": college_name,
                                        "CollegeCode": college_code,
                                        "Academic Year": year,
                                        "Ph.D. Intake": intake
                                    })
                                except (ValueError, TypeError):
                                    continue # Skip row if intake is not a valid number
                        table_found = True
                        break
            
            return pd.DataFrame(intake_data)
    except Exception:
        return pd.DataFrame()

# This is the missing function that your app.py needs
def phd_intake_tab():
    """Streamlit UI for displaying Ph.D. Student Intake Data."""
    st.subheader("📊 Ph.D. Student Intake")
    st.markdown("This tool extracts the number of students admitted to the Ph.D. program each year from NIRF PDFs.")

    uploaded_files = st.file_uploader(
        "Upload one or more NIRF PDFs",
        type=["pdf"],
        accept_multiple_files=True,
        key="phd_intake_uploader"
    )

    if uploaded_files:
        all_dfs = []
        with st.spinner("Extracting Ph.D. intake data..."):
            for uploaded_file in uploaded_files:
                df = extract_phd_intake_data(uploaded_file)
                if not df.empty:
                    all_dfs.append(df)

        if all_dfs:
            st.success(f"✅ Extracted data from {len(all_dfs)} PDF(s)!")
            combined_df = pd.concat(all_dfs, ignore_index=True)
            st.dataframe(combined_df, use_container_width=True)

            output = io.BytesIO()
            with pd.ExcelWriter(output, engine='openpyxl') as writer:
                combined_df.to_excel(writer, index=False, sheet_name="PhD Intake Data")
            processed_data = output.getvalue()

            st.download_button(
                label="📥 Download Intake Data as Excel",
                data=processed_data,
                file_name="phd_intake_data.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        else:
            st.warning("Could not extract Ph.D. student intake data from the uploaded PDF(s).")