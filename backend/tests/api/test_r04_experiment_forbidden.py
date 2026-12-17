"""R04：/model/experiment/* 必须对普通用户与咨询师返回 403。

不改权限模型，只补回归：experiment.py 已使用
``require_platform_permission("admin.predict.audit")``，任何非平台管理员
（含咨询师）都应被挡在实验管理链路之外。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

EXPERIMENT_CASES = [
    ("import", {"dataset_name": "demo_dataset", "source_type": "local"}),
    (
        "train",
        {"dataset_name": "demo_dataset", "model_name": "text_depression_model"},
    ),
    (
        "evaluate",
        {"dataset_name": "demo_dataset", "model_name": "text_depression_model"},
    ),
    ("compare", {"dataset_name": "demo_dataset"}),
]


@pytest.mark.parametrize(("action", "payload"), EXPERIMENT_CASES)
@pytest.mark.parametrize("role", ["user", "counselor"])
def test_experiment_endpoints_forbidden_for_non_platform_roles(
    client: TestClient,
    as_role,
    role: str,
    action: str,
    payload: dict,
) -> None:
    as_role(role, 1)
    res = client.post(f"/api/v1/model/experiment/{action}", json=payload)
    assert res.status_code == 403, (
        f"{role} 调用 /model/experiment/{action} 未被拒绝：{res.status_code} "
        f"{res.text[:200]}"
    )
