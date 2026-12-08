import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import pandas as pd
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.url_features import (
    PICKLE_URL_FEATURE_NAMES,
    URL_FEATURE_NAMES,
    classify_url,
    extract_url_features,
    extract_pickle_url_features,
    get_url_indicators,
    has_strong_url_indicators,
)


MODEL_PATH = Path(
    os.environ.get(
        "MODEL_PATH",
        str(Path(__file__).resolve().parents[1] / "models" / "incident_classifier.joblib"),
    )
)
CONFIDENCE_THRESHOLD = float(os.environ.get("MODEL_CONFIDENCE_THRESHOLD", "0.55"))
URL_MODEL_PATH = Path(
    os.environ.get(
        "URL_MODEL_PATH",
        str(Path(__file__).resolve().parents[1] / "models" / "url_classifier.pkl"),
    )
)
URL_CONFIDENCE_THRESHOLD = float(os.environ.get("URL_MODEL_CONFIDENCE_THRESHOLD", "0.6"))
CLASS_RISK_SCORES = {
    "ESPIONAGE": 90,
    "OPSEC_RISK": 88,
    "MALWARE": 85,
    "PHISHING": 82,
    "MALICIOUS_URL": 80,
    "IDENTITY_THEFT": 78,
    "FINANCIAL_FRAUD": 78,
    "SOCIAL_ENGINEERING": 72,
    "FAKE_EMAIL": 68,
    "FAKE_CALL": 65,
    "SPAM": 45,
    "OTHER": 40,
    "LEGITIMATE": 5,
}


def load_model_bundle() -> dict[str, Any] | None:
    if not MODEL_PATH.is_file():
        return None

    bundle = joblib.load(MODEL_PATH)
    if not isinstance(bundle, dict) or "pipeline" not in bundle or "model_version" not in bundle:
        raise ValueError(f"Invalid classifier artifact: {MODEL_PATH}")
    return bundle


def load_url_model_bundle() -> dict[str, Any] | None:
    if not URL_MODEL_PATH.is_file():
        return None

    bundle = joblib.load(URL_MODEL_PATH)
    if not isinstance(bundle, dict) or "model" not in bundle or "model_version" not in bundle:
        raise ValueError(f"Invalid URL classifier artifact: {URL_MODEL_PATH}")

    if "feature_columns" in bundle:
        model = bundle["model"]
        model_classes = {int(label) for label in getattr(model, "classes_", [])}
        if (
            bundle.get("feature_columns") != PICKLE_URL_FEATURE_NAMES
            or model_classes != {0, 1}
            or not callable(getattr(model, "predict_proba", None))
        ):
            raise ValueError(f"Invalid URL classifier artifact: {URL_MODEL_PATH}")
        return {**bundle, "artifact_type": "pickle"}

    if bundle.get("feature_names") == URL_FEATURE_NAMES:
        return {**bundle, "artifact_type": "joblib"}
    raise ValueError(f"Invalid URL classifier artifact: {URL_MODEL_PATH}")


model_bundle = load_model_bundle()
url_model_bundle = load_url_model_bundle()
app = FastAPI(title="CyberShield Incident Classifier", version="1.0.0")


class IncidentAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    requestId: str | None = None
    incidentId: str = Field(min_length=1, max_length=100)
    inputType: str = "TEXT"
    text: str = Field(min_length=1, max_length=10000)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("text")
    @classmethod
    def text_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text must not be blank")
        return value


class UrlAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    requestId: str | None = None
    url: str = Field(min_length=3, max_length=8192)

    @field_validator("url")
    @classmethod
    def url_must_be_analyzable(cls, value: str) -> str:
        extract_url_features(value)
        return value


@app.get("/health")
def health() -> dict[str, Any]:
    if model_bundle is None:
        raise HTTPException(status_code=503, detail="Classifier model is not trained yet")
    return {
        "status": "ok",
        "modelLoaded": True,
        "modelName": "cybershield-incident-classifier",
        "modelVersion": model_bundle["model_version"],
        "urlModelLoaded": url_model_bundle is not None,
    }


@app.post("/api/v1/analyze/incident")
def analyze_incident(request: IncidentAnalysisRequest) -> dict[str, Any]:
    if model_bundle is None:
        raise HTTPException(status_code=503, detail="Classifier model is not trained yet")

    pipeline = model_bundle["pipeline"]
    probabilities = pipeline.predict_proba([request.text])[0]
    classes = pipeline.named_steps["classifier"].classes_
    probability_by_class = {
        str(label): round(float(probability), 4)
        for label, probability in zip(classes, probabilities)
    }
    predicted_label = max(probability_by_class, key=probability_by_class.get)
    confidence = probability_by_class[predicted_label]
    classification = predicted_label if confidence >= CONFIDENCE_THRESHOLD else "UNKNOWN"
    risk_score = CLASS_RISK_SCORES.get(classification)

    if classification == "UNKNOWN":
        recommendation = "Low-confidence result. Manual review required."
        indicators = ["Classifier confidence is below the configured threshold"]
    elif classification == "LEGITIMATE":
        recommendation = "No known threat class was detected. Manual review is still recommended."
        indicators = []
    else:
        recommendation = "Potential threat detected. Verify the report and evidence manually."
        indicators = [f"Text classifier predicted {classification}"]

    return {
        "requestId": request.requestId or f"REQ-{uuid.uuid4().hex[:8].upper()}",
        "incidentId": request.incidentId,
        "inputType": request.inputType,
        "mlAvailable": True,
        "modelName": "cybershield-incident-classifier",
        "modelVersion": model_bundle["model_version"],
        "prediction": {
            "label": classification,
            "confidence": confidence,
            "riskScore": risk_score,
        },
        "probabilities": probability_by_class,
        "indicators": indicators,
        "recommendation": recommendation,
    }


@app.post("/api/v1/analyze/url")
def analyze_url(request: UrlAnalysisRequest) -> dict[str, Any]:
    if url_model_bundle is None:
        raise HTTPException(status_code=503, detail="URL classifier model is not trained yet")

    model = url_model_bundle["model"]
    if url_model_bundle.get("artifact_type") == "pickle":
        features = extract_pickle_url_features(request.url)
        feature_values = pd.DataFrame(
            [[features[name] for name in url_model_bundle["feature_columns"]]],
            columns=url_model_bundle["feature_columns"],
        )
        probabilities = model.predict_proba(feature_values)[0]
        probability_by_class = {
            int(label): float(probability)
            for label, probability in zip(model.classes_, probabilities)
        }
        confidence = max(probability_by_class.values())
        predicted_class = max(probability_by_class, key=probability_by_class.get)
        response_label = (
            {0: "LEGITIMATE", 1: "MALICIOUS_URL"}[predicted_class]
            if confidence >= URL_CONFIDENCE_THRESHOLD
            else "UNKNOWN"
        )
        risk_score = (
            round(probability_by_class[1] * 100)
            if response_label != "UNKNOWN"
            else None
        )
        response_probabilities = {
            "MALICIOUS_URL": round(probability_by_class[1], 4),
            "LEGITIMATE": round(probability_by_class[0], 4),
        }
        indicators = get_url_indicators(request.url, extract_url_features(request.url))
        if features["url_shortend"]:
            indicators.append("URL uses a known shortening service")
        model_name = url_model_bundle.get("model_name", "cybershield-url-classifier")
    else:
        features = extract_url_features(request.url)
        feature_values = [[features[name] for name in URL_FEATURE_NAMES]]
        probabilities = model.predict_proba(feature_values)[0]
        legacy_probabilities = {
            str(label): float(probability)
            for label, probability in zip(model.classes_, probabilities)
        }
        phishing_probability = legacy_probabilities["PHISHING"]
        confidence = max(legacy_probabilities.values())
        classification = classify_url(
            phishing_probability,
            has_strong_url_indicators(features),
            URL_CONFIDENCE_THRESHOLD,
        )
        response_label = "MALICIOUS_URL" if classification == "PHISHING" else classification
        risk_score = round(phishing_probability * 100) if classification != "UNKNOWN" else None
        response_probabilities = {
            "MALICIOUS_URL": round(phishing_probability, 4),
            "LEGITIMATE": round(legacy_probabilities["LEGITIMATE"], 4),
        }
        indicators = get_url_indicators(request.url, features)
        model_name = "cybershield-url-random-forest"

    if response_label == "UNKNOWN":
        recommendation = "Inconclusive URL-only result. Verify the URL through an official channel."
    elif response_label == "MALICIOUS_URL":
        recommendation = "Potential malicious URL. Do not open it or enter credentials; verify through an official channel."
    else:
        recommendation = "No malicious pattern was identified by this model. This does not guarantee the URL is safe."

    return {
        "requestId": request.requestId or f"REQ-{uuid.uuid4().hex[:8].upper()}",
        "inputType": "URL",
        "mlAvailable": True,
        "modelName": model_name,
        "modelVersion": url_model_bundle["model_version"],
        "prediction": {
            "label": response_label,
            "confidence": confidence,
            "riskScore": risk_score,
        },
        "probabilities": response_probabilities,
        "indicators": indicators,
        "recommendation": recommendation,
        "processedAt": datetime.now(timezone.utc).isoformat(),
    }
