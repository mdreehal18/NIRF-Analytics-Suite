"""
NIRF Score Predictor — ML Models trained on 100-college dataset
================================================================
Trains one RandomForest regressor per sub-parameter using the
features available in each table, then exposes a single
predict(table_name, feature_dict) → float interface.

Usage:
    from nirf_ml_predictor import NIRFPredictor
    predictor = NIRFPredictor()
    predictor.train_all(excel_path="nirf_report_*.xlsx")
    score = predictor.predict("SS", {"UG Sanctioned": 4216, "UG Enrolled": 4775, ...})
"""

import pandas as pd
import numpy as np
import joblib
import os
import re
from pathlib import Path
from sklearn.ensemble import RandomForestRegressor, GradientBoostingRegressor
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline
from sklearn.model_selection import cross_val_score
from sklearn.impute import SimpleImputer
from sklearn.metrics import r2_score, mean_absolute_error
from typing import Dict, Optional, Any

# ── Score ranges for clamping predictions ─────────────────────────────────────
SCORE_RANGES = {
    "SS":   (0, 20),
    "FSR":  (0, 30),
    "FQE":  (0, 20),
    "FRU":  (0, 30),
    "PU":   (0, 35),
    "QP":   (0, 40),
    "IPR":  (0, 15),
    "FPPP": (0, 10),
    "GPH":  (0, 40),
    "GUE":  (0, 15),
    "GMS":  (0, 25),
    "GPHD": (0, 20),
    "RD":   (0, 30),
    "WD":   (0, 30),
    "ESCS": (0, 20),
    "PCS":  (0, 20),
    "PR":   (0, 100),
}

# ── Feature → target mappings per table ───────────────────────────────────────
TABLE_CONFIG = {
    "SS": {
        "sheet":   "TLR-SS",
        "features": [
            "UG Sanctioned", "UG Enrolled", "UG % Enrollment",
            "PG Sanctioned", "PG Enrolled", "PG % Enrollment",
            "PhD Total Enrolled (FT+PT)",
            "UG Marks(12)", "PG Marks(3)", "PhD Marks(5)",
        ],
        "target":  "Final SS Score",
        "max":     20,
    },
    "FSR": {
        "sheet":   "TLR-FSR",
        "features": [
            "Total Students (N) = Sanctioned Intake",
            "Faculty Count (F)",
        ],
        "target":  "FSR Score (30)",
        "max":     30,
    },
    "FQE": {
        "sheet":   "TLR-FQE",
        "features": [],          # Only the score itself — used for passthrough
        "target":  "FQE Score (20)",
        "max":     20,
    },
    "FRU": {
        "sheet":   "TLR-FRU",
        "features": [
            "Capital Expenditure (Lakhs)",
            "Operational Expenditure (Lakhs)",
            "Total Expenditure (Lakhs)",
            "Total Enrolled Students",
            "% of Capital Expenditure",
            "% of Operational Expenditure",
            "CE Marks(7.5)",
            "OE Marks(22.5)",
        ],
        "target":  "FRU (OCR)",
        "max":     30,
    },
    "PU": {
        "sheet":   "RP-PU",
        "features": [],
        "target":  "PU Score (35)",
        "max":     35,
    },
    "QP": {
        "sheet":   "RP-QP",
        "features": [],
        "target":  "QP Score (40)",
        "max":     40,
    },
    "IPR": {
        "sheet":   "RP-IPR",
        "features": [],
        "target":  "IPR Score (15)",
        "max":     15,
    },
    "FPPP": {
        "sheet":   "RP-FPPP",
        "features": [
            "No. of Sponsored Projects",
            "No. of Funding Agencies",
            "Amount Received",
            "No. of Consultancy Projects",
            "No. of Client Organisations",
            "Consultancy Amount",
        ],
        "target":  "FPPP Score (10)",
        "max":     10,
    },
    "GPH": {
        "sheet":   "GO-GPH",
        "features": [
            "Total Students (avg)",
            "No. of Students Graduated (avg)",
            "No. of Students Placed (avg)",
            "Higher Studies (avg)",
        ],
        "target":  "GPH Score (40)",
        "max":     40,
        "agg": "mean_by_sno",  # GPH has 2 rows (UG+PG) per college
    },
    "GUE": {
        "sheet":   "GO-GUE",
        "features": [
            "Students Enrolled in Exam (avg)",
            "Students Graduated (avg)",
        ],
        "target":  "GUE Score (15)",
        "max":     15,
    },
    "GMS": {
        "sheet":   "GO-GMS",
        "features": [
            "Median Salary UG (avg)",
            "Median Salary PG (avg)",
        ],
        "target":  "GMS Score (25)",
        "max":     25,
    },
    "GPHD": {
        "sheet":   "GO-GPHD",
        "features": ["PhD Students Graduated (avg, 3yr)"],
        "target":  "GPHD Score (20)",
        "max":     20,
    },
    "RD": {
        "sheet":   "OI-RD",
        "features": [
            "Total Enrolled",
            "From Other States",
            "From Other Countries",
        ],
        "target":  "RD Score (30)",
        "max":     30,
    },
    "WD": {
        "sheet":   "OI-WD",
        "features": [
            "Total Enrolled",
            "Female Students",
        ],
        "target":  "WD Score (30)",
        "max":     30,
    },
    "ESCS": {
        "sheet":   "OI-ESCS",
        "features": [
            "Total Students (Support Table)",
            "Economically Backward",
            "Socially Challenged (SC+ST+OBC)",
            "Reimbursed by Govt.",
            "Reimbursed by Institution",
            "Reimbursed by Private Bodies",
            "Not Reimbursed",
        ],
        "target":  "ESCS Score (20)",
        "max":     20,
    },
    "PCS": {
        "sheet":   "OI-PCS",
        "features": [],
        "target":  "PCS Score (20)",
        "max":     20,
    },
    "PR": {
        "sheet":   "PR",
        "features": [],
        "target":  "PR Score (100)",
        "max":     100,
    },
}


def _clean_pct(v):
    """Convert '82.06%' → 82.06."""
    if isinstance(v, str):
        v = v.replace('%', '').strip()
        try:
            return float(v)
        except ValueError:
            return np.nan
    return v


def _clean_numeric(series: pd.Series) -> pd.Series:
    """Parse a column that may contain %, 'L' suffix, or plain numbers."""
    out = []
    for v in series:
        if pd.isna(v):
            out.append(np.nan)
            continue
        s = str(v).strip()
        # percentage
        if s.endswith('%'):
            try:
                out.append(float(s[:-1]))
                continue
            except ValueError:
                pass
        # Lakhs suffix
        if s.lower().endswith(' l') or s.lower().endswith('l'):
            try:
                out.append(float(re.sub(r'[^\d.]', '', s)))
                continue
            except ValueError:
                pass
        try:
            out.append(float(re.sub(r'[^\d.\-]', '', s)))
        except ValueError:
            out.append(np.nan)
    return pd.Series(out, index=series.index)


def _load_sheet(xl: pd.ExcelFile, sheet: str) -> pd.DataFrame:
    df = xl.parse(sheet)
    # Clean every column
    for col in df.columns:
        if col in ("S.No", "Institute Name", "Program Name (UG/PG)", "F/N Ratio",
                   "Expenditure Per Student", "Financial Year", "College Name",
                   "College ID", "Program", "Academic Year"):
            continue
        df[col] = _clean_numeric(df[col])
    return df


class NIRFPredictor:
    """
    Train and serve score predictions for all 17 NIRF sub-parameters.

    The predictor uses RandomForest for parameters with ≥3 features,
    and a simple formula-based or mean-prediction fallback for score-only tables
    (FQE, PU, QP, IPR, PCS, PR) where no input features are available.
    """

    def __init__(self, model_dir: str = "nirf_models"):
        self.model_dir = Path(model_dir)
        self.models: Dict[str, Any] = {}
        self.feature_cols: Dict[str, list] = {}
        self.score_means: Dict[str, float] = {}
        self.trained = False

    # ── Training ──────────────────────────────────────────────────────────────

    def train_all(self, excel_paths, verbose: bool = True):
        """
        Train models from one or more Excel report files.
        excel_paths: str, Path, or list thereof.
        """
        if isinstance(excel_paths, (str, Path)):
            excel_paths = [excel_paths]

        # Accumulate data from all files
        sheet_dfs: Dict[str, list] = {}
        for path in excel_paths:
            xl = pd.ExcelFile(path)
            for key, cfg in TABLE_CONFIG.items():
                sheet = cfg["sheet"]
                if sheet not in xl.sheet_names:
                    continue
                df = _load_sheet(xl, sheet)
                sheet_dfs.setdefault(sheet, []).append(df)

        results = {}
        for key, cfg in TABLE_CONFIG.items():
            sheet = cfg["sheet"]
            if sheet not in sheet_dfs:
                if verbose:
                    print(f"  [SKIP] {key}: sheet {sheet} not found")
                continue

            df = pd.concat(sheet_dfs[sheet], ignore_index=True)
            result = self._train_one(key, cfg, df, verbose)
            results[key] = result

        self.trained = True
        if verbose:
            print("\n=== Training Summary ===")
            for k, v in results.items():
                print(f"  {k:6s}: {v}")
        return results

    def _train_one(self, key: str, cfg: dict, df: pd.DataFrame, verbose: bool):
        target_col = cfg["target"]
        feature_cols = cfg["features"]

        if target_col not in df.columns:
            return "target column missing"

        # GPH: aggregate UG+PG rows per college
        if cfg.get("agg") == "mean_by_sno":
            df = df.groupby("S.No", dropna=True).mean(numeric_only=True).reset_index()

        # Store mean score for fallback
        valid_targets = pd.to_numeric(df[target_col], errors='coerce').dropna()
        self.score_means[key] = float(valid_targets.mean()) if len(valid_targets) else 0.0

        # Passthrough tables with no input features
        available_features = [c for c in feature_cols if c in df.columns]
        if not available_features:
            self.models[key] = None
            self.feature_cols[key] = []
            return f"no features → mean={self.score_means[key]:.2f}"

        # Build X, y
        X = df[available_features].copy()
        y = pd.to_numeric(df[target_col], errors='coerce')

        mask = y.notna()
        for col in available_features:
            X[col] = pd.to_numeric(X[col], errors='coerce')

        X = X[mask]
        y = y[mask]

        if len(y) < 5:
            self.models[key] = None
            self.feature_cols[key] = available_features
            return f"too few samples ({len(y)})"

        # Pipeline: impute → scale → RF
        pipeline = Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler",  StandardScaler()),
            ("model",   RandomForestRegressor(
                n_estimators=200,
                max_depth=6,
                min_samples_leaf=2,
                random_state=42,
            )),
        ])

        try:
            cv_scores = cross_val_score(pipeline, X, y, cv=min(5, len(y)),
                                        scoring="r2")
            pipeline.fit(X, y)
            self.models[key] = pipeline
            self.feature_cols[key] = available_features
            r2 = cv_scores.mean()
            mae = mean_absolute_error(y, pipeline.predict(X))
            return f"R²={r2:.3f}  MAE={mae:.3f}  n={len(y)}"
        except Exception as e:
            self.models[key] = None
            self.feature_cols[key] = available_features
            return f"training failed: {e}"

    # ── Prediction ────────────────────────────────────────────────────────────

    def predict(self, table_key: str, feature_dict: dict) -> Optional[float]:
        """
        Predict the score for a given sub-parameter.

        Parameters
        ----------
        table_key : str  e.g. "SS", "FSR", "FPPP"
        feature_dict : dict  mapping feature name → numeric value

        Returns
        -------
        float or None if model not available
        """
        if not self.trained:
            return None

        cfg = TABLE_CONFIG.get(table_key)
        if not cfg:
            return None

        lo, hi = SCORE_RANGES[table_key]
        model = self.models.get(table_key)
        feat_cols = self.feature_cols.get(table_key, [])

        # No-feature tables: return mean
        if model is None or not feat_cols:
            mean_val = self.score_means.get(table_key, 0.0)
            return round(float(np.clip(mean_val, lo, hi)), 2)

        # Build input row
        row = []
        for col in feat_cols:
            val = feature_dict.get(col, np.nan)
            try:
                row.append(float(val) if val not in (None, "", "nan") else np.nan)
            except (ValueError, TypeError):
                row.append(np.nan)

        X = pd.DataFrame([row], columns=feat_cols)
        try:
            pred = float(model.predict(X)[0])
            return round(float(np.clip(pred, lo, hi)), 2)
        except Exception:
            return round(float(np.clip(self.score_means.get(table_key, 0.0), lo, hi)), 2)

    def predict_all(self, features_by_table: Dict[str, dict]) -> Dict[str, Optional[float]]:
        """Predict scores for all tables at once."""
        return {key: self.predict(key, features_by_table.get(key, {}))
                for key in TABLE_CONFIG}

    # ── Persistence ───────────────────────────────────────────────────────────

    def save(self, path: str = "nirf_predictor.joblib"):
        joblib.dump({
            "models":       self.models,
            "feature_cols": self.feature_cols,
            "score_means":  self.score_means,
            "trained":      self.trained,
        }, path)
        print(f"Model saved → {path}")

    def load(self, path: str = "nirf_predictor.joblib"):
        if not os.path.exists(path):
            return False
        data = joblib.load(path)
        self.models       = data["models"]
        self.feature_cols = data["feature_cols"]
        self.score_means  = data["score_means"]
        self.trained      = data.get("trained", True)
        return True

    # ── Feature schema ────────────────────────────────────────────────────────

    def get_feature_schema(self) -> Dict[str, list]:
        """Return {table_key: [feature_col_names]} for UI rendering."""
        return {k: cfg["features"] for k, cfg in TABLE_CONFIG.items()}

    def get_score_col(self, table_key: str) -> str:
        return TABLE_CONFIG[table_key]["target"]

    def get_max_score(self, table_key: str) -> float:
        return TABLE_CONFIG[table_key]["max"]

    def is_formula_only(self, table_key: str) -> bool:
        """True for tables that have no input features (score only)."""
        return not bool(TABLE_CONFIG[table_key]["features"])


# ── Convenience: train + save in one call ─────────────────────────────────────

def build_predictor(excel_paths, save_path: str = "nirf_predictor.joblib",
                    verbose: bool = True) -> NIRFPredictor:
    predictor = NIRFPredictor()
    predictor.train_all(excel_paths, verbose=verbose)
    predictor.save(save_path)
    return predictor


# ── CLI entry point ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys, glob
    patterns = sys.argv[1:] or ["nirf_report_*.xlsx"]
    files = []
    for p in patterns:
        files.extend(glob.glob(p))
    if not files:
        print("No Excel files found. Pass paths as arguments.")
        sys.exit(1)
    print(f"Training on {len(files)} file(s): {files}")
    predictor = build_predictor(files)
    print("\nDone! Model saved to nirf_predictor.joblib")