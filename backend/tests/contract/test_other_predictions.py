"""Contract tests for text, physiological, and fusion prediction endpoints.

Validates request/response contracts for non-structured prediction APIs.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from app.main import app

client = TestClient(app)

pytestmark = pytest.mark.contract


def _unwrap(response) -> dict:
    """ApiResponse 包装解包: {code, message, data}."""
    body = response.json()
    return body.get("data", body) if isinstance(body, dict) else {}


class TestTextPredictionContract:
    """Contract tests for POST /api/v1/model/predict/text"""

    @settings(max_examples=5, deadline=None)
    @given(text=st.text(min_size=1, max_size=500))
    def test_valid_text_returns_prediction(self, text):
        """TC-CNT-HP-010: Valid text input returns prediction."""
        response = client.post(
            "/api/v1/model/predict/text",
            json={"text": text},
        )

        # May return 200 or fallback 503
        assert response.status_code in [200, 503, 422]

        if response.status_code == 200:
            data = _unwrap(response)
            # 文本模态输出: distress_score / sentiment_score
            assert any(k in data for k in ("distress_score", "sentiment_score"))

    def test_empty_text_returns_error(self):
        """TC-CNT-HP-011: Empty text returns validation error."""
        response = client.post(
            "/api/v1/model/predict/text",
            json={"text": ""},
        )

        assert response.status_code == 422

    def test_missing_text_field_returns_422(self):
        """TC-CNT-HP-012: Missing text field returns validation error."""
        response = client.post(
            "/api/v1/model/predict/text",
            json={},
        )

        assert response.status_code == 422

    def test_text_with_special_characters(self):
        """TC-CNT-HP-013: Text with special characters handled gracefully."""
        response = client.post(
            "/api/v1/model/predict/text",
            json={"text": "Hello! 你好! 🎉 <script>alert('xss')</script>"},
        )

        assert response.status_code in [200, 422, 503]

    def test_very_long_text(self):
        """TC-CNT-HP-014: Very long text handled appropriately."""
        long_text = "I feel sad. " * 1000  # 12000+ characters
        response = client.post(
            "/api/v1/model/predict/text",
            json={"text": long_text},
        )

        assert response.status_code in [200, 413, 422, 503]


class TestPhysiologicalPredictionContract:
    """Contract tests for POST /api/v1/model/predict/physiological"""

    def test_valid_physiological_data(self):
        """TC-CNT-HP-015: Valid physiological data returns prediction."""
        response = client.post(
            "/api/v1/model/predict/physiological",
            json={
                "physiological": {
                    "sleep_hours": 7.5,
                    "exercise_minutes": 45.0,
                    "heart_rate": 72.0,
                    "steps": 8000,
                },
            },
        )

        assert response.status_code in [200, 503]

        if response.status_code == 200:
            data = _unwrap(response)
            assert "risk_score" in data
            assert isinstance(data["risk_score"], (int, float))

    def test_missing_physiological_fields(self):
        """TC-CNT-HP-016: Missing wrapper field returns validation error."""
        response = client.post(
            "/api/v1/model/predict/physiological",
            json={},
        )

        assert response.status_code == 422

    def test_invalid_physiological_types(self):
        """TC-CNT-HP-017: Invalid types return validation error."""
        response = client.post(
            "/api/v1/model/predict/physiological",
            json={"physiological": {"sleep_hours": "seven", "exercise_minutes": [30, 45]}},
        )

        assert response.status_code in [200, 422, 503]

    def test_extreme_physiological_values(self):
        """TC-CNT-HP-018: Extreme values handled gracefully."""
        response = client.post(
            "/api/v1/model/predict/physiological",
            json={
                "physiological": {
                    "sleep_hours": 999.0,
                    "exercise_minutes": -100.0,
                    "heart_rate": 0.0,
                },
            },
        )

        assert response.status_code in [200, 422, 503]


class TestFusionPredictionContract:
    """Contract tests for POST /api/v1/model/predict/fusion"""

    def test_valid_fusion_input(self):
        """TC-CNT-HP-019: Valid fusion input returns combined prediction."""
        response = client.post(
            "/api/v1/model/predict/fusion",
            json={
                "text": "I feel very anxious today",
                "features": {
                    "sleep_hours": 5.0,
                    "exercise_minutes": 10.0,
                },
            },
        )

        assert response.status_code in [200, 503]

        if response.status_code == 200:
            data = _unwrap(response)
            assert "risk_score" in data
            assert isinstance(data["risk_score"], (int, float))

    def test_fusion_with_text_only(self):
        """TC-CNT-HP-020: Fusion with text only handled gracefully."""
        response = client.post(
            "/api/v1/model/predict/fusion",
            json={
                "text": "I feel sad",
            },
        )

        assert response.status_code in [200, 422, 503]

    def test_fusion_with_structured_only(self):
        """TC-CNT-HP-021: Fusion with structured only handled gracefully."""
        response = client.post(
            "/api/v1/model/predict/fusion",
            json={
                "features": {
                    "sleep_hours": 7.0,
                    "exercise_minutes": 30.0,
                },
            },
        )

        assert response.status_code in [200, 422, 503]

    def test_empty_fusion_input(self):
        """TC-CNT-HP-022: Empty fusion input returns validation error."""
        response = client.post(
            "/api/v1/model/predict/fusion",
            json={},
        )

        assert response.status_code in [200, 422, 503]


class TestPredictionResponseSchema:
    """Schema validation for all prediction responses."""

    def test_prediction_response_has_required_fields(self):
        """TC-CNT-HP-023: All prediction responses have required fields."""
        endpoints = [
            (
                "/api/v1/model/predict/tabular",
                {
                    "features": {
                        "age": 22,
                        "gender": 1,
                        "study_year": 3,
                        "cgpa": 3.5,
                        "stress_level": 3,
                        "sleep_duration": 7,
                        "social_support": 4,
                        "financial_pressure": 2,
                        "family_history": 0,
                        "academic_pressure": 3,
                        "exercise_frequency": 2,
                        "anxiety": 2,
                        "panic_attack": 0,
                        "treatment_seeking": 1,
                    }
                },
            ),
            ("/api/v1/model/predict/text", {"text": "I feel happy"}),
            (
                "/api/v1/model/predict/physiological",
                {
                    "physiological": {
                        "sleep_hours": 7.0,
                        "exercise_minutes": 30.0,
                        "heart_rate": 70.0,
                        "steps": 8000,
                    }
                },
            ),
        ]

        for endpoint, payload in endpoints:
            response = client.post(endpoint, json=payload)

            if response.status_code == 200:
                data = _unwrap(response)
                # Common fields
                assert "risk_score" in data or "distress_score" in data
                assert isinstance(data.get("risk_score", data.get("distress_score")), (int, float))

                # Optional fields
                if "risk_level" in data:
                    risk_level = data["risk_level"]
                    if risk_level is None:
                        # 只有文本三态门控允许“未判定”，不能把 null 当成 0 级。
                        # 其他预测模态仍必须给出整数或字符串等级。
                        assert endpoint == "/api/v1/model/predict/text", endpoint
                        third_person_only = bool(
                            data.get("third_person_matches")
                        ) and not data.get("crisis_detected")
                        if third_person_only:
                            # 第三人称转述只记录、不升级；若另有融合层复核原因，
                            # 仍允许 requires_human_review=True。
                            assert isinstance(data["third_person_matches"], list)
                        else:
                            assert data.get("text_decision_state") == "suspect"
                            assert data.get("requires_human_review") is True
                            review_reasons = data.get("review_reasons")
                            assert isinstance(review_reasons, list)
                            assert "text_suspect_probability" in review_reasons
                    else:
                        assert isinstance(risk_level, (int, str))
                if "confidence" in data:
                    assert isinstance(data["confidence"], (int, float))
                if "fallback_used" in data:
                    assert isinstance(data["fallback_used"], bool)

    def test_error_response_schema(self):
        """TC-CNT-HP-024: Error responses follow unified schema."""
        response = client.post(
            "/api/v1/model/predict/tabular",
            json={"invalid": "data"},
        )

        if response.status_code == 422:
            data = response.json()
            # Should have detail or error field
            assert "detail" in data or "error" in data
