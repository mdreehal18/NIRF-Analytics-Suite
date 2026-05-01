# NIRF Intelligence Platform — Detailed Operation Flow

> **Document Scope**: This document provides a comprehensive technical and functional explanation of the NIRF Intelligence Platform, focusing exclusively on the core files: `ss.py`, `ss_ml.py`, and `nirf_prediction_tab.py`. It is designed to enable engineers, architects, and technical writers to understand the system behavior and draw accurate architecture diagrams.

---

## Table of Contents

1. [System Overview](#1-system-overview)
2. [Entry Point — `ss.py`](#2-entry-point--sspy)
3. [ML Module — `ss_ml.py`](#3-ml-module--ss_mlpy)
4. [Prediction Tab — `nirf_prediction_tab.py`](#4-prediction-tab--nirf_prediction_tabpy)
5. [Complete Data Flow Walkthrough](#5-complete-data-flow-walkthrough)
6. [Non-Functional Characteristics](#6-non-functional-characteristics)
7. [Technology Stack](#7-technology-stack)

---

## 1. System Overview

The **NIRF Intelligence Platform** is a Streamlit-based web application that extracts, stores, analyzes, and predicts National Institutional Ranking Framework (NIRF) engineering ranking data from PDF reports published by Indian educational institutions.

This document covers only the following core files:

| File | Role |
|---|---|
| `ss.py` | Primary entry point; contains UI tabs, OCR pipeline, score calculations |
| `ss_ml.py` | ML wrapper; exposes `NIRFPredictor` class and score constants |
| `nirf_prediction_tab.py` | Standalone prediction tab interface |

### NIRF Scoring Framework (Engineering 2025)

The platform processes 17 metrics grouped into 5 categories:

| Category | Code | Max Score | Sub-Parameters |
|---|---|---|---|---|
| **Teaching, Learning & Resources** | TLR | 100 | SS (20), FSR (30), FQE (20), FRU (30) |
| **Research & Professional Practice** | RP | 100 | PU (35), QP (40), IPR (15), FPPP (10) |
| **Graduation Outcome** | GO | 100 | GPH (40), GUE (15), MS (25), GPHD (20) |
| **Outreach & Inclusivity** | OI | 100 | RD (30), WD (30), ESCS (20), PCS (20) |
| **Perception** | PR | 100 | PR (100) |

---

## 2. Entry Point — `ss.py`

### 2.1 File Purpose

`ss.py` is the **primary entry point** for the NIRF Intelligence Platform when launched via:

```bash
streamlit run ss.py
```

It is a **self-contained Streamlit application** that implements all 7 tabs directly within a single file. The file includes NIRF constants, score calculation functions, an OCR pipeline for extracting scores from PDF images, and the user interface for data extraction and prediction.

### 2.2 File Structure

The file is organized into the following logical sections:

**Imports and Dependencies**: The file imports all necessary libraries including streamlit for UI, pandas and numpy for data manipulation, requests for HTTP requests, BeautifulSoup for HTML parsing, pdfplumber for PDF extraction, OpenCV and PIL for image processing, pytesseract for OCR, and joblib for model serialization.

**NIRF Constants**: The file defines the canonical ordering of all 17 NIRF metrics and their valid score ranges. The `NIRF_METRICS_ORDER` list specifies the standard order: SS, FSR, FQE, FRU, PU, QP, IPR, FPPP, GPH, GUE, MS, GPHD, RD, WD, ESCS, PCS, PR. The `SCORE_RANGES` dictionary maps each metric to its minimum and maximum valid values.

**Weight Constants**: The file defines weight values for calculating certain metrics. `UG_WEIGHT` is set to 12, `PG_WEIGHT` is set to 3, and `PHD_WEIGHT` is set to 5, which together sum to the maximum SS score of 20. Similarly, `FRU_CE_WEIGHT` is 7.5 and `FRU_OE_WEIGHT` is 22.5, which sum to the maximum FRU score of 30.

**SS Calculation Function**: The `calc_ss_marks()` function computes the Student Strength (SS) score deterministically from enrollment data. It takes as input the enrolled and sanctioned counts for UG, PG, and PhD programs. For each program level, it calculates the utilization ratio by dividing enrolled count by sanctioned count, capping the ratio at 1.0. The function then multiplies each utilization ratio by its corresponding weight and sums the results to produce the final SS score.

**FRU Calculation Function**: The `calc_fru_marks()` function computes the Financial Resources and Utilisation (FRU) score by splitting the total FRU score into Capital Expenditure (CE) and Operational Expenditure (OE) components. It takes capital expenditure, operational expenditure, and total student count as inputs. The function calculates per-student expenditures for both categories, applies the respective weights, and distributes the total FRU score proportionally between CE and OE marks.

**OCR Score Extraction Functions**: The file contains a comprehensive OCR pipeline for extracting NIRF scores from PDF page images. The main function `extract_all_nirf_scores()` accepts image bytes and returns an OrderedDict mapping each of the 17 metric codes to their extracted numeric values.

The `_enhance_image()` function performs image preprocessing: it converts the input image to grayscale, applies CLAHE (Contrast Limited Adaptive Histogram Equalization) with a clip limit of 2.5 and tile grid size of 8x8, and applies fast NL means denoising with a h value of 10 to reduce noise before OCR processing.

The `_extract_scores_from_table_region()` function identifies the table region in the image (starting at 15% from the top), converts it to grayscale, scales it up by 4x using cubic interpolation for better OCR accuracy, applies adaptive Gaussian thresholding, and runs Tesseract OCR with multiple PSM (Page Segmentation Mode) configurations including 6, 4, and 11, and OEM (OCR Engine Mode) configurations 1 and 3. The function also attempts inverted thresholding to capture inverted text.

The `_parse_table_structure_v2()` function parses the raw OCR text to align metric names with their corresponding numeric scores. It splits the text into lines and searches for a line containing at least 6 of the 17 NIRF metric codes. Once found, it looks for a subsequent line (within 8 lines) containing at least 8 numeric values. The function then uses `_align_metrics_to_scores()` to map metric positions to score positions based on their character offsets in the text.

The `_fix_specific_metrics()` function provides pattern-based fallback for metrics that were not extracted in the primary parsing phase. It uses regex patterns such as `r'SS[\s:]+(\d+\.?\d*)'` to search for individual metric scores in the full OCR text, handling common OCR errors like misrecognized characters (e.g., 'O' instead of 'D', '5' instead of 'S').

**Tesseract Configuration**: The file attempts to configure Tesseract OCR at the path `C:\Program Files\Tesseract-OCR\tesseract.exe`. If Tesseract is not available, the `TESSERACT_AVAILABLE` flag is set to False and the OCR functions return empty results, relying on manual input instead.

**Tab Definitions**: The file implements 7 tabs accessible via sidebar navigation:

Tab 0 is labeled "Extract Data" and is implemented by the `extract_data_tab()` function. It allows users to enter a URL to scrape for PDF links, download the PDFs, run all extraction functions, and export the results to Excel.

Tab 1 is labeled "TLR" and is implemented by the `render_tlr_tab()` function. It displays the Student Strength (SS), Faculty-Student Ratio (FSR), Faculty Qualification and Experience (FQE), and Financial Resources and Utilisation (FRU) sub-tables with charts.

Tab 2 is labeled "RP" and is implemented by the `render_rp_tab()` function. It displays the Publications (PU), Quality of Publications (QP), IPR and Patents (IPR), and Footprint of Projects and Practice (FPPP) sub-tables.

Tab 3 is labeled "GO" and is implemented by the `render_go_tab()` function. It displays the Graduation/Placement and Higher Studies (GPH), University Exam Pass Rate (GUE), Median Salary (MS), and PhD Students Graduated (GPHD) sub-tables.

Tab 4 is labeled "OI" and is implemented by the `render_oi_tab()` function. It displays the Regional Diversity (RD), Women Diversity (WD), Economically and Socially Challenged Students (ESCS), and Physically Challenged Students (PCS) sub-tables.

Tab 5 is labeled "PR" and is implemented by the `render_pr_tab()` function. It displays the Perception (PR) score table.

Tab 6 is labeled "Predict" and is implemented by the `render_predict_tab()` function. It allows users to upload a NIRF PDF, performs OCR extraction, builds a feature dictionary, runs ML prediction, and displays the predicted scores with visualizations.

---

## 3. ML Module — `ss_ml.py`

### 3.1 File Purpose

`ss_ml.py` serves as the **ML wrapper module** that exposes the `NIRFPredictor` class and related constants to other parts of the application. It provides a clean interface for loading pre-trained models and making predictions without requiring direct knowledge of the underlying ML implementation in `nirf_ml_predictor.py`.

### 3.2 Exported Symbols

The file exports the following symbols for use by `ss.py` and other modules:

`NIRFPredictor`: The main predictor class imported from `nirf_ml_predictor.py`. This class provides methods for training models, making predictions, and serializing/deserializing model bundles.

`SCORE_MAX`: A dictionary mapping each of the 17 NIRF metric codes to their maximum possible score values. This dictionary is used to clamp predicted scores to valid ranges.

`SCORE_LABELS`: A dictionary mapping each metric code to its full descriptive name. For example, 'SS' maps to 'Student Strength', 'FSR' maps to 'Faculty-Student Ratio', and so on.

### 3.3 Import Mechanism

The file attempts to import `NIRFPredictor`, `SCORE_MAX`, and `SCORE_LABELS` from `nirf_ml_predictor.py` using a try-except block. If the import fails (due to missing dependencies or module errors), the `ML_AVAILABLE` flag is set to False, allowing the application to fall back to non-ML functionality.

### 3.4 Usage Pattern

When `ss.py` needs to perform ML prediction, it checks the `ML_AVAILABLE` flag. If True, it imports `NIRFPredictor` from `ss_ml.py` (which in turn imports from `nirf_ml_predictor.py`), loads the pre-trained model bundle, and calls the predict method with a feature dictionary.

---

## 4. Prediction Tab — `nirf_prediction_tab.py`

### 4.1 File Purpose

`nirf_prediction_tab.py` provides a **standalone prediction interface** that allows users to upload NIRF PDF reports and receive ML-predicted scores for all 17 metrics. This tab can be used as an alternative to the Predict tab embedded in `ss.py`.

### 4.2 Tab Function

The main function `nirf_prediction_tab()` implements the prediction tab UI and logic:

**UI Layout**: The function creates a Streamlit interface with a file uploader accepting PDF files, a button to trigger prediction, and output sections for displaying results.

**PDF Processing**: When the user uploads a PDF and clicks the predict button, the function uses pdfplumber to open the PDF and extract the first page as an image for OCR processing.

**OCR Extraction**: The function calls the OCR pipeline from `ss.py` (specifically the `extract_all_nirf_scores()` function) to extract metric values from the PDF image. If Tesseract is not available, the function falls back to pattern-based text extraction.

**Feature Dictionary Building**: The extracted OCR values are stored in a dictionary mapping each metric code to its value. Missing values default to 0.0.

**ML Prediction**: The function loads the pre-trained model bundle (`nirf_all_models.joblib`) using the `NIRFPredictor` class, passes the feature dictionary to the predict method, and receives predicted scores for all 17 metrics.

**Score Clamping**: Each predicted score is clamped to its valid range defined in `SCORE_MAX` to ensure scores are within acceptable bounds.

**Result Display**: The function displays the predicted scores in a table format, generates a radar chart using matplotlib to visualize the score distribution, and shows a comparison table contrasting raw OCR values (where available) against ML-predicted values.

### 4.3 Integration with ss.py

The `nirf_prediction_tab.py` module is designed to work alongside `ss.py`. While `ss.py` contains its own embedded Predict tab, `nirf_prediction_tab.py` provides a modular alternative that can be imported and used by `app.py` or other entry points.

---

## 5. Complete Data Flow Walkthrough

### Scenario: User uses the Predict tab in ss.py

**Step 1: User Input**
The user navigates to the Predict tab (Tab 6) in the Streamlit application launched via `streamlit run ss.py`. The user uploads a NIRF PDF file using the Streamlit file uploader component.

**Step 2: Image Conversion**
The system opens the uploaded PDF using pdfplumber and accesses the first page, which contains the summary table with all 17 NIRF metric scores. The system converts this page to an image using pdfplumber's `to_image()` method, which produces a PIL Image object. This image is then converted to raw bytes for OCR processing.

**Step 3: OCR Extraction**
The byte representation of the image is passed to the `extract_all_nirf_scores(img_bytes)` function defined in `ss.py`. This function performs several processing steps in sequence:

First, the image is enhanced using `_enhance_image(img)` which converts it to grayscale, applies CLAHE (Contrast Limited Adaptive Histogram Equalization) with a clip limit of 2.5 and a tile grid size of 8x8 to improve contrast, and applies fast NL means denoising with an h value of 10 to reduce image noise before OCR.

Second, the enhanced image is passed to `_extract_scores_from_table_region(img)` which crops the image to the table region (starting at 15% from the top to exclude headers), converts to grayscale, scales up by 4x using cubic interpolation to improve text resolution for OCR, applies adaptive Gaussian thresholding to binarize the image, and runs Tesseract OCR with multiple PSM (Page Segmentation Mode) configurations including 6, 4, and 11, and OEM (OCR Engine Mode) configurations 1 and 3. The function also attempts inverted thresholding to capture inverted text that may appear in the PDF.

Third, the raw OCR text is parsed by `_parse_table_structure_v2(text)` which splits the text into lines and searches for a line containing at least 6 of the 17 NIRF metric codes (SS, FSR, FQE, FRU, PU, QP, IPR, FPPP, GPH, GUE, MS, GPHD, RD, WD, ESCS, PCS, PR). Once such a line is found, it looks for a subsequent line (within 8 lines) containing at least 8 numeric values. The function then aligns metric names to numeric positions using `_align_metrics_to_scores(ml, sl)` by calculating character offsets and matching metric positions to the nearest score positions.

Fourth, any metrics that remain unfilled after the primary parsing are attempted via pattern-based fallback in `_fix_specific_metrics(scores, full_text)` which uses regex patterns like `r'SS[\s:]+(\d+\.?\d*)'` to find scores in the full OCR text, with special handling for commonly misrecognized characters.

**Step 4: Feature Dictionary Building**
The system builds a feature dictionary mapping each of the 17 NIRF metrics to either the OCR-extracted value or 0.0 if the metric was not found by the OCR process. This dictionary serves as the input to the ML predictor.

**Step 5: ML Prediction**
The system checks the `ML_AVAILABLE` flag (set during import of `ss_ml.py`). If True, it imports the `NIRFPredictor` class from `ss_ml.py` (which imports from `nirf_ml_predictor.py`). The system loads the pre-trained model bundle by calling `NIRFPredictor.load("nirf_all_models.joblib")` which uses joblib to deserialize the dictionary of 17 trained GradientBoostingRegressor models. It then calls `predictor.predict(feature_dict)` which passes each feature value through its corresponding model. The predicted outputs are clamped to their valid score ranges defined in `SCORE_MAX` (e.g., SS capped at 20, PR capped at 100).

**Step 6: Result Display**
The system displays the predicted scores in a table format with each metric code, its full name from `SCORE_LABELS`, and the predicted value. It generates a radar chart using matplotlib to visualize the score distribution across all 17 metrics, with the chart showing the predicted score as a percentage of the maximum possible score for each metric. It also shows a comparison table contrasting the raw OCR values (where available) against the ML-predicted values, allowing users to see where the OCR extraction may have been incomplete or incorrect.

### Scenario: User uses nirf_prediction_tab.py

**Step 1: User Input**
The user navigates to the prediction tab in the application (whether launched via `ss.py` or `app.py` with `nirf_prediction_tab.py` imported). The user uploads a NIRF PDF file.

**Step 2: PDF to Image**
The tab uses pdfplumber to open the PDF and convert the first page to an image for OCR processing, following the same process as described in the main scenario above.

**Step 3-6: Same as above**
The remaining steps follow the identical flow as the Predict tab in `ss.py`, from OCR extraction through result display.

---

## 6. Non-Functional Characteristics

### 6.1 Performance

| Operation | Approximate Time |
|---|---|
| PDF to image conversion | 1-2 seconds |
| Image enhancement (CLAHE + denoising) | 2-3 seconds |
| Tesseract OCR (multiple PSM configs) | 15-30 seconds |
| Text parsing and metric alignment | 1-2 seconds |
| ML model loading | 2-5 seconds |
| ML prediction (17 models) | 1-3 seconds |
| **Total (first run)** | **20-45 seconds** |
| **Total (subsequent with same PDF)** | **Same (no caching in predict tab)** |

### 6.2 Error Handling

| Component | Error Strategy |
|---|---|
| Tesseract not available | Set `TESSERACT_AVAILABLE = False`, return empty dict, rely on manual input |
| ML import failure | Set `ML_AVAILABLE = False`, disable prediction functionality |
| PDF open failure | Display error message, allow retry |
| OCR extraction failure | Fall back to pattern-based text extraction |
| Invalid score values | Clamp to valid range using `SCORE_MAX` |

### 6.3 Dependencies

| Package | Purpose |
|---|---|
| streamlit | UI framework |
| pdfplumber | PDF parsing and image extraction |
| pandas | Data manipulation |
| numpy | Numerical operations |
| opencv-python | Image processing |
| pytesseract | OCR wrapper |
| scikit-learn | ML models (via nirf_ml_predictor.py) |
| joblib | Model serialization |

---

## 7. Technology Stack

| Layer | Technology |
|---|---|
| **Frontend / UI** | Streamlit 1.x |
| **Language** | Python 3.11+ |
| **PDF Parsing** | pdfplumber |
| **OCR** | Tesseract OCR + pytesseract |
| **Image Processing** | OpenCV (cv2), PIL, NumPy |
| **ML** | scikit-learn (GradientBoostingRegressor) |
| **Serialization** | joblib |
| **Data Analysis** | pandas, NumPy |
| **Visualization** | matplotlib |

---

## Appendix A: NIRF Metric Codes Reference

| Code | Full Name | Category | Max Score |
|---|---|---|---|
| SS | Student Strength | TLR | 20 |
| FSR | Faculty-Student Ratio | TLR | 30 |
| FQE | Faculty Qualification & Experience | TLR | 20 |
| FRU | Financial Resources & Utilisation | TLR | 30 |
| PU | Publications | RP | 35 |
| QP | Quality of Publications | RP | 40 |
| IPR | IPR & Patents | RP | 15 |
| FPPP | Footprint of Projects & Practice | RP | 10 |
| GPH | Graduation / Placement & Higher Studies | GO | 40 |
| GUE | University Exam Pass Rate | GO | 15 |
| MS | Median Salary | GO | 25 |
| GPHD | PhD Students Graduated | GO | 20 |
| RD | Regional Diversity | OI | 30 |
| WD | Women Diversity | OI | 30 |
| ESCS | Economically & Socially Challenged Students | OI | 20 |
| PCS | Physically Challenged Students | OI | 20 |
| PR | Perception | PR | 100 |

---

*Document generated for architecture and diagram reference. Last updated: April 2026.*