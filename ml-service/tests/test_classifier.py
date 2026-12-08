import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app import main
from train import train


class ClassifierTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.dataset_path = Path(self.temporary_directory.name) / "training.csv"
        self.model_path = Path(self.temporary_directory.name) / "model.joblib"
        self.dataset_path.write_text(
            "text,label\n"
            "Claim your free cash prize now,SPAM\n"
            "Win a gift card by clicking this link,SPAM\n"
            "Limited offer claim your reward,SPAM\n"
            "Meeting moved to tomorrow morning,LEGITIMATE\n"
            "Please send the project notes today,LEGITIMATE\n"
            "Lunch is planned for noon,LEGITIMATE\n"
            "Your account reward is ready,SPAM\n"
            "The weekly meeting starts at ten,LEGITIMATE\n"
            "Exclusive offer click to claim,SPAM\n"
            "I will call after the appointment,LEGITIMATE\n",
            encoding="utf-8",
        )
        train(self.dataset_path, self.model_path)
        main.model_bundle = main.joblib.load(self.model_path)
        self.client = TestClient(main.app)

    def test_health_reports_loaded_model(self) -> None:
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["modelLoaded"])

    def test_health_reports_untrained_model_as_unavailable(self) -> None:
        trained_bundle = main.model_bundle
        try:
            main.model_bundle = None
            response = self.client.get("/health")
            self.assertEqual(response.status_code, 503)
        finally:
            main.model_bundle = trained_bundle

    def test_incident_prediction_matches_node_contract(self) -> None:
        response = self.client.post(
            "/api/v1/analyze/incident",
            json={
                "requestId": "REQ-TEST",
                "incidentId": "CRF-2026-000001",
                "inputType": "TEXT",
                "text": "Claim your cash reward now",
                "metadata": {"source": "incident"},
            },
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["requestId"], "REQ-TEST")
        self.assertEqual(body["prediction"]["label"], "SPAM")
        self.assertGreaterEqual(body["prediction"]["confidence"], 0.55)
        self.assertIn("SPAM", body["probabilities"])
        self.assertTrue(body["mlAvailable"])

    def test_blank_text_is_rejected(self) -> None:
        response = self.client.post(
            "/api/v1/analyze/incident",
            json={"incidentId": "incident-1", "text": "   "},
        )
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
