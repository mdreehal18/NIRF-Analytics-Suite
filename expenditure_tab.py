import streamlit as st
import pdfplumber
import pandas as pd
import io
import re
import numpy as np

def extract_expenditure_data(pdf_file):
    """
    Extracts capital and operational expenditure data from a NIRF PDF.
    This robust version maintains context and remembers the last seen header
    to handle tables that are split across page breaks.
    Outputs raw numbers instead of formatted currency.
    
    MODIFIED: Now adds College Name and ID to the **Average** row.
    """
    try:
        with pdfplumber.open(pdf_file) as pdf:
            first_page_text = pdf.pages[0].extract_text() or ""
            name_match = re.search(r'Institute Name:\s*(.*?)\s*\[', first_page_text)
            id_match = re.search(r'\[(IR-[^\]]+)\]', first_page_text)
            college_name = name_match.group(1).strip() if name_match else "Unknown"
            college_id = id_match.group(1).strip() if id_match else "Unknown"

            capital_exp = {}
            operational_exp = {}
            
            capital_row_keys = ["Library", "New Equipment", "Engineering Workshops", "creation of Capital Assets"]
            operational_row_keys = ["Salaries", "Maintenance of Academic Infrastructure", "Seminars"]
            
            context = None
            remembered_header = None

            for page in pdf.pages:
                page_text = page.extract_text() or ""
                
                if "Capital expenditure" in page_text:
                    context = 'capital'
                if "Operational expenditure" in page_text:
                    context = 'operational'
                
                tables = page.find_tables()
                if not tables:
                    continue

                for table_obj in tables:
                    table = table_obj.extract()
                    if not table or len(table) < 1:
                        continue
                        
                    first_col_text = " ".join([str(row[0]) for row in table if row and row[0]])
                    is_capital = any(key.lower() in first_col_text.lower() for key in capital_row_keys)
                    is_operational = any(key.lower() in first_col_text.lower() for key in operational_row_keys)

                    table_type = None
                    if is_capital:
                        table_type = 'capital'
                    elif is_operational:
                        table_type = 'operational'
                    else:
                        table_type = context
                    
                    if not table_type:
                        continue

                    header = []
                    years = []
                    
                    for row in table:
                        if any(re.match(r'\d{4}-\d{2}', str(cell)) for cell in row if cell):
                            header = [str(cell).replace('\n', ' ') if cell else '' for cell in row]
                            years = [h for h in header if re.match(r'\d{4}-\d{2}', h)]
                            remembered_header = header
                            break
                    
                    if not header:
                        is_at_top = table_obj.bbox[1] < 100
                        if is_at_top and remembered_header:
                            header = remembered_header
                            years = [h for h in header if re.match(r'\d{4}-\d{2}', h)]

                    if not header or not years:
                        continue

                    target_dict = capital_exp if table_type == 'capital' else operational_exp
                    keys_to_check = capital_row_keys if table_type == 'capital' else operational_row_keys

                    for row in table:
                        if not row or not row[0]: continue
                        row_title = str(row[0]).replace('\n', ' ')
                        
                        if any(key.lower() in row_title.lower() for key in keys_to_check):
                            for year in years:
                                try:
                                    year_col_idx = header.index(year)
                                    if year_col_idx >= len(row) or not row[year_col_idx]: continue
                                    val_str = str(row[year_col_idx]).split('(')[0].strip()
                                    value = int(re.sub(r'[^\d]', '', val_str))
                                    target_dict[year] = target_dict.get(year, 0) + value
                                except (ValueError, IndexError):
                                    continue
            
            all_years = sorted(list(set(capital_exp.keys()) | set(operational_exp.keys())), reverse=True)
            if not all_years: return pd.DataFrame()

            rows = []
            for idx, year in enumerate(all_years, 1):
                cap = capital_exp.get(year, 0)
                op = operational_exp.get(year, 0)
                rows.append({
                    "S.No": idx, "College Name": college_name, "College ID": college_id,
                    "Academic Year": year, "Capital Expenditure": cap,
                    "Operational Expenditure": op, "Total Expenditure": cap + op
                })

            avg_cap = np.mean(list(capital_exp.values())) if capital_exp else 0
            avg_op = np.mean(list(operational_exp.values())) if operational_exp else 0
            rows.append({
                "S.No": "", 
                "College Name": college_name,  # <-- MODIFIED: Added college name
                "College ID": college_id,      # <-- MODIFIED: Added college ID
                "Academic Year": "**Average**",
                "Capital Expenditure": avg_cap,
                "Operational Expenditure": avg_op,
                "Total Expenditure": avg_cap + avg_op
            })

            df = pd.DataFrame(rows)
            # Ensure expenditure columns are numeric
            for col in ["Capital Expenditure", "Operational Expenditure", "Total Expenditure"]:
                 df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0)
            
            return df

    except Exception as e:
        st.error(f"An error occurred in expenditure extraction: {e}")
        return pd.DataFrame()

def expenditure_tab():
    st.subheader("🏛️ Financial Resources and their Utilisation (FRU): 30 marks")
    uploaded_pdfs = st.file_uploader("Upload one or more NIRF PDFs", type="pdf", accept_multiple_files=True, key="expenditure_uploader")

    if uploaded_pdfs:
        all_dfs = []
        with st.spinner("Extracting expenditure data from all files..."):
            for pdf in uploaded_pdfs:
                df = extract_expenditure_data(pdf)
                if not df.empty:
                    all_dfs.append(df)

        if all_dfs:
            combined_df = pd.concat(all_dfs, ignore_index=True)
            st.success(f"✅ Extracted data from {len(all_dfs)} PDF(s)!")

            def highlight_row(s):
                return ['background-color: #FFF4E5; font-weight: bold' if "**Average**" in str(v) else '' for v in s]

            # Helper function to format numbers into crores
            def format_crore(val):
                if pd.isna(val):
                    return "0.0cr"
                return f"{(val / 10000000):.1f}cr"

            # Apply styling and formatting for display
            styled_df = combined_df.style.apply(highlight_row, subset=["Academic Year"]).format({
                "Capital Expenditure": format_crore,
                "Operational Expenditure": format_crore,
                "Total Expenditure": format_crore
            })
            st.dataframe(styled_df, use_container_width=True)

            if not combined_df.empty:
                # Prepare data for Excel (just remove the average row)
                excel_df = combined_df[combined_df["Academic Year"] != "**Average**"].copy()

                towrite = io.BytesIO()
                try:
                    with pd.ExcelWriter(towrite, engine='xlsxwriter') as writer:
                        excel_df.to_excel(writer, index=False, sheet_name="Expenditure Data")
                    towrite.seek(0)

                    st.download_button(
                        label="📥 Download as Excel",
                        data=towrite,
                        file_name="nirf_expenditure_combined.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    )
                except Exception as e:
                    st.error(f"Error creating Excel file: {e}")
            else:
                st.warning("No valid data found to export.")
        else:
            st.warning("Could not extract expenditure data from the uploaded PDFs.")

