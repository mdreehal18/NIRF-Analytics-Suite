"""
score_calculator_tab.py
Flow:
  1. Scrape TLR/RP/GO/OI/PR + graph JPG URL from NIRF ranking HTML
  2. For each college:
     a. Tesseract OCR on score table → anchor-on-totals extraction
     b. If OCR fails → CV bar detection fallback
     c. If CV gives implausible results (3+ params at max) → discard, use formula
  3. PDF for enrollment & financial display data
  4. Formula fallback (calc_ss/calc_fsr etc.) when image extraction fails

Windows Setup:
  1. Download & install Tesseract from:
     https://github.com/UB-Mannheim/tesseract/wiki
     Default path: C:\\Program Files\\Tesseract-OCR\\tesseract.exe
  2. pip install pytesseract pillow opencv-python pdfplumber beautifulsoup4 requests xlsxwriter
"""

import math, io, re, requests
import streamlit as st
import pandas as pd
import numpy as np
import pdfplumber
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from typing import Dict, Optional

# ── Tesseract setup for Windows ──────────────────────────────
import pytesseract
from PIL import Image, ImageEnhance, ImageFilter
import cv2

# Change this path if Tesseract is installed elsewhere.""
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

# ─────────────────────────────────────────────────────────────
#  SCORE FORMULAS
# ─────────────────────────────────────────────────────────────

def calc_ss(ug4_in, ug4_en, ug5_in, ug5_en,
            pg2_in, pg2_en, pg3_in, pg3_en, NP):
    NT = ug4_in*4 + ug5_in*5 + pg2_in*2 + pg3_in*3
    NE = ug4_en + ug5_en + pg2_en + pg3_en
    f_ne = min(NE/NT, 1.0) if NT > 0 else 0.0
    x_ref = max(NT/5.95, 1)
    f_np  = (2/math.pi)*math.atan(NP/x_ref) if NP > 0 else 0.0
    return round(f_ne*15 + f_np*5, 2)

def calc_fsr(F, NT, NP):
    N = NT + NP
    if N == 0: return 0.0
    r = F / N
    if r < 1/50: return 0.0
    return round(30 * min(15*r, 1.0), 2)

def calc_fqe(fra, f1, f2, f3):
    FQ = min(10*fra/95, 10.0)
    FE = 3*min(3*f1/100,1) + 3*min(3*f2/100,1) + 4*min(3*f3/100,1)
    return round(FQ+FE, 2), round(FQ,2), round(FE,2)

BC_IDEAL = 200_000
BO_IDEAL = 1_040_850

def calc_fru(avg_cap, avg_op, students):
    if students == 0: return 0.0
    f_bc = min((avg_cap/students)/BC_IDEAL, 1.0)
    f_bo = min((avg_op/students)/BO_IDEAL,  1.0)
    return round(7.5*f_bc + 22.5*f_bo, 2)

# ─────────────────────────────────────────────────────────────
#  HTTP HELPER
# ─────────────────────────────────────────────────────────────

def _get(url, timeout=20):
    s = requests.Session()
    retry = Retry(total=3, backoff_factor=1.0,
                  status_forcelist=[429,500,502,503,504])
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.mount("http://",  HTTPAdapter(max_retries=retry))
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept":     "text/html,application/pdf,*/*",
    })
    r = s.get(url, timeout=timeout)
    r.raise_for_status()
    return r

# ─────────────────────────────────────────────────────────────
#  NIRF PARAMS
# ─────────────────────────────────────────────────────────────

PARAMS = ["SS","FSR","FQE","FRU","PU","QP","IPR","FPPP",
          "GPH","GUE","MS","GPHD","RD","WD","ESCS","PCS","PR"]
MAXES  = [20,  30,   20,  30,   35,  40,  15,   10,
          40,  15,   25,  20,   30,  30,  20,   20,  100]
TOTALS = [20,  30,   20,  30,   35,  40,  15,   10,
          40,  15,   25,  20,   30,  30,  20,   20,  100]

SCORE_RANGES = {
    'SS': (0,20), 'FSR': (0,30), 'FQE': (0,20), 'FRU': (0,30),
    'PU': (0,35), 'QP': (0,40),  'IPR': (0,15), 'FPPP': (0,10),
    'GPH': (0,40),'GUE': (0,15), 'MS':  (0,25), 'GPHD': (0,20),
    'RD': (0,30), 'WD': (0,30),  'ESCS':(0,20), 'PCS':  (0,20),
    'PR': (0,100)
}

# ─────────────────────────────────────────────────────────────
#  SCRAPE NIRF RANKING PAGE
# ─────────────────────────────────────────────────────────────

def scrape_nirf_page(url):
    html = _get(url).text
    soup = BeautifulSoup(html, "html.parser")
    rows = []

    for tr in soup.find_all("tr"):
        cells = tr.find_all("td")
        if len(cells) < 4:
            continue
        inst_id = cells[0].get_text(strip=True)
        if not inst_id.startswith("IR-"):
            continue

        raw  = cells[1].get_text(" ", strip=True)
        name = re.split(r'(?i)(more details|close|tlr)', raw)[0].strip()

        graph_url = None
        for a in cells[1].find_all("a", href=True):
            href = a["href"]
            if ".jpg" in href.lower() or "graph" in href.lower():
                graph_url = (href if href.startswith("http")
                             else "https://www.nirfindia.org" + href)
                break

        tlr = rp = go = oi = pr = None
        sub_scores = {}
        inner = cells[1].find("table")
        if inner:
            all_nums = []
            for inner_tr in inner.find_all("tr"):
                row_vals = [c.get_text(strip=True)
                            for c in inner_tr.find_all(["td","th"])]
                row_nums = []
                for v in row_vals:
                    try:
                        f = float(v)
                        if 0 <= f <= 100:
                            row_nums.append(f)
                    except ValueError:
                        pass
                if row_nums:
                    all_nums.append(row_nums)

            if all_nums and len(all_nums[-1]) >= 5:
                tlr = all_nums[-1][0]; rp = all_nums[-1][1]
                go  = all_nums[-1][2]; oi = all_nums[-1][3]
                pr  = all_nums[-1][4]

            for row_nums in all_nums:
                if len(row_nums) == 17:
                    sub_scores = {p: v for p, v in zip(PARAMS, row_nums)}
                    break

        try:    total = float(cells[-2].get_text(strip=True))
        except: total = 0.0
        rank_txt = re.sub(r"[^\d]", "", cells[-1].get_text(strip=True))
        try:    rank = int(rank_txt)
        except: rank = 0

        rows.append({
            "Rank": rank, "Institute ID": inst_id,
            "Institute Name": name, "graph_url": graph_url,
            "TLR (/100)": tlr, "RP (/100)": rp,
            "GO (/100)":  go,  "OI (/100)": oi,
            "PR (/100)":  pr,  "Total Score": total,
            "sub_scores": sub_scores,
        })

    return sorted(rows, key=lambda x: x["Rank"])

# ─────────────────────────────────────────────────────────────
#  TESSERACT OCR — SCORE EXTRACTION
# ─────────────────────────────────────────────────────────────

def _is_valid_score(metric: str, score: float) -> bool:
    if metric not in SCORE_RANGES:
        return 0 <= score <= 100
    mn, mx = SCORE_RANGES[metric]
    return mn <= score <= mx


def _enhance_image_cv(img: np.ndarray) -> np.ndarray:
    gray     = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    denoised = cv2.fastNlMeansDenoising(gray, h=10)
    clahe    = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)
    return cv2.cvtColor(enhanced, cv2.COLOR_GRAY2BGR)


def _parse_table_structure(text: str) -> Dict[str, Optional[float]]:
    """Find a row of metric labels and the matching score row below it."""
    scores = {}
    lines  = [l.strip() for l in text.split('\n') if l.strip()]

    for i, line in enumerate(lines):
        line_upper   = line.upper()
        metric_count = sum(1 for m in PARAMS
                           if re.search(rf'\b{m}\b', line_upper))
        if metric_count >= 6:
            for j in range(i + 1, min(len(lines), i + 5)):
                score_numbers = re.findall(r'\d+\.?\d*', lines[j])
                if len(score_numbers) >= 10 and 'SCORE' in lines[j].upper():
                    scores = _align_metrics_to_scores(line, lines[j])
                    break
            if scores:
                break
    return scores


def _align_metrics_to_scores(metric_line: str,
                              score_line: str) -> Dict[str, Optional[float]]:
    scores          = {}
    metric_upper    = metric_line.upper()
    score_matches   = list(re.finditer(r'\d+\.?\d*', score_line))
    score_values    = [float(m.group()) for m in score_matches]
    score_positions = [m.start() for m in score_matches]

    metric_positions = []
    for metric in PARAMS:
        match = re.search(rf'\b{metric}\b', metric_upper)
        if match:
            metric_positions.append((metric, match.start(), match.end()))
    metric_positions.sort(key=lambda x: x[1])

    for metric, start_pos, end_pos in metric_positions:
        if not score_positions:
            break
        center  = (start_pos + end_pos) / 2
        closest = min(range(len(score_positions)),
                      key=lambda i: abs(score_positions[i] - center))
        val = score_values[closest]
        if _is_valid_score(metric, val):
            scores[metric] = val
            score_values.pop(closest)
            score_positions.pop(closest)
    return scores


def _fix_missing_metrics(scores: Dict, full_text: str) -> Dict:
    """Regex fallbacks for metrics that are commonly mis-read."""
    fixes = {
        'QP':   [r'QP\s+(\d+\.?\d*)',   r'Q[PO0]\s+(\d+\.?\d*)'],
        'MS':   [r'MS\s+(\d+\.?\d*)',   r'M[S5]\s+(\d+\.?\d*)'],
        'RD':   [r'RD\s+(\d+\.?\d*)',   r'R[D0O]\s+(\d+\.?\d*)'],
        'WD':   [r'WD\s+(\d+\.?\d*)',   r'W[D0O]\s+(\d+\.?\d*)'],
        'ESCS': [r'ESCS\s+(\d+\.?\d*)', r'ESC[S5]\s+(\d+\.?\d*)'],
        'PCS':  [r'PCS\s+(\d+\.?\d*)',  r'PC[S5]\s+(\d+\.?\d*)'],
        'PR':   [r'PR\s+(\d+\.?\d*)',   r'(\d{2}\.?\d*)\s*$'],
    }
    for metric, patterns in fixes.items():
        if scores.get(metric) is None:
            for pattern in patterns:
                for match in re.finditer(pattern, full_text,
                                         re.IGNORECASE | re.MULTILINE):
                    try:
                        val = float(match.group(1))
                        if _is_valid_score(metric, val):
                            scores[metric] = val
                            break
                    except (ValueError, IndexError):
                        continue
                if scores.get(metric) is not None:
                    break
    return scores


def _extract_scores_tesseract(img_bytes: bytes) -> Dict[str, Optional[float]]:
    """Primary extractor: Tesseract on preprocessed image."""
    try:
        arr = np.frombuffer(img_bytes, np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("cv2 could not decode image")

        img       = _enhance_image_cv(img)
        h, w      = img.shape[:2]
        table_roi = img[int(h * 0.25):, :]   # lower 75% has the score table

        gray   = cv2.cvtColor(table_roi, cv2.COLOR_BGR2GRAY)
        scale  = 4
        scaled = cv2.resize(gray,
                            (int(gray.shape[1]*scale), int(gray.shape[0]*scale)),
                            interpolation=cv2.INTER_CUBIC)
        scaled = cv2.fastNlMeansDenoising(scaled, h=10)
        thresh = cv2.adaptiveThreshold(
            scaled, 255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 15, 2
        )

        all_scores: Dict[str, Optional[float]] = {}
        full_text = ""
        configs   = [
            '--psm 6 --oem 1',
            '--psm 4 --oem 1',
            '--psm 6 --oem 3',
            '--psm 11 --oem 1',
        ]
        for cfg in configs:
            text       = pytesseract.image_to_string(thresh, config=cfg)
            full_text += "\n" + text
            parsed     = _parse_table_structure(text)
            for metric, val in parsed.items():
                if metric not in all_scores or all_scores[metric] is None:
                    all_scores[metric] = val

        # Also try inverted image
        inv_text   = pytesseract.image_to_string(
            cv2.bitwise_not(thresh), config='--psm 6 --oem 1')
        full_text += "\n" + inv_text
        for metric, val in _parse_table_structure(inv_text).items():
            if metric not in all_scores or all_scores[metric] is None:
                all_scores[metric] = val

        all_scores = _fix_missing_metrics(all_scores, full_text)
        return all_scores

    except Exception:
        return {}


def _extract_scores_pil_fallback(img_bytes: bytes) -> Dict[str, Optional[float]]:
    """PIL-based fallback when cv2 decode fails."""
    try:
        img = Image.open(io.BytesIO(img_bytes)).convert('RGB')
        img = img.filter(ImageFilter.SHARPEN)
        img = ImageEnhance.Contrast(img).enhance(2.5)
        img = ImageEnhance.Brightness(img).enhance(1.2)

        all_scores: Dict[str, Optional[float]] = {}
        full_text = ""
        configs   = ['--psm 6 --oem 1', '--psm 4 --oem 1',
                     '--psm 3 --oem 1', '--psm 11 --oem 1']
        for cfg in configs:
            text       = pytesseract.image_to_string(img, config=cfg)
            full_text += "\n" + text
            for metric, val in _parse_table_structure(text).items():
                if metric not in all_scores or all_scores[metric] is None:
                    all_scores[metric] = val

        all_scores = _fix_missing_metrics(all_scores, full_text)
        return all_scores
    except Exception:
        return {}

# ─────────────────────────────────────────────────────────────
#  PLAUSIBILITY CHECK
# ─────────────────────────────────────────────────────────────

def _is_plausible(scores: dict) -> bool:
    if not scores:
        return False
    maxed = sum(1 for p, mx in zip(PARAMS, MAXES)
                if abs(scores.get(p, 0) - mx) < 0.01)
    return maxed < 3

# ─────────────────────────────────────────────────────────────
#  CV BAR-DETECTION FALLBACK
# ─────────────────────────────────────────────────────────────

def _cv_fallback(img_bytes: bytes, pr_score=None) -> dict:
    try:
        arr = np.frombuffer(img_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return {}

        h, w   = img.shape[:2]
        chart  = img[int(h*0.05): int(h*0.68), :]
        ch, cw = chart.shape[:2]

        gray   = cv2.cvtColor(chart, cv2.COLOR_BGR2GRAY)
        _, thr = cv2.threshold(gray, 210, 255, cv2.THRESH_BINARY_INV)
        kern   = cv2.getStructuringElement(cv2.MORPH_RECT, (3,3))
        thr    = cv2.morphologyEx(thr, cv2.MORPH_CLOSE, kern)
        thr    = cv2.morphologyEx(thr, cv2.MORPH_OPEN,  kern)

        contours, _ = cv2.findContours(thr, cv2.RETR_EXTERNAL,
                                        cv2.CHAIN_APPROX_SIMPLE)
        bars = []
        for cnt in contours:
            x, y, bw, bh = cv2.boundingRect(cnt)
            if bw*bh < 300:  continue
            if bw > cw*0.12: continue
            if bh < ch*0.03: continue
            if x  < cw*0.03: continue
            bars.append((x, y, bw, bh))

        bars   = sorted(bars, key=lambda b: b[0])
        merged = []
        for bar in bars:
            x, y, bw, bh = bar
            if merged and (x-(merged[-1][0]+merged[-1][2])) < 20:
                px,py,pw,ph = merged[-1]
                merged[-1]  = (min(px,x), min(py,y),
                                max(px+pw,x+bw)-min(px,x),
                                max(py+ph,y+bh)-min(py,y))
            else:
                merged.append(bar)

        if not merged:
            return {}

        baseline_y = int(np.median([b[1]+b[3] for b in merged])) - 3

        if pr_score and pr_score > 0 and len(merged) >= 17:
            pr_true_h   = baseline_y - merged[-1][1]
            px_per_mark = pr_true_h / pr_score if pr_true_h > 0 else 1.0
        else:
            max_true_h  = max(baseline_y - b[1] for b in merged)
            px_per_mark = max_true_h / 100.0

        scores = {}
        for i, (param, max_s) in enumerate(zip(PARAMS, MAXES)):
            if i < len(merged):
                true_h = baseline_y - merged[i][1]
                scores[param] = round(
                    min(max(true_h/px_per_mark, 0.0), float(max_s)), 2)
            else:
                scores[param] = 0.0
        return scores

    except Exception:
        return {}

# ─────────────────────────────────────────────────────────────
#  MAIN IMAGE → SCORES ENTRY POINT
# ─────────────────────────────────────────────────────────────

def parse_graph_image(graph_url, pr_score=None, tlr_score=None):
    """
    Returns (scores dict, source string)
    source: 'Tesseract', 'CV', or 'failed'
    """
    if not graph_url:
        return {}, "failed"
    try:
        resp = _get(graph_url, timeout=20)
        if resp.content[:3] != b'\xff\xd8\xff':
            return {}, "failed"

        img_bytes = resp.content

        # ── Stage 1: Tesseract OCR ─────────────────────────────
        scores = _extract_scores_tesseract(img_bytes)
        source = "Tesseract"

        # If cv2-based OCR got too few hits, try PIL path
        if sum(1 for v in scores.values() if v is not None) < 10:
            pil_scores = _extract_scores_pil_fallback(img_bytes)
            if sum(1 for v in pil_scores.values() if v is not None) > \
               sum(1 for v in scores.values() if v is not None):
                scores = pil_scores

        if not _is_plausible(scores):
            scores = {}

        # Cross-check TLR sub-total
        if scores and tlr_score:
            tlr_calc = sum(scores.get(p, 0) or 0
                           for p in ["SS","FSR","FQE","FRU"])
            if abs(tlr_calc - tlr_score) > 2.0:
                scores = {}

        # ── Stage 2: CV bar detection ──────────────────────────
        if not scores:
            scores = _cv_fallback(img_bytes, pr_score)
            source = "CV"
            if not _is_plausible(scores):
                scores = {}
                source = "failed"

        return scores, source

    except Exception:
        return {}, "failed"

# ─────────────────────────────────────────────────────────────
#  PDF PARSER
# ─────────────────────────────────────────────────────────────

def _i(v):
    try: return int(str(v).replace(",","").strip())
    except: return 0


def parse_pdf(pdf_bytes):
    buf = io.BytesIO(pdf_bytes) if isinstance(pdf_bytes, (bytes, bytearray)) else pdf_bytes
    with pdfplumber.open(buf) as pdf:
        txt = "\n".join(p.extract_text() or "" for p in pdf.pages)

    def intake(lbl):
        m = re.search(lbl + r"\]\s+([\d ,\-]+)", txt)
        if m:
            for n in re.findall(r"\d[\d,]*", m.group(1)):
                v = _i(n)
                if v > 10: return v
        return 0

    def intake_sum(lbl):
        m = re.search(lbl + r"\]\s*((?:[\d,]+\s*|\-\s*){1,6})", txt)
        if not m: return 0
        return sum(_i(n) for n in re.findall(r"\b\d[\d,]*\b", m.group(1))
                   if _i(n) > 10)

    def enrolled(lbl):
        m = re.search(lbl + r"\s+(\d[\d,]*)\s+(\d[\d,]*)\s+(\d[\d,]*)", txt)
        return _i(m.group(3)) if m else 0

    def amts(lbl, stop):
        m = re.search(lbl + r"(.*?)" + stop, txt, re.IGNORECASE|re.DOTALL)
        return ([_i(n) for n in re.findall(r"\b(\d{6,})\b", m.group(1))[:3]]
                if m else [])

    name = re.search(r"Institute Name:\s*(.*?)\s*\[", txt)
    code = re.search(r"\[(IR-[^\]]+)\]", txt)

    ug4_in     = intake(r"UG \[4 Years? Program\(s\)")
    ug5_in     = intake(r"UG \[5 Years? Program\(s\)")
    pg2_in     = intake(r"PG \[2 Years? Program\(s\)")
    pg3_in     = intake(r"PG \[3 Years? Program\(s\)")
    ug4_in_sum = intake_sum(r"UG \[4 Years? Program\(s\)")
    ug5_in_sum = intake_sum(r"UG \[5 Years? Program\(s\)")
    pg2_in_sum = intake_sum(r"PG \[2 Years? Program\(s\)")
    pg3_in_sum = intake_sum(r"PG \[3 Years? Program\(s\)")
    ug4_en     = enrolled(r"UG \[4 Years"); ug5_en = enrolled(r"UG \[5 Years")
    pg2_en     = enrolled(r"PG \[2 Year");  pg3_en = enrolled(r"PG \[3 Year")

    ft = re.search(r"Full\s*Time\s+(\d+)", txt)
    pt = re.search(r"Part\s*Time\s+(\d+)", txt)
    fc = re.search(r"Number of faculty members entered\s+(\d+)", txt)

    lib   = amts(r"Library[^)]*\)", r"New Equipment")
    lab   = amts(r"New Equipment",  r"Engineering Workshops")
    work  = amts(r"Engineering Workshops", r"Other expenditure")
    other = amts(r"Other expenditure", r"Financial Resources.*Operational")
    sal   = amts(r"Salaries", r"Maintenance of Academic")
    maint = amts(r"Maintenance of Academic", r"Seminars")
    sem   = amts(r"Seminars", r"Sponsored")

    cap_list, op_list = [], []
    for i in range(3):
        c = sum([lib[i]   if i<len(lib)   else 0, lab[i]   if i<len(lab)   else 0,
                 work[i]  if i<len(work)  else 0, other[i] if i<len(other) else 0])
        o = sum([sal[i]   if i<len(sal)   else 0, maint[i] if i<len(maint) else 0,
                 sem[i]   if i<len(sem)   else 0])
        if c > 0: cap_list.append(c)
        if o > 0: op_list.append(o)

    return {
        "college_name":  name.group(1).strip() if name else "",
        "college_code":  code.group(1).strip() if code else "",
        "ug4_in": ug4_in, "ug4_en": ug4_en,
        "ug5_in": ug5_in, "ug5_en": ug5_en,
        "pg2_in": pg2_in, "pg2_en": pg2_en,
        "pg3_in": pg3_in, "pg3_en": pg3_en,
        "ug4_in_sum": ug4_in_sum, "ug5_in_sum": ug5_in_sum,
        "pg2_in_sum": pg2_in_sum, "pg3_in_sum": pg3_in_sum,
        "phd_ft":  _i(ft.group(1)) if ft else 0,
        "phd_pt":  _i(pt.group(1)) if pt else 0,
        "faculty": _i(fc.group(1)) if fc else 0,
        "avg_cap": sum(cap_list)/len(cap_list) if cap_list else 0,
        "avg_op":  sum(op_list)/len(op_list)   if op_list  else 0,
    }

# ─────────────────────────────────────────────────────────────
#  COLOUR HELPER
# ─────────────────────────────────────────────────────────────

def _clr(val, mx):
    try:
        p = float(val)/mx
        if p >= 0.85: return "background-color:#bbf7d0;color:#14532d;font-weight:700"
        if p >= 0.60: return "background-color:#fef9c3;color:#713f12;font-weight:600"
        return "background-color:#fee2e2;color:#7f1d1d"
    except: return ""

# ─────────────────────────────────────────────────────────────
#  NIRF-STYLE HTML SCORE TABLE
# ─────────────────────────────────────────────────────────────

def _nirf_table(scores, college=""):
    scores  = {k: float(v) if v is not None else 0.0 for k,v in scores.items()}
    has_sub = any(k in scores for k in ["SS","FSR","FQE","FRU","PU","QP"])

    if has_sub:
        GROUPS = {
            "TLR": [("SS",20),("FSR",30),("FQE",20),("FRU",30)],
            "RP":  [("PU",35),("QP",40),("IPR",15),("FPPP",10)],
            "GO":  [("GPH",40),("GUE",15),("MS",25),("GPHD",20)],
            "OI":  [("RD",30),("WD",30),("ESCS",20),("PCS",20)],
            "PR":  [("PR",100)],
        }
        all_max = {p:m for ps in GROUPS.values() for p,m in ps}
    else:
        GROUPS  = {"TLR":[("TLR",100)],"RP":[("RP",100)],
                   "GO":[("GO",100)],"OI":[("OI",100)],"PR":[("PR",100)]}
        all_max = {p:100 for p in ["TLR","RP","GO","OI","PR"]}

    W = {"TLR":0.30,"RP":0.30,"GO":0.20,"OI":0.10,"PR":0.10}
    grp_scores = ({g: sum(scores.get(p,0) for p,_ in ps) for g,ps in GROUPS.items()}
                  if has_sub else {g: scores.get(g,0) for g in GROUPS})
    overall = round(sum(grp_scores.get(g,0)*W.get(g,0) for g in W), 2)

    s_td  = "border:1px solid #cbd5e1;padding:8px 14px;text-align:center;font-size:12.5px;white-space:nowrap"
    s_th  = "border:1px solid #cbd5e1;padding:8px 14px;text-align:center;font-size:12.5px;font-weight:700;background:#f1f5f9;white-space:nowrap"
    s_grp = "border:1px solid #cbd5e1;padding:8px 14px;text-align:center;font-size:12.5px;font-weight:700;color:white;white-space:nowrap"
    s_lbl = "border:1px solid #cbd5e1;padding:8px 14px;text-align:left;font-size:12.5px;font-weight:700;background:#f8fafc;white-space:nowrap"
    GRP_COLORS = {"TLR":"#991b1b","RP":"#166534","GO":"#1e40af","OI":"#581c87","PR":"#9a3412"}

    def score_cell(p, v):
        mx  = all_max.get(p,100)
        pct = v/mx if mx else 0
        bg  = "#bbf7d0" if pct>=0.85 else "#fef9c3" if pct>=0.6 else "#fee2e2"
        return f'<td style="{s_td};background:{bg};font-weight:600">{v:.2f}</td>'

    def total_cell(p):
        return f'<td style="{s_td};font-weight:600">{all_max.get(p,100):.2f}</td>'

    grp_header   = "".join(
        f'<th colspan="{len(ps)}" style="{s_grp};background:{GRP_COLORS.get(g,"#334155")}">{g}</th>'
        for g,ps in GROUPS.items())
    param_header = "".join(f'<th style="{s_th}">{p}</th>'
                           for ps in GROUPS.values() for p,_ in ps)
    score_row    = (f'<td style="{s_lbl}">Score</td>' +
                    "".join(score_cell(p, scores.get(p, 0.0))
                            for ps in GROUPS.values() for p,_ in ps))
    total_row    = (f'<td style="{s_lbl}">Total</td>' +
                    "".join(total_cell(p) for ps in GROUPS.values() for p,_ in ps))

    ov_col       = "#16a34a" if overall>=80 else "#d97706" if overall>=60 else "#dc2626"
    title_html   = (f'<div style="font-size:14px;font-weight:700;color:#1e293b;'
                    f'margin-bottom:6px">{college}</div>') if college else ""
    overall_html = (f'<div style="font-size:12px;color:#64748b;margin-top:5px;'
                    f'margin-bottom:12px">Overall: '
                    f'<b style="color:{ov_col};font-size:14px">{overall}</b></div>')

    return (f'{title_html}<div style="overflow-x:auto">'
            f'<table style="border-collapse:collapse;min-width:600px">'
            f'<thead><tr><td style="{s_td}"></td>{grp_header}</tr>'
            f'<tr><td style="{s_td}"></td>{param_header}</tr></thead>'
            f'<tbody><tr>{score_row}</tr><tr>{total_row}</tr></tbody>'
            f'</table></div>{overall_html}')

# ─────────────────────────────────────────────────────────────
#  MAIN TAB ENTRY POINT
# ─────────────────────────────────────────────────────────────

def score_calculator_tab():
    st.title("🎯 NIRF Score Calculator & Predictor")
    st.caption("Group scores from HTML · Sub-scores via Tesseract OCR · Formula fallback")
    st.divider()

    # ── Upload PDFs and JPG images directly ──────────────────────
    st.markdown("### 📁 Upload Files (Optional)")
    st.caption("Upload PDFs and matching score JPGs directly — bypasses URL scraping. Files are matched by name (e.g. IR-E-C-12345.pdf ↔ IR-E-C-12345.jpg).")

    up_col1, up_col2 = st.columns(2)
    with up_col1:
        uploaded_pdfs = st.file_uploader(
            "📄 Upload NIRF PDF files",
            type=["pdf"],
            accept_multiple_files=True,
            key="sc_upload_pdfs"
        )
    with up_col2:
        uploaded_jpgs = st.file_uploader(
            "🖼️ Upload score JPG/PNG images (optional)",
            type=["jpg", "jpeg", "png"],
            accept_multiple_files=True,
            key="sc_upload_jpgs"
        )

    if uploaded_pdfs:
        # Build JPG map keyed by filename-without-extension
        import os
        jpg_map = {}
        for jpg_file in (uploaded_jpgs or []):
            key = os.path.splitext(jpg_file.name)[0].lower()
            jpg_map[key] = jpg_file.read()

        matched = sum(
            1 for pdf in uploaded_pdfs
            if os.path.splitext(pdf.name)[0].lower() in jpg_map
        )
        st.info(
            f"📎 {len(uploaded_pdfs)} PDF(s) · "
            f"{len(uploaded_jpgs or [])} JPG(s) · "
            f"{matched} matched pair(s)"
        )

        if st.button("⚙️ Process Uploaded Files", use_container_width=True,
                    key="sc_upload_run", type="primary"):
            upload_prog   = st.progress(0)
            upload_status = st.empty()
            pdf_results   = []

            for idx, pdf_file in enumerate(uploaded_pdfs, start=1):
                upload_status.text(
                    f"Processing {idx}/{len(uploaded_pdfs)}: {pdf_file.name}")
                pdf_file.seek(0)
                pdf_bytes = pdf_file.read()
                name_key  = os.path.splitext(pdf_file.name)[0].lower()
                jpg_bytes = jpg_map.get(name_key)

                base = {
                    "_inst_id":     name_key,
                    "_name":        pdf_file.name,
                    "college_name": "",
                    "college_code": name_key,
                    "ug4_in": 0, "ug4_en": 0, "ug5_in": 0, "ug5_en": 0,
                    "pg2_in": 0, "pg2_en": 0, "pg3_in": 0, "pg3_en": 0,
                    "ug4_in_sum": 0, "ug5_in_sum": 0,
                    "pg2_in_sum": 0, "pg3_in_sum": 0,
                    "phd_ft": 0, "phd_pt": 0, "faculty": 0,
                    "avg_cap": 0, "avg_op": 0,
                    "_graph_scores": {}, "_score_source": "🧮 Formula",
                }

                # Parse PDF
                try:
                    pdf_data = parse_pdf(pdf_bytes)
                    base.update(pdf_data)
                except Exception as e:
                    base["_pdf_error"] = str(e)

                # Extract scores from JPG if available
                if jpg_bytes:
                    try:
                        scores = _extract_scores_tesseract(jpg_bytes)
                        if not scores or sum(1 for v in scores.values() if v is not None) < 10:
                            pil_scores = _extract_scores_pil_fallback(jpg_bytes)
                            if sum(1 for v in pil_scores.values() if v is not None) > \
                            sum(1 for v in scores.values() if v is not None):
                                scores = pil_scores
                        if scores and _is_plausible(scores):
                            base["_graph_scores"] = scores
                            base["_score_source"] = "📊 Tesseract"
                    except Exception as e:
                        base["_jpg_error"] = str(e)

                pdf_results.append(base)
                upload_prog.progress(idx / len(uploaded_pdfs))

            upload_status.text("✅ Done!")
            st.session_state["sc_pdfs"] = pdf_results

            # Summary metrics
            ocr_ok     = sum(1 for d in pdf_results if "Tesseract" in d.get("_score_source",""))
            formula_ok = sum(1 for d in pdf_results if "Formula"   in d.get("_score_source",""))
            pdf_ok     = sum(1 for d in pdf_results if d.get("ug4_en", 0) > 0)
            c1, c2, c3 = st.columns(3)
            c1.metric("Processed",    len(pdf_results))
            c2.metric("Scores (OCR)", ocr_ok)
            c3.metric("PDF data",     pdf_ok)
            if formula_ok:
                st.caption(f"ℹ️ {formula_ok} college(s) will use formula fallback — no matching JPG found.")
            st.success("✅ Files processed. Switch to SS · FSR · FQE · FRU tabs.")

    st.divider()

    tab_scrape, tab_ss, tab_fsr, tab_fqe, tab_fru, tab_predict = st.tabs([
        "🌐 Load Scores", "📐 SS", "👩‍🏫 FSR", "🎓 FQE", "💰 FRU", "🔮 Predict",
    ])

    with tab_scrape:  _load_tab()
    with tab_ss:      _ss_tab()
    with tab_fsr:     _fsr_tab()
    with tab_fqe:     _fqe_tab()
    with tab_fru:     _fru_tab()
    with tab_predict: _predict_tab()

# ─────────────────────────────────────────────────────────────
#  LOAD SCORES TAB
# ─────────────────────────────────────────────────────────────

def _load_tab():
    st.subheader("🌐 Load NIRF Scores")
    st.markdown(
        "Paste a NIRF 2025 ranking page URL **or** pick a preset.\n\n"
        "**What happens:**\n"
        "1. Scrape TLR · RP · GO · OI · PR from HTML\n"
        "2. Tesseract OCR on graph JPG → sub-score extraction\n"
        "3. CV bar detection as fallback\n"
        "4. If both fail → formula calculated from PDF data\n"
        "5. PDFs for enrollment & financial details"
    )

    PRESET_URLS = {
        "Engineering — Top 100":  "https://www.nirfindia.org/Rankings/2025/EngineeringRanking.html",
        "Engineering — 101–150":  "https://www.nirfindia.org/Rankings/2025/EngineeringRanking150.html",
        "Engineering — 151–200":  "https://www.nirfindia.org/Rankings/2025/EngineeringRanking200.html",
        "Engineering — 201–300":  "https://www.nirfindia.org/Rankings/2025/EngineeringRanking300.html",
        "Overall — Top 100":      "https://www.nirfindia.org/Rankings/2025/OverallRanking.html",
        "University — Top 100":   "https://www.nirfindia.org/Rankings/2025/UniversityRanking.html",
    }
    PDF_CDN = "https://www.nirfindia.org/nirfpdfcdn/2025/pdf/Engineering"

    c1, c2 = st.columns([2, 1])
    with c1:
        url = st.text_input("🔗 NIRF ranking page URL:",
                            placeholder="https://www.nirfindia.org/Rankings/2025/...",
                            key="sc_url")
    with c2:
        preset = st.selectbox("Or pick a preset:",
                              ["— choose —"] + list(PRESET_URLS.keys()),
                              key="sc_preset")
        if preset != "— choose —":
            url = PRESET_URLS[preset]
            st.caption(url)

    n_max     = st.slider("Max colleges to process", 5, 100, 20, step=5, key="sc_nmax")
    auto_pdf  = st.checkbox("Also download PDFs (enrollment & financial details)",
                            value=True, key="sc_auto")
    debug_ocr = st.checkbox("🔍 Show OCR debug (extracted scores per college)",
                            value=False, key="sc_debug_ocr")

    if st.button("🚀 Load Everything", use_container_width=True,
                 key="sc_run", type="primary"):
        if not url:
            st.error("Please enter a URL or pick a preset."); return

        prog = st.progress(0); status = st.empty()
        status.text("📡 Fetching ranking page...")
        try:
            rows = scrape_nirf_page(url)[:n_max]
        except Exception as e:
            st.error(f"Failed to fetch page: {e}"); return

        if not rows:
            st.error("No colleges found on this page."); return

        df = pd.DataFrame(rows)
        st.session_state["sc_df"] = df
        prog.progress(0.1)
        status.text(f"✅ Found {len(rows)} colleges — processing...")

        import concurrent.futures as cf

        def download_and_parse(row):
            inst_id   = row["Institute ID"]
            graph_url = row.get("graph_url")
            pdf_url   = f"{PDF_CDN}/{inst_id}.pdf"

            base = {
                "_inst_id": inst_id, "_name": row["Institute Name"],
                "college_name": row["Institute Name"], "college_code": inst_id,
                "ug4_in":0,"ug4_en":0,"ug5_in":0,"ug5_en":0,
                "pg2_in":0,"pg2_en":0,"pg3_in":0,"pg3_en":0,
                "ug4_in_sum":0,"ug5_in_sum":0,"pg2_in_sum":0,"pg3_in_sum":0,
                "phd_ft":0,"phd_pt":0,"faculty":0,"avg_cap":0,"avg_op":0,
                "_graph_scores": {}, "_score_source": "🧮 Formula",
            }

            # Priority 1: sub-scores already embedded in the HTML
            if row.get("sub_scores"):
                base["_graph_scores"] = row["sub_scores"]
                base["_score_source"] = "HTML"
            else:
                # Priority 2: Tesseract → CV
                graph_scores, img_source = parse_graph_image(
                    graph_url,
                    pr_score=row.get("PR (/100)"),
                    tlr_score=row.get("TLR (/100)")
                )
                if graph_scores and _is_plausible(graph_scores):
                    base["_graph_scores"] = graph_scores
                    base["_score_source"] = f"📊 {img_source}"
                else:
                    base["_graph_scores"] = {}
                    base["_score_source"] = "🧮 Formula"

            # PDF data (for formula fallback)
            if auto_pdf:
                try:
                    resp = _get(pdf_url, timeout=30)
                    if resp.content.startswith(b"%PDF"):
                        pdf_data = parse_pdf(resp.content)
                        base.update(pdf_data)
                    else:
                        base["_pdf_error"] = f"Not a PDF ({len(resp.content)} bytes)"
                except Exception as e:
                    base["_pdf_error"] = str(e)

            return base

        status.text("🔄 Processing colleges (Tesseract OCR + PDF download)...")
        pdf_results = []
        with cf.ThreadPoolExecutor(max_workers=6) as ex:
            futs = {ex.submit(download_and_parse, r): r for r in rows}
            done = 0
            for fut in cf.as_completed(futs):
                pdf_results.append(fut.result())
                done += 1
                prog.progress(0.1 + 0.85 * done / len(rows))
                status.text(f"🔄 Processed {done}/{len(rows)} colleges")

        order = {r["Institute ID"]: i for i, r in enumerate(rows)}
        pdf_results.sort(key=lambda x: order.get(x.get("_inst_id",""), 999))
        st.session_state["sc_pdfs"] = pdf_results

        src_counts: dict = {}
        for d in pdf_results:
            s = d.get("_score_source", "unknown")
            src_counts[s] = src_counts.get(s, 0) + 1

        html_ok    = src_counts.get("HTML", 0)
        ocr_ok     = sum(v for k,v in src_counts.items()
                         if "Tesseract" in k or "CV" in k)
        formula_ok = src_counts.get("🧮 Formula", 0)
        pdf_ok     = sum(1 for d in pdf_results if d.get("ug4_en", 0) > 0)
        pdf_err    = sum(1 for d in pdf_results if d.get("_pdf_error"))

        prog.progress(1.0)
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Colleges",    len(rows))
        c2.metric("From HTML",   html_ok,    help="Sub-scores in page HTML")
        c3.metric("From OCR/CV", ocr_ok,     help="Extracted from graph JPG")
        c4.metric("Formula",     formula_ok, help="Calculated from PDF data")
        c5.metric("PDF data",    pdf_ok,     help="Enrollment/financial from PDF")
        if pdf_err:
            st.warning(f"⚠️ {pdf_err} PDFs had errors.")

        st.success(f"✅ **{len(rows)} colleges loaded.** "
                   f"Switch to SS · FSR · FQE · FRU tabs now.")

        # ── OCR Debug ──────────────────────────────────────────
        if debug_ocr:
            st.subheader("🔍 OCR Debug — Extracted Scores per College")
            for d in pdf_results:
                name = d.get("college_name", d.get("_inst_id","?"))
                gs   = d.get("_graph_scores", {})
                src  = d.get("_score_source","?")
                with st.expander(
                    f"{name}  |  SS={gs.get('SS','—')}  |  Source={src}"):
                    if gs:
                        st.dataframe(
                            pd.DataFrame([{"Parameter": p,
                                           "Score": gs.get(p, "—"),
                                           "Max":   mx}
                                          for p, mx in zip(PARAMS, MAXES)]),
                            use_container_width=True, hide_index=True)
                    else:
                        st.info("No scores extracted from image.")

    # ── Display scraped group-score table ──────────────────────
    df = st.session_state.get("sc_df")
    if df is not None:
        st.divider()
        st.markdown(f"### 📊 {len(df)} colleges — Group Scores")
        score_cols = [c for c in ["TLR (/100)","RP (/100)","GO (/100)",
                                   "OI (/100)","PR (/100)","Total Score"]
                      if c in df.columns]

        def style_row(row):
            styles = [""] * len(row)
            for col in score_cols:
                if col in row.index:
                    idx = row.index.get_loc(col)
                    try:
                        v  = float(row[col] or 0)
                        p  = v / 100
                        bg = ("#bbf7d0" if p>=0.85 else
                              "#fef9c3" if p>=0.70 else
                              "#fee2e2" if p<0.55 else "")
                        if bg: styles[idx] = f"background-color:{bg};font-weight:600"
                    except: pass
            return styles

        display_df = df.drop(columns=["graph_url","sub_scores"], errors="ignore")
        st.dataframe(display_df.style.apply(style_row, axis=1),
                     use_container_width=True, hide_index=True)

        # ── NIRF-style score cards ──────────────────────────────
        pdfs = st.session_state.get("sc_pdfs", [])
        if pdfs:
            shown = st.slider("NIRF-style cards — top N", 1,
                              min(len(df), 30), min(5, len(df)), key="sc_show")
            st.markdown("---")
            inst_id_to_row = {row["Institute ID"]: row
                              for _, row in df.iterrows()}
            for d in pdfs[:shown]:
                gs = d.get("_graph_scores", {})
                if gs and any(k in gs for k in PARAMS):
                    full_scores = {p: float(gs.get(p) or 0) for p in PARAMS}
                    label = (f"#{d.get('_inst_id','')} "
                             f"{d.get('college_name','')} "
                             f"<span style='font-size:11px;color:#64748b'>"
                             f"({d.get('_score_source','')})</span>")
                    st.markdown(_nirf_table(full_scores, label),
                                unsafe_allow_html=True)
                else:
                    row = inst_id_to_row.get(d.get("_inst_id",""))
                    if row is not None:
                        grp = {g: float(row.get(f"{g} (/100)") or 0)
                               for g in ["TLR","RP","GO","OI","PR"]}
                        st.markdown(
                            _nirf_table(grp,
                                        f"#{row['Rank']} {row['Institute Name']} "
                                        f"(group scores only)"),
                            unsafe_allow_html=True)
        else:
            shown = st.slider("NIRF-style cards — top N", 1,
                              min(len(df),30), min(5,len(df)), key="sc_show2")
            for _, row in df.head(shown).iterrows():
                grp = {g: float(row.get(f"{g} (/100)") or 0)
                       for g in ["TLR","RP","GO","OI","PR"]}
                st.markdown(_nirf_table(grp,
                                        f"#{row['Rank']} {row['Institute Name']}"),
                            unsafe_allow_html=True)

        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="xlsxwriter") as w:
            display_df.to_excel(w, index=False, sheet_name="NIRF Scores")
        st.download_button("📥 Download Excel", buf.getvalue(), "nirf_scores.xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ─────────────────────────────────────────────────────────────
#  SS TAB
# ─────────────────────────────────────────────────────────────

def _ss_tab():
    st.subheader("📐 Student Strength (SS) — 20 marks")
    st.caption("Score from Tesseract OCR/CV on graph JPG, or formula from PDF data")

    pdfs = st.session_state.get("sc_pdfs")
    if not pdfs:
        st.info("Load colleges in the **Load Scores** tab first."); return

    rows = []
    for i, d in enumerate(pdfs):
        gs = d.get("_graph_scores", {})
        NP = d["phd_ft"] + d["phd_pt"]

        if gs.get("SS") is not None:
            score  = round(float(gs["SS"]), 2)
            source = d.get("_score_source", "📊 OCR")
        else:
            score  = calc_ss(d["ug4_in"], d["ug4_en"], d["ug5_in"], d["ug5_en"],
                             d["pg2_in"], d["pg2_en"], d["pg3_in"], d["pg3_en"], NP)
            source = "🧮 Formula"

        rows.append({
            "S.No":                            i + 1,
            "Institute Name":                  d["college_name"],
            "B.Tech — Sanctioned Intake (Σ)":  d.get("ug4_in_sum", 0),
            "B.Tech — Enrolled":               d["ug4_en"],
            "B.Tech Enrollment %":             round(d["ug4_en"]/d["ug4_in_sum"]*100, 2)
                                               if d.get("ug4_in_sum") else 0,
            "M.Tech — Sanctioned Intake (Σ)":  d.get("pg2_in_sum", 0),
            "M.Tech — Enrolled":               d["pg2_en"],
            "M.Tech Enrollment %":             round(d["pg2_en"]/d["pg2_in_sum"]*100, 2)
                                               if d.get("pg2_in_sum") else 0,
            "PhD — Full Time":                 d["phd_ft"],
            "PhD — Part Time":                 d["phd_pt"],
            "PhD — Total":                     NP,
            "SS Score (/ 20)":                 score,
            "Source":                          source,
        })

    df     = pd.DataFrame(rows)
    styled = (df.style
              .applymap(lambda v: _clr(v, 20), subset=["SS Score (/ 20)"])
              .format({
                  "SS Score (/ 20)":     "{:.2f}",
                  "B.Tech Enrollment %": "{:.2f}%",
                  "M.Tech Enrollment %": "{:.2f}%",
              }))
    st.dataframe(styled, use_container_width=True, hide_index=True)

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="xlsxwriter") as w:
        df.to_excel(w, index=False, sheet_name="SS")
    st.download_button("📥 Download SS Table", buf.getvalue(), "ss_scores.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ─────────────────────────────────────────────────────────────
#  FSR TAB
# ─────────────────────────────────────────────────────────────

def _fsr_tab():
    st.subheader("👩‍🏫 Faculty-Student Ratio (FSR) — 30 marks")
    st.caption("Score from Tesseract OCR/CV on graph JPG, or formula from PDF data")

    pdfs = st.session_state.get("sc_pdfs")
    if not pdfs:
        st.info("Load colleges in the **Load Scores** tab first."); return

    rows = []
    for i, d in enumerate(pdfs):
        gs = d.get("_graph_scores", {})
        NT = d["ug4_in"]*4 + d["ug5_in"]*5 + d["pg2_in"]*2 + d["pg3_in"]*3
        NP = d["phd_ft"] + d["phd_pt"]
        F  = d["faculty"]
        N  = NT + NP
        r  = round(F/N, 4) if N else 0

        if gs.get("FSR") is not None:
            score  = round(float(gs["FSR"]), 2)
            source = d.get("_score_source", "📊 OCR")
        else:
            score  = calc_fsr(F, NT, NP)
            source = "🧮 Formula"

        rows.append({
            "S.No":              i + 1,
            "Institute Name":    d["college_name"],
            "Institute Code":    d["college_code"],
            "Faculty (F)":       F,
            "NT (seats)":        NT,
            "NP (PhD)":          NP,
            "N = NT + NP":       N,
            "F/N Ratio":         r,
            "15 × F/N":          round(min(15*r, 1), 4),
            "FSR Score (/ 30)":  score,
            "Source":            source,
        })

    df     = pd.DataFrame(rows)
    styled = (df.style
              .applymap(lambda v: _clr(v, 30), subset=["FSR Score (/ 30)"])
              .format({"FSR Score (/ 30)": "{:.2f}"}))
    st.dataframe(styled, use_container_width=True, hide_index=True)

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="xlsxwriter") as w:
        df.to_excel(w, index=False, sheet_name="FSR")
    st.download_button("📥 Download FSR Table", buf.getvalue(), "fsr_scores.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ─────────────────────────────────────────────────────────────
#  FQE TAB
# ─────────────────────────────────────────────────────────────

def _fqe_tab():
    st.subheader("🎓 Faculty Quality & Experience (FQE) — 20 marks")
    st.caption("Score from Tesseract OCR/CV · manual entry as fallback")

    pdfs = st.session_state.get("sc_pdfs", [])

    ocr_rows = [{"Institute Name":  d["college_name"],
                 "FQE Score (/20)": round(float(d["_graph_scores"]["FQE"]), 2),
                 "Source":          d.get("_score_source","📊 OCR")}
                for d in pdfs
                if d.get("_graph_scores", {}).get("FQE") is not None]

    if ocr_rows:
        st.info("✅ FQE scores extracted from graph images.")
        df     = pd.DataFrame(ocr_rows)
        styled = (df.style
                  .applymap(lambda v: _clr(v, 20), subset=["FQE Score (/20)"])
                  .format({"FQE Score (/20)": "{:.2f}"}))
        st.dataframe(styled, use_container_width=True, hide_index=True)
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="xlsxwriter") as w:
            df.to_excel(w, index=False, sheet_name="FQE")
        st.download_button("📥 Download FQE Table", buf.getvalue(), "fqe_scores.xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        return

    st.info("FQE not available from image — enter manually below.")
    default = ([{"Institute": d["college_name"] or "College",
                 "FRA % (PhD)": 85, "F1 ≤8yr %": 33, "F2 8-15yr %": 33}
                for d in pdfs]
               or [{"Institute": "My College",
                    "FRA % (PhD)": 85, "F1 ≤8yr %": 33, "F2 8-15yr %": 33}])

    edited = st.data_editor(pd.DataFrame(default), num_rows="dynamic",
                            use_container_width=True, key="fqe_ed")

    if st.button("▶ Calculate FQE", use_container_width=True, key="fqe_run"):
        rows = []
        for _, row in edited.iterrows():
            fra   = float(row.get("FRA % (PhD)", 0))
            f1    = float(row.get("F1 ≤8yr %", 33))
            f2    = float(row.get("F2 8-15yr %", 33))
            f3    = max(100 - f1 - f2, 0)
            score, FQ, FE = calc_fqe(fra, f1, f2, f3)
            rows.append({
                "Institute":       row.get("Institute",""),
                "FRA % (PhD)":     fra,
                "F1 ≤8yr %":       f1,
                "F2 8-15yr %":     f2,
                "F3 >15yr %":      f3,
                "FQ (/10)":        FQ,
                "FE (/10)":        FE,
                "FQE Score (/20)": score,
            })
        df     = pd.DataFrame(rows)
        styled = (df.style
                  .applymap(lambda v: _clr(v, 20), subset=["FQE Score (/20)"])
                  .format({"FQE Score (/20)": "{:.2f}"}))
        st.dataframe(styled, use_container_width=True, hide_index=True)
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="xlsxwriter") as w:
            df.to_excel(w, index=False, sheet_name="FQE")
        st.download_button("📥 Download FQE Table", buf.getvalue(), "fqe_scores.xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ─────────────────────────────────────────────────────────────
#  FRU TAB
# ─────────────────────────────────────────────────────────────

def _fru_tab():
    st.subheader("💰 Financial Resources Utilisation (FRU) — 30 marks")
    st.caption("Score from Tesseract OCR/CV on graph JPG, or formula from PDF data")

    pdfs = st.session_state.get("sc_pdfs")
    if not pdfs:
        st.info("Load colleges in the **Load Scores** tab first."); return

    rows = []
    for i, d in enumerate(pdfs):
        gs       = d.get("_graph_scores", {})
        students = (d["ug4_en"]+d["ug5_en"]+d["pg2_en"]+d["pg3_en"]+
                    d["phd_ft"]+d["phd_pt"])
        BC = d["avg_cap"]/students if students else 0
        BO = d["avg_op"]/students  if students else 0

        if gs.get("FRU") is not None:
            score  = round(float(gs["FRU"]), 2)
            source = d.get("_score_source", "📊 OCR")
        else:
            score  = calc_fru(d["avg_cap"], d["avg_op"], students)
            source = "🧮 Formula"

        rows.append({
            "S.No":                    i + 1,
            "Institute Name":          d["college_name"],
            "Avg Capital Exp (₹ Cr)": round(d["avg_cap"]/1e7, 2),
            "Avg Opex (₹ Cr)":        round(d["avg_op"]/1e7,  2),
            "Total Students":          students,
            "BC ₹/student":           int(BC),
            "BO ₹/student":           int(BO),
            "f(BC)":                   round(min(BC/BC_IDEAL, 1), 4),
            "f(BO)":                   round(min(BO/BO_IDEAL, 1), 4),
            "7.5×f(BC)":              round(7.5*min(BC/BC_IDEAL, 1), 2),
            "22.5×f(BO)":             round(22.5*min(BO/BO_IDEAL, 1), 2),
            "FRU Score (/ 30)":        score,
            "Source":                  source,
        })

    df     = pd.DataFrame(rows)
    styled = (df.style
              .applymap(lambda v: _clr(v, 30), subset=["FRU Score (/ 30)"])
              .format({"FRU Score (/ 30)": "{:.2f}"}))
    st.dataframe(styled, use_container_width=True, hide_index=True)

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="xlsxwriter") as w:
        df.to_excel(w, index=False, sheet_name="FRU")
    st.download_button("📥 Download FRU Table", buf.getvalue(), "fru_scores.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ─────────────────────────────────────────────────────────────
#  PREDICT TAB
# ─────────────────────────────────────────────────────────────

def _predict_tab():
    st.subheader("🔮 Predict Scores for a New College")
    st.markdown("Enter your college's data. Scores calculated using official NIRF formulas.")

    c1, c2, c3 = st.columns(3)

    with c1:
        st.markdown("**🎓 Students**")
        ug4_in = st.number_input("B.Tech Intake",    0, value=500,  key="p_ug4i")
        ug4_en = st.number_input("B.Tech Enrolled",  0, value=480,  key="p_ug4e")
        pg2_in = st.number_input("M.Tech Intake",    0, value=200,  key="p_pg2i")
        pg2_en = st.number_input("M.Tech Enrolled",  0, value=190,  key="p_pg2e")
        phd_ft = st.number_input("PhD Full Time",    0, value=200,  key="p_pft")
        phd_pt = st.number_input("PhD Part Time",    0, value=30,   key="p_ppt")

    with c2:
        st.markdown("**👩‍🏫 Faculty & Finance**")
        faculty = st.number_input("Faculty Count",      0,   value=150,  key="p_fac")
        fra     = st.number_input("% Faculty with PhD", 0.0, value=80.0, key="p_fra")
        f1      = st.number_input("F1 — ≤8 yrs (%)",   0.0, value=33.0, key="p_f1")
        f2      = st.number_input("F2 — 8-15 yrs (%)", 0.0, value=33.0, key="p_f2")
        f3      = max(100.0 - f1 - f2, 0.0)
        st.info(f"F3 (>15 yrs): **{f3:.0f}%**")

    with c3:
        st.markdown("**💰 Financials (₹ Crore / year)**")
        cap_cr       = st.number_input("Avg Capital Exp",     0.0, value=40.0,  key="p_cap")
        op_cr        = st.number_input("Avg Operational Exp", 0.0, value=100.0, key="p_op")
        college_name = st.text_input("College Name", "My College", key="p_name")

    if st.button("🔮 Calculate All Scores", use_container_width=True,
                 key="p_run", type="primary"):
        NP        = phd_ft + phd_pt
        NT        = ug4_in*4 + pg2_in*2
        NE        = ug4_en  + pg2_en
        total_stu = NE + NP
        avg_cap   = cap_cr * 1e7
        avg_op    = op_cr  * 1e7

        ss_score           = calc_ss(ug4_in, ug4_en, 0, 0, pg2_in, pg2_en, 0, 0, NP)
        fsr_score          = calc_fsr(faculty, NT, NP)
        fqe_score, FQ, FE  = calc_fqe(fra, f1, f2, f3)
        fru_score          = calc_fru(avg_cap, avg_op, total_stu)
        tlr_total          = round(ss_score + fsr_score + fqe_score + fru_score, 2)

        st.markdown("---")
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("SS  / 20",  ss_score,  delta=f"{ss_score/20*100:.0f}%")
        m2.metric("FSR / 30",  fsr_score, delta=f"{fsr_score/30*100:.0f}%")
        m3.metric("FQE / 20",  fqe_score, delta=f"{fqe_score/20*100:.0f}%")
        m4.metric("FRU / 30",  fru_score, delta=f"{fru_score/30*100:.0f}%")
        m5.metric("TLR / 100", tlr_total, delta=f"{tlr_total:.0f}%")

        # Full 17-parameter table (RP/GO/OI/PR shown as 0 — not calculable here)
        st.markdown(_nirf_table({
            "SS": ss_score, "FSR": fsr_score, "FQE": fqe_score, "FRU": fru_score,
            "PU": 0.0, "QP": 0.0, "IPR": 0.0, "FPPP": 0.0,
            "GPH": 0.0, "GUE": 0.0, "MS": 0.0, "GPHD": 0.0,
            "RD": 0.0, "WD": 0.0, "ESCS": 0.0, "PCS": 0.0, "PR": 0.0,
        }, college_name), unsafe_allow_html=True)
        st.caption("RP · GO · OI · PR require publications, placements, "
                   "diversity and perception data.")

        detail = pd.DataFrame([
            {"Parameter": "SS — Student Strength",     "Score": ss_score,  "Max": 20,
             "% Achieved": f"{ss_score/20*100:.1f}%"},
            {"Parameter": "FSR — Faculty Ratio",       "Score": fsr_score, "Max": 30,
             "% Achieved": f"{fsr_score/30*100:.1f}%"},
            {"Parameter": "FQE — Faculty Quality",     "Score": fqe_score, "Max": 20,
             "% Achieved": f"{fqe_score/20*100:.1f}%"},
            {"Parameter": "FRU — Financial Resources", "Score": fru_score, "Max": 30,
             "% Achieved": f"{fru_score/30*100:.1f}%"},
            {"Parameter": "TLR TOTAL",                 "Score": tlr_total, "Max": 100,
             "% Achieved": f"{tlr_total:.1f}%"},
        ])

        def hl(row):
            if row["Parameter"] == "TLR TOTAL":
                return ["background-color:#1d4ed8;color:white;font-weight:700"]*len(row)
            try:
                p = row["Score"]/row["Max"]
                if p >= 0.85:
                    return ["background-color:#bbf7d0;color:#14532d;font-weight:600"]*len(row)
                if p >= 0.60:
                    return ["background-color:#fef9c3;color:#713f12"]*len(row)
                return ["background-color:#fee2e2;color:#7f1d1d"]*len(row)
            except:
                return [""]*len(row)

        st.dataframe(detail.style.apply(hl, axis=1),
                     use_container_width=True, hide_index=True)

        scraped = st.session_state.get("sc_df")
        if scraped is not None and "TLR (/100)" in scraped.columns:
            tlr_vals = scraped["TLR (/100)"].dropna()
            better   = int((tlr_vals < tlr_total).sum())
            pct      = round(better/len(tlr_vals)*100, 1)
            st.info(f"📊 Your TLR of **{tlr_total}** beats "
                    f"**{better}/{len(tlr_vals)}** ({pct}%) of scraped colleges.")

        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="xlsxwriter") as w:
            detail.to_excel(w, index=False, sheet_name="Prediction")
        st.download_button("📥 Download Prediction", buf.getvalue(),
                           "prediction.xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")