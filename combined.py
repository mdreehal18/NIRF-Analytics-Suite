import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
import pytesseract
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
import streamlit as st
import pandas as pd
import requests
import matplotlib.pyplot as plt
from io import BytesIO
from urllib.parse import urlparse, urljoin
from bs4 import BeautifulSoup
from PIL import Image, ImageEnhance, ImageFilter
import pytesseract
import re
import os
import cv2
import numpy as np
import pdfplumber
from typing import Dict, Optional, List, Tuple
from collections import OrderedDict


# Import modular extraction functions with proper error handling
try:
    from expenditure_tab import extract_expenditure_data
    from student_ratio_tab import extract_student_ratio_data
    from student_location_tab import extract_student_location_data
    from project_funding_tab import extract_project_funding_data
    from median_salary_tab import extract_median_salary_data
    from phd_data_tab import extract_phd_graduated_data
    from placement_data_tab import extract_placement_data
    from university_exam_tab import extract_university_exam_data
except ImportError as e:
    st.warning(f"Could not import modular tabs, using dummy functions. Error: {e}")
    def extract_expenditure_data(pdf_bytes): return pd.DataFrame()
    def extract_student_ratio_data(pdf_bytes): return pd.DataFrame()
    def extract_student_location_data(pdf_bytes): return pd.DataFrame()
    def extract_project_funding_data(pdf_bytes): return pd.DataFrame()
    def extract_median_salary_data(pdf_bytes): return pd.DataFrame()
    def extract_phd_graduated_data(pdf_bytes): return pd.DataFrame()
    def extract_placement_data(pdf_bytes): return pd.DataFrame()
    def extract_university_exam_data(pdf_bytes): return pd.DataFrame()

# =====================
# Tesseract Configuration
# =====================


# ============================================================================
# SCORE EXTRACTION LOGIC
# ============================================================================

NIRF_METRICS_ORDER = [
    'SS', 'FSR', 'FQE', 'FRU', 'PU', 'QP', 'IPR', 'FPPP',
    'GPH', 'GUE', 'MS', 'GPHD', 'RD', 'WD', 'ESCS', 'PCS', 'PR'
]

SCORE_RANGES = {
    'SS': (0, 25), 'FSR': (0, 35), 'FQE': (0, 25), 'FRU': (0, 35),
    'PU': (0, 40), 'QP': (0, 45), 'IPR': (0, 20), 'FPPP': (0, 15),
    'GPH': (0, 45), 'GUE': (0, 20), 'MS': (0, 30), 'GPHD': (0, 25),
    'RD': (0, 35), 'WD': (0, 35), 'ESCS': (0, 25), 'PCS': (0, 25), 'PR': (0, 100)
}

def extract_all_nirf_scores(img_bytes: bytes) -> Dict[str, Optional[float]]:
    if not img_bytes:
        return OrderedDict()
    try:
        arr = np.frombuffer(img_bytes, np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return _extract_via_text_fallback(img_bytes)
        img = _enhance_image(img)
        result = _extract_scores_from_table_region(img)
        if len([v for v in result.values() if v is not None]) < 10:
            fallback_result = _extract_via_text_fallback(img_bytes)
            if len([v for v in fallback_result.values() if v is not None]) > len([v for v in result.values() if v is not None]):
                result = fallback_result
        return _sort_by_nirf_order(result)
    except Exception as e:
        print(f"Error in extract_all_nirf_scores: {e}")
        return _extract_via_text_fallback(img_bytes)


def _enhance_image(img: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    denoised = cv2.fastNlMeansDenoising(gray, h=10)
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)
    return cv2.cvtColor(enhanced, cv2.COLOR_GRAY2BGR)


def _extract_scores_from_table_region(img: np.ndarray) -> Dict[str, Optional[float]]:
    h, w = img.shape[:2]
    table_region = img[int(h * 0.25):, :]
    gray = cv2.cvtColor(table_region, cv2.COLOR_BGR2GRAY)
    scale = 4
    width, height = int(gray.shape[1] * scale), int(gray.shape[0] * scale)
    scaled = cv2.resize(gray, (width, height), interpolation=cv2.INTER_CUBIC)
    denoised = cv2.fastNlMeansDenoising(scaled, h=10)
    thresh = cv2.adaptiveThreshold(
        denoised, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 15, 2
    )
    all_scores = {}
    all_text = []
    configs = [
        '--psm 6 --oem 1',
        '--psm 4 --oem 1',
        '--psm 6 --oem 3',
        '--psm 11 --oem 1'
    ]
    for config in configs:
        text = pytesseract.image_to_string(thresh, config=config)
        all_text.append(text)
        parsed = _parse_table_structure_v2(text)
        for metric, score in parsed.items():
            if metric not in all_scores or all_scores[metric] is None:
                all_scores[metric] = score
    text_inv = pytesseract.image_to_string(cv2.bitwise_not(thresh), config='--psm 6 --oem 1')
    all_text.append(text_inv)
    parsed_inv = _parse_table_structure_v2(text_inv)
    for metric, score in parsed_inv.items():
        if metric not in all_scores or all_scores[metric] is None:
            all_scores[metric] = score
    full_text = '\n'.join(all_text)
    all_scores = _fix_specific_metrics_v2(all_scores, full_text)
    return all_scores


def _parse_table_structure_v2(text: str) -> Dict[str, Optional[float]]:
    scores = {}
    lines = [line.strip() for line in text.split('\n') if line.strip()]
    metric_line_idx, score_line_idx = -1, -1
    for i, line in enumerate(lines):
        line_upper = line.upper()
        metric_count = sum(1 for m in NIRF_METRICS_ORDER if re.search(rf'\b{m}\b', line_upper))
        if metric_count >= 6:
            metric_line_idx = i
            for j in range(i + 1, min(len(lines), i + 5)):
                score_numbers = re.findall(r'\d+\.?\d*', lines[j])
                if len(score_numbers) >= 10 and 'SCORE' in lines[j].upper():
                    score_line_idx = j
                    break
            if score_line_idx > 0:
                break
    if metric_line_idx >= 0 and score_line_idx >= 0:
        scores = _align_metrics_to_scores(lines[metric_line_idx], lines[score_line_idx])
    return scores


def _align_metrics_to_scores(metric_line: str, score_line: str) -> Dict[str, Optional[float]]:
    scores = {}
    metric_line_upper = metric_line.upper()
    score_matches = list(re.finditer(r'\d+\.?\d*', score_line))
    score_values = [float(m.group()) for m in score_matches]
    score_positions = [m.start() for m in score_matches]
    metric_positions = []
    for metric in NIRF_METRICS_ORDER:
        match = re.search(rf'\b{metric}\b', metric_line_upper)
        if match:
            metric_positions.append((metric, match.start(), match.end()))
    metric_positions.sort(key=lambda x: x[1])
    for idx, (metric, start_pos, end_pos) in enumerate(metric_positions):
        metric_center = (start_pos + end_pos) / 2
        if score_positions:
            closest_score_idx = min(
                range(len(score_positions)),
                key=lambda i: abs(score_positions[i] - metric_center)
            )
            score = score_values[closest_score_idx]
            if _is_valid_score(metric, score):
                scores[metric] = score
                score_values.pop(closest_score_idx)
                score_positions.pop(closest_score_idx)
    return scores


def _is_valid_score(metric: str, score: float) -> bool:
    if metric not in SCORE_RANGES:
        return 0 <= score <= 100
    min_val, max_val = SCORE_RANGES[metric]
    return min_val <= score <= max_val


def _fix_specific_metrics_v2(scores: Dict[str, Optional[float]], full_text: str) -> Dict[str, Optional[float]]:
    if 'QP' not in scores or scores.get('QP') is None:
        patterns = [r'QP\s+(\d+\.?\d*)', r'Q[PO0]\s+(\d+\.?\d*)', r'(?:Quality.*?Publication|QP)[:\s]+(\d+\.?\d*)']
        scores['QP'] = _find_score_by_patterns(patterns, full_text, 'QP')
    if 'MS' not in scores or scores.get('MS') is None:
        patterns = [r'MS\s+(\d+\.?\d*)', r'M[S5]\s+(\d+\.?\d*)', r'(?:Median.*?Salary|MS)[:\s]+(\d+\.?\d*)']
        scores['MS'] = _find_score_by_patterns(patterns, full_text, 'MS')
    if 'RD' not in scores or scores.get('RD') is None:
        patterns = [r'RD\s+(\d+\.?\d*)', r'R[D0O]\s+(\d+\.?\d*)', r'(?:Regional.*?Diversity|RD)[:\s]+(\d+\.?\d*)']
        scores['RD'] = _find_score_by_patterns(patterns, full_text, 'RD')
    if 'WD' not in scores or scores.get('WD') is None:
        patterns = [r'WD\s+(\d+\.?\d*)', r'W[D0O]\s+(\d+\.?\d*)', r'(?:Women.*?Diversity|WD)[:\s]+(\d+\.?\d*)']
        scores['WD'] = _find_score_by_patterns(patterns, full_text, 'WD')
    if 'ESCS' not in scores or scores.get('ESCS') is None:
        patterns = [r'ESCS\s+(\d+\.?\d*)', r'ESC[S5]\s+(\d+\.?\d*)', r'(?:ESCS|Economically)[:\s]+(\d+\.?\d*)']
        scores['ESCS'] = _find_score_by_patterns(patterns, full_text, 'ESCS')
    if 'PCS' not in scores or scores.get('PCS') is None:
        patterns = [r'PCS\s+(\d+\.?\d*)', r'PC[S5]\s+(\d+\.?\d*)', r'(?:PCS|Physically)[:\s]+(\d+\.?\d*)']
        scores['PCS'] = _find_score_by_patterns(patterns, full_text, 'PCS')
    if 'PR' not in scores or scores.get('PR') is None:
        patterns = [r'PR\s+(\d+\.?\d*)', r'P[RK8]\s+(\d+\.?\d*)', r'(?:PERCEPTION|Perception)[:\s]+(\d+\.?\d*)', r'(\d{2}\.?\d*)\s*$']
        scores['PR'] = _find_score_by_patterns(patterns, full_text, 'PR')
    return scores


def _find_score_by_patterns(patterns: List[str], text: str, metric: str) -> Optional[float]:
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.IGNORECASE | re.MULTILINE):
            try:
                score = float(match.group(1))
                if _is_valid_score(metric, score):
                    return score
            except (ValueError, IndexError):
                continue
    return None


def _sort_by_nirf_order(scores: Dict[str, float]) -> OrderedDict:
    ordered = OrderedDict()
    for metric in NIRF_METRICS_ORDER:
        ordered[metric] = scores.get(metric)
    return ordered


def _extract_via_text_fallback(img_bytes: bytes) -> Dict[str, Optional[float]]:
    try:
        img = Image.open(BytesIO(img_bytes)).convert('RGB')
        img = img.filter(ImageFilter.SHARPEN)
        img = ImageEnhance.Contrast(img).enhance(2.5)
        img = ImageEnhance.Brightness(img).enhance(1.2)
        all_scores = {}
        full_text = ""
        configs = ['--psm 6 --oem 1', '--psm 4 --oem 1', '--psm 3 --oem 1', '--psm 11 --oem 1']
        for config in configs:
            text = pytesseract.image_to_string(img, config=config)
            full_text += "\n" + text
            scores = _parse_table_structure_v2(text)
            for metric, score in scores.items():
                if (metric not in all_scores or all_scores[metric] is None) and score is not None:
                    all_scores[metric] = score
        all_scores = _fix_specific_metrics_v2(all_scores, full_text)
        return _sort_by_nirf_order(all_scores)
    except Exception as e:
        print(f"Error in fallback extraction: {e}")
        return OrderedDict()

# ============================================================================
# PDF Data Extraction Functions
# ============================================================================

def extract_student_support_data(pdf_file):
    try:
        with pdfplumber.open(pdf_file) as pdf:
            first_page_text = pdf.pages[0].extract_text()
            college_name_match = re.search(r"Institute Name:\s*(.*?)\s*\[", first_page_text)
            college_id_match = re.search(r"\[(IR-[A-Z]-[A-Z]-\d+)\]", first_page_text)
            college_name = college_name_match.group(1).strip() if college_name_match else "Unknown"
            college_id = college_id_match.group(1).strip() if college_id_match else "Unknown"
            data = []
            s_no = 1
            table_found = False
            for page in pdf.pages:
                if table_found: break
                tables = page.extract_tables()
                for table in tables:
                    if not table: continue
                    header = [str(cell).replace('\n', ' ') if cell else '' for cell in table[0]]
                    required_headers = [
                        'Total Students', 'Economically Backward (Including male & female)',
                        'Socially Challenged (SC+ST+OBC Including male & female)',
                        'No. of students receiving full tuition fee reimbursement from the State and Central Government',
                        'No. of students receiving full tuition fee reimbursement from Institution Funds',
                        'No. of students receiving full tuition fee reimbursement from the Private Bodies',
                        'No. of students who are not receiving full tuition fee reimbursement'
                    ]
                    if all(h in header for h in required_headers):
                        table_found = True
                        try:
                            program_col_idx = 0
                            total_students_col_idx = header.index(required_headers[0])
                            eb_col_idx = header.index(required_headers[1])
                            sc_col_idx = header.index(required_headers[2])
                            gov_fee_col_idx = header.index(required_headers[3])
                            inst_fee_col_idx = header.index(required_headers[4])
                            pvt_fee_col_idx = header.index(required_headers[5])
                            no_fee_col_idx = header.index(required_headers[6])
                        except ValueError: continue
                        for row in table[1:]:
                            program_name_raw = row[program_col_idx]
                            if not program_name_raw or not program_name_raw.strip(): continue
                            program_name = program_name_raw.replace('\n', ' ').strip()
                            if program_name.startswith("UG [") or program_name.startswith("PG ["):
                                try:
                                    data.append({
                                        "S.No": s_no, "College Name": college_name, "College ID": college_id,
                                        "Program": program_name,
                                        "Total Students": int(row[total_students_col_idx].replace(',', '').strip()),
                                        "Economically Backward": int(row[eb_col_idx].replace(',', '').strip()),
                                        "Socially Challenged (SC+ST+OBC)": int(row[sc_col_idx].replace(',', '').strip()),
                                        "Reimbursed by Govt.": int(row[gov_fee_col_idx].replace(',', '').strip()),
                                        "Reimbursed by Institution": int(row[inst_fee_col_idx].replace(',', '').strip()),
                                        "Reimbursed by Private Bodies": int(row[pvt_fee_col_idx].replace(',', '').strip()),
                                        "Not Reimbursed": int(row[no_fee_col_idx].replace(',', '').strip())
                                    })
                                    s_no += 1
                                except (ValueError, TypeError, IndexError): continue
                        if table_found: break
    except Exception as e:
        st.error(f"An error occurred while processing the PDF: {e}")
        return pd.DataFrame()
    return pd.DataFrame(data)

def extract_total_first_year_and_lateral_students(pdf_bytes: bytes) -> pd.DataFrame:
    all_records = []
    try:
        with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
            for page in pdf.pages:
                tables = page.find_tables()
                for table in tables:
                    table_content = table.extract()
                    if not table_content or not table_content[0]: continue
                    header = [str(c or '').replace('\n', ' ') for c in table_content[0]]
                    try:
                        admitted_col_idx = [i for i, h in enumerate(header) if 'No. of first year students admitted in the year' in h][0]
                        lateral_col_idx_list = [i for i, h in enumerate(header) if 'admitted through Lateral entry' in h]
                        lateral_col_idx = lateral_col_idx_list[0] if lateral_col_idx_list else -1
                        year_col_idx = [i for i, h in enumerate(header) if 'Academic Year' in h][0]
                    except IndexError: continue
                    table_bbox = table.bbox
                    search_bbox = (table_bbox[0], max(0, table_bbox[1] - 40), table_bbox[2], table_bbox[1])
                    text_above = page.crop(search_bbox).extract_text()
                    program_name = "Unknown Program"
                    if text_above:
                        for line in text_above.split('\n'):
                            match = re.match(r'^(UG|PG)\s*\[\d+\s*Years? Program\(s\)\]', line)
                            if match:
                                program_name = match.group(0)
                                break
                    for row in table_content[1:]:
                        try:
                            academic_year = row[year_col_idx]
                            if not academic_year or not re.match(r'\d{4}-\d{2}', str(academic_year)): continue
                            first_year_admitted = int(str(row[admitted_col_idx]).replace(',', ''))
                            lateral_entry_admitted = 0
                            if lateral_col_idx != -1 and lateral_col_idx < len(row) and row[lateral_col_idx] is not None:
                                lateral_val = str(row[lateral_col_idx]).replace(',', '')
                                if lateral_val.isdigit():
                                    lateral_entry_admitted = int(lateral_val)
                            total_admitted = first_year_admitted + lateral_entry_admitted
                            all_records.append({
                                "Program Name": program_name, "Academic Year": academic_year,
                                "First Year Admitted": first_year_admitted,
                                "Lateral Entry Admitted": lateral_entry_admitted,
                                "Total Admitted": total_admitted
                            })
                        except (ValueError, IndexError, TypeError): continue
    except Exception as e:
        st.warning(f"An error occurred while extracting admission data: {e}")
    return pd.DataFrame(all_records)


def extract_phd_pursuing_total(pdf_bytes):
    full_time, part_time = 0, 0
    try:
        with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
            for page in pdf.pages:
                text = page.extract_text()
                if not text: continue
                if "Ph.D (Student pursuing doctoral program till" in text or "Ph.D Student Details" in text:
                    ft_match = re.search(r'Full Time\s+(\d+)', text)
                    if ft_match: full_time = int(ft_match.group(1))
                    pt_match = re.search(r'Part Time\s+(\d+)', text)
                    if pt_match: part_time = int(pt_match.group(1))
                    if full_time > 0 or part_time > 0: break
    except Exception as e:
        st.warning(f"PhD Pursuing extraction error: {e}")
    return full_time + part_time

def extract_phd_graduated_average(pdf_bytes):
    yearly_totals = []
    try:
        with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
            for page in pdf.pages:
                tables = page.extract_tables()
                if not tables: continue
                for table in tables:
                    if not table or len(table) < 2: continue
                    if "No. of Ph.D students graduated" not in " ".join([" ".join(map(str, row)) for row in table]): continue
                    header_row, years = [], []
                    for row in table:
                        if any(re.match(r'\d{4}-\d{2}', str(cell)) for cell in row):
                            header_row = [str(cell).replace('\n', ' ') for cell in row]
                            years = [h for h in header_row if re.match(r'\d{4}-\d{2}', h)]
                            break
                    if not years: continue
                    full_time_data, part_time_data = {}, {}
                    for row in table:
                        row_title = str(row[0]).strip()
                        if "Full Time" in row_title:
                            for i, year in enumerate(years):
                                try: full_time_data[year] = int(row[i+1])
                                except (ValueError, IndexError, TypeError): full_time_data[year] = 0
                        elif "Part Time" in row_title:
                            for i, year in enumerate(years):
                                try: part_time_data[year] = int(row[i+1])
                                except (ValueError, IndexError, TypeError): part_time_data[year] = 0
                    for year in years:
                        yearly_totals.append(full_time_data.get(year, 0) + part_time_data.get(year, 0))
                    break
    except Exception as e:
        st.warning(f"PhD Graduated extraction error: {e}")
    return round(sum(yearly_totals) / len(yearly_totals), 2) if yearly_totals else 0

def extract_int_from_str(s):
    if s is None: return None
    num = "".join(re.findall(r'\d', str(s)))
    try: return int(num)
    except: return None

def extract_phd_full_time_from_page2(pdf_bytes):
    try:
        with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
            if len(pdf.pages) < 2: return 0
            page1_text = pdf.pages[1].extract_text() or ""
            m = re.search(r'Full\s*Time[\s:–-]*([0-9,]+)', page1_text, re.IGNORECASE)
            if m: return int(m.group(1).replace(",", ""))
            return 0
    except Exception as e:
        st.warning(f"PhD Full Time (page 2) extraction error: {e}")
        return 0

def extract_student_demographics_from_strength_table(pdf_file) -> Tuple[int, int, int]:
    female_sum = 0
    other_state_sum = 0
    other_country_sum = 0
    table_found = False
    try:
        with pdfplumber.open(pdf_file) as pdf:
            for page in pdf.pages:
                if table_found: break
                tables = page.extract_tables()
                for table in tables:
                    if not table: continue
                    header = [str(cell).replace('\n', ' ') if cell else '' for cell in table[0]]
                    female_header = "No. of Female Students"
                    state_header = "Outside State (Including male & female)"
                    country_header = "Outside Country (Including male & female)"
                    if all(h in header for h in [female_header, state_header, country_header]):
                        table_found = True
                        try:
                            female_col_idx = header.index(female_header)
                            state_col_idx = header.index(state_header)
                            country_col_idx = header.index(country_header)
                        except ValueError:
                            table_found = False
                            continue
                        for row in table[1:]:
                            program_name_raw = row[0]
                            if not program_name_raw or not (str(program_name_raw).startswith("UG [") or str(program_name_raw).startswith("PG [")):
                                continue
                            try:
                                female_sum += int(row[female_col_idx].replace(',', '').strip())
                                other_state_sum += int(row[state_col_idx].replace(',', '').strip())
                                other_country_sum += int(row[country_col_idx].replace(',', '').strip())
                            except (ValueError, TypeError, IndexError):
                                continue
                        if table_found: break
    except Exception as e:
        st.warning(f"Error extracting student demographics: {e}")
    return female_sum, other_state_sum, other_country_sum

# =====================
# General Helper functions
# =====================
def format_as_lakhs(value):
    if not isinstance(value, (int, float)) or value == 0:
        return "N/A"
    try:
        lakhs_value = value / 100000
        return f"{lakhs_value:.2f} lakhs"
    except:
        return "N/A"

def extract_pdf_links_ordered(url):
    try:
        headers = {'User-Agent': 'Mozilla/5.0'}
        resp = requests.get(url, headers=headers, timeout=15, verify=False)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, 'html.parser')
        return [urljoin(url, a['href']) for a in soup.find_all('a', href=True) if a['href'].lower().endswith('.pdf')]
    except Exception as e:
        st.error(f"Failed to extract PDFs from URL: {e}")
        return []

def extract_img_links_ordered(url):
    try:
        headers = {'User-Agent': 'Mozilla/5.0'}
        resp = requests.get(url, headers=headers, timeout=15, verify=False)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, 'html.parser')
        return [urljoin(url, a['href']) for a in soup.find_all('a', href=True) if a['href'].lower().endswith(('.jpg', '.jpeg', '.png'))]
    except Exception as e:
        st.error(f"Failed to extract images from URL: {e}")
        return []

def download_file_bytes(url):
    try:
        headers = {'User-Agent': 'Mozilla/5.0'}
        resp = requests.get(url, headers=headers, timeout=15, verify=False)
        resp.raise_for_status()
        return resp.content
    except Exception as e:
        st.warning(f"Failed to download {url}: {e}")
        return None

def basename_no_ext(url):
    return os.path.splitext(os.path.basename(urlparse(url).path))[0].lower()

def pair_pdf_jpg(pdf_urls, jpg_urls):
    jpg_map = {basename_no_ext(url): url for url in jpg_urls}
    pairs = [(pdf_url, jpg_map.get(basename_no_ext(pdf_url))) for pdf_url in pdf_urls]
    return pairs

def extract_numeric_value(value_str):
    if pd.isna(value_str) or value_str == "": return 0
    cleaned = re.sub(r'[^\d.]', '', str(value_str))
    try: return float(cleaned)
    except: return 0

def get_data_value(df, field_variants, operation='avg', program_filter=None):
    if df is None or df.empty: return ""
    filtered_df = df
    if program_filter and 'ProgramName' in df.columns:
        filtered_df = df[df['ProgramName'].str.contains(program_filter, case=False, na=False)]
        if filtered_df.empty: filtered_df = df
    for variant in field_variants:
        if variant in filtered_df.columns:
            values = [extract_numeric_value(v) for v in filtered_df[variant] if pd.notna(v) and str(v).strip()]
            values = [v for v in values if v > 0]
            if values:
                if operation == 'avg': return round(sum(values) / len(values), 2)
                if operation == 'sum': return sum(values)
                if operation == 'first': return values[0]
    return ""

def round_if_numeric(value):
    if isinstance(value, (int, float)):
        return round(value)
    return value

# =====================
# Core Data Extraction Logic
# =====================
def extract_college_info_from_pdf(text):
    name_match = re.search(r'Institute Name:\s*(.*?)\s*\[', text)
    id_match = re.search(r'\[(IR-[A-Z]-[A-Z]-\d+)\]', text)
    return (name_match.group(1).strip() if name_match else "Unknown",
            id_match.group(1).strip() if id_match else "Unknown")

def extract_program_data_from_pdf(pdf_file):
    sanctioned, enrolled = {}, {}
    phd_ft, phd_pt = 0, 0
    try:
        with pdfplumber.open(pdf_file) as pdf:
            college_name, _ = extract_college_info_from_pdf(pdf.pages[0].extract_text() or "")
            for page in pdf.pages:
                for table_obj in (page.find_tables() or []):
                    table = table_obj.extract()
                    if not table or not table[0]: continue
                    text_above = (page.crop((0, max(0, table_obj.bbox[1] - 20), page.width, table_obj.bbox[1])).extract_text() or "")
                    header = [str(c or '').replace('\n', ' ') for c in table[0]]
                    if "Sanctioned (Approved) Intake" in text_above:
                        years = {y: i for i, y in enumerate(header) if re.match(r"\d{4}-\d{2}", y.strip())}
                        for row in table[1:]:
                            prog = str(row[0] or '').replace('\n', ' ').strip()
                            if prog.startswith(("UG", "PG")):
                                sanctioned[prog] = sum(int(str(row[i]).replace(',', '')) for i in years.values() if i < len(row) and str(row[i] or '').strip().isdigit())
                    if "Total Actual Student Strength" in text_above and "Total Students" in header:
                        total_idx = header.index("Total Students")
                        for row in table[1:]:
                            prog = str(row[0] or '').replace('\n', ' ').strip()
                            if prog.startswith(("UG", "PG")) and total_idx < len(row) and str(row[total_idx] or '').strip().isdigit():
                                enrolled[prog] = int(str(row[total_idx]).replace(',', ''))
                    if "ph.d (student pursuing doctoral program" in (page.crop(table_obj.bbox).extract_text() or "").lower():
                        for ln in (page.crop(table_obj.bbox).extract_text() or "").splitlines():
                            if "Full Time" in ln and (nums := re.findall(r"\d+", ln)): phd_ft = int(nums[0])
                            if "Part Time" in ln and (nums := re.findall(r"\d+", ln)): phd_pt = int(nums[0])
            lines = [{"ProgramName": p, "SanctionedIntake": sanctioned.get(p, 0), "Enrolled students": enrolled.get(p, 0)} for p in sorted(set(sanctioned) | set(enrolled))]
            if phd_ft or phd_pt: lines.append({"ProgramName": "Ph.D Program", "SanctionedIntake": "-", "Enrolled students": phd_ft + phd_pt})
            df = pd.DataFrame(lines)
            df['CollegeName'] = college_name
            return df
    except Exception: return pd.DataFrame()

def calculate_ss_score(program_df, phd_count):
    """
    Calculate SS score based on:
    UG = 12 marks
    PG = 3 marks
    PhD = 5 marks
    """

    ug_students = 0
    pg_students = 0

    if program_df is not None and not program_df.empty:
        for _, row in program_df.iterrows():
            program_name = str(row.get("ProgramName", "")).upper()
            students = row.get("Enrolled students", 0)

            if "UG" in program_name:
                ug_students += students
            elif "PG" in program_name:
                pg_students += students

    phd_students = phd_count if phd_count else 0

    total_students = ug_students + pg_students + phd_students

    if total_students == 0:
        return 0, ug_students, pg_students, phd_students

    # Weighted score
    ss_score = (
        (ug_students / total_students) * 12 +
        (pg_students / total_students) * 3 +
        (phd_students / total_students) * 5
    )

    return round(ss_score, 2), ug_students, pg_students, phd_students

def extract_college_record(pdf_bytes, jpg_bytes, idx):
    program_df, expenditure_df, placement_df, median_salary_df, phd_df, project_funding_df, student_ratio_df, student_location_df, student_support_df, university_exam_df = (pd.DataFrame(),)*10
    sanctioned_intake_sum, college_name = "", ""
    enrolled_students_sum, phd_pursuing_total, phd_full_time, combined_sum, faculty_count, phd_graduated_avg = 0, 0, 0, 0, 0, 0
    total_admitted_avg, total_students_support_table = 0, 0
    economically_backward_sum, socially_challenged_sum, reimbursed_gov_sum, reimbursed_inst_sum, reimbursed_pvt_sum, not_reimbursed_sum = 0, 0, 0, 0, 0, 0
    female_students_sum, other_state_sum, other_country_sum = 0, 0, 0

    if pdf_bytes:
        try:
            program_df = extract_program_data_from_pdf(BytesIO(pdf_bytes))
            if not program_df.empty:
                college_name = program_df['CollegeName'].iloc[0]
                program_df['SanctionedIntake'] = pd.to_numeric(program_df['SanctionedIntake'], errors='coerce').fillna(0)
                program_df['Enrolled students'] = pd.to_numeric(program_df['Enrolled students'], errors='coerce').fillna(0)
                ug_pg_df = program_df[~program_df['ProgramName'].str.contains('Ph.D', na=False)]
                sanctioned_intake_sum = int(ug_pg_df['SanctionedIntake'].sum())
                enrolled_students_sum = int(ug_pg_df['Enrolled students'].sum())

            expenditure_df = extract_expenditure_data(BytesIO(pdf_bytes))
            placement_df = extract_placement_data(BytesIO(pdf_bytes))
            median_salary_df = extract_median_salary_data(BytesIO(pdf_bytes))
            phd_df = extract_phd_graduated_data(BytesIO(pdf_bytes))
            project_funding_df = extract_project_funding_data(BytesIO(pdf_bytes))
            student_ratio_df = extract_student_ratio_data(BytesIO(pdf_bytes))
            student_location_df = extract_student_location_data(BytesIO(pdf_bytes))
            student_support_df = extract_student_support_data(BytesIO(pdf_bytes))
            university_exam_df = extract_university_exam_data(BytesIO(pdf_bytes))

            if not student_support_df.empty:
                total_students_support_table = student_support_df['Total Students'].sum()
                economically_backward_sum = student_support_df['Economically Backward'].sum()
                socially_challenged_sum = student_support_df['Socially Challenged (SC+ST+OBC)'].sum()
                reimbursed_gov_sum = student_support_df['Reimbursed by Govt.'].sum()
                reimbursed_inst_sum = student_support_df['Reimbursed by Institution'].sum()
                reimbursed_pvt_sum = student_support_df['Reimbursed by Private Bodies'].sum()
                not_reimbursed_sum = student_support_df['Not Reimbursed'].sum()

            female_students_sum, other_state_sum, other_country_sum = extract_student_demographics_from_strength_table(BytesIO(pdf_bytes))
            phd_pursuing_total = extract_phd_pursuing_total(pdf_bytes)
            phd_full_time = extract_phd_full_time_from_page2(pdf_bytes)
            phd_graduated_avg = extract_phd_graduated_average(pdf_bytes)
            combined_sum = enrolled_students_sum + phd_full_time

            admission_df = extract_total_first_year_and_lateral_students(pdf_bytes)
            if not admission_df.empty and 'Total Admitted' in admission_df.columns:
                total_admitted_sum = admission_df['Total Admitted'].sum()
                total_admitted_avg = total_admitted_sum / 3

        except Exception as e:
            st.warning(f"Error during PDF processing: {e}")

    scores = extract_all_nirf_scores(jpg_bytes) if jpg_bytes else {}
    # Override SS score using our custom logic
    ocr_ss = scores.get('SS', "")

# Calculate SS from data
    ss_calc, ug_students, pg_students, phd_students = calculate_ss_score(
      program_df, phd_pursuing_total
    )

    faculty_count = 0
    fsr_score = scores.get('FSR')
    if combined_sum > 0 and fsr_score is not None and isinstance(fsr_score, (int, float)) and fsr_score > 0:
        faculty_count = round((fsr_score * combined_sum) / 450.0)

    research_projects = get_data_value(project_funding_df, ['Total no. of Sponsored Projects'])
    consultancy_projects = get_data_value(project_funding_df, ['Total no. of Consultancy Projects'])

    avg_graduated_placement = ""
    avg_placed = ""
    avg_higher_studies = ""
    perc_placed = ""
    perc_higher_studies = ""

    if not placement_df.empty and all(col in placement_df.columns for col in ['ProgramName', 'Graduated', 'Placed', 'Higher Studies']):
        try:
            program_summary = placement_df.groupby('ProgramName').agg({
                'Graduated': 'sum', 'Placed': 'sum', 'Higher Studies': 'sum',
            }).reset_index()
            if not program_summary.empty:
                avg_graduated_placement = program_summary['Graduated'].mean()
                avg_placed = program_summary['Placed'].mean()
                avg_higher_studies = program_summary['Higher Studies'].mean()
                if isinstance(avg_graduated_placement, (int, float)) and avg_graduated_placement > 0:
                    if isinstance(avg_placed, (int, float)) and avg_placed > 0:
                        perc_placed = f"{(avg_placed / avg_graduated_placement * 100):.2f}%"
                    if isinstance(avg_higher_studies, (int, float)) and avg_higher_studies > 0:
                        perc_higher_studies = f"{(avg_higher_studies / avg_graduated_placement * 100):.2f}%"
        except Exception as e:
            st.warning(f"Error calculating program summary averages: {e}")
            avg_graduated_placement = get_data_value(placement_df, ['Graduated'], operation='avg')
            avg_placed = get_data_value(placement_df, ['Placed'], operation='avg')
            avg_higher_studies = get_data_value(placement_df, ['Higher Studies'], operation='avg')
            if isinstance(avg_graduated_placement, (int, float)) and avg_graduated_placement > 0:
                if isinstance(avg_placed, (int, float)) and avg_placed > 0:
                    perc_placed = f"{(avg_placed / avg_graduated_placement * 100):.2f}%"
                if isinstance(avg_higher_studies, (int, float)) and avg_higher_studies > 0:
                    perc_higher_studies = f"{(avg_higher_studies / avg_graduated_placement * 100):.2f}%"

    avg_exam_enrolled = get_data_value(university_exam_df, ['TotalAdmitted'], operation='avg')
    avg_exam_graduated = get_data_value(university_exam_df, ['Graduated'], operation='avg')
    perc_exam_graduated = ""
    if isinstance(avg_exam_enrolled, (int, float)) and avg_exam_enrolled > 0 and isinstance(avg_exam_graduated, (int, float)):
        perc_exam_graduated = f"{(avg_exam_graduated / avg_exam_enrolled * 100):.2f}%"
    ocr_ss = scores.get('SS', "")

    ss_calc, ug_students, pg_students, phd_students = calculate_ss_score(
        program_df, phd_pursuing_total
)
    data_record = {
        "S.No": idx, "Clg Name": college_name, "Sanctioned Intake": sanctioned_intake_sum,
        "Enrolled Students": round_if_numeric(enrolled_students_sum), "Ph.D.": phd_pursuing_total,
        "Total (Sum)": enrolled_students_sum + phd_pursuing_total,
        "SS (OCR)": ocr_ss,
        "SS (Calculated)": ss_calc,
        "UG Students": ug_students,
        "PG Students": pg_students,
        "PhD Students": phd_students,
        "Total No of Students (blank)": round_if_numeric(combined_sum),
        "Total No of Faculty (blank)": faculty_count, "Ratio (Students:Faculty)": "",
        "FSR Score": scores.get('FSR', ""), "Score (FQE)": scores.get('FQE', ""), "Faculty with PhD (blank)": "",
        "Capital Expenditure (avg)": get_data_value(expenditure_df, ['Capital Expenditure']),
        "Operational Expenditure (avg)": get_data_value(expenditure_df, ['Operational Expenditure']),
        "sum": (lambda x, y: x + y if isinstance(x, (int, float)) and isinstance(y, (int, float)) else "")(
            get_data_value(expenditure_df, ['Capital Expenditure']),
            get_data_value(expenditure_df, ['Operational Expenditure'])),
        "Expenditure per Student": "", "Score (FRU)": scores.get('FRU', ""),
        "No. of Research Projects (avg)": round(research_projects) if isinstance(research_projects, (int, float)) else research_projects,
        "Amount (avg)": get_data_value(project_funding_df, ['Total Sanctioned Amount']),
        "No. of Consultancy Projects (avg)": round(consultancy_projects) if isinstance(consultancy_projects, (int, float)) else consultancy_projects,
        "FPPP Score": scores.get('FPPP', ""), "Score (PU)": scores.get('PU', ""),
        "QP Score": scores.get('QP', ""), "IPR Score": scores.get('IPR', ""),
        "total students graduated (placement)": round_if_numeric(avg_graduated_placement),
        "no of graduating students placed": round_if_numeric(avg_placed),
        "percentage (placed)": perc_placed,
        "no of graduating students for higher studies": round_if_numeric(avg_higher_studies),
        "percentage (higher studies)": perc_higher_studies,
        "Score (GPH)": scores.get('GPH', ""),
        "total students enrolled (exam)": round_if_numeric(avg_exam_enrolled),
        "total students graduated (exam)": round_if_numeric(avg_exam_graduated),
        "percentage (exam)": perc_exam_graduated,
        "Score (GUE)": scores.get('GUE', ""),
        "Median Salary UG (avg)": get_data_value(median_salary_df, ['Median Salary'], program_filter='UG'),
        "Median Salary PG (avg)": get_data_value(median_salary_df, ['Median Salary'], program_filter='PG'),
        "Score (GMS)": scores.get('MS', ""),
        "PhD Students Graduated (avg)": round_if_numeric(phd_graduated_avg),
        "GPHD Score": scores.get('GPHD', ""),
        "Total Students (func, avg)": round_if_numeric(total_students_support_table),
        "No. of Students from Other States (avg)": round_if_numeric(other_state_sum),
        "No. of Students from Other Country (avg)": round_if_numeric(other_country_sum),
        "Score (RD)": scores.get('RD', ""),
        "Total Students (func2, avg)": round_if_numeric(total_students_support_table),
        "No. of Female Students (avg)": round_if_numeric(female_students_sum),
        "WD Score": scores.get('WD', ""),
        "Total Students (from Support Table)": round_if_numeric(total_students_support_table),
        "Economically Backward": economically_backward_sum,
        "Socially Challenged (SC+ST+OBC)": socially_challenged_sum,
        "Reimbursed by Govt.": reimbursed_gov_sum,
        "Reimbursed by Institution": reimbursed_inst_sum,
        "Reimbursed by Private Bodies": reimbursed_pvt_sum,
        "Not Reimbursed": not_reimbursed_sum,
        "ESCS Score": scores.get('ESCS', ""),
        "PCS Score": scores.get('PCS', ""),
        "PR Score": scores.get('PR', ""),
    }

    cap_exp, op_exp = data_record["Capital Expenditure (avg)"], data_record["Operational Expenditure (avg)"]
    if isinstance(cap_exp, (int, float)) and isinstance(op_exp, (int, float)) and enrolled_students_sum > 0:
        expenditure_val = (cap_exp + op_exp) / enrolled_students_sum
        data_record["Expenditure per Student"] = format_as_lakhs(expenditure_val)

    if faculty_count > 0:
        data_record["Ratio (Students:Faculty)"] = f"1:{int(round(combined_sum / faculty_count, 0))}"

    return data_record
def show_score_summary(df):
    if df.empty:
        st.warning("No data available.")
        return

    st.subheader("📊 Score Summary")

    col1, col2, col3 = st.columns(3)

    with col1:
        st.metric("Avg SS (OCR)", round(df["SS (OCR)"].mean(), 2))

    with col2:
        st.metric("Avg SS (Calculated)", round(df["SS (Calculated)"].mean(), 2))

    with col3:
        diff = (df["SS (OCR)"] - df["SS (Calculated)"]).mean()
        st.metric("Avg Difference", round(diff, 2))

    # Top college
    top_college = df.loc[df["SS (OCR)"].idxmax()]

    st.write("🏆 Top College (SS OCR):")
    st.write(top_college["Clg Name"])

    # Biggest mismatch
    df["SS Diff"] = abs(df["SS (OCR)"] - df["SS (Calculated)"])
    mismatch = df.loc[df["SS Diff"].idxmax()]

    st.write("⚠️ Highest SS Mismatch:")
    st.write(mismatch["Clg Name"])

# =====================
# Streamlit UI
# =====================

COL_ORDER = [
    "S.No", "Clg Name", "Sanctioned Intake", "Enrolled Students", "Ph.D.", "Total (Sum)", "SS (OCR)",
    "SS (Calculated)",
    "UG Students",
    "PG Students",
    "PhD Students",
    "Total No of Students (blank)", "Total No of Faculty (blank)", "Ratio (Students:Faculty)", "FSR Score", "Score (FQE)",
    "Faculty with PhD (blank)", "Capital Expenditure (avg)", "Operational Expenditure (avg)", "sum", "Expenditure per Student", "Score (FRU)",
    "No. of Research Projects (avg)", "Amount (avg)", "No. of Consultancy Projects (avg)", "FPPP Score", "Score (PU)", "QP Score", "IPR Score",
    "total students graduated (placement)", "no of graduating students placed", "percentage (placed)",
    "no of graduating students for higher studies", "percentage (higher studies)", "Score (GPH)",
    "total students enrolled (exam)", "total students graduated (exam)", "percentage (exam)", "Score (GUE)",
    "Median Salary UG (avg)", "Median Salary PG (avg)", "Score (GMS)", "PhD Students Graduated (avg)", "GPHD Score",
    "Total Students (func, avg)", "No. of Students from Other States (avg)", "No. of Students from Other Country (avg)", "Score (RD)",
    "Total Students (func2, avg)", "No. of Female Students (avg)", "WD Score",
    "Total Students (from Support Table)", "Economically Backward", "Socially Challenged (SC+ST+OBC)",
    "Reimbursed by Govt.", "Reimbursed by Institution", "Reimbursed by Private Bodies", "Not Reimbursed",
    "ESCS Score", "PCS Score", "PR Score"
]

def build_and_display_results(records):
    if not records:
        st.warning("No data could be extracted.")
        return
    df = pd.DataFrame(records)
    st.session_state["final_df"] = df
    for col in COL_ORDER:
        if col not in df.columns:
            df[col] = ""
    st.dataframe(df[COL_ORDER], use_container_width=True)
    excel_buffer = BytesIO()
    df[COL_ORDER].to_excel(excel_buffer, index=False, sheet_name="NIRF Data Report", engine="openpyxl")
    st.download_button(
        label="⬇️ Download Excel Report",
        data=excel_buffer.getvalue(),
        file_name=f"nirf_report_{pd.Timestamp.now().strftime('%Y%m%d_%H%M')}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    

def show_ss_breakdown_table(df):
    if df.empty:
        st.warning("No data available for SS Breakdown.")
        return

    required_cols = [
        "Clg Name",
        "SS (OCR)",
        "SS (Calculated)",
        "UG Students",
        "PG Students",
        "PhD Students"
    ]

    # Keep only available columns (safe)
    available_cols = [col for col in required_cols if col in df.columns]

    ss_df = df[available_cols].copy()

    st.subheader("📊 SS Breakdown Table")
    st.dataframe(ss_df, use_container_width=True)

# =====================
# Streamlit App Layout
# =====================
st.title("NIRF PDF + JPG Data Extractor")
tab1, tab2, tab3, tab4 = st.tabs([
    "Extract Data", "SS Breakdown", "Score Summary", "OCR Debug"
])

with tab1:
    mode = "From Webpage URL"  # Keep for structure
    st.subheader("Enter NIRF Webpage URL")

    url = st.text_input("NIRF Results Page URL")

    max_colleges = st.slider("Max colleges", 1, 100, 10)

    if st.button("Extract Data from URL"):
        if not url:
            st.warning("Please enter a URL")
        else:
            with st.spinner("Extracting data..."):
                records = []
                pdf_links = extract_pdf_links_ordered(url)
                jpg_links = extract_img_links_ordered(url)
                pairs = pair_pdf_jpg(pdf_links, jpg_links)
                pairs = pairs[:max_colleges]
                progress_bar = st.progress(0)
                status_text = st.empty()
                for idx, (pdf_url, jpg_url) in enumerate(pairs, start=1):
                    status_text.text(f"Processing {idx}/{len(pairs)}: {os.path.basename(pdf_url)}")
                    pdf_bytes = download_file_bytes(pdf_url)
                    jpg_bytes = download_file_bytes(jpg_url) if jpg_url else None
                    if pdf_bytes:
                        try:
                            records.append(extract_college_record(pdf_bytes, jpg_bytes, idx))
                        except Exception as e:
                            st.error(f"Error: {e}")
                    progress_bar.progress(idx / len(pairs))
                status_text.text("Processing complete!")
                build_and_display_results(records)

with tab2:
    if "final_df" in st.session_state:
        show_ss_breakdown_table(st.session_state["final_df"])
    else:
        st.info("Run extraction first to see SS breakdown.")

with tab3:
    if "final_df" in st.session_state:
        show_score_summary(st.session_state["final_df"])
    else:
        st.info("Run extraction first.")

with tab4:
    st.info("OCR Debug - Placeholder for debug information.")