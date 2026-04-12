import streamlit as st
import pandas as pd
import io
import re
import requests
import numpy as np 
from bs4 import BeautifulSoup
from urllib.parse import urljoin

def get_pdfs_from_url(url):
    """
    Fetches PDF files from a given URL, maintaining the order of links found on the page.
    - If the URL is a direct link to a PDF, it downloads it.
    - If the URL is a webpage, it scrapes it for PDF links and downloads them in the order they appear.
    Returns a list of PDF files as in-memory BytesIO objects.
    """
    pdf_files = []
    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'}
        response = requests.get(url, headers=headers, timeout=20, stream=True)
        response.raise_for_status()
        content_type = response.headers.get('content-type', '').lower()

        # Case 1: Direct link to a PDF file
        if 'application/pdf' in content_type:
            st.info(f"Direct PDF link found. Downloading from {url}")
            pdf_files.append(io.BytesIO(response.content))
            return pdf_files

        # Case 2: It's an HTML webpage, so scrape for PDF links in order
        st.info(f"Webpage found. Scraping for PDF links at {url}")
        soup = BeautifulSoup(response.content, 'html.parser')
        
        pdf_links = [] 
        seen_links = set() 

        for a_tag in soup.find_all('a', href=True):
            href = a_tag['href']
            if href.lower().endswith('.pdf'):
                full_url = urljoin(url, href)
                if full_url not in seen_links:
                    seen_links.add(full_url)
                    pdf_links.append(full_url)
        
        if not pdf_links:
            st.warning("No PDF links were found on this webpage.")
            return []

        st.success(f"Found {len(pdf_links)} unique PDF link(s). Downloading in order...")
        
        link_progress = st.progress(0)
        for i, link in enumerate(pdf_links):
            try:
                pdf_response = requests.get(link, headers=headers, timeout=20)
                pdf_response.raise_for_status()
                pdf_files.append(io.BytesIO(pdf_response.content))
                st.write(f"  - Successfully downloaded: `{link.split('/')[-1]}`")
            except requests.exceptions.RequestException as e:
                st.error(f"Failed to download PDF from {link}: {e}")
            link_progress.progress((i + 1) / len(pdf_links))
        link_progress.empty()
        return pdf_files

    except requests.exceptions.RequestException as e:
        st.error(f"Failed to access the provided URL ({url}): {e}")
        return []

# --- NEW HELPER FUNCTION for GPH Averages ---
def process_placement_data(df):
    """
    Adds UG and PG average rows for Placement and Higher Studies %
    for each college in the GPH dataframe.
    """
    if 'CollegeName' not in df.columns or 'ProgramName' not in df.columns:
        return df # Can't process without these columns

    all_college_dfs = []
    
    # Iterate over each college, preserving order with sort=False
    for college_name, group in df.groupby('CollegeName', sort=False):
        # Separate UG, PG, and other programs
        ug_mask = group['ProgramName'].astype(str).str.startswith('UG')
        pg_mask = group['ProgramName'].astype(str).str.startswith('PG')
        
        ug_df = group[ug_mask].copy()
        pg_df = group[pg_mask].copy()
        other_df = group[~(ug_mask | pg_mask)].copy()
        
        new_rows = []

        # Function to create an average row
        def create_avg_row(data_df, level, college_name):
            if data_df.empty:
                return None
            
            # Calculate mean for Placement %
            place_pct = pd.to_numeric(data_df['Placement %'].str.replace('%', ''), errors='coerce').mean()
            # Calculate mean for Higher Studies %
            higher_pct = pd.to_numeric(data_df['Higher Studies %'].str.replace('%', ''), errors='coerce').mean()

            avg_row = {col: '-' for col in data_df.columns} # Initialize with dashes
            avg_row['CollegeName'] = college_name
            avg_row['ProgramName'] = f"{college_name}-{level}-avg"
            avg_row['Placement %'] = f"{place_pct:.0f}%" if pd.notna(place_pct) else "0%"
            avg_row['Higher Studies %'] = f"{higher_pct:.0f}%" if pd.notna(higher_pct) else "0%"
            
            # Set SNo to empty string or a marker
            if 'SNo' in avg_row:
                avg_row['SNo'] = '-'
                
            return pd.DataFrame([avg_row])

        # Create avg rows
        ug_avg_row = create_avg_row(ug_df, "UG", college_name)
        pg_avg_row = create_avg_row(pg_df, "PG", college_name)
        
        # Re-assemble the dataframe for this college
        # Order: UG programs, UG-avg row, PG programs, PG-avg row, Others
        assembled_df = pd.concat(
            [df for df in [ug_df, ug_avg_row, pg_df, pg_avg_row, other_df] if df is not None],
            ignore_index=True
        )
        all_college_dfs.append(assembled_df)

    if not all_college_dfs:
        return df # Return original if something went wrong
        
    # Combine all processed college dataframes back together
    final_processed_df = pd.concat(all_college_dfs, ignore_index=True)
    return final_processed_df

# --- NEW HELPER FUNCTION for GPHD Averages ---
def process_phd_data(df):
    """
    Adds an average row for Ph.D. graduated total
    for each college in the GPHD dataframe.
    """
    # FIX: The key column for the program name is 'ProgramName', not 'Name'
    key_col = 'ProgramName'
    
    # Check if the required columns exist
    if 'CollegeName' not in df.columns or key_col not in df.columns or 'Total' not in df.columns:
        st.warning(f"GPHD: Missing expected columns ('CollegeName', '{key_col}', 'Total'). Cannot calculate average.")
        return df

    all_college_dfs = []
    
    # Iterate over each college, preserving order with sort=False
    for college_name, group in df.groupby('CollegeName', sort=False):
        
        # Find the "Ph.D. Graduated - Total" row using the correct column name
        total_row = group[group[key_col] == 'Ph.D. Graduated - Total']
        
        if not total_row.empty:
            try:
                # Get the total value and calculate the average
                total_graduated = pd.to_numeric(total_row['Total'].iloc[0], errors='coerce')
                if pd.notna(total_graduated):
                    average_graduated = total_graduated / 3.0
                    
                    # Create the new average row
                    avg_row = {col: '-' for col in group.columns}
                    avg_row['CollegeName'] = college_name
                    avg_row[key_col] = f"{college_name}-average" # Use correct key col
                    avg_row['Total'] = f"{average_graduated:.2f}" # Format to 2 decimal places
                    
                    if 'SNo' in avg_row:
                        avg_row['SNo'] = '-'

                    avg_df = pd.DataFrame([avg_row])
                    
                    # Append the new average row to the group
                    assembled_df = pd.concat([group, avg_df], ignore_index=True)
                    all_college_dfs.append(assembled_df)
                else:
                    # Total was not numeric, just append the original group
                    all_college_dfs.append(group)
            except Exception as e:
                st.warning(f"GPHD: Error processing average for {college_name}: {e}")
                all_college_dfs.append(group) # Append original group on error
        else:
            # No "Total" row found, just append the original group
            all_college_dfs.append(group)

    if not all_college_dfs:
        return df # Return original if something went wrong
        
    # Combine all processed college dataframes back together
    final_processed_df = pd.concat(all_college_dfs, ignore_index=True)
    return final_processed_df

# --- NEW HELPER FUNCTION for Student Location Totals ---
def process_student_location_data(df):
    """
    Adds a total row for each college in the Student Location dataframe.
    Calculates sum of students and new percentages for the total row.
    """
    # FIX: Use the correct column names from student_location_tab.py
    required_cols = ['College Name', 'Program', 'Total Students', 'Outside State (Count & %)', 'Outside Country (Count & %)']
    if not all(col in df.columns for col in required_cols):
        st.warning(f"Student Location: Missing expected columns. Cannot calculate totals.")
        return df

    all_college_dfs = []

    # Regex to extract the first number (the count)
    count_regex = re.compile(r'^(\d+)') # Anchor to start of string

    # Iterate over each college, preserving order with sort=False
    for college_name, group in df.groupby('College Name', sort=False): # <-- FIX: Use 'College Name'
        try:
            # Extract raw counts and sum them
            total_students_sum = pd.to_numeric(group['Total Students'], errors='coerce').sum()
            
            # Extract count from 'Outside State (Count & %)'
            outside_state_counts = group['Outside State (Count & %)'].astype(str).str.extract(count_regex).astype(float).fillna(0)
            outside_state_sum = outside_state_counts[0].sum()

            # Extract count from 'Outside Country (Count & %)'
            outside_country_counts = group['Outside Country (Count & %)'].astype(str).str.extract(count_regex).astype(float).fillna(0)
            outside_country_sum = outside_country_counts[0].sum()

            if total_students_sum > 0:
                # Calculate new percentages
                outside_state_pct = (outside_state_sum / total_students_sum) * 100
                outside_country_pct = (outside_country_sum / total_students_sum) * 100
            else:
                outside_state_pct = 0
                outside_country_pct = 0

            # Create the new total row
            total_row = {col: '-' for col in group.columns}
            total_row['College Name'] = college_name # <-- FIX: Use 'College Name'
            total_row['Program'] = f"{college_name}-total" # Use 'Program' column
            total_row['Total Students'] = int(total_students_sum)
            total_row['Outside State (Count & %)'] = f"{int(outside_state_sum)} ({outside_state_pct:.2f}%)"
            total_row['Outside Country (Count & %)'] = f"{int(outside_country_sum)} ({outside_country_pct:.2f}%)"
            
            if 'S.No' in total_row:
                total_row['S.No'] = '-'

            total_df = pd.DataFrame([total_row])
            
            # Append the new total row to the group
            assembled_df = pd.concat([group, total_df], ignore_index=True)
            all_college_dfs.append(assembled_df)

        except Exception as e:
            st.warning(f"Student Location: Error processing totals for {college_name}: {e}")
            all_college_dfs.append(group) # Append original group on error

    if not all_college_dfs:
        return df # Return original if something went wrong
        
    # Combine all processed college dataframes back together
    final_processed_df = pd.concat(all_college_dfs, ignore_index=True)
    return final_processed_df


def college_specific_tab(master_extractors_list):
    """
    Streamlit UI to run all extractions from URL or upload and provide a
    single, consolidated Excel report with each extraction in a separate sheet.
    
    MODIFIED:
    - Drops 'CollegeCode' from 'StudentStrength (SS)' table before display/export.
    - Highlights total rows in 'StudentStrength (SS)' table with yellow.
    - Adds 'Expenditure per Student' column to 'Financial Resources (FRU)' table.
      (Calculated as Average Total Expenditure / Total Students, shown in Average row)
    - Highlights the new 'Expenditure per Student' column with yellow.
    - Drops 'College ID' from 'Financial Resources (FRU)' table before display/export.
    - NEW: Adds average rows for UG/PG in 'Placement & Higher (GPH)' and highlights them.
    - NEW: Drops 'CollegeCode' from 'Placement & Higher (GPH)' table before display/export.
    - NEW: Adds average row for '(GPHD) Ph.D. Graduated Data' and highlights it.
    - NEW: Drops 'CollegeCode' from '(GPHD) Ph.D. Graduated Data' table before display/export.
    - NEW: Adds total row for 'Student Location' and highlights it.
    - NEW: Drops 'College ID' from 'Student Location' table before display/export.
    """
    st.title("📄 Consolidated NIRF Data Report")
    st.info(
        "Enter a URL or upload NIRF PDFs to generate a consolidated report. "
        "All data tables will be extracted, combined, and displayed below. "
        "Download the complete dataset as a single Excel file."
    )

    with st.form(key="college_data_source_form"):
        url_input = st.text_input(
            "Enter a URL to a webpage or a direct PDF link:",
            placeholder="https://example.com/nirf-reports"
        )
        
        uploaded_files = st.file_uploader(
            "Or upload one or more NIRF PDF files here:",
            type="pdf",
            accept_multiple_files=True,
            key="consolidated_file_uploader"
        )
        
        submit_button = st.form_submit_button(label="🚀 Extract and Process Data", type="primary")

    if submit_button:
        pdf_files_to_process = []
        
        if url_input:
            with st.spinner("Fetching data from URL..."):
                pdf_files_to_process.extend(get_pdfs_from_url(url_input))
        
        if uploaded_files:
            pdf_files_to_process.extend(uploaded_files)

        if not pdf_files_to_process:
            st.error("No PDF files to process. Please provide a valid URL or upload files.")
            return

        all_results = {name: [] for name, _ in master_extractors_list}
        total_files = len(pdf_files_to_process)

        st.header(f"📊 Extracting Data from {total_files} PDF(s)...")

        progress_bar = st.progress(0, text="Starting extraction...")
        total_steps = total_files * len(master_extractors_list)
        current_step = 0

        for i, pdf_file in enumerate(pdf_files_to_process):
            for name, func in master_extractors_list:
                progress_text = f"Processing PDF {i+1}/{total_files} - Running '{name}'..."
                progress_bar.progress(current_step / total_steps, text=progress_text)
                try:
                    pdf_file.seek(0)
                    df = func(pdf_file)
                    if not df.empty:
                        all_results[name].append(df)
                except Exception as e:
                    st.error(f"Error running '{name}' on PDF {i+1}: {e}")
                current_step += 1
        progress_bar.empty()

        final_dfs = {}
        for name, df_list in all_results.items():
            if df_list:
                final_dfs[name] = pd.concat(df_list, ignore_index=True)

        # --- NEW: Calculate Expenditure per Student (Robust Version) ---
        if "Financial Resources (FRU)" in final_dfs and "StudentStrength (SS)" in final_dfs:
            try:
                fru_df = final_dfs["Financial Resources (FRU)"]
                ss_df = final_dfs["StudentStrength (SS)"]

                # Check for empty dataframes
                if fru_df.empty or ss_df.empty:
                    st.warning("Cannot calculate 'Expenditure per Student' because FRU or SS data is empty.")
                    if not fru_df.empty:
                         fru_df['Expenditure per Student'] = pd.NA
                         final_dfs["Financial Resources (FRU)"] = fru_df
                
                else: # Both dataframes have data, proceed with calculation
                    
                    # 1. Get total students per college (map)
                    total_students_df = ss_df[ss_df['ProgramName'].astype(str).str.contains(r'-total$', na=False)].copy()
                    if total_students_df.empty:
                        st.warning("No '...-total' rows found in StudentStrength data. Cannot calculate Expenditure per Student.")
                    total_students_df['TotalStudents'] = pd.to_numeric(total_students_df['TotalStudents'], errors='coerce')
                    student_map = total_students_df.groupby('CollegeName')['TotalStudents'].first()

                    # 2. Get average total expenditure per college (map)
                    # This now works because the **Average** row has a 'College Name'
                    avg_exp_df = fru_df[fru_df['Academic Year'] == '**Average**'].copy()
                    if avg_exp_df.empty:
                        st.warning("No '**Average**' rows found in Financial Resources data. Cannot calculate Expenditure per Student.")
                    avg_exp_df['Total Expenditure'] = pd.to_numeric(avg_exp_df['Total Expenditure'], errors='coerce')
                    avg_exp_map = avg_exp_df.groupby('College Name')['Total Expenditure'].first()

                    # 3. Calculate Expenditure per Student (as a map)
                    if student_map.empty or avg_exp_map.empty:
                        exp_per_student_map = pd.Series(dtype='float64') # Empty map
                    else:
                        # Align by college name (index of the maps)
                        avg_exp_s, student_s = avg_exp_map.align(student_map, join='left')
                        exp_per_student_map = (avg_exp_s / student_s).replace([np.inf, -np.inf, np.nan], 0)
                    
                    # 4. Initialize new column in fru_df with a placeholder
                    fru_df['Expenditure per Student'] = pd.NA

                    # 5. Map the calculated value *only* to the '**Average**' row for each college
                    if not exp_per_student_map.empty:
                        avg_indices = fru_df[fru_df['Academic Year'] == '**Average**'].index
                        # Map using the college name from the average row as the key
                        fru_df.loc[avg_indices, 'Expenditure per Student'] = fru_df.loc[avg_indices, 'College Name'].map(exp_per_student_map)
                    
                    # Convert column to numeric, errors='coerce' will handle pd.NA
                    fru_df['Expenditure per Student'] = pd.to_numeric(fru_df['Expenditure per Student'], errors='coerce')

                    # 6. Update the DataFrame in final_dfs
                    final_dfs["Financial Resources (FRU)"] = fru_df
            
            except Exception as e:
                st.error(f"Could not calculate 'Expenditure per Student' due to an unexpected error: {e}")
                # Ensure column exists even on error
                if "Financial Resources (FRU)" in final_dfs and 'Expenditure per Student' not in final_dfs["Financial Resources (FRU)"].columns:
                    final_dfs["Financial Resources (FRU)"]['Expenditure per Student'] = pd.NA
        
        # Ensure column exists if FRU exists but SS doesn't
        elif "Financial Resources (FRU)" in final_dfs and "Expenditure per Student" not in final_dfs["Financial Resources (FRU)"].columns:
             final_dfs["Financial Resources (FRU)"]['Expenditure per Student'] = pd.NA
        # --- NEW: Process Placement (GPH) data to add average rows ---
        if "Placement & Higher (GPH)" in final_dfs:
            try:
                final_dfs["Placement & Higher (GPH)"] = process_placement_data(final_dfs["Placement & Higher (GPH)"])
            except Exception as e:
                st.warning(f"Could not process GPH data to add averages: {e}")
        # --- NEW: Process (GPHD) Ph.D. Graduated Data to add average rows ---
        phd_sheet_name = " (GPHD) Ph.D. Graduated Data"
        if phd_sheet_name in final_dfs:
            try:
                final_dfs[phd_sheet_name] = process_phd_data(final_dfs[phd_sheet_name])
            except Exception as e:
                st.warning(f"Could not process GPHD data to add averages: {e}")
        
        # --- NEW: Process Student Location data to add total rows ---
        location_sheet_name = "Student Location"
        if location_sheet_name in final_dfs:
            try:
                final_dfs[location_sheet_name] = process_student_location_data(final_dfs[location_sheet_name])
            except Exception as e:
                st.warning(f"Could not process Student Location data to add totals: {e}")

        if not final_dfs:
            st.warning("⚠️ No data could be extracted from the provided sources.")
            return

        st.success("✅ Extraction complete! All data has been consolidated.")

        # --- Helper functions for styling and formatting ---
        def highlight_average_row(s):
            return ['background-color: #FFF4E5; font-weight: bold' if "**Average**" in str(v) else '' for v in s]
        
        # NEW helper function for SS total
        def highlight_ss_total_row(s):
            # Check if 'ProgramName' column exists
            if 'ProgramName' in s.index:
                is_total = "-total" in str(s['ProgramName'])
                return ['background-color: yellow' if is_total else '' for v in s]
            return ['' for v in s] # Return empty style if no ProgramName
        # --- NEW helper function for GPH averages ---
        def highlight_gph_avg_row(s):
            if 'ProgramName' in s.index:
                prog_name = str(s['ProgramName'])
                if prog_name.endswith("-UG-avg") or prog_name.endswith("-PG-avg"):
                    return ['background-color: yellow'] * len(s)
            return [''] * len(s)
        # --- NEW helper function for GPHD averages ---
        def highlight_gphd_avg_row(s):
            # FIX: Check the correct column 'ProgramName'
            if 'ProgramName' in s.index: 
                name = str(s['ProgramName'])
                if name.endswith("-average"):
                    return ['background-color: yellow'] * len(s)
            return [''] * len(s)
        
        # --- NEW helper function for Student Location totals ---
        def highlight_location_total_row(s):
            if 'Program' in s.index: # Use 'Program' column
                name = str(s['Program'])
                if name.endswith("-total"):
                    return ['background-color: yellow'] * len(s)
            return [''] * len(s)

        def format_crore(val):
            if pd.isna(val):
                return "0.0cr"
            # Ensure the value is numeric before formatting
            if isinstance(val, (int, float)):
                return f"{(val / 10000000):.1f}cr"
            return val # Return as is if not numeric
        
        # NEW helper function for formatting expenditure per student
        def format_exp_per_student(val):
            if pd.isna(val) or not isinstance(val, (int, float)) or val == 0:
                return "-" # Return '-' for blank/zero values
            # Format as a whole number with commas
            return f"{val:,.0f}"

        # --- Display logic ---
        for name, df in final_dfs.items():
            with st.expander(f"📋 Results: {name} ({len(df)} rows)", expanded=False):
                
                # Drop CollegeCode from SS table before display
                if name == "StudentStrength (SS)" and "CollegeCode" in df.columns:
                    display_df = df.drop(columns=["CollegeCode"])
                # NEW: Drop College ID from FRU table before display
                elif name == "Financial Resources (FRU)" and "College ID" in df.columns:
                    display_df = df.drop(columns=["College ID"])
                # --- NEW: Drop CollegeCode from GPH table before display ---
                elif name == "Placement & Higher (GPH)" and "CollegeCode" in df.columns:
                    display_df = df.drop(columns=["CollegeCode"])
                # --- NEW: Drop CollegeCode from GPHD table before display ---
                elif name == " (GPHD) Ph.D. Graduated Data" and "CollegeCode" in df.columns:
                    display_df = df.drop(columns=["CollegeCode"])
                # --- NEW: Drop College ID from Student Location table before display ---
                elif name == "Student Location" and "College ID" in df.columns:
                    display_df = df.drop(columns=["College ID"])
                else:
                    display_df = df.copy() # Use copy to avoid modifying original final_dfs entry

                expenditure_cols = ["Capital Expenditure", "Operational Expenditure", "Total Expenditure"]
                
                # Specific styling for StudentStrength
                if name == "StudentStrength (SS)":
                    st.dataframe(
                        display_df.style.apply(highlight_ss_total_row, axis=1), 
                        use_container_width=True
                    )
                
                # --- NEW: Specific styling for Placement (GPH) ---
                elif name == "Placement & Higher (GPH)":
                    st.dataframe(
                        display_df.style.apply(highlight_gph_avg_row, axis=1),
                        use_container_width=True
                    )
                
                # --- NEW: Specific styling for (GPHD) Ph.D. Graduated Data ---
                elif name == " (GPHD) Ph.D. Graduated Data":
                    st.dataframe(
                        display_df.style.apply(highlight_gphd_avg_row, axis=1),
                        use_container_width=True
                    )
                
                # --- NEW: Specific styling for Student Location ---
                elif name == "Student Location":
                    st.dataframe(
                        display_df.style.apply(highlight_location_total_row, axis=1),
                        use_container_width=True
                    )
                
                # Styling for Expenditure
                elif all(col in display_df.columns for col in expenditure_cols):
                    
                    # Define formatters
                    format_dict = {
                        "Capital Expenditure": format_crore,
                        "Operational Expenditure": format_crore,
                        "Total Expenditure": format_crore
                    }
                    
                    # Add new formatting if column exists
                    if "Expenditure per Student" in display_df.columns:
                        format_dict["Expenditure per Student"] = format_exp_per_student

                    # Apply average row highlight and number formatting
                    styled_df = display_df.style.apply(highlight_average_row, subset=["Academic Year"]) \
                                                .format(format_dict, na_rep="-") # Use na_rep for clarity
                    
                    # NEW: Add yellow highlight to the 'Expenditure per Student' column
                    if "Expenditure per Student" in display_df.columns:
                        styled_df = styled_df.applymap(
                            lambda x: 'background-color: yellow',
                            subset=['Expenditure per Student']
                        )

                    st.dataframe(styled_df, use_container_width=True)
                
                # Default display
                else:
                    st.dataframe(display_df, use_container_width=True)
        
        # --- Excel export logic ---
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
            for sheet_name, df in final_dfs.items():
                
                # --- MODIFICATION ---
                # We need the **Average** row for the FRU sheet, so we can't drop it early.
                # Instead, we'll copy the df and conditionally drop the average row for *other* sheets.
                
                df_to_excel = df.copy() # Start with a copy
                
                # Prepare data for Excel
                if "Academic Year" in df_to_excel.columns and "**Average**" in df_to_excel["Academic Year"].to_string() and sheet_name != "Financial Resources (FRU)":
                     # Drop average row for all sheets *except* FRU
                     df_to_excel = df_to_excel[df_to_excel["Academic Year"] != "**Average**"].copy()

                # NEW: Drop CollegeCode from SS table for Excel
                if sheet_name == "StudentStrength (SS)" and "CollegeCode" in df_to_excel.columns:
                    df_to_excel = df_to_excel.drop(columns=["CollegeCode"])
                # NEW: Drop College ID from FRU table for Excel
                elif sheet_name == "Financial Resources (FRU)" and "College ID" in df_to_excel.columns:
                    df_to_excel = df_to_excel.drop(columns=["College ID"])
                # --- NEW: Drop CollegeCode from GPH table for Excel ---
                elif sheet_name == "Placement & Higher (GPH)" and "CollegeCode" in df_to_excel.columns:
                    df_to_excel = df_to_excel.drop(columns=["CollegeCode"])
                # --- NEW: Drop CollegeCode from GPHD table for Excel ---
                elif sheet_name == " (GPHD) Ph.D. Graduated Data" and "CollegeCode" in df_to_excel.columns:
                    df_to_excel = df_to_excel.drop(columns=["CollegeCode"])
                # --- NEW: Drop College ID from Student Location table for Excel ---
                elif sheet_name == "Student Location" and "College ID" in df_to_excel.columns:
                    df_to_excel = df_to_excel.drop(columns=["College ID"])

                # MODIFICATION: Check for the expenditure table and apply formatting for Excel
                expenditure_cols = ["Capital Expenditure", "Operational Expenditure", "Total Expenditure"]
                if all(col in df_to_excel.columns for col in expenditure_cols):
                    # Apply the formatting directly to the dataframe columns.
                    # This changes the numbers to text strings for the Excel export.
                    for col in expenditure_cols:
                        df_to_excel[col] = df_to_excel[col].apply(format_crore)
                    
                    # NEW: Apply formatting for 'Expenditure per Student' column in Excel
                    if "Expenditure per Student" in df_to_excel.columns:
                        # Replace NaNs with '-' for Excel
                        df_to_excel["Expenditure per Student"] = df_to_excel["Expenditure per Student"].fillna("-")
                        # Apply formatting to non '-' values
                        df_to_excel["Expenditure per Student"] = df_to_excel["Expenditure per Student"].apply(
                            lambda x: format_exp_per_student(x) if isinstance(x, (int, float)) else x
                        )

                safe_sheet_name = re.sub(r'[\\/*?:"<>|]', "", sheet_name)[:31]
                df_to_excel.to_excel(writer, index=False, sheet_name=safe_sheet_name)
                
                # Get workbook and worksheet
                workbook = writer.book
                worksheet = writer.sheets[safe_sheet_name]
                yellow_format = workbook.add_format({'bg_color': '#FFFF00'}) # Yellow
                # NEW: Add a format for '-'
                dash_format = workbook.add_format({'bg_color': '#FFFF00', 'align': 'center'})
                # NEW: Add a format for the average row text
                avg_row_format = workbook.add_format({'bg_color': '#FFF4E5', 'bold': True})

                # NEW: Add yellow highlight for SS total row in Excel
                if sheet_name == "StudentStrength (SS)":
                    
                    # Find the 'ProgramName' column index
                    program_col_idx = -1
                    try:
                        program_col_idx = df_to_excel.columns.get_loc("ProgramName")
                    except KeyError:
                        st.warning(f"Could not find 'ProgramName' column in '{sheet_name}' for Excel formatting.")

                    if program_col_idx != -1:
                        # Apply conditional formatting
                        # Format rows where the ProgramName cell (e.g., C2) contains "-total"
                        # We apply it from row 1 (data starts) to len(df_to_excel)
                        # And from col 0 to len(df_to_excel.columns) - 1
                        worksheet.conditional_format(1, 0, len(df_to_excel), len(df_to_excel.columns) - 1, {
                            'type': 'formula',
                            'criteria': f'=ISNUMBER(SEARCH("-total", ${chr(ord("A") + program_col_idx)}2))',
                            'format': yellow_format
                        })
                
                # --- NEW: Add yellow highlight for GPH avg rows in Excel ---
                elif sheet_name == "Placement & Higher (GPH)":
                    program_col_idx = -1
                    try:
                        program_col_idx = df_to_excel.columns.get_loc("ProgramName")
                    except KeyError:
                        st.warning(f"Could not find 'ProgramName' column in '{sheet_name}' for Excel formatting.")

                    if program_col_idx != -1:
                        # Apply conditional formatting for rows ending in -UG-avg OR -PG-avg
                        worksheet.conditional_format(1, 0, len(df_to_excel), len(df_to_excel.columns) - 1, {
                            'type': 'formula',
                            'criteria': f'=OR(ISNUMBER(SEARCH("-UG-avg", ${chr(ord("A") + program_col_idx)}2)), ISNUMBER(SEARCH("-PG-avg", ${chr(ord("A") + program_col_idx)}2)))',
                            'format': yellow_format
                        })
                
                # --- NEW: Add yellow highlight for GPHD avg row in Excel ---
                elif sheet_name == " (GPHD) Ph.D. Graduated Data":
                    key_col_idx = -1
                    key_col_name = "ProgramName" # FIX: Was 'Name'
                    try:
                        key_col_idx = df_to_excel.columns.get_loc(key_col_name)
                    except KeyError:
                        st.warning(f"Could not find '{key_col_name}' column in '{sheet_name}' for Excel formatting.")

                    if key_col_idx != -1:
                        # Apply conditional formatting for rows ending in -average
                        worksheet.conditional_format(1, 0, len(df_to_excel), len(df_to_excel.columns) - 1, {
                            'type': 'formula',
                            'criteria': f'=ISNUMBER(SEARCH("-average", ${chr(ord("A") + key_col_idx)}2))',
                            'format': yellow_format
                        })
                
                # --- NEW: Add yellow highlight for Student Location total row in Excel ---
                elif sheet_name == "Student Location":
                    key_col_idx = -1
                    key_col_name = "Program" # Use 'Program' column
                    try:
                        key_col_idx = df_to_excel.columns.get_loc(key_col_name)
                    except KeyError:
                        st.warning(f"Could not find '{key_col_name}' column in '{sheet_name}' for Excel formatting.")

                    if key_col_idx != -1:
                        # Apply conditional formatting for rows ending in -total
                        worksheet.conditional_format(1, 0, len(df_to_excel), len(df_to_excel.columns) - 1, {
                            'type': 'formula',
                            'criteria': f'=ISNUMBER(SEARCH("-total", ${chr(ord("A") + key_col_idx)}2))',
                            'format': yellow_format
                        })
                
                # NEW: Add yellow highlight for FRU 'Expenditure per Student' column in Excel
                elif sheet_name == "Financial Resources (FRU)":
                    col_idx = -1
                    avg_col_idx = -1
                    try:
                        if "Expenditure per Student" in df_to_excel.columns:
                            col_idx = df_to_excel.columns.get_loc("Expenditure per Student")
                        if "Academic Year" in df_to_excel.columns:
                            avg_col_idx = df_to_excel.columns.get_loc("Academic Year")
                    except KeyError:
                        st.warning(f"Could not find required columns in '{sheet_name}' for Excel formatting.")
                    
                    if col_idx != -1:
                        # Apply format to the whole column (width=None for default)
                        worksheet.set_column(col_idx, col_idx, 20, yellow_format) # Set width to 20
                        
                        # Add a conditional format to center the '-'
                        worksheet.conditional_format(1, col_idx, len(df_to_excel), col_idx, {
                            'type': 'cell',
                            'criteria': '==',
                            'value': '"-"',
                            'format': dash_format
                        })
                    
                    if avg_col_idx != -1:
                        # Add conditional format for the **Average** row
                        worksheet.conditional_format(1, 0, len(df_to_excel), len(df_to_excel.columns) - 1, {
                            'type': 'formula',
                            'criteria': f'=ISNUMBER(SEARCH("**Average**", ${chr(ord("A") + avg_col_idx)}2))',
                            'format': avg_row_format
                        })
                        
                        # Re-apply yellow to the 'Expenditure per Student' column for the average row
                        # This overrides the avg_row_format for that specific cell
                        if col_idx != -1:
                            avg_yellow_format = workbook.add_format({'bg_color': '#FFFF00', 'bold': True})
                            worksheet.conditional_format(1, col_idx, len(df_to_excel), col_idx, {
                                'type': 'formula',
                                'criteria': f'=ISNUMBER(SEARCH("**Average**", ${chr(ord("A") + avg_col_idx)}2))',
                                'format': avg_yellow_format
                            })


        
        processed_data = output.getvalue()

        st.download_button(
            label="📥 Download Consolidated Report as Excel",
            data=processed_data,
            file_name="consolidated_nirf_report.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="download_consolidated_report",
            type="primary"
        )
