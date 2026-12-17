from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.risk_thresholds import (
    FALLBACK_THRESHOLD_SOURCE,
    STRUCTURED_THRESHOLD_SOURCE,
    get_structured_thresholds,
)
from app.models.review import ReviewTask
from app.models.risk import RiskAssessment
from tests.conftest import run

PHYSIO_MODEL_PATH = (
    Path(__file__).resolve().parents[2]
    / "models"
    / "artifacts"
    / "physiological_optimized"
    / "model.json"
)
skip_no_physio = pytest.mark.skipif(
    not PHYSIO_MODEL_PATH.exists(),
    reason="生理模型 artifacts 不存在 (models/artifacts/physiological_optimized/)",
)


class TestStructuredDataCollect:
    def test_collect_structured_success(self, client: TestClient, as_role):
        as_role("user", 1)
        resp = client.post(
            "/api/v1/user/data/collect",
            json={
                "assessment_type": "comprehensive",
                "data_payload": {
                    "age": 25,
                    "gender": "male",
                    "is_student": True,
                    "grade": "大三",
                    "major": "计算机",
                    "gpa": 3.5,
                    "sleep_hours": 7,
                    "stress_level": 3,
                    "anxiety_score": 45,
                    "depression_score": 40,
                },
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 200
        assert "risk_score" in body["data"]
        assert "risk_level" in body["data"]

    def test_collect_returns_thresholds_and_source(
        self, client: TestClient, as_role
    ):
        """R03：正常路径随响应下发四档阈值与来源（前端不再需要并行取阈值）。"""
        as_role("user", 1)
        model_result = {
            "risk_score": 35.0,
            "risk_level": 1,
            "model_used": "structured_logistic_regression_quick",
            "thresholds": get_structured_thresholds(),
            "threshold_source": STRUCTURED_THRESHOLD_SOURCE,
        }
        with patch("app.services.risk_service_assessment.model_engine") as mock_engine:
            mock_engine.predict_structured = AsyncMock(return_value=model_result)
            resp = client.post(
                "/api/v1/user/data/collect",
                json={
                    "assessment_type": "comprehensive",
                    "data_payload": {"age": 25, "stress_level": 2},
                },
            )

        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["thresholds"] == {
            "mild": 20,
            "moderate": 70,
            "high": 93,
            "critical": 97,
        }
        assert data["threshold_source"] == STRUCTURED_THRESHOLD_SOURCE

    def test_collect_fallback_returns_fallback_source(
        self, client: TestClient, as_role
    ):
        """R03：模型降级路径同样带阈值，来源为降级口径。"""
        as_role("user", 1)
        with patch("app.services.risk_service_assessment.model_engine") as mock_engine:
            mock_engine.predict_structured = AsyncMock(
                side_effect=RuntimeError("model unavailable")
            )
            resp = client.post(
                "/api/v1/user/data/collect",
                json={
                    "assessment_type": "comprehensive",
                    "data_payload": {"age": 25, "stress_level": 4, "sleep_hours": 5},
                },
            )

        assert resp.status_code == 200
        data = resp.json()["data"]
        assert set(data["thresholds"]) == {"mild", "moderate", "high", "critical"}
        assert data["threshold_source"] == FALLBACK_THRESHOLD_SOURCE

    def test_collect_missing_fields_still_returns_thresholds(
        self, client: TestClient, as_role
    ):
        """R03：输入字段缺失路径也不得省略 thresholds/threshold_source。"""
        as_role("user", 1)
        model_result = {
            "risk_score": 10.0,
            "risk_level": 0,
            "model_used": "structured_logistic_regression_quick",
        }
        with patch("app.services.risk_service_assessment.model_engine") as mock_engine:
            mock_engine.predict_structured = AsyncMock(return_value=model_result)
            resp = client.post(
                "/api/v1/user/data/collect",
                json={"assessment_type": "comprehensive", "data_payload": {}},
            )

        assert resp.status_code == 200
        data = resp.json()["data"]
        assert set(data["thresholds"]) == {"mild", "moderate", "high", "critical"}
        assert data["threshold_source"] == STRUCTURED_THRESHOLD_SOURCE

    def test_collect_structured_non_student_normalization(
        self, client: TestClient, as_role
    ):
        as_role("user", 1)
        resp = client.post(
            "/api/v1/user/data/collect",
            json={
                "assessment_type": "comprehensive",
                "data_payload": {
                    "age": 30,
                    "gender": "female",
                    "is_student": False,
                    "grade": "",
                    "major": "",
                    "gpa": 0,
                    "sleep_hours": 6,
                    "stress_level": 4,
                    "anxiety_score": 60,
                    "depression_score": 55,
                },
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 200

    def test_collect_structured_empty_payload_uses_fallback(
        self, client: TestClient, as_role
    ):
        as_role("user", 1)
        resp = client.post(
            "/api/v1/user/data/collect",
            json={
                "assessment_type": "comprehensive",
                "data_payload": {},
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 200
        assert "risk_score" in body["data"]

    def test_collect_structured_boundary_values(self, client: TestClient, as_role):
        as_role("user", 1)
        resp = client.post(
            "/api/v1/user/data/collect",
            json={
                "assessment_type": "comprehensive",
                "data_payload": {
                    "age": 0,
                    "gender": "male",
                    "is_student": True,
                    "grade": "大三",
                    "major": "计算机",
                    "gpa": 0,
                    "sleep_hours": 0,
                    "stress_level": 1,
                    "anxiety_score": 0,
                    "depression_score": 0,
                },
            },
        )
        assert resp.status_code == 200

        resp2 = client.post(
            "/api/v1/user/data/collect",
            json={
                "assessment_type": "comprehensive",
                "data_payload": {
                    "age": 120,
                    "gender": "female",
                    "is_student": False,
                    "grade": "",
                    "major": "",
                    "gpa": 4.0,
                    "sleep_hours": 24,
                    "stress_level": 5,
                    "anxiety_score": 100,
                    "depression_score": 100,
                },
            },
        )
        assert resp2.status_code == 200


class TestTextAnalyze:
    def test_text_analyze_success(self, client: TestClient, as_role):
        as_role("user", 1)
        resp = client.post(
            "/api/v1/user/data/text/analyze",
            json={
                "entry_type": "journal",
                "content": "最近感觉有点压力，但总体还好",
                "emotion_tags": ["压力"],
                "mood_score": 3,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 200

    def test_text_analyze_empty_content_returns_error(
        self, client: TestClient, as_role
    ):
        as_role("user", 1)
        resp = client.post(
            "/api/v1/user/data/text/analyze",
            json={
                "entry_type": "journal",
                "content": "",
                "emotion_tags": [],
            },
        )
        assert resp.status_code == 422

    def test_text_analyze_crisis_enters_review_queue(
        self, client: TestClient, as_role, db_session
    ):
        """R01：明确危机文本必须创建危机复核任务，且 risk_report_id 指向本次评估。"""
        as_role("user", 1)
        resp = client.post(
            "/api/v1/user/data/text/analyze",
            json={
                "entry_type": "journal",
                "content": "我不想活了，想结束这一切。",
                "emotion_tags": ["绝望"],
                "mood_score": 1,
            },
        )
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["review_required"] is True
        assert data["review_status"] in {"created", "merged"}
        assert data["review_priority"] == "crisis_review"
        assert isinstance(data["review_task_id"], int)

        async def _state():
            task = (
                await db_session.execute(
                    select(ReviewTask)
                    .where(ReviewTask.id == data["review_task_id"])
                    .execution_options(tenant_exempt="test_row_verification")
                )
            ).scalar_one()
            assessment = (
                await db_session.execute(
                    select(RiskAssessment).where(
                        RiskAssessment.id == task.risk_report_id
                    )
                )
            ).scalar_one()
            return task, assessment

        task, assessment = run(_state())
        assert task.risk_level == 4
        assert task.priority == "crisis_review"
        assert task.crisis_override is True
        assert assessment.assessment_type == "text"


class TestPhysiologicalRecord:
    @skip_no_physio
    def test_record_physiological_success(self, client: TestClient, as_role):
        as_role("user", 1)
        resp = client.post(
            "/api/v1/user/data/physiological/record",
            json={
                "source": "manual",
                "sleep_hours": 7.5,
                "sleep_quality": 4,
                "exercise_minutes": 30,
                "heart_rate": 72,
                "systolic_bp": 120,
                "diastolic_bp": 80,
                "steps": 8000,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 200
        assert "record_id" in body["data"]

    @skip_no_physio
    def test_record_physiological_invalid_fields_filtered(
        self, client: TestClient, as_role
    ):
        as_role("user", 1)
        resp = client.post(
            "/api/v1/user/data/physiological/record",
            json={
                "source": "manual",
                "sleep_hours": 7.5,
                "heart_rate": 72,
                "invalid_field": "should_be_ignored",
            },
        )
        assert resp.status_code == 200

    def test_record_physiological_negative_values_rejected(
        self, client: TestClient, as_role
    ):
        as_role("user", 1)
        resp = client.post(
            "/api/v1/user/data/physiological/record",
            json={
                "source": "manual",
                "sleep_hours": -1,
            },
        )
        assert resp.status_code == 422


class TestDraftManagement:
    def test_upsert_draft_success(self, client: TestClient, as_role):
        as_role("user", 1)
        resp = client.post(
            "/api/v1/user/data/draft",
            json={
                "draft_type": "structured",
                "data_payload": {"age": 25, "gender": "male"},
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 200
        assert "draft_id" in body["data"]

    def test_update_existing_draft_success(self, client: TestClient, as_role):
        as_role("user", 1)
        client.post(
            "/api/v1/user/data/draft",
            json={
                "draft_type": "structured",
                "data_payload": {"age": 25},
            },
        )
        resp = client.post(
            "/api/v1/user/data/draft",
            json={
                "draft_type": "structured",
                "data_payload": {"age": 26, "gender": "male"},
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 200

    def test_get_draft_success(self, client: TestClient, as_role):
        as_role("user", 1)
        client.post(
            "/api/v1/user/data/draft",
            json={
                "draft_type": "structured",
                "data_payload": {"age": 25},
            },
        )
        resp = client.get("/api/v1/user/data/draft/structured")
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 200
        assert "data_payload" in body["data"]

    def test_get_nonexistent_draft_returns_404(self, client: TestClient, as_role):
        as_role("user", 1)
        resp = client.get("/api/v1/user/data/draft/nonexistent")
        assert resp.status_code == 404
