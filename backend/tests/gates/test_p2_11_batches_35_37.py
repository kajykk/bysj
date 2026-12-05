"""P2.3.x 第十一轮闸门（自 test_p2_11_round11.py 按主题拆出，W2-1b，2026-12-02）。

本文件是 tests/test_p2_11_round11.py 拆分产物之一；拆分约定与守门见 docs/GATES_CONVENTION.md。
原文件头部的反假闸门设计说明见 test_p2_11_core.py 的 docstring。
"""

from __future__ import annotations

import ast
import importlib.util
import pathlib

# 拆分后位于 tests/gates/, 目录深度 +1: 原 parents[2] -> parents[3]
REPO = pathlib.Path(__file__).resolve().parents[3]
BEPKG = REPO / "backend"
DOCS = REPO / "docs"
AUDIT = DOCS / "P2_11_ROUND11_AUDIT.md"

_LOCATOR_PATH = BEPKG / "tests" / "tools" / "p2_11_handler_locator.py"
_spec = importlib.util.spec_from_file_location("_p2_11_handler_locator_35_37", _LOCATOR_PATH)
assert _spec is not None and _spec.loader is not None
_locator = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_locator)
_locate_except_handler = _locator.locate_except_handler


def _locate_candidate(rel: str, line: int, fn_name: str | None, candidates, anchors):
    peers = [
        old_line
        for candidate_rel, old_line, candidate_fn, _bucket in candidates
        if candidate_rel == rel and candidate_fn == fn_name
    ]
    return _locate_except_handler(
        BEPKG / rel,
        line,
        fn_name,
        peer_lines=peers,
        anchors=anchors.get((rel, line), ()),
    )


class TestP235Round13Batch35Declined:
    """第三十五批：8 个文件 8 条候选 —— **全部裁定不接线，本批 0 接线**。
    （ROUND_19 M14 后其中 1 条 handler 被重构消除，现存候选 7 条，见下。）

    挑簇口径（本批**第三次换信号**）：
    - 第三十三批「basename 零记载」：第三十四批初耗尽，**反向失效**（短名被
      文档别处同名串命中 ⇒ 假负）。
    - 第三十四批「函数名级零记载」：本批实测**彻底退化** —— 25 个候选函数名
      在三份审计文档全文命中数**全为 0**（文档只按 location 登记、不按函数名
      登记）⇒ 该信号已无区分力。
    - 本批改用**结构信号**：候选文件是否从未出现在任何 location 登记表的
      「| `a.b.c` | `path/x.py` |」行里（登记表共收录 22 个文件），
      再减去第二十至三十四批已处理簇 + 逐簇人工核对。命中 8 文件 8 条。

    裁定（存在性核查见 `verify_p2_35_batch35_candidates.py`，MISSING=0 /
    FUNC-DRIFT=0；运行时证据见 `probe_p2_35_batch35_runtime.py`，E1~E8 全成立）：
      - `api/v1/observability/__init__.py:228` `cached_or_compute` —— 分类器判 S，
        人工按**同形性不成立**不接：降级态返回 0 键 `{}`，而任何正常态（含
        「真实空数据」）都是固定 6 键结构化字典 ⇒ **键集合可分辨**。
        这是第三十四批 `_parse_detail_json`（`{}` == `{}` ⇒ 接）的**反面对照**。
      - `core/metrics.py:871` `track_model_inference` —— **S + V**：被保护的两个
        计数器就定义在 `metrics.py` 本模块内（同源）；且业务异常**照常向上抛**
        （实测 `ValueError` 传播）⇒ 失败态对调用方可见。
      - `ml/canary_controller.py:235` `_log_comparison` —— **死代码**：
        `CanaryController(` 在生产代码中**零实例化**，`_log_comparison` 唯一
        调用点只在本文件内。
      - `monitoring/escalation.py:59` `_observe_escalation_latency` —— **S**：
        可观测设施自身，且 `record_silent_degradation` 同走 `app.core.metrics`
        ⇒ 实测阻断后计数 0→0（同源失效）。
      - `services/observability_service.py:135` `_flush_loop` —— **死代码产物**：
        唯一产物 `_flushed_buffer` 的消费者 `consume_flushed_logs` 在生产中
        **零调用点**，已按 RES-P1-004 登记为有意保留的死缓冲区 ⇒ 循环故障
        不影响任何生产可见行为。
      - `services/risk_service.py:138` `_schedule_warning_and_intervention` ——
        **P 型不可达**（外层 except 被内层全捕获挡住，第二十八批同型第二次实锤）：
        ① 唯一调用方 `assess_structured` 是 `async def` 且含 await ⇒
        `ensure_future` 不抛；② `fire_forget_metrics` 模块级**无 app 依赖**
        ⇒ import 不抛；③ `register_task` → `record_scheduled` 自身内层
        `except Exception` 全捕获。实测阻断 metrics 后仍不抛。
      - `services/risk_service_warning.py:136` `_check_warning_trigger` ——
        **P 型不可达**：`event_bus.publish` 自身内层 `except asyncio.QueueFull`
        全捕获，且**已在第一批接线** `core.event_bus.publish` ⇒ 唯一真实
        失败路径既不外抛、也已被观测。
        **ROUND_19 M14 更新（2026-10-21）**：该 handler 已**不存在** ——
        事件发布改为事务提交后经 `app/core/pending_events.py` 的
        `after_commit` 钩子发出（服务层只登记、不再自带 try/except）。
        同形防御层随之搬到 `pending_events._publish_after_commit`，其
        QueueFull 现实路径仍由 `event_bus.publish_sync` 内层捕获并接线，
        外层仅剩"可观测设施自身故障"的兜底（logger.warning + exc_info），
        按 S 型登记于 ROUND_19 审计文档；本批候选随之改为 7 条。
      - `tasks/anomaly_detection.py:140` `_detect_impl` —— **P 型**：跑在
        `celery_worker` **独立容器**（`docker-compose.yml`），`/metrics` 由
        backend 容器暴露，且全仓无 `PROMETHEUS_MULTIPROC_DIR` /
        `MultiProcessCollector` ⇒ 接线计数恒 0（第十五批 `celery_app` 同族）。

    桶计数：本批 0 接线 ⇒ W=100 / X=118 / 总数 334 **全部不变**。
    """

    OBS_REL = "app/api/v1/observability/__init__.py"
    METRICS_REL = "app/core/metrics.py"
    CANARY_REL = "app/ml/canary_controller.py"
    ESC_REL = "app/monitoring/escalation.py"
    OBSVC_REL = "app/services/observability_service.py"
    RISK_REL = "app/services/risk_service.py"
    RISKW_REL = "app/services/risk_service_warning.py"
    ANOM_REL = "app/tasks/anomaly_detection.py"

    # (文件, 行号, 所属函数, 本批人工裁定)
    # ROUND_19 M14（2026-10-21）：原第 8 条 (RISKW_REL, 136, ...) 的 handler
    # 已随"提交后再发布"重构消失（发布搬至 pending_events.after_commit），
    # 故本批候选由 8 条改为 7 条；新位置的同形防御层按 S 型登记在
    # ROUND_19 审计文档，不占本批名额。
    CANDIDATES = [
        (OBS_REL, 228, "cached_or_compute", "X-键可分辨"),
        (METRICS_REL, 871, "track_model_inference", "S-同源/V"),
        (CANARY_REL, 235, "_log_comparison", "DEAD"),
        (ESC_REL, 59, "_observe_escalation_latency", "S-同源"),
        (OBSVC_REL, 135, "_flush_loop", "DEAD"),
        (RISK_REL, 185, "_schedule_warning_and_intervention", "P-内层全捕获"),
        (ANOM_REL, 140, "_detect_impl", "P-跨进程"),
    ]

    ANCHORS = {
        (OBS_REL, 228): "waiter fallback to stale cache",
        (METRICS_REL, 871): "model_inference metrics inc failed",
        (OBSVC_REL, 135): "flush loop error",
        (ANOM_REL, 140): "failed to inc metric",
    }

    def _handler(self, rel: str, line: int, fn_name: str | None):
        return _locate_candidate(rel, line, fn_name, self.CANDIDATES, self.ANCHORS)

    # 三个 compute 端点共用的结构化响应键（E1 的判定基准）
    TREND_KEYS = (
        "total_fired",
        "total_acked",
        "total_pending",
        "response_time",
        "by_severity",
        "ack_rate",
    )

    # 死代码 / 同源 的登记与交付物锚点
    RES_P1_004 = "RES-P1-004"
    EVENT_BUS_WIRING = "core.event_bus.publish"

    # ---- 辅助 ----------------------------------------------------------

    @staticmethod
    def _read(rel: str) -> str:
        return (BEPKG / rel).read_text(encoding="utf-8-sig")

    @staticmethod
    def _parse(rel: str) -> ast.AST:
        return ast.parse((BEPKG / rel).read_text(encoding="utf-8-sig"))

    def _walk_app(self):
        for p in (BEPKG / "app").rglob("*.py"):
            yield p

    # ---- 存在性 / 反向钉 -------------------------------------------------

    def test_candidates_present_and_enclosing_func(self):
        """7 条候选全部在位且所属函数未漂移（M14 移除 1 条，原 8 条）。"""
        for rel, line, fn_name, _verdict in self.CANDIDATES:
            handler = self._handler(rel, line, fn_name)
            assert fn_name is not None, f"{rel}:{line} 缺少函数语义锚点"
            assert handler.type is not None, f"{rel}:{line} 裸 except"

    def test_no_wiring_in_any_batch35_handler(self):
        """反向钉：本批 8 条 handler 内**一律不得**出现 `record_silent_degradation`。

        本批 0 接线是裁定结论，不是遗漏 —— 若有人日后在其中某条里接线，
        本断言会红，提示该条必须先推翻本批的裁定理由。
        """
        for rel, line, fn_name, _verdict in self.CANDIDATES:
            src = self._read(rel)
            handler = self._handler(rel, line, fn_name)
            seg = ast.get_source_segment(src, handler) or ""
            assert "record_silent_degradation" not in seg, (
                f"{rel}:{line} ({fn_name}) 出现了接线 —— 本批裁定该条不接，"
                "若改判必须先推翻裁定理由并更新本节"
            )

    def test_bucket_counts_unchanged_by_this_batch(self):
        """本批 0 接线 ⇒ 桶计数必须维持 W=100 / X=118 / 总数 334。

        （直接复用棘轮里的期望值，避免两处漂移。）
        """
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "W=100 / X=118" in doc13, "第三十四批登记的桶计数不见了"

    # ---- E1 -------------------------------------------------------------

    def test_runtime_e1_singleflight_degraded_shape_is_distinguishable(self, monkeypatch):
        """E1：降级态 0 键 vs 正常态 6 键 ⇒ 键集合可分辨 ⇒ 不满足同形性。

        对照组（真实空数据）必须同样是 6 键 —— 否则本断言失去区分力
        （第二十九批 M3 假绿教训）。
        """
        import asyncio
        import importlib
        import time as _time
        from datetime import datetime, timedelta, timezone

        obs = importlib.import_module("app.api.v1.observability")
        query = importlib.import_module("app.services.observability.query")

        class _EmptyResult:
            def all(self) -> list:
                return []

            def scalars(self):
                return self

        class _EmptySession:
            async def execute(self, stmt):
                return _EmptyResult()

        now = datetime.now(timezone.utc)
        start = now - timedelta(hours=1)

        empty = asyncio.run(query._compute_response_time(_EmptySession(), start, now, None))
        fired_at = now - timedelta(seconds=3)
        full = query._build_response_time_stats([(fired_at, "fp1", "P1")], {"fp1": now})

        for shape in (empty, full):
            assert set(shape) == set(self.TREND_KEYS), f"响应键集合漂移：{sorted(shape)}"

        async def _no_cache(key):
            return None

        async def _no_set(key, data, ttl=None):
            return None

        monkeypatch.setattr(obs, "cache_get", _no_cache, raising=True)
        monkeypatch.setattr(obs, "cache_set", _no_set, raising=True)

        saved = dict(obs._inflight_futures)

        async def _drive():
            key = obs.make_cache_key("observability.response-time", {"probe": "b35"})
            loop = asyncio.get_running_loop()
            fut = loop.create_future()
            fut.set_exception(RuntimeError("leader compute blew up"))
            # created_at 必须取当前单调时钟，否则会被入口的
            # `_cleanup_inflight_futures()` 清掉 ⇒ 探针失真
            obs._inflight_futures[key] = (fut, _time.monotonic())
            try:
                return await obs.cached_or_compute(
                    endpoint="observability.response-time",
                    params={"probe": "b35"},
                    compute_fn=lambda: asyncio.sleep(0, result=({}, False)),
                    ttl=60,
                )
            finally:
                obs._inflight_futures.pop(key, None)

        try:
            data, cached = asyncio.run(_drive())
        finally:
            obs._inflight_futures.clear()
            obs._inflight_futures.update(saved)

        assert data == {}, f"降级态应为 0 键空字典，实际 {data}"
        assert cached is False, "降级态 cached 应为 False"
        assert set(data) != set(self.TREND_KEYS), (
            "降级态与空数据键集合相同 ⇒ 不可分辨 ⇒ 同形性成立，本批裁定需推翻"
        )

    # ---- E2 / E3 死代码 ---------------------------------------------------

    def test_runtime_e2_canary_controller_never_instantiated(self):
        """E2：`CanaryController` 在生产代码中零实例化 ⇒ `_log_comparison` 不可达。"""
        instantiations: list[str] = []
        log_callers: list[tuple[str, str | None, int]] = []
        for p in self._walk_app():
            rel = p.relative_to(BEPKG).as_posix()
            tree = ast.parse(p.read_text(encoding="utf-8-sig"))
            parents: dict[ast.AST, ast.AST] = {}
            for parent in ast.walk(tree):
                for child in ast.iter_child_nodes(parent):
                    parents[child] = parent

            def _fn_name(node: ast.AST) -> str | None:
                current = node
                while current in parents:
                    current = parents[current]
                    if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        return current.name
                return None

            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if node.func.id == "CanaryController":
                        instantiations.append(f"{rel}:{node.lineno}")
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    if node.func.attr == "_log_comparison":
                        log_callers.append((rel, _fn_name(node), node.lineno))
        assert not instantiations, (
            f"CanaryController 被实例化了 ⇒ 死代码裁定需重估：{instantiations}"
        )
        assert [(rel, fn) for rel, fn, _line in log_callers] == [
            (self.CANARY_REL, "predict")
        ], f"_log_comparison 唯一调用点应在 CanaryController.predict：{log_callers}"

    def test_runtime_e3_flush_buffer_has_no_production_consumer(self):
        """E3：`_flushed_buffer` 的唯一消费者在生产中零调用（RES-P1-004 死缓冲区）。"""
        consumers: list[str] = []
        for p in self._walk_app():
            rel = p.relative_to(BEPKG).as_posix()
            tree = ast.parse(p.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    if node.func.attr == "consume_flushed_logs":
                        consumers.append(f"{rel}:{node.lineno}")
        assert not consumers, f"出现了生产消费者 ⇒ 裁定需重估：{consumers}"
        reg = (REPO / "docs" / "RETENTION_REGISTRY.md").read_text(encoding="utf-8")
        assert self.RES_P1_004 in reg, "RES-P1-004 登记消失 ⇒ 死缓冲区定性需重估"

    # ---- E4 / E5 外层不可达 -----------------------------------------------

    def test_runtime_e4_risk_schedule_outer_except_unreachable(self):
        """E4：三条进入路径全被挡住 ⇒ 外层 except 运行期不可达（P 型）。"""
        import asyncio
        import importlib
        import sys

        ffm = importlib.import_module("app.core.fire_forget_metrics")

        # ① 被 import 的模块模块级无 app 依赖
        tree = ast.parse(
            (BEPKG / "app/core/fire_forget_metrics.py").read_text(encoding="utf-8-sig")
        )
        app_imports = [
            ast.unparse(n)
            for n in tree.body
            if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("app")
        ]
        assert not app_imports, f"模块级引入 app 依赖 ⇒ import 可达：{app_imports}"

        # ② 唯一调用方是 async def
        rsa = ast.parse(
            (BEPKG / "app/services/risk_service_assessment.py").read_text(
                encoding="utf-8-sig"
            )
        )
        callers = []
        for node in ast.walk(rsa):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "_schedule_warning_and_intervention"
            ):
                callers.append(node)
        assert len(callers) == 1, (
            f"_schedule_warning_and_intervention 调用点应恰好 1 处，实际 {len(callers)}"
        )
        enclosing = None
        for node in ast.walk(rsa):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                node.lineno <= callers[0].lineno <= (node.end_lineno or node.lineno)
            ):
                if enclosing is None or node.lineno > enclosing.lineno:
                    enclosing = node
        assert (
            enclosing is not None
            and enclosing.name == "assess_structured"
            and isinstance(enclosing, ast.AsyncFunctionDef)
        ), "唯一调用方应仍是 assess_structured 内的 async 路径，否则 ensure_future 可达性需重估"

        # ③ 运行时：阻断 metrics 后 register_task 仍不抛
        class _Blocker:
            def find_spec(self, fullname, path=None, target=None):
                if fullname == "app.core.metrics":
                    raise ImportError("metrics unavailable (simulated)")
                return None

        saved = {
            k: v
            for k, v in sys.modules.items()
            if k == "app.core.metrics" or k.startswith("app.core.metrics.")
        }
        blocker = _Blocker()
        for k in saved:
            del sys.modules[k]
        sys.meta_path.insert(0, blocker)
        try:
            try:
                importlib.import_module("app.core.metrics")
            except ImportError:
                pass
            else:
                raise AssertionError("阻断未生效 ⇒ E4 是假证据")

            async def _drive() -> None:
                async def _noop() -> None:
                    return None

                task = asyncio.ensure_future(_noop())
                ffm.register_task(task, "probe")
                await task

            asyncio.run(_drive())
        finally:
            sys.meta_path.remove(blocker)
            sys.modules.update(saved)

    def test_runtime_e5_event_publish_outer_except_unreachable(self):
        """E5：`publish_sync` 内层已捕获 QueueFull 并已接线 ⇒ 外层 P 型不可达。

        ROUND_19 M14 更新：`publish` 的 body 抽成 `publish_sync` 后，
        QueueFull 捕获随之下沉；外层（`pending_events._publish_after_commit`）
        仍被该内层挡住队列满这条唯一现实路径。
        """
        import asyncio
        import importlib

        bus_mod = importlib.import_module("app.core.event_bus")

        src = (BEPKG / "app/core/event_bus.py").read_text(encoding="utf-8-sig")
        assert f'record_silent_degradation("{self.EVENT_BUS_WIRING}")' in src, (
            f"第一批的 EventBus 队列满接线 {self.EVENT_BUS_WIRING} 消失 ⇒ 裁定需重估"
        )
        tree = ast.parse(src)
        inner = False
        for fn in ast.walk(tree):
            if (
                isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
                and fn.name in ("publish", "publish_sync")
            ):
                for node in ast.walk(fn):
                    if isinstance(node, ast.ExceptHandler) and node.type is not None:
                        if ast.unparse(node.type) == "asyncio.QueueFull":
                            inner = True
        assert inner, "publish/publish_sync 内的 QueueFull 捕获消失 ⇒ 外层变为可达"

        async def _drive() -> None:
            small = bus_mod.EventBus(max_queue_size=1)
            small._ensure_queue().put_nowait({"type": "filler", "data": {}})

            async def _handler(data):
                return None

            small.subscribe("probe.evt", _handler)
            await small.publish("probe.evt", {"probe": 1})  # 队列满，但不应抛

        asyncio.run(_drive())

    # ---- E6 跨进程 -------------------------------------------------------

    def test_runtime_e6_anomaly_task_runs_in_separate_container(self):
        """E6：Celery worker 独立容器 + 无多进程收集器 ⇒ 计数恒 0。"""
        compose = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
        assert "celery_worker:" in compose, "compose 无独立 worker ⇒ 裁定需重估"
        assert "celery -A app.core.celery_app worker" in compose, "worker 命令变了"

        beat = ast.parse(
            (BEPKG / "app/core/celery_app.py").read_text(encoding="utf-8-sig")
        )
        scheduled = any(
            isinstance(node, ast.Constant)
            and node.value == "app.tasks.anomaly_detection.detect_anomaly_access_task"
            for node in ast.walk(beat)
        )
        assert scheduled, "beat 不再调度该任务 ⇒ 需重估"

        leaks: list[str] = []
        for p in self._walk_app():
            try:
                t = p.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeDecodeError):
                continue
            if "PROMETHEUS_MULTIPROC_DIR" in t or "MultiProcessCollector" in t:
                leaks.append(p.relative_to(BEPKG).as_posix())
        for extra in (REPO / "infra", REPO / "docker-compose.yml"):
            cands = [extra] if extra.is_file() else (
                [q for pat in ("*.yml", "*.yaml") for q in extra.rglob(pat)]
                if extra.exists()
                else []
            )
            for q in cands:
                try:
                    t = q.read_text(encoding="utf-8-sig")
                except (OSError, UnicodeDecodeError):
                    continue
                if "PROMETHEUS_MULTIPROC_DIR" in t or "MultiProcessCollector" in t:
                    leaks.append(q.as_posix())
        assert not leaks, f"存在多进程收集器 ⇒ 计数可跨进程 ⇒ P 型裁定需重估：{leaks}"

    # ---- E7 / E8 同源 ------------------------------------------------------

    def test_runtime_e7_metrics_failures_are_homologous(self):
        """E7：阻断 metrics 后 escalation 静默、接线设施计数 0→0（同源失效）。"""
        import importlib
        import sys

        metrics = importlib.import_module("app.core.metrics")
        esc = importlib.import_module("app.monitoring.escalation")
        deg = importlib.import_module("app.core.degradation")
        counter = metrics.silent_degradation_total
        probe_loc = "probe.batch35.homologous"

        def _read() -> float:
            for labels, value in counter.collect():
                if labels.get("location") == probe_loc:
                    return float(value)
            return 0.0

        dsrc = (BEPKG / "app/core/degradation.py").read_text(encoding="utf-8-sig")
        assert "from app.core.metrics import" in dsrc, "degradation 不再依赖 metrics"
        esrc = self._read(self.ESC_REL)
        assert "from app.core import metrics" in esrc, "escalation 不再依赖 metrics"

        class _Blocker:
            def find_spec(self, fullname, path=None, target=None):
                if fullname == "app.core.metrics":
                    raise ImportError("metrics unavailable (simulated)")
                return None

        saved = {
            k: v
            for k, v in sys.modules.items()
            if k == "app.core.metrics" or k.startswith("app.core.metrics.")
        }
        blocker = _Blocker()
        for k in saved:
            del sys.modules[k]
        sys.meta_path.insert(0, blocker)
        try:
            try:
                importlib.import_module("app.core.metrics")
            except ImportError:
                pass
            else:
                raise AssertionError("阻断未生效 ⇒ E7 是假证据")
            esc._observe_escalation_latency(0.0, "ok")
            deg.record_silent_degradation(probe_loc)
        finally:
            sys.meta_path.remove(blocker)
            sys.modules.update(saved)

        assert _read() == 0.0, "同源失效不成立 ⇒ 裁定需重估"

    def test_runtime_e8_track_model_inference_business_exception_propagates(
        self, monkeypatch
    ):
        """E8：指标失败被吞但业务异常**照常外抛**（V 型）；且与被保护计数器同模块。"""
        import importlib

        metrics = importlib.import_module("app.core.metrics")

        monkeypatch.setattr(
            metrics.model_inference_total,
            "inc",
            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("counter exploded")),
            raising=True,
        )
        raised = None
        try:
            with metrics.track_model_inference("probe"):
                raise ValueError("business failure")
        except ValueError as exc:
            raised = exc
        assert isinstance(raised, ValueError), (
            f"业务异常未传播 ⇒ V 型定性需重估：{raised!r}"
        )

        msrc = (BEPKG / self.METRICS_REL).read_text(encoding="utf-8-sig")
        for name in ("model_inference_total", "model_inference_duration_seconds"):
            assert f"{name} =" in msrc, f"{name} 不在 metrics.py 内 ⇒ 同源判据需重估"

        # 结构钉：业务异常在 `except` 里被 `raise` 转发出去
        tree = ast.parse(msrc)
        forwarded = False
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if fn.name != "track_model_inference":
                    continue
                for node in ast.walk(fn):
                    if isinstance(node, ast.ExceptHandler):
                        if any(isinstance(s, ast.Raise) for s in node.body):
                            forwarded = True
        assert forwarded, "track_model_inference 不再转发异常 ⇒ V 型定性需重估"

    # ---- 文档 -------------------------------------------------------------

    def test_document_registration(self):
        """文档登记：P2_13「一之三十六」节 + P2_11 附录第三十五批条目。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "## 一之三十六、" in doc13, "P2_13 缺少「一之三十六」节标题"
        for token in (
            "api/v1/observability/__init__.py",
            "core/metrics.py",
            "ml/canary_controller.py",
            "monitoring/escalation.py",
            "services/observability_service.py",
            "services/risk_service.py",
            "services/risk_service_warning.py",
            "tasks/anomaly_detection.py",
            "0 接线",
            "W=100 / X=118",
        ):
            assert token in doc13, f"P2_13 第三十五批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第三十五批" in doc11, "P2_11 附录缺少第三十五批条目"

class TestP235Round13Batch36Wiring:
    """第三十六批：15 个文件 18 条 —— 2 条接线 + 16 条不接。

    挑簇口径（第三十五批起第四代信号：location 登记表零收录，本批沿用）：
    排除集 = 三份审计文档的 location 登记表行 + 全部批章节登记的候选路径
    （**允许 `path.py:行号` 形式**——第三十五批起的裁定表用带行号登记，
    挑簇时实测抓到「不剥行号会漏排已处理文件」的坑并修复正则）+ scan
    已接线候选。命中 15 文件 18 条，逐簇人工核对后 2 接 16 不接。

    接线 1：`core/text_m2_bert_predictor.py:162` `predict` 推理失败
      → return None。判据：① 同形性——成功返回 dict / 失败返回 None，
      调用方 `shadow_mode_service._shadow_predict` L98-99
      `if m2_result is None: return` 不记统计，该样本从一致率统计中静默
      消失，`get_stats` 消费方与「未采样到」不可分辨；② 范式互锁——
      第十六批已接线的 `services.shadow_mode.compare_failed` 是同链
      同语义（单次对拍样本静默丢失，影子期切换决策依据出现无痕缺口）；
      ③ 不同源——predict 失败（torch/scaler/classifier）与
      `app.core.metrics` 无关；④ 可达性为**条件结论**——唯一调用链
      `fire_shadow_predict` 受 `settings.shadow_mode_text_enabled`
      （默认 False，部署零覆盖）闸门，开启时可达（与第十六批两处
      shadow_mode 接线同构，本批在文档补记该共同前提）。

    接线 2：`core/log_sanitizer.py:451` `SanitizingFilter.filter`
      脱敏失败。判据：① 可达性**实测**——`exc_info` 是异常实例（非
      tuple）时 L443 `len(record.exc_info)` 抛 TypeError ⇒ 本行触发；
      本仓 5 处 `exc_info=<实例>` 用法（含 `pii_crypto` PII 解密失败）
      都会走到；② 同形性——`filter` 永远返回 True（docstring 明示
      「总是返回 True (不丢弃任何记录, 仅修改内容)」），logging 框架
      无从分辨；③ 信号弱——仅 debug 级（生产默认级别不可见）；
      ④ 不同源——脱敏器与 `app.core.metrics` 无关。

    不接 16 条（逐条硬判据见 P2_13「一之三十七」节）：
      instance.py:25 V（warning+exc_info，降级值语义明确，无业务后果）/
      model_registry.py:562 V（warning，有意设计「不应阻断推理」）/
      startup_status.py:118 S 同源（被保护计数器就在 app.core.metrics，
      实测阻断后接线设施同样失效）/
      text_tokenizer.py:37 F（jieba 版本兼容，无业务后果）/
      hyperparameter_tuning.py:38 V+D（warning；返回 [] ⇒ 重算而非
      假数据进输出，不满足第三十四批假数据判据）/
      hyperparameter_tuning.py:51 V（warning；写失败仅损失缓存）/
      model_loader.py:46 V（warning+exc_info；fallback 路径后续失败显式）/
      model_validation.py:135 V（返回值第 4 元素 degenerate_samples
      显式暴露 + 汇总 warning）/
      scaler.py:47 P（try 体只有 import+调用，被调
      `_resolve_artifacts_dir` 内层 `except Exception` 全捕获 ⇒ 外层
      唯一可达路径是 import 失败，第二十八批形态第三次实锤）/
      auth_service.py:277 V/F（warning+exc_info；上层显式抛
      「当前密码错误」，fail-closed 有意设计 P1-E）/
      auth_service.py:436 C/V（SEC-FIX P2-4 有意设计：refresh 无效时
      降级为撤销全部会话，更保守；warning）/
      experiment_evaluator.py:126 V（logger.exception + 结果带
      "error" 字段显式可分辨）/
      experiment_metrics.py:43 V（`auc_reliable=False` 显式标记，
      L-Svc-3 修复自述「避免误导调用方」）/
      pdf_report_service.py:295/450 V（logger.exception +
      success=False + error_message 显式）/
      tasks/observability.py:79 V+R（rollback+error；task 层
      `return {"success": False}` 显式；docstring 明示 R 型自愈）

    桶计数：W 100→102、X 118→117、S 35→34，总数 334 不变。
    """

    PRED_REL = "app/core/text_m2_bert_predictor.py"
    LS_REL = "app/core/log_sanitizer.py"

    # (文件, 行号, 所属函数, 裁定桶)
    CANDIDATES = [
        ("app/core/instance.py", 25, "get_instance_id", "V"),
        ("app/core/model_registry.py", 562, "resolve_model_path", "V"),
        ("app/core/startup_status.py", 118, "record", "S"),  # ROUND_39 +18（哨兵/文档串）
        (PRED_REL, 162, "predict", "W"),
        ("app/core/text_tokenizer.py", 37, "_get_jieba", "F"),
        ("app/ml/hyperparameter_tuning.py", 38, "_load_tuning_cache", "V"),
        ("app/ml/hyperparameter_tuning.py", 51, "_append_tuning_cache", "V"),
        ("app/ml/model_loader.py", 46, "_resolve_artifacts_dir", "V"),
        ("app/ml/model_validation.py", 135, "_bootstrap_auc_ci_with_count", "V"),
        ("app/ml/scaler.py", 47, "__getattr__", "P"),
        ("app/services/auth_service.py", 348, "change_password", "V"),  # fe5b117 +39；登录回显 email +2 行
        ("app/services/auth_service.py", 687, "logout", "V"),  # fe5b117 +188；登录回显 email +2 行
        ("app/services/experiment_evaluator.py", 126, "compare", "V"),
        ("app/services/experiment_metrics.py", 43, "metrics", "V"),
        (LS_REL, 451, "filter", "W"),
        ("app/services/pdf_report_service.py", 362, "generate_pdf", "V"),
        ("app/services/pdf_report_service.py", 521, "generate_pdf_stream", "V"),
        ("app/tasks/observability.py", 79, "_flush_lock_stats_impl", "V"),
    ]

    ANCHORS = {
        (LS_REL, 451): "log sanitizer failed",
        ("app/ml/model_validation.py", 135): (
            "degenerate_samples += 1",
            "continue",
        ),
    }

    def _handler(self, rel: str, line: int, fn_name: str | None):
        return _locate_candidate(rel, line, fn_name, self.CANDIDATES, self.ANCHORS)

    # 两个 W 项：本批接线
    WIRED_LINES = {(PRED_REL, 162), (LS_REL, 451)}

    LOCATION_PRED = "core.text_m2_bert_predictor.predict_failed"
    LOCATION_LS = "core.log_sanitizer.filter_failed"
    # 第十六批同链互锁锚点（单次对拍样本静默丢失，同语义已接线）
    SIBLING = "services.shadow_mode.compare_failed"
    # `exc_info=<实例>` 用法所在文件（log_sanitizer 接线可达性的事实基础）
    EXC_INFO_USAGE_FILES = (
        "app/core/celery_app.py",
        "app/ml/hyperparameter_tuning.py",
        "app/core/exceptions.py",
        "app/core/pii_crypto.py",
        "app/services/risk_service.py",
    )

    # ---- 辅助 ----------------------------------------------------------

    # ---- 存在性 / 反向钉 ------------------------------------------------

    def test_candidates_present_and_enclosing_func(self):
        """18 条候选全部在位且所属函数未漂移。"""
        for rel, line, fn_name, _bucket in self.CANDIDATES:
            handler = self._handler(rel, line, fn_name)
            assert fn_name is not None, f"{rel}:{line} 缺少函数语义锚点"
            assert handler.type is not None, f"{rel}:{line} 裸 except"

    def test_wiring_only_at_the_two_batch36_handlers(self):
        """块级反向钉：接线只允许出现在本批这两个 handler 内。

        其余 16 条（V/S/F/P）接线即假设施、重复计数或自相矛盾。
        """
        for rel, line, fn_name, _bucket in self.CANDIDATES:
            src = (BEPKG / rel).read_text(encoding="utf-8")
            handler = self._handler(rel, line, fn_name)
            seg = ast.get_source_segment(src, handler) or ""
            has = "record_silent_degradation" in seg
            if (rel, line) in self.WIRED_LINES:
                assert has, f"{rel}:{line} ({fn_name}) 接线消失"
            else:
                assert not has, (
                    f"{rel}:{line} ({fn_name}) 出现了接线 —— "
                    "V/S/F/P 路径接线即假设施或重复计数，裁定需重估"
                )

    def test_location_literals_pinned(self):
        """两个 location 字面量带引号完整匹配（第二十六批 `_typo` 教训）。"""
        src_pred = (BEPKG / self.PRED_REL).read_text(encoding="utf-8")
        assert f'"{self.LOCATION_PRED}"' in src_pred, (
            f"`{self.LOCATION_PRED}` 接线 location 消失或被改写"
        )
        src_ls = (BEPKG / self.LS_REL).read_text(encoding="utf-8")
        assert f'"{self.LOCATION_LS}"' in src_ls, (
            f"`{self.LOCATION_LS}` 接线 location 消失或被改写"
        )

    def test_sibling_interlock_compare_failed_still_wired(self):
        """同族互锁：第十六批 `services.shadow_mode.compare_failed` 仍在。

        它与本批 `predict` 失败接线是同链同语义（单次对拍样本静默丢失）。
        """
        src = (BEPKG / "app/services/shadow_mode_service.py").read_text(
            encoding="utf-8"
        )
        assert f'"{self.SIBLING}"' in src, f"同族互锁锚点 {self.SIBLING} 消失"

    # ---- 结构钉（裁定前提）----------------------------------------------

    def test_exc_info_instance_usages_exist(self):
        """log_sanitizer 接线可达性的事实基础：本仓确有 `exc_info=<实例>` 用法。

        若这些用法全部消失，「exc_info 是异常实例 ⇒ len() TypeError」路径
        失去现实触发源，接线判据需重估（对称于第二十一批 scaler）。
        """
        for rel in self.EXC_INFO_USAGE_FILES:
            src = (BEPKG / rel).read_text(encoding="utf-8")
            tree = ast.parse(src)
            ok = False
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                for kw in node.keywords:
                    # Name / Attribute / BoolOp（`exc.__cause__ or exc` 形态）
                    if kw.arg == "exc_info" and isinstance(
                        kw.value,
                        (ast.Name, ast.Attribute, ast.BoolOp),
                    ):
                        ok = True
            assert ok, f"{rel} 不再有 exc_info=<实例> 用法 ⇒ 可达性前提消失"

    def test_scaler_outer_except_is_defensive(self):
        """scaler.py:47 P 型结构钉：try 体只有 import+调用且被调函数内层全捕获。

        这是「外层唯一可达路径是 import 失败」判据的源码形态。若被调函数
        的内层 `except Exception` 被移除，P 型裁定必须重估。
        """
        src = (BEPKG / "app/ml/scaler.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        module_getattr = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "__getattr__"
        )
        tries = [node for node in ast.walk(module_getattr) if isinstance(node, ast.Try)]
        assert len(tries) == 1, f"__getattr__ 内 try 块数量变为 {len(tries)}，需重新核对"
        try_body = tries[0].body
        kinds = [type(s).__name__ for s in try_body]
        assert kinds == ["ImportFrom", "Assign"], (
            f"scaler.py try 体形态变为 {kinds} ⇒ P 型裁定需重估"
        )
        ml_src = (BEPKG / "app/ml/model_loader.py").read_text(encoding="utf-8")
        ml_tree = ast.parse(ml_src)
        callee_has_catch = False
        for node in ast.walk(ml_tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_resolve_artifacts_dir":
                callee_has_catch = any(
                    isinstance(s, ast.Try)
                    and any(
                        h.type is not None
                        and getattr(h.type, "id", "") == "Exception"
                        for h in s.handlers
                    )
                    for s in node.body
                )
        assert callee_has_catch, (
            "_resolve_artifacts_dir 的内层全捕获消失 ⇒ 外层 except 变为可达，"
            "P 型裁定需重估"
        )

    # ---- 运行时证据 ------------------------------------------------------

    def test_runtime_e1_predict_failure_increments(self):
        """E1：predict 失败 → return None 且接线计数 +1。"""
        import asyncio
        import importlib

        from app.core.metrics import silent_degradation_total

        mod = importlib.import_module("app.core.text_m2_bert_predictor")

        class _Boom:
            def __call__(self, *a, **k):
                raise RuntimeError("tokenizer boom")

        def loc_count() -> int:
            return sum(
                v
                for labels, v in silent_degradation_total.collect()
                if labels.get("location") == self.LOCATION_PRED
            )

        p = mod.TextM2BertPredictor()
        p._initialized = True
        p._tokenizer = _Boom()
        p._device = "cpu"
        p._threshold = 0.5
        before = loc_count()
        out = asyncio.run(p.predict("测试文本"))
        assert out is None, f"失败路径应返回 None，实际 {out!r}"
        assert loc_count() == before + 1, (
            f"接线计数未 +1：{before}→{loc_count()}"
        )

    def test_runtime_e2_predict_success_does_not_increment(self):
        """E2 防假绿：predict 成功返回完整 dict 且计数不涨。"""
        import asyncio
        import importlib

        from app.core.metrics import silent_degradation_total

        mod = importlib.import_module("app.core.text_m2_bert_predictor")

        class _FakeTensor:
            def to(self, device):
                return self

            def cpu(self):
                return self

            def numpy(self):
                return [[0.1, 0.2, 0.3]]

        class _FakeHS:
            def __getitem__(self, idx):
                return _FakeTensor()

        class _FakeOut:
            last_hidden_state = _FakeHS()

        class _Tok:
            def __call__(self, *a, **k):
                return {"input_ids": _FakeTensor()}

        class _Bert:
            def __call__(self, **k):
                return _FakeOut()

        class _Scaler:
            def transform(self, x):
                return [[0.1, 0.2, 0.3]]

        class _Clf:
            def predict_proba(self, x):
                return [[0.2, 0.8]]

        def loc_count() -> int:
            return sum(
                v
                for labels, v in silent_degradation_total.collect()
                if labels.get("location") == self.LOCATION_PRED
            )

        p = mod.TextM2BertPredictor()
        p._initialized = True
        p._tokenizer = _Tok()
        p._bert_model = _Bert()
        p._scaler = _Scaler()
        p._classifier = _Clf()
        p._device = "cpu"
        p._threshold = 0.5
        before = loc_count()
        out = asyncio.run(p.predict("正常文本"))
        assert isinstance(out, dict) and out["prediction"] == 1, (
            f"成功路径应返回完整 dict，实际 {out!r}"
        )
        assert loc_count() == before, f"成功路径计数不得涨：{before}→{loc_count()}"

    def test_runtime_e3_log_sanitizer_exc_info_instance_increments(self):
        """E3：exc_info=异常实例 → filter 仍 True 且接线计数 +1；对照组不涨。"""
        import importlib
        import logging

        from app.core.metrics import silent_degradation_total

        ls = importlib.import_module("app.core.log_sanitizer")

        def loc_count() -> int:
            return sum(
                v
                for labels, v in silent_degradation_total.collect()
                if labels.get("location") == self.LOCATION_LS
            )

        def make(msg, args=None, exc_info=None):
            return logging.LogRecord(
                name="t",
                level=logging.INFO,
                pathname="x.py",
                lineno=1,
                msg=msg,
                args=args,
                exc_info=exc_info,
            )

        f = ls.SanitizingFilter()
        # (a) 触发：exc_info 是异常实例（非 tuple）
        try:
            raise ValueError("boom password=secret")
        except ValueError as e:
            exc_obj = e
        before = loc_count()
        out = f.filter(make("failed", (), exc_obj))
        assert out is True, "filter 必须仍返回 True（不丢弃记录）"
        assert loc_count() == before + 1, (
            f"exc_info=实例路径接线计数未 +1：{before}→{loc_count()}"
        )
        # (b) 对照组①：合法 tuple（logger.exception 形态）不触发
        try:
            raise ValueError("boom password=secret")
        except ValueError as e:
            tup = (type(e), e, e.__traceback__)
        before2 = loc_count()
        f.filter(make("failed", (), tup))
        assert loc_count() == before2, (
            f"合法 tuple 不得触发：{before2}→{loc_count()}"
        )
        # (c) 对照组②：无 exc_info 的正常 record 不触发
        before3 = loc_count()
        f.filter(make("login ok password=%s", ("secret",)))
        assert loc_count() == before3, (
            f"正常 record 不得触发：{before3}→{loc_count()}"
        )

    # ---- 桶计数 / 文档登记 ----------------------------------------------

    def test_bucket_counts_updated_by_this_batch(self):
        """本批 2 接线 ⇒ W=102 / X=117 / S=34，总数 334 不变。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "W=102 / X=117" in doc13, "P2_13 第三十六批登记的桶计数不见了"
        assert "S 35→34" in doc13, "P2_13 第三十六批登记的 S 桶变化不见了"

    def test_document_registration(self):
        """P2_13「一之三十七」节 + P2_11 附录第三十六批条目均在。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        for token in (
            "## 一之三十七、",
            self.LOCATION_PRED,
            self.LOCATION_LS,
            "W=102 / X=117",
        ):
            assert token in doc13, f"P2_13 第三十六批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第三十六批" in doc11, "P2_11 附录缺少第三十六批条目"

class TestP235Round13Batch37Wiring:
    """第三十七批：12 个文件 15 条 —— 1 条接线 + 14 条不接。

    挑簇口径（第五代信号：条目级终局扫描 + 人工逐簇分离）：
    第三十七批挑簇沿用第四代信号（location 登记表零收录）⇒ 候选 0 个
    （文件级信号耗尽，排除文件 83 个）。**信号耗尽 ≠ 审计完成**，转条目级：
    `final_sweep_p2_35_round13.py` 对 scan 全量 334 候选逐条查五种登记
    形态 ⇒ 93 条查不到（31 文件）。本批人工逐簇核对：78 条确认已裁残留
    （历批登记格式多达六七种，文本匹配不可能穷尽 ⇒ 分离靠人工），
    **15 条真新库存**即本批工作面。

    接线 1：`services/model_predict/fusion.py:232` `_log_canary_event`
      （229→232：人群范围披露接线新增 1 行 import + 2 行 attach）
      canary 事件落库失败。判据：① 同形性——推理响应正常返回，事件缺失
      无痕；`auto_rollback_service.check_canary_rollback` 的
      fallback_rate 分子/分母同时缺样本 ⇒ 低估 ⇒ 超阈值金丝雀的回滚被
      静默抑制（安全侧），`RollbackCheckResult.metrics` 只报计数、
      无「数据可能不完整」标记；② 数据源唯一性（实测）——本函数是生产中
      **唯一真正落库**的 INFERENCE/FALLBACK 写入方：observability_service
      也构造这两类事件但只进内存 `_pending_logs`，唯一落库出口
      `flush_to_db` 生产零调用；③ 可达性——DB 写在每次 canary 推理上
      发生，连接失败/约束违反应有尽有；④ 不同源——保护的是 DB 写，
      与 `app.core.metrics` 无关。

    不接 14 条（逐条硬判据见 P2_13「一之三十八」节）：
      celery_app.py:254 S（主 DLQ error 日志+exc_info 已在 L239-247，
      except 只包 `celery_task_failures_total.inc` 指标自增）/
      canary_fallback_monitor.py:232 K（停机取消标准清理，与第二十二批
      health L375 同型）/
      canary_fallback_monitor.py:234 C（停机清理，任务已终止，
      warning+exc_info，单例照旧重置）/
      event_bus.py:149 K（同上；141→149 为 M14/ROUND_19 抽出 publish_sync
      后的行号平移，handler 本身未动）/
      observability_service.py:121 K（同上，且 stop 仍执行 final flush）/
      cache.py:241/247 C（停机 aclose 失败，warning，单例照旧重置）/
      kill_switch.py:119 V（调用方 `_degrade` 显式写 degraded=True +
      source="unavailable"，fail-closed 由 P1-7 设计）/
      main.py:448 V（启动 warning + 影响点上传端点显式失败）/
      reports.py:355 P（`notify_task_progress`→ws `send_to_user` 两条
      内层路径 L175/L203 均已接线，外层防御性重复层）/
      reports.py:403 V（status=failed+error 入 job_store + notify）/
      validation.py:254 D（单条 created_at 畸形只跳过自己，第三十二批
      user_data_service 同型）/
      validation.py:478 V（status=failed+error 入 job_store + error 日志）/
      model_predict/inference.py:154 P（包裹调用生产不可抛：单例获取/
      纯内存 dict 更新/唯一现实异常 create_task RuntimeError 已被内层
      捕获且第十批接线 ⇒ 外层运行期不可达；2026-11-02 人群范围披露
      新增 4 行 import 致 150→154）

    桶计数：W 102→103、X 117→116，总数 334 不变。
    """

    FUSION_REL = "app/services/model_predict/fusion.py"
    LOCATION = "services.model_predict.fusion.canary_event_log_failed"

    # (文件, 行号, 所属函数, 裁定桶)
    CANDIDATES = [
        ("app/core/celery_app.py", 254, "on_task_failure", "S"),
        ("app/services/canary_fallback_monitor.py", 232, "stop_canary_fallback_monitor", "K"),
        ("app/services/canary_fallback_monitor.py", 234, "stop_canary_fallback_monitor", "C"),
        ("app/core/event_bus.py", 149, "stop", "K"),  # M14 前为 141（publish_sync 抽出致平移）
        ("app/services/observability_service.py", 121, "stop", "K"),
        ("app/core/cache.py", 241, "close_redis_client", "C"),
        ("app/core/cache.py", 247, "close_redis_client", "C"),
        ("app/core/kill_switch.py", 119, "_get_redis", "V"),
        ("app/main.py", 448, None, "V"),  # 模块级 upload_dir 创建（warning_email 注册 +4 行）
        ("app/api/v1/reports.py", 355, "_notify", "P"),
        ("app/api/v1/reports.py", 403, "_execute_pdf_generation", "V"),
        ("app/api/v1/validation.py", 254, "_cleanup_memory_expired", "D"),
        ("app/api/v1/validation.py", 481, "_execute_validation", "V"),
        ("app/services/model_predict/inference.py", 154, "_fire_shadow_check", "P"),
        (FUSION_REL, 232, "_log_canary_event", "W"),  # 旧行号仅作候选稳定标识
    ]

    ANCHORS = {
        ("app/services/canary_fallback_monitor.py", 232): "asyncio.CancelledError",
        ("app/services/canary_fallback_monitor.py", 234): "error during stop",
        ("app/core/cache.py", 241): "redis client aclose failed",
        ("app/core/cache.py", 247): "redis pubsub client aclose failed",
        ("app/main.py", 448): "upload_dir.creation.failed",
    }

    def _handler(self, rel: str, line: int, fn_name: str | None):
        return _locate_candidate(rel, line, fn_name, self.CANDIDATES, self.ANCHORS)

    WIRED_LINES = {(FUSION_REL, 232)}

    # ---- 辅助 ----------------------------------------------------------

    # ---- 存在性 / 反向钉 ------------------------------------------------

    def test_candidates_present_and_enclosing_func(self):
        """15 条候选全部在位；旧行号仅作 ID，main.py 候选为模块级。"""
        for rel, line, fn_name, _bucket in self.CANDIDATES:
            handler = self._handler(rel, line, fn_name)
            if fn_name is None:
                assert rel == "app/main.py", f"{rel}:{line} 的模块级锚点未登记"
            assert handler.type is not None, f"{rel}:{line} 裸 except"

    def test_wiring_only_at_the_batch37_handler(self):
        """块级反向钉：接线只允许出现在 fusion:232 这一个 handler 内。"""
        for rel, line, fn_name, _bucket in self.CANDIDATES:
            src = (BEPKG / rel).read_text(encoding="utf-8")
            handler = self._handler(rel, line, fn_name)
            seg = ast.get_source_segment(src, handler) or ""
            has = "record_silent_degradation" in seg
            if (rel, line) in self.WIRED_LINES:
                assert has, f"{rel}:{line} ({fn_name}) 接线消失"
            else:
                assert not has, (
                    f"{rel}:{line} ({fn_name}) 出现了接线 —— "
                    "S/K/C/V/P/D 路径接线即假设施、重复计数或防御层，裁定需重估"
                )

    def test_location_literal_pinned(self):
        """location 字面量带引号完整匹配（第二十六批 `_typo` 教训）。"""
        src = (BEPKG / self.FUSION_REL).read_text(encoding="utf-8")
        assert f'"{self.LOCATION}"' in src, (
            f"`{self.LOCATION}` 接线 location 消失或被改写"
        )

    # ---- 结构钉（裁定前提）----------------------------------------------

    def test_fusion_is_the_sole_db_writer(self):
        """fusion 是生产中唯一真正落库的 INFERENCE/FALLBACK 写入方。

        observability_service 也构造这两类 MonitoringLog，但只 append 进
        内存 `_pending_logs`；其唯一落库出口 `flush_to_db` 必须**生产零
        调用**（仅测试覆盖）。若该前提消失（flush_to_db 被生产调用），
        落库方不再唯一 ⇒ 接线判据的数据源唯一性需重估。
        """
        app_root = BEPKG / "app"
        direct: set[str] = set()
        memory_only: set[str] = set()
        flush_callers = 0
        for p in sorted(app_root.rglob("*.py")):
            if "__pycache__" in p.parts:
                continue
            try:
                tree = ast.parse(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            rel = str(p.relative_to(BEPKG)).replace("\\", "/")
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                fn_src = ast.unparse(fn)
                if "MonitoringLog(" not in fn_src:
                    continue
                if "INFERENCE" not in fn_src and "FALLBACK" not in fn_src:
                    continue
                if "AsyncSessionLocal" in fn_src or "db.commit()" in fn_src:
                    direct.add(rel)
                elif "_pending_logs.append" in fn_src:
                    memory_only.add(rel)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "flush_to_db"
                ):
                    flush_callers += 1
        assert direct == {self.FUSION_REL}, (
            f"直接落库写入方变为 {sorted(direct)} ⇒ 数据源唯一性前提消失"
        )
        assert memory_only == {"app/services/observability_service.py"}, (
            f"仅内存构造方变为 {sorted(memory_only)}"
        )
        assert flush_callers == 0, (
            f"flush_to_db 出现 {flush_callers} 个生产调用点 ⇒ "
            "observability_service 的事件开始落库，唯一性前提需重估"
        )

    def test_rollback_consumer_reads_those_events(self):
        """回滚判据消费方仍在：check_canary_rollback 按 INFERENCE/FALLBACK 计数。"""
        src = (BEPKG / "app/services/auto_rollback_service.py").read_text(
            encoding="utf-8"
        )
        assert "MonitoringEventType.FALLBACK" in src, "FALLBACK 计数消失"
        assert "MonitoringEventType.INFERENCE" in src, "INFERENCE 计数消失"
        assert "fallback_rate" in src, "fallback_rate 判据消失"

    def test_reports_notify_inner_paths_wired(self):
        """reports `_notify` P 型结构钉：ws 两条内层路径已接线。"""
        tree = ast.parse(
            (BEPKG / "app/core/ws.py").read_text(encoding="utf-8")
        )
        wired_funcs: set[str] = set()
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if "record_silent_degradation" in ast.unparse(fn):
                    wired_funcs.add(fn.name)
        assert {"_local_send_to_user", "_publish_to_redis"} <= wired_funcs, (
            "ws.py 内层接线消失 ⇒ reports._notify 的 P 型裁定需重估"
        )

    def test_fire_shadow_check_defensive_shape(self):
        """inference `_fire_shadow_check` P 型结构钉：包裹调用生产不可抛。"""
        tree = ast.parse(
            (BEPKG / "app/services/shadow_comparison_service.py").read_text(
                encoding="utf-8"
            )
        )
        record_pure = False
        getter_trivial = False
        fire_guarded = False
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            body = ast.unparse(fn)
            if fn.name == "record_inference":
                record_pure = (
                    "await" not in body
                    and "open(" not in body
                    and "execute" not in body
                )
            if fn.name == "get_shadow_comparison_service":
                getter_trivial = len(fn.body) <= 3 and "raise" not in body
            if fn.name == "fire_shadow_check":
                for node in ast.walk(fn):
                    if isinstance(node, ast.Try):
                        for h in node.handlers:
                            hsrc = ast.unparse(h)
                            if "RuntimeError" in hsrc and (
                                "record_silent_degradation" in hsrc
                            ):
                                fire_guarded = True
        assert record_pure, "record_inference 不再是纯内存操作 ⇒ P 型需重估"
        assert getter_trivial, "单例获取不再平凡 ⇒ P 型需重估"
        assert fire_guarded, (
            "create_task 的 RuntimeError 内层捕获+接线消失 ⇒ P 型需重估"
        )

    def test_kill_switch_degrade_marks_explicitly(self):
        """kill_switch V 型结构钉：`_degrade` 显式标记 degraded=True。"""
        tree = ast.parse(
            (BEPKG / "app/core/kill_switch.py").read_text(encoding="utf-8")
        )
        found = False
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and fn.name == "_degrade":
                body = ast.unparse(fn)
                found = '"degraded": True' in body or "'degraded': True" in body
        assert found, "_degrade 不再显式标记 degraded ⇒ V 型裁定需重估"

    # ---- 运行时证据 ------------------------------------------------------

    def test_runtime_e1_db_write_failure_increments(self, monkeypatch):
        """E1：canary 事件落库失败 → 接线计数 +1 且不抛。"""
        import asyncio
        import importlib

        fusion = importlib.import_module("app.services.model_predict.fusion")
        import app.core.database as database
        from app.core.metrics import silent_degradation_total

        class _BoomSession:
            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                raise RuntimeError("db unreachable (simulated)")

            async def __aexit__(self, *a):
                return False

        def loc_count() -> int:
            return sum(
                v
                for labels, v in silent_degradation_total.collect()
                if labels.get("location") == self.LOCATION
            )

        svc = fusion.FusionMixin()
        monkeypatch.setattr(database, "AsyncSessionLocal", _BoomSession)
        before = loc_count()
        asyncio.run(
            svc._log_canary_event(
                event_type="fallback",
                model_version="v-test",
                user_id=1,
                latency_ms=12.5,
                fallback_reason="simulated",
            )
        )
        assert loc_count() == before + 1, (
            f"接线计数未 +1：{before}→{loc_count()}"
        )

    def test_runtime_e2_db_write_success_does_not_increment(self, monkeypatch):
        """E2 防假绿：落库成功 → 计数不涨。"""
        import asyncio
        import importlib

        fusion = importlib.import_module("app.services.model_predict.fusion")
        import app.core.database as database
        from app.core.metrics import silent_degradation_total

        class _OkSession:
            def __init__(self, *a, **k):
                self.added = None

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            def add(self, obj):
                self.added = obj

            async def commit(self):
                pass

        def loc_count() -> int:
            return sum(
                v
                for labels, v in silent_degradation_total.collect()
                if labels.get("location") == self.LOCATION
            )

        svc = fusion.FusionMixin()
        monkeypatch.setattr(database, "AsyncSessionLocal", _OkSession)
        before = loc_count()
        asyncio.run(
            svc._log_canary_event(
                event_type="inference",
                model_version="v-test",
                user_id=1,
                latency_ms=8.0,
                response_summary={"risk_level": "low"},
            )
        )
        assert loc_count() == before, (
            f"成功路径计数不得涨：{before}→{loc_count()}"
        )

    # ---- 桶计数 / 文档登记 ----------------------------------------------

    def test_bucket_counts_updated_by_this_batch(self):
        """本批 1 接线 ⇒ W=103 / X=116，总数 334 不变。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "W=103 / X=116" in doc13, "P2_13 第三十七批登记的桶计数不见了"

    def test_document_registration(self):
        """P2_13「一之三十八」节 + P2_11 附录第三十七批条目均在。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        for token in (
            "## 一之三十八、",
            self.LOCATION,
            "W=103 / X=116",
            "93",
        ):
            assert token in doc13, f"P2_13 第三十七批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第三十七批" in doc11, "P2_11 附录缺少第三十七批条目"
