import streamlit as st
import pdfplumber
import pandas as pd
import io
import re
from collections import defaultdict


def extract_project_funding_data(pdf_file):
    """
    Extracts and combines sponsored research and consultancy project data from a NIRF PDF.
    """
    try:
        with pdfplumber.open(pdf_file) as pdf:
            first_page_text = pdf.pages[0].extract_text() or ""
            college_name_match = re.search(r"Institute Name:\s*(.*?)\s*\[", first_page_text)
            college_id_match   = re.search(r"\[(IR-[A-Z]-[A-Z]-\d+)\]", first_page_text)
            college_name = college_name_match.group(1).strip() if college_name_match else "Unknown"
            college_id   = college_id_match.group(1).strip()   if college_id_match   else "Unknown"

            sponsored_data   = defaultdict(dict)
            consultancy_data = defaultdict(dict)

            def process_vertical_table(table, data_dict,
                                        project_key, amount_key,
                                        agencies_key=None, clients_key=None):
                """
                Parse a vertical NIRF funding table where:
                  row 0  : ["Financial Year", "2023-24", "2022-23", ...]
                  row 1+ : [metric_label, val1, val2, ...]
                """
                if not table or len(table) < 2:
                    return

                # Row 0 gives the financial years (skip first cell = "Financial Year")
                years = []
                for cell in table[0][1:]:
                    val = str(cell).strip() if cell else ""
                    if val:
                        years.append(val)

                if not years:
                    return

                for row in table[1:]:
                    if not row or not row[0]:
                        continue

                    metric_name  = str(row[0]).replace('\n', ' ').strip()
                    metric_upper = metric_name.upper()

                    # Collect raw cell values for the year columns
                    raw_values = []
                    for cell in row[1: len(years) + 1]:
                        raw_values.append(str(cell).strip() if cell else "")

                    # Determine which key this row maps to
                    if 'AMOUNT IN RUPEES' in metric_upper:
                        target_key = amount_key
                    elif 'PROJECT' in metric_upper and project_key:
                        target_key = project_key
                    elif agencies_key and 'AGENC' in metric_upper:
                        target_key = agencies_key
                    elif clients_key and 'CLIENT' in metric_upper:
                        target_key = clients_key
                    else:
                        # Skip rows we don't care about (e.g. "Amount Received in Words")
                        continue

                    # Store value for each year
                    for i, year in enumerate(years):
                        if i >= len(raw_values):
                            break
                        raw = raw_values[i].replace(',', '').strip()
                        if not raw:
                            continue
                        try:
                            data_dict[year][target_key] = int(float(raw))
                        except (ValueError, TypeError):
                            pass  # non-numeric cell (e.g. words row) — skip silently

            # ── Scan every page for the two tables ──────────────────────────
            for page in pdf.pages:
                tables = page.extract_tables()
                if not tables:
                    continue

                for table in tables:
                    if not table:
                        continue

                    # Build text from the first column to identify table type
                    first_col_text = " ".join(
                        str(row[0]) for row in table if row and row[0]
                    ).upper()

                    is_sponsored   = ('SPONSORED' in first_col_text
                                      and 'CONSULTANCY' not in first_col_text)
                    is_consultancy = 'CONSULTANCY' in first_col_text

                    if is_sponsored:
                        process_vertical_table(
                            table, sponsored_data,
                            project_key='sponsored_projects',
                            amount_key='sponsored_amount',
                            agencies_key='funding_agencies'
                        )
                    elif is_consultancy:
                        process_vertical_table(
                            table, consultancy_data,
                            project_key='consultancy_projects',
                            amount_key='consultancy_amount',
                            clients_key='client_orgs'
                        )

            # ── Combine into a single DataFrame ─────────────────────────────
            all_years = sorted(
                set(sponsored_data.keys()) | set(consultancy_data.keys()),
                reverse=True
            )

            if not all_years:
                return pd.DataFrame()

            combined_data = []
            for s_no, year in enumerate(all_years, start=1):
                s_projects   = sponsored_data[year].get('sponsored_projects', 0)
                s_amount     = sponsored_data[year].get('sponsored_amount', 0)
                funding_agcs = sponsored_data[year].get('funding_agencies', 0)
                c_projects   = consultancy_data[year].get('consultancy_projects', 0)
                c_amount     = consultancy_data[year].get('consultancy_amount', 0)
                client_orgs  = consultancy_data[year].get('client_orgs', 0)
                total_amount = s_amount + c_amount

                combined_data.append({
                    "S.No":                                  s_no,
                    "College Name":                          college_name,
                    "College ID":                            college_id,
                    "Financial Year":                        year,
                    "Total no. of Sponsored research Projects": s_projects,
                    "No. of Funding Agencies":               funding_agcs,
                    "Total Amount Received (Sponsored)":     s_amount,
                    "Total no. of Consultancy Projects":     c_projects,
                    "No. of Client Organisations":           client_orgs,
                    "Total Amount Received (Consultancy)":   c_amount,
                    "Total Amount":                          total_amount,
                })

            return pd.DataFrame(combined_data)

    except Exception as e:
        st.error(f"An error occurred while processing the PDF: {e}")
        return pd.DataFrame()


def project_funding_tab():
    """Streamlit UI for project funding extraction."""
    st.subheader("💰 Footprint of Projects and Professional Practice (FPPP): 10 marks")

    uploaded_pdfs = st.file_uploader(
        "Upload NIRF PDFs for Project Funding Analysis",
        type="pdf",
        accept_multiple_files=True,
        key="project_funding_uploader"
    )

    if not uploaded_pdfs:
        return

    all_data = []
    with st.spinner("Extracting project funding data from PDF(s)..."):
        for pdf_file in uploaded_pdfs:
            pdf_file.seek(0)
            df = extract_project_funding_data(pdf_file)
            if not df.empty:
                all_data.append(df)

    if not all_data:
        st.warning("⚠️ Could not find or extract project funding data from the uploaded PDF(s).")
        return

    final_df = pd.concat(all_data, ignore_index=True)
    final_df['S.No'] = range(1, 1 + len(final_df))
    st.success("✅ Data extracted successfully!")
    st.dataframe(final_df, use_container_width=True, hide_index=True)

    towrite = io.BytesIO()
    with pd.ExcelWriter(towrite, engine='xlsxwriter') as writer:
        final_df.to_excel(writer, index=False, sheet_name="Project Funding")
    towrite.seek(0)

    st.download_button(
        label="📥 Download as Excel",
        data=towrite,
        file_name="project_funding_extracted.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )