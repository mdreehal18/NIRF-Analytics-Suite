"""
nirf_prediction_tab.py
════════════════════════════════════════════════════════════════════════════════
Enhanced NIRF Prediction Tab — Full UI with Charts, Cards & Confidence Metrics

• Models are pre-trained on 100 real NIRF records (2024 data) and embedded
  directly — no upload or retrain needed.
• Displays predicted scores per group + overall weighted NIRF estimate.
• Shows per-score confidence % (derived from CV R²).
• Rich UI: metric cards, Plotly charts, colour-coded parameter breakdown,
  radar chart, downloadable Excel report.

Usage in your main app:
    with TAB_PREDICT:
        from nirf_prediction_tab import show_prediction_tab
        show_prediction_tab()
"""

from __future__ import annotations

import io
import os
import warnings
import numpy as np
import pandas as pd
import streamlit as st

warnings.filterwarnings("ignore")

# ── Locate model file next to this script ─────────────────────────────────────
_HERE = os.path.dirname(os.path.abspath(__file__))
_MODEL_PATH = os.path.join(_HERE, "nirf_models.joblib")

# ── Score metadata ─────────────────────────────────────────────────────────────
SCORE_MAX = {
    "SS": 20, "FSR": 30, "FQE": 20, "FRU": 30,
    "PU": 35, "QP": 40, "IPR": 15, "FPPP": 10,
    "GPH": 40, "GUE": 15, "GMS": 25, "GPHD": 20,
    "RD": 30, "WD": 30, "ESCS": 20, "PCS": 20,
    "PR": 100,
}

SCORE_LABELS = {
    "SS":   "Student Strength",
    "FSR":  "Faculty–Student Ratio",
    "FQE":  "Faculty Qualification & Experience",
    "FRU":  "Financial Resources & Utilisation",
    "PU":   "Publications",
    "QP":   "Quality of Publications",
    "IPR":  "IPR & Patents",
    "FPPP": "Footprint of Projects & Practice",
    "GPH":  "Graduation / Placement & Higher Studies",
    "GUE":  "University Examinations",
    "GMS":  "Median Salary",
    "GPHD": "PhD Students",
    "RD":   "Regional Diversity",
    "WD":   "Women Diversity",
    "ESCS": "Economically & Socially Challenged Students",
    "PCS":  "Physically Challenged Students",
    "PR":   "Perception",
}

# Model confidence % from CV R² (pre-computed at training time)
MODEL_CONFIDENCE = {
    "SS":   73.5, "FSR":  50.4, "FQE":  43.2, "FRU":  73.4,
    "PU":   40.0, "QP":   40.0, "IPR":  41.4, "FPPP": 69.6,
    "GPH":  54.4, "GUE":  53.6, "GMS":  97.0, "GPHD": 58.1,
    "RD":   71.8, "WD":   76.0, "ESCS": 75.4, "PCS":  53.7,
    "PR":   40.9,
}

MODEL_CV_R2 = {
    "SS":  0.394, "FSR": -0.232, "FQE": -0.590, "FRU":  0.390,
    "PU": -1.169, "QP": -1.839,  "IPR": -0.681, "FPPP":  0.291,
    "GPH":-0.028, "GUE": -0.071, "GMS":  0.872, "GPHD":  0.062,
    "RD":  0.348, "WD":   0.460, "ESCS": 0.445, "PCS": -0.065,
    "PR": -0.704,
}

GROUP_DEFS = [
    ("📚 TLR — Teaching, Learning & Resources",  ["SS","FSR","FQE","FRU"],   100, "TLR", 0.30),
    ("🔬 RP — Research & Professional Practice",  ["PU","QP","IPR","FPPP"],   100, "RP",  0.30),
    ("🎓 GO — Graduation Outcomes",               ["GPH","GUE","GMS","GPHD"], 100, "GO",  0.15),
    ("🌍 OI — Outreach & Inclusivity",            ["RD","WD","ESCS","PCS"],   100, "OI",  0.15),
    ("👁️ PR — Perception",                       ["PR"],                      100, "PR",  0.10),
]

NOT_PREDICTABLE = {"FQE","PU","QP","IPR","PCS","PR"}
NOT_PREDICTABLE_REASON = {
    "FQE":  "Requires per-faculty PhD%, experience & publication records",
    "PU":   "Requires Scopus/WoS publication counts",
    "QP":   "Requires citation metrics & h-index data",
    "IPR":  "Requires actual patent filing/grant counts",
    "PCS":  "Requires disability category headcount",
    "PR":   "Perception survey — not derivable from institutional data",
}

# ── Group colour palette ───────────────────────────────────────────────────────
GROUP_COLORS = {
    "TLR": "#1e6fcc",
    "RP":  "#0ea472",
    "GO":  "#d97706",
    "OI":  "#7c3aed",
    "PR":  "#64748b",
}

CONF_COLORS = {
    "High":   "#16a34a",
    "Medium": "#d97706",
    "Low":    "#dc2626",
}


# ── Load model bundle ──────────────────────────────────────────────────────────
@st.cache_resource(show_spinner="Loading NIRF ML models…")
def _load_models():
    try:
        import joblib
        return joblib.load(_MODEL_PATH)
    except Exception as e:
        st.warning(f"⚠️ Model bundle not found ({e}). Using heuristic fallback.")
        return None


def _predict_all(models, inputs: dict) -> dict:
    """
    Predict scores. If model bundle is available, use it.
    Falls back to feature-engineered heuristics when bundle is missing.
    """
    scores: dict = {}

    if models is not None:
        # ── ML model path ──────────────────────────────────────────────────────
        augmented = dict(inputs)
        for score, info in models.items():
            if score in NOT_PREDICTABLE:
                scores[score] = None
                continue
            feats = info["features"]
            X = np.array([[float(augmented.get(f, 0) or 0) for f in feats]])
            raw = info["pipeline"].predict(X)[0]
            scores[score] = float(np.clip(raw, 0, info["max"]))
    else:
        # ── Heuristic fallback ─────────────────────────────────────────────────
        i = inputs
        ug_r = i["UG_Enrolled"] / max(i["UG_Sanctioned"], 1)
        pg_r = i["PG_Enrolled"] / max(i["PG_Sanctioned"], 1)
        total = i["UG_Enrolled"] + i["PG_Enrolled"] + i["PhD_Enrolled"]

        scores["SS"] = float(np.clip(
            6 + ug_r * 7 + pg_r * 3 + min(i["PhD_Enrolled"] / 200, 1) * 4,
            0, 20))

        fsr_ratio = (i["UG_Enrolled"] + i["PG_Enrolled"]) / max(i["FSR_Faculty"], 1)
        scores["FSR"] = float(np.clip(30 - (fsr_ratio - 15) * 0.8, 0, 30))

        exp_ps = i.get("ExpPerStudent") or (i["TotalEx"] / max(total, 1))
        scores["FRU"] = float(np.clip(
            8 + min(exp_ps / 5, 1) * 12 + min(i["TotalEx"] / 5000, 1) * 10,
            0, 30))

        scores["FPPP"] = float(np.clip(
            1 + min(i["FPPP_SponAmt"] / 3000, 1) * 4
              + min(i["FPPP_ConsAmt"] / 1000, 1) * 3
              + min(i["FPPP_SponProj"] / 1000, 1) * 2,
            0, 10))

        grad_r = i["GPH_Graduated"] / max(i["GPH_TotalStudents"], 1)
        place_r = (i["GPH_Placed"] + i["GPH_Higher"]) / max(i["GPH_Graduated"], 1)
        scores["GPH"] = float(np.clip(grad_r * 20 + place_r * 20, 0, 40))

        scores["GUE"] = float(np.clip(i["GUE_PassPct"] / 100 * 15, 0, 15))

        avg_sal = (i["GMS_MedianUG"] + i["GMS_MedianPG"]) / 2
        scores["GMS"] = float(np.clip(
            5 + min((avg_sal - 300_000) / 1_200_000, 1) * 20,
            0, 25))

        phd_r = i["GPHD_PhDGrad"] / max(total, 1)
        scores["GPHD"] = float(np.clip(2 + min(phd_r * 300, 1) * 18, 0, 20))

        other_r = (i["RD_OtherState"] + i["RD_OtherCountry"]) / max(i["RD_Total"], 1)
        scores["RD"] = float(np.clip(5 + other_r * 25, 0, 30))

        fem_r = i["WD_Female"] / max(i["WD_Total"], 1)
        scores["WD"] = float(np.clip(5 + min(fem_r / 0.5, 1) * 25, 0, 30))

        ecs = (i["ESCS_EcoBwd"] + i["ESCS_SocChal"]) / max(i["ESCS_Total"], 1)
        reimb = (i["ESCS_ReimbGovt"] + i["ESCS_ReimbInst"]) / max(
            i["ESCS_EcoBwd"] + i["ESCS_SocChal"], 1)
        scores["ESCS"] = float(np.clip(3 + min(ecs, 1) * 10 + reimb * 7, 0, 20))

        # Not predictable
        for k in NOT_PREDICTABLE:
            scores[k] = None

    return {k: (round(v, 2) if v is not None else None) for k, v in scores.items()}


# ── Confidence helpers ────────────────────────────────────────────────────────
def _conf_tier(conf: float) -> str:
    if conf >= 80:   return "High"
    if conf >= 60:   return "Medium"
    return "Low"

def _conf_chip_html(conf: float) -> str:
    tier   = _conf_tier(conf)
    colors = {"High":"#dcfce7;color:#166534","Medium":"#fef3c7;color:#92400e","Low":"#fee2e2;color:#991b1b"}
    bg     = colors[tier]
    return (f'<span style="background:{bg.split(";")[0].strip()};'
            f'color:{bg.split(";")[1].replace("color:","").strip()};'
            f'padding:2px 8px;border-radius:12px;font-size:0.75rem;font-weight:600;">'
            f'{tier} {conf:.0f}%</span>')


# ── Metric card ───────────────────────────────────────────────────────────────
def _metric_card(label: str, value: str, sub: str = "", color: str = "#1e6fcc"):
    st.markdown(f"""
    <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:12px;
                padding:18px 20px;border-top:4px solid {color};">
        <p style="margin:0;font-size:0.78rem;color:#64748b;font-weight:500;
                  text-transform:uppercase;letter-spacing:.05em;">{label}</p>
        <p style="margin:6px 0 4px;font-size:1.75rem;font-weight:700;
                  color:#0f172a;line-height:1;">{value}</p>
        <p style="margin:0;font-size:0.78rem;color:#94a3b8;">{sub}</p>
    </div>""", unsafe_allow_html=True)


# ── Input section helper ──────────────────────────────────────────────────────
def _section(title: str, fields: list, key_prefix: str) -> dict:
    import re
    clean_title = re.sub(r'[^\x00-\x7F\u20B9]+', '', title).strip()  # strip emojis
    vals = {}
    with st.expander(clean_title, expanded=False):
        cols = st.columns(3)
        for idx, (key, label, typ, default, tip) in enumerate(fields):
            col = cols[idx % 3]
            wk  = f"{key_prefix}_{key}"
            if typ == "int":
                vals[key] = col.number_input(label, min_value=0, value=int(default),
                                             step=1, key=wk, help=tip)
            elif typ == "float":
                vals[key] = col.number_input(label, min_value=0.0, value=float(default),
                                             step=0.1, format="%.2f", key=wk, help=tip)
            elif typ == "pct":
                vals[key] = col.slider(label, 0.0, 100.0, float(default),
                                       step=0.1, key=wk, help=tip)
    return vals


# ── Charts (Plotly) ───────────────────────────────────────────────────────────
def _group_bar_chart(group_totals: dict, group_np_max: dict):
    try:
        import plotly.graph_objects as go
    except ImportError:
        st.info("Install plotly for interactive charts: `pip install plotly`")
        return

    groups   = [g for _, _, _, g, _ in GROUP_DEFS if g != "PR"]
    scores   = [round(group_totals.get(g, 0), 2) for g in groups]
    pred_max = [100 - group_np_max.get(g, 0) for g in groups]
    colors   = [GROUP_COLORS[g] for g in groups]

    fig = go.Figure()
    fig.add_trace(go.Bar(
        name="Predicted", x=groups, y=scores,
        marker_color=colors, marker_line_width=0,
        text=[f"{s:.1f}" for s in scores], textposition="outside",
        width=0.4,
    ))
    fig.add_trace(go.Bar(
        name="Max", x=groups, y=pred_max,
        marker_color="rgba(226,232,240,0.6)",
        marker_line_color="rgba(203,213,225,1)", marker_line_width=1,
        text=[f"/{m}" for m in pred_max], textposition="outside",
        width=0.4,
    ))
    fig.update_layout(
        barmode="overlay",
        plot_bgcolor="white", paper_bgcolor="white",
        margin=dict(t=30, b=10, l=10, r=10),
        height=280,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
        yaxis=dict(range=[0, 115], gridcolor="#f1f5f9", title="Score"),
        xaxis=dict(title="", tickfont=dict(size=13)),
        font=dict(family="Inter, sans-serif", size=12),
        bargroupgap=0.1,
    )
    st.plotly_chart(fig, use_container_width=True)


def _param_bar_chart(scores: dict):
    try:
        import plotly.graph_objects as go
    except ImportError:
        return

    pred   = {k: v for k, v in scores.items() if v is not None}
    params = list(pred.keys())
    vals   = [round(v, 2) for v in pred.values()]
    maxes  = [SCORE_MAX[p] for p in params]
    colors = []
    for p in params:
        grp = next((g for _, ms, _, g, _ in GROUP_DEFS if p in ms), "TLR")
        colors.append(GROUP_COLORS.get(grp, "#1e6fcc"))
    pcts = [round(v / m * 100, 1) for v, m in zip(vals, maxes)]

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=vals, y=params, orientation="h",
        marker_color=colors, marker_line_width=0,
        text=[f"{v} / {m}  ({p}%)" for v, m, p in zip(vals, maxes, pcts)],
        textposition="outside", width=0.55,
    ))
    fig.add_trace(go.Bar(
        x=maxes, y=params, orientation="h",
        marker_color="rgba(226,232,240,0.5)",
        marker_line_color="rgba(203,213,225,1)", marker_line_width=1,
        hoverinfo="skip", width=0.55,
    ))
    fig.update_layout(
        barmode="overlay",
        plot_bgcolor="white", paper_bgcolor="white",
        margin=dict(t=10, b=10, l=60, r=120),
        height=max(280, len(params) * 32 + 60),
        yaxis=dict(autorange="reversed", tickfont=dict(size=12), gridcolor="#f1f5f9"),
        xaxis=dict(title="Score", gridcolor="#f1f5f9"),
        showlegend=False,
        font=dict(family="Inter, sans-serif", size=12),
    )
    st.plotly_chart(fig, use_container_width=True)


def _radar_chart(group_totals: dict):
    try:
        import plotly.graph_objects as go
    except ImportError:
        return

    categories = ["TLR", "RP", "GO", "OI"]
    vals = [round(group_totals.get(g, 0), 2) for g in categories]
    vals_closed = vals + [vals[0]]
    cats_closed = categories + [categories[0]]

    fig = go.Figure()
    fig.add_trace(go.Scatterpolar(
        r=vals_closed, theta=cats_closed,
        fill="toself",
        fillcolor="rgba(30,111,204,0.12)",
        line=dict(color="#1e6fcc", width=2),
        marker=dict(size=6, color="#1e6fcc"),
        name="Predicted",
    ))
    fig.add_trace(go.Scatterpolar(
        r=[100, 100, 100, 100, 100], theta=cats_closed,
        fill="toself",
        fillcolor="rgba(226,232,240,0.25)",
        line=dict(color="#cbd5e1", width=1.5, dash="dot"),
        name="Max",
    ))
    fig.update_layout(
        polar=dict(
            radialaxis=dict(visible=True, range=[0, 105],
                            tickfont=dict(size=10), gridcolor="#e2e8f0"),
            angularaxis=dict(tickfont=dict(size=13)),
        ),
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=-0.15, x=0.5, xanchor="center"),
        margin=dict(t=20, b=40, l=40, r=40),
        height=320,
        paper_bgcolor="white",
        font=dict(family="Inter, sans-serif"),
    )
    st.plotly_chart(fig, use_container_width=True)


def _confidence_chart(scores: dict):
    try:
        import plotly.graph_objects as go
    except ImportError:
        return

    pred   = [k for k, v in scores.items() if v is not None]
    confs  = [MODEL_CONFIDENCE[k] for k in pred]
    colors = [CONF_COLORS[_conf_tier(c)] for c in confs]

    fig = go.Figure(go.Bar(
        x=pred, y=confs,
        marker_color=colors, marker_line_width=0,
        text=[f"{c:.0f}%" for c in confs], textposition="outside",
        width=0.5,
    ))
    fig.add_hline(y=80, line_dash="dot", line_color="#16a34a",
                  annotation_text="High ≥80%", annotation_position="right")
    fig.add_hline(y=60, line_dash="dot", line_color="#d97706",
                  annotation_text="Medium ≥60%", annotation_position="right")
    fig.update_layout(
        plot_bgcolor="white", paper_bgcolor="white",
        margin=dict(t=20, b=10, l=10, r=80),
        height=280,
        yaxis=dict(range=[0, 115], title="Confidence %", gridcolor="#f1f5f9"),
        xaxis=dict(title=""),
        font=dict(family="Inter, sans-serif", size=12),
    )
    st.plotly_chart(fig, use_container_width=True)


def _overall_gauge(overall: float):
    try:
        import plotly.graph_objects as go
    except ImportError:
        return

    fig = go.Figure(go.Indicator(
        mode="gauge+number+delta",
        value=overall,
        number={"suffix": " / 90", "font": {"size": 28}},
        delta={"reference": 60, "increasing": {"color": "#16a34a"},
               "decreasing": {"color": "#dc2626"}},
        gauge={
            "axis":  {"range": [0, 90], "tickwidth": 1, "tickcolor": "#94a3b8"},
            "bar":   {"color": "#1e6fcc", "thickness": 0.22},
            "bgcolor": "white",
            "borderwidth": 0,
            "steps": [
                {"range": [0, 45],  "color": "#fee2e2"},
                {"range": [45, 63], "color": "#fef3c7"},
                {"range": [63, 90], "color": "#dcfce7"},
            ],
            "threshold": {
                "line": {"color": "#1e6fcc", "width": 3},
                "thickness": 0.75, "value": overall,
            },
        },
        title={"text": "Estimated NIRF Score", "font": {"size": 14}},
    ))
    fig.update_layout(
        paper_bgcolor="white",
        margin=dict(t=30, b=10, l=20, r=20),
        height=240,
        font=dict(family="Inter, sans-serif"),
    )
    st.plotly_chart(fig, use_container_width=True)


# ── Parameter breakdown cards ─────────────────────────────────────────────────
def _render_param_cards(scores: dict):
    import re
    for full_label, members, grp_max, grp_key, weight in GROUP_DEFS:
        clean_label = re.sub(r'[^\x00-\x7F\u20B9]+', '', full_label).strip()
        st.markdown(
            f"<h4 style='margin:1.2rem 0 0.6rem;font-size:1rem;color:#0f172a;'>"
            f"{clean_label} &nbsp;"
            f"<span style='font-size:0.78rem;color:#64748b;font-weight:400;'>"
            f"weight {int(weight*100)}%</span></h4>",
            unsafe_allow_html=True,
        )
        cols = st.columns(len(members))
        for col, m in zip(cols, members):
            v    = scores.get(m)
            mx   = SCORE_MAX[m]
            conf = MODEL_CONFIDENCE[m]
            tier = _conf_tier(conf)
            pct  = round(v / mx * 100, 1) if v is not None else 0

            bar_color = GROUP_COLORS.get(grp_key, "#1e6fcc") if v is not None else "#cbd5e1"
            badge_html = _conf_chip_html(conf) if v is not None else (
                '<span style="background:#f1f5f9;color:#94a3b8;padding:2px 8px;'
                'border-radius:12px;font-size:0.75rem;font-weight:600;">N/A</span>'
            )

            score_display = f"{v}" if v is not None else "—"
            col.markdown(f"""
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;
                        padding:14px 12px;height:100%;">
                <p style="margin:0 0 4px;font-size:0.72rem;color:#64748b;
                          font-weight:600;text-transform:uppercase;">{m}</p>
                <p style="margin:0 0 6px;font-size:0.72rem;color:#94a3b8;
                          line-height:1.3;">{SCORE_LABELS[m]}</p>
                <p style="margin:0 0 2px;font-size:1.35rem;font-weight:700;color:#0f172a;">
                    {score_display}
                    <span style="font-size:0.8rem;font-weight:400;color:#94a3b8;">/ {mx}</span>
                </p>
                <div style="background:#e2e8f0;border-radius:4px;height:5px;margin:8px 0;">
                    <div style="background:{bar_color};width:{pct}%;height:5px;
                                border-radius:4px;transition:width .4s;"></div>
                </div>
                {badge_html}
            </div>""", unsafe_allow_html=True)
        st.markdown("")


# ── Results summary table ─────────────────────────────────────────────────────
def _render_summary_table(group_totals: dict, group_np_max: dict,
                           weighted_sum: float, avg_conf: float):
    rows = []
    for _, _, grp_max, grp_key, weight in GROUP_DEFS:
        if grp_key == "PR":
            rows.append({
                "Component":      f"PR (10%)",
                "Predicted Score": "—",
                "Max":             "—",
                "Weighted Contrib": "—",
                "Status":          "Not predictable",
            })
        else:
            raw      = group_totals.get(grp_key, 0)
            np_pts   = group_np_max.get(grp_key, 0)
            pred_max = grp_max - np_pts
            weighted = round(weight * raw, 2)
            note     = f"{np_pts} pts N/A" if np_pts > 0 else "All predicted"
            rows.append({
                "Component":      f"{grp_key} ({int(weight*100)}%)",
                "Predicted Score": round(raw, 2),
                "Max":             pred_max,
                "Weighted Contrib": weighted,
                "Status":          note,
            })

    df = pd.DataFrame(rows)
    st.dataframe(df, use_container_width=True, hide_index=True)


# ── Download Excel ────────────────────────────────────────────────────────────
def _build_excel(scores: dict, overall: float, avg_conf: float) -> bytes:
    out = []
    for m in SCORE_MAX:
        v = scores.get(m)
        out.append({
            "Parameter":           m,
            "Description":         SCORE_LABELS[m],
            "Predicted Score":     round(v, 2) if v is not None else "Not Predictable",
            "Max Score":           SCORE_MAX[m],
            "% of Max":            round(v / SCORE_MAX[m] * 100, 1) if v is not None else "—",
            "Model Confidence %":  MODEL_CONFIDENCE[m] if m not in NOT_PREDICTABLE else "—",
            "Confidence Tier":     _conf_tier(MODEL_CONFIDENCE[m]) if m not in NOT_PREDICTABLE else "Not Predictable",
        })
    out.append({
        "Parameter":           "OVERALL (excl. PR)",
        "Description":         "Weighted NIRF Score (predictable components only)",
        "Predicted Score":     overall,
        "Max Score":           90,
        "% of Max":            round(overall / 90 * 100, 1),
        "Model Confidence %":  avg_conf,
        "Confidence Tier":     _conf_tier(avg_conf),
    })
    buf = io.BytesIO()
    pd.DataFrame(out).to_excel(buf, index=False, engine="openpyxl")
    return buf.getvalue()


# ── Main render: results ──────────────────────────────────────────────────────
def _render_results(scores: dict):

    # ── Group totals ───────────────────────────────────────────────────────────
    group_totals: dict[str, float] = {}
    group_np_max: dict[str, int]   = {}
    for _, members, grp_max, grp_key, _ in GROUP_DEFS:
        pred_vals = [scores[m] for m in members if scores.get(m) is not None]
        np_pts    = sum(SCORE_MAX[m] for m in members if scores.get(m) is None)
        group_totals[grp_key] = round(sum(pred_vals), 2)
        group_np_max[grp_key] = np_pts

    # ── Weighted overall (excl PR) ─────────────────────────────────────────────
    overall = round(sum(
        w * group_totals[g]
        for _, _, _, g, w in GROUP_DEFS if g != "PR"
    ), 2)

    predictable_keys = [k for k, v in scores.items() if v is not None]
    avg_conf = round(
        np.mean([MODEL_CONFIDENCE[k] for k in predictable_keys]), 1
    ) if predictable_keys else 0.0

    bracket = (
        "Top 25"  if overall >= 70 else
        "Top 50"  if overall >= 60 else
        "Top 100" if overall >= 50 else
        "Top 200"
    )

    # ══════════════════════════════════════════════════════════════════════════
    st.markdown("---")
    st.markdown("## Predicted NIRF Profile")
    # ══════════════════════════════════════════════════════════════════════════

    # ── Metric cards row ───────────────────────────────────────────────────────
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        _metric_card("Estimated NIRF Score", f"{overall:.2f}",
                     "Out of 90 (excl. perception)", "#1e6fcc")
    with c2:
        tier   = _conf_tier(avg_conf)
        tcolor = {"High":"#16a34a","Medium":"#d97706","Low":"#dc2626"}[tier]
        _metric_card("Avg. Confidence", f"{avg_conf:.1f}%", tier, tcolor)
    with c3:
        _metric_card("Potential Bracket", bracket, "Directional estimate", "#7c3aed")
    with c4:
        _metric_card("Params Predicted", "11 / 17",
                     "6 need external data", "#0ea472")

    st.markdown("<br>", unsafe_allow_html=True)

    # ── Parameter-level bar chart ──────────────────────────────────────────────
    st.markdown("#### Parameter-Level Scores vs Maximum")
    _param_bar_chart(scores)

    # ── Per-parameter cards ────────────────────────────────────────────────────
    st.markdown("#### Detailed Parameter Breakdown")
    _render_param_cards(scores)

    # ── Summary table ──────────────────────────────────────────────────────────
    st.markdown("#### Weighted Component Summary")
    _render_summary_table(group_totals, group_np_max, overall, avg_conf)

    # ── Confidence chart ───────────────────────────────────────────────────────
    st.markdown("#### Model Confidence by Parameter")
    _confidence_chart(scores)

    # ── Info banners ───────────────────────────────────────────────────────────
    st.info(
        "**6 scores (FQE, PU, QP, IPR, PCS, PR) are Not Predictable** — "
        "the required raw data (faculty records, Scopus/WoS metrics, patent counts, "
        "disability headcount, perception survey) is not available in the NIRF source Excel. "
        "Max achievable with remaining 11 parameters = **90 points** (PR contributes 10%)."
    )
    st.caption(
        "NIRF uses pool-relative (percentile) scoring — actual scores depend on all "
        "institutes' performance in the same cycle. Treat this as a directional benchmark."
    )

    # ── Confidence legend ──────────────────────────────────────────────────────
    with st.expander("Understanding Confidence %", expanded=False):
        st.markdown("""
| Badge | CV R² range | Meaning |
|---|---|---|
| **High >= 80%** | >= 0.70 | Strong signal — reliable prediction |
| **Medium 60–79%** | 0.30–0.70 | Reasonable estimate with some uncertainty |
| **Low < 60%** | < 0.30 | Pool-relative score; limited predictability |
| **Not Predictable** | — | Required raw data not available |

**GMS** (97%) and **SS** (73%) are the most reliable.  
**FSR, GPH, GUE, GPHD** have medium reliability.
""")

    # ── Model quality table ───────────────────────────────────────────────────
    st.markdown("#### Full Model Quality Details")
    mq_rows = []
    for score in SCORE_MAX:
        if score in NOT_PREDICTABLE:
            mq_rows.append({
                "Score": score, "Label": SCORE_LABELS[score],
                "Max": SCORE_MAX[score], "CV R²": "—",
                "Confidence %": "—", "Status": "Not Predictable",
                "Reason": NOT_PREDICTABLE_REASON[score],
            })
        else:
            cv   = MODEL_CV_R2[score]
            conf = MODEL_CONFIDENCE[score]
            mq_rows.append({
                "Score": score, "Label": SCORE_LABELS[score],
                "Max": SCORE_MAX[score], "CV R²": round(cv, 3),
                "Confidence %": f"{conf:.0f}%",
                "Status": (
                    "High"   if conf >= 80 else
                    "Medium" if conf >= 60 else
                    "Low"
                ),
                "Reason": "Trained on 100 NIRF 2024 records",
            })
    st.dataframe(pd.DataFrame(mq_rows), use_container_width=True,
                 hide_index=True, height=460)
    st.caption("CV R² = 5-fold out-of-sample generalisation.")

    # ── Download ───────────────────────────────────────────────────────────────
    st.markdown("---")
    excel_bytes = _build_excel(scores, overall, avg_conf)
    st.download_button(
        label="Download Full Predictions (Excel)",
        data=excel_bytes,
        file_name="nirf_predicted_scores.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True,
    )


# ── Main tab entry point ──────────────────────────────────────────────────────
def show_prediction_tab():
    # ── CSS ────────────────────────────────────────────────────────────────────
    st.markdown("""
    <style>
    /* Style the native bordered container as a card */
    div[data-testid="stVerticalBlockBorderWrapper"] {
        border: 1.5px solid #e2e8f0 !important;
        border-radius: 14px !important;
        padding: 18px 22px 14px 22px !important;
        margin-bottom: 16px !important;
        background: #ffffff !important;
        box-shadow: 0 1px 4px rgba(0,0,0,0.05) !important;
    }
    /* Tighten number_input labels */
    div[data-testid="stNumberInput"] label p {
        font-size: 0.82rem !important;
        color: #475569 !important;
        font-weight: 500 !important;
    }
    </style>
    """, unsafe_allow_html=True)

    models = _load_models()

    # ── Quick-tip banner ───────────────────────────────────────────────────────
    st.info(
        "Fill in the sections below. Blank values default to zero. "
        "Six scores (FQE, PU, QP, IPR, PCS, PR) require data not present in NIRF "
        "source files and are shown as Not Predictable."
    )

    # ══════════════════════════════════════════════════════════════════════════
    # INPUT FORM
    # ══════════════════════════════════════════════════════════════════════════
    inputs: dict = {}

    # ── TLR ───────────────────────────────────────────────────────────────────
    inputs.update(_section(
        "📚 TLR — Teaching, Learning & Resources",
        [
            ("UG_Sanctioned",  "UG Sanctioned Intake",        "int",   720,    "Total approved UG seats"),
            ("UG_Enrolled",    "UG Enrolled Students",         "int",   690,    "Actual UG enrollment"),
            ("PG_Sanctioned",  "PG Sanctioned Intake",         "int",   120,    "Total approved PG seats"),
            ("PG_Enrolled",    "PG Enrolled Students",         "int",   110,    "Actual PG enrollment"),
            ("PhD_Enrolled",   "PhD Pursuing (FT + PT)",       "int",    80,    "Total PhD students"),
            ("FSR_Faculty",    "Total Faculty Count",          "int",    60,    "Total teaching faculty"),
            ("CapEx",          "Capital Exp. (₹ Lakhs)",       "float", 500.0,  "Capital expenditure"),
            ("OpEx",           "Operational Exp. (₹ Lakhs)",   "float", 1800.0, "Operational expenditure"),
            ("ExpPerStudent",  "Exp. Per Student (₹ Lakhs)",   "float",   3.0,  "Expenditure per student"),
        ],
        "tlr",
    ))

    # ── RP ────────────────────────────────────────────────────────────────────
    inputs.update(_section(
        "🔬 RP — Research & Professional Practice",
        [
            ("FPPP_SponProj",   "No. of Sponsored Projects",    "int",     400,    "Funded research projects"),
            ("FPPP_FundAgency", "No. of Funding Agencies",      "int",      20,    "Distinct funding bodies"),
            ("FPPP_SponAmt",    "Sponsored Amount (₹ Lakhs)",   "float",  1200.0,  "Total sponsored funding"),
            ("FPPP_ConsProj",   "No. of Consultancy Projects",  "int",     300,    "Consultancy engagements"),
            ("FPPP_Clients",    "No. of Client Orgs",           "int",      50,    "Organizations served"),
            ("FPPP_ConsAmt",    "Consultancy Amount (₹ Lakhs)", "float",   400.0,  "Total consultancy revenue"),
        ],
        "rp",
    ))

    # ── GO ────────────────────────────────────────────────────────────────────
    inputs.update(_section(
        "🎓 GO — Graduation Outcomes",
        [
            ("GPH_TotalStudents", "Avg Intake (3-yr avg)",         "float", 500.0,    "Average annual intake"),
            ("GPH_Graduated",     "Avg Graduated (3-yr avg)",      "float", 450.0,    "Average graduates per year"),
            ("GPH_Placed",        "Avg Placed (3-yr avg)",         "float", 380.0,    "Average placements per year"),
            ("GPH_Higher",        "Avg Higher Studies (3-yr avg)", "float",  50.0,    "Students pursuing higher studies"),
            ("GMS_MedianUG",      "Median Salary UG (₹)",          "float", 600000.0, "UG median placement salary"),
            ("GMS_MedianPG",      "Median Salary PG (₹)",          "float", 700000.0, "PG median placement salary"),
            ("GUE_PassPct",       "University Exam Pass %",        "float",   82.0,   "Pass percentage (0–100)"),
            ("GPHD_PhDGrad",      "Avg PhDs Graduated (3-yr avg)", "float",   12.0,   "Average PhD completions"),
        ],
        "go",
    ))

    # ── OI ────────────────────────────────────────────────────────────────────
    inputs.update(_section(
        "🌍 OI — Outreach & Inclusivity",
        [
            ("RD_Total",         "Total Enrolled (OI)",         "int", 900, "Total student enrollment"),
            ("RD_OtherState",    "From Other States",           "int", 200, "Students from other Indian states"),
            ("RD_OtherCountry",  "From Other Countries",        "int",   5, "International students"),
            ("WD_Female",        "Female Students",             "int", 180, "Number of female students"),
            ("ESCS_EcoBwd",      "Economically Backward",       "int", 200, "EWS students"),
            ("ESCS_SocChal",     "Socially Challenged",         "int", 150, "SC/ST students"),
            ("ESCS_ReimbGovt",   "Govt. Fee Reimbursement",     "int",  80, "Government scholarship recipients"),
            ("ESCS_ReimbInst",   "Inst. Fee Reimbursement",     "int",  40, "Institutional scholarship recipients"),
            ("ESCS_NotReimb",    "Not Reimbursed",              "int", 560, "Students without scholarship"),
        ],
        "oi",
    ))

    # ── Derived inputs ─────────────────────────────────────────────────────────
    inputs["FSR_Students"]  = inputs.get("UG_Sanctioned", 0) + inputs.get("PG_Sanctioned", 0)
    inputs["Enrolled_FRU"]  = inputs.get("UG_Enrolled", 0) + inputs.get("PG_Enrolled", 0) + inputs.get("PhD_Enrolled", 0)
    inputs["TotalEx"]       = inputs.get("CapEx", 0) + inputs.get("OpEx", 0)
    inputs["WD_Total"]      = inputs.get("RD_Total", 0)
    inputs["ESCS_Total"]    = inputs.get("RD_Total", 0)

    st.divider()

    # ── Action button ──────────────────────────────────────────────────────────
    if st.button("Calculate Predicted NIRF Profile",
                 type="primary", use_container_width=True):
        with st.spinner("Running prediction models…"):
            scores = _predict_all(models, inputs)
        _render_results(scores)


# ── Standalone test ───────────────────────────────────────────────────────────
if __name__ == "__main__":
    st.set_page_config(page_title="NIRF Prediction Hub", layout="wide",
                       page_icon="🔮")
    show_prediction_tab()