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
BEPKG = REPO / "backend"
DOCS = REPO / "docs"
AUDIT = DOCS / "P2_11_ROUND11_AUDIT.md"


class TestP235Round13Batch12Wiring:
    """第十三轮第十二批：#35 X 桶 3 处接线（`core/model_engine/predict.py`）。

    三处都是「分数/对照数据看似有效实则失真，且响应形态与正常态同形」：
    - `...experimental_v123_unavailable`：v1.23 对照路整路失败 →
      `experimental_external_*` 保持 None、`available=False`，与「该模型未部署」
      在响应形态上同形，排查时看不出是没部署还是加载/推理抛异常；
    - `...lite_calibrator_unavailable`：校准产物缺失/被禁用 → 保底返回未校准概率，
      响应里的 `probability_calibrated=False` 与「校准未启用」同形；
    - `...lite_calibration_apply_failed`：产物在但执行失败 → 同样是未校准概率，
      成因与上一条不同，分开计数才能定位是产物问题还是模型接口问题。

    同文件另 2 处**不接线、留档**（判据见 `test_declined_handlers_have_no_wiring`）：
    - `_run_adapter`：同一函数内已有 `adapter_miss` 专用计数器（与 `adapter_hit`
      成对），按 M 桶口径不重复接通用计数器；
    - `_run_experimental_v121` 外层：实测 `get_model_info(
      "structured_v1.21_binary_lr")` 返回 None（注册表已移除 v1.21 四条目），
      该 try 块运行时不可达 —— 接线即死代码，与第五批
      `TestP235WiringIsNotDeadCode` 同族。
    """

    PAIRS = (
        ("core.model_engine.predict.experimental_v123_unavailable", "core/model_engine/predict_structured.py"),
        ("core.model_engine.predict.lite_calibrator_unavailable", "core/model_engine/predict_lite.py"),
        ("core.model_engine.predict.lite_calibration_apply_failed", "core/model_engine/predict_lite.py"),
    )

    # 行为锚点（pin 日志语义而非行号，行号随注释增删漂移）
    DECLINED_MARKERS = (
        "v1.24 adapter unavailable",
        "v1.22 experimental real binary LR unavailable",
    )

    _RAW = {
        "age": 20, "gender": 1, "cgpa": 3.0, "stress_level": 3,
        "sleep_duration": 7, "social_support": 3, "financial_pressure": 3,
        "family_history": 0, "academic_pressure": 3, "exercise_frequency": 2,
        "anxiety": 3, "panic_attack": 0,
    }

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

    async def test_three_paths_increment(self, monkeypatch):
        """行为：三条失败路径各触发一次 → 对应计数器各 +1。"""
        from app.core.config import settings
        from app.core.model_engine import ModelEngine
        from app.core.model_engine.loading import LoadingMixin

        engine = ModelEngine()
        locs = tuple(loc for loc, _ in self.PAIRS)
        before = {loc: self._counter_value(loc) for loc in locs}
        monkeypatch.setattr(settings, "lite_calibration_enabled", True)

        async def _boom(self, model_id, *args, **kwargs):  # noqa: ANN001
            raise FileNotFoundError(f"probe: {model_id} unavailable")

        monkeypatch.setattr(LoadingMixin, "_load_model_async", _boom)

        # ① v1.23 对照路整路失败（加载即炸）
        r123 = await engine._run_experimental_v123(dict(self._RAW), 50.0)
        assert r123["experimental_external_available"] is False
        assert r123["experimental_external_score"] is None

        # ② 校准产物加载失败 → 保底返回未校准概率
        prob1, applied1 = await engine._apply_lite_calibration(0.5)
        assert prob1 == 0.5 and applied1 is False

        # ③ 产物在但执行失败：假校准器既非 IsotonicRegression 也没有 predict_proba
        async def _bogus(self, model_id, *args, **kwargs):  # noqa: ANN001
            return object()

        monkeypatch.setattr(LoadingMixin, "_load_model_async", _bogus)
        prob2, applied2 = await engine._apply_lite_calibration(0.5)
        assert prob2 == 0.5 and applied2 is False

        for loc in locs:
            assert self._counter_value(loc) == before[loc] + 1, f"{loc} 未计数（假接线）"

    def test_declined_handlers_have_no_wiring(self):
        """反向钉：已裁定不接线的两个 handler 不得出现通用计数器接线。

        `adapter_miss` 专用计数器已覆盖 v1.24 适配器不可用；v1.21 外层 try 运行时
        不可达。将来若有人"顺手补个计数"，必须先推翻本裁定（并证明可达性/非重复）。
        """
        tree = ast.parse((BE / "core/model_engine/predict_structured.py").read_text(encoding="utf-8"))
        hits = 0
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if fn.name not in {"_run_adapter", "_run_experimental_v121"}:
                continue
            for node in ast.walk(fn):
                if not isinstance(node, ast.ExceptHandler):
                    continue
                body_src = [ast.unparse(stmt) for stmt in node.body]
                if not any(m in stmt for stmt in body_src for m in self.DECLINED_MARKERS):
                    continue
                hits += 1
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call):
                        nm = getattr(sub.func, "id", None) or getattr(sub.func, "attr", None)
                        assert nm != "record_silent_degradation", (
                            f"{fn.name} 的 handler（锚点 {self.DECLINED_MARKERS}）已裁定不接线，"
                            f"却发现 record_silent_degradation —— 必须先推翻裁定"
                        )
        assert hits == 2, f"行为锚点命中 {hits} 处，期望 2（锚点漂移 = 闸门失效）"

class TestP235Round13Batch13Wiring:
    """第十三轮第十三批：#35 X 桶 5 处接线（escalation / idempotency / validation）。

    五处都是「安全网失效或部分数据，且调用方从返回值上看不出来」：
    - `monitoring.escalation.notify_failed`：升级通知发送失败**不影响本轮提交**
      —— `escalation_level` 照常推进并 commit，告警被标成「已升级」，但没有
      任何人收到通知。既有的 failure 信号只挂在耗时直方图的 result 标签上
      （顺带记录、非专用失败计数），故另记一笔；
    - `core.idempotency.begin_failed_fail_open`：Redis 故障 → 放弃幂等控制返回
      `(True, None)`，调用方当成首次请求执行，重复 upsert 会真的写两次；
    - `core.idempotency.settle_failed`：首次响应没写进 Redis → 窗口内重复请求
      读到 `__PENDING__` 占位值被判「处理中」，重放能力静默丢失；
    - `core.idempotency.dismiss_failed`：失败请求没释放幂等键 → 键残留至 TTL，
      期间客户端修正后的重试被判「处理中」而拒绝；
    - `services.validation_engine.calculate_metrics_failed`：指标计算中段抛异常时
      metrics 已写入 accuracy/precision 等字段，返回「残缺但看起来合法」的对象。

    另 2 处**不接线、留档**（判据见 `test_declined_validation_engine_no_wiring`）：
    `_run_model_inference` / `_compute_baseline_metrics` 的失败都会由调用方写入
    `ValidationResult.errors`，属调用方可见的 V 型（与第十一批 EXIF 剥离同口径）。
    """

    PAIRS = (
        ("monitoring.escalation.notify_failed", "monitoring/escalation.py"),
        ("core.idempotency.begin_failed_fail_open", "core/idempotency.py"),
        ("core.idempotency.settle_failed", "core/idempotency.py"),
        ("core.idempotency.dismiss_failed", "core/idempotency.py"),
        ("services.validation_engine.calculate_metrics_failed", "services/validation_engine.py"),
    )

    # V 型两条的行为锚点（pin 日志语义而非行号）
    DECLINED_MARKERS = (
        "ValidationEngine: 模型推理失败",
        "ValidationEngine: 加载 baseline dataset 失败",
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

    async def test_five_paths_increment(self, monkeypatch):
        """行为：五条失败路径各触发一次 → 对应计数器各 +1。"""
        from unittest.mock import AsyncMock, MagicMock, patch

        import importlib

        import app.core.idempotency as idem
        import app.monitoring.escalation as esc

        # patch 命名空间第二态（第九批教训）：`app/services/__init__.py` 导出了一个
        # 同名 **ValidationEngine 实例**，会把子模块属性遮蔽掉 ——
        # `import app.services.validation_engine as ve` 拿到的是实例而非模块
        # （实测 AttributeError: 'ValidationEngine' object has no attribute
        # 'roc_auc_score'），必须走 importlib.import_module。
        ve = importlib.import_module("app.services.validation_engine")

        locs = tuple(loc for loc, _ in self.PAIRS)
        before = {loc: self._counter_value(loc) for loc in locs}

        # ① 升级通知失败 —— MagicMock 建模 AsyncSession（record_audit 需 db.flush）
        db = MagicMock()
        db.execute = AsyncMock(
            return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=MagicMock(detail="{}")))
        )
        db.commit = AsyncMock()
        db.flush = AsyncMock()
        decision = esc.EscalationDecision(
            alert_id=1,
            should_escalate=True,
            new_severity="P0",
            reason="probe",
            detail={"severity": "P1", "rule": "probe", "escalation_level": 1},
        )
        with patch("app.monitoring.escalation.CompositeNotifier") as mock_notifier:
            mock_notifier.return_value.send = AsyncMock(
                side_effect=RuntimeError("probe: notify boom")
            )
            executed = await esc.apply_escalation(db, [decision])
        # 升级仍被提交（这正是缺陷形态：状态推进了，人没被通知）
        assert [d.alert_id for d in executed] == [1]

        # ② ③ ④ 幂等三兄弟：Redis 整体不可用
        class _BoomRedis:
            async def get(self, key):  # noqa: ANN001
                raise RuntimeError("probe: redis down")

            async def set(self, *args, **kwargs):  # noqa: ANN002, ANN003
                raise RuntimeError("probe: redis down")

            async def delete(self, *args, **kwargs):  # noqa: ANN002, ANN003
                raise RuntimeError("probe: redis down")

        async def _client():
            return _BoomRedis()

        monkeypatch.setattr(idem, "get_redis_client", _client)
        assert await idem.begin_idempotent_call("probe-key") == (True, None)
        await idem.settle_idempotent_call("probe-key", {"probe": True})
        await idem.dismiss_idempotent_call("probe-key")

        # ⑤ 指标计算中段失败：让 roc_auc_score 抛非 ValueError（内层 try 只吃
        # ValueError），异常穿透到外层 —— 此时 accuracy/precision 已写入。
        def _auc_boom(*args, **kwargs):  # noqa: ANN002, ANN003
            raise RuntimeError("probe: auc boom")

        monkeypatch.setattr(ve, "roc_auc_score", _auc_boom)
        metrics = ve.ValidationEngine().calculate_metrics(
            [0, 1, 0, 1, 1, 0], [0, 1, 0, 0, 1, 0], [0.1, 0.9, 0.2, 0.6, 0.8, 0.3]
        )
        assert metrics.accuracy is not None, "前半段（accuracy）应已算出"
        assert metrics.f1 is not None, "前半段（f1）应已算出"
        assert metrics.auc is None, "后半段（auc）缺失 —— 正是「部分数据」形态"

        for loc in locs:
            assert self._counter_value(loc) == before[loc] + 1, f"{loc} 未计数（假接线）"

    def test_declined_validation_engine_no_wiring(self):
        """反向钉：两条调用方可见（V 型）的失败路径不得接通用计数器。

        它们的失败会被调用方写进 `ValidationResult.errors` 返回给上层，
        与第十一批「EXIF 剥离失败返回 False、调用方直接拒绝」同口径。
        """
        tree = ast.parse((BE / "services/validation_engine.py").read_text(encoding="utf-8"))
        hits = 0
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            body_src = [ast.unparse(stmt) for stmt in node.body]
            if not any(m in stmt for stmt in body_src for m in self.DECLINED_MARKERS):
                continue
            hits += 1
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    nm = getattr(sub.func, "id", None) or getattr(sub.func, "attr", None)
                    assert nm != "record_silent_degradation", (
                        "该 handler 的失败已写进 ValidationResult.errors（V 型），"
                        "接线会给出调用方已处理的幻觉 —— 必须先推翻裁定"
                    )
        assert hits == 2, f"行为锚点命中 {hits} 处，期望 2（锚点漂移 = 闸门失效）"

class TestP235Round13Batch15Wiring:
    """第十三轮第十五批：#35 X 桶 3 处接线（main 侧车审计 / fusion 灰度路由 / 指纹）。

    三处都是「**失效的东西是别人判断的依据**」：

    - `main.sidecar_audit_skipped`：启动时模型侧车完整性审计失败 → 整段跳过，
      「缺失 / 陈旧」的可见性随之消失。启动日志里不再有任何一行说明这次审计没跑
      过，与「审计通过、全部一致」完全同形 —— 而侧车是 strict 环境下拒绝加载的
      依据，其完整性从此无人再问。
    - `services.model_predict.fusion.canary_routing_failed`：灰度路由决策失败 →
      `canary_routed` 保持 False，本该进灰度的用户静默走 stable，且响应里不会带
      `canary_routed` 标记 —— 灰度样本分配因此失真（灰度组被稳定版污染）。
    - `services.model_predict.inference.model_fingerprint_failed`：模型指纹是缓存键
      的版本前缀；计算失败退化为 `"unknown"` 后，「换模型 → 键前缀变化 → 旧缓存
      自然失效」整套机制失效，用户会命中上一个模型版本的缓存结果。

    本批**不接线** 12 处的裁定见 P2_13「一之十五」，其中三类值得单列：
    celery 信号 3 条（worker 是独立容器，计数落不到 `/metrics`）、
    `unified_model_interface` 3 条（生产链路不可达 = 死代码）、
    `excel_export_service` 3 条（`success=False` 显式失败，V 型）。
    """

    PAIRS = (
        ("main.sidecar_audit_skipped", "main.py"),
        ("services.model_predict.fusion.canary_routing_failed", "services/model_predict/fusion.py"),
        ("services.model_predict.inference.model_fingerprint_failed", "services/model_predict/inference.py"),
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

    async def test_two_paths_increment(self, monkeypatch):
        """行为：两条可驱动的路径各触发一次 → 对应计数器各 +1。

        `main.sidecar_audit_skipped` 未做运行时断言 —— 它在 FastAPI `lifespan` 内联，
        触发需跑完整启动链路（init_db / Redis / 模型预加载），与第六批
        `api.alerts.webhook.final_commit_failed` 同口径，只由存在性断言守住。
        """
        import importlib

        inf = importlib.import_module("app.services.model_predict.inference")
        fus = importlib.import_module("app.services.model_predict.fusion")
        cm = importlib.import_module("app.services.canary_manager")
        dbmod = importlib.import_module("app.core.database")

        locs = ("services.model_predict.fusion.canary_routing_failed",
                "services.model_predict.inference.model_fingerprint_failed")
        before = {loc: self._counter_value(loc) for loc in locs}

        # ① 指纹失败：只换 inference 命名空间里的 hashlib（不动全局 hashlib）
        class _BoomHashlib:
            @staticmethod
            def sha256(*_args, **_kwargs):  # noqa: ANN205
                raise RuntimeError("probe: fingerprint boom")

        monkeypatch.setattr(inf, "_fingerprint_cache", None)  # 绕过 10s 记忆化
        monkeypatch.setattr(inf, "hashlib", _BoomHashlib)
        assert inf._model_fingerprint() == "unknown", "指纹失败应退化为 unknown"

        # ② 灰度路由失败：必须先让 AsyncSessionLocal 可用，否则异常会来自建会话
        #    而不是 decide_version —— 那样计数照样 +1，是**假绿**。
        seen: list[dict] = []

        async def _boom(**kwargs):  # noqa: ANN003
            seen.append(kwargs)
            raise RuntimeError("probe: canary routing boom")

        monkeypatch.setattr(cm.canary_manager, "decide_version", _boom)

        class _FakeSession:
            async def __aenter__(self):  # noqa: ANN204
                return self

            async def __aexit__(self, *_exc):  # noqa: ANN002, ANN204
                return False

        monkeypatch.setattr(dbmod, "AsyncSessionLocal", lambda: _FakeSession())
        with contextlib.suppress(Exception):  # 后续推理链与本次断言无关
            await fus.FusionMixin().predict_fusion(user_id=1)
        assert seen, (
            "decide_version 未被调用 —— 计数可能来自建会话/其它失败路径（假绿）"
        )

        for loc in locs:
            assert self._counter_value(loc) == before[loc] + 1, f"{loc} 未计数（假接线）"

    # 反向钉：excel_export_service 三处失败一律返回 success=False（V 型，调用方可见），
    # 接线会给出「调用方已处理」的幻觉 —— 必须先推翻 P2_13「一之十五」的裁定。
    # 锚点写「不带引号」的语义串：ast.unparse 会把字符串常量渲染成单引号，
    # 写死双引号会静默命中 0 处（锚点失效 = 反向钉变摆设，本批实锤过一次）。
    DECLINED_MARKERS = (
        "Excel export failed",
        "Excel stream export failed",
        "Large Excel export failed",
    )

    def test_declined_excel_export_no_wiring(self):
        tree = ast.parse((BE / "services/excel_export_service.py").read_text(encoding="utf-8"))
        hits = 0
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            body_src = [ast.unparse(stmt) for stmt in node.body]
            if not any(m in stmt for stmt in body_src for m in self.DECLINED_MARKERS):
                continue
            if not any("success=False" in stmt for stmt in body_src):
                continue
            hits += 1
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    nm = getattr(sub.func, "id", None) or getattr(sub.func, "attr", None)
                    assert nm != "record_silent_degradation", (
                        "该 handler 的失败已由 success=False 显式返回（V 型），"
                        "接线会造成「调用方已处理」的幻觉 —— 必须先推翻裁定"
                    )
        assert hits == 3, f"行为锚点命中 {hits} 处，期望 3（锚点漂移 = 闸门失效）"

class TestP235Round13Batch14Wiring:
    """第十三轮第十四批：#35 X 桶 4 处接线（safe_pickle 安全加固 / 注册表加载）。

    四处都是「**保护层的保护罩**掉了，而加载/读取本身照样成功」：

    - `core.safe_pickle.joblib_env_guard_unavailable`：ISS-006 的「生产环境强制
      哈希校验」靠读 `settings.app_env` 判定；settings 读不到 → 加固整段跳过，
      `require_hash` 停在调用方传入的 False，函数照常返回模型对象。
    - `core.safe_pickle.torch_env_guard_unavailable`：ISS-046 同理，
      `weights_only` 停在 False → `torch.load` 走回可执行任意代码的路径并成功返回。
    - `core.model_registry_v2.registry_file_unparsable`：注册表整体损坏 → 旁路备份
      后以空表启动，与「全新注册表」完全同形，训练资产的丢失不在任何返回值里。
    - `core.model_registry_v2.registry_records_dropped`：部分记录结构坏 → 已加载的
      留下、其余丢弃，registry 非空且可用，只是少了几条。

    另 1 处**不接线、留档**（判据见 `test_declined_restricted_unpickler_no_wiring`）：
    `_restricted_unpickler_class` 导入 joblib.NumpyUnpickler 失败返回 None，但它的
    唯一调用点在下一句就把 None 翻译成 raise（fail-closed），属 V 型。
    """

    PAIRS = (
        ("core.safe_pickle.joblib_env_guard_unavailable", "core/safe_pickle.py"),
        ("core.safe_pickle.torch_env_guard_unavailable", "core/safe_pickle.py"),
        ("core.model_registry_v2.registry_file_unparsable", "core/model_registry_v2.py"),
        ("core.model_registry_v2.registry_records_dropped", "core/model_registry_v2.py"),
    )

    # 不接线那一条的行为锚点（pin 日志语义而非行号）
    DECLINED_MARKERS = ("无法导入 joblib.NumpyUnpickler，反序列化白名单不可用",)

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

    def test_four_paths_increment(self, monkeypatch, tmp_path):
        """行为：四条失败路径各触发一次 → 对应计数器各 +1。"""
        import importlib
        import json

        import app.core.config as cfg

        sp = importlib.import_module("app.core.safe_pickle")
        mrv2 = importlib.import_module("app.core.model_registry_v2")

        locs = tuple(loc for loc, _ in self.PAIRS)
        before = {loc: self._counter_value(loc) for loc in locs}

        # ①② 让 settings 不可用：two helpers 各自 `from app.core.config import
        # settings` 后立刻读 `settings.app_env`，让该属性访问抛异常即可命中降级分支
        # （不必伪造整个 import machinery）。
        class _BoomSettings:
            @property
            def app_env(self) -> str:
                raise RuntimeError("probe: settings unusable")

        monkeypatch.setattr(cfg, "settings", _BoomSettings())
        for call in (
            lambda: sp.safe_joblib_load(tmp_path / "absent.pkl", require_hash=False),
            lambda: sp.safe_torch_load(tmp_path / "absent.pt", weights_only=False),
        ):
            with contextlib.suppress(Exception):  # 后续必然因文件不存在而失败
                call()

        # ③ 注册表整体损坏
        bad_path = tmp_path / "broken_registry.json"
        bad_path.write_text("{not valid json", encoding="utf-8")
        empty_registry = mrv2.ModelRegistryV2(registry_path=str(bad_path))
        assert empty_registry.registry == {}, "损坏文件应旁路后以空表启动"

        # ④ 合法 JSON 但第二条记录缺字段 → KeyError → 部分加载
        good = {
            "model_id": "probe_ok",
            "name": "probe",
            "version": "v1.0.0",
            "model_type": "xgboost",
            "status": "candidate",
            "artifact_path": "models/artifacts/probe.pkl",
            "created_at": "2026-01-01T00:00:00",
            "updated_at": "2026-01-01T00:00:00",
        }
        partial_path = tmp_path / "partial_registry.json"
        partial_path.write_text(
            json.dumps({"models": {"probe_ok": good, "probe_bad": {"model_id": "probe_bad"}}}),
            encoding="utf-8",
        )
        partial_registry = mrv2.ModelRegistryV2(registry_path=str(partial_path))
        assert list(partial_registry.registry) == ["probe_ok"], (
            "损坏记录应被丢弃、好记录保留 —— 正是「部分数据」形态"
        )

        for loc in locs:
            assert self._counter_value(loc) == before[loc] + 1, f"{loc} 未计数（假接线）"

    def test_declined_restricted_unpickler_no_wiring(self):
        """反向钉：白名单不可用那条 **fail-closed** 路径不得接通用计数器。

        它返回 None 后，唯一调用点 `_restricted_joblib_load` 下一句就把它翻译成
        raise RuntimeError（注释明示「绝不静默退回无白名单的 joblib.load」），
        调用方必见异常 —— 属 V 型，接线只会稀释真降级信号。
        """
        src = (BE / "core/safe_pickle.py").read_text(encoding="utf-8-sig")
        tree = ast.parse(src)
        hits = 0
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            body_src = [ast.unparse(stmt) for stmt in node.body]
            if not any(m in stmt for stmt in body_src for m in self.DECLINED_MARKERS):
                continue
            hits += 1
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    nm = getattr(sub.func, "id", None) or getattr(sub.func, "attr", None)
                    assert nm != "record_silent_degradation", (
                        "白名单不可用是 fail-closed（调用方必见 RuntimeError），接线"
                        "会把「已被硬失败拦下」误报成静默降级 —— 必须先推翻裁定"
                    )
        assert hits == 1, f"行为锚点命中 {hits} 处，期望 1（锚点漂移 = 闸门失效）"

        # 同时钉住 fail-closed 判据本身：这条是我的裁定前提，若被移除则上面的
        # 「不接线」结论失效（None 会变成无白名单放行），必须同步重审。
        assert "unpickler_cls is None or validate is None" in src, (
            "_restricted_joblib_load 的 fail-closed 判据消失 —— "
            "_restricted_unpickler_class 返回 None 将不再等于拒绝加载，"
            "本批「不接线」裁定须随之推翻"
        )

class TestP235Round13Batch16Wiring:
    """第十三轮第十六批：#35 X 桶 4 处接线（ws 本进程投递 / ws 订阅消息处理 /
    影子推理器加载 / 影子对拍异常）+ 9 处不接线裁定。

    四处接线的共同形状：**旁路失效，而主链路返回值毫发无损**：

    - `core.ws.local_send_failed`：`_local_send_to_user` 对某条连接的
      `send_text` 失败 → 该用户这一次推送静默丢失；`send_to_user` 继续走
      Redis 发布并正常返回，调用方（notify_warning 等）从返回值看不出
      有一次投递已经失败。
    - `core.ws.pubsub_message_handling_failed`：`_pubsub_loop` 里单条消息
      处理抛异常 → 该条消息被丢弃，订阅循环照常续跑；消息就此消失，而
      投递方（其它 worker 的 publish）早已返回成功。
    - `services.shadow_mode.predictor_unavailable`：M2 BERT 推理器加载失败
      → 对拍停用；生产 TF-IDF 链路毫无变化，影子期的一致率数据却从此断流，
      `get_stats` 的拉取式 flag 之外没有运行时信号。
    - `services.shadow_mode.compare_failed`：单次对拍异常被吞 → 该样本从
      一致率统计中静默消失，影子期切换决策的依据出现无痕缺口。

    本批**不接线** 9 处裁定见 P2_13「一之十七」，四类代表：
    ws disconnect 指标 dec 失败（M 型，指标采集自身）、
    rate_limit 签名修补回退（V 型，失败会以 500 暴露）、
    token_blocklist 撤销失败（V 型，三个调用方均检查返回值并记 ERROR，
    且检查侧 is_token_revoked fail-closed 已堵）、
    tenant_guard 扫描器跳过（运行期不可达，仅两个测试门禁调用）。
    """

    PAIRS = (
        ("core.ws.local_send_failed", "core/ws.py"),
        ("core.ws.pubsub_message_handling_failed", "core/ws.py"),
        ("services.shadow_mode.predictor_unavailable", "services/shadow_mode_service.py"),
        ("services.shadow_mode.compare_failed", "services/shadow_mode_service.py"),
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

    async def test_runtime_paths_increment(self, monkeypatch):
        """行为：四条可驱动的路径各触发一次 → 对应计数器各 +1。

        每条都带防假绿断言（probe 必须真的被调用 / 中间状态必须符合预期），
        避免「计数来自别处」的假绿。
        """
        import asyncio
        import importlib

        wsmod = importlib.import_module("app.core.ws")
        sms = importlib.import_module("app.services.shadow_mode_service")
        cachemod = importlib.import_module("app.core.cache")

        locs = tuple(loc for loc, _ in self.PAIRS)
        before = {loc: self._counter_value(loc) for loc in locs}

        # ① 本进程投递失败：伪造一条 send_text 必炸的连接
        class _BoomWS:
            async def send_text(self, *_args, **_kwargs):  # noqa: ANN205
                raise RuntimeError("probe: local send boom")

        mgr = wsmod.ConnectionManager()
        mgr._connections = {7: [_BoomWS()]}
        await mgr._local_send_to_user(7, {"type": "probe"})
        assert self._counter_value(locs[0]) == before[locs[0]] + 1, (
            "本进程投递失败未计数（假接线）"
        )

        # ② 订阅消息处理失败：_handle_pubsub_message 必炸 + 假 Redis pubsub 客户端
        handled: list[dict] = []

        async def _boom_handler(msg: dict) -> None:  # noqa: ANN001
            handled.append(msg)
            raise RuntimeError("probe: pubsub handling boom")

        mgr2 = wsmod.ConnectionManager()
        monkeypatch.setattr(mgr2, "_handle_pubsub_message", _boom_handler)

        class _FakePubSub:
            async def psubscribe(self, *_args):  # noqa: ANN002, ANN204
                return None

            async def listen(self):  # noqa: ANN201
                yield {
                    "type": "pmessage",
                    "channel": "ws:user:7",
                    "data": '{"node_id": "other", "message": {"type": "probe"}}',
                }
                await asyncio.sleep(3600)

            async def aclose(self):  # noqa: ANN201
                return None

        class _FakeClient:
            def pubsub(self):  # noqa: ANN201
                return _FakePubSub()

        async def _fake_pubsub_client():  # noqa: ANN201
            return _FakeClient()

        # _pubsub_loop 函数体内 from-import → patch 定义方模块属性
        monkeypatch.setattr(cachemod, "get_redis_pubsub_client", _fake_pubsub_client)
        task = asyncio.create_task(mgr2._pubsub_loop())
        for _ in range(200):
            await asyncio.sleep(0.01)
            if self._counter_value(locs[1]) > before[locs[1]]:
                break
        assert handled, "_handle_pubsub_message 未被调用（假绿：计数可能来自别处）"
        assert self._counter_value(locs[1]) == before[locs[1]] + 1, (
            "订阅消息处理失败未计数（假接线）"
        )
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

        # ③ 影子推理器加载失败（_ensure_predictor 的 except 位于 return False 之前）
        def _boom_predictor():  # noqa: ANN202
            raise RuntimeError("probe: predictor load boom")

        monkeypatch.setattr(sms, "get_m2_bert_predictor", _boom_predictor)
        svc = sms.ShadowModeService()
        assert svc._ensure_predictor() is False, "加载失败应返回 False"
        assert svc._predictor_loaded is False, "加载失败不应标记为已加载（防假绿）"
        assert self._counter_value(locs[2]) == before[locs[2]] + 1, (
            "推理器加载失败未计数（假接线）"
        )

        # ④ 单次对拍异常：predict 必炸，样本不得计入统计
        class _BoomPredictor:
            def __init__(self) -> None:
                self.calls = 0

            async def predict(self, _text: str) -> dict:  # noqa: ANN001, ANN201
                self.calls += 1
                raise RuntimeError("probe: shadow compare boom")

        boom_pred = _BoomPredictor()
        svc2 = sms.ShadowModeService()
        svc2._predictor = boom_pred
        svc2._predictor_loaded = True
        await svc2._shadow_predict("探针文本", {"prediction": 1, "probability": 0.5})
        assert boom_pred.calls == 1, "对拍推理未被调用（假绿）"
        assert svc2._total == 0, "对拍失败不应计入一致率统计（防假绿）"
        assert self._counter_value(locs[3]) == before[locs[3]] + 1, (
            "对拍异常未计数（假接线）"
        )

    # 反向钉：本批 9 处不接线裁定。锚点写「不带引号」的语义串 —— ast.unparse
    # 会把字符串常量渲染成单引号，写死双引号会静默命中 0 处（锚点失效 =
    # 反向钉变摆设，第十五批实锤过一次）。
    DECLINED_MARKERS = (
        ("core/ws.py", "websocket_connections_active.dec failed"),
        ("core/rate_limit.py", "限流装饰器签名修补失败"),
        ("core/rate_limit.py", "Rate limit exceeded at middleware layer"),
        ("api/v1/model_predict/status.py", "[model_status] cache_set failed"),
        ("core/token_blocklist.py", "token_blocklist: redis unavailable"),
        ("utils/checksum.py", "无法解析侧车校验文件"),
        ("utils/checksum.py", "RES-P3-005: failed to remove stale sidecar"),
        # ROUND_19 M14（2026-10-21）：该 handler 随"提交后再发布"重构从
        # risk_service_warning.py 搬至 core/pending_events.py 的 after_commit
        # 钩子（日志文案随之改为「after_commit 发布事件失败」）；"不接线"
        # 裁定不变 —— 队列满路径仍由 event_bus.publish_sync 内层接线，
        # 本层只兜可观测设施自身故障（S 型，登记于 ROUND_19 审计文档）。
        ("core/pending_events.py", "after_commit 发布事件失败"),
    )

    def test_declined_handlers_not_wired(self):
        for rel, marker in self.DECLINED_MARKERS:
            tree = ast.parse((BE / rel).read_text(encoding="utf-8-sig"))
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
                            "必须先推翻 P2_13「一之十七」的裁定"
                        )
            assert hits >= 1, f"行为锚点「{marker}」在 {rel} 命中 0 处（锚点漂移 = 闸门失效）"

    def test_declined_token_blocklist_returns_false(self):
        """V 型判据钉住：撤销失败由返回值显式呈现，调用方看得见。"""
        tree = ast.parse((BE / "core/token_blocklist.py").read_text(encoding="utf-8-sig"))
        hits = 0
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            body_src = [ast.unparse(stmt) for stmt in node.body]
            if not any("token_blocklist: redis unavailable" in s for s in body_src):
                continue
            hits += 1
            assert any("return False" in s for s in body_src), (
                "revoke_token 的 Redis 不可用分支不再返回 False —— "
                "「调用方可见」的裁定前提消失，须重审"
            )
        assert hits == 1, f"行为锚点命中 {hits} 处，期望 1（锚点漂移 = 闸门失效）"

    def test_declined_tenant_guard_scanner_unreachable(self):
        """运行时不可达钉住：扫描器在生产代码里没有调用方（仅测试门禁调用）。

        同时钉住 handler 形状（OSError/SyntaxError → continue，部分结果），
        出现任何变化都意味着「静默安全网失效」的裁定前提要重审。
        """
        tree = ast.parse((BE / "core/tenant_guard.py").read_text(encoding="utf-8-sig"))
        hits = 0
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            if not any(isinstance(s, ast.Continue) for s in node.body):
                continue
            types = node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]
            names = {getattr(t, "id", None) for t in types}
            if not {"OSError", "SyntaxError"} <= names:
                continue
            hits += 1
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    nm = getattr(sub.func, "id", None) or getattr(sub.func, "attr", None)
                    assert nm != "record_silent_degradation", (
                        "扫描器跳过分支已接线 —— 生产不可达裁定须先重审"
                    )
        assert hits == 1, f"行为锚点命中 {hits} 处，期望 1（锚点漂移 = 闸门失效）"

        callers = []
        for p in (BEPKG / "app").rglob("*.py"):
            if "__pycache__" in p.parts or p.name == "tenant_guard.py":
                continue
            if "scan_unscoped_protected_queries" in p.read_text(encoding="utf-8-sig"):
                callers.append(p.relative_to(BEPKG).as_posix())
        assert callers == [], (
            f"扫描器出现生产调用方，不可达裁定须重审: {callers}"
        )

    def test_declined_event_bus_underlay_wired(self):
        """risk_service_warning 不接线的前提：底层 event_bus.publish 已留痕。

        本层 except 只是防御性捕获（publish 的队列满分支内部已接线且不向上抛），
        若底层接线被拔掉，本层「重复层」裁定即失效。
        """
        src = (BE / "core/event_bus.py").read_text(encoding="utf-8-sig")
        assert '"core.event_bus.publish"' in src, (
            "底层 event_bus.publish 接线消失 —— risk_service_warning "
            "「防御层不接线」裁定须重审"
        )

class TestP235Round13Batch17Wiring:
    """第十三轮第十七批：#35 X 桶 3 处接线（健康监控刷新 / HTTP 指标记录 /
    自动回退检查）+ 12 处不接线裁定。

    三处接线的共同形状：**失效发生后，主链路对外形态与正常态完全同形**：

    - `core.health.monitor_refresh_failed`：`_health_monitor_loop` 快照刷新
      失败 → 缓存留旧值，`/health/ready` 仍以 200 + 陈旧快照应答，K8s 探针
      与调用方无从得知健康数据已停止更新（守护对象实际可能已故障）。
    - `core.middlewares.http_metrics_record_failed`：`metrics_middleware`
      finally 里 `http_requests_total.inc` 失败 → 请求本身照常返回，但 HTTP
      请求量/时延数据出现缺口，SLO 可用性统计静默偏乐观。
    - `services.registry_auto_rollback.check_failed`：`_rollback_loop` 里
      `check_auto_rollback` 失败 → 循环静默续跑，自动回退监控形同停摆，
      回退率超阈值的高风险训练产物继续滞留 PRODUCTION 服务推理，而任何
      调用方都看到系统「正常运行」。

    本批**不接线** 12 处裁定见 P2_13「一之十八」，代表类型：
    hyperparameter_tuning 缓存读写失败（结果正确、仅断点续跑失效的性能降级）、
    pdf_report 两处（success=False + error_message 的 V 型显式失败）、
    instance.get_instance_id（降级值 "unknown-<pid>" 形态可辨）、
    tasks/observability（返回 False → 上层 retry + FAILURE 事件）、
    model_loader/scaler（F 型 fallback，路径不存在时后续加载可见地报错）、
    model_validation（degenerate 计数随返回值暴露）、
    email_service（C 型清理路径低价值）、text_tokenizer（仅日志级别无失真）、
    review_service.create_review_task（底层 event_bus.publish 已接线的重复层）。
    """

    PAIRS = (
        ("core.health.monitor_refresh_failed", "core/health.py"),
        ("core.middlewares.http_metrics_record_failed", "core/middlewares.py"),
        ("services.registry_auto_rollback.check_failed", "services/registry_auto_rollback.py"),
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

    async def test_runtime_paths_increment(self, monkeypatch):
        """行为：三条可驱动的路径各触发一次 → 对应计数器各 +1。

        每条都带防假绿断言（probe 必须真的被调用 / 假计数器必须真的被调用），
        避免「计数来自别处」的假绿。
        """
        import asyncio
        import importlib
        from types import SimpleNamespace

        from fastapi import Request
        from starlette.responses import Response

        health = importlib.import_module("app.core.health")
        mid = importlib.import_module("app.core.middlewares")
        rar = importlib.import_module("app.services.registry_auto_rollback")

        locs = tuple(loc for loc, _ in self.PAIRS)
        before = {loc: self._counter_value(loc) for loc in locs}

        # ① 健康监控刷新失败：get_health_snapshot 必炸 + 间隔压到 0
        probe_calls = {"n": 0}

        async def _boom_snapshot(*_a, **_k):  # noqa: ANN002, ANN202
            probe_calls["n"] += 1
            raise RuntimeError("probe: health snapshot boom")

        monkeypatch.setattr(health, "get_health_snapshot", _boom_snapshot)
        monkeypatch.setattr(health, "HEALTH_MONITOR_INTERVAL_SECONDS", 0)
        task = asyncio.create_task(health._health_monitor_loop(None, "redis://probe"))
        for _ in range(200):
            await asyncio.sleep(0.01)
            if self._counter_value(locs[0]) > before[locs[0]]:
                break
        assert probe_calls["n"] >= 1, "get_health_snapshot 未被调用（假绿）"
        assert self._counter_value(locs[0]) >= before[locs[0]] + 1, (
            "健康监控刷新失败未计数（假接线）"
        )
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

        # ② HTTP 指标记录失败：inc 必炸 + 假计数器必须被真的调用过
        inc_calls = {"n": 0}

        class _BoomCounter:
            def inc(self, *_a, **_k):  # noqa: ANN002, ANN003, ANN201
                inc_calls["n"] += 1
                raise RuntimeError("probe: metrics inc boom")

        monkeypatch.setattr(mid, "http_requests_total", _BoomCounter())
        req = Request(
            {
                "type": "http",
                "http_version": "1.1",
                "method": "GET",
                "path": "/probe-b17",
                "raw_path": b"/probe-b17",
                "query_string": b"",
                "headers": [],
            }
        )

        async def _call_next(_request):  # noqa: ANN001, ANN201
            return Response(status_code=200)

        resp = await mid.metrics_middleware(req, _call_next)
        assert resp.status_code == 200, "中间件未把正常响应交还调用方（形态失真）"
        assert inc_calls["n"] >= 1, "http_requests_total.inc 未被调用（假绿）"
        assert self._counter_value(locs[1]) == before[locs[1]] + 1, (
            "HTTP 指标记录失败未计数（假接线）"
        )

        # ③ 自动回退检查失败：check_auto_rollback 必炸 + settings 间隔压到 0
        check_calls = {"n": 0}

        def _boom_check():  # noqa: ANN202
            check_calls["n"] += 1
            raise RuntimeError("probe: auto-rollback check boom")

        monkeypatch.setattr(rar, "check_auto_rollback", _boom_check)
        monkeypatch.setattr(
            rar,
            "settings",
            SimpleNamespace(registry_auto_rollback_enabled=True, registry_auto_rollback_interval=0),
        )
        task2 = asyncio.create_task(rar._rollback_loop())
        for _ in range(200):
            await asyncio.sleep(0.01)
            if self._counter_value(locs[2]) > before[locs[2]]:
                break
        assert check_calls["n"] >= 1, "check_auto_rollback 未被调用（假绿）"
        assert self._counter_value(locs[2]) >= before[locs[2]] + 1, (
            "自动回退检查失败未计数（假接线）"
        )
        task2.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task2

    @staticmethod
    def _func_source(rel: str, funcname: str) -> str:
        tree = ast.parse((BE / rel).read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == funcname:
                seg = ast.get_source_segment((BE / rel).read_text(encoding="utf-8-sig"), node)
                assert seg is not None, f"{rel}::{funcname} 取不到源码片段"
                return seg
        raise AssertionError(f"{rel} 找不到函数 {funcname}（锚点漂移 = 闸门失效）")

    def _assert_declined(self, rel: str, funcname: str, anchor: str, reason: str):
        """反向钉：该函数体不得接线，且必须仍含锚点行为（否则裁定前提漂移）。"""
        seg = self._func_source(rel, funcname)
        assert "record_silent_degradation" not in seg, (
            f"{rel}::{funcname} 已接线 —— 「{reason}」裁定须重审"
        )
        assert anchor in seg, f"{rel}::{funcname} 行为锚点消失（{anchor!r}），闸门失效"

    def test_declined_no_distortion_batch17(self):
        """12 处不接线裁定的反向钉（逐一锚定行为 + 断言未接线）。"""
        # 性能降级无失真：缓存读/写失败 → 结果正确，仅断点续跑失效
        self._assert_declined(
            "ml/hyperparameter_tuning.py", "_load_tuning_cache", "starting fresh",
            "缓存读失败无结果失真（性能降级）",
        )
        self._assert_declined(
            "ml/hyperparameter_tuning.py", "_append_tuning_cache", "Failed to persist tuning cache",
            "缓存写失败无结果失真（性能降级）",
        )
        # V 型显式失败：success=False + error_message
        self._assert_declined(
            "services/pdf_report_service.py", "generate_pdf", "success=False",
            "PDF 生成失败显式上报（V 型）",
        )
        self._assert_declined(
            "services/pdf_report_service.py", "generate_pdf_stream", "success=False",
            "PDF 流式生成失败显式上报（V 型）",
        )
        # 降级值形态可辨："unknown" 前缀 + 已有 warning
        self._assert_declined(
            "core/instance.py", "get_instance_id", '"unknown"',
            "实例标识降级值形态可辨",
        )
        # V 型：返回 False → 上层 retry + FAILURE 事件
        self._assert_declined(
            "tasks/observability.py", "_flush_lock_stats_impl", "return False",
            "flush 失败显式返回 False 交由上层重试",
        )
        # F 型保守 fallback：解析失败回退路径，路径不存在时后续加载可见报错
        self._assert_declined(
            "ml/model_loader.py", "_resolve_artifacts_dir", "fallback to default",
            "工件目录解析 fallback（失败后续可见）",
        )
        self._assert_declined(
            "ml/scaler.py", "__getattr__", "_LEGACY_ARTIFACTS_DIR",
            "scaler 工件路径 fallback（失败后续可见）",
        )
        # 可辨信号：degenerate 计数随返回值暴露
        self._assert_declined(
            "ml/model_validation.py", "_bootstrap_auc_ci_with_count", "degenerate_samples += 1",
            "bootstrap 退化样本计数随返回值暴露",
        )
        # C 型清理路径低价值：连接已置空不重用，quit 失败仅残留到超时
        self._assert_declined(
            "services/email_service.py", "_close_thread_smtp", "SMTP quit() 失败",
            "SMTP 连接清理失败低价值（C 型）",
        )
        # 无失真：旧版 jieba 无 setLogLevel，仅日志级别差异
        self._assert_declined(
            "core/text_tokenizer.py", "_get_jieba", "pass",
            "jieba setLogLevel 缺失仅影响日志级别",
        )
        # 重复层：底层 event_bus.publish 已接线（Batch16 反向钉覆盖底层）
        self._assert_declined(
            "services/review_service.py", "create_review_task", "review.submitted",
            "EventBus 发布失败底层已接线（防御性重复层）",
        )

class TestP235Round13Batch18Wiring:
    """第十三轮第十八批：#35 X 桶 3 处接线（金丝雀检查洗白 / 训练任务 Redis
    列表回退 / 训练任务 Redis 更新失败）+ 13 处不接线裁定。

    三处接线的共同形状：**失败把「未检查/不完整/只写一半」洗成了正常形态**：

    - `services.auto_rollback_service.check_failed`：`check_all_canaries`
      单 canary 的检查/回滚整体失败 → `check_result` 被置为
      `should_rollback=False + reason="check_error"`；两个调用方
      （scheduler beat 与 fallback monitor）都只按 `should_rollback`
      分支走 **debug 级**日志——「无需回滚」的假象下这次检查根本没跑成，
      超阈值金丝雀静默无人回滚（与已接线的 `rollback_savepoint_failed`
      同族：那个是「结果在说回滚了但其实没有」，这个是「结果在说不用回滚
      但其实没检查」）。
    - `services.model_predict.training_jobs.redis_list_fallback`：
      `list_training_jobs` 读 Redis 失败 → 回退进程内内存表，残缺子集经
      `status.py` 的 `ok({"jobs": ...})` 直接包进成功响应返给前端——
      Redis 里可能仍在运行的任务整体消失，调用方拿到的就是「完整列表」形态。
    - `services.model_predict.training_jobs.redis_update_failed`：
      `update_job` 内存表已改而 Redis 持久化失败 → 双写不一致；函数无
      返回值，调用方无从得知这次状态变更只落了一半，Redis 恢复后读到旧状态。

    本批**不接线** 13 处裁定见 P2_13「一之十九」，代表类型：
    auto_rollback_service 5 条（`_bump_lock_counter` 专用计数器全覆盖的 M 型，
    其中 `get_check_heartbeat_age` 返回 None 时调用方有专门接管分支）、
    notifier 2 条（_dispatch 的 success=False+error_msg 随 results 返回 +
    alert_channel_failed 审计；_write_channel_log 的 C 型审计写失败）、
    am_sync 2 条（pull_silences 返回 None 显式失败 + am_sync_failed 审计；
    _write_sync_log C 型）、silences.create_silence 的 AM sync 异常
    （第四批注释明示：am_sync 内部已写 am_sync_failed，不重复计数）、
    training_jobs.get_training_job（storage_degraded=True + message 变更
    的显式降级标记）、event_bus._consume_loop 2 条（handler_errors 专用
    计数器 + stop 日志汇总；loop 级为 queue.get() 异常的防御性不可达路径）。
    """

    PAIRS = (
        ("services.auto_rollback_service.check_failed", "services/auto_rollback_service.py"),
        ("services.model_predict.training_jobs.redis_list_fallback", "services/model_predict/training_jobs.py"),
        ("services.model_predict.training_jobs.redis_update_failed", "services/model_predict/training_jobs.py"),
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

    async def test_runtime_paths_increment(self, monkeypatch):
        """行为：三条可驱动的路径各触发一次 → 对应计数器各 +1。

        每条都带防假绿断言（检查确被调用且结果被洗白 / 内存表长度与返回一致 /
        内存写确已生效），避免「计数来自别处」的假绿。
        """
        import importlib
        from types import SimpleNamespace

        ars = importlib.import_module("app.services.auto_rollback_service")
        tj = importlib.import_module("app.services.model_predict.training_jobs")

        locs = tuple(loc for loc, _ in self.PAIRS)
        before = {loc: self._counter_value(loc) for loc in locs}

        # ① 金丝雀检查失败被洗白：check_canary_health 必炸 + 假 db/锁/心跳
        check_calls = {"n": 0}

        async def _boom_health(*_a, **_k):  # noqa: ANN002, ANN202
            check_calls["n"] += 1
            raise RuntimeError("probe: canary health boom")

        async def _always_lock(*_a, **_k):  # noqa: ANN002, ANN202
            return True

        async def _noop_heartbeat(*_a, **_k):  # noqa: ANN002, ANN202
            return True

        monkeypatch.setattr(ars.AutoRollbackService, "check_canary_health", _boom_health)
        monkeypatch.setattr(ars, "try_acquire_check_lock", _always_lock)
        monkeypatch.setattr(ars, "publish_check_heartbeat", _noop_heartbeat)

        class _FakeSavepoint:
            async def __aenter__(self):  # noqa: ANN201
                return self

            async def __aexit__(self, *_a):  # noqa: ANN002, ANN201
                return False

        class _FakeResult:
            def __init__(self, items):  # noqa: ANN001
                self._items = items

            def scalars(self):  # noqa: ANN201
                return self

            def all(self):  # noqa: ANN201
                return self._items

        class _FakeDB:
            async def execute(self, *_a, **_k):  # noqa: ANN002, ANN202
                return _FakeResult([SimpleNamespace(id=7)])

            def begin_nested(self):  # noqa: ANN201
                return _FakeSavepoint()

        results = await ars.auto_rollback_service.check_all_canaries(
            _FakeDB(), source="probe-b18"
        )
        assert check_calls["n"] >= 1, "check_canary_health 未被调用（假绿）"
        assert len(results) == 1 and results[0].should_rollback is False, (
            "结果未被洗成 should_rollback=False（防假绿：走的不是洗白路径）"
        )
        assert results[0].reason == "check_error", "reason 不是 check_error（锚点漂移）"
        assert self._counter_value(locs[0]) >= before[locs[0]] + 1, (
            "金丝雀检查失败未计数（假接线）"
        )

        # ② 训练任务 Redis 列表回退：list_jobs_from_redis 必炸 + 内存表有货
        def _boom_redis_list():  # noqa: ANN202
            raise RuntimeError("probe: redis list boom")

        monkeypatch.setattr("app.tasks.model_training.list_jobs_from_redis", _boom_redis_list)
        with tj.TRAINING_JOBS_LOCK:
            tj.TRAINING_JOBS["probe-b18"] = {"job_id": "probe-b18", "status": "running"}
        try:
            jobs = tj.list_training_jobs()
        finally:
            with tj.TRAINING_JOBS_LOCK:
                tj.TRAINING_JOBS.pop("probe-b18", None)
        assert any(j.get("job_id") == "probe-b18" for j in jobs), (
            "内存表任务未出现在返回里（假绿：走的不是回退路径）"
        )
        assert self._counter_value(locs[1]) >= before[locs[1]] + 1, (
            "Redis 列表回退未计数（假接线）"
        )

        # ③ 训练任务 Redis 更新失败：update_job_in_redis 必炸 + 内存写已生效
        def _boom_redis_update(*_a, **_k):  # noqa: ANN002, ANN202
            raise RuntimeError("probe: redis update boom")

        monkeypatch.setattr("app.tasks.model_training.update_job_in_redis", _boom_redis_update)
        with tj.TRAINING_JOBS_LOCK:
            tj.TRAINING_JOBS["probe-b18b"] = {"job_id": "probe-b18b", "status": "queued"}
        try:
            tj.update_job("probe-b18b", status="done")
            with tj.TRAINING_JOBS_LOCK:
                mem_status = tj.TRAINING_JOBS["probe-b18b"]["status"]
        finally:
            with tj.TRAINING_JOBS_LOCK:
                tj.TRAINING_JOBS.pop("probe-b18b", None)
        assert mem_status == "done", "内存表未更新（假绿：走的不是双写不一致路径）"
        assert self._counter_value(locs[2]) >= before[locs[2]] + 1, (
            "Redis 更新失败未计数（假接线）"
        )

    @staticmethod
    def _func_source(rel: str, funcname: str) -> str:
        src = (BE / rel).read_text(encoding="utf-8-sig")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == funcname:
                seg = ast.get_source_segment(src, node)
                assert seg is not None, f"{rel}::{funcname} 取不到源码片段"
                return seg
        raise AssertionError(f"{rel} 找不到函数 {funcname}（锚点漂移 = 闸门失效）")

    def _assert_declined(self, rel: str, funcname: str, anchor: str, reason: str):
        """反向钉：该函数体不得接线，且必须仍含锚点行为（否则裁定前提漂移）。"""
        seg = self._func_source(rel, funcname)
        assert "record_silent_degradation" not in seg, (
            f"{rel}::{funcname} 已接线 —— 「{reason}」裁定须重审"
        )
        assert anchor in seg, f"{rel}::{funcname} 行为锚点消失（{anchor!r}），闸门失效"

    def test_declined_no_distortion_batch18(self):
        """13 处不接线裁定的反向钉（逐一锚定行为 + 断言未接线）。"""
        # M 型：Redis 客户端获取失败 → 调用方全部处理 None + _bump_lock_counter
        self._assert_declined(
            "services/auto_rollback_service.py", "_redis_client_or_none",
            "获取 redis 客户端失败", "锁/心跳辅助的 M 型专用计数器",
        )
        # M 型：锁获取异常 → _bump_lock_counter + 注释明示的降级执行
        self._assert_declined(
            "services/auto_rollback_service.py", "try_acquire_check_lock",
            '_bump_lock_counter("unavailable")', "锁降级执行已有专用计数器（M 型）",
        )
        # M 型：心跳写失败 → _bump_lock_counter + return False
        self._assert_declined(
            "services/auto_rollback_service.py", "publish_check_heartbeat",
            "写入心跳失败", "心跳写失败已有专用计数器（M 型）",
        )
        # M 型：心跳读失败/解析失败 → _bump_lock_counter + return None
        self._assert_declined(
            "services/auto_rollback_service.py", "get_check_heartbeat_age",
            "读取心跳失败", "心跳读失败已有专用计数器（M 型）",
        )
        # V 型：单通道未捕获异常 → success=False + error_msg 随 results 返回
        self._assert_declined(
            "monitoring/notifier.py", "_dispatch",
            "未捕获异常", "通道发送失败显式上报（V 型）",
        )
        # C 型：通道审计写失败不影响通知结果
        self._assert_declined(
            "monitoring/notifier.py", "_write_channel_log",
            "写 OperationLog 失败", "通道审计写失败低价值（C 型）",
        )
        # C 型：AM 同步审计写失败不影响主流程
        self._assert_declined(
            "monitoring/am_sync.py", "_write_sync_log",
            "写 OperationLog 失败", "AM 同步审计写失败低价值（C 型）",
        )
        # V 型：pull 失败返回 None + am_sync_failed 审计
        self._assert_declined(
            "monitoring/am_sync.py", "pull_silences",
            "pull exception", "AM 拉取失败显式返回 None（V 型）",
        )
        # V 型：存储不可用时 not_found 带 storage_degraded + message 变更
        self._assert_declined(
            "services/model_predict/training_jobs.py", "get_training_job",
            "storage_degraded", "存储降级有显式标记（V 型）",
        )
        # M 型：handler 失败有 handler_errors 专用计数器
        self._assert_declined(
            "core/event_bus.py", "_consume_loop",
            "handler_errors += 1", "事件 handler 失败已有专用计数器（M 型）",
        )

    def test_declined_silences_am_sync_exception_not_wired(self):
        """silences.create_silence：AM sync 异常不接线（am_sync 内部已写审计），
        但同函数的补偿失败路径 am_rollback_failed 必须仍在（第四批已接线）。

        两个 except 在同函数内裁决相反，必须分别钉，防止「整个函数不接线」
        的粗粒度断言把已接线路径一起误钉为未接。
        """
        src = (BE / "api/v1/silences.py").read_text(encoding="utf-8-sig")
        tree = ast.parse(src)
        seg = None
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "create_silence":
                seg = ast.get_source_segment(src, node)
                break
        assert seg is not None, "create_silence 取不到源码片段"
        wired = seg.count("record_silent_degradation")
        assert wired == 1, (
            f"create_silence 接线点数量 {wired}，期望 1（am_rollback_failed）；"
            "数量变化意味着第四批补偿路径裁定须重审"
        )
        assert "api.silences.create.am_rollback_failed" in seg, (
            "补偿失败接线消失 —— 孤儿静默（漏预警方向）将无计数"
        )
        assert "AM sync exception" in seg, "AM sync 异常行为锚点消失，闸门失效"
        # AM sync 那个 except 不得接线：用 AST 定位含该日志的 handler
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            body_src = ast.get_source_segment(src, node) or ""
            if "AM sync exception" not in body_src:
                continue
            assert "record_silent_degradation" not in body_src, (
                "AM sync 异常分支已接线 —— 「重复层不接线」裁定须重审"
            )
            break
        else:
            raise AssertionError("未找到含 AM sync exception 的 except（锚点漂移）")

class TestP235Round13Batch19Declined:
    """第十三轮第十九批：#35 X 桶**纯裁定批**（0 接线，W=95 / X=120 不变）。

    对 scheduler(7) + model_engine/loading(4) + config(2) 共 13 条 X 候选
    逐条代码实证后全部裁定**不接线**，判据分四类：

    - **S 型（自报失败通道自身失败）**：`scheduler` 的 Sentry
      `capture_message` / `capture_exception` 3 处（L401/L510/L1102）——
      主通道已在：`_daily_risk_scan_impl` / `_stale_warning_reminder_impl`
      的滞留汇总都先记了 **error 级**日志（AUDIT-P0-2 / P0-FIX-2026-10-11），
      `_cleanup_experiment_artifacts_impl` 的保护集解析失败更是先记 error
      再 `raise RuntimeError` 显式中止（celery 任务失败可见）。Sentry 只是
      叠加的第二上报通道，它自己失败记 debug 不构成静默降级。
    - **C 型（清理路径跳过/失败）**：`_cleanup_uploads_dir_impl` 2 处
      （L994 单文件 unlink 失败 skip / L1001 空目录 rmdir 失败 pass）与
      `_cleanup_experiment_artifacts_impl` 2 处（L1054 stat 失败跳过该目录 /
      L1170 rmtree 失败 warning）——清理任务的失败形状是「少删一些」，
      磁盘缓慢增长而非数据/安全失真，且 warning/debug 级日志已在；
      这些任务还跑在 celery worker（跨进程，无 PROMETHEUS_MULTIPROC_DIR，
      按第十五批口径计数不可达）。
    - **V 型（显式失败信号）**：`loading._get_expected_hash` 侧车不可解析
      返回 `(None, "unreadable_sidecar:...")`——AUDIT-2026-10-08 (P0-6)
      专门把「侧车不存在/不可解析/畸形」拆成可区分来源，调用方
      `_verify_file_hash` 按 source 分级处置，形态可辨。
    - **设计内/低价值/dev-only**：`loading._load_model` 的 BERT 无本地
      缓存回退 Hub 下载是注释明示的正常双路径（有缓存零网络、无缓存触网，
      两侧都成功加载，无失真）；`loading._patch_simple_imputer` 补丁失败
      只记 debug，但旧模型 pickle 缺 `_fill_dtype` 会在后续 transform 时
      **可见地**抛 AttributeError，不属静默；`config.apply_env_defaults`
      的 PII key 文件读/写失败 2 处——仅 dev 环境路径（生产缺失密钥由模块级
      检查拦截），且都伴随 `warnings.warn` 显式提示。

    裁定明细（13 条，file:line → 类型）：
    scheduler.py L401/L510/L1102 → S 型；scheduler.py L994/L1001/L1054/
    L1170 → C 型；loading.py L82 → V 型；loading.py L429/L596/L712 →
    M 型/设计内/低价值（详见各钉）；config.py L359/L372 → dev-only 显式警告。
    """

    DECLINED_FUNC_LEVEL = (
        # (文件, 函数, 行为锚点, 裁定理由)
        ("tasks/scheduler_risk.py", "_daily_risk_scan_impl", "Sentry capture_message 调用失败",
         "滞留汇总已记 error 日志，Sentry 为叠加层（S 型）"),
        ("tasks/scheduler_warning.py", "_stale_warning_reminder_impl", "Sentry capture_message 调用失败",
         "滞留已留 OperationLog + error 日志，Sentry 为叠加层（S 型）"),
        ("tasks/scheduler_cleanup.py", "_cleanup_uploads_dir_impl", "skip file",
         "清理跳过/失败只损失磁盘回收（C 型，celery 跨进程）"),
        ("tasks/scheduler_cleanup.py", "_cleanup_experiment_artifacts_impl", "中止本次产物清理以避免误删",
         "保护集解析失败已 raise 显式中止；清理跳过为 C 型"),
        ("core/model_engine/loading.py", "_get_expected_hash", "无法解析侧车校验文件",
         "侧车状态以 tuple 来源显式返回（V 型，P0-6 修复）"),
        ("core/model_engine/loading.py", "_patch_simple_imputer", "SimpleImputer _fill_dtype patch failed",
         "补丁失败后续 transform 可见 AttributeError，不静默"),
        ("core/config.py", "apply_env_defaults", "Failed to read PII key file",
         "dev-only 路径 + warnings.warn 显式提示"),
    )

    # except 块级精细钉：同函数内存在**其他**已接线路径，函数级断言会假红，
    # 必须 AST 定位目标 handler（与 Batch18 silences 同款教训）。
    DECLINED_HANDLER_LEVEL = (
        ("core/model_engine/loading.py", "_load_adapter", '_incr_model_fallback("v1.24_adapter", "load_failed")',
         "适配器加载失败有 _incr_model_fallback 专用计数器（M 型）",
         'core.model_engine.loading.adapter.pkl_fallback'),
        ("core/model_engine/loading.py", "_load_model", "无本地缓存，回退 Hub 下载",
         "BERT 无缓存回退 Hub 是设计内双路径，两侧都成功加载",
         'core.model_engine.loading.keras_compat_load_failed'),
    )

    @staticmethod
    def _read(rel: str) -> str:
        return (BE / rel).read_text(encoding="utf-8-sig")

    def test_declined_func_level_not_wired(self):
        """函数级反向钉：7 个函数体不得接线，且行为锚点必须在。"""
        for rel, funcname, anchor, reason in self.DECLINED_FUNC_LEVEL:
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

    def test_declined_handler_level_not_wired(self):
        """except 块级反向钉：目标 handler 不得接线；同函数的其他已接线路径
        （witness location）必须仍在——两侧同时钉，防粗粒度误判。"""
        for rel, funcname, anchor, reason, witness in self.DECLINED_HANDLER_LEVEL:
            src = self._read(rel)
            tree = ast.parse(src)
            func_seg = None
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == funcname:
                    func_seg = ast.get_source_segment(src, node)
                    break
            assert func_seg is not None, f"{rel} 找不到函数 {funcname}"
            assert witness in func_seg, (
                f"{rel}::{funcname} 的见证接线 {witness} 消失 —— "
                "精细钉的前提（同函数其他路径已接线）失效"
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

    def test_doc_registered_batch19(self):
        """文档登记：P2_13「一之二十」节含 13 条裁定关键标识；P2_11 附录
        含第十九批条目与三个文件名（两文档各管一侧，防止读错文档假红）。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "## 一之二十、" in doc13, (
            "P2_13 缺少第十九批（一之二十）**节标题**（结构断言：正文提及不算）"
        )
        for token in (
            "scheduler.py", "loading.py", "config.py",
            "_daily_risk_scan_impl", "_stale_warning_reminder_impl",
            "_cleanup_uploads_dir_impl", "_cleanup_experiment_artifacts_impl",
            "_get_expected_hash", "_load_adapter", "_load_model",
            "_patch_simple_imputer", "apply_env_defaults",
            "S 型", "C 型",
        ):
            assert token in doc13, f"P2_13 第十九批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第十九批" in doc11, "P2_11 附录缺少第十九批条目"
        for token in ("scheduler", "model_engine/loading", "config"):
            assert token in doc11, f"P2_11 附录第十九批条目缺少文件名: {token}"
        # 纯裁定批账实一致：桶计数钉不变（W=95 / X=120）
        counts_doc = "W=95 / X=120" in doc13 or "W 95" in doc13
        assert counts_doc, "第十九批为纯裁定批，累计状态应维持 W=95 / X=120"
