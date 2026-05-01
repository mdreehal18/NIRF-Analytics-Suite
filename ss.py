"""
NIRF Engineering Rankings – Full Parameter Analyser
====================================================
Tabs:
  0. Extract Data       – scrape URL → raw combined table + Excel
  1. TLR                – SS / FSR / FQE / FRU sub-tables
  2. RP                 – PU / QP / IPR / FPPP sub-tables
  3. GO                 – GPH / GUE / GMS / GPHD sub-tables
  4. OI                 – RD / WD / ESCS / PCS sub-tables
  5. PR                 – Perception sub-table
  6. Predict            – upload a PDF → auto-extract → predict all scores
"""

import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

import streamlit as st
import pandas as pd
import numpy as np
import requests
import matplotlib.pyplot as plt
from io import BytesIO
from urllib.parse import urlparse, urljoin
from bs4 import BeautifulSoup
from PIL import Image, ImageEnhance, ImageFilter
import re, os, cv2, pdfplumber, joblib
from typing import Dict, Optional, List, Tuple
from collections import OrderedDict

# ── optional deps ─────────────────────────────────────────────────────────────
try:
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    TESSERACT_AVAILABLE = True
except Exception:
    TESSERACT_AVAILABLE = False

try:
    from ss_ml import NIRFPredictor, SCORE_MAX, SCORE_LABELS
    ML_AVAILABLE = True
except ImportError:
    ML_AVAILABLE = False

# ── modular extraction stubs (replaced when real modules present) ─────────────
try:
    from expenditure_tab        import extract_expenditure_data
    from student_ratio_tab      import extract_student_ratio_data
    from student_location_tab   import extract_student_location_data
    from project_funding_tab    import extract_project_funding_data
    from median_salary_tab      import extract_median_salary_data
    from phd_data_tab           import extract_phd_graduated_data
    from placement_data_tab     import extract_placement_data
    from university_exam_tab    import extract_university_exam_data
except ImportError:
    def _stub(_): return pd.DataFrame()
    extract_expenditure_data      = _stub
    extract_student_ratio_data    = _stub
    extract_student_location_data = _stub
    extract_project_funding_data  = _stub
    extract_median_salary_data    = _stub
    extract_phd_graduated_data    = _stub
    extract_placement_data        = _stub
    extract_university_exam_data  = _stub

# ═══════════════════════════════════════════════════════════════════════════════
# NIRF CONSTANTS  (Engineering 2025 methodology)
# ═══════════════════════════════════════════════════════════════════════════════
NIRF_METRICS_ORDER = [
    'SS','FSR','FQE','FRU','PU','QP','IPR','FPPP',
    'GPH','GUE','MS','GPHD','RD','WD','ESCS','PCS','PR'
]
SCORE_RANGES = {
    'SS':(0,20),'FSR':(0,30),'FQE':(0,20),'FRU':(0,30),
    'PU':(0,35),'QP':(0,40),'IPR':(0,15),'FPPP':(0,10),
    'GPH':(0,40),'GUE':(0,15),'MS':(0,25),'GPHD':(0,20),
    'RD':(0,30),'WD':(0,30),'ESCS':(0,20),'PCS':(0,20),'PR':(0,100)
}

# SS split weights — UG=12, PG=3, PhD=5  (total 20)
UG_WEIGHT  = 12
PG_WEIGHT  = 3
PHD_WEIGHT = 5

# FRU split weights
FRU_CE_WEIGHT = 7.5
FRU_OE_WEIGHT = 22.5



# ═══════════════════════════════════════════════════════════════════════════════
# SS helpers
# ═══════════════════════════════════════════════════════════════════════════════
def calc_ss_marks(ug_enrolled, pg_enrolled, phd_enrolled,
                  ug_sanctioned, pg_sanctioned, phd_sanctioned,
                  ocr_ss) -> Dict:
    """
    Calculate SS distribution using programme-specific weights.
    UG marks are capped at 12, PG at 3, PhD at 5, and final SS is the
    sum of utilisation-based contributions.
    """
    try:
        ocr_ss = float(ocr_ss) if ocr_ss not in ("", None) else 0.0
    except (ValueError, TypeError):
        ocr_ss = 0.0

    ug_enrolled = float(ug_enrolled) if ug_enrolled is not None else 0.0
    pg_enrolled = float(pg_enrolled) if pg_enrolled is not None else 0.0
    phd_enrolled = float(phd_enrolled) if phd_enrolled is not None else 0.0

    ug_util = min(ug_enrolled / float(ug_sanctioned), 1.0) if ug_sanctioned else 0.0
    pg_util = min(pg_enrolled / float(pg_sanctioned), 1.0) if pg_sanctioned else 0.0
    phd_util = min(phd_enrolled / float(phd_sanctioned), 1.0) if phd_sanctioned else 0.0

    ug_m = round(ug_util * UG_WEIGHT, 4)
    pg_m = round(pg_util * PG_WEIGHT, 4)
    phd_m = round(phd_util * PHD_WEIGHT, 4)
    final_ss = round(ug_m + pg_m + phd_m, 4)

    return {"ug_marks": ug_m, "pg_marks": pg_m,
            "phd_marks": phd_m, "final_ss": final_ss}


# ═══════════════════════════════════════════════════════════════════════════════
# FRU helpers
# ═══════════════════════════════════════════════════════════════════════════════
def calc_fru_marks(cap_exp, op_exp, total_students, ocr_fru) -> Dict:
    """
    Split OCR FRU score into CE Marks(7.5) and OE Marks(22.5).
    Formula: FRU = 7.5×f(BC) + 22.5×f(BO)
    """
    try:
        ocr_fru = float(ocr_fru) if ocr_fru not in ("", None) else 0.0
    except (ValueError, TypeError):
        ocr_fru = 0.0

    ce = float(cap_exp) if cap_exp not in ("", None) else 0.0
    oe = float(op_exp)  if op_exp  not in ("", None) else 0.0
    ts = float(total_students) if total_students else 1.0

    bc = ce / ts if ts > 0 else 0.0
    bo = oe / ts if ts > 0 else 0.0

    w_ce = bc * FRU_CE_WEIGHT
    w_oe = bo * FRU_OE_WEIGHT
    w_tot = w_ce + w_oe

    if w_tot <= 0:
        ce_m = round(ocr_fru * (FRU_CE_WEIGHT / (FRU_CE_WEIGHT + FRU_OE_WEIGHT)), 4)
        oe_m = round(ocr_fru - ce_m, 4)
    else:
        ce_m = round(ocr_fru * w_ce / w_tot, 4)
        oe_m = round(ocr_fru - ce_m, 4)

    exp_per_student = round((ce + oe) / ts, 2) if ts > 0 else 0.0

    return {
        "cap_exp": round(ce, 2),
        "op_exp":  round(oe, 2),
        "total_exp": round(ce + oe, 2),
        "exp_per_student": exp_per_student,
        "ce_pct": round(ce / (ce + oe) * 100, 2) if (ce + oe) > 0 else 0.0,
        "oe_pct": round(oe / (ce + oe) * 100, 2) if (ce + oe) > 0 else 0.0,
        "ce_marks": ce_m,
        "oe_marks": oe_m,
        "final_fru": round(ocr_fru, 4),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# OCR SCORE EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════════
def extract_all_nirf_scores(img_bytes: bytes) -> Dict[str, Optional[float]]:
    if not img_bytes or not TESSERACT_AVAILABLE:
        return OrderedDict()
    try:
        arr = np.frombuffer(img_bytes, np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return _extract_via_text_fallback(img_bytes)
        img   = _enhance_image(img)
        result = _extract_scores_from_table_region(img)
        if len([v for v in result.values() if v is not None]) < 7:
            fb = _extract_via_text_fallback(img_bytes)
            if len([v for v in fb.values() if v is not None]) > len([v for v in result.values() if v is not None]):
                result = fb
        return _sort_by_nirf_order(result)
    except Exception:
        return _extract_via_text_fallback(img_bytes)


def _enhance_image(img):
    gray     = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    denoised = cv2.fastNlMeansDenoising(gray, h=10)
    clahe    = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8,8))
    return cv2.cvtColor(clahe.apply(denoised), cv2.COLOR_GRAY2BGR)


def _extract_scores_from_table_region(img):
    h, _ = img.shape[:2]
    region   = img[int(h*0.15):]
    gray     = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
    scaled   = cv2.resize(gray, (gray.shape[1]*4, gray.shape[0]*4), interpolation=cv2.INTER_CUBIC)
    denoised = cv2.fastNlMeansDenoising(scaled, h=10)
    thresh   = cv2.adaptiveThreshold(denoised,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY,15,2)
    all_scores, all_text = {}, []
    for cfg in ['--psm 6 --oem 1','--psm 4 --oem 1','--psm 6 --oem 3','--psm 11 --oem 1']:
        txt = pytesseract.image_to_string(thresh, config=cfg)
        all_text.append(txt)
        for k,v in _parse_table_structure_v2(txt).items():
            if k not in all_scores or all_scores[k] is None: all_scores[k] = v
    txt_inv = pytesseract.image_to_string(cv2.bitwise_not(thresh), config='--psm 6 --oem 1')
    all_text.append(txt_inv)
    for k,v in _parse_table_structure_v2(txt_inv).items():
        if k not in all_scores or all_scores[k] is None: all_scores[k] = v
    return _fix_specific_metrics(all_scores, '\n'.join(all_text))


def _parse_table_structure_v2(text):
    scores = {}
    lines  = [l.strip() for l in text.split('\n') if l.strip()]
    mi, si = -1, -1
    for i, line in enumerate(lines):
        lu = line.upper()
        if sum(1 for m in NIRF_METRICS_ORDER if re.search(rf'\b{m}\b', lu)) >= 6:
            mi = i
            # Try to find a score line within next 8 lines (relaxed from 5)
            for j in range(i+1, min(len(lines), i+8)):
                nums = re.findall(r'\d+\.?\d*', lines[j])
                # Relaxed: don't require 'SCORE' keyword — 2024 images may not have it
                if len(nums) >= 8:
                    si = j; break
            if si > 0: break
    # Fallback: if metrics and scores are on separate lines anywhere in text
    if mi < 0 or si < 0:
        for i, line in enumerate(lines):
            nums = re.findall(r'\d+\.?\d*', line)
            if len(nums) >= 10:
                # Check if a nearby previous line contains metric names
                for k in range(max(0, i-5), i):
                    lu = lines[k].upper()
                    if sum(1 for m in NIRF_METRICS_ORDER if re.search(rf'\b{m}\b', lu)) >= 4:
                        mi = k; si = i; break
                if mi >= 0: break
    if mi >= 0 and si >= 0:
        scores = _align_metrics_to_scores(lines[mi], lines[si])
    return scores


def _align_metrics_to_scores(ml, sl):
    scores = {}
    mlu    = ml.upper()
    sm     = list(re.finditer(r'\d+\.?\d*', sl))
    svals  = [float(m.group()) for m in sm]
    spos   = [m.start() for m in sm]
    mpos   = []
    for metric in NIRF_METRICS_ORDER:
        m = re.search(rf'\b{metric}\b', mlu)
        if m: mpos.append((metric, m.start(), m.end()))
    mpos.sort(key=lambda x: x[1])
    for metric, s, e in mpos:
        mc = (s+e)/2
        if spos:
            ci = min(range(len(spos)), key=lambda i: abs(spos[i]-mc))
            score = svals[ci]
            if _is_valid_score(metric, score):
                scores[metric] = score
                svals.pop(ci); spos.pop(ci)
    return scores


def _is_valid_score(metric, score):
    lo, hi = SCORE_RANGES.get(metric, (0,100))
    return lo <= score <= hi


def _fix_specific_metrics(scores, full_text):
    fixes = {
        'SS':   [r'SS[\s:]+(\d+\.?\d*)', r'\bSS\b[^\d]*(\d+\.?\d*)'],
        'FSR':  [r'FSR[\s:]+(\d+\.?\d*)', r'\bFSR\b[^\d]*(\d+\.?\d*)'],
        'FQE':  [r'FQE[\s:]+(\d+\.?\d*)', r'\bFQE\b[^\d]*(\d+\.?\d*)'],
        'FRU':  [r'FRU[\s:]+(\d+\.?\d*)', r'\bFRU\b[^\d]*(\d+\.?\d*)'],
        'PU':   [r'PU[\s:]+(\d+\.?\d*)', r'\bPU\b[^\d]*(\d+\.?\d*)'],
        'QP':   [r'QP[\s:]+(\d+\.?\d*)', r'Q[PO0]\s+(\d+\.?\d*)'],
        'IPR':  [r'IPR[\s:]+(\d+\.?\d*)', r'\bIPR\b[^\d]*(\d+\.?\d*)'],
        'FPPP': [r'FPPP[\s:]+(\d+\.?\d*)', r'\bFPPP\b[^\d]*(\d+\.?\d*)'],
        'GPH':  [r'GPH[\s:]+(\d+\.?\d*)', r'\bGPH\b[^\d]*(\d+\.?\d*)'],
        'GUE':  [r'GUE[\s:]+(\d+\.?\d*)', r'\bGUE\b[^\d]*(\d+\.?\d*)'],
        'MS':   [r'\bMS[\s:]+(\d+\.?\d*)', r'M[S5]\s+(\d+\.?\d*)'],
        'GPHD': [r'GPHD[\s:]+(\d+\.?\d*)', r'\bGPHD\b[^\d]*(\d+\.?\d*)'],
        'RD':   [r'\bRD[\s:]+(\d+\.?\d*)', r'R[D0O]\s+(\d+\.?\d*)'],
        'WD':   [r'\bWD[\s:]+(\d+\.?\d*)', r'W[D0O]\s+(\d+\.?\d*)'],
        'ESCS': [r'ESCS[\s:]+(\d+\.?\d*)', r'ESC[S5]\s+(\d+\.?\d*)'],
        'PCS':  [r'PCS[\s:]+(\d+\.?\d*)', r'PC[S5]\s+(\d+\.?\d*)'],
        'PR':   [r'\bPR[\s:]+(\d+\.?\d*)', r'(\d{2}\.?\d*)\s*$'],
    }
    for metric, patterns in fixes.items():
        if scores.get(metric) is None:
            scores[metric] = _find_score_by_patterns(patterns, full_text, metric)
    return scores


def _find_score_by_patterns(patterns, text, metric):
    for p in patterns:
        for m in re.finditer(p, text, re.IGNORECASE|re.MULTILINE):
            try:
                score = float(m.group(1))
                if _is_valid_score(metric, score): return score
            except: continue
    return None


def _sort_by_nirf_order(scores):
    od = OrderedDict()
    for m in NIRF_METRICS_ORDER: od[m] = scores.get(m)
    return od


def _extract_via_text_fallback(img_bytes):
    if not TESSERACT_AVAILABLE: return OrderedDict()
    try:
        img = Image.open(BytesIO(img_bytes)).convert('RGB')
        img = img.filter(ImageFilter.SHARPEN)
        img = ImageEnhance.Contrast(img).enhance(2.5)
        img = ImageEnhance.Brightness(img).enhance(1.2)
        all_scores, full_text = {}, ""
        for cfg in ['--psm 6 --oem 1','--psm 4 --oem 1','--psm 3 --oem 1','--psm 11 --oem 1']:
            txt = pytesseract.image_to_string(img, config=cfg)
            full_text += "\n"+txt
            for k,v in _parse_table_structure_v2(txt).items():
                if (k not in all_scores or all_scores[k] is None) and v is not None:
                    all_scores[k] = v
        all_scores = _fix_specific_metrics(all_scores, full_text)
        return _sort_by_nirf_order(all_scores)
    except: return OrderedDict()


# ═══════════════════════════════════════════════════════════════════════════════
# PDF EXTRACTION HELPERS
# ═══════════════════════════════════════════════════════════════════════════════
def extract_college_info_from_pdf(text):
    nm = re.search(r'Institute Name:\s*(.*?)\s*\[', text)
    im = re.search(r'\[(IR-[A-Z]-[A-Z]-\d+)\]', text)
    return (nm.group(1).strip() if nm else "Unknown",
            im.group(1).strip() if im else "Unknown")


def extract_program_data_from_pdf(pdf_file):
    sanctioned, enrolled = {}, {}
    phd_ft = phd_pt = 0
    try:
        with pdfplumber.open(pdf_file) as pdf:
            college_name, _ = extract_college_info_from_pdf(pdf.pages[0].extract_text() or "")
            for page in pdf.pages:
                for tobj in (page.find_tables() or []):
                    table  = tobj.extract()
                    if not table or not table[0]: continue
                    above  = (page.crop((0,max(0,tobj.bbox[1]-20),page.width,tobj.bbox[1])).extract_text() or "")
                    header = [str(c or '').replace('\n',' ') for c in table[0]]
                    if "Sanctioned (Approved) Intake" in above:
                        all_years = [y for y in header if re.match(r"\d{4}-\d{2}", y.strip())]
                        latest_4 = sorted(all_years, reverse=True)[:4]
                        years = {y:i for i,y in enumerate(header) if y.strip() in latest_4}
                        for row in table[1:]:
                            prog = str(row[0] or '').replace('\n',' ').strip()
                            if prog.startswith(("UG","PG")):
                                sanctioned[prog] = sum(
                                    int(str(row[i]).replace(',',''))
                                    for i in years.values()
                                    if i < len(row) and str(row[i] or '').strip().isdigit()
                                )
                    if "Total Actual Student Strength" in above and "Total Students" in header:
                        ti = header.index("Total Students")
                        for row in table[1:]:
                            prog = str(row[0] or '').replace('\n',' ').strip()
                            if prog.startswith(("UG","PG")) and ti<len(row) and str(row[ti] or '').strip().isdigit():
                                enrolled[prog] = int(str(row[ti]).replace(',',''))
                    pt = (page.crop(tobj.bbox).extract_text() or "").lower()
                    if "ph.d (student pursuing doctoral program" in pt:
                        for ln in pt.splitlines():
                            if "full time" in ln and (ns:=re.findall(r"\d+",ln)): phd_ft=int(ns[0])
                            if "part time" in ln and (ns:=re.findall(r"\d+",ln)): phd_pt=int(ns[0])
            lines = [{"ProgramName":p,"SanctionedIntake":sanctioned.get(p,0),"EnrolledStudents":enrolled.get(p,0)}
                     for p in sorted(set(sanctioned)|set(enrolled))]
            if phd_ft or phd_pt:
                lines.append({"ProgramName":"Ph.D Program","SanctionedIntake":phd_ft+phd_pt,"EnrolledStudents":phd_ft+phd_pt})
            df = pd.DataFrame(lines)
            df['CollegeName'] = college_name
            return df
    except: return pd.DataFrame()


def extract_phd_pursuing_total(pdf_bytes):
    ft = pt = 0
    try:
        with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ""
                if "Ph.D (Student pursuing doctoral program till" in text or "Ph.D Student Details" in text:
                    m = re.search(r'Full Time\s+(\d+)', text)
                    if m: ft = int(m.group(1))
                    m = re.search(r'Part Time\s+(\d+)', text)
                    if m: pt = int(m.group(1))
                    if ft or pt: break
    except: pass
    return ft + pt


def extract_phd_full_time_from_page2(pdf_bytes):
    try:
        with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ""
                if "Ph.D" not in text:
                    continue
                for line in text.splitlines():
                    line_lower = line.lower()
                    # Must say "full time" but NOT "part time" on same line
                    if "full time" in line_lower and "part time" not in line_lower:
                        nums = re.findall(r'\d+', line)
                        if nums:
                            return int(nums[-1])  # last number on the line
    except:
        pass
    return 0


def extract_phd_graduated_average(pdf_bytes):
    yearly = []
    try:
        with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
            for page in pdf.pages:
                for table in (page.extract_tables() or []):
                    if not table or len(table)<2: continue
                    flat = " ".join([" ".join(map(str,r)) for r in table])
                    if "No. of Ph.D students graduated" not in flat: continue
                    years = []
                    for row in table:
                        if any(re.match(r'\d{4}-\d{2}',str(c)) for c in row):
                            years = [str(c) for c in row if re.match(r'\d{4}-\d{2}',str(c))]
                            break
                    if not years: continue
                    ft_d, pt_d = {}, {}
                    for row in table:
                        rt = str(row[0]).strip()
                        if "Full Time" in rt:
                            for i,y in enumerate(years):
                                try: ft_d[y]=int(row[i+1])
                                except: ft_d[y]=0
                        elif "Part Time" in rt:
                            for i,y in enumerate(years):
                                try: pt_d[y]=int(row[i+1])
                                except: pt_d[y]=0
                    for y in years: yearly.append(ft_d.get(y,0)+pt_d.get(y,0))
                    break
    except: pass
    return round(sum(yearly[:2])/len(yearly[:2]),2) if yearly else 0


def extract_student_demographics_from_strength_table(pdf_file):
    female=out_state=out_country=0
    try:
        with pdfplumber.open(pdf_file) as pdf:
            for page in pdf.pages:
                for table in (page.extract_tables() or []):
                    if not table: continue
                    header = [str(c or '').replace('\n',' ') for c in table[0]]
                    fh = "No. of Female Students"
                    sh = "Outside State (Including male & female)"
                    ch = "Outside Country (Including male & female)"
                    if all(h in header for h in [fh,sh,ch]):
                        fi,si,ci = header.index(fh),header.index(sh),header.index(ch)
                        for row in table[1:]:
                            p = str(row[0] or '')
                            if not (p.startswith("UG [") or p.startswith("PG [")): continue
                            try:
                                female     += int(row[fi].replace(',','').strip())
                                out_state  += int(row[si].replace(',','').strip())
                                out_country+= int(row[ci].replace(',','').strip())
                            except: pass
                        break
    except: pass
    return female, out_state, out_country


def extract_student_support_data(pdf_file):
    try:
        with pdfplumber.open(pdf_file) as pdf:
            first = pdf.pages[0].extract_text() or ""
            nm  = re.search(r'Institute Name:\s*(.*?)\s*\[', first)
            im  = re.search(r'\[(IR-[A-Z]-[A-Z]-\d+)\]', first)
            cname = nm.group(1).strip() if nm else "Unknown"
            cid   = im.group(1).strip() if im else "Unknown"
            data, s_no, done = [], 1, False
            for page in pdf.pages:
                if done: break
                for table in (page.extract_tables() or []):
                    if not table: continue
                    header = [str(c or '').replace('\n',' ') for c in table[0]]
                    req = ['Total Students','Economically Backward (Including male & female)',
                           'Socially Challenged (SC+ST+OBC Including male & female)',
                           'No. of students receiving full tuition fee reimbursement from the State and Central Government',
                           'No. of students receiving full tuition fee reimbursement from Institution Funds',
                           'No. of students receiving full tuition fee reimbursement from the Private Bodies',
                           'No. of students who are not receiving full tuition fee reimbursement']
                    if all(h in header for h in req):
                        done = True
                        idx  = {h: header.index(h) for h in req}
                        for row in table[1:]:
                            prog = str(row[0] or '').replace('\n',' ').strip()
                            if not (prog.startswith("UG [") or prog.startswith("PG [")): continue
                            try:
                                data.append({
                                    "S.No":s_no,"College Name":cname,"College ID":cid,"Program":prog,
                                    "Total Students":int(row[idx[req[0]]].replace(',','')),
                                    "Economically Backward":int(row[idx[req[1]]].replace(',','')),
                                    "Socially Challenged (SC+ST+OBC)":int(row[idx[req[2]]].replace(',','')),
                                    "Reimbursed by Govt.":int(row[idx[req[3]]].replace(',','')),
                                    "Reimbursed by Institution":int(row[idx[req[4]]].replace(',','')),
                                    "Reimbursed by Private Bodies":int(row[idx[req[5]]].replace(',','')),
                                    "Not Reimbursed":int(row[idx[req[6]]].replace(',',''))
                                })
                                s_no+=1
                            except: continue
                        break
    except Exception as e:
        st.error(f"Support table error: {e}")
        return pd.DataFrame()
    return pd.DataFrame(data)


# ═══════════════════════════════════════════════════════════════════════════════
# GENERAL HELPERS
# ═══════════════════════════════════════════════════════════════════════════════
def _safe_float(v):
    try: return float(str(v).replace(',','').strip()) if v not in ('',None) else 0.0
    except: return 0.0

def format_lakhs(v):
    """Convert raw rupee value to Lakhs string."""
    if not isinstance(v,(int,float)) or v==0: return "N/A"
    return f"{v/100000:.2f} L"

def to_lakhs(v):
    """Convert raw rupee value to Lakhs float."""
    if not isinstance(v,(int,float)) or v==0: return 0.0
    return round(v/100000, 2)

def extract_pdf_links_ordered(url):
    try:
        r = requests.get(url, headers={'User-Agent':'Mozilla/5.0'}, timeout=15, verify=False)
        r.raise_for_status()
        soup = BeautifulSoup(r.text,'html.parser')
        return [urljoin(url,a['href']) for a in soup.find_all('a',href=True) if a['href'].lower().endswith('.pdf')]
    except Exception as e:
        st.error(f"PDF link extraction failed: {e}"); return []

def extract_img_links_ordered(url):
    try:
        r = requests.get(url, headers={'User-Agent':'Mozilla/5.0'}, timeout=15, verify=False)
        r.raise_for_status()
        soup = BeautifulSoup(r.text,'html.parser')
        return [urljoin(url,a['href']) for a in soup.find_all('a',href=True)
                if a['href'].lower().endswith(('.jpg','.jpeg','.png'))]
    except Exception as e:
        st.error(f"Image link extraction failed: {e}"); return []

def download_file_bytes(url):
    try:
        r = requests.get(url, headers={'User-Agent':'Mozilla/5.0'}, timeout=15, verify=False)
        r.raise_for_status(); return r.content
    except: return None

def basename_no_ext(url):
    return os.path.splitext(os.path.basename(urlparse(url).path))[0].lower()

def pair_pdf_jpg(pdf_urls, jpg_urls):
    jmap = {basename_no_ext(u):u for u in jpg_urls}
    return [(p, jmap.get(basename_no_ext(p))) for p in pdf_urls]


def _parse_numeric_value(value):
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None

    # Normalize common currency markers and separators.
    text = text.replace(',', '')
    text = re.sub(r'[₹Rs\s]+', '', text, flags=re.I)

    # Handle Indian suffixes like L (Lakhs) and Cr (Crores).
    match = re.match(r'^(-?\d+(?:\.\d+)?)([lL])$', text)
    if match:
        return float(match.group(1)) * 100000.0
    match = re.match(r'^(-?\d+(?:\.\d+)?)([cC][rR])$', text)
    if match:
        return float(match.group(1)) * 10000000.0

    try:
        return float(text)
    except ValueError:
        return None


def get_data_value(df, field_variants, operation='avg', program_filter=None):
    if df is None or df.empty:
        return ""
    fdf = df
    if program_filter and 'ProgramName' in df.columns:
        fdf = df[df['ProgramName'].str.contains(program_filter, case=False, na=False)]
        if fdf.empty:
            fdf = df
    for v in field_variants:
        if v in fdf.columns:
            vals = []
            for x in fdf[v]:
                n = _parse_numeric_value(x)
                if n is not None and n > 0:
                    vals.append(n)
            if vals:
                if operation == 'avg':
                    return round(sum(vals) / len(vals), 2)
                if operation == 'sum':
                    return sum(vals)
                if operation == 'first':
                    return vals[0]
    return ""

def rnd(v):
    return round(v) if isinstance(v,(int,float)) else v

def extract_faculty_count_from_pdf(pdf_bytes):
    try:
        with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ""
                m = re.search(r'Number of faculty members entered\s+(\d+)', text, re.IGNORECASE)
                if m:
                    return int(m.group(1))
    except: pass
    return 0


# ═══════════════════════════════════════════════════════════════════════════════
# CORE RECORD EXTRACTOR
# ═══════════════════════════════════════════════════════════════════════════════
def extract_college_record(pdf_bytes, jpg_bytes, idx):
    college_name = ""
    ug_sanc = ug_enr = pg_sanc = pg_enr = phd_sanc = phd_enr = 0
    phd_ft = phd_pt = 0
    enrolled_sum = phd_pursuing = combined = faculty = 0
    phd_grad_avg = 0.0
    cap_exp = op_exp = research_proj = consult_proj = 0
    sponsor_amt = consult_amt = 0
    num_funding_agencies = num_client_orgs = 0
    avg_grad = avg_placed = avg_higher = ""
    perc_placed = perc_higher = ""
    avg_exam_enr = avg_exam_grad = ""
    perc_exam_grad = ""
    med_ug = med_pg = ""
    female = out_state = out_country = 0
    total_supp = eb_sum = sc_sum = rg_sum = ri_sum = rp_sum = nr_sum = 0
    # UG/PG specific placement metrics
    ug_total_students = pg_total_students = ""
    ug_grad = pg_grad = ""
    ug_placed = pg_placed = ""
    ug_higher = pg_higher = ""
    ug_perc_grad = pg_perc_grad = ""
    ug_perc_placed = pg_perc_placed = ""
    ug_perc_higher = pg_perc_higher = ""
    program_df = expenditure_df = placement_df = median_salary_df = pd.DataFrame()
    project_funding_df = university_exam_df = student_support_df = pd.DataFrame()

    if pdf_bytes:
        try:
            program_df = extract_program_data_from_pdf(BytesIO(pdf_bytes))
            if not program_df.empty:
                college_name = program_df['CollegeName'].iloc[0]
                program_df['SanctionedIntake'] = pd.to_numeric(program_df['SanctionedIntake'], errors='coerce').fillna(0)
                program_df['EnrolledStudents']  = pd.to_numeric(program_df['EnrolledStudents'],  errors='coerce').fillna(0)
                for _, row in program_df.iterrows():
                    pn = str(row['ProgramName']).upper()
                    si = row['SanctionedIntake']
                    en = row['EnrolledStudents']
                    if pn.startswith("UG"):    ug_sanc  += si; ug_enr  += en
                    elif pn.startswith("PG"):  pg_sanc  += si; pg_enr  += en
                    elif "PH.D" in pn or "PHD" in pn: phd_sanc += si; phd_enr += en
                ugpg = program_df[~program_df['ProgramName'].str.contains('Ph.D',na=False)]
                enrolled_sum = int(ugpg['EnrolledStudents'].sum())

            expenditure_df     = extract_expenditure_data(BytesIO(pdf_bytes))
            from placement_data_tab import extract_placement_and_admitted_data
            placement_df = extract_placement_and_admitted_data(BytesIO(pdf_bytes))
            median_salary_df   = extract_median_salary_data(BytesIO(pdf_bytes))
            project_funding_df = extract_project_funding_data(BytesIO(pdf_bytes))
            university_exam_df = extract_university_exam_data(BytesIO(pdf_bytes))
            student_support_df = extract_student_support_data(BytesIO(pdf_bytes))

            if not student_support_df.empty:
                total_supp = student_support_df['Total Students'].sum()
                eb_sum = student_support_df['Economically Backward'].sum()
                sc_sum = student_support_df['Socially Challenged (SC+ST+OBC)'].sum()
                rg_sum = student_support_df['Reimbursed by Govt.'].sum()
                ri_sum = student_support_df['Reimbursed by Institution'].sum()
                rp_sum = student_support_df['Reimbursed by Private Bodies'].sum()
                nr_sum = student_support_df['Not Reimbursed'].sum()

            female, out_state, out_country = extract_student_demographics_from_strength_table(BytesIO(pdf_bytes))
            phd_pursuing  = extract_phd_pursuing_total(pdf_bytes)
            phd_ft        = extract_phd_full_time_from_page2(pdf_bytes)
            phd_grad_avg  = extract_phd_graduated_average(pdf_bytes)
            combined      = enrolled_sum + phd_ft

            if phd_sanc == 0 and phd_pursuing > 0:
                phd_sanc = phd_pursuing; phd_enr = phd_ft or phd_pursuing

            cap_exp = _safe_float(get_data_value(
                expenditure_df[expenditure_df['Academic Year'] != '**Average**'].head(1),
                ['Capital Expenditure'], operation='first'))
            op_exp = _safe_float(get_data_value(
                expenditure_df[expenditure_df['Academic Year'] != '**Average**'].head(1),
                ['Operational Expenditure'], operation='first'))
            research_proj = get_data_value(project_funding_df, [
                'Total no. of Sponsored research Projects'
            ], operation='first')
            consult_proj = get_data_value(project_funding_df, [
                'Total no. of Consultancy Projects'
            ], operation='first')
            sponsor_amt = get_data_value(project_funding_df, [
                'Total Amount Received (Sponsored)'
            ], operation='first')
            consult_amt = get_data_value(project_funding_df, [
                'Total Amount Received (Consultancy)'
            ], operation='first')
            num_funding_agencies = get_data_value(project_funding_df, [
                'No. of Funding Agencies'
            ], operation='first')
            num_client_orgs = get_data_value(project_funding_df, [
                'No. of Client Organisations'
            ], operation='first')
            med_ug = get_data_value(median_salary_df, ['Median Salary'], program_filter='UG')
            med_pg = get_data_value(median_salary_df, ['Median Salary'], program_filter='PG')
            
            sponsor_amt = round(sponsor_amt / 100000, 2) if isinstance(sponsor_amt, (int, float)) and sponsor_amt else sponsor_amt
            consult_amt = round(consult_amt / 100000, 2) if isinstance(consult_amt, (int, float)) and consult_amt else consult_amt

            if not placement_df.empty and all(c in placement_df.columns for c in ['ProgramName','Graduated','Placed','Higher Studies']):
                try:
                    placement_df = placement_df.copy()
                    placement_df['ProgramType'] = placement_df['ProgramName'].astype(str).str.upper().str.extract(r'^(UG|PG)', expand=False).fillna('')
                    placement_df['Graduated'] = pd.to_numeric(placement_df['Graduated'], errors='coerce')
                    placement_df['Placed'] = pd.to_numeric(placement_df['Placed'], errors='coerce')
                    placement_df['Higher Studies'] = pd.to_numeric(placement_df['Higher Studies'], errors='coerce')
                    placement_df['TotalAdmitted'] = pd.to_numeric(placement_df.get('TotalAdmitted', pd.Series([np.nan] * len(placement_df))), errors='coerce')

                    for program in ['UG', 'PG']:
                        subset = placement_df[placement_df['ProgramType'] == program]
                        if not subset.empty:
                            try:
                                avg_total = subset['TotalAdmitted'].dropna().mean()
                                avg_grad_prog = subset['Graduated'].astype(float).mean()
                                avg_placed_prog = subset['Placed'].astype(float).mean()
                                avg_higher_prog = subset['Higher Studies'].astype(float).mean()

                                if isinstance(avg_total, (int, float)) and not np.isnan(avg_total):
                                    if program == 'UG':
                                        ug_total_students = round(avg_total, 2)
                                    else:
                                        pg_total_students = round(avg_total, 2)

                                if isinstance(avg_grad_prog, (int, float)) and not np.isnan(avg_grad_prog):
                                    if program == 'UG':
                                        ug_grad = round(avg_grad_prog, 2)
                                    else:
                                        pg_grad = round(avg_grad_prog, 2)

                                if isinstance(avg_placed_prog, (int, float)) and not np.isnan(avg_placed_prog):
                                    if program == 'UG':
                                        ug_placed = round(avg_placed_prog, 2)
                                    else:
                                        pg_placed = round(avg_placed_prog, 2)

                                if isinstance(avg_higher_prog, (int, float)) and not np.isnan(avg_higher_prog):
                                    if program == 'UG':
                                        ug_higher = round(avg_higher_prog, 2)
                                    else:
                                        pg_higher = round(avg_higher_prog, 2)

                                if avg_total and avg_total > 0:
                                    perc_grad_prog = f"{avg_grad_prog/avg_total*100:.2f}%"
                                else:
                                    perc_grad_prog = ""
                                if avg_grad_prog and avg_grad_prog > 0:
                                    perc_placed_prog = f"{avg_placed_prog/avg_grad_prog*100:.2f}%"
                                    perc_higher_prog = f"{avg_higher_prog/avg_grad_prog*100:.2f}%"
                                else:
                                    perc_placed_prog = ""
                                    perc_higher_prog = ""

                                if program == 'UG':
                                    ug_perc_grad = perc_grad_prog
                                    ug_perc_placed = perc_placed_prog
                                    ug_perc_higher = perc_higher_prog
                                else:
                                    pg_perc_grad = perc_grad_prog
                                    pg_perc_placed = perc_placed_prog
                                    pg_perc_higher = perc_higher_prog
                            except Exception:
                                pass

                    ps = placement_df.groupby('ProgramType').agg({'Graduated':'mean','Placed':'mean','Higher Studies':'mean'}).reset_index()
                    if not ps.empty:
                        avg_grad = placement_df['Graduated'].mean()
                        avg_placed = placement_df['Placed'].mean()
                        avg_higher = placement_df['Higher Studies'].mean()
                        if isinstance(avg_grad,(int,float)) and avg_grad > 0:
                            if isinstance(avg_placed,(int,float)) and avg_placed>0:
                                perc_placed = f"{avg_placed/avg_grad*100:.2f}%"
                            if isinstance(avg_higher,(int,float)) and avg_higher>0:
                                perc_higher = f"{avg_higher/avg_grad*100:.2f}%"
                except: pass

            avg_exam_enr  = get_data_value(university_exam_df, ['TotalAdmitted'], operation='avg')
            avg_exam_grad = get_data_value(university_exam_df, ['Graduated'],     operation='avg')
            if isinstance(avg_exam_enr,(int,float)) and avg_exam_enr>0 and isinstance(avg_exam_grad,(int,float)):
                perc_exam_grad = f"{avg_exam_grad/avg_exam_enr*100:.2f}%"

        except Exception as e:
            st.warning(f"PDF processing error: {e}")

    scores  = extract_all_nirf_scores(jpg_bytes) if jpg_bytes else {}
    fsr_val = scores.get('FSR')
    faculty = extract_faculty_count_from_pdf(pdf_bytes)
    if not faculty and combined > 0 and isinstance(fsr_val,(int,float)) and fsr_val > 0:
        faculty = round((fsr_val * combined) / 450.0)

    ocr_ss  = scores.get('SS', 0) or 0
    if ocr_ss and float(ocr_ss) > 0:
        ug_m  = round(min(ug_enr/ug_sanc, 1.0) * 12, 4) if ug_sanc else 0
        pg_m  = round(min(pg_enr/pg_sanc, 1.0) * 3,  4) if pg_sanc else 0
        ss_res = {
            "ug_marks":  ug_m,
            "pg_marks":  pg_m,
            "phd_marks": round(float(ocr_ss) - ug_m - pg_m, 4),
            "final_ss":  float(ocr_ss),
        }
    else:
        ss_res = calc_ss_marks(
            ug_enr, pg_enr, phd_ft,
            ug_sanc, pg_sanc, phd_sanc,
            ocr_ss,
        )

    ocr_fru = scores.get('FRU', 0) or 0
    fru_res = calc_fru_marks(cap_exp, op_exp, enrolled_sum or 1, ocr_fru)

    # FSR: Total Students = Sanctioned Intake (ug_sanc + pg_sanc)
    fsr_total_students = int(ug_sanc + pg_sanc)
    ratio_str = f"1:{int(round(fsr_total_students/faculty,0))}" if faculty > 0 and fsr_total_students > 0 else ""
    exp_per_s = format_lakhs((cap_exp + op_exp) / enrolled_sum) if enrolled_sum > 0 else "N/A"

    # Compute % enrollment (capped at 100%)
    ug_enr_pct  = min(round(ug_enr  / ug_sanc  * 100, 2) if ug_sanc  > 0 else 0.0, 100.0)
    pg_enr_pct  = min(round(pg_enr  / pg_sanc  * 100, 2) if pg_sanc  > 0 else 0.0, 100.0)
    # PhD: total enrolled = full-time + part-time
    phd_total_enrolled = phd_ft + (phd_pursuing - phd_ft if phd_pursuing > phd_ft else 0)
    if phd_total_enrolled == 0:
        phd_total_enrolled = phd_enr

    return {
        "idx": idx,
        "college_name": college_name,
        # SS
        "ug_sanc": int(ug_sanc), "ug_enr": int(ug_enr), "ug_enr_pct": ug_enr_pct,
        "pg_sanc": int(pg_sanc), "pg_enr": int(pg_enr), "pg_enr_pct": pg_enr_pct,
        "phd_total_enrolled": int(phd_total_enrolled),
        "ug_marks":  ss_res["ug_marks"],
        "pg_marks":  ss_res["pg_marks"],
        "phd_marks": ss_res["phd_marks"],
        "final_ss":  ss_res["final_ss"],
        "ocr_ss":    ocr_ss,
        # FSR — Total Students = Sanctioned Intake
        "fsr_total_students": fsr_total_students,
        "combined_students": combined,
        "faculty_count": faculty,
        "ratio_str": ratio_str,
        "fsr_score": scores.get('FSR', ""),
        # FQE
        "fqe_score": scores.get('FQE', ""),
        # FRU — values in Lakhs
        "cap_exp_l": to_lakhs(cap_exp), "op_exp_l": to_lakhs(op_exp),
        "total_exp_l": to_lakhs(cap_exp + op_exp),
        "cap_exp": cap_exp, "op_exp": op_exp,
        "ce_pct": fru_res["ce_pct"], "oe_pct": fru_res["oe_pct"],
        "ce_marks": fru_res["ce_marks"], "oe_marks": fru_res["oe_marks"],
        "exp_per_student": exp_per_s,
        "fru_score": scores.get('FRU', ""),
        # TLR total
        "tlr_total": sum(v for v in [scores.get('SS',0),scores.get('FSR',0),scores.get('FQE',0),scores.get('FRU',0)] if isinstance(v,(int,float))),
        # RP
        "pu_score":   scores.get('PU', ""),
        "qp_score":   scores.get('QP', ""),
        "ipr_score":  scores.get('IPR', ""),
        "fppp_score": scores.get('FPPP', ""),
        "research_projects": rnd(research_proj),
        "num_funding_agencies": rnd(num_funding_agencies),
        "sponsor_amt": sponsor_amt,
        "consult_proj": rnd(consult_proj),
        "num_client_orgs": rnd(num_client_orgs),
        "consult_amt": consult_amt,
        "rp_total": sum(v for v in [scores.get('PU',0),scores.get('QP',0),scores.get('IPR',0),scores.get('FPPP',0)] if isinstance(v,(int,float))),
        # GO — GPH with detailed columns
        "avg_grad": rnd(avg_grad), "avg_placed": rnd(avg_placed), "perc_placed": perc_placed,
        "avg_higher": rnd(avg_higher), "perc_higher": perc_higher,
        "ug_total_students": ug_total_students, "pg_total_students": pg_total_students,
        "ug_grad": ug_grad, "pg_grad": pg_grad,
        "ug_placed": ug_placed, "pg_placed": pg_placed,
        "ug_higher": ug_higher, "pg_higher": pg_higher,
        "ug_perc_grad": ug_perc_grad, "pg_perc_grad": pg_perc_grad,
        "ug_perc_placed": ug_perc_placed, "pg_perc_placed": pg_perc_placed,
        "ug_perc_higher": ug_perc_higher, "pg_perc_higher": pg_perc_higher,
        "gph_score": scores.get('GPH', ""),
        "avg_exam_enr": rnd(avg_exam_enr), "avg_exam_grad": rnd(avg_exam_grad), "perc_exam_grad": perc_exam_grad,
        "gue_score": scores.get('GUE', ""),
        "med_ug": med_ug, "med_pg": med_pg,
        "gms_score": scores.get('MS', ""),
        "phd_grad_avg": rnd(phd_grad_avg),
        "gphd_score": scores.get('GPHD', ""),
        "go_total": sum(v for v in [scores.get('GPH',0),scores.get('GUE',0),scores.get('MS',0),scores.get('GPHD',0)] if isinstance(v,(int,float))),
        # OI
        "total_enrolled": enrolled_sum + phd_pursuing,
        "out_state": out_state, "out_country": out_country,
        "rd_score": scores.get('RD', ""),
        "female_students": female,
        "wd_score": scores.get('WD', ""),
        "total_supp": total_supp, "eb_sum": eb_sum, "sc_sum": sc_sum,
        "rg_sum": rg_sum, "ri_sum": ri_sum, "rp_sum": rp_sum, "nr_sum": nr_sum,
        "escs_score": scores.get('ESCS', ""),
        "pcs_score": scores.get('PCS', ""),
        "oi_total": sum(v for v in [scores.get('RD',0),scores.get('WD',0),scores.get('ESCS',0),scores.get('PCS',0)] if isinstance(v,(int,float))),
        # PR
        "pr_score": scores.get('PR', ""),
        # Overall
        "overall": "",
        # Raw for extract table
        "phd_sanc": int(phd_sanc), "phd_enr": int(phd_enr),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE BUILDERS  — one per sub-parameter
# ═══════════════════════════════════════════════════════════════════════════════

# ── TLR ───────────────────────────────────────────────────────────────────────
def build_ss_table(records):
    """
    SS table:
    - UG marks max = 12 (fixed)
    - After each program: add % Enrollment = (Enrolled/Sanctioned)*100, capped at 100%
    - PhD: no Sanctioned/Enrolled separately; only Total Enrolled (FT+PT)
    """
    rows = []
    for r in records:
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "UG Sanctioned": r["ug_sanc"],
            "UG Enrolled": r["ug_enr"],
            "UG % Enrollment": r["ug_enr_pct"],
            "UG Marks(12)": r["ug_marks"],
            "PG Sanctioned": r["pg_sanc"],
            "PG Enrolled": r["pg_enr"],
            "PG % Enrollment": r["pg_enr_pct"],
            "PG Marks(3)": r["pg_marks"],
            "PhD Total Enrolled (FT+PT)": r["phd_total_enrolled"],
            "PhD Marks(5)": r["phd_marks"],
            "Final SS Score": r["final_ss"],
        })
    return pd.DataFrame(rows)


def build_fsr_table(records):
    """
    FSR table:
    - Total Students (N) = Sanctioned Intake (not enrolled)
    """
    rows = []
    for r in records:
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "Total Students (N) = Sanctioned Intake": r["fsr_total_students"],
            "Faculty Count (F)": r["faculty_count"],
            "F/N Ratio": r["ratio_str"],
            "FSR Score (30)": r["fsr_score"],
        })
    return pd.DataFrame(rows)


def build_fqe_table(records):
    rows = []
    for r in records:
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "FQE Score (20)": r["fqe_score"],
        })
    return pd.DataFrame(rows)


def build_fru_table(records):
    """
    FRU table with expenditure values in Lakhs.
    """
    rows = []
    for r in records:
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "Capital Expenditure (Lakhs)": r["cap_exp_l"],
            "% of Capital Expenditure": r["ce_pct"],
            "CE Marks(7.5)": r["ce_marks"],
            "Operational Expenditure (Lakhs)": r["op_exp_l"],
            "% of Operational Expenditure": r["oe_pct"],
            "OE Marks(22.5)": r["oe_marks"],
            "Total Expenditure (Lakhs)": r["total_exp_l"],
            "Total Enrolled Students": r["combined_students"],
            "Expenditure Per Student": r["exp_per_student"],
            "FRU (OCR)": r["fru_score"],
        })
    return pd.DataFrame(rows)


# ── RP ────────────────────────────────────────────────────────────────────────
def build_pu_table(records):
    """
    PU table — remove No. of Research Projects and Sponsored Amount columns.
    """
    rows = []
    for r in records:
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "PU Score (35)": r["pu_score"],
        })
    return pd.DataFrame(rows)


def build_qp_table(records):
    rows = []
    for r in records:
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "QP Score (40)": r["qp_score"],
        })
    return pd.DataFrame(rows)


def build_ipr_table(records):
    """
    IPR table — remove No. of Consultancy Projects column.
    """
    rows = []
    for r in records:
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "IPR Score (15)": r["ipr_score"],
        })
    return pd.DataFrame(rows)


def build_fppp_table(records):
    """
    FPPP table — structure per Excel image:
    S.no | Institute Name | No. of Sponsored Projects | No. of Funding agencies |
    Amount Received | No. of consultancy projects | No. of client organisations |
    Consultancy amount | Score
    """
    rows = []
    for r in records:
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "No. of Sponsored Projects": r["research_projects"],
            "No. of Funding Agencies": r["num_funding_agencies"],
            "Amount Received": r["sponsor_amt"],
            "No. of Consultancy Projects": r["consult_proj"],
            "No. of Client Organisations": r["num_client_orgs"],
            "Consultancy Amount": r["consult_amt"],
            "FPPP Score (10)": r["fppp_score"],
        })
    return pd.DataFrame(rows)


# ── GO ────────────────────────────────────────────────────────────────────────
def build_gph_table(records):
    """
    GPH table — structure per Excel image:
    S.no | Institute Name | Program Name (UG/PG) |
    Total students(avg) | No. of students Graduated(avg) | % of Graduation |
    No. of students placed(avg) | % of placement (out of graduated students) |
    Higher Studies(avg) | % of Higher studies (out of graduated) | Score

    Total students = (Sum of First-Year Intake + Lateral Entry Students) / 3
    """
    rows = []
    for r in records:
        # UG row
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "Program Name (UG/PG)": "UG",
            "Total Students (avg)": r.get("ug_total_students", ""),
            "No. of Students Graduated (avg)": r.get("ug_grad", ""),
            "% of Graduation": r.get("ug_perc_grad", ""),
            "No. of Students Placed (avg)": r.get("ug_placed", ""),
            "% of Placement (out of graduated)": r.get("ug_perc_placed", ""),
            "Higher Studies (avg)": r.get("ug_higher", ""),
            "% of Higher Studies (out of graduated)": r.get("ug_perc_higher", ""),
            "GPH Score (40)": r["gph_score"],
        })
        rows.append({
            "S.No": "",
            "Institute Name": "",
            "Program Name (UG/PG)": "PG",
            "Total Students (avg)": r.get("pg_total_students", ""),
            "No. of Students Graduated (avg)": r.get("pg_grad", ""),
            "% of Graduation": r.get("pg_perc_grad", ""),
            "No. of Students Placed (avg)": r.get("pg_placed", ""),
            "% of Placement (out of graduated)": r.get("pg_perc_placed", ""),
            "Higher Studies (avg)": r.get("pg_higher", ""),
            "% of Higher Studies (out of graduated)": r.get("pg_perc_higher", ""),
            "GPH Score (40)": r["gph_score"],
        })
    return pd.DataFrame(rows)


def build_gue_table(records):
    rows = []
    for r in records:
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "Students Enrolled in Exam (avg)": r["avg_exam_enr"],
            "Students Graduated (avg)": r["avg_exam_grad"],
            "Pass % (Ng)": r["perc_exam_grad"],
            "GUE Score (15)": r["gue_score"],
        })
    return pd.DataFrame(rows)


def build_gms_table(records):
    rows = []
    for r in records:
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "Median Salary UG (avg)": r["med_ug"],
            "Median Salary PG (avg)": r["med_pg"],
            "GMS Score (25)": r["gms_score"],
        })
    return pd.DataFrame(rows)


def build_gphd_table(records):
    rows = []
    for r in records:
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "PhD Students Graduated (avg, 3yr)": r["phd_grad_avg"],
            "GPHD Score (20)": r["gphd_score"],
        })
    return pd.DataFrame(rows)


# ── OI ────────────────────────────────────────────────────────────────────────
def build_rd_table(records):
    rows = []
    for r in records:
        ts = r["total_enrolled"] or 1
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "Total Enrolled": r["total_enrolled"],
            "From Other States": r["out_state"],
            "% Other States": f"{r['out_state']/ts*100:.2f}%" if ts else "—",
            "From Other Countries": r["out_country"],
            "% Other Countries": f"{r['out_country']/ts*100:.2f}%" if ts else "—",
            "RD Score (30)": r["rd_score"],
        })
    return pd.DataFrame(rows)


def build_wd_table(records):
    rows = []
    for r in records:
        ts = r["total_enrolled"] or 1
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "Total Enrolled": r["total_enrolled"],
            "Female Students": r["female_students"],
            "% Women Students (NWS)": f"{r['female_students']/ts*100:.2f}%" if ts else "—",
            "WD Score (30)": r["wd_score"],
        })
    return pd.DataFrame(rows)


def build_escs_table(records):
    rows = []
    for r in records:
        ts = r["total_supp"] or 1
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "Total Students (Support Table)": r["total_supp"],
            "Economically Backward": r["eb_sum"],
            "Socially Challenged (SC+ST+OBC)": r["sc_sum"],
            "Reimbursed by Govt.": r["rg_sum"],
            "Reimbursed by Institution": r["ri_sum"],
            "Reimbursed by Private Bodies": r["rp_sum"],
            "Not Reimbursed": r["nr_sum"],
            "% Full Reimb. (Nesc)": f"{(r['rg_sum']+r['ri_sum']+r['rp_sum'])/ts*100:.2f}%" if ts else "—",
            "ESCS Score (20)": r["escs_score"],
        })
    return pd.DataFrame(rows)


def build_pcs_table(records):
    rows = []
    for r in records:
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "PCS Score (20)": r["pcs_score"],
        })
    return pd.DataFrame(rows)


# ── PR ────────────────────────────────────────────────────────────────────────
def build_pr_table(records):
    rows = []
    for r in records:
        rows.append({
            "S.No": r["idx"],
            "Institute Name": r["college_name"],
            "PR Score (100)": r["pr_score"],
        })
    return pd.DataFrame(rows)


# ── Summary ───────────────────────────────────────────────────────────────────
def build_summary_table(records):
    rows = []
    for r in records:
        rows.append({
            "S.No": r["idx"], "Institute Name": r["college_name"],
            "SS(20)": r["final_ss"], "FSR(30)": r["fsr_score"],
            "FQE(20)": r["fqe_score"], "FRU(30)": r["fru_score"],
            "TLR Total(100)": r["tlr_total"],
            "PU(35)": r["pu_score"], "QP(40)": r["qp_score"],
            "IPR(15)": r["ipr_score"], "FPPP(10)": r["fppp_score"],
            "RP Total(100)": r["rp_total"],
            "GPH(40)": r["gph_score"], "GUE(15)": r["gue_score"],
            "GMS(25)": r["gms_score"], "GPHD(20)": r["gphd_score"],
            "GO Total(100)": r["go_total"],
            "RD(30)": r["rd_score"], "WD(30)": r["wd_score"],
            "ESCS(20)": r["escs_score"], "PCS(20)": r["pcs_score"],
            "OI Total(100)": r["oi_total"],
            "PR(100)": r["pr_score"],
        })
    return pd.DataFrame(rows)


# ═══════════════════════════════════════════════════════════════════════════════
# DISPLAY HELPERS
# ═══════════════════════════════════════════════════════════════════════════════
def show_sub_table(df, title, formula_note="", max_score=None, score_col=None, height=350):
    """Display a sub-parameter table with optional colour coding on score column."""
    st.markdown(f"**{title}**" + (f"  —  `{formula_note}`" if formula_note else ""))
    if df.empty:
        st.info("No data extracted yet.")
        return
    styled = df.copy()
    if score_col and score_col in styled.columns and max_score:
        def colour(v):
            v = pd.to_numeric(v, errors='coerce')
            if pd.isna(v): return "background-color: #f0f0f0"
            pct = v / max_score
            r = int(255 * (1 - pct)); g = int(200 * pct)
            return f"background-color: rgba({r},{g},80,0.35)"
        st.dataframe(
            styled.style.apply(
                lambda col: [colour(v) if col.name == score_col else "" for v in col],
                axis=0
            ),
            use_container_width=True, height=height, hide_index=True
        )
    else:
        st.dataframe(styled, use_container_width=True, height=height, hide_index=True)


def show_table_with_add_row(df, table_key, title, formula_note="", max_score=None, score_col=None, height=350):
    """
    Display a sub-parameter table with a '+' button at the bottom for manual entry.
    """
    show_sub_table(df, title, formula_note, max_score, score_col, height)

    if st.button(f"➕ Add Row to {title.split('(')[0].strip()}", key=f"add_{table_key}"):
        if f"extra_rows_{table_key}" not in st.session_state:
            st.session_state[f"extra_rows_{table_key}"] = []
        st.session_state[f"extra_rows_{table_key}"].append({col: "" for col in df.columns})

    extra_key = f"extra_rows_{table_key}"
    if extra_key in st.session_state and st.session_state[extra_key]:
        st.markdown("**Manual Entries:**")
        for i, row_data in enumerate(st.session_state[extra_key]):
            cols = st.columns(len(df.columns))
            new_row = {}
            for j, col in enumerate(df.columns):
                new_row[col] = cols[j].text_input(col, value=str(row_data.get(col,"")),
                                                    key=f"{table_key}_row{i}_col{j}", label_visibility="collapsed")
            st.session_state[extra_key][i] = new_row


def download_btn(df, label, filename):
    buf = BytesIO()
    df.to_excel(buf, index=False, engine="openpyxl")
    st.download_button(label, data=buf.getvalue(), file_name=filename,
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def bar_chart(df, name_col, score_col, title, max_score, color):
    if df.empty or score_col not in df.columns: return
    vals = pd.to_numeric(df[score_col].replace("",np.nan), errors='coerce').dropna()
    if vals.empty: return
    names = df.loc[vals.index, name_col].apply(lambda s: s[:20]+"…" if len(str(s))>20 else s)
    fig, ax = plt.subplots(figsize=(max(6,len(vals)*0.8), 3.5))
    bars = ax.barh(names, vals, color=color, alpha=0.8)
    ax.axvline(max_score, color='red', linestyle='--', linewidth=0.8, label=f'Max={max_score}')
    ax.set_xlabel("Score"); ax.set_title(title)
    ax.legend(fontsize=8)
    for bar, v in zip(bars, vals):
        ax.text(v+0.1, bar.get_y()+bar.get_height()/2, f'{v:.2f}', va='center', fontsize=7)
    plt.tight_layout()
    st.pyplot(fig); plt.close(fig)


# ═══════════════════════════════════════════════════════════════════════════════
# FULL EXTRACTION + EXCEL OUTPUT
# ═══════════════════════════════════════════════════════════════════════════════
def build_extract_table(records):
    """Build the main Extract Data table matching the Excel column layout."""
    rows = []
    for r in records:
        cap = r.get("cap_exp", 0) or 0
        op  = r.get("op_exp",  0) or 0
        rows.append({
            "S.No":                              r["idx"],
            "Clg Name":                          r["college_name"],
            "Sanctioned Intake":                 r["ug_sanc"] + r.get("pg_sanc", 0),
            "Enrolled Students":                 r["ug_enr"] + r.get("pg_enr", 0),
            "Ph.D.":                             r.get("phd_enr", 0),
            "Total (Sum)":                       r["ug_enr"] + r.get("pg_enr", 0) + r.get("phd_enr", 0),
            "UG Sanctioned":                     r["ug_sanc"],
            "UG Enrolled":                       r["ug_enr"],
            "UG % Enrollment":                   r["ug_enr_pct"],
            "PG Sanctioned":                     r.get("pg_sanc", 0),
            "PG Enrolled":                       r.get("pg_enr", 0),
            "PG % Enrollment":                   r["pg_enr_pct"],
            "PhD Total Enrolled (FT+PT)":        r["phd_total_enrolled"],
            "SS (OCR)":                          r["ocr_ss"],
            "SS (Calculated)":                   r["final_ss"],
            "Total No of Students (Sanctioned)": r["fsr_total_students"],
            "Total No of Faculty (blank)":       r["faculty_count"],
            "Ratio (Students:Faculty)":          r["ratio_str"],
            "FSR Score":                         r["fsr_score"],
            "Score (FQE)":                       r["fqe_score"],
            "Faculty with PhD (blank)":          "",
            "Capital Expenditure (Lakhs)":       r["cap_exp_l"],
            "Operational Expenditure (Lakhs)":   r["op_exp_l"],
            "Total Expenditure (Lakhs)":         r["total_exp_l"],
            "Expenditure per Student":           r["exp_per_student"],
            "Score (FRU)":                       r["fru_score"],
            "No. of Sponsored Projects":         r["research_projects"],
            "No. of Funding Agencies":           r["num_funding_agencies"],
            "Amount Received":                   r["sponsor_amt"],
            "No. of Consultancy Projects":       r["consult_proj"],
            "No. of Client Organisations":       r["num_client_orgs"],
            "Consultancy Amount":                r["consult_amt"],
            "FPPP Score":                        r["fppp_score"],
            "Score (PU)":                        r["pu_score"],
            "QP Score":                          r["qp_score"],
            "IPR Score":                         r["ipr_score"],
            "total students graduated (placement)": r["avg_grad"],
            "no of graduating students placed":     r["avg_placed"],
            "percentage (placed)":                  r["perc_placed"],
            "no of graduating students for higher studies": r["avg_higher"],
            "percentage (higher studies)":           r["perc_higher"],
            "Score (GPH)":                       r["gph_score"],
            "total students enrolled (exam)":    r["avg_exam_enr"],
            "total students graduated (exam)":   r["avg_exam_grad"],
            "percentage (exam)":                 r["perc_exam_grad"],
            "Score (GUE)":                       r["gue_score"],
            "Median Salary UG (avg)":            r["med_ug"],
            "Median Salary PG (avg)":            r["med_pg"],
            "Score (GMS)":                       r["gms_score"],
            "PhD Students Graduated (avg)":      r["phd_grad_avg"],
            "GPHD Score":                        r["gphd_score"],
            "No. of Students from Other States (avg)":   r["out_state"],
            "No. of Students from Other Country (avg)":  r["out_country"],
            "Score (RD)":                        r["rd_score"],
            "No. of Female Students (avg)":      r.get("female_students", 0),
            "WD Score":                          r["wd_score"],
            "Total Students (from Support Table)": r["total_supp"],
            "Economically Backward":             r["eb_sum"],
            "Socially Challenged (SC+ST+OBC)":   r["sc_sum"],
            "Reimbursed by Govt.":               r["rg_sum"],
            "Reimbursed by Institution":         r["ri_sum"],
            "Reimbursed by Private Bodies":      r["rp_sum"],
            "Not Reimbursed":                    r["nr_sum"],
            "ESCS Score":                        r["escs_score"],
            "PCS Score":                         r["pcs_score"],
            "PR Score":                          r["pr_score"],
        })
    return pd.DataFrame(rows)


def build_and_display_results(records):
    if not records:
        st.warning("No data extracted."); return
    st.session_state["records"] = records

    extract_df = build_extract_table(records)
    st.dataframe(extract_df, use_container_width=True, hide_index=True)

    buf = BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        build_ss_table(records).to_excel(writer, index=False, sheet_name="TLR-SS")
        build_fsr_table(records).to_excel(writer, index=False, sheet_name="TLR-FSR")
        build_fqe_table(records).to_excel(writer, index=False, sheet_name="TLR-FQE")
        build_fru_table(records).to_excel(writer, index=False, sheet_name="TLR-FRU")
        build_pu_table(records).to_excel(writer, index=False, sheet_name="RP-PU")
        build_qp_table(records).to_excel(writer, index=False, sheet_name="RP-QP")
        build_ipr_table(records).to_excel(writer, index=False, sheet_name="RP-IPR")
        build_fppp_table(records).to_excel(writer, index=False, sheet_name="RP-FPPP")
        build_gph_table(records).to_excel(writer, index=False, sheet_name="GO-GPH")
        build_gue_table(records).to_excel(writer, index=False, sheet_name="GO-GUE")
        build_gms_table(records).to_excel(writer, index=False, sheet_name="GO-GMS")
        build_gphd_table(records).to_excel(writer, index=False, sheet_name="GO-GPHD")
        build_rd_table(records).to_excel(writer, index=False, sheet_name="OI-RD")
        build_wd_table(records).to_excel(writer, index=False, sheet_name="OI-WD")
        build_escs_table(records).to_excel(writer, index=False, sheet_name="OI-ESCS")
        build_pcs_table(records).to_excel(writer, index=False, sheet_name="OI-PCS")
        build_pr_table(records).to_excel(writer, index=False, sheet_name="PR")

    st.download_button(
        "⬇️ Download Full Excel Report (all parameter sheets)",
        data=buf.getvalue(),
        file_name=f"nirf_report_{pd.Timestamp.now().strftime('%Y%m%d_%H%M')}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


# ═══════════════════════════════════════════════════════════════════════════════
# PREDICTION FROM PDF UPLOAD
# ═══════════════════════════════════════════════════════════════════════════════
def predict_from_pdf(pdf_bytes: bytes) -> Dict:
    """
    Extract whatever data we can from a single uploaded PDF and predict
    all sub-parameter scores using the NIRF formulae where possible,
    or flag as 'Needs third-party data'.
    """
    result = {}

    program_df = extract_program_data_from_pdf(BytesIO(pdf_bytes))
    college_name = ""
    ug_sanc = ug_enr = pg_sanc = pg_enr = phd_sanc = phd_enr = 0
    enrolled_sum = phd_pursuing = 0

    if not program_df.empty:
        college_name = program_df['CollegeName'].iloc[0]
        program_df['SanctionedIntake'] = pd.to_numeric(program_df['SanctionedIntake'], errors='coerce').fillna(0)
        program_df['EnrolledStudents']  = pd.to_numeric(program_df['EnrolledStudents'],  errors='coerce').fillna(0)
        for _, row in program_df.iterrows():
            pn = str(row['ProgramName']).upper()
            si = row['SanctionedIntake']; en = row['EnrolledStudents']
            if pn.startswith("UG"):    ug_sanc += si; ug_enr += en
            elif pn.startswith("PG"):  pg_sanc += si; pg_enr += en
            elif "PH.D" in pn:         phd_sanc += si; phd_enr += en
        ugpg = program_df[~program_df['ProgramName'].str.contains('Ph.D',na=False)]
        enrolled_sum = int(ugpg['EnrolledStudents'].sum())

    phd_pursuing  = extract_phd_pursuing_total(pdf_bytes)
    phd_ft        = extract_phd_full_time_from_page2(pdf_bytes)
    phd_grad_avg  = extract_phd_graduated_average(pdf_bytes)
    combined      = enrolled_sum + phd_ft

    expenditure_df     = extract_expenditure_data(BytesIO(pdf_bytes))
    placement_df       = extract_placement_data(BytesIO(pdf_bytes))
    median_salary_df   = extract_median_salary_data(BytesIO(pdf_bytes))
    project_funding_df = extract_project_funding_data(BytesIO(pdf_bytes))
    university_exam_df = extract_university_exam_data(BytesIO(pdf_bytes))
    student_support_df = extract_student_support_data(BytesIO(pdf_bytes))

    cap_exp = _safe_float(get_data_value(
        expenditure_df[expenditure_df['Academic Year'] != '**Average**'].head(1),
        ['Capital Expenditure'], operation='first'))
    op_exp = _safe_float(get_data_value(
        expenditure_df[expenditure_df['Academic Year'] != '**Average**'].head(1),
        ['Operational Expenditure'], operation='first'))
    total_exp = cap_exp + op_exp

    female, out_state, out_country = extract_student_demographics_from_strength_table(BytesIO(pdf_bytes))
    total_enr = enrolled_sum + phd_pursuing
    total_supp = int(student_support_df['Total Students'].sum()) if not student_support_df.empty else 0
    rg = int(student_support_df['Reimbursed by Govt.'].sum()) if not student_support_df.empty else 0
    ri = int(student_support_df['Reimbursed by Institution'].sum()) if not student_support_df.empty else 0
    rp = int(student_support_df['Reimbursed by Private Bodies'].sum()) if not student_support_df.empty else 0

    avg_grad_p = avg_placed = avg_higher = 0.0
    np_pct = nhs_pct = 0.0
    if not placement_df.empty and all(c in placement_df.columns for c in ['ProgramName','Graduated','Placed','Higher Studies']):
        try:
            ps = placement_df.groupby('ProgramName').agg({'Graduated':'sum','Placed':'sum','Higher Studies':'sum'}).reset_index()
            if not ps.empty:
                avg_grad_p = ps['Graduated'].mean()
                avg_placed = ps['Placed'].mean()
                avg_higher = ps['Higher Studies'].mean()
                if avg_grad_p > 0:
                    np_pct  = avg_placed / avg_grad_p * 100
                    nhs_pct = avg_higher / avg_grad_p * 100
        except: pass

    avg_ex_enr  = _safe_float(get_data_value(university_exam_df, ['TotalAdmitted'], operation='avg'))
    avg_ex_grad = _safe_float(get_data_value(university_exam_df, ['Graduated'],     operation='avg'))
    ng_pct = (avg_ex_grad / avg_ex_enr * 100) if avg_ex_enr > 0 else 0.0

    med_ug = _safe_float(get_data_value(median_salary_df, ['Median Salary'], program_filter='UG'))
    med_pg = _safe_float(get_data_value(median_salary_df, ['Median Salary'], program_filter='PG'))
    med_ms = max(med_ug, med_pg)

    gue_pred = round(15 * min(ng_pct / 80, 1.0), 2) if ng_pct > 0 else None
    gph_pred = round(40 * (np_pct/100 + nhs_pct/100), 2) if (np_pct or nhs_pct) else None

    rd_pred = None
    if total_enr > 0:
        rd_pred = round(25*(out_state/total_enr) + 5*(out_country/total_enr), 2)

    wd_partial = None
    if total_enr > 0:
        nws = female / total_enr * 100
        wd_partial = round(15*(nws/50), 2)

    escs_pred = None
    if total_supp > 0:
        nesc = (rg + ri + rp) / total_supp * 100
        escs_pred = round(min(nesc / 100 * 20, 20), 2)

    result = {
        "college_name": college_name,
        "ug_sanc": int(ug_sanc), "ug_enr": int(ug_enr),
        "pg_sanc": int(pg_sanc), "pg_enr": int(pg_enr),
        "phd_sanc": int(phd_sanc), "phd_enr": int(phd_enr),
        "combined_students": combined,
        "cap_exp": cap_exp, "op_exp": op_exp, "total_exp": total_exp,
        "exp_per_student": round(total_exp / enrolled_sum, 2) if enrolled_sum > 0 else 0,
        "out_state": out_state, "out_country": out_country, "total_enr": total_enr,
        "female": female,
        "total_supp": total_supp, "rg": rg, "ri": ri, "rp": rp,
        "phd_grad_avg": phd_grad_avg,
        "np_pct": round(np_pct,2), "nhs_pct": round(nhs_pct,2),
        "ng_pct": round(ng_pct,2),
        "med_ug": med_ug, "med_pg": med_pg, "med_ms": med_ms,
        "gph_pred": gph_pred,
        "gue_pred": gue_pred,
        "rd_pred": rd_pred,
        "wd_partial": wd_partial,
        "escs_pred": escs_pred,
    }
    return result

# ═══════════════════════════════════════════════════════════════════════════════
# STREAMLIT APP LAYOUT
# ═══════════════════════════════════════════════════════════════════════════════
st.set_page_config(page_title="NIRF Analyser", layout="wide", page_icon="🎓")
st.title("🎓 NIRF Engineering Rankings — Full Parameter Analyser")
st.caption("India Rankings 2025 · Engineering Methodology")
st.markdown("""
        <div style="background:linear-gradient(135deg,#1e3a5f 0%,#1e6fcc 100%);
                    border-radius:14px;padding:28px 32px;margin-bottom:1.5rem;">
            <h1 style="margin:0;color:#fff;font-size:1.8rem;">🔮 NIRF Intelligence Predictor</h1>
            <p style="margin:8px 0 0;color:#bfdbfe;font-size:1rem;">
                Estimate your institution's NIRF 2024 ranking performance using
                Machine Learning models trained on real-world data.
            </p>
        </div>
""", unsafe_allow_html=True)

TAB_EXTRACT, TAB_TLR, TAB_RP, TAB_GO, TAB_OI, TAB_PR, TAB_PREDICT = st.tabs([
    "📥 Extract Data",
    "📚 TLR",
    "🔬 RP",
    "🎓 GO",
    "🌍 OI",
    "👁️ PR",
    "🔮 Predict",
])

# ── TAB 0 : Extract ───────────────────────────────────────────────────────────
with TAB_EXTRACT:
    # ── Page header ────────────────────────────────────────────────────────────


    st.subheader("Enter NIRF Results Page URL")
    st.caption("The page should contain links to individual college PDF data files and JPG score images.")
    url          = st.text_input("URL")
    max_colleges = st.slider("Max colleges", 1, 100, 10)
    if st.button("🚀 Extract Data"):
        if not url:
            st.warning("Please enter a URL.")
        else:
            with st.spinner("Extracting…"):
                records   = []
                pdf_links = extract_pdf_links_ordered(url)
                jpg_links = extract_img_links_ordered(url)
                pairs     = pair_pdf_jpg(pdf_links, jpg_links)[:max_colleges]
                prog      = st.progress(0)
                stat      = st.empty()
                for i, (pu, ju) in enumerate(pairs, 1):
                    stat.text(f"Processing {i}/{len(pairs)}: {os.path.basename(pu)}")
                    pb = download_file_bytes(pu)
                    jb = download_file_bytes(ju) if ju else None
                    if pb:
                        try: records.append(extract_college_record(pb, jb, i))
                        except Exception as e: st.error(f"Record {i}: {e}")
                    prog.progress(i/len(pairs))
                stat.text("✅ Done!")
                build_and_display_results(records)


def get_records():
    return st.session_state.get("records", [])


# ── TAB 1 : TLR ───────────────────────────────────────────────────────────────
with TAB_TLR:
    st.header("📚 TLR — Teaching, Learning & Resources  (max 100)")
    st.caption("TLR = SS(20) + FSR(30) + FQE(20) + FRU(30)")
    records = get_records()
    if not records:
        st.info("Extract data first (Tab 1).")
    else:
        sum_df = build_summary_table(records)
        tlr_vals = pd.to_numeric(sum_df["TLR Total(100)"].replace("",np.nan), errors='coerce').dropna()
        c1,c2,c3 = st.columns(3)
        c1.metric("Colleges", len(records))
        c2.metric("Avg TLR", f"{tlr_vals.mean():.2f}" if not tlr_vals.empty else "—")
        c3.metric("Max TLR", f"{tlr_vals.max():.2f}" if not tlr_vals.empty else "—")
        st.divider()

        # SS — UG marks max=12, % Enrollment, PhD only total enrolled
        ss_df = build_ss_table(records)
        show_table_with_add_row(ss_df, "ss",
            "A. Student Strength (SS) — max 20",
            "SS = f(NT,NE)×15 + f(NP)×5  |  UG(12) + PG(3) + PhD(5)",
            20, "Final SS Score")
        download_btn(ss_df, "⬇️ SS Table", "tlr_ss.xlsx")
        st.divider()

        # FSR — Total Students = Sanctioned Intake
        fsr_df = build_fsr_table(records)
        show_table_with_add_row(fsr_df, "fsr",
            "B. Faculty-Student Ratio (FSR) — max 30",
            "FSR = 30×min(15×(F/N), 1)  |  N = Sanctioned Intake  |  Expected 1:15",
            30, "FSR Score (30)")
        download_btn(fsr_df, "⬇️ FSR Table", "tlr_fsr.xlsx")
        st.divider()

        # FQE — no Note column
        fqe_df = build_fqe_table(records)
        show_table_with_add_row(fqe_df, "fqe",
            "C. Faculty Qualification & Experience (FQE) — max 20",
            "FQE = FQ(10) + FE(10)",
            20, "FQE Score (20)")
        download_btn(fqe_df, "⬇️ FQE Table", "tlr_fqe.xlsx")
        st.divider()

        # FRU — Lakhs
        fru_df = build_fru_table(records)
        show_table_with_add_row(fru_df, "fru",
            "D. Financial Resources & Utilisation (FRU) — max 30",
            "FRU = 7.5×f(BC) + 22.5×f(BO)  |  Values in Lakhs",
            30, "FRU (OCR)")
        download_btn(fru_df, "⬇️ FRU Table", "tlr_fru.xlsx")


# ── TAB 2 : RP ────────────────────────────────────────────────────────────────
with TAB_RP:
    st.header("🔬 RP — Research & Professional Practice  (max 100)")
    st.caption("RP = PU(35) + QP(40) + IPR(15) + FPPP(10)")
    records = get_records()
    if not records:
        st.info("Extract data first.")
    else:
        sum_df   = build_summary_table(records)
        rp_vals  = pd.to_numeric(sum_df["RP Total(100)"].replace("",np.nan), errors='coerce').dropna()
        c1,c2,c3 = st.columns(3)
        c1.metric("Colleges", len(records))
        c2.metric("Avg RP", f"{rp_vals.mean():.2f}" if not rp_vals.empty else "—")
        c3.metric("Max RP", f"{rp_vals.max():.2f}" if not rp_vals.empty else "—")
        st.divider()

        # PU — no Research Projects or Sponsored Amount
        pu_df = build_pu_table(records)
        show_table_with_add_row(pu_df, "pu",
            "A. Publications (PU) — max 35",
            "PU = 35×f(P/FRQ) − 5×f(Pret)",
            35, "PU Score (35)")
        download_btn(pu_df, "⬇️ PU Table", "rp_pu.xlsx")
        st.divider()

        qp_df = build_qp_table(records)
        show_table_with_add_row(qp_df, "qp",
            "B. Quality of Publications (QP) — max 40",
            "QP = {20×f(CC/FRQ) + 20×f(TOP25P/P)} − 5×f(Cret)",
            40, "QP Score (40)")
        download_btn(qp_df, "⬇️ QP Table", "rp_qp.xlsx")
        st.divider()

        # IPR — no Consultancy Projects
        ipr_df = build_ipr_table(records)
        show_table_with_add_row(ipr_df, "ipr",
            "C. IPR & Patents (IPR) — max 15",
            "IPR = IPG(10×f(PG)) + IPP(5×f(PP))",
            15, "IPR Score (15)")
        download_btn(ipr_df, "⬇️ IPR Table", "rp_ipr.xlsx")
        st.divider()

        # FPPP — per Excel image structure
        fppp_df = build_fppp_table(records)
        show_table_with_add_row(fppp_df, "fppp",
            "D. Footprint of Projects & Practice (FPPP) — max 10",
            "FPPP = FPR(7.5×f(RF)) + FPC(2.5×f(CF))",
            10, "FPPP Score (10)")
        download_btn(fppp_df, "⬇️ FPPP Table", "rp_fppp.xlsx")


# ── TAB 3 : GO ────────────────────────────────────────────────────────────────
with TAB_GO:
    st.header("🎓 GO — Graduation Outcomes  (max 100)")
    st.caption("GO = GPH(40) + GUE(15) + GMS(25) + GPHD(20)")
    records = get_records()
    if not records:
        st.info("Extract data first.")
    else:
        sum_df  = build_summary_table(records)
        go_vals = pd.to_numeric(sum_df["GO Total(100)"].replace("",np.nan), errors='coerce').dropna()
        c1,c2,c3 = st.columns(3)
        c1.metric("Colleges", len(records))
        c2.metric("Avg GO", f"{go_vals.mean():.2f}" if not go_vals.empty else "—")
        c3.metric("Max GO", f"{go_vals.max():.2f}" if not go_vals.empty else "—")
        st.divider()

        # GPH — per Excel image with UG/PG rows
        gph_df = build_gph_table(records)
        show_table_with_add_row(gph_df, "gph",
            "A. Placement & Higher Studies (GPH) — max 40",
            "GPH = 40×(Np/100 + Nhs/100)  |  Total = (Intake + Lateral) / 3",
            40, "GPH Score (40)")
        download_btn(gph_df, "⬇️ GPH Table", "go_gph.xlsx")
        st.divider()

        gue_df = build_gue_table(records)
        show_table_with_add_row(gue_df, "gue",
            "B. University Exam Pass Rate (GUE) — max 15",
            "GUE = 15×min(Ng/80, 1)",
            15, "GUE Score (15)")
        download_btn(gue_df, "⬇️ GUE Table", "go_gue.xlsx")
        st.divider()

        gms_df = build_gms_table(records)
        show_table_with_add_row(gms_df, "gms",
            "C. Median Salary (GMS) — max 25",
            "GMS = 25×f(MS)",
            25, "GMS Score (25)")
        download_btn(gms_df, "⬇️ GMS Table", "go_gms.xlsx")
        st.divider()

        gphd_df = build_gphd_table(records)
        show_table_with_add_row(gphd_df, "gphd",
            "D. PhD Students Graduated (GPHD) — max 20",
            "GPHD = 20×f(Nphd)",
            20, "GPHD Score (20)")
        download_btn(gphd_df, "⬇️ GPHD Table", "go_gphd.xlsx")


# ── TAB 4 : OI ────────────────────────────────────────────────────────────────
with TAB_OI:
    st.header("🌍 OI — Outreach & Inclusivity  (max 100)")
    st.caption("OI = RD(30) + WD(30) + ESCS(20) + PCS(20)")
    records = get_records()
    if not records:
        st.info("Extract data first.")
    else:
        sum_df  = build_summary_table(records)
        oi_vals = pd.to_numeric(sum_df["OI Total(100)"].replace("",np.nan), errors='coerce').dropna()
        c1,c2,c3 = st.columns(3)
        c1.metric("Colleges", len(records))
        c2.metric("Avg OI", f"{oi_vals.mean():.2f}" if not oi_vals.empty else "—")
        c3.metric("Max OI", f"{oi_vals.max():.2f}" if not oi_vals.empty else "—")
        st.divider()

        rd_df = build_rd_table(records)
        show_table_with_add_row(rd_df, "rd",
            "A. Regional Diversity (RD) — max 30",
            "RD = 25×(state_frac) + 5×(country_frac)",
            30, "RD Score (30)")
        download_btn(rd_df, "⬇️ RD Table", "oi_rd.xlsx")
        st.divider()

        wd_df = build_wd_table(records)
        show_table_with_add_row(wd_df, "wd",
            "B. Women Diversity (WD) — max 30",
            "WD = 15×(NWS/50) + 15×(NWF/20)",
            30, "WD Score (30)")
        download_btn(wd_df, "⬇️ WD Table", "oi_wd.xlsx")
        st.divider()

        escs_df = build_escs_table(records)
        show_table_with_add_row(escs_df, "escs",
            "C. Economically & Socially Challenged Students (ESCS) — max 20",
            "ESCS = 20×f(Nesc)",
            20, "ESCS Score (20)")
        download_btn(escs_df, "⬇️ ESCS Table", "oi_escs.xlsx")
        st.divider()

        pcs_df = build_pcs_table(records)
        show_table_with_add_row(pcs_df, "pcs",
            "D. Physically Challenged Students (PCS) — max 20",
            "PCS = 20 if full facilities provided, else proportional",
            20, "PCS Score (20)")
        download_btn(pcs_df, "⬇️ PCS Table", "oi_pcs.xlsx")


# ── TAB 5 : PR ────────────────────────────────────────────────────────────────
with TAB_PR:
    st.header("👁️ PR — Perception  (max 100)")
    st.caption("PR = 100 marks  ·  Peer Perception: Employers & Academic Peer survey")
    records = get_records()
    if not records:
        st.info("Extract data first.")
    else:
        pr_df = build_pr_table(records)
        show_table_with_add_row(pr_df, "pr",
            "A. Peer Perception (PR) — max 100",
            "Survey-based — Employer & Academic Peer response",
            100, "PR Score (100)")
        download_btn(pr_df, "⬇️ PR Table", "pr.xlsx")


# ── TAB 6 : Predict ───────────────────────────────────────────────────────────
with TAB_PREDICT:
    from nirf_prediction_tab import show_prediction_tab
    show_prediction_tab()