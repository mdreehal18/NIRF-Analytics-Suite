"""
cv_test_tab.py
CV-based NIRF graph score extraction.

Key calibration insight:
  - PR score is already known from the HTML ranking page scrape
  - PR bar (last bar, orange) has known height in pixels
  - px_per_mark = PR_bar_true_height / PR_score
  - All other scores = (bar_true_height / px_per_mark), capped at param max
  - true_height = baseline_y - bar_top_y  (NOT bounding box height)
"""
import io
import requests
import numpy as np
import streamlit as st
import pandas as pd
import cv2
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


# ─────────────────────────────────────────────────────────────
#  HTTP HELPER
# ─────────────────────────────────────────────────────────────

def _get(url, timeout=20):
    s = requests.Session()
    retry = Retry(total=3, backoff_factor=1.0,
                  status_forcelist=[429, 500, 502, 503, 504])
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.mount("http://",  HTTPAdapter(max_retries=retry))
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "*/*",
    })
    r = s.get(url, timeout=timeout)
    r.raise_for_status()
    return r


# ─────────────────────────────────────────────────────────────
#  NIRF PARAMETER ORDER & MAX SCORES
# ─────────────────────────────────────────────────────────────

PARAMS = ["SS","FSR","FQE","FRU","PU","QP","IPR","FPPP",
          "GPH","GUE","MS","GPHD","RD","WD","ESCS","PCS","PR"]
MAXES  = [20,  30,   20,  30,   35,  40,  15,   10,
          40,  15,   25,  20,   30,  30,  20,   20,  100]


# ─────────────────────────────────────────────────────────────
#  CORE CV EXTRACTION
# ─────────────────────────────────────────────────────────────

def extract_scores_cv(img_bytes: bytes, pr_score: float = None, debug: bool = False):
    """
    Extract 17 sub-scores from a NIRF graph JPG using OpenCV bar detection.

    Args:
        img_bytes : raw JPEG bytes
        pr_score  : known PR score from HTML scrape (used as calibration anchor)
                    If None, falls back to estimating from chart dimensions.
        debug     : return debug imagery and measurements

    Calibration:
        - All bars share a common baseline (x-axis zero line)
        - true_height of a bar = baseline_y - bar_top_y
        - PR bar (last bar, orange) has known score = pr_score
        - px_per_mark = PR_true_height / pr_score
        - any bar's score = bar_true_height / px_per_mark  (capped at param max)
    """
    arr = np.frombuffer(img_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return {}, {"error": "Could not decode image"}

    h, w = img.shape[:2]

    # ── Crop: skip title (top 8%) and x-axis labels + table (bottom 32%) ──
    chart_top    = int(h * 0.05)
    chart_bottom = int(h * 0.68)
    chart = img[chart_top:chart_bottom, :]
    ch, cw = chart.shape[:2]

    # ── Threshold: isolate colored bars from white/light background ──
    gray = cv2.cvtColor(chart, cv2.COLOR_BGR2GRAY)
    _, thresh = cv2.threshold(gray, 210, 255, cv2.THRESH_BINARY_INV)

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    thresh = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel)
    thresh = cv2.morphologyEx(thresh, cv2.MORPH_OPEN,  kernel)

    # ── Find contours ──
    contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL,
                                    cv2.CHAIN_APPROX_SIMPLE)

    bars = []
    for cnt in contours:
        x, y, bw, bh = cv2.boundingRect(cnt)
        if bw * bh < 300:   continue   # noise
        if bw > cw * 0.12:  continue   # too wide (not a bar)
        if bh < ch * 0.03:  continue   # too short (noise)
        if x < cw * 0.03:   continue   # y-axis label region
        bars.append((x, y, bw, bh))

    bars = sorted(bars, key=lambda b: b[0])

    # ── Merge adjacent bars (same parameter, gap < 20px) ──
    merged = []
    for bar in bars:
        x, y, bw, bh = bar
        if merged and (x - (merged[-1][0] + merged[-1][2])) < 20:
            px, py, pw, ph = merged[-1]
            nx = min(px, x)
            ny = min(py, y)
            nw = max(px+pw, x+bw) - nx
            nh = max(py+ph, y+bh) - ny
            merged[-1] = (nx, ny, nw, nh)
        else:
            merged.append(bar)

    # ── Baseline: median of all bar bottoms (robust to outliers) ──
    if merged:
        bottoms    = [b[1] + b[3] for b in merged]
        baseline_y = int(np.median(bottoms)) - 3
    else:
        baseline_y = int(ch * 0.85)

    # ── Calibrate px_per_mark using PR bar ──
    # PR is always the last (rightmost) bar and its score comes from the HTML scrape
    calibration_source = "unknown"

    if pr_score and pr_score > 0 and len(merged) >= 17:
        # Use PR bar (index -1) as exact calibration anchor
        pr_bar        = merged[-1]
        pr_true_height = baseline_y - pr_bar[1]
        px_per_mark   = pr_true_height / pr_score
        calibration_source = f"PR bar anchor ({pr_score})"

    elif len(merged) >= 17:
        # No PR score provided — use the tallest bar as 100% reference
        # This is less accurate but works as a fallback
        max_true_h  = max(baseline_y - b[1] for b in merged)
        px_per_mark = max_true_h / 100.0
        calibration_source = "tallest bar = 100 (fallback)"

    else:
        # Very few bars — rough estimate
        px_per_mark = (baseline_y * 0.8) / 100.0
        calibration_source = "rough estimate (< 17 bars)"

    # ── Measure each bar ──
    bar_details = []
    for x, y, bw, bh in merged:
        true_h = baseline_y - y          # height from baseline to bar top
        score  = true_h / px_per_mark if px_per_mark > 0 else 0
        bar_details.append({
            "x": x, "y": y, "w": bw, "h": bh,
            "true_height_px": true_h,
            "raw_score":      round(score, 4),
            "center_x":       x + bw // 2,
        })

    # ── Map bars to NIRF parameters ──
    scores = {}
    for i, (param, max_score) in enumerate(zip(PARAMS, MAXES)):
        if i < len(bar_details):
            raw = bar_details[i]["raw_score"]
            scores[param] = round(min(max(raw, 0.0), float(max_score)), 2)
        else:
            scores[param] = 0.0

    debug_info = {
        "image_shape":        img.shape,
        "chart_shape":        chart.shape,
        "bars_detected":      len(merged),
        "bar_details":        bar_details,
        "chart_img":          chart,
        "thresh_img":         thresh,
        "baseline_y":         baseline_y,
        "px_per_mark":        round(px_per_mark, 4),
        "calibration_source": calibration_source,
        "pr_score_used":      pr_score,
    }

    return scores, debug_info


# ─────────────────────────────────────────────────────────────
#  TEST TAB UI
# ─────────────────────────────────────────────────────────────

def cv_test_tab():
    st.title("🔬 CV Score Extraction — Test Lab")
    st.caption("OpenCV bar detection · PR-anchored calibration · paste any NIRF graph JPG URL")
    st.divider()

    st.markdown("""
    **How it works:**
    1. Crops chart area (skips title + score table)
    2. Thresholds to isolate colored bars
    3. Finds contours → filters to bar shapes → merges splits
    4. Finds baseline from median bar bottom
    5. **Calibrates using PR score** (known from HTML scrape) as anchor
    6. `score = bar_true_height / px_per_mark`, capped at param max
    """)

    col1, col2 = st.columns([3, 1])
    with col1:
        url = st.text_input(
            "🔗 NIRF Graph JPG URL:",
            placeholder="https://www.nirfindia.org/nirfpdfcdn/2025/graph/Engineering/IR-E-U-0456.jpg",
            key="cv_url"
        )
    with col2:
        pr_score_input = st.number_input(
            "PR score (from ranking page)",
            min_value=0.0, max_value=100.0,
            value=0.0,    
            step=0.01,
            help="Must match the PR score for THIS specific college from the ranking page. "
                 "Wrong PR = wrong calibration for all scores.",
            key="cv_pr"
        )

    show_debug = st.checkbox("Show debug visuals", value=True, key="cv_debug")

    if st.button("🚀 Extract Scores", use_container_width=True,
                 key="cv_run", type="primary"):
        if not url:
            st.error("Please enter a JPG URL."); return

        with st.spinner("Fetching image and running CV extraction..."):
            try:
                resp = _get(url, timeout=20)
                if resp.content[:3] != b'\xff\xd8\xff':
                    st.error("URL did not return a valid JPEG."); return
                img_bytes = resp.content
            except Exception as e:
                st.error(f"Failed to fetch image: {e}"); return

            scores, debug = extract_scores_cv(
                img_bytes,
                pr_score=pr_score_input if pr_score_input > 0 else None,
                debug=show_debug
            )

        if "error" in debug:
            st.error(f"CV extraction failed: {debug['error']}"); return

        # ── Original image ──
        from PIL import Image as PILImage
        orig = PILImage.open(io.BytesIO(img_bytes))
        st.image(orig, caption="Original NIRF Graph", use_container_width=True)

        # ── Extracted scores table ──
        st.subheader("📊 Extracted Scores")
        st.caption(f"Calibration: {debug.get('calibration_source')} · "
                   f"px/mark: {debug.get('px_per_mark')} · "
                   f"baseline y: {debug.get('baseline_y')}")

        if not scores:
            st.warning("No scores extracted — check debug info below.")
        else:
            score_df = pd.DataFrame([
                {
                    "Parameter":       p,
                    "Extracted Score": scores.get(p, 0),
                    "Max":             mx,
                    "% of Max":        f"{round(scores.get(p,0)/mx*100, 1)}%",
                }
                for p, mx in zip(PARAMS, MAXES)
            ])

            def color_row(row):
                pct = row["Extracted Score"] / row["Max"] if row["Max"] else 0
                if pct >= 0.85: return ["background-color:#bbf7d0"] * len(row)
                if pct >= 0.60: return ["background-color:#fef9c3"] * len(row)
                return ["background-color:#fee2e2"] * len(row)

            styled = (score_df.style
                      .apply(color_row, axis=1)
                      .format({"Extracted Score": "{:.2f}", "Max": "{:.0f}"}))
            st.dataframe(styled, use_container_width=True, hide_index=True)

            c1, c2, c3 = st.columns(3)
            tlr = sum(scores.get(p, 0) for p in ["SS","FSR","FQE","FRU"])
            rp  = sum(scores.get(p, 0) for p in ["PU","QP","IPR","FPPP"])
            go  = sum(scores.get(p, 0) for p in ["GPH","GUE","MS","GPHD"])
            c1.metric("TLR / 100", round(tlr, 2))
            c2.metric("RP / 100",  round(rp,  2))
            c3.metric("GO / 100",  round(go,  2))

        # ── Debug ──
        if show_debug:
            st.divider()
            st.subheader("🔍 Debug Info")

            c1, c2 = st.columns(2)
            with c1:
                st.markdown(f"**Image shape:** {debug['image_shape']}")
                st.markdown(f"**Chart crop shape:** {debug['chart_shape']}")
                st.markdown(f"**Bars detected:** {debug['bars_detected']}")
            with c2:
                st.markdown(f"**Baseline y (px):** {debug['baseline_y']}")
                st.markdown(f"**px per mark:** {debug['px_per_mark']}")
                st.markdown(f"**Calibration:** {debug['calibration_source']}")

            # Threshold mask
            thresh_rgb = cv2.cvtColor(debug["thresh_img"], cv2.COLOR_GRAY2RGB)
            st.image(thresh_rgb,
                     caption="Threshold mask (white = detected bar pixels)",
                     use_container_width=True)

            # Bar details table
            if debug["bar_details"]:
                bar_df = pd.DataFrame(debug["bar_details"])
                bar_df.insert(0, "Param",
                              [PARAMS[i] if i < len(PARAMS) else "?"
                               for i in range(len(bar_df))])
                st.dataframe(bar_df, use_container_width=True, hide_index=True)

            # Annotated chart image
            chart_draw = debug["chart_img"].copy()
            # Draw baseline
            cv2.line(chart_draw,
                     (0, debug["baseline_y"]),
                     (chart_draw.shape[1], debug["baseline_y"]),
                     (255, 0, 0), 2)
            for i, b in enumerate(debug["bar_details"]):
                cv2.rectangle(chart_draw,
                               (b["x"], b["y"]),
                               (b["x"]+b["w"], b["y"]+b["h"]),
                               (0, 255, 0), 2)
                label = PARAMS[i] if i < len(PARAMS) else str(i)
                cv2.putText(chart_draw, label,
                            (b["x"], max(b["y"] - 5, 10)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 255), 1)

            chart_rgb = cv2.cvtColor(chart_draw, cv2.COLOR_BGR2RGB)
            st.image(chart_rgb,
                     caption="Detected bars (green) + baseline (blue)",
                     use_container_width=True)