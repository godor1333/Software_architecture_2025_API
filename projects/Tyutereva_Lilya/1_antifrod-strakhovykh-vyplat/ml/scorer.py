import os
import joblib
import pandas as pd
from ml.feature_pipeline import FEATURE_NAMES


class InsuranceModelScorer:
    """Обёртка над обученной ML-моделью скоринга страховых заявок."""

    def __init__(self) -> None:
        model_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model.joblib")
        if not os.path.exists(model_path):
            from ml.train_model import train_and_evaluate
            train_and_evaluate()
        self.model = joblib.load(model_path)

    def predict_proba(self, features: dict) -> float:
        df = pd.DataFrame([[features[col] for col in FEATURE_NAMES]], columns=FEATURE_NAMES)
        proba = float(self.model.predict_proba(df)[0, 1])
        return round(max(0.0, min(1.0, proba)), 4)
