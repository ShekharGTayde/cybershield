import csv
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app import main
from app.url_features import (
    PICKLE_URL_FEATURE_NAMES,
    URL_FEATURE_NAMES,
    classify_url,
    extract_pickle_url_features,
    extract_url_features,
    has_strong_url_indicators,
)
from train_url_classifier import train


class UrlClassifierTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original_url_model_bundle = main.url_model_bundle
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.dataset_path = Path(self.temporary_directory.name) / "urls.csv"
        self.model_path = Path(self.temporary_directory.name) / "url-model.joblib"
        with self.dataset_path.open("w", newline="", encoding="utf-8") as dataset_file:
            writer = csv.DictWriter(dataset_file, fieldnames=["url", "label"])
            writer.writeheader()
            rows = [
                ("https://www.example.com/about", "LEGITIMATE"),
                ("https://docs.example.org/reference", "LEGITIMATE"),
                ("http://example.net/contact", "LEGITIMATE"),
                ("https://shop.example.com/products", "LEGITIMATE"),
                ("https://news.example.org/latest", "LEGITIMATE"),
                ("https://example.net/help", "LEGITIMATE"),
                ("http://secure-login-account.example.xyz/verify", "PHISHING"),
                ("http://192.0.2.10/account/confirm", "PHISHING"),
                ("https://verify-wallet-update.example.top/login", "PHISHING"),
                ("http://xn--bad-domain-login.example.com/password", "PHISHING"),
                ("http://account-payment.example.info/secure/update", "PHISHING"),
                ("https://signin-confirm.example.xyz/account", "PHISHING"),
            ]
            writer.writerows({"url": url, "label": label} for url, label in rows)

        train(self.dataset_path, self.model_path)
        main.url_model_bundle = main.joblib.load(self.model_path)
        self.client = TestClient(main.app)

    def tearDown(self) -> None:
        main.url_model_bundle = self.original_url_model_bundle

    def test_feature_extraction_handles_scheme_and_ip(self) -> None:
        features = extract_url_features("https://192.0.2.1/login")
        self.assertEqual(features["has_https"], 1)
        self.assertEqual(features["has_ip_address"], 1)
        self.assertEqual(features["suspicious_keyword_count"], 1)
        self.assertTrue(set(URL_FEATURE_NAMES).issubset(features))

    def test_pickle_feature_extraction_matches_artifact_columns(self) -> None:
        features = extract_pickle_url_features("https://bit.ly/2abc?account=2")
        self.assertEqual(list(features), PICKLE_URL_FEATURE_NAMES)
        self.assertEqual(features["httpSecure"], 1)
        self.assertEqual(features["url_shortend"], 1)
        self.assertEqual(features["have_ip"], 0)
        self.assertEqual(features["digits"], 2)
        self.assertEqual(
            extract_pickle_url_features("http://secure-login.example.xyz/verify")["abnormal_url"],
            1,
        )
        self.assertEqual(extract_pickle_url_features("https://github.com")["abnormal_url"], 0)

    def test_strong_model_score_without_url_indicators_is_inconclusive(self) -> None:
        features = extract_url_features("https://github.com")
        self.assertFalse(has_strong_url_indicators(features))
        self.assertEqual(classify_url(0.99, False, 0.6), "UNKNOWN")

    def test_phishing_score_with_corroborating_indicators_is_phishing(self) -> None:
        features = extract_url_features("http://secure-login.example.xyz/verify")
        self.assertTrue(has_strong_url_indicators(features))
        self.assertEqual(classify_url(0.99, True, 0.6), "PHISHING")

    def test_missing_hostname_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            extract_url_features("javascript:alert(1)")

    def test_url_prediction_matches_expected_contract(self) -> None:
        original_bundle = main.url_model_bundle
        main.url_model_bundle = {
            "model": FixedUrlModel(),
            "model_version": "test-version",
            "feature_names": URL_FEATURE_NAMES,
        }
        response = self.client.post(
            "/api/v1/analyze/url",
            json={"requestId": "REQ-TEST", "url": "http://secure-login.example.xyz/verify"},
        )
        main.url_model_bundle = original_bundle
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["requestId"], "REQ-TEST")
        self.assertEqual(body["inputType"], "URL")
        self.assertEqual(body["prediction"]["label"], "MALICIOUS_URL")
        self.assertGreaterEqual(body["prediction"]["riskScore"], 0)
        self.assertIn("MALICIOUS_URL", body["probabilities"])
        self.assertTrue(body["mlAvailable"])

    def test_pickle_model_classifies_without_heuristic_indicator_gate(self) -> None:
        model = FixedPickleModel([0.645, 0.355])
        main.url_model_bundle = {
            "artifact_type": "pickle",
            "model": model,
            "model_version": "test-version",
            "model_name": "test-pickle-model",
            "feature_columns": PICKLE_URL_FEATURE_NAMES,
        }
        response = self.client.post(
            "/api/v1/analyze/url",
            json={"url": "https://github.com"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["prediction"]["label"], "LEGITIMATE")
        self.assertEqual(body["modelName"], "test-pickle-model")
        self.assertEqual(body["probabilities"]["LEGITIMATE"], 0.645)
        self.assertEqual(list(model.feature_frame.columns), PICKLE_URL_FEATURE_NAMES)
        self.assertEqual(model.feature_frame.loc[0, "httpSecure"], 1)

    def test_pickle_model_maps_class_one_to_malicious_url(self) -> None:
        main.url_model_bundle = {
            "artifact_type": "pickle",
            "model": FixedPickleModel([0.2, 0.8]),
            "model_version": "test-version",
            "feature_columns": PICKLE_URL_FEATURE_NAMES,
        }
        response = self.client.post(
            "/api/v1/analyze/url",
            json={"url": "https://github.com"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["prediction"]["label"], "MALICIOUS_URL")
        self.assertEqual(response.json()["prediction"]["riskScore"], 80)

    def test_invalid_url_is_rejected(self) -> None:
        response = self.client.post("/api/v1/analyze/url", json={"url": "javascript:alert(1)"})
        self.assertEqual(response.status_code, 422)

    def test_unconfirmed_phishing_score_returns_unknown_without_risk_score(self) -> None:
        original_bundle = main.url_model_bundle
        main.url_model_bundle = {
            "model": FixedUrlModel(),
            "model_version": "test-version",
            "feature_names": URL_FEATURE_NAMES,
        }
        response = self.client.post(
            "/api/v1/analyze/url",
            json={"url": "https://github.com"},
        )
        main.url_model_bundle = original_bundle
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["prediction"]["label"], "UNKNOWN")
        self.assertIsNone(response.json()["prediction"]["riskScore"])


class FixedUrlModel:
    classes_ = ["LEGITIMATE", "PHISHING"]

    def predict_proba(self, features):
        return [[0.01, 0.99]]


class FixedPickleModel:
    classes_ = [0, 1]

    def __init__(self, probabilities):
        self.probabilities = probabilities
        self.feature_frame = None

    def predict_proba(self, features):
        self.feature_frame = features
        return [self.probabilities]


if __name__ == "__main__":
    unittest.main()
