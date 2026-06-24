import streamlit as st
import pandas as pd
import io
import re
from database import fetch_all_colleges, fetch_all_for_college, init_db

# Import extraction functions
from expenditure_tab import extract_expenditure_data
from student_ratio_tab import extract_student_ratio_data
from student_location_tab import extract_student_location_data
from student_support_tab import extract_student_support_data
from project_funding_tab import extract_project_funding_data
from university_exam_tab import extract_university_exam_data
from median_salary_tab import extract_median_salary_data
from phd_data_tab import phd_data_tab, extract_phd_graduated_data
from placement_data_tab import placement_data_tab, extract_placement_and_admitted_data
from phd_intake_tab import extract_phd_intake_data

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

def get_summary_metrics(pdf_file=None, college_name=None, year=None):
    """
    Extracts or fetches summary metrics for a college.
    """
    metrics = {
        "College Name": "Unknown",
        "Total Students": 0,
        "Placement %": 0,
        "Median Salary (Lakhs)": 0,
        "PhD Students": 0,
        "Total Expenditure (Cr)": 0
    }

    if pdf_file:
        import pdfplumber
        try:
            pdf_file.seek(0)
            with pdfplumber.open(pdf_file) as pdf:
                text = pdf.pages[0].extract_text() or ""
                name, code = extract_college_info(text)
                metrics["College Name"] = name
            
            pdf_file.seek(0)
            ss_df = extract_program_data(pdf_file)
            if not ss_df.empty:
                total_row = ss_df[ss_df['ProgramName'].str.contains('-total', na=False)]
                if not total_row.empty:
                    metrics["Total Students"] = total_row['TotalStudents'].iloc[0]
                else:
                    metrics["Total Students"] = ss_df['TotalStudents'].apply(lambda x: int(x) if str(x).isdigit() else 0).sum()
                
                phd_row = ss_df[ss_df['ProgramName'] == 'Ph.D Program']
                if not phd_row.empty:
                    metrics["PhD Students"] = phd_row['TotalStudents'].iloc[0]

            pdf_file.seek(0)
            p_df = extract_placement_and_admitted_data(pdf_file)
            if not p_df.empty:
                if 'Placement %' in p_df.columns:
                    p_df['Placement_Num'] = p_df['Placement %'].str.rstrip('%').apply(lambda x: float(x) if x and str(x).replace('.','').isdigit() else 0)
                    metrics["Placement %"] = round(p_df['Placement_Num'].mean(), 2)

            pdf_file.seek(0)
            ms_df = extract_median_salary_data(pdf_file)
            if not ms_df.empty:
                sal_cols = [c for c in ms_df.columns if "Salary" in c]
                if sal_cols:
                    def parse_salary(x):
                        s = str(x).upper()
                        clean_val = re.sub(r'[^\d.]', '', s)
                        if not clean_val: return 0.0
                        val = float(clean_val)
                        if val < 1000: return val
                        return val / 100000.0
                    
                    ms_df['Salary_Num'] = ms_df[sal_cols[0]].apply(parse_salary)
                    placed_salaries = ms_df[ms_df['Salary_Num'] > 0]['Salary_Num']
                    if not placed_salaries.empty:
                        metrics["Median Salary (Lakhs)"] = round(placed_salaries.mean(), 2)
                    else:
                        metrics["Median Salary (Lakhs)"] = 0.0

            pdf_file.seek(0)
            e_df = extract_expenditure_data(pdf_file)
            if not e_df.empty:
                avg_row = e_df[e_df['Academic Year'] == '**Average**']
                if not avg_row.empty:
                    val = avg_row['Total Expenditure'].iloc[0]
                    metrics["Total Expenditure (Cr)"] = round(val / 10000000, 2)

        except Exception as e:
            st.error(f"Error extracting summary: {e}")
    
    elif college_name:
        metrics["College Name"] = college_name
        data = fetch_all_for_college(college_name)
        if data:
            all_years = []
            for cat_data in data.values():
                all_years.extend(cat_data.keys())
            
            if not all_years: return metrics
            target_year = year if year else sorted(list(set(all_years)), reverse=True)[0]
            
            ss_data = data.get("StudentStrength (SS)", {}).get(target_year)
            if ss_data is not None:
                total_row = ss_data[ss_data['ProgramName'].str.contains('-total', na=False)]
                if not total_row.empty:
                    metrics["Total Students"] = total_row['TotalStudents'].iloc[0]
                phd_row = ss_data[ss_data['ProgramName'] == 'Ph.D Program']
                if not phd_row.empty:
                    metrics["PhD Students"] = phd_row['TotalStudents'].iloc[0]

            # REPROVED SEARCH: Loop through ALL categories to find anything with "Placement"
            all_placements = []
            for cat_name, cat_years in data.items():
                target_df = cat_years.get(target_year)
                if target_df is not None:
                    p_cols = [c for c in target_df.columns if "PLACEMENT" in str(c).upper()]
                    if p_cols:
                        for col in p_cols:
                            def parse_pct(x):
                                s = str(x).replace('%', '').strip()
                                if not s: return 0.0
                                try: return float(s)
                                except: return 0.0
                            
                            nums = target_df[col].apply(parse_pct)
                            all_placements.extend(nums[nums > 0].tolist())

            if all_placements:
                metrics["Placement %"] = round(sum(all_placements) / len(all_placements), 2)
            else:
                metrics["Placement %"] = 0.0

            # DEBUG: Show available categories in sidebar to help developer fix matching
            with st.sidebar:
                with st.expander("🛠️ Diagnostics (Available Categories)"):
                    st.write(list(data.keys()))

            # REPROVED SEARCH: Loop through ALL categories to find anything with "Salary"
            all_salaries = []
            for cat_name, cat_years in data.items():
                target_df = cat_years.get(target_year)
                if target_df is not None:
                    # Case-insensitive column search
                    sal_cols = [c for c in target_df.columns if "SALARY" in str(c).upper()]
                    if sal_cols:
                        for col in sal_cols:
                            def parse_salary(x):
                                s = str(x).upper()
                                clean_val = re.sub(r'[^\d.]', '', s)
                                if not clean_val: return 0.0
                                val = float(clean_val)
                                if val < 1000: return val
                                return val / 100000.0
                            
                            nums = target_df[col].apply(parse_salary)
                            all_salaries.extend(nums[nums > 0].tolist())

            if all_salaries:
                metrics["Median Salary (Lakhs)"] = round(sum(all_salaries) / len(all_salaries), 2)
            else:
                metrics["Median Salary (Lakhs)"] = 0.0

            # REPROVED SEARCH: Loop through ALL categories to find anything with "Expenditure"
            all_expenditure = []
            for cat_name, cat_years in data.items():
                target_df = cat_years.get(target_year)
                if target_df is not None:
                    exp_cols = [c for c in target_df.columns if "EXPENDITURE" in str(c).upper() or "AMOUNT" in str(c).upper()]
                    if exp_cols:
                        for col in exp_cols:
                            def parse_exp(x):
                                s = str(x).upper()
                                clean_val = re.sub(r'[^\d.]', '', s)
                                if not clean_val: return 0.0
                                val = float(clean_val)
                                if val < 1000: return val # Already in Cr
                                return val / 10000000.0 # From raw to Cr
                            
                            nums = target_df[col].apply(parse_exp)
                            all_expenditure.extend(nums[nums > 0].tolist())

            if all_expenditure:
                metrics["Total Expenditure (Cr)"] = round(max(all_expenditure), 2)
            else:
                metrics["Total Expenditure (Cr)"] = 0.0
    return metrics

def comparison_tab():
    st.title("📊 Custom College Comparison")
    st.markdown("Compare two colleges side-by-side using NIRF metrics.")
    st.divider()

    init_db()
    colleges = fetch_all_colleges()

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("🏛️ College A")
        source_a = st.radio("Source for A", ["Database", "Upload PDF"], key="source_a")
        metrics_a = None
        if source_a == "Database":
            if colleges:
                selected_a = st.selectbox("Select College A", colleges, key="select_a")
                if selected_a:
                    metrics_a = get_summary_metrics(college_name=selected_a)
            else:
                st.info("Database is empty. Upload a PDF.")
        else:
            file_a = st.file_uploader("Upload PDF for A", type=["pdf"], key="file_a")
            if file_a:
                metrics_a = get_summary_metrics(pdf_file=file_a)

    with col2:
        st.subheader("🏛️ College B")
        source_b = st.radio("Source for B", ["Database", "Upload PDF"], key="source_b")
        metrics_b = None
        if source_b == "Database":
            if colleges:
                default_idx = 1 if len(colleges) > 1 else 0
                selected_b = st.selectbox("Select College B", colleges, index=default_idx, key="select_b")
                if selected_b:
                    metrics_b = get_summary_metrics(college_name=selected_b)
            else:
                st.info("Database is empty. Upload a PDF.")
        else:
            file_b = st.file_uploader("Upload PDF for B", type=["pdf"], key="file_b")
            if file_b:
                metrics_b = get_summary_metrics(pdf_file=file_b)

    if metrics_a and metrics_b:
        st.divider()
        st.header(f"⚖️ Comparison Result")
        
        comparison_data = {
            "Metric": ["Total Students", "PhD Students", "Placement %", "Median Salary", "Total Expenditure"],
            f"{metrics_a['College Name']}": [
                metrics_a["Total Students"],
                metrics_a["PhD Students"],
                f"{metrics_a['Placement %']}%",
                f"{metrics_a['Median Salary (Lakhs)']} LPA",
                f"{metrics_a['Total Expenditure (Cr)']} Cr"
            ],
            f"{metrics_b['College Name']}": [
                metrics_b["Total Students"],
                metrics_b["PhD Students"],
                f"{metrics_b['Placement %']}%",
                f"{metrics_b['Median Salary (Lakhs)']} LPA",
                f"{metrics_b['Total Expenditure (Cr)']} Cr"
            ]
        }
        st.table(pd.DataFrame(comparison_data))

        st.subheader("📈 Visualization")
        
        chart_df = pd.DataFrame({
            "College": [metrics_a['College Name'], metrics_b['College Name']],
            "Placement %": [metrics_a['Placement %'], metrics_b['Placement %']],
            "Median Salary (LPA)": [metrics_a['Median Salary (Lakhs)'], metrics_b['Median Salary (Lakhs)']],
            "Total Students": [metrics_a['Total Students'], metrics_b['Total Students']],
            "PhD Students": [metrics_a['PhD Students'], metrics_b['PhD Students']],
            "Total Expenditure (Cr)": [metrics_a['Total Expenditure (Cr)'], metrics_b['Total Expenditure (Cr)']]
        }).set_index("College")

        c1, c2 = st.columns(2)
        with c1:
            st.write("**Placement Percentage**")
            st.bar_chart(chart_df["Placement %"])
        with c2:
            st.write("**Median Salary (LPA)**")
            st.bar_chart(chart_df["Median Salary (LPA)"])

        c3, c4 = st.columns(2)
        with c3:
            st.write("**Student Enrollment**")
            st.bar_chart(chart_df[["Total Students", "PhD Students"]])
        with c4:
            st.write("**Total Expenditure (Cr)**")
            st.bar_chart(chart_df["Total Expenditure (Cr)"])
    else:
        st.info("Select or upload two colleges to see the comparison.")

if __name__ == "__main__":
    comparison_tab()
