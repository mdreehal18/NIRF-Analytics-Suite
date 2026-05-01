import streamlit as st
import pdfplumber
import pandas as pd
import io
import re

def format_program_name(raw_name):
    """
    Standardizes program names from raw text like "UG [4 Years Program(s)]" to "UG-4".
    """
    prog_name_match = re.search(r"(UG|PG) \[\s?(\d+)", raw_name, re.I)
    if prog_name_match:
        prog_type, prog_years = prog_name_match.groups()
        return f"{prog_type.upper()}-{prog_years}"
    return raw_name.strip()

def extract_college_info(text):
    """Extracts college name and ID from text."""
    college_name_match = re.search(r"Institute Name:\s*(.*?)\s*\[", text)
    college_code_match = re.search(r"\[(IR-[^\]]+)\]", text)
    college_name = college_name_match.group(1).strip() if college_name_match else "Not Found"
    college_code = college_code_match.group(1).strip() if college_code_match else "Not Found"
    return college_name, college_code


def find_program_name_for_table(page, table_obj, previous_page_text=""):
    """Finds the program name associated with a table."""
    table_y_position = table_obj.bbox[1]
    text_above_table = page.crop((0, 0, page.width, table_y_position)).extract_text()
    
    if text_above_table:
        matches = re.findall(r"(UG \[\d+ Years? Program\(s\)\]|PG \[\d+ Years? Program\(s\)\])", text_above_table)
        if matches:
            return matches[-1]

    if table_y_position < 150 and previous_page_text:
        matches = re.findall(r"(UG \[\d+ Years? Program\(s\)\]|PG \[\d+ Years? Program\(s\)\])", previous_page_text)
        if matches:
            return matches[-1]
    
    return "Unknown Program"


def extract_admitted_students_data(pdf_file):
    """
    Extracts total admitted students (first year + lateral) for each program and graduation year.
    Logic is adapted from the university_exam_tab.py file.
    Returns a dictionary mapping (ProgramName, GraduationYear) -> TotalAdmitted.
    """
    admitted_map = {}
    try:
        with pdfplumber.open(pdf_file) as pdf:
            previous_page_text = ""
            for page in pdf.pages:
                table_objects = page.find_tables()
                if not table_objects:
                    previous_page_text = page.extract_text() or ""
                    continue

                for table_obj in table_objects:
                    table_data = table_obj.extract()
                    if not table_data or len(table_data) < 2: continue
                    
                    header_row = [str(cell).replace('\n', ' ') if cell else '' for cell in table_data[0]]

                    required_cols = ["No. of first year students admitted in the year", "No. of students graduating in minimum stipulated time"]
                    if not all(col in header_row for col in required_cols):
                        continue

                    program_header = find_program_name_for_table(page, table_obj, previous_page_text)
                    prog_name = format_program_name(program_header)
                    if not prog_name or prog_name == "Unknown Program": continue

                    try:
                        admitted_col = header_row.index("No. of first year students admitted in the year")
                        grad_year_col = header_row.index("Academic Year", admitted_col + 1)
                        lateral_entry_col = header_row.index("No. of students admitted through Lateral entry") if "No. of students admitted through Lateral entry" in header_row else -1
                    except ValueError:
                        continue

                    for row in table_data[1:]:
                        try:
                            grad_year = row[grad_year_col]
                            admitted = int(row[admitted_col].replace(',', ''))
                            lateral_admitted = 0
                            if lateral_entry_col != -1 and row[lateral_entry_col] and str(row[lateral_entry_col]).strip().isdigit():
                                lateral_admitted = int(str(row[lateral_entry_col]).replace(',', ''))
                            
                            total_admitted = admitted + lateral_admitted
                            admitted_map[(prog_name, grad_year)] = total_admitted
                        except (ValueError, IndexError, TypeError):
                            continue
                previous_page_text = page.extract_text() or ""
    except Exception as e:
        st.warning(f"Could not extract admitted students data for mapping: {e}") 

    return admitted_map


def extract_placement_data(pdf_file):
    """Extracts placement and higher studies data by finding and parsing specific tables."""
    all_placement_data = []
    
    try:
        with pdfplumber.open(pdf_file) as pdf:
            first_page_text = pdf.pages[0].extract_text() or ""
            college_name, college_code = extract_college_info(first_page_text)

            previous_page_text = ""
            for page in pdf.pages:
                table_objects = page.find_tables()
                if not table_objects:
                    previous_page_text = page.extract_text() or ""
                    continue

                for table_obj in table_objects:
                    table_data = table_obj.extract()
                    if not table_data or len(table_data) < 2:
                        continue
                    
                    header_row = [str(cell).replace('\n', ' ') if cell else '' for cell in table_data[0]]

                    required_cols = [
                        "No. of students graduating in minimum stipulated time",
                        "No. of students selected for Higher Studies"
                    ]
                    if not all(col in header_row for col in required_cols):
                        continue

                    program_header = find_program_name_for_table(page, table_obj, previous_page_text)
                    prog_name = format_program_name(program_header)
                    if not prog_name or prog_name == "Unknown Program":
                        continue
                    
                    try:
                        grad_year_col = header_row.index("Academic Year", 1)
                        graduated_col = header_row.index("No. of students graduating in minimum stipulated time")
                        placed_col = header_row.index("No. of students placed")
                        higher_studies_col = header_row.index("No. of students selected for Higher Studies")
                    except (ValueError, StopIteration):
                        continue

                    for row in table_data[1:]:
                        try:
                            grad_year = row[grad_year_col]
                            graduated = int(row[graduated_col].replace(',', ''))
                            placed = int(row[placed_col].replace(',', ''))
                            higher_studies = int(row[higher_studies_col].replace(',', ''))

                            placement_pct = f"{round((placed / graduated) * 100) if graduated > 0 else 0}%"
                            higher_pct = f"{round((higher_studies / graduated) * 100) if graduated > 0 else 0}%"

                            all_placement_data.append({
                                "CollegeName": college_name,
                                "CollegeCode": college_code,
                                "ProgramName": prog_name,
                                "GraduationYear": grad_year,
                                "Graduated": graduated,
                                "Placed": placed,
                                "Placement %": placement_pct,
                                "Higher Studies": higher_studies,
                                "Higher Studies %": higher_pct
                            })
                        except (ValueError, IndexError, TypeError):
                            continue
                
                previous_page_text = page.extract_text() or ""
        
        if not all_placement_data:
            return pd.DataFrame()

        df = pd.DataFrame(all_placement_data)
        df.insert(0, 'SNo', range(1, 1 + len(df)))
        return df

    except Exception as e:
        st.error(f"An error occurred during placement data extraction: {e}")
        return pd.DataFrame()

# --- NEW CONSOLIDATED FUNCTION ---
def extract_placement_and_admitted_data(pdf_file):
    """
    A consolidated extractor that gets placement data and merges TotalAdmitted data.
    This function is designed to be called by the college_specific_tab.
    """
    # Step 1: Get the mapping for Total Admitted students
    pdf_file.seek(0)
    admitted_students_map = extract_admitted_students_data(pdf_file)
    
    # Step 2: Get the main placement dataframe
    pdf_file.seek(0)
    df = extract_placement_data(pdf_file)

    # Step 3: If placement data was found, merge the admitted students data
    if not df.empty:
        # Map the TotalAdmitted data using the program and graduation year
        df['TotalAdmitted'] = df.apply(
            lambda row: admitted_students_map.get((row['ProgramName'], row['GraduationYear']), 0),
            axis=1
        )
        
        # Reorder columns to place TotalAdmitted right after GraduationYear
        try:
            grad_year_index = df.columns.get_loc('GraduationYear')
            cols = df.columns.tolist()
            # Move the new column to its correct position
            cols.insert(grad_year_index + 1, cols.pop(cols.index('TotalAdmitted')))
            df = df[cols]
        except KeyError:
            # Fallback in case 'GraduationYear' column isn't found
            pass
            
    return df

def placement_data_tab():
    """Streamlit UI for displaying Placement & Higher Studies Data."""
    st.subheader("🎯 Combined metric for Placement and Higher Studies (GPH): 40 marks")
    uploaded_files = st.file_uploader(
        "Upload one or more NIRF PDFs",
        type=["pdf"],
        accept_multiple_files=True,
        key="placement_data_uploader"
    )

    if uploaded_files:
        all_dfs = []
        with st.spinner("Extracting placement & higher studies data..."):
            for uploaded_file in uploaded_files:
                # Use the new consolidated function for simplicity
                df = extract_placement_and_admitted_data(uploaded_file)
                if not df.empty:
                    all_dfs.append(df)

        if all_dfs:
            final_df = pd.concat(all_dfs, ignore_index=True)
            final_df['SNo'] = range(1, 1 + len(final_df))
            st.success(f"✅ Extracted data from {len(all_dfs)} PDF(s)!")

            col1, col2, col3, col4 = st.columns(4)
            with col1:
                st.metric("Total Records", len(final_df))
            with col2:
                # Strip '%' and convert to numeric for averaging
                avg_place = pd.to_numeric(final_df['Placement %'].str.replace('%',''), errors='coerce').mean()
                st.metric("Avg Placement %", f"{round(avg_place)}%")
            with col3:
                avg_higher = pd.to_numeric(final_df['Higher Studies %'].str.replace('%',''), errors='coerce').mean()
                st.metric("Avg Higher Studies %", f"{round(avg_higher)}%")
            with col4:
                st.metric("Total Graduated", f"{final_df['Graduated'].sum():,}")

            st.dataframe(final_df, use_container_width=True, hide_index=True)

            output = io.BytesIO()
            with pd.ExcelWriter(output, engine='openpyxl') as writer:
                final_df.to_excel(writer, index=False, sheet_name="Placement Data")
            processed_data = output.getvalue()

            st.download_button(
                label="📥 Download as Excel",
                data=processed_data,
                file_name="placement_higher_studies_data.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )

            st.subheader("📈 Program-wise Summary")
            program_summary = final_df.groupby('ProgramName').agg({
                'TotalAdmitted': 'sum',
                'Graduated': 'sum',
                'Placed': 'sum',
                'Higher Studies': 'sum'
            }).reset_index()

            program_summary['Placement %'] = (
                (program_summary['Placed'] / program_summary['Graduated'] * 100)
                .fillna(0).round().astype(int).astype(str) + "%"
            )
            program_summary['Higher Studies %'] = (
                (program_summary['Higher Studies'] / program_summary['Graduated'] * 100)
                .fillna(0).round().astype(int).astype(str) + "%"
            )

            st.dataframe(program_summary, use_container_width=True, hide_index=True)
        else:
            st.warning("⚠️ No placement data could be extracted. Please check the uploaded PDFs.")