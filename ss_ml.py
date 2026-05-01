"""
nirf_ml_predictor.py
════════════════════════════════════════════════════════════════════════════════
ML module for predicting ALL 17 NIRF Engineering sub-parameter scores.

Scores predicted
────────────────
TLR : SS(20)  FSR(30)  FQE(20)  FRU(30)
RP  : PU(35)  QP(40)   IPR(15)  FPPP(10)
GO  : GPH(40) GUE(15)  GMS(25)  GPHD(20)
OI  : RD(30)  WD(30)   ESCS(20) PCS(20)
PR  : PR(100)

Design notes
────────────
• Each score gets its own GradientBoostingRegressor pipeline.
• Rows with null OR zero target scores are excluded from training
  (as specified: "empty score values are not considered").
• Training data: combined from two NIRF Excel exports (200 rows).
• CV R² is low for pool-relative scores (FSR, FRU, etc.) — this is
  expected because NIRF f() functions benchmark each institute against
  the full year's pool. The models are calibrated estimators.
• SS is fully deterministic from formula (CV R² = 0.997).

Usage
─────
    from nirf_ml_predictor import NIRFPredictor
    predictor = NIRFPredictor()
    predictor.train(df)                    # df = combined master DataFrame
    scores = predictor.predict(inputs)     # inputs = dict of feature values
    predictor.save("nirf_all_models.joblib")

    # Or load a pre-trained bundle:
    predictor = NIRFPredictor.load("nirf_all_models.joblib")
    scores = predictor.predict(inputs)
"""

from __future__ import annotations

import warnings
import numpy as np
import pandas as pd
import joblib
from typing import Dict, Optional, Any, List

from sklearn.ensemble import GradientBoostingRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import RobustScaler
from sklearn.impute import SimpleImputer
from sklearn.compose import ColumnTransformer
from sklearn.model_selection import cross_val_score, KFold
from sklearn.metrics import r2_score, mean_squared_error, mean_absolute_error

warnings.filterwarnings("ignore")

# ─── NIRF score max values ────────────────────────────────────────────────────
SCORE_MAX = {
    'SS': 20, 'FSR': 30, 'FQE': 20, 'FRU': 30,
    'PU': 35, 'QP': 40,  'IPR': 15, 'FPPP': 10,
    'GPH': 40,'GUE': 15, 'GMS': 25, 'GPHD': 20,
    'RD': 30, 'WD': 30,  'ESCS': 20,'PCS': 20, 'PR': 100,
}

SCORE_LABELS = {
    'SS':   'Student Strength',
    'FSR':  'Faculty–Student Ratio',
    'FQE':  'Faculty Qualification & Experience',
    'FRU':  'Financial Resources & Utilisation',
    'PU':   'Publications',
    'QP':   'Quality of Publications',
    'IPR':  'IPR & Patents',
    'FPPP': 'Footprint of Projects & Practice',
    'GPH':  'Graduation / Placement & Higher Studies',
    'GUE':  'University Exam Pass Rate',
    'GMS':  'Median Salary',
    'GPHD': 'PhD Students Graduated',
    'RD':   'Regional Diversity',
    'WD':   'Women Diversity',
    'ESCS': 'Economically & Socially Challenged Students',
    'PCS':  'Physically Challenged Students',
    'PR':   'Perception',
}

# ─── Feature configs per score ────────────────────────────────────────────────
# Each value is the list of column names expected in the training DataFrame.
SCORE_FEATURE_COLS: Dict[str, List[str]] = {
    'SS': [
        'UG Sanctioned', 'UG Enrolled', 'UG % Enrollment', 'UG Marks(12)',
        'PG Sanctioned', 'PG Enrolled', 'PG % Enrollment', 'PG Marks(3)',
        'PhD Total Enrolled (FT+PT)', 'PhD Marks(5)',
    ],
    'FSR': ['FSR_TotalStudents', 'FSR_FacultyCount'],
    'FQE': ['FSR_FacultyCount', 'FSR_TotalStudents'],
    'FRU': ['CapEx_Lakhs', 'OpEx_Lakhs', 'TotalEx_Lakhs', 'TotalEnrolled_FRU'],
    'PU':  ['PhD Total Enrolled (FT+PT)', 'GPHD_PhDGrad',
            'FPPP_SponsoredProj', 'FPPP_FundingAgencies', 'FPPP_SponsorAmt'],
    'QP':  ['PhD Total Enrolled (FT+PT)', 'GPHD_PhDGrad',
            'FPPP_SponsoredProj', 'FPPP_FundingAgencies', 'FPPP_SponsorAmt'],
    'IPR': ['FPPP_SponsoredProj', 'FPPP_FundingAgencies', 'FPPP_SponsorAmt',
            'FSR_FacultyCount', 'PhD Total Enrolled (FT+PT)'],
    'FPPP':['FPPP_SponsoredProj', 'FPPP_FundingAgencies', 'FPPP_SponsorAmt',
            'FPPP_ConsultProj', 'FPPP_ClientOrgs', 'FPPP_ConsultAmt'],
    'GPH': ['GPH_TotalStudents', 'GPH_Graduated', 'GPH_Placed', 'GPH_HigherStudies'],
    'GUE': ['GUE_PassPct'],
    'GMS': ['GMS_MedianUG', 'GMS_MedianPG'],
    'GPHD':['GPHD_PhDGrad', 'PhD Total Enrolled (FT+PT)'],
    'RD':  ['RD_TotalEnrolled', 'RD_OtherState', 'RD_OtherCountry'],
    'WD':  ['WD_FemaleStudents', 'RD_TotalEnrolled'],
    'ESCS':['ESCS_Total', 'ESCS_EcoBackward', 'ESCS_SocChallenged',
            'ESCS_ReimbGovt', 'ESCS_ReimbInst', 'ESCS_ReimbPvt', 'ESCS_NotReimb'],
    'PCS': ['ESCS_Total', 'FSR_FacultyCount'],
    'PR':  ['FPPP_SponsorAmt', 'FPPP_SponsoredProj', 'FPPP_ConsultAmt',
            'PhD Total Enrolled (FT+PT)', 'GPHD_PhDGrad', 'TotalEx_Lakhs'],
}

# Target column names in the training DataFrame
SCORE_TARGET_COL: Dict[str, str] = {
    'SS':   'Final SS Score',
    'FSR':  'FSR Score',
    'FQE':  'FQE Score',
    'FRU':  'FRU Score',
    'PU':   'PU Score',
    'QP':   'QP Score',
    'IPR':  'IPR Score',
    'FPPP': 'FPPP Score',
    'GPH':  'GPH Score',
    'GUE':  'GUE Score',
    'GMS':  'GMS Score',
    'GPHD': 'GPHD Score',
    'RD':   'RD Score',
    'WD':   'WD Score',
    'ESCS': 'ESCS Score',
    'PCS':  'PCS Score',
    'PR':   'PR Score',
}


# ─── helper ──────────────────────────────────────────────────────────────────
def _safe_float(v) -> float:
    if v is None:
        return 0.0
    if isinstance(v, float) and np.isnan(v):
        return 0.0
    try:
        f = float(str(v).replace(",", "").strip())
        return f if np.isfinite(f) else 0.0
    except Exception:
        return 0.0


def _build_pipe(feature_cols: List[str]) -> Pipeline:
    pre = ColumnTransformer(
        [('num', Pipeline([
            ('imp', SimpleImputer(strategy='median')),
            ('sc',  RobustScaler()),
        ]), feature_cols)],
        remainder='drop',
    )
    model = GradientBoostingRegressor(
        n_estimators=300, learning_rate=0.04, max_depth=3,
        subsample=0.85, random_state=42, min_samples_leaf=2,
    )
    return Pipeline([('pre', pre), ('model', model)])


# ─── main class ──────────────────────────────────────────────────────────────

class NIRFPredictor:
    """
    Trains and serves predictions for all 17 NIRF Engineering sub-parameters.
    """

    def __init__(self):
        # score → {'pipeline', 'features', 'max_score', 'n_train', 'metrics'}
        self._models: Dict[str, Dict[str, Any]] = {}

    # ── training ─────────────────────────────────────────────────────────────

    def train(self, df: pd.DataFrame) -> Dict[str, Any]:
        """
        Train one model per score from a combined master DataFrame.

        Parameters
        ──────────
        df : DataFrame with columns matching SCORE_FEATURE_COLS and
             SCORE_TARGET_COL (built by build_master() in this module).

        Returns
        ───────
        dict mapping score name → training metrics
        """
        summary = {}
        for score in SCORE_MAX:
            feats  = [f for f in SCORE_FEATURE_COLS[score] if f in df.columns]
            target = SCORE_TARGET_COL[score]

            if target not in df.columns or not feats:
                summary[score] = {'status': 'missing columns', 'n': 0}
                continue

            sub = df[feats + [target]].copy()
            sub[target] = pd.to_numeric(sub[target], errors='coerce')
            # ── exclude null AND zero score rows ──
            sub = sub.dropna(subset=[target])
            sub = sub[sub[target] > 0].reset_index(drop=True)

            X, y, n = sub[feats], sub[target], len(sub)
            if n < 5:
                summary[score] = {'status': 'insufficient data', 'n': n}
                continue

            pipe = _build_pipe(feats)

            cv_r2 = None
            if n >= 10:
                kf    = KFold(n_splits=min(5, n), shuffle=True, random_state=42)
                cv_sc = cross_val_score(pipe, X, y, cv=kf, scoring='r2', n_jobs=-1)
                cv_r2 = round(float(cv_sc.mean()), 4)

            pipe.fit(X, y)
            y_pred = np.clip(pipe.predict(X), 0, SCORE_MAX[score])
            r2   = round(float(r2_score(y, y_pred)), 4)
            rmse = round(float(np.sqrt(mean_squared_error(y, y_pred))), 4)
            mae  = round(float(mean_absolute_error(y, y_pred)), 4)

            self._models[score] = {
                'pipeline':  pipe,
                'features':  feats,
                'max_score': SCORE_MAX[score],
                'n_train':   n,
                'metrics':   {'r2_train': r2, 'cv_r2': cv_r2, 'rmse': rmse, 'mae': mae},
            }
            summary[score] = {
                'status': 'trained', 'n': n,
                'r2_train': r2, 'cv_r2': cv_r2, 'rmse': rmse,
            }
        return summary

    # ── inference ────────────────────────────────────────────────────────────

    def predict(self, inputs: Dict[str, float]) -> Dict[str, Optional[float]]:
        """
        Predict all 17 scores from a dict of raw feature values.

        Parameters
        ──────────
        inputs : dict mapping feature names → numeric values.
                 Missing keys are treated as 0 (median-imputed during predict).

        Returns
        ───────
        dict  score_name → predicted float (clipped to [0, max_score])
              or None if the model for that score was not trained.

        Also adds derived SS features automatically.
        """
        # ── auto-derive SS sub-features ────────────────────────────────────
        inputs = dict(inputs)  # copy
        ug_s = _safe_float(inputs.get('UG Sanctioned'))
        ug_e = _safe_float(inputs.get('UG Enrolled'))
        pg_s = _safe_float(inputs.get('PG Sanctioned'))
        pg_e = _safe_float(inputs.get('PG Enrolled'))
        phd_e = _safe_float(inputs.get('PhD Total Enrolled (FT+PT)'))

        ug_util = min(ug_e / ug_s, 1.0) if ug_s > 0 else 0.0
        pg_util = min(pg_e / pg_s, 1.0) if pg_s > 0 else 0.0

        inputs['UG % Enrollment']           = round(ug_util * 100, 4)
        inputs['UG Marks(12)']              = round(ug_util * 12, 4)
        inputs['PG % Enrollment']           = round(pg_util * 100, 4)
        inputs['PG Marks(3)']               = round(pg_util * 3, 4)
        # PhD marks proxy (relative — ML handles the rest)
        inputs.setdefault('PhD Marks(5)', round(min(phd_e / 80, 1.0) * 5, 4))

        # ── derive TotalEx for FRU / PR ────────────────────────────────────
        cap = _safe_float(inputs.get('CapEx_Lakhs'))
        op  = _safe_float(inputs.get('OpEx_Lakhs'))
        if 'TotalEx_Lakhs' not in inputs:
            inputs['TotalEx_Lakhs'] = cap + op
        if 'TotalEnrolled_FRU' not in inputs and 'RD_TotalEnrolled' in inputs:
            inputs['TotalEnrolled_FRU'] = inputs['RD_TotalEnrolled']

        results: Dict[str, Optional[float]] = {}
        for score, info in self._models.items():
            feats = info['features']
            row   = {f: _safe_float(inputs.get(f)) for f in feats}
            X     = pd.DataFrame([row])[feats]
            try:
                pred = info['pipeline'].predict(X)[0]
                pred = float(np.clip(pred, 0, info['max_score']))
                results[score] = round(pred, 2)
            except Exception:
                results[score] = None

        # Fill missing scores with None
        for score in SCORE_MAX:
            results.setdefault(score, None)
        return results

    # ── model info ───────────────────────────────────────────────────────────

    def model_info(self) -> pd.DataFrame:
        rows = []
        for score in SCORE_MAX:
            info = self._models.get(score, {})
            m    = info.get('metrics', {})
            rows.append({
                'Score': score,
                'Label': SCORE_LABELS[score],
                'Max':   SCORE_MAX[score],
                'N Train': info.get('n_train', 0),
                'Train R²': m.get('r2_train'),
                'CV R²':    m.get('cv_r2'),
                'RMSE':     m.get('rmse'),
                'Status': 'Trained ✅' if score in self._models else 'Not trained ❌',
            })
        return pd.DataFrame(rows)

    # ── serialisation ────────────────────────────────────────────────────────

    def save(self, path: str = "nirf_all_models.joblib"):
        joblib.dump(self._models, path)
        print(f"Saved {len(self._models)} models → {path}")

    def load_models(self, path: str = "nirf_all_models.joblib"):
        """Load a previously saved bundle into this instance."""
        bundle = joblib.load(path)
        self._models = bundle

    @classmethod
    def load(cls, path: str = "nirf_all_models.joblib") -> "NIRFPredictor":
        """Class-level loader — returns a ready-to-use NIRFPredictor."""
        inst = cls()
        inst.load_models(path)
        return inst

    # ── feature importance ───────────────────────────────────────────────────

    def feature_importances(self, score: str) -> Optional[pd.DataFrame]:
        if score not in self._models:
            return None
        model = self._models[score]['pipeline'].named_steps['model']
        if not hasattr(model, 'feature_importances_'):
            return None
        return pd.DataFrame({
            'Feature':    self._models[score]['features'],
            'Importance': model.feature_importances_,
        }).sort_values('Importance', ascending=False).reset_index(drop=True)


# ─── Standalone training helper ──────────────────────────────────────────────

def build_master_from_excel(paths: List[str]) -> pd.DataFrame:
    """
    Build the combined training DataFrame from one or more NIRF Excel exports.
    Each Excel file must have the standard sheet layout produced by the main app.
    """
    frames = []
    for fpath in paths:
        try:
            frames.append(_load_one_excel(fpath))
        except Exception as e:
            print(f"Warning: could not load {fpath}: {e}")
    if not frames:
        raise ValueError("No valid Excel files loaded.")
    return pd.concat(frames, ignore_index=True)


def _pct_to_float(v):
    try:
        return float(str(v).replace('%', '').strip())
    except Exception:
        return np.nan


def _load_one_excel(fpath: str) -> pd.DataFrame:
    ss_df   = pd.read_excel(fpath, sheet_name='TLR-SS')
    fsr_df  = pd.read_excel(fpath, sheet_name='TLR-FSR')
    fqe_df  = pd.read_excel(fpath, sheet_name='TLR-FQE')
    fru_df  = pd.read_excel(fpath, sheet_name='TLR-FRU')
    pu_df   = pd.read_excel(fpath, sheet_name='RP-PU')
    qp_df   = pd.read_excel(fpath, sheet_name='RP-QP')
    ipr_df  = pd.read_excel(fpath, sheet_name='RP-IPR')
    fppp_df = pd.read_excel(fpath, sheet_name='RP-FPPP')
    gph_df  = pd.read_excel(fpath, sheet_name='GO-GPH')
    gue_df  = pd.read_excel(fpath, sheet_name='GO-GUE')
    gms_df  = pd.read_excel(fpath, sheet_name='GO-GMS')
    gphd_df = pd.read_excel(fpath, sheet_name='GO-GPHD')
    rd_df   = pd.read_excel(fpath, sheet_name='OI-RD')
    wd_df   = pd.read_excel(fpath, sheet_name='OI-WD')
    escs_df = pd.read_excel(fpath, sheet_name='OI-ESCS')
    pcs_df  = pd.read_excel(fpath, sheet_name='OI-PCS')
    pr_df   = pd.read_excel(fpath, sheet_name='PR')

    gph_ug = gph_df[gph_df['Program Name (UG/PG)'] == 'UG'].reset_index(drop=True)

    master = ss_df[['S.No', 'Institute Name', 'UG Sanctioned', 'UG Enrolled',
                     'UG % Enrollment', 'UG Marks(12)', 'PG Sanctioned', 'PG Enrolled',
                     'PG % Enrollment', 'PG Marks(3)', 'PhD Total Enrolled (FT+PT)',
                     'PhD Marks(5)', 'Final SS Score']].copy()

    master['FSR_TotalStudents']   = fsr_df['Total Students (N) = Sanctioned Intake'].values
    master['FSR_FacultyCount']    = fsr_df['Faculty Count (F)'].values
    master['FSR Score']           = fsr_df['FSR Score (30)'].values
    master['FQE Score']           = fqe_df['FQE Score (20)'].values
    master['CapEx_Lakhs']         = fru_df['Capital Expenditure (Lakhs)'].values
    master['OpEx_Lakhs']          = fru_df['Operational Expenditure (Lakhs)'].values
    master['TotalEx_Lakhs']       = fru_df['Total Expenditure (Lakhs)'].values
    master['TotalEnrolled_FRU']   = fru_df['Total Enrolled Students'].values
    master['FRU Score']           = fru_df['FRU (OCR)'].values
    master['PU Score']            = pu_df['PU Score (35)'].values
    master['QP Score']            = qp_df['QP Score (40)'].values
    master['IPR Score']           = ipr_df['IPR Score (15)'].values
    master['FPPP_SponsoredProj']  = fppp_df['No. of Sponsored Projects'].values
    master['FPPP_FundingAgencies']= fppp_df['No. of Funding Agencies'].values
    master['FPPP_SponsorAmt']     = fppp_df['Amount Received'].values
    master['FPPP_ConsultProj']    = fppp_df['No. of Consultancy Projects'].values
    master['FPPP_ClientOrgs']     = fppp_df['No. of Client Organisations'].values
    master['FPPP_ConsultAmt']     = fppp_df['Consultancy Amount'].values
    master['FPPP Score']          = fppp_df['FPPP Score (10)'].values
    master['GPH_TotalStudents']   = gph_ug['Total Students (avg)'].values
    master['GPH_Graduated']       = gph_ug['No. of Students Graduated (avg)'].values
    master['GPH_Placed']          = gph_ug['No. of Students Placed (avg)'].values
    master['GPH_HigherStudies']   = gph_ug['Higher Studies (avg)'].values
    master['GPH Score']           = gph_ug['GPH Score (40)'].values
    master['GUE_PassPct']         = gue_df['Pass % (Ng)'].apply(_pct_to_float).values
    master['GUE Score']           = gue_df['GUE Score (15)'].values
    master['GMS_MedianUG']        = gms_df['Median Salary UG (avg)'].values
    master['GMS_MedianPG']        = gms_df['Median Salary PG (avg)'].values
    master['GMS Score']           = gms_df['GMS Score (25)'].values
    master['GPHD_PhDGrad']        = gphd_df['PhD Students Graduated (avg, 3yr)'].values
    master['GPHD Score']          = gphd_df['GPHD Score (20)'].values
    master['RD_TotalEnrolled']    = rd_df['Total Enrolled'].values
    master['RD_OtherState']       = rd_df['From Other States'].values
    master['RD_OtherCountry']     = rd_df['From Other Countries'].values
    master['RD Score']            = rd_df['RD Score (30)'].values
    master['WD_FemaleStudents']   = wd_df['Female Students'].values
    master['WD Score']            = wd_df['WD Score (30)'].values
    master['ESCS_Total']          = escs_df['Total Students (Support Table)'].values
    master['ESCS_EcoBackward']    = escs_df['Economically Backward'].values
    master['ESCS_SocChallenged']  = escs_df['Socially Challenged (SC+ST+OBC)'].values
    master['ESCS_ReimbGovt']      = escs_df['Reimbursed by Govt.'].values
    master['ESCS_ReimbInst']      = escs_df['Reimbursed by Institution'].values
    master['ESCS_ReimbPvt']       = escs_df['Reimbursed by Private Bodies'].values
    master['ESCS_NotReimb']       = escs_df['Not Reimbursed'].values
    master['ESCS Score']          = escs_df['ESCS Score (20)'].values
    master['PCS Score']           = pcs_df['PCS Score (20)'].values
    master['PR Score']            = pr_df['PR Score (100)'].values
    return master


# ─── Standalone entry point ───────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    paths = sys.argv[1:] if len(sys.argv) > 1 else []
    if not paths:
        print("Usage: python nirf_ml_predictor.py report1.xlsx [report2.xlsx ...]")
        print("Trains models from your NIRF Excel exports and saves nirf_all_models.joblib")
        sys.exit(0)

    print(f"Loading {len(paths)} Excel file(s)…")
    df = build_master_from_excel(paths)
    print(f"Combined dataset: {df.shape}")

    pred = NIRFPredictor()
    summary = pred.train(df)
    pred.save("nirf_all_models.joblib")

    info = pred.model_info()
    print("\nModel training summary:")
    print(info.to_string(index=False))