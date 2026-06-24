import streamlit as st
import pandas as pd
import io
import re

# --- Import your page/tab functions ---
from homepage import homepage
from college_specific_tab import college_specific_tab
from full_report_tab import full_report_tab
from program_average_tab import program_average_tab
from expenditure_tab import expenditure_tab, extract_expenditure_data
from student_ratio_tab import student_ratio_tab, extract_student_ratio_data
from student_location_tab import student_location_tab, extract_student_location_data
from student_support_tab import student_support_tab, extract_student_support_data
from project_funding_tab import project_funding_tab, extract_project_funding_data
from university_exam_tab import university_exam_tab, extract_university_exam_data
from median_salary_tab import median_salary_tab, extract_median_salary_data
from phd_data_tab import phd_data_tab, extract_phd_graduated_data
from placement_data_tab import placement_data_tab, extract_placement_and_admitted_data
from phd_intake_tab import phd_intake_tab, extract_phd_intake_data
from score_calculator_tab import score_calculator_tab
from cv_test_tab import cv_test_tab
from comparison_tab import comparison_tab
from benchmarking_tab import benchmarking_tab

st.set_page_config(
    page_title="NIRF Intelligence Platform",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ─────────────────────────────────────────────────────────────
#  GLOBAL CSS — Professional navy/blue enterprise theme
# ─────────────────────────────────────────────────────────────
st.markdown("""
<style>
/* ── Google Font ── */
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');

html, body, [class*="css"] {
    font-family: 'Inter', sans-serif !important;
}

/* ══════════════════════════════════════════
   SIDEBAR
══════════════════════════════════════════ */
[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #0d1b2a 0%, #1a2e45 100%) !important;
    border-right: 1px solid #1e3a5f !important;
}
[data-testid="stSidebar"] > div:first-child {
    padding-top: 0 !important;
}

/* Brand header */
.sb-brand {
    background: linear-gradient(135deg, #1d4ed8 0%, #1e40af 100%);
    padding: 20px 18px 16px;
    margin-bottom: 8px;
}
.sb-brand-title {
    font-size: 15px;
    font-weight: 700;
    color: #ffffff;
    letter-spacing: 0.3px;
    margin: 0;
}
.sb-brand-sub {
    font-size: 10.5px;
    color: #93c5fd;
    margin: 3px 0 0;
    font-weight: 400;
}

/* Section labels */
.sb-label {
    font-size: 9.5px;
    font-weight: 700;
    letter-spacing: 1.4px;
    text-transform: uppercase;
    color: #5b8ab0 !important;
    padding: 14px 18px 5px;
    display: block;
}

/* Hide Streamlit's auto widget label (the "main_nav" text) */
[data-testid="stSidebar"] .stRadio > div:first-child > label {
    display: none !important;
    height: 0 !important;
    margin: 0 !important;
    padding: 0 !important;
}
[data-testid="stSidebar"] .stRadio > label {
    display: none !important;
}
[data-testid="stSidebar"] .stRadio div[role="radiogroup"] {
    gap: 2px !important;
    display: flex !important;
    flex-direction: column !important;
    padding: 0 8px !important;
}
[data-testid="stSidebar"] .stRadio label {
    padding: 9px 14px !important;
    border-radius: 8px !important;
    font-size: 13.5px !important;
    font-weight: 500 !important;
    color: #ffffff !important;
    cursor: pointer !important;
    transition: background 0.15s ease, color 0.15s ease !important;
    margin: 0 !important;
    display: flex !important;
    align-items: center !important;
    gap: 0 !important;
    border: 1px solid transparent !important;
    min-height: 38px !important;
}
[data-testid="stSidebar"] .stRadio label:hover {
    background: rgba(255,255,255,0.1) !important;
    color: #ffffff !important;
    border-color: rgba(255,255,255,0.08) !important;
}
/* ── Active/selected item ── */
[data-testid="stSidebar"] .stRadio label:has(input:checked) {
    background: rgba(29,78,216,0.40);
    color: #ffffff !important;
    border-color: rgba(59,130,246,0.5) !important;
    font-weight: 600 !important;
}
/* ── Hide ONLY the radio circle dot (the first child div holding the SVG) ── */
[data-testid="stSidebar"] .stRadio label > div:first-of-type {
    display: none !important;
}
/* ── CRITICAL: force the text markdown container to be visible ── */
[data-testid="stSidebar"] .stRadio div[data-testid="stMarkdownContainer"] {
    display: block !important;
    visibility: visible !important;
    opacity: 1 !important;
    flex: 1 !important;
    pointer-events: none !important;
}
[data-testid="stSidebar"] .stRadio div[data-testid="stMarkdownContainer"] p,
[data-testid="stSidebar"] .stRadio div[data-testid="stMarkdownContainer"] span {
    color: #ffffff !important;
    font-size: 13.5px !important;
    font-weight: inherit !important;
    margin: 0 !important;
    line-height: 1.4 !important;
    white-space: nowrap !important;
    opacity: 1 !important;
    visibility: visible !important;
}

/* Analytics selectbox */
[data-testid="stSidebar"] .stSelectbox label {
    color: #9cb3cc !important;
    font-size: 11px !important;
    font-weight: 600 !important;
    letter-spacing: 0.8px;
    text-transform: uppercase;
    padding-left: 6px;
}
[data-testid="stSidebar"] .stSelectbox > div > div {
    background: #0f2236 !important;
    border: 1px solid #1e3a5f !important;
    border-radius: 8px !important;
    color: #e2e8f0 !important;
    font-size: 13px !important;
}
[data-testid="stSidebar"] .stSelectbox > div > div:hover {
    border-color: #3b82f6 !important;
}

/* Sidebar divider */
.sb-divider {
    height: 1px;
    background: #1e3a5f;
    margin: 10px 18px;
}

/* ══════════════════════════════════════════
   MAIN CONTENT AREA
══════════════════════════════════════════ */
.main .block-container {
    padding: 24px 32px 40px !important;
    max-width: 1300px;
}

/* Page title */
h1 {
    font-size: 22px !important;
    font-weight: 700 !important;
    color: #1e293b !important;
    margin-bottom: 2px !important;
    padding-bottom: 0 !important;
}

h2 {
    font-size: 18px !important;
    font-weight: 600 !important;
    color: #1e293b !important;
}

h3 {
    font-size: 15px !important;
    font-weight: 600 !important;
    color: #334155 !important;
}

/* ── TABS (Cached Data / New Extraction) ── */
.stTabs [data-baseweb="tab-list"] {
    gap: 0px !important;
    background: #f1f5f9;
    border-radius: 10px;
    padding: 4px;
    width: fit-content;
    border: none !important;
}
.stTabs [data-baseweb="tab"] {
    font-size: 13.5px !important;
    font-weight: 600 !important;
    padding: 8px 22px !important;
    border-radius: 8px !important;
    border: none !important;
    color: #64748b !important;
    background: transparent !important;
    transition: all 0.2s ease;
}
.stTabs [aria-selected="true"] {
    background: #1d4ed8 !important;
    color: #ffffff !important;
    box-shadow: 0 2px 8px rgba(29,78,216,0.35) !important;
}
.stTabs [data-baseweb="tab-highlight"] {
    display: none !important;
}
.stTabs [data-baseweb="tab-border"] {
    display: none !important;
}

/* ── EXPANDERS (Extraction Results — BLUE) ── */
.streamlit-expanderHeader {
    background: linear-gradient(135deg, #1d4ed8 0%, #2563eb 100%) !important;
    color: #ffffff !important;
    border-radius: 8px !important;
    font-weight: 600 !important;
    font-size: 13.5px !important;
    padding: 11px 18px !important;
    margin-bottom: 4px !important;
    border: none !important;
    box-shadow: 0 2px 6px rgba(29,78,216,0.2) !important;
    transition: all 0.15s ease !important;
}
.streamlit-expanderHeader:hover {
    background: linear-gradient(135deg, #1e40af 0%, #1d4ed8 100%) !important;
    box-shadow: 0 4px 12px rgba(29,78,216,0.3) !important;
}
.streamlit-expanderHeader svg {
    fill: #ffffff !important;
    color: #ffffff !important;
}
.streamlit-expanderContent {
    border: 1px solid #bfdbfe !important;
    border-top: none !important;
    border-radius: 0 0 8px 8px !important;
    background: #fafcff !important;
    padding: 16px !important;
}

/* ── BUTTONS ── */
.stButton > button {
    background: linear-gradient(135deg, #1d4ed8 0%, #2563eb 100%) !important;
    color: #ffffff !important;
    border: none !important;
    border-radius: 8px !important;
    font-weight: 600 !important;
    font-size: 13.5px !important;
    padding: 9px 22px !important;
    box-shadow: 0 2px 8px rgba(29,78,216,0.3) !important;
    transition: all 0.2s ease !important;
    letter-spacing: 0.2px;
}
.stButton > button:hover {
    background: linear-gradient(135deg, #1e40af 0%, #1d4ed8 100%) !important;
    box-shadow: 0 4px 14px rgba(29,78,216,0.4) !important;
    transform: translateY(-1px);
}
.stButton > button:active {
    transform: translateY(0);
}

/* ── DOWNLOAD BUTTONS ── */
.stDownloadButton > button {
    background: #f0fdf4 !important;
    color: #166534 !important;
    border: 1px solid #86efac !important;
    border-radius: 8px !important;
    font-weight: 600 !important;
    font-size: 12.5px !important;
}
.stDownloadButton > button:hover {
    background: #dcfce7 !important;
}

/* ── FILE UPLOADER ── */
[data-testid="stFileUploader"] {
    border: 2px dashed #93c5fd !important;
    border-radius: 10px !important;
    padding: 8px !important;
    background: #eff6ff !important;
    transition: border-color 0.2s ease;
}
[data-testid="stFileUploader"]:hover {
    border-color: #1d4ed8 !important;
}

/* ── TEXT INPUT ── */
.stTextInput > div > div > input {
    border-radius: 8px !important;
    border: 1.5px solid #cbd5e1 !important;
    padding: 8px 12px !important;
    font-size: 13.5px !important;
    transition: border-color 0.2s ease;
}
.stTextInput > div > div > input:focus {
    border-color: #1d4ed8 !important;
    box-shadow: 0 0 0 3px rgba(29,78,216,0.1) !important;
}

/* ── SELECTBOX ── */
.stSelectbox > div > div {
    border-radius: 8px !important;
    border: 1.5px solid #cbd5e1 !important;
    font-size: 13.5px !important;
}

/* ── METRICS ── */
[data-testid="metric-container"] {
    background: linear-gradient(135deg, #eff6ff 0%, #dbeafe 100%);
    border: 1px solid #bfdbfe;
    border-radius: 10px;
    padding: 14px 18px !important;
}
[data-testid="metric-container"] [data-testid="stMetricValue"] {
    font-size: 26px !important;
    font-weight: 700 !important;
    color: #1d4ed8 !important;
}
[data-testid="metric-container"] [data-testid="stMetricLabel"] {
    font-size: 12px !important;
    font-weight: 600 !important;
    color: #475569 !important;
    text-transform: uppercase;
    letter-spacing: 0.8px;
}

/* ── DATAFRAME ── */
[data-testid="stDataFrame"] {
    border: 1px solid #e2e8f0 !important;
    border-radius: 10px !important;
    overflow: hidden;
    box-shadow: 0 1px 4px rgba(0,0,0,0.06);
}

/* ── INFO / SUCCESS / WARNING ── */
.stInfo, .stSuccess, .stWarning, .stError {
    border-radius: 8px !important;
    font-size: 13.5px !important;
}

/* ── FORMS ── */
[data-testid="stForm"] {
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 12px;
    padding: 20px 20px 16px !important;
}

/* ── SPINNER ── */
.stSpinner > div {
    border-top-color: #1d4ed8 !important;
}

/* ── PROGRESS BAR ── */
.stProgress > div > div > div {
    background: linear-gradient(90deg, #1d4ed8, #60a5fa) !important;
    border-radius: 4px;
}

/* ── SCROLLBAR ── */
::-webkit-scrollbar { width: 6px; height: 6px; }
::-webkit-scrollbar-track { background: #f1f5f9; }
::-webkit-scrollbar-thumb { background: #94a3b8; border-radius: 3px; }
::-webkit-scrollbar-thumb:hover { background: #64748b; }

/* ── TOP BAR (hide default streamlit header) ── */
header[data-testid="stHeader"] {
    background: rgba(255,255,255,0.95) !important;
    backdrop-filter: blur(10px);
    border-bottom: 1px solid #e2e8f0;
}
</style>
""", unsafe_allow_html=True)


# ─────────────────────────────────────────────────────────────
#  Helper Functions
# ─────────────────────────────────────────────────────────────

def extract_college_info(text):
    college_name_match = re.search(r"Institute Name:\s*(.*?)\s*\[", text)
    college_code_match = re.search(r"\[(IR-[^\]]+)\]", text)
    college_name = college_name_match.group(1).strip() if college_name_match else "Not Found"
    college_code = college_code_match.group(1).strip() if college_code_match else "Not Found"
    return college_name, college_code


def extract_program_data(pdf_file):
    import pdfplumber
    sanctioned_intake = {}
    total_students = {}
    phd_full_time = 0
    phd_part_time = 0

    try:
        with pdfplumber.open(pdf_file) as pdf:
            first_page_text = pdf.pages[0].extract_text() or ""
            college_name, college_code = extract_college_info(first_page_text)

            for page in pdf.pages:
                tables = page.find_tables() or []
                if not tables:
                    continue

                for table_obj in tables:
                    table = table_obj.extract()
                    if not table or not table[0]:
                        continue

                    top_of_crop_area = max(0, table_obj.bbox[1] - 20)
                    text_above_table = (
                        page.crop((0, top_of_crop_area, page.width, table_obj.bbox[1]))
                        .extract_text() or ""
                    )
                    header = [str(cell).replace('\n', ' ') if cell else '' for cell in table[0]]

                    if "Sanctioned (Approved) Intake" in text_above_table:
                        year_indices = {
                            year: i for i, year in enumerate(header)
                            if re.match(r"\d{4}-\d{2}", str(year).strip())
                        }
                        if year_indices:
                            for row in table[1:]:
                                program_name = str(row[0]).replace('\n', ' ').strip()
                                if program_name.startswith(("UG [", "PG [", "UG (", "PG (")):
                                    total_intake = sum(
                                        int(str(row[idx]).replace(',', ''))
                                        for idx in year_indices.values()
                                        if idx < len(row)
                                        and str(row[idx]).strip().replace(',', '').isdigit()
                                    )
                                    sanctioned_intake[program_name] = total_intake

                    if "Total Actual Student Strength" in text_above_table:
                        if "Total Students" in header:
                            total_students_col_idx = header.index("Total Students")
                            for row in table[1:]:
                                program_name = str(row[0]).replace('\n', ' ').strip()
                                if program_name.startswith(("UG [", "PG [", "UG (", "PG (")):
                                    if total_students_col_idx < len(row):
                                        total_val = str(row[total_students_col_idx]).strip().replace(',', '')
                                        if total_val.isdigit():
                                            total_students[program_name] = int(total_val)

                    tbl_text = page.crop(table_obj.bbox).extract_text() or ""
                    if "ph.d (student pursuing doctoral program" in tbl_text.lower():
                        parts = re.split(r'graduated', tbl_text, flags=re.IGNORECASE)
                        pursuing_text = parts[0]
                        for ln in pursuing_text.splitlines():
                            if "Full Time" in ln:
                                nums = re.findall(r"\d+", ln)
                                if nums:
                                    phd_full_time = int(nums[0])
                            if "Part Time" in ln:
                                nums = re.findall(r"\d+", ln)
                                if nums:
                                    phd_part_time = int(nums[0])

        lines = []
        all_programs = sorted(list(set(sanctioned_intake.keys()) | set(total_students.keys())))

        for prog in all_programs:
            intake = sanctioned_intake.get(prog, 0)
            students = total_students.get(prog, 0)
            lines.append({
                "CollegeName": college_name,
                "CollegeCode": college_code,
                "ProgramName": prog,
                "SanctionedIntake": intake,
                "Enrolled students": students,
                "FullTimePhD": "-",
                "PartTimePhD": "-",
                "TotalStudents": students
            })

        if phd_full_time or phd_part_time:
            lines.append({
                "CollegeName": college_name,
                "CollegeCode": college_code,
                "ProgramName": "Ph.D Program",
                "SanctionedIntake": "-",
                "Enrolled students": "-",
                "FullTimePhD": phd_full_time,
                "PartTimePhD": phd_part_time,
                "TotalStudents": phd_full_time + phd_part_time
            })

        total_college_students = 0
        for line in lines:
            if pd.api.types.is_numeric_dtype(type(line['TotalStudents'])):
                total_college_students += line['TotalStudents']
            elif str(line['TotalStudents']).isdigit():
                total_college_students += int(line['TotalStudents'])

        if lines:
            lines.append({
                "CollegeName": college_name,
                "CollegeCode": college_code,
                "ProgramName": f"{college_name}-total",
                "SanctionedIntake": "-",
                "Enrolled students": "-",
                "FullTimePhD": "-",
                "PartTimePhD": "-",
                "TotalStudents": total_college_students
            })

        return pd.DataFrame(lines)

    except Exception as e:
        st.error(f"An error occurred during Student Strength extraction: {e}")
        return pd.DataFrame()


def program_wise_data_tab():
    st.title("📊 Student Strength including Doctoral Students (SS)")
    st.caption("20 marks — Sanctioned intake, enrolled students & Ph.D. pursuing data")
    st.divider()

    uploaded_files = st.file_uploader(
        "Upload NIRF PDFs",
        type=["pdf"],
        accept_multiple_files=True,
        key="program_data_uploader"
    )
    if uploaded_files:
        all_dfs = []
        with st.spinner("Extracting program data..."):
            for pdf in uploaded_files:
                pdf.seek(0)
                df = extract_program_data(pdf)
                if not df.empty:
                    all_dfs.append(df)
        if all_dfs:
            combined_df = pd.concat(all_dfs, ignore_index=True)

            def add_totals(df):
                group_cols = [c for c in ['CollegeName', 'CollegeCode'] if c in df.columns]
                if not group_cols:
                    group_cols = ['CollegeName']

                grouped_frames = []
                for _, grp in df.groupby(group_cols, dropna=False):
                    grp = grp.reset_index(drop=True)
                    college_total_mask = grp['ProgramName'].astype(str).str.contains(r'-total$', na=False)
                    phd_mask = grp['ProgramName'].astype(str).str.lower().str.contains('phd')
                    ug_pg_mask = ~(college_total_mask | phd_mask) & grp['ProgramName'].astype(str).str.contains(r'UG|PG', case=False, na=False)
                    others_mask = ~(ug_pg_mask | phd_mask | college_total_mask)

                    ug_pg_df = grp.loc[ug_pg_mask].copy()
                    phd_df = grp.loc[phd_mask].copy()
                    college_total_df = grp.loc[college_total_mask].copy()
                    others_df = grp.loc[others_mask].copy()

                    if not ug_pg_df.empty:
                        total_intake = pd.to_numeric(ug_pg_df['SanctionedIntake'], errors='coerce').sum(min_count=1)
                        total_enrolled = pd.to_numeric(ug_pg_df['Enrolled students'], errors='coerce').sum(min_count=1)
                        total_students = pd.to_numeric(ug_pg_df['TotalStudents'], errors='coerce').sum(min_count=1)

                        total_row = {col: '-' for col in grp.columns}
                        total_row['CollegeName'] = grp['CollegeName'].iloc[0]
                        if 'CollegeCode' in grp.columns:
                            total_row['CollegeCode'] = grp['CollegeCode'].iloc[0]
                        total_row['ProgramName'] = 'TOTAL (UG + PG)'
                        total_row['SanctionedIntake'] = int(total_intake) if pd.notna(total_intake) else '-'
                        total_row['Enrolled students'] = int(total_enrolled) if pd.notna(total_enrolled) else '-'
                        total_row['TotalStudents'] = int(total_students) if pd.notna(total_students) else '-'
                        total_row['FullTimePhD'] = '-'
                        total_row['PartTimePhD'] = '-'
                        total_df = pd.DataFrame([total_row])
                        ordered = pd.concat([ug_pg_df, total_df, others_df, phd_df, college_total_df], ignore_index=True, sort=False)
                    else:
                        ordered = pd.concat([ug_pg_df, others_df, phd_df, college_total_df], ignore_index=True, sort=False)

                    grouped_frames.append(ordered)

                return pd.concat(grouped_frames, ignore_index=True, sort=False)

            final_df = add_totals(combined_df)

            def highlight_total_rows(row):
                program_name = str(row.get('ProgramName', '')).strip()
                if program_name == 'TOTAL (UG + PG)':
                    return ['background-color: #d1fae5; color: #065f46; font-weight: 600'] * len(row)
                if program_name.endswith('-total'):
                    return ['background-color: #fef9c3; color: #713f12; font-weight: 600'] * len(row)
                return [''] * len(row)

            st.dataframe(final_df.style.apply(highlight_total_rows, axis=1), use_container_width=True)
        else:
            st.warning("Could not extract program-wise data from the uploaded files.")


# ─────────────────────────────────────────────────────────────
#  Cached Data Page (standalone sidebar tool)
# ─────────────────────────────────────────────────────────────

def cached_data_page():
    from database import init_db, fetch_all_colleges, fetch_all_for_college
    import io

    init_db()

    st.title("📦 Cached Data Browser")
    st.caption("Browse previously extracted and stored NIRF data by college and year.")
    st.divider()

    colleges = fetch_all_colleges()

    if not colleges:
        st.info("No cached data found. Run a New Extraction first to populate the cache.")
        return

    col1, col2 = st.columns([2, 1])
    with col1:
        selected_college = st.selectbox("🏛️ Select College", colleges)
    
    college_data = fetch_all_for_college(selected_college) or {}

    years_set = set()
    for ym in college_data.values():
        if isinstance(ym, dict):
            for yk in ym.keys():
                years_set.add(str(yk))

    if years_set:
        sorted_years = sorted(years_set, reverse=True)
    else:
        sorted_years = [f"{y}-{str(y+1)[-2:]}" for y in range(2018, 2026)][::-1]

    with col2:
        selected_year = st.selectbox("📅 Select Year", sorted_years, index=0)

    st.markdown("")

    btn_col, _, clear_col = st.columns([2, 3, 2])
    with btn_col:
        load_clicked = st.button("🔍 Load Cached Data", use_container_width=True)
    with clear_col:
        clear_scope = st.selectbox(
            "Clear scope",
            [f"Year: {selected_year}", "All Years"],
            label_visibility="collapsed"
        )
        clear_clicked = st.button("🗑️ Clear Cache", use_container_width=True)

    # ── Clear logic ──
    if clear_clicked:
        st.session_state["clear_pending"] = {
            "college": selected_college,
            "year": selected_year,
            "scope": "year" if clear_scope.startswith("Year") else "all"
        }

    pending = st.session_state.get("clear_pending")
    if pending and pending.get("college") == selected_college:
        with st.warning(f"⚠️ About to clear cache for **{selected_college}** ({'selected year only' if pending['scope']=='year' else 'ALL years'}). This cannot be undone."):
            pass
        confirm = st.checkbox("I understand and want to proceed")
        if confirm and st.button("✅ Confirm Delete"):
            from database import get_db_connection
            conn = get_db_connection()
            cursor = conn.cursor()
            try:
                if pending["scope"] == "year":
                    cursor.execute("DELETE FROM nirf_data WHERE college = ? AND year = ?",
                                   (selected_college, selected_year))
                else:
                    cursor.execute("DELETE FROM nirf_data WHERE college = ?", (selected_college,))
                conn.commit()
                st.success("✅ Cache cleared successfully.")
                del st.session_state["clear_pending"]
            except Exception as e:
                st.error(f"Error clearing cache: {e}")
            finally:
                conn.close()

    # ── Load & display ──
    if load_clicked:
        if not college_data:
            st.warning("No cached data found for this college.")
            return

        def norm(s):
            return ''.join(ch.lower() for ch in str(s) if ch.isalnum())

        college_keys = list(college_data.keys())
        norm_map = {k: norm(k) for k in college_keys}

        found_any = False
        for name, _ in MASTER_EXTRACTORS_LIST:
            year_map = college_data.get(name)
            if year_map is None:
                target = norm(name)
                for k, nk in norm_map.items():
                    if nk == target or target in nk or nk in target:
                        year_map = college_data.get(k, {})
                        break

            df = None
            if isinstance(year_map, dict):
                df = year_map.get(selected_year)
                if df is None:
                    sel_start = str(selected_year)[:4]
                    for yk in year_map.keys():
                        try:
                            if str(yk).startswith(sel_start) or sel_start.startswith(str(yk)[:4]):
                                df = year_map.get(yk)
                                if df is not None:
                                    break
                        except Exception:
                            continue

            with st.expander(f"📊 {name}", expanded=(df is not None)):
                if df is not None:
                    found_any = True
                    for col in df.columns:
                        df[col] = df[col].astype(str)
                    st.dataframe(df, use_container_width=True)

                    output = io.BytesIO()
                    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
                        df.to_excel(writer, index=False, sheet_name=name[:31])
                    st.download_button(
                        label=f"📥 Download as Excel",
                        data=output.getvalue(),
                        file_name=f"nirf_{name.replace(' ', '_').lower()}_{selected_year}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        key=f"dl_cache_{name.replace(' ', '_')}"
                    )
                else:
                    st.info("No data cached for this category / year.")

        if not found_any:
            st.warning("No data found for the selected college and year combination.")


# ─────────────────────────────────────────────────────────────
#  MASTER EXTRACTORS LIST
# ─────────────────────────────────────────────────────────────
MASTER_EXTRACTORS_LIST = [
    ("StudentStrength (SS)", extract_program_data),
    ("Placement & Higher (GPH)", extract_placement_and_admitted_data),
    (" (GUE) University Exam Data", extract_university_exam_data),
    (" (GMS) Median Salary Data", extract_median_salary_data),
    (" (GPHD) Ph.D. Graduated Data", extract_phd_graduated_data),
    (" (Ph.D. Intake)", extract_phd_intake_data),
    ("Student Gender Ratio", extract_student_ratio_data),
    ("Student Location", extract_student_location_data),
    ("Student Financial Support", extract_student_support_data),
    ("Project Funding (FPPP)", extract_project_funding_data),
    ("Financial Resources (FRU)", extract_expenditure_data)
]

# ─────────────────────────────────────────────────────────────
#  ANALYTICS sub-tools map
# ─────────────────────────────────────────────────────────────
ANALYTICS_OPTIONS = [
    "— Select Analytics Tool —",
    "StudentStrength (SS)",
    "Financial Resources (FRU)",
    "Project Funding (FPPP)",
    "Placement & Higher Studies (GPH)",
    "(GUE) University Exam Data",
    "(GMS) Median Salary Data",
    "(GPHD) Ph.D. Graduated Data",
    "Ph.D. Student Intake",
    "Student Gender Ratio",
    "Student Location",
    "Student Financial Support",
]

# ─────────────────────────────────────────────────────────────
#  SIDEBAR NAVIGATION
# ─────────────────────────────────────────────────────────────
st.sidebar.markdown("""
<div class="sb-brand">
    <p class="sb-brand-title">🎓 NIRF Intelligence Platform</p>
    <p class="sb-brand-sub">National Institutional Ranking Framework</p>
</div>
""", unsafe_allow_html=True)

# ── Main nav ──
st.sidebar.markdown('<span class="sb-label">Navigation</span>', unsafe_allow_html=True)
main_nav = st.sidebar.radio(
    "main_nav",
    [
        "🏠  Home",
        "📦  Cached Data",
        "📊  Comparison Tool",
        "📄  NIRF Full Report",
        "🏛️  College Specific",
        "📈  Program Averages",
        "⚖️  Benchmarking Tool",
        "🎯  Score Calculator",
        "🔬  CV Test",
    ],
    label_visibility="collapsed"
)

st.sidebar.markdown('<div class="sb-divider"></div>', unsafe_allow_html=True)

# ── Analytics dropdown ──
st.sidebar.markdown('<span class="sb-label">Analytics</span>', unsafe_allow_html=True)
analytics_selection = st.sidebar.selectbox(
    "Analytics",
    ANALYTICS_OPTIONS,
    label_visibility="collapsed",
    key="analytics_dropdown"
)

st.sidebar.markdown('<div class="sb-divider"></div>', unsafe_allow_html=True)
st.sidebar.markdown(
    '<p style="font-size:10px; color:#2d4a66; padding: 8px 18px; line-height:1.6;">'
    'NIRF Intelligence Platform v2.0<br>© 2024 — All rights reserved</p>',
    unsafe_allow_html=True
)


# ─────────────────────────────────────────────────────────────
#  ROUTING LOGIC
#  Analytics dropdown takes priority if user changes it
# ─────────────────────────────────────────────────────────────

# Detect if analytics was actually selected (not the placeholder)
analytics_active = analytics_selection != "— Select Analytics Tool —"

if analytics_active:
    sel = analytics_selection
    if sel == "StudentStrength (SS)":
        program_wise_data_tab()
    elif sel == "Financial Resources (FRU)":
        expenditure_tab()
    elif sel == "Project Funding (FPPP)":
        project_funding_tab()
    elif sel == "Placement & Higher Studies (GPH)":
        placement_data_tab()
    elif sel == "(GUE) University Exam Data":
        university_exam_tab()
    elif sel == "(GMS) Median Salary Data":
        median_salary_tab()
    elif sel == "(GPHD) Ph.D. Graduated Data":
        phd_data_tab()
    elif sel == "Ph.D. Student Intake":
        phd_intake_tab()
    elif sel == "Student Gender Ratio":
        student_ratio_tab()
    elif sel == "Student Location":
        student_location_tab()
    elif sel == "Student Financial Support":
        student_support_tab()
    elif "Score" in sel or "Calculator" in sel:
        score_calculator_tab()

else:
    nav = main_nav.split("  ", 1)[-1].strip()
    if nav == "Home":
        homepage(MASTER_EXTRACTORS_LIST)
    elif nav == "Cached Data":
        cached_data_page()
    elif nav == "Comparison Tool":
        comparison_tab()
    elif nav == "NIRF Full Report":
        full_report_tab(MASTER_EXTRACTORS_LIST)
    elif nav == "College Specific":
        college_specific_tab(MASTER_EXTRACTORS_LIST)
    elif nav == "Program Averages":
        program_average_tab(MASTER_EXTRACTORS_LIST)
    elif nav == "Benchmarking Tool":
        benchmarking_tab()
    elif nav == "Score Calculator":
        score_calculator_tab()
    elif "CV Test" in nav:
        cv_test_tab()
