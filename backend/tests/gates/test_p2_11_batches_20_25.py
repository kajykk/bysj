"""P2.3.x 第十一轮闸门（自 test_p2_11_round11.py 按主题拆出，W2-1b，2026-12-02）。

本文件是 tests/test_p2_11_round11.py 拆分产物之一；拆分约定与守门见 docs/GATES_CONVENTION.md。
原文件头部的反假闸门设计说明见 test_p2_11_core.py 的 docstring。
"""

from __future__ import annotations

import ast
import contextlib
import pathlib

# 拆分后位于 tests/gates/, 目录深度 +1: 原 parents[2] -> parents[3]
REPO = pathlib.Path(__file__).resolve().parents[3]
BE = REPO / "backend/app"
DOCS = REPO / "docs"
AUDIT = DOCS / "P2_11_ROUND11_AUDIT.md"


class TestP235Round13Batch20Wiring:
    """第十三轮第二十批：#35 X 桶接线 1 处（api.alerts.history_detail_parse_failed）
    + 14 处不接线裁定（W 95→96 / X 120→119，总数 334 不变）。

    **接线点形状**：`list_alert_history` 逐条解析 OperationLog.detail 的
    JSON，解析失败 → warning + `detail = {}` → rule/severity/message 全为
    **空的 item 仍照常 append 进列表**（无 severity 过滤时；有过滤时该条被
    `continue` 跳过，total 仍计它）。前端告警历史页因此看到一条字段全空的
    告警记录——与正常记录同形（列表项存在、只是内容空），告警内容静默丢失，
    从响应形态无法分辨。

    **14 处不接线**（裁定明细见 P2_13「一之二十一」）：
    - alerts 4（V 型：failed/notify_failed 计数或 return False 显式上报）
    - pii_crypto 2（V 型：密钥全耗尽时 decrypt_field raise ValueError + error 日志）
    - escalation 2（M 型：alert_detail_parse_failed_total 专用计数器）
    - drift 2（V 型 DriftCheckResult(failed=True) / S 型 gauge 自报失败）
    - model_registry_v2 2（上游已接线的旁路最佳努力 / V 型内存回滚 return None）
    - fusion 1（M 型指标自身失败，_log_canary_event 仍写事件）
    - main 1（V 型：startup_status.record("model_preload", "failed") 显式状态）
    """

    PAIRS = (
        ("api.alerts.history_detail_parse_failed", "api/v1/alerts/__init__.py"),
    )

    def test_locations_wired_in_code_and_doc(self):
        doc = AUDIT.read_text(encoding="utf-8")
        for loc, rel in self.PAIRS:
            src = (BE / rel).read_text(encoding="utf-8-sig")
            assert f'"{loc}"' in src, f"{rel} 未接线（源码找不到 location 字面量）: {loc}"
            assert loc in doc, f"接线点 {loc} 未登记进审计文档"

    @staticmethod
    def _counter_value(location: str) -> float:
        from app.core.metrics import silent_degradation_total

        for labels, value in silent_degradation_total.collect():
            if labels.get("location") == location:
                return value
        return 0.0

    async def test_runtime_paths_increment(self):
        """行为：detail 损坏的行 → 空壳 item 照常入列表（同形失真实证）+
        计数器 +1。一行正常 + 一行损坏，证明两者在响应里不可分辨。"""
        import importlib
        from datetime import datetime, timezone
        from types import SimpleNamespace

        from fastapi import Request

        alerts = importlib.import_module("app.api.v1.alerts")

        loc = self.PAIRS[0][0]
        before = self._counter_value(loc)

        row_ok = SimpleNamespace(
            id=1001,
            detail='{"rule": "high_error_rate", "severity": "P1", "message": "5xx > 5%"}',
            action_type="alert_fired",
            operator_id=7,
            operator_role="counselor",
            created_at=datetime(2026, 10, 16, 12, 0, 0, tzinfo=timezone.utc),
        )
        row_bad = SimpleNamespace(
            id=1002,
            detail="{invalid json!!",
            action_type="alert_fired",
            operator_id=7,
            operator_role="counselor",
            created_at=datetime(2026, 10, 16, 12, 0, 0, tzinfo=timezone.utc),
        )

        class _FakeResult:
            def __init__(self, items):  # noqa: ANN001
                self._items = items

            def scalars(self):  # noqa: ANN201
                return self

            def all(self):  # noqa: ANN201
                return self._items

            def scalar_one(self):  # noqa: ANN201
                return len(self._items)

        class _FakeDB:
            def __init__(self, rows):  # noqa: ANN001
                self._rows = rows

            async def execute(self, *_a, **_k):  # noqa: ANN002, ANN202
                return _FakeResult(self._rows)

        req = Request(
            {
                "type": "http",
                "http_version": "1.1",
                "method": "GET",
                "path": "/api/v1/alerts/history",
                "raw_path": b"/api/v1/alerts/history",
                "query_string": b"",
                "headers": [],
                "client": ("127.0.0.1", 12345),
            }
        )
        resp = await alerts.list_alert_history(
            request=req,
            db=_FakeDB([row_ok, row_bad]),
            _=None,
            page=1,
            page_size=50,
            severity=None,
            status=None,
            start_time=None,
            end_time=None,
        )
        data = resp["data"]
        assert data["total"] == 2, "total 未统计全部行（防假绿：走的不是列表路径）"
        assert len(data["items"]) == 2, "两条记录都应入列表（同形失真实证）"
        bad_item = next(i for i in data["items"] if i["id"] == 1002)
        ok_item = next(i for i in data["items"] if i["id"] == 1001)
        assert (
            bad_item["rule"] == ""
            and bad_item["severity"] == ""
            and bad_item["message"] == ""
        ), "损坏行的字段未洗空（防假绿：走的不是 detail={} 路径）"
        assert ok_item["rule"] == "high_error_rate", "正常行内容异常（对照组失效）"
        assert self._counter_value(loc) >= before + 1, "detail 解析失败未计数（假接线）"

    @staticmethod
    def _read(rel: str) -> str:
        return (BE / rel).read_text(encoding="utf-8-sig")

    def _assert_declined(self, rel: str, funcname: str, anchor: str, reason: str):
        """反向钉：该函数体不得接线，且必须仍含锚点行为（否则裁定前提漂移）。"""
        src = self._read(rel)
        tree = ast.parse(src)
        seg = None
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == funcname:
                seg = ast.get_source_segment(src, node)
                break
        assert seg is not None, f"{rel} 找不到函数 {funcname}（锚点漂移 = 闸门失效）"
        assert "record_silent_degradation" not in seg, (
            f"{rel}::{funcname} 已接线 —— 「{reason}」裁定须重审"
        )
        assert anchor in seg, f"{rel}::{funcname} 行为锚点消失（{anchor!r}），闸门失效"

    def _assert_declined_handler(
        self, rel: str, funcname: str, anchor: str, reason: str, witness: str | None = None
    ):
        """except 块级反向钉：AST 定位含锚点的 handler，断言其未接线；
        witness 为同函数内**其他**已接线路径，必须仍在（精细钉前提）。"""
        src = self._read(rel)
        tree = ast.parse(src)
        func_seg = None
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == funcname:
                func_seg = ast.get_source_segment(src, node)
                break
        assert func_seg is not None, f"{rel} 找不到函数 {funcname}"
        if witness is not None:
            assert witness in func_seg, (
                f"{rel}::{funcname} 的见证接线 {witness} 消失 —— 精细钉前提失效"
            )
        hit = False
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            body_src = ast.get_source_segment(src, node) or ""
            if anchor not in body_src:
                continue
            hit = True
            assert "record_silent_degradation" not in body_src, (
                f"{rel}::{funcname} 目标 except 已接线 —— 「{reason}」裁定须重审"
            )
        assert hit, f"{rel}::{funcname} 未找到含锚点 {anchor!r} 的 except（锚点漂移）"

    def test_declined_func_level_not_wired(self):
        """函数级反向钉：9 个函数体不得接线，且行为锚点必须在。"""
        # V 型：静默告警持久化失败 → error 日志 + return False（调用方累计 failed）
        self._assert_declined(
            "api/v1/alerts/__init__.py", "_handle_silenced_alert", "return False",
            "静默告警持久化失败显式返回 False（V 型）",
        )
        # V 型：旧密钥派生失败 → 跳过该密钥；decrypt_field 密钥全耗尽时
        # raise ValueError + error 日志（exhausted），失败显式
        self._assert_declined(
            "core/pii_crypto.py", "_get_previous_fernets", "Failed to derive previous Fernet key",
            "旧密钥派生失败的后果是 decrypt_field 显式 raise（V 型）",
        )
        self._assert_declined(
            "core/pii_crypto.py", "_get_previous_aes_gcms", "Failed to derive previous AES-GCM key",
            "旧密钥派生失败的后果是 decrypt_field 显式 raise（V 型）",
        )
        # M 型：detail 解析失败已有 alert_detail_parse_failed_total 专用计数器
        self._assert_declined(
            "monitoring/escalation.py", "compute_escalation", "alert_detail_parse_failed_total",
            "detail 解析失败已有专用计数器（M 型）",
        )
        # V 型：单模态检测失败 → DriftCheckResult(failed=True) 显式入结果列表
        self._assert_declined(
            "services/drift_monitoring_service.py", "check_all_modalities", "failed=True",
            "漂移检测失败以 failed=True 显式上报（V 型）",
        )
        # S 型：PSI/KL 推送 Gauge 失败只记 debug，且注释明示 failed 模态跳过推送
        self._assert_declined(
            "services/drift_monitoring_service.py", "_push_to_gauge", "推送 PSI/KL 到 Gauge 失败",
            "Gauge 上报失败为指标自身通道（S 型）",
        )
        # 上游已接线：_load_registry 对 registry_file_unparsable /
        # records_dropped 均已计数，旁路失败只是恢复现场的最佳努力
        self._assert_declined(
            "core/model_registry_v2.py", "_quarantine_corrupt_file", "无法旁路损坏的注册表文件",
            "旁路失败上游已计数，且为最佳努力兜底",
        )
        # V 型：磁盘写失败 → 内存状态回滚 + return None（调用方显式得知失败）
        self._assert_declined(
            "core/model_registry_v2.py", "_promote_model_locked", "Failed to persist model promotion",
            "晋升持久化失败内存回滚并返回 None（V 型）",
        )
        # V 型：后台预加载失败 → startup_status.record("model_preload", "failed")
        self._assert_declined(
            "main.py", "_preload_models_background", "Model preload failed in background",
            "预加载失败经 startup_status 显式记录（V 型）",
        )

    def test_declined_handler_level_not_wired(self):
        """except 块级反向钉：同函数多路径分别裁定 / 同函数有其他已接线
        路径时，必须 AST 定位目标 handler（函数级断言会假红或漏红）。"""
        # _handle_active_alert 三个 except 分别裁定（去重 fail-open / 持久化失败 /
        # 通知失败），全部 V 型显式；该函数内无任何已接线路径
        self._assert_declined_handler(
            "api/v1/alerts/__init__.py", "_handle_active_alert", "defaulting to send",
            "去重检查失败注释明示放行 + error 日志（V 型变体）",
        )
        self._assert_declined_handler(
            "api/v1/alerts/__init__.py", "_handle_active_alert", "return 0, 1, 0",
            "持久化失败计入 failed（V 型）",
        )
        self._assert_declined_handler(
            "api/v1/alerts/__init__.py", "_handle_active_alert", "return 1, 0, 1",
            "通知失败计入 notify_failed（V 型）",
        )
        # escalation 内层：专用计数器的上传失败（观察者的观察者），主信号已在
        self._assert_declined_handler(
            "monitoring/escalation.py", "compute_escalation", "告警 detail 解析失败计数上报失败",
            "专用计数器上传失败不影响升级决策（主信号已在）",
        )
        # predict_fusion 同函数内已有 canary_routing_failed 接线（见证），
        # 目标 except 是指标自增失败（M 型变体：指标自身，主链路无失真）
        self._assert_declined_handler(
            "services/model_predict/fusion.py", "predict_fusion",
            "canary 指标自增失败（不影响推理结果）",
            "canary 指标自增失败为指标自身通道（M 型变体）",
            witness="services.model_predict.fusion.canary_routing_failed",
        )

    def test_declined_premises_still_hold(self):
        """裁定前提的见证钉：V 型/M 型裁定的依据若消失，裁定须重审。"""
        # pii_crypto V 型前提：decrypt_field 密钥全耗尽时显式 raise
        seg = self._read("core/pii_crypto.py")
        assert 'raise ValueError("PII 解密失败（密钥错误或数据损坏）")' in seg, (
            "decrypt_field 的显式 raise 消失 —— pii_crypto「V 型不接线」前提失效"
        )
        # model_registry_v2 旁路裁定前提：上游两条接线仍在
        mrv = self._read("core/model_registry_v2.py")
        for witness in (
            "core.model_registry_v2.registry_file_unparsable",
            "core.model_registry_v2.registry_records_dropped",
        ):
            assert witness in mrv, f"上游接线 {witness} 消失 —— 旁路「上游已计数」裁定前提失效"

    def test_doc_registered_batch20(self):
        """文档登记：P2_13「一之二十一」节（结构钉）含 1 接 14 不接关键标识；
        P2_11 附录含第二十批条目；桶计数改钉 W=96 / X=119。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "## 一之二十一、" in doc13, (
            "P2_13 缺少第二十批（一之二十一）**节标题**（结构断言：正文提及不算）"
        )
        for token in (
            "api.alerts.history_detail_parse_failed",
            "api/v1/alerts/__init__.py", "pii_crypto.py", "escalation.py",
            "drift_monitoring_service.py", "model_registry_v2.py",
            "fusion.py", "main.py",
            "_handle_silenced_alert", "_handle_active_alert",
            "_get_previous_fernets", "_get_previous_aes_gcms",
            "compute_escalation", "check_all_modalities", "_push_to_gauge",
            "_quarantine_corrupt_file", "_promote_model_locked",
            "predict_fusion", "_preload_models_background",
            "V 型", "M 型", "S 型",
        ):
            assert token in doc13, f"P2_13 第二十批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第二十批" in doc11, "P2_11 附录缺少第二十批条目"
        for token in ("api/v1/alerts", "pii_crypto", "escalation", "drift_monitoring", "model_registry_v2"):
            assert token in doc11, f"P2_11 附录第二十批条目缺少文件名: {token}"
        counts_doc = "W=96 / X=119" in doc13 or "W 96" in doc13
        assert counts_doc, "第二十批接线 1 处，累计状态应改钉 W=96 / X=119"

class TestP235Round13Batch21Declined:
    """第十三轮第二十一批：#35 X 桶**纯裁定批**（0 接线，W=96 / X=119 不变）。

    挑簇对象 `core/model_engine/predict.py` 剩余 6 条未接线候选，逐条实测：

    1. **`predict_structured` scaler 加载失败 handler（L178，本批新裁，不接）**
       —— 初判似真降级（scaler 缺失 → 未缩放特征直接算分，响应
       `fallback_used=False`、无 `fallback_reason`、`model_used` 与正常态同形，
       与第二批 `experimental_v121_scaler_fallback` 同型），但存在性实测发现
       **双重外部阻断**：① `structured_default_model` 当前默认 `"v1.23"`
       （v1.23 是 Pipeline 无需单独 scaler，`primary_needs_scaler=False`，
       根本进不了该分支）；② `models/*.pkl` 按 `.gitignore` L303-307 **有意
       不入库**（全仓 tracked pkl 数为 0），v1.20 主模型在官方交付形态下恒
       `FileNotFoundError` → L167 except → `model is None` → scaler 分支的
       `if model is not None` guard 为假。与第十二批 `_run_experimental_v121`
       外层（注册表移除 v1.21）同族，也同 keras 三条目「生产/CI 恒 MISSING」
       先例 —— 接线即计数器恒 0 的死代码。**解锁条件**（任一满足须重审）：
       默认配置切回 v1.20 且 pkl 纳入交付，或部署侧手工放置 v1.20 产物。
    2. **模型加载失败 handler（L167，V 型）**——`fallback_reason =
       "model_load_failed: {exc}"` 显式赋值，下游 `model_used=
       "structured_heuristic_fallback"` + `fallback_used=True`，响应可见。
       这正是当前交付形态下**真实可达**的降级点，且显式。
    3. **`predict_lite` 两个 handler（L887/L897，V 型）**——非有限概率 /
       通用异常都 `logger.error/warning` + `_incr_fallback()` +
       `fallback_reason` 显式写入响应（`lite_model_non_finite_output:` /
       `lite_model_unavailable:`），P0-5 修复后的成熟范式。
    4. **两条已裁维持（第十二批，本批实测复核防 stale）**——
       `_run_experimental_v121` 外层：`get_model_info(
       "structured_v1.21_binary_lr")` 实测仍返回 None（注册表已移除）；
       `_run_adapter`：`adapter_hit`/`adapter_miss` 专用计数器仍在（M 型）。

    **连带修复**：`predict.py` L147 注释漂移——原文写「v1.20 (默认)」，
    而 `config.py` 的 `structured_default_model` 默认值是 `"v1.23"`
    （S-02 时代以降改的配置、注释没跟上）。该漂移正是初裁被引向
    「默认路径」误判的根源，本批更正并写入可达性事实。
    """

    def test_scaler_handler_not_wired(self):
        """except 块级反向钉：scaler 加载失败 handler 不得接线（死代码家族），
        且行为锚点（未缩放告警日志）必须在。"""
        src = (BE / "core/model_engine/predict_structured.py").read_text(encoding="utf-8-sig")
        tree = ast.parse(src)
        hits = 0
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            body_src = ast.get_source_segment(src, node) or ""
            if "proceeding without scaling" not in body_src:
                continue
            hits += 1
            assert "record_silent_degradation" not in body_src, (
                "scaler 加载失败 handler 已接线 —— 「双重外部阻断不可达」"
                "裁定须重审（先验证默认配置与 pkl 交付形态）"
            )
        assert hits == 1, f"锚点 'proceeding without scaling' 命中 {hits} 处，期望 1（锚点漂移 = 闸门失效）"

    def test_model_load_handler_explicit_fallback(self):
        """V 型反向钉：模型加载失败 handler 未接线，且 fallback_reason 显式
        赋值必须在（响应可见性前提）。"""
        src = (BE / "core/model_engine/predict_structured.py").read_text(encoding="utf-8-sig")
        tree = ast.parse(src)
        hits = 0
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            body_src = ast.get_source_segment(src, node) or ""
            if "model_load_failed" not in body_src:
                continue
            hits += 1
            assert "record_silent_degradation" not in body_src, (
                "模型加载失败 handler 已接线 —— V 型（fallback_reason 显式）裁定须重审"
            )
            assert "fallback_reason =" in body_src, (
                "模型加载失败 handler 的 fallback_reason 显式赋值消失 —— V 型裁定前提失效"
            )
        assert hits == 1, f"锚点 'model_load_failed' 命中 {hits} 处，期望 1（锚点漂移 = 闸门失效）"

    def test_lite_handlers_explicit_fallback(self):
        """V 型反向钉：predict_lite 两个 handler 未接线，且 fallback_reason
        显式写入必须在（P0-5 修复后的显式降级范式）。"""
        src = (BE / "core/model_engine/predict_lite.py").read_text(encoding="utf-8-sig")
        tree = ast.parse(src)
        for anchor in ("lite_model_non_finite_output", "lite_model_unavailable"):
            hits = 0
            for node in ast.walk(tree):
                if not isinstance(node, ast.ExceptHandler):
                    continue
                body_src = ast.get_source_segment(src, node) or ""
                if anchor not in body_src:
                    continue
                hits += 1
                assert "record_silent_degradation" not in body_src, (
                    f"predict_lite handler（锚点 {anchor}）已接线 —— V 型裁定须重审"
                )
                assert "fallback_reason" in body_src and "_incr_fallback" in body_src, (
                    f"predict_lite handler（锚点 {anchor}）的显式降级信号消失 —— 裁定前提失效"
                )
            assert hits == 1, f"锚点 {anchor!r} 命中 {hits} 处，期望 1（锚点漂移 = 闸门失效）"

    def test_prior_rulings_still_hold(self):
        """第十二批两条已裁项的现状复核（防 stale）：v1.21 注册条目仍移除、
        adapter 专用计数器仍在。"""
        from app.core.model_registry import get_model_info

        assert get_model_info("structured_v1.21_binary_lr") is None, (
            "v1.21 注册条目已恢复 —— _run_experimental_v121 外层不再是死代码，"
            "第十二批裁定须重审"
        )
        src = (BE / "core/model_engine/predict_structured.py").read_text(encoding="utf-8-sig")
        for counter in ('"adapter_hit"', '"adapter_miss"'):
            assert counter in src, f"adapter 专用计数器 {counter} 消失 —— M 型裁定前提失效"

    def test_delivery_form_premise(self):
        """死代码裁定的交付形态前提钉：默认配置 v1.23 + pkl 有意不入库。
        任一事实变化（切回 v1.20 / pkl 纳入交付）都意味着 scaler 路径恢复
        可达，本批裁定必须重审。"""
        import subprocess

        from app.core.config import settings

        assert settings.structured_default_model == "v1.23", (
            "structured_default_model 默认已切离 v1.23 —— scaler 分支可达性前提变化，须重审"
        )
        gitignore = (REPO / ".gitignore").read_text(encoding="utf-8")
        assert "backend/models/*" in gitignore, (
            ".gitignore 的 models 排除规则消失 —— pkl 交付形态可能已变，须重审"
        )
        out = subprocess.run(
            ["git", "ls-files", "*.pkl"],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert out.stdout.strip() == "", (
            f"仓库已出现 tracked pkl（{out.stdout.strip()[:200]}）—— "
            "scaler 路径可达性前提变化，须重审"
        )

    def test_doc_registered_batch21(self):
        """文档登记：P2_13「一之二十二」节（结构钉）含本批裁定关键标识；
        P2_11 附录含第二十一批条目；纯裁定批账实一致 W=96 / X=119 维持。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "## 一之二十二、" in doc13, (
            "P2_13 缺少第二十一批（一之二十二）**节标题**（结构断言：正文提及不算）"
        )
        for token in (
            "proceeding without scaling", "model_load_failed",
            "lite_model_non_finite_output", "lite_model_unavailable",
            "structured_v1.21_binary_lr", "adapter_hit", "adapter_miss",
            "structured_default_model", ".gitignore",
            "双重外部阻断", "死代码", "V 型",
        ):
            assert token in doc13, f"P2_13 第二十一批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第二十一批" in doc11, "P2_11 附录缺少第二十一批条目"
        for token in ("model_engine/predict", "scaler", "v1.20", "v1.23"):
            assert token in doc11, f"P2_11 附录第二十一批条目缺少关键标识: {token}"
        counts_doc = "W=96 / X=119" in doc13 or "W 96" in doc13
        assert counts_doc, "第二十一批为纯裁定批，累计状态应维持 W=96 / X=119"

class TestP235Round13Batch22Declined:
    """第十三轮第二十二批：#35 X 桶**纯裁定批**（0 接线，W=96 / X=119 不变）
    + 连带修复一对「自出生即死」的专用计数器。

    挑簇对象（分类器现场重算确认仍在 X 桶）：`core/health.py` 1 条 +
    `services/auto_rollback_service.py` 5 条 + `core/pii_crypto.py` 4 条，
    共 10 条；另同文件 8 条已被分类器定型（health 6×H 检查型 /
    auto_rollback 2×S 自报失败）复核维持。

    **本批核心发现（连带修复）**：auto_rollback 锁/心跳家族的 M 型裁定
    （第二批 L143 / 第十八批）理由是「已有专用计数器
    `canary_rollback_check_lock_total{outcome}`」——存在性实测发现该
    计数器**自引入（e120ce3）起从未递增**：本仓 `app.core.metrics.Counter`
    是自研实现（`inc(**labels)`，无 `.labels()` 方法），而两个调用点写成
    prometheus_client 的 `.labels(...).inc()`，每次 AttributeError 被
    `except Exception` 吞掉只留 debug 日志。既有闸门只钉「调用点在源码里」
    的字面量，从无运行时计数断言，故死计数器活过全部往批。「失败路径不
    允许静默」的设计被计数器自身击穿。本批修两处调用点并补运行时回归。

    逐条裁定：
    1. **health.py L375 `stop_health_monitor`（K 型）**——lifespan 关闭阶段
       主动 `cancel()` 后台监控任务，`except CancelledError: pass` 是标准
       清理形态；取消是设计行为而非降级。
    2. **auto_rollback 锁/心跳家族 5 条（M/V 型，前提已修复）**——每个
       失败路径都有专用计数器 `canary_rollback_check_lock_total
       {outcome="unavailable"}` + error/warning 日志 + 显式返回值；
       `try_acquire_check_lock` 的 fail-open（Redis 不可用→返回 True
       降级执行）由 docstring 明示取舍。修复后 M 型前提真正成立。
    3. **pii_crypto 回退链中间步 4 条（V 型）**——`_decrypt_aes_gcm` /
       `decrypt_field` 的「当前密钥失败→试旧密钥」链中 `pass`/`continue`
       是回退尝试而非降级；链路末端显式 `raise InvalidTag` /
       `raise ValueError` + error 日志（exhausted），调用方可见。
    """

    @staticmethod
    def _read(rel: str) -> str:
        return (BE / rel).read_text(encoding="utf-8-sig")

    @staticmethod
    def _handlers_in_func(tree, src, funcname, exc_name=None):
        """AST 定位**指定函数内**的 except handler（可按异常名过滤）。

        不能全局扫异常名：如 InvalidTag 在 pii_crypto 有 4 处、CancelledError
        在 health.py 有 2 处，不过滤函数会把别的函数的 handler 误计入。
        """
        fn_span = None
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == funcname:
                fn_span = (node.lineno, node.end_lineno or node.lineno)
                break
        assert fn_span is not None, f"找不到函数 {funcname}（锚点漂移 = 闸门失效）"
        out = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            if not (fn_span[0] <= node.lineno <= fn_span[1]):
                continue
            if exc_name is not None:
                names = (
                    [
                        getattr(n, "id", None) or getattr(n, "attr", None)
                        for n in ast.walk(node.type)
                    ]
                    if node.type
                    else []
                )
                if exc_name not in names:
                    continue
            out.append(node)
        return out

    def test_health_check_family_h_type_not_wired(self):
        """H 型复核维持：6 个健康检查 handler 未接线，且 return False +
        warning 日志锚点必须在（/health 经 HealthSnapshot 显式暴露）。"""
        src = self._read("core/health.py")
        tree = ast.parse(src)
        anchors = (
            ("check_database", "Database health check failed"),
            ("check_redis", "Redis health check timed out"),
            ("check_redis", "Redis health check failed"),
            ("check_celery_worker", "Celery worker health check timed out"),
            ("check_celery_worker", "Celery worker health check failed"),
            ("check_models", "Model health check failed"),
        )
        for funcname, anchor in anchors:
            hits = 0
            for node in ast.walk(tree):
                if not isinstance(node, ast.ExceptHandler):
                    continue
                body_src = ast.get_source_segment(src, node) or ""
                if anchor not in body_src:
                    continue
                hits += 1
                assert "record_silent_degradation" not in body_src, (
                    f"health.py::{funcname} 目标 except（锚点 {anchor!r}）已接线"
                    " —— H 型（检查型，/health 显式暴露）裁定须重审"
                )
                assert "return False" in body_src, (
                    f"health.py::{funcname} 的 return False 显式上报消失"
                    f"（锚点 {anchor!r}）—— H 型裁定前提失效"
                )
            assert hits == 1, (
                f"锚点 {anchor!r} 命中 {hits} 处，期望 1（锚点漂移 = 闸门失效）"
            )
        # /health 暴露见证：四个字段进 HealthSnapshot，故障对负载均衡可见
        for field in (
            "database: bool | None = None",
            "redis: bool | None = None",
            "celery_worker: bool | None = None",
            "models: bool | None = None",
        ):
            assert field in src, f"HealthSnapshot 字段 {field!r} 消失 —— 暴露见证失效"
        # S 型元素见证：celery 检查失败同时置 heartbeat gauge=0
        assert "celery_worker_heartbeat" in src, "celery heartbeat gauge 见证消失"

    def test_stop_health_monitor_k_type_not_wired(self):
        """K 型反向钉：stop_health_monitor 的 CancelledError handler 未接线，
        且 cancel + info 日志清理锚点必须在（主动取消非降级）。

        注意不能全局扫 CancelledError：_health_monitor_loop 也有一个
        （L323），必须按函数过滤。"""
        src = self._read("core/health.py")
        tree = ast.parse(src)
        handlers = self._handlers_in_func(tree, src, "stop_health_monitor", "CancelledError")
        assert len(handlers) == 1, (
            f"stop_health_monitor 的 CancelledError handler 数 {len(handlers)}，期望 1"
        )
        seg = ast.get_source_segment(src, handlers[0]) or ""
        assert "record_silent_degradation" not in seg, (
            "stop_health_monitor 的 CancelledError handler 已接线"
            " —— K 型（任务取消）裁定须重审"
        )
        assert "pass" in seg, "stop_health_monitor 的清理 pass 消失 —— K 型锚点漂移"
        for anchor in ("_health_monitor_task.cancel()", 'logger.info("Health monitor stopped")'):
            assert anchor in src, f"stop_health_monitor 清理锚点 {anchor!r} 消失"

    def test_auto_rollback_lock_heartbeat_not_wired(self):
        """V/M 型反向钉：锁/心跳家族 5 条 X 桶候选未接线，且每失败路径的
        专用计数器 + 显式返回 + error 日志锚点必须在；2 条 S 型（指标
        自身失败）复核维持。"""
        src = self._read("services/auto_rollback_service.py")
        tree = ast.parse(src)
        # (anchor, 计数必须在**调用方 None 分支**还是本 handler, return 形态)
        # _redis_client_or_none 是 helper：自身只 error + return None，
        # 计数由三个调用方的 `if client is None:` 分支负责（下方见证）。
        cases = (
            ("获取 redis 客户端失败", False, "return None"),
            ("获取跨进程锁异常", True, "return True"),
            ("写入心跳失败", True, "return False"),
            ("读取心跳失败", True, "return None"),
            ("心跳内容解析失败", True, "return None"),
        )
        for anchor, need_counter, ret in cases:
            hits = 0
            for node in ast.walk(tree):
                if not isinstance(node, ast.ExceptHandler):
                    continue
                body_src = ast.get_source_segment(src, node) or ""
                if anchor not in body_src:
                    continue
                hits += 1
                assert "record_silent_degradation" not in body_src, (
                    f"auto_rollback 目标 except（锚点 {anchor!r}）已接线"
                    " —— 「专用计数器 + 显式返回」裁定须重审"
                )
                if need_counter:
                    assert '_bump_lock_counter("unavailable")' in body_src, (
                        f"auto_rollback（锚点 {anchor!r}）的 unavailable 计数消失"
                        " —— M/V 型裁定前提失效"
                    )
                assert ret in body_src, (
                    f"auto_rollback（锚点 {anchor!r}）的 {ret} 显式上报消失"
                    " —— V 型裁定前提失效"
                )
            assert hits == 1, (
                f"锚点 {anchor!r} 命中 {hits} 处，期望 1（锚点漂移 = 闸门失效）"
            )
        # 调用方 None 分支计数见证：3 个调用方各 1 次 + 4 个 handler 各 1 次
        # = 7 处 unavailable 计数（Redis 不可用的每一跳都可观测）
        n = src.count('_bump_lock_counter("unavailable")')
        assert n == 7, (
            f"unavailable 计数点 {n} 处，期望 7（3 调用方 None 分支 + 4 handler）"
            " —— M 型「专用计数器全覆盖」裁定前提失效"
        )
        # API 形态防回退钉：自研 Counter 无 .labels()，写回旧形态即复燃死计数
        assert "canary_rollback_check_lock_total.inc(outcome=outcome)" in src, (
            "锁计数器调用不是自研 API `inc(outcome=...)` —— "
            " prometheus_client 形态（.labels().inc()）会重新变成死计数"
        )
        assert not self._has_labels_call(src), (
            "auto_rollback_service.py 出现 .labels( 调用（AST 级，注释/docstring"
            "不算）—— 死计数形态回潮"
        )
        # S 型复核：指标/gauge 自身失败只记 debug，主链路无失真
        for anchor in ("canary_rollback 锁计数更新失败", "心跳年龄 gauge 更新失败"):
            hits = 0
            for node in ast.walk(tree):
                if not isinstance(node, ast.ExceptHandler):
                    continue
                body_src = ast.get_source_segment(src, node) or ""
                if anchor not in body_src:
                    continue
                hits += 1
                assert "record_silent_degradation" not in body_src, (
                    f"auto_rollback（锚点 {anchor!r}）已接线 —— S 型裁定须重审"
                )
            assert hits == 1, f"S 型锚点 {anchor!r} 命中 {hits} 处，期望 1"
        # 设计意图见证：docstring 明示「不允许静默」与 fail-open 取舍
        for witness in (
            "Redis 不可用等失败路径不允许静默",
            "不得静默跳过检查",
            "Redis 不可用时返回 True（降级执行）",
            "调用方必须自行记录/计数",
        ):
            assert witness in src, f"auto_rollback 设计意图见证 {witness!r} 消失"

    def test_pii_crypto_fallback_chains_not_wired(self):
        """V 型反向钉：pii_crypto 回退链 4 个中间 handler（pass/continue）
        未接线；链路末端显式 raise（AES-GCM InvalidTag / Fernet ValueError）
        与 exhausted error 日志必须在。"""
        src = self._read("core/pii_crypto.py")
        tree = ast.parse(src)
        # _decrypt_aes_gcm：两个 InvalidTag 中间步（pass / continue）
        aes_handlers = self._handlers_in_func(tree, src, "_decrypt_aes_gcm", "InvalidTag")
        assert len(aes_handlers) == 2, (
            f"_decrypt_aes_gcm 的 InvalidTag handler 数 {len(aes_handlers)}，期望 2"
        )
        for node in aes_handlers:
            seg = ast.get_source_segment(src, node) or ""
            assert "record_silent_degradation" not in seg, (
                "_decrypt_aes_gcm 回退链中间步已接线 —— V 型裁定须重审"
            )
        assert 'raise InvalidTag("AES-GCM decryption exhausted current + previous keys")' in src, (
            "_decrypt_aes_gcm 末端显式 raise 消失 —— V 型裁定前提失效"
        )
        # decrypt_field：两个 InvalidToken 中间步 + v2 InvalidTag 中转
        tok_handlers = self._handlers_in_func(tree, src, "decrypt_field", "InvalidToken")
        assert len(tok_handlers) == 2, (
            f"decrypt_field 的 InvalidToken handler 数 {len(tok_handlers)}，期望 2"
        )
        for node in tok_handlers:
            seg = ast.get_source_segment(src, node) or ""
            assert "record_silent_degradation" not in seg, (
                "decrypt_field 回退链中间步已接线 —— V 型裁定须重审"
            )
        # 末端：v1/v2 两条路径各一次显式 raise ValueError + exhausted error 日志
        raise_count = src.count('raise ValueError("PII 解密失败（密钥错误或数据损坏）")')
        assert raise_count == 2, (
            f"decrypt_field 的显式 raise ValueError 计 {raise_count}，期望 2"
            "（v1 Fernet + v2 AES-GCM 各一）—— V 型裁定前提失效"
        )
        assert "PII v1 decryption failed (exhausted current + %d previous keys)" in src, (
            "Fernet 末端 exhausted error 日志消失 —— V 型裁定前提失效"
        )
        assert "PII v2 decryption failed (exhausted current + previous keys)" in src, (
            "AES-GCM 末端 exhausted error 日志消失 —— V 型裁定前提失效"
        )

    def test_pii_crypto_rotation_probe_explicit(self):
        """见证钉：密钥轮换探测 is_encrypted_with_current_key 对解密失败
        返回 False（显式信号给轮换脚本），不是静默。"""
        src = self._read("core/pii_crypto.py")
        assert "def is_encrypted_with_current_key" in src
        assert "用于密钥轮换脚本判断是否需要重新加密某行数据" in src, (
            "轮换探测用途注释消失 —— 见证锚点漂移"
        )

    @staticmethod
    def _lock_counter(outcome: str) -> float:
        from app.core.metrics import canary_rollback_check_lock_total

        for labels, value in canary_rollback_check_lock_total.collect():
            if labels.get("outcome") == outcome:
                return value
        return 0.0

    @staticmethod
    def _takeover_counter(reason: str) -> float:
        from app.core.metrics import canary_rollback_takeover_total

        for labels, value in canary_rollback_takeover_total.collect():
            if labels.get("reason") == reason:
                return value
        return 0.0

    def test_dedicated_counters_actually_increment(self):
        """回归测试（本批连带修复的核心取证）：两个专用计数器必须**真的**
        递增。

        背景：调用点原写成 prometheus_client 的 `.labels(x=y).inc()`，而
        本仓 `app.core.metrics.Counter` 是自研类（`inc(**labels)`，无
        `.labels()`）——每次调用 AttributeError 被 except 吞掉只留 debug
        日志，计数器自引入（e120ce3）起恒 0。往批闸门只钉「调用点在源码
        里」的字面量，从无运行时断言，故死计数器活过全部批次。此处直接
        调 helper 并读计数器值，API 形态回退（.labels 复潮）即红。
        """
        import importlib

        ars = importlib.import_module("app.services.auto_rollback_service")
        cfm = importlib.import_module("app.services.canary_fallback_monitor")

        probe = "p2_35_b22_probe"
        lock_before = self._lock_counter(probe)
        takeover_before = self._takeover_counter(probe)
        ars._bump_lock_counter(probe)
        cfm._bump_takeover_counter(probe)
        assert self._lock_counter(probe) >= lock_before + 1, (
            "canary_rollback_check_lock_total 未递增 —— 锁/心跳计数器仍是死的"
            "（.labels().inc() 形态回潮？）"
        )
        assert self._takeover_counter(probe) >= takeover_before + 1, (
            "canary_rollback_takeover_total 未递增 —— 接管计数器仍是死的"
            "（.labels().inc() 形态回潮？）"
        )
        # fallback monitor 侧同样不得出现死计数形态
        monitor_src = self._read("services/canary_fallback_monitor.py")
        assert "canary_rollback_takeover_total.inc(reason=reason)" in monitor_src, (
            "接管计数器调用不是自研 API `inc(reason=...)`"
        )
        assert not self._has_labels_call(monitor_src), (
            "canary_fallback_monitor.py 出现 .labels( 调用（AST 级，注释/docstring"
            "不算）—— 死计数形态回潮"
        )

    @staticmethod
    def _has_labels_call(src: str) -> bool:
        """AST 判定是否存在 `.labels(...)` 调用（注释/docstring 里的字样不算）。

        自研 `app.core.metrics.Counter` 没有 `.labels()` 方法，出现该形态
        即意味着 prometheus_client API 误用回归（调用会被 except 吞成死计数）。
        """
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "labels":
                    return True
        return False

    async def test_runtime_lock_unavailable_observable(self):
        """运行时：Redis 不可用 → try_acquire_check_lock 返回 True（设计内
        降级执行）+ unavailable 计数器 +1（M/V 型显式，非静默）。"""
        import importlib

        mod = importlib.import_module("app.services.auto_rollback_service")

        async def _none():  # noqa: ANN202
            return None

        before = self._lock_counter("unavailable")
        orig = mod._redis_client_or_none
        mod._redis_client_or_none = _none
        try:
            got = await mod.try_acquire_check_lock()
        finally:
            mod._redis_client_or_none = orig
        assert got is True, "Redis 不可用未按设计返回 True（降级执行）"
        assert self._lock_counter("unavailable") >= before + 1, (
            "锁不可用未计数 —— 「专用计数器显式」裁定前提失效（假绿）"
        )

    async def test_runtime_heartbeat_missing_observable(self):
        """运行时：Redis 不可读 → get_check_heartbeat_age 返回 None +
        unavailable 计数器 +1；兜底 monitor 对 None 走接管（fail-safe
        方向是多查而非漏查），不得静默跳过。"""
        import importlib

        mod = importlib.import_module("app.services.auto_rollback_service")

        async def _none():  # noqa: ANN202
            return None

        before = self._lock_counter("unavailable")
        orig = mod._redis_client_or_none
        mod._redis_client_or_none = _none
        try:
            age = await mod.get_check_heartbeat_age()
        finally:
            mod._redis_client_or_none = orig
        assert age is None, "Redis 不可读未返回 None（调用方无从按未知处理）"
        assert self._lock_counter("unavailable") >= before + 1, (
            "心跳不可读未计数 —— 「专用计数器显式」裁定前提失效（假绿）"
        )
        # 调用方契约见证：fallback monitor 对 None 判定接管并计数
        monitor = self._read("services/canary_fallback_monitor.py")
        assert "heartbeat_missing" in monitor and "_bump_takeover_counter" in monitor, (
            "fallback monitor 的 None→接管计数分支消失 —— 「调用方不得静默跳过」前提失效"
        )

    async def test_runtime_decrypt_exhausted_raises(self):
        """运行时：密钥全耗尽 → 两条路径均显式 raise（InvalidTag /
        ValueError），回退链不是静默降级。"""
        import pytest

        from app.core.pii_crypto import _decrypt_aes_gcm, decrypt_field
        from cryptography.exceptions import InvalidTag

        # AES-GCM 链：合法 base64 但过短 → 当前密钥 InvalidTag → 旧密钥穷尽 → raise
        with pytest.raises(InvalidTag, match="exhausted"):
            _decrypt_aes_gcm("QUJDREU=", "email")
        # v2 路径经 decrypt_field：InvalidTag 被中转为 ValueError + error 日志
        with pytest.raises(ValueError, match="PII 解密失败"):
            decrypt_field("enc:v2:QUJDREU=", "email")
        # v1 Fernet 路径：InvalidToken 穷尽后同样显式 raise
        with pytest.raises(ValueError, match="PII 解密失败"):
            decrypt_field("enc:v1:QUJDREU=", "email")

    async def test_runtime_health_check_reports_false(self):
        """运行时：数据库健康检查失败 → return False（H 型显式，
        /health 据此降级，非静默）。"""
        from app.core.health import check_database

        class _BoomEngine:
            def connect(self):  # noqa: ANN202
                raise RuntimeError("db down")

        assert await check_database(_BoomEngine()) is False, (
            "数据库健康检查失败未返回 False —— H 型裁定前提失效"
        )

    def test_doc_registered_batch22(self):
        """文档登记：P2_13「一之二十三」节（结构钉）含本批裁定关键标识；
        P2_11 附录含第二十二批条目；纯裁定批账实一致 W=96 / X=119 维持。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "## 一之二十三、" in doc13, (
            "P2_13 缺少第二十二批（一之二十三）**节标题**（结构断言：正文提及不算）"
        )
        for token in (
            "stop_health_monitor", "check_database", "check_redis",
            "check_celery_worker", "check_models",
            "try_acquire_check_lock", "publish_check_heartbeat",
            "get_check_heartbeat_age", "_redis_client_or_none",
            "canary_rollback_check_lock_total",
            "_decrypt_aes_gcm", "decrypt_field",
            "K 型", "V 型", "M 型", "H 型", "S 型",
            "health.py", "auto_rollback_service.py", "pii_crypto.py",
        ):
            assert token in doc13, f"P2_13 第二十二批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第二十二批" in doc11, "P2_11 附录缺少第二十二批条目"
        for token in ("health", "auto_rollback", "pii_crypto"):
            assert token in doc11, f"P2_11 附录第二十二批条目缺少文件名: {token}"
        counts_doc = "W=96 / X=119" in doc13 or "W 96" in doc13
        assert counts_doc, "第二十二批为纯裁定批，累计状态应维持 W=96 / X=119"

class TestP235Round13Batch23Declined:
    """第十三轮第二十三批：#35 X 桶**纯裁定批**（0 接线，W=96 / X=119 不变，
    `services/validation_engine.py` 5 条）。

    挑簇对象（分类器现场重算 + 存在性实测确认，见
    `tests/tools/verify_p2_35_batch23_candidates.py`）：

    - L422 `_run_model_inference` / L512 `_compute_baseline_metrics`：
      分类器仍判 **X**（真降级留档），第十三批 1.39 已裁 V 型，本批
      复核维持；
    - L147 `_load_csv_dataset` / L207 `calculate_metrics` 内层 auc /
      L271 `_calculate_small_classification_metrics`：分类器定型 **D**
      （脏数据探测——`types <= DIRTY_TYPES`，单条解析跳过、数据本来
      就是坏的），本批做首次书面裁定，复核维持 D 定型。

    逐条裁定：
    1. **L422/L512（V 型，第十三批已裁）**——失败均 `return None` +
       error 日志；调用方 `validate_model` 显式写入 `result.errors`
       （"Model inference unavailable …" / "Baseline metrics
       unavailable …"），与第十一轮 EXIF 剥离失败同口径。
    2. **L147（D 型 + V 型链）**——非数值特征**原样保留字符串**
       （`test_load_dataset_csv_numeric_conversion` 钉住），数据不
       丢失也不造假；字符串特征若令下游推理失败，走 L422 handler →
       `result.errors` 显式链，本 handler 无「洗白」形态。
    3. **L207（D 型 + V 型）**——`roc_auc_score` 仅对单类标签抛
       ValueError，此时 AUC 本就无定义，`metrics.auc = None` 是诚实
       取值且在返回值中显式。块级互锁：`calculate_metrics` 内层
       （L207，`pass`，不得接线）与外层（L237，已接线
       `calculate_metrics_failed`，必须仍在）两侧互钉。
    4. **L271（D 型 + V 型）**——非数字标签样本跳过是 H-Svc-16 设计
       行为（`test_calculate_metrics_skips_non_numeric_labels` 钉住），
       且循环后 `metrics.sample_count = total` 更新为**有效样本数**，
       调用方核对返回值即可发现样本缩减，不存在「残缺但看起来合法」。
    """

    @staticmethod
    def _read(rel: str) -> str:
        return (BE / rel).read_text(encoding="utf-8-sig")

    @staticmethod
    def _handlers_in_func(tree, src, funcname):
        """AST 定位指定函数内的全部 except handler（不过滤异常名）。

        不能全局扫异常名：`ValueError` 在本文件多处出现；且
        `calculate_metrics` 内有两个 handler（内层 auc L207 + 外层
        L237），必须按函数限定后再按块内容区分。
        """
        fn_span = None
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == funcname:
                fn_span = (node.lineno, node.end_lineno or node.lineno)
                break
        assert fn_span is not None, f"找不到函数 {funcname}（锚点漂移 = 闸门失效）"
        out = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and fn_span[0] <= node.lineno <= fn_span[1]:
                out.append(node)
        return out

    def test_d_trio_reconfirmed_not_wired(self):
        """D 型三兄弟反向钉（块级）：三个 handler 均未接线，且各自
        「数据本来就是坏的 / 信号显式」见证锚点必须在。"""
        src = self._read("services/validation_engine.py")
        tree = ast.parse(src)

        # L147 _load_csv_dataset：单 handler，pass 保留原值，未接线
        hs = self._handlers_in_func(tree, src, "_load_csv_dataset")
        assert len(hs) == 1, f"_load_csv_dataset handler 数 {len(hs)}，期望 1"
        seg = ast.get_source_segment(src, hs[0]) or ""
        assert "record_silent_degradation" not in seg, (
            "_load_csv_dataset 的数值转换跳过 handler 已接线 —— D 型裁定须重审"
        )
        assert "pass" in seg, "非数值保留原值的 pass 消失（数据不再原样保留）"
        fn_src = ""
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and fn.name == "_load_csv_dataset":
                fn_src = ast.get_source_segment(src, fn) or ""
        assert "float(value)" in fn_src, "数值转换尝试消失 —— D 型前提失效"

        # L207 calculate_metrics 内层 auc：两个 handler 中 body 含 pass 的
        # 是内层（不得接线）；另一个是外层（已接线，互锁必须仍在）
        hs = self._handlers_in_func(tree, src, "calculate_metrics")
        assert len(hs) == 2, f"calculate_metrics handler 数 {len(hs)}，期望 2"
        inner = [h for h in hs if "pass" in (ast.get_source_segment(src, h) or "")]
        outer = [h for h in hs if "record_silent_degradation" in (ast.get_source_segment(src, h) or "")]
        assert len(inner) == 1 and len(outer) == 1, (
            "内层（pass）/外层（已接线）handler 分辨失败 —— 块级定位失效"
        )
        inner_seg = ast.get_source_segment(src, inner[0]) or ""
        assert "record_silent_degradation" not in inner_seg, (
            "calculate_metrics 内层 auc handler 已接线 —— D/V 型裁定失效"
        )
        assert "services.validation_engine.calculate_metrics_failed" in (
            ast.get_source_segment(src, outer[0]) or ""
        ), "外层 calculate_metrics_failed 接线消失 —— 互锁前提失效"
        cm_src = ""
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and fn.name == "calculate_metrics":
                cm_src = ast.get_source_segment(src, fn) or ""
        assert "metrics.auc = float(roc_auc_score(" in cm_src, (
            "auc 赋值语句消失 —— 内层 except 守护的对象不存在"
        )

        # L271 _calculate_small_classification_metrics：单 handler，
        # total -= 1 + continue，未接线；循环后 sample_count=有效数
        hs = self._handlers_in_func(tree, src, "_calculate_small_classification_metrics")
        assert len(hs) == 1, (
            f"_calculate_small_classification_metrics handler 数 {len(hs)}，期望 1"
        )
        seg = ast.get_source_segment(src, hs[0]) or ""
        assert "record_silent_degradation" not in seg, (
            "非数字标签跳过 handler 已接线 —— D 型裁定须重审"
        )
        assert "total -= 1" in seg and "continue" in seg, (
            "跳过样本时递减有效样本数的设计行为消失 —— D 型前提失效"
        )
        sm_src = ""
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and fn.name == "_calculate_small_classification_metrics":
                sm_src = ast.get_source_segment(src, fn) or ""
        assert "metrics.sample_count = total" in sm_src, (
            "循环后 sample_count=有效样本数更新消失 —— 「返回值可核对」前提失效"
        )

    def test_d_trio_runtime_signals_visible(self, tmp_path):
        """运行时：三条 D 型路径的信号都在返回值里显式可见。"""
        import importlib

        ve = importlib.import_module("app.services.validation_engine")
        engine = ve.ValidationEngine()

        # L147：非数值特征原样保留字符串（不丢失、不造假），数值仍转换
        csv_path = tmp_path / "d.csv"
        csv_path.write_text("a,b,label\n1.5,x,1\n2,y,0\n", encoding="utf-8")
        features, _labels = engine.load_dataset(csv_path)
        assert features[0]["b"] == "x", "非数值特征未原样保留（数据被洗掉）"
        assert features[1]["b"] == "y"
        assert features[0]["a"] == 1.5 and features[1]["a"] == 2.0, "数值转换失效"

        # L271：非数字标签样本跳过 → sample_count=有效样本数（可核对）
        m = engine.calculate_metrics([1, "negative", 0], [1, "positive", 0])
        assert m.sample_count == 2, "有效样本数未如实反映（调用方无从核对）"
        assert m.accuracy == 1.0

        # L207：单类标签 → roc_auc_score ValueError → auc=None 显式，
        # 且内层 handler 不接线（record_silent_degradation 零调用）
        calls: list[str] = []
        orig_deg = ve.record_silent_degradation
        orig_roc = ve.roc_auc_score

        def _single_class(*_a, **_k):  # noqa: ANN002, ANN003
            raise ValueError("Only one class present in y_true")

        ve.record_silent_degradation = lambda loc: calls.append(loc)
        ve.roc_auc_score = _single_class
        try:
            m2 = engine.calculate_metrics([1, 1, 1, 1], [1, 0, 1, 0], [0.9, 0.8, 0.7, 0.6])
        finally:
            ve.record_silent_degradation = orig_deg
            ve.roc_auc_score = orig_roc
        assert m2.auc is None, "AUC 计算失败未留 None（调用方无从按未算处理）"
        assert m2.accuracy == 0.5, "其余指标未照常计算（不是干净的单点失败）"
        assert calls == [], "内层 auc handler 已接线 —— D/V 型裁定失效（假绿）"

    def test_x_pair_batch13_declines_reconfirmed(self):
        """X 二兄弟复核维持（第十三批 1.39 V 型）：handler 未接线，
        error 锚点 + return None 在；调用方 result.errors 显式链在。"""
        src = self._read("services/validation_engine.py")
        tree = ast.parse(src)
        for funcname, anchor in (
            ("_run_model_inference", "ValidationEngine: 模型推理失败"),
            ("_compute_baseline_metrics", "ValidationEngine: 加载 baseline dataset 失败"),
        ):
            hs = self._handlers_in_func(tree, src, funcname)
            assert len(hs) == 1, f"{funcname} handler 数 {len(hs)}，期望 1"
            seg = ast.get_source_segment(src, hs[0]) or ""
            assert "record_silent_degradation" not in seg, (
                f"{funcname} 已接线 —— 第十三批 V 型裁定须重审"
            )
            assert anchor in seg, f"{funcname} 的 error 日志锚点消失（锚点漂移）"
            assert "return None" in seg, f"{funcname} 的 return None 显式上报消失"
        # 调用方 V 型见证：validate_model 把两类不可用写进 result.errors
        vm_src = ""
        for fn in ast.walk(tree):
            if isinstance(fn, ast.AsyncFunctionDef) and fn.name == "validate_model":
                vm_src = ast.get_source_segment(src, fn) or ""
        assert "Model inference unavailable for version" in vm_src, (
            "validate_model 的推理不可用 errors 分支消失 —— V 型前提失效"
        )
        assert "Baseline metrics unavailable for version" in vm_src, (
            "validate_model 的 baseline 不可用 errors 分支消失 —— V 型前提失效"
        )

    async def test_runtime_inference_unavailable_writes_errors(self, tmp_path):
        """运行时：推理不可用 → result.errors 显式 + 空指标（无假数据）。"""
        import importlib
        import json as _json

        ve = importlib.import_module("app.services.validation_engine")
        engine = ve.ValidationEngine()

        async def _none(*_a, **_k):  # noqa: ANN002, ANN003
            return None

        ds = tmp_path / "d.json"
        ds.write_text(
            _json.dumps([{"a": 1, "label": 1}, {"a": 2, "label": 0}]),
            encoding="utf-8",
        )
        orig = engine._run_model_inference
        engine._run_model_inference = _none
        try:
            result = await engine.validate_model("v1.20", ds)
        finally:
            engine._run_model_inference = orig
        assert any("Model inference unavailable" in e for e in result.errors), (
            "推理不可用未写入 result.errors —— V 型（调用方可见）裁定失效"
        )
        assert result.metrics.sample_count == 0 and result.metrics.accuracy is None, (
            "空指标被填了值 —— 出现假数据，裁定须重审"
        )

    def test_doc_registered_batch23(self):
        """文档登记：P2_13「一之二十四」节（结构钉）含本批裁定关键标识；
        P2_11 附录含第二十三批条目；纯裁定批账实一致 W=96 / X=119 维持。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "## 一之二十四、" in doc13, (
            "P2_13 缺少第二十三批（一之二十四）**节标题**（结构断言：正文提及不算）"
        )
        for token in (
            "_load_csv_dataset", "calculate_metrics",
            "_calculate_small_classification_metrics",
            "_run_model_inference", "_compute_baseline_metrics",
            "validation_engine.py", "D 型", "V 型",
            "roc_auc_score", "sample_count",
        ):
            assert token in doc13, f"P2_13 第二十三批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第二十三批" in doc11, "P2_11 附录缺少第二十三批条目"
        assert "validation_engine" in doc11, "P2_11 附录第二十三批条目缺少文件名"
        assert "W=96 / X=119" in doc13, "第二十三批为纯裁定批，累计状态应维持 W=96 / X=119"

class TestP235Round13Batch24Wiring:
    """第十三轮第二十四批：#35 接线 1 处（ws 订阅循环崩溃重启窗口丢消息）
    + 12 处不接线裁定（W 96→97 / R 4→3 / X 119 不变，总数 334 不变）。

    接线裁定（分类器现场重算原判 R「自恢复」，本批改判接线）：

    - `core.ws.pubsub_loop_crashed`：`_pubsub_loop` 外层 handler 捕获订阅/
      连接异常后 sleep 1s 重启。R 型「下轮自愈」启发式在此**不成立**——
      自愈只恢复订阅、不恢复窗口内已丢失的消息：崩溃→重订阅的 ≥1s 内
      （Redis 持续故障时每秒崩溃一次，窗口长期存在）没有任何订阅者，
      其它 worker 发布到本节点用户 channel 的消息被 Redis 直接丢弃，
      而发布方的 `publish` 早已返回成功。与第十六批已接线的
      `core.ws.pubsub_message_handling_failed`（单条消息处理失败）是
      不同位置、不同形状：前者丢「一条」，此处丢「整个窗口的全部」。
      对照先例：第六批 inference persist 失败判 R 不接，因其下轮从
      进程内状态重新生成快照、无外部输入丢失；此处丢失的是外部输入
      （其它 worker 的消息），不可恢复。

    不接线 12 处（书面记账，详见 P2_13「一之二十五」）：
      S 型 2 —— `_inc_ws_auth_failure` / `connect` 的指标 inc 失败
      （指标采集自身失败，主链路不受影响；认证失败对客户端可见）；
      M 型 1 —— `disconnect` 指标 dec 失败（第十六批已裁，本批复核）；
      K 型 2 —— `stop_pubsub_subscriber` / `_pubsub_loop` 的
      CancelledError（关停与取消是正常控制流）；
      C 型 2 —— `stop_pubsub_subscriber` 的 stop 异常（仅关停时调用）、
      `_pubsub_loop` finally 的 aclose 失败（资源清理，debug 日志
      留痕，AUDIT-2026-10-06 已定性为泄漏定位）；
      D 型 2 —— `_handle_pubsub_message` 的畸形 payload / 非法
      channel（数据本来就是坏的，warning 日志 + return 丢弃）；
      V 型 3 —— `websocket_endpoint` 的 unexpected_error / db_error /
      runtime.error（均 close 带原因码 + 专用计数器 + 日志，
      失败对客户端显式）。
    """

    PAIRS = (("core.ws.pubsub_loop_crashed", "core/ws.py"),)

    @staticmethod
    def _read(rel: str) -> str:
        return (BE / rel).read_text(encoding="utf-8-sig")

    @staticmethod
    def _counter_value(location: str) -> float:
        from app.core.metrics import silent_degradation_total

        for labels, value in silent_degradation_total.collect():
            if labels.get("location") == location:
                return value
        return 0.0

    def test_locations_wired_in_code_and_doc(self):
        doc = AUDIT.read_text(encoding="utf-8")
        for loc, rel in self.PAIRS:
            src = self._read(rel)
            assert f'"{loc}"' in src, f"{rel} 未接线（源码找不到 location 字面量）: {loc}"
            assert loc in doc, f"接线点 {loc} 未登记进审计文档"

    async def test_runtime_pubsub_loop_crash_increments(self, monkeypatch):
        """运行时：psubscribe 抛异常 → 外层 handler 计数恰好 +1。

        防假绿：假 pubsub 的 psubscribe 必须真的被调用（否则计数可能
        来自别处）；且断言**恰好** +1 —— 重启后的第二轮崩溃尚未发生
        就被取消，避免「崩溃循环多轮计数」把断言写成 >= 而放过大计数。
        """
        import asyncio
        import importlib

        wsmod = importlib.import_module("app.core.ws")
        cachemod = importlib.import_module("app.core.cache")

        loc = self.PAIRS[0][0]
        before = self._counter_value(loc)

        class _BoomPubSub:
            def __init__(self) -> None:
                self.psubscribe_calls = 0

            async def psubscribe(self, *_args):  # noqa: ANN002, ANN204
                self.psubscribe_calls += 1
                raise RuntimeError("probe: psubscribe boom")

            async def aclose(self):  # noqa: ANN201
                return None

        boom_ps = _BoomPubSub()

        class _BoomClient:
            def pubsub(self):  # noqa: ANN201
                return boom_ps

        async def _fake_pubsub_client():  # noqa: ANN201
            return _BoomClient()

        # _pubsub_loop 函数体内 from-import → patch 定义方模块属性
        monkeypatch.setattr(cachemod, "get_redis_pubsub_client", _fake_pubsub_client)
        mgr = wsmod.ConnectionManager()
        task = asyncio.create_task(mgr._pubsub_loop())
        try:
            for _ in range(300):
                await asyncio.sleep(0.01)
                if self._counter_value(loc) > before:
                    break
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        assert boom_ps.psubscribe_calls >= 1, (
            "psubscribe 未被调用（假绿：计数可能来自别处）"
        )
        assert self._counter_value(loc) == before + 1, (
            "订阅循环崩溃未计数或计数翻倍（假接线/双计数）"
        )

    # 反向钉：本批 12 处不接线裁定。锚点写「不带引号」的语义串 ——
    # ast.unparse 会把字符串常量渲染成单引号，写死双引号会静默命中
    # 0 处（锚点失效 = 反向钉变摆设）。
    DECLINED_MARKERS = (
        # S 型：指标自报失败（采集自身，主链路不受影响）
        ("core/ws.py", "ws_auth_failures_total.inc failed"),
        ("core/ws.py", "websocket_connections_active.inc failed"),
        # M 型：第十六批已裁，本批复核维持
        ("core/ws.py", "websocket_connections_active.dec failed"),
        # K 型：循环取消是正常控制流
        ("core/ws.py", "WebSocket pubsub loop cancelled"),
        # C 型：关停/清理路径
        ("core/ws.py", "WebSocket pubsub subscriber stop encountered error"),
        ("core/ws.py", "WebSocket pubsub aclose() 失败"),
        # D 型：脏数据（畸形 payload / 非法 channel）
        ("core/ws.py", "WebSocket pubsub received malformed payload"),
        ("core/ws.py", "WebSocket pubsub invalid channel"),
        # V 型：显式失败上报（close 带原因码 + 计数器 + 日志）
        ("core/ws.py", "websocket.auth.unexpected_error"),
        ("core/ws.py", "websocket.auth.db_error"),
        ("core/ws.py", "websocket.runtime.error"),
    )

    def test_declined_handlers_not_wired(self):
        for rel, marker in self.DECLINED_MARKERS:
            tree = ast.parse(self._read(rel))
            hits = 0
            for node in ast.walk(tree):
                if not isinstance(node, ast.ExceptHandler):
                    continue
                body_src = [ast.unparse(stmt) for stmt in node.body]
                if not any(marker in stmt for stmt in body_src):
                    continue
                hits += 1
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call):
                        nm = getattr(sub.func, "id", None) or getattr(sub.func, "attr", None)
                        assert nm != "record_silent_degradation", (
                            f"{rel} 的「{marker}」handler 已接线 —— "
                            "必须先推翻 P2_13「一之二十五」的裁定"
                        )
            assert hits >= 1, f"行为锚点「{marker}」在 {rel} 命中 0 处（锚点漂移 = 闸门失效）"

    def test_declined_stop_cancelled_not_wired(self):
        """K 型函数级反向钉：`stop_pubsub_subscriber` 的 CancelledError
        handler 体是裸 `pass`（无文本锚点可用），按 enclosing function
        定位；不得接线，且 pass 形状必须在（取消即正常关停）。"""
        src = self._read("core/ws.py")
        tree = ast.parse(src)
        hits = 0
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            # 函数级限定：取 lineno 最紧致的 enclosing 函数
            fn = None
            for f in ast.walk(tree):
                if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if f.lineno <= node.lineno <= (f.end_lineno or f.lineno):
                        if fn is None or f.lineno > fn.lineno:
                            fn = f
            if fn is None or fn.name != "stop_pubsub_subscriber":
                continue
            type_names = []
            if node.type is not None:
                elts = node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]
                type_names = [getattr(e, "id", getattr(e, "attr", "?")) for e in elts]
            if "CancelledError" not in type_names:
                continue
            hits += 1
            seg = ast.get_source_segment(src, node) or ""
            assert "record_silent_degradation" not in seg, (
                "stop_pubsub_subscriber 的 CancelledError handler 已接线 —— K 型裁定须重审"
            )
            assert "pass" in seg, "取消 handler 的 pass 形状消失（锚点漂移）"
        assert hits == 1, (
            f"stop_pubsub_subscriber 的 CancelledError handler 命中 {hits} 处，期望 1"
        )

    # V 型见证锚点：三个 handler 必须仍把失败显式呈现给客户端
    V_WITNESSES = (
        ("websocket.auth.unexpected_error", "code=4001"),
        ("websocket.auth.db_error", "code=4503"),
        ("websocket.runtime.error", "disconnect"),
    )

    def test_declined_v_type_witnesses(self):
        """V 型判据钉住：认证/DB/运行期失败均由 close 原因码或 disconnect
        显式呈现，调用方（客户端）看得见 —— 不存在「洗白」形态。"""
        src = self._read("core/ws.py")
        tree = ast.parse(src)
        for marker, witness in self.V_WITNESSES:
            hits = 0
            for node in ast.walk(tree):
                if not isinstance(node, ast.ExceptHandler):
                    continue
                body_src = [ast.unparse(stmt) for stmt in node.body]
                if not any(marker in stmt for stmt in body_src):
                    continue
                hits += 1
                seg = ast.get_source_segment(src, node) or ""
                assert witness in seg, (
                    f"「{marker}」handler 的 V 型见证「{witness}」消失 —— "
                    "失败不再对客户端显式，裁定须重审"
                )
            assert hits == 1, f"V 型锚点「{marker}」命中 {hits} 处，期望 1"

    def test_doc_registered_batch24(self):
        """文档登记：P2_13「一之二十五」节（结构钉）含本批裁定关键标识；
        P2_11 附录含第二十四批条目；计数账实一致 W=97 / X=119。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "## 一之二十五、" in doc13, (
            "P2_13 缺少第二十四批（一之二十五）**节标题**（结构断言：正文提及不算）"
        )
        for token in (
            "_pubsub_loop", "pubsub_loop_crashed", "core/ws.py",
            "R 型", "S 型", "M 型", "K 型", "C 型", "D 型", "V 型",
            "psubscribe", "Redis",
        ):
            assert token in doc13, f"P2_13 第二十四批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第二十四批" in doc11, "P2_11 附录缺少第二十四批条目"
        assert "pubsub_loop_crashed" in doc11, "P2_11 附录第二十四批条目缺少接线 location"
        assert "W=97 / X=119" in doc13, "第二十四批后累计状态应为 W=97 / X=119"

class TestP235Round13Batch25Declined:
    """第十三轮第二十五批：#35 **纯裁定批**（0 接线，W=97 / X=119 不变，
    `app/tasks/scheduler.py` 5 条新候选）。

    第十九批已裁 scheduler 7 条（L401/L510/L994/L1001/L1054/L1102/
    L1170），本批 5 条为挑簇器列出的剩余未裁定项（ws.py 12 条系
    第二十四批已裁，挑簇器文档匹配格式缺陷误列，不在本批范围）。

    逐条裁定（分类器现场重算 + 运行时实证，见
    `tests/tools/verify_p2_35_batch25_candidates.py`）：

    1. **L81 `_notify_warning` 重试 except（M 型）**——失败先就地重试
       （`_NOTIFY_MAX_ATTEMPTS=2`），耗尽后 error 级完整上下文日志 +
       `warning_notify_failed_total` 专用计数器（运行时实测**真涨**
       +1，非第二十二批那对死计数器）+ Sentry + `return False`；
       调用方 `_daily_risk_scan_impl` L360 检查 `ok` 并汇总 error
       上报。专用计数器已覆盖同一失败，不重复接通用计数器。
    2. **L108 指标 inc 失败（S 型）**——`warning_notify_failed_total
       .inc()` 自身失败只记 debug；失败的是指标采集通道本身
       （第五批 S 型裁定同族）。
    3. **L129 Sentry capture_exception 失败（S 型）**——自报通道
       自身失败；主通道（L93 error 日志 + L107 计数器）已先触发，
       Sentry 是叠加的第二上报通道（第十九批①②③ 同型）。
    4. **L1134 产物目录 resolve 失败（F 型）**——AUDIT-P0-3 明示
       「宁可整个清理中止，也不能带残缺保护集继续删」：warning +
       `is_active = True` 保守跳过删除，安全方向 fail-safe。
    5. **L1150 产物文件 resolve 失败（F 型）**——同族保守跳过
       （「无法判定真实位置 → 保守视为 active」+ break）。

    运行时实证两条：① 推送失败 → `return False` + 专用计数器 +1 +
    探针确被调用 2 次（重试发生）+ 通用计数器零调用；② resolve
       失败 → 对照组删 1 个、实验组删 0 个且目录保留（差分证明
       保守跳过生效），全程零接线调用。
    """

    @staticmethod
    def _read(rel: str) -> str:
        return (BE / rel).read_text(encoding="utf-8-sig")

    @staticmethod
    def _handlers_in_func(tree, funcname):
        """AST 定位指定函数内的全部 except handler（不过滤异常名）。"""
        fn_span = None
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == funcname:
                fn_span = (node.lineno, node.end_lineno or node.lineno)
                break
        assert fn_span is not None, f"找不到函数 {funcname}（锚点漂移 = 闸门失效）"
        out = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and fn_span[0] <= node.lineno <= fn_span[1]:
                out.append(node)
        return out

    def test_notify_trio_not_wired(self):
        """`_notify_warning` 四个 handler 块级反向钉 + 各自见证锚点。"""
        src = self._read("tasks/scheduler_support.py")
        tree = ast.parse(src)
        hs = self._handlers_in_func(tree, "_notify_warning")
        assert len(hs) == 4, f"_notify_warning handler 数 {len(hs)}，期望 4"

        by_marker = {}
        for h in hs:
            seg = ast.get_source_segment(src, h) or ""
            if "WebSocket notification attempt" in seg:
                by_marker["retry"] = (h, seg)
            elif "warning_notify_failed_total 指标上报失败" in seg:
                by_marker["metric"] = (h, seg)
            elif "Sentry capture_exception 调用失败" in seg:
                by_marker["sentry"] = (h, seg)
            elif "邮件通道失败不得中断扫描" in seg:
                by_marker["email"] = (h, seg)
        assert set(by_marker) == {"retry", "metric", "sentry", "email"}, (
            f"四个 handler 分辨失败：{sorted(by_marker)}（锚点漂移 = 闸门失效）"
        )
        for name, (_h, seg) in by_marker.items():
            assert "record_silent_degradation" not in seg, (
                f"_notify_warning 的 {name} handler 已接线 —— 裁定须重审"
            )
        # L81 重试 handler 见证：warning 级 + exc_info（重试不静默）
        assert "exc_info=True" in by_marker["retry"][1], "重试 except 的 exc_info 消失"
        # 函数级终端见证：return False + error 级汇总日志 + 专用计数器 + Sentry
        fn_src = ""
        for fn in ast.walk(tree):
            if isinstance(fn, ast.AsyncFunctionDef) and fn.name == "_notify_warning":
                fn_src = ast.get_source_segment(src, fn) or ""
        assert "return False" in fn_src, "重试耗尽的 return False 消失 —— V/M 前提失效"
        assert "AUDIT-P0-2 预警推送最终失败" in fn_src, "error 级汇总日志消失"
        assert "warning_notify_failed_total.inc()" in fn_src, "专用计数器调用消失"
        assert "capture_exception(" in fn_src, "Sentry 上报调用消失"

    def test_notify_caller_aggregates_failure(self):
        """调用方见证：`_daily_risk_scan_impl` 检查 `ok` 并汇总 error 上报
        —— 失败对调用方显式，不存在「洗白」形态。"""
        src = self._read("tasks/scheduler_risk.py")
        tree = ast.parse(src)
        fn_src = ""
        for fn in ast.walk(tree):
            if isinstance(fn, ast.AsyncFunctionDef) and fn.name == "_daily_risk_scan_impl":
                fn_src = ast.get_source_segment(src, fn) or ""
        assert fn_src, "找不到 _daily_risk_scan_impl（锚点漂移）"
        assert "ok = await _notify_warning(" in fn_src, "调用点消失 —— M 型前提失效"
        assert "if not ok:" in fn_src, "返回值检查消失 —— 失败不再对调用方显式"
        assert "failed_notifications.append(warning_id)" in fn_src, "失败汇总收集消失"
        assert "AUDIT-P0-2 本次风险扫描有" in fn_src, "汇总 error 日志消失"

    def test_cleanup_resolve_pair_not_wired(self):
        """`_cleanup_experiment_artifacts_impl` 两个 resolve 失败 handler
        （F 型保守跳过）块级反向钉 + `is_active = True` 见证。"""
        src = self._read("tasks/scheduler_cleanup.py")
        tree = ast.parse(src)
        hs = self._handlers_in_func(tree, "_cleanup_experiment_artifacts_impl")
        markers = {
            "entry": "无法解析产物目录真实路径",
            "file": "无法解析产物文件真实路径",
        }
        found = {}
        for h in hs:
            seg = ast.get_source_segment(src, h) or ""
            for key, marker in markers.items():
                if marker in seg:
                    found[key] = (h, seg)
        assert set(found) == set(markers), (
            f"两个 resolve 失败 handler 分辨失败：{sorted(found)}（锚点漂移 = 闸门失效）"
        )
        for key, (_h, seg) in found.items():
            assert "record_silent_degradation" not in seg, (
                f"resolve 失败（{key}）handler 已接线 —— F 型裁定须重审"
            )
            assert "is_active = True" in seg, (
                f"resolve 失败（{key}）的保守跳过赋值消失 —— F 型前提失效"
            )
        # file 侧还带 break（停止遍历该目录）
        assert "break" in found["file"][1], "文件侧 resolve 失败的 break 消失"
        # 函数级见证：rmtree 仍在（保守跳过不影响正常删除路径）
        fn_src = ""
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and fn.name == "_cleanup_experiment_artifacts_impl":
                fn_src = ast.get_source_segment(src, fn) or ""
        assert "shutil.rmtree(entry" in fn_src, "rmtree 删除路径消失 —— F 型前提失效"

    async def test_runtime_notify_failure_explicit(self, monkeypatch):
        """运行时：推送双探针均炸 → return False + 专用计数器 +1 +
        探针确被调用 2 次（重试发生，防假绿）+ 通用计数器零调用。"""
        import importlib

        metrics = importlib.import_module("app.core.metrics")
        ws = importlib.import_module("app.core.ws")
        sched = importlib.import_module("app.tasks.scheduler")

        import sys

        generic_calls: list[tuple] = []
        probe_calls: list[int] = []

        async def _boom(*_a, **_k):  # noqa: ANN002, ANN003
            probe_calls.append(1)
            raise RuntimeError("probe: notify boom")

        # REV-2026-10-20：断言必须钉「本路径」而非「全局」。
        # silent_degradation_total 是**全局**计数器 —— 前序测试泄漏的后台任务
        # （典型：Redis 不可用时 core.cache._get_redis_url 走降级分支）会在本
        # 用例的 await 窗口内 inc 它，与本用例无关 ⇒ 旧实现断言
        # ``generic_calls == []`` 会偶发假红（已观察到一次不可复现的 flake）。
        # 改为按**调用栈归属**判定：只有栈上出现本路径所属模块
        # （scheduler / ws）时才算违规。
        _OWNER_MODULES = ("app/tasks/scheduler_support.py", "app/core/ws.py")

        def _record_if_owned(*a, **k):
            frame = sys._getframe(1)
            while frame is not None:
                if any(owner in frame.f_code.co_filename for owner in _OWNER_MODULES):
                    generic_calls.append((a, k))
                    return
                frame = frame.f_back

        monkeypatch.setattr(metrics.silent_degradation_total, "inc", _record_if_owned)
        monkeypatch.setattr(ws, "notify_warning", _boom)
        monkeypatch.setattr(ws, "notify_counselor", _boom)

        before = sum(v for _, v in metrics.warning_notify_failed_total.collect())
        ok = await sched._notify_warning(7, 42, 2, "probe", None)
        after = sum(v for _, v in metrics.warning_notify_failed_total.collect())

        assert ok is False, "重试耗尽未返回 False —— 失败不再对调用方显式"
        assert len(probe_calls) == 2, (
            f"探针调用 {len(probe_calls)} 次，期望 2（重试一次）—— 防假绿失效"
        )
        assert after == before + 1, (
            f"专用计数器增量 {after - before}，期望 1（死计数器/假接线）"
        )
        assert generic_calls == [], (
            "通用静默降级计数器被**本路径**调用 —— 说明已接线或接了别处，M/S 裁定须重审"
        )

    def test_runtime_resolve_failure_conservative_skip(self, tmp_path):
        """运行时差分：最老目录 resolve 抛 OSError → 保守跳过（removed 0、
        目录保留），对照组（无 probe）同设置删 1 个 —— 证明 F 型行为
        且无接线调用。"""
        import os
        import time
        from pathlib import Path
        from unittest.mock import patch

        import importlib

        sched = importlib.import_module("app.tasks.scheduler")

        def _build() -> list[Path]:
            trained = tmp_path / "trained"
            trained.mkdir(parents=True, exist_ok=True)
            dirs = []
            for i in range(11):
                d = trained / f"model_v{i}"
                d.mkdir(parents=True, exist_ok=True)
                (d / "model.bin").write_text("x")
                old = time.time() - (20 - i) * 86400
                os.utime(d, (old, old))
                dirs.append(d)
            return dirs

        # 对照组：11 个目录 keep_recent=10 → 删最老 1 个
        dirs = _build()
        with patch("app.core.config.settings.model_dir", str(tmp_path)):
            with patch("app.core.model_registry.MODEL_PATHS", {}):
                removed_control = sched._cleanup_experiment_artifacts_impl(keep_recent=10)
        assert removed_control == 1, f"对照组删除数 {removed_control}，期望 1（测试前提失效）"
        assert not dirs[0].exists() and dirs[1].exists(), "对照组删除目标不符（最老一个）"

        # 实验组：重建 + 最老目录 resolve 抛 → 保守跳过
        import shutil

        shutil.rmtree(tmp_path / "trained")
        dirs = _build()
        real_resolve = Path.resolve

        def _selective(self, *_a, **_k):  # noqa: ANN002, ANN003
            if self == dirs[0]:
                raise OSError("probe: resolve boom")
            return real_resolve(self, *_a, **_k)

        with patch("app.core.config.settings.model_dir", str(tmp_path)):
            with patch("app.core.model_registry.MODEL_PATHS", {}):
                with patch.object(Path, "resolve", _selective):
                    removed_probe = sched._cleanup_experiment_artifacts_impl(keep_recent=10)
        assert removed_probe == 0, (
            f"resolve 失败未保守跳过（removed={removed_probe}）—— F 型裁定失效"
        )
        assert dirs[0].exists(), "保守跳过的目录仍被删除 —— 安全方向失效"

    def test_doc_registered_batch25(self):
        """文档登记：P2_13「一之二十六」节（结构钉）含本批裁定关键标识；
        P2_11 附录含第二十五批条目；纯裁定批账实一致 W=97 / X=119 维持。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "## 一之二十六、" in doc13, (
            "P2_13 缺少第二十五批（一之二十六）**节标题**（结构断言：正文提及不算）"
        )
        for token in (
            "_notify_warning", "_cleanup_experiment_artifacts_impl",
            "warning_notify_failed_total", "scheduler.py",
            "M 型", "S 型", "F 型", "AUDIT-P0-3", "保守跳过删除",
        ):
            assert token in doc13, f"P2_13 第二十五批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第二十五批" in doc11, "P2_11 附录缺少第二十五批条目"
        assert "scheduler" in doc11, "P2_11 附录第二十五批条目缺少文件名"
        assert "W=97 / X=119" in doc13, "第二十五批为纯裁定批，累计状态应维持 W=97 / X=119"
