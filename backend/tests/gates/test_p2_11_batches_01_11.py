"""P2.3.x 第十一轮闸门（自 test_p2_11_round11.py 按主题拆出，W2-1b，2026-12-02）。

本文件是 tests/test_p2_11_round11.py 拆分产物之一；拆分约定与守门见 docs/GATES_CONVENTION.md。
原文件头部的反假闸门设计说明见 test_p2_11_core.py 的 docstring。
"""

from __future__ import annotations

import pathlib
from datetime import datetime, timedelta, timezone

# 拆分后位于 tests/gates/, 目录深度 +1: 原 parents[2] -> parents[3]
REPO = pathlib.Path(__file__).resolve().parents[3]
BE = REPO / "backend/app"
DOCS = REPO / "docs"
AUDIT = DOCS / "P2_11_ROUND11_AUDIT.md"


class TestP235Round13Batch1Wiring:
    """第十三轮第一批：#35 X 桶 7 处真降级接线。

    接线对象（X 桶 187 → 180，W 27 → 34，扫描器复跑实测）：
    - `api/v1/validation.py` 读路径 5 处：get/update/delete/list_jobs/count 的
      Redis→内存降级。写路径（create）已在第十二轮第五批接线；读路径同型但
      后果不同——任务"不存在/状态冻结/计数偏小"的假象直接呈现给用户，
      审计文档 6.5 节明确留待后续批。
    - `core/cache.py` 客户端初始化 2 处：共享客户端/pubsub 客户端创建失败
      是**根因性**降级——全仓缓存消费者（观测缓存/告警去重/任务存储/ws 推送）
      随后全部静默退回内存层，各消费点只看到"没有客户端"而不知根因。

    存在性→行为双断言：
    - 存在性：location 字面量在源码里 + 登记进审计文档（P2_11 附录第十三轮
      同步块，只查一侧会漏"登记了没接线"/"接了没登记"）；
    - 行为：真触发一次降级分支，`silent_degradation_total{location}` 必须 +1
      （接线了但计数器不动 = 假接线，与 #35 根因「失败不留痕」同罪）。
    """

    PAIRS = (
        ("api.validation.job_store.get.redis_fallback", "api/v1/validation.py"),
        ("api.validation.job_store.update.redis_fallback", "api/v1/validation.py"),
        ("api.validation.job_store.delete.redis_fallback", "api/v1/validation.py"),
        ("api.validation.job_store.list_jobs.redis_fallback", "api/v1/validation.py"),
        ("api.validation.job_store.count.redis_fallback", "api/v1/validation.py"),
        ("core.cache.redis_client_init_failed", "core/cache.py"),
        ("core.cache.redis_pubsub_client_init_failed", "core/cache.py"),
    )

    def test_locations_wired_in_code_and_doc(self):
        doc = AUDIT.read_text(encoding="utf-8")
        for loc, rel in self.PAIRS:
            src = (BE / rel).read_text(encoding="utf-8")
            assert f'"{loc}"' in src, f"{rel} 未接线（源码找不到 location 字面量）: {loc}"
            assert loc in doc, f"接线点 {loc} 未登记进审计文档"

    @staticmethod
    def _counter_value(location: str) -> float:
        from app.core.metrics import silent_degradation_total

        for labels, value in silent_degradation_total.collect():
            if labels.get("location") == location:
                return value
        return 0.0

    def test_read_path_fallback_increments_counter(self):
        """行为：Redis 读操作抛异常 → get 走内存降级 → 计数器 +1。"""
        from app.api.v1.validation import ValidationJobStore
        from tests.conftest import run

        class _BrokenRedis:
            async def hgetall(self, key):
                raise ConnectionError("probe: redis down")

        store = ValidationJobStore()
        loc = "api.validation.job_store.get.redis_fallback"
        before = self._counter_value(loc)

        async def _broken_redis():
            return _BrokenRedis()

        # 直接给定一个必炸的客户端：绕过 _get_redis 的探测逻辑，精确打击
        # get 的 except 分支（生产路径是 Redis 连接在操作中途断开）
        store._get_redis = _broken_redis
        run(store.get("probe-job"))
        assert self._counter_value(loc) == before + 1, "读路径降级未计数（假接线）"

    def test_cache_client_init_failure_increments_counter(self, monkeypatch):
        """行为：from_url 抛异常 → 共享/pubsub 客户端初始化失败 → 两个 location 各 +1。"""
        import asyncio

        import app.core.cache as cache_mod
        from tests.conftest import run

        def _boom(*args, **kwargs):
            raise ValueError("probe: malformed redis url")

        # 隔离：全新锁（避免跨事件循环绑定）、无既有单例、URL 探测必返真值
        monkeypatch.setattr(cache_mod, "_redis_client_lock", asyncio.Lock())
        monkeypatch.setattr(cache_mod, "_redis_client", None)
        monkeypatch.setattr(cache_mod, "_redis_pubsub_client", None)
        monkeypatch.setattr(cache_mod, "_get_redis_url", lambda: "redis://probe")
        monkeypatch.setattr(cache_mod.aioredis, "from_url", _boom)

        loc1 = "core.cache.redis_client_init_failed"
        loc2 = "core.cache.redis_pubsub_client_init_failed"
        before1, before2 = self._counter_value(loc1), self._counter_value(loc2)
        run(cache_mod._get_redis_client())
        run(cache_mod.get_redis_pubsub_client())
        assert self._counter_value(loc1) == before1 + 1, "共享客户端初始化失败未计数（假接线）"
        assert self._counter_value(loc2) == before2 + 1, "pubsub 客户端初始化失败未计数（假接线）"

class TestP235Round13Batch2Wiring:
    """第十三轮第二批：#35 X 桶 6 处真降级接线（predict 5 + auto_rollback 1）。

    接线对象（X 174 / W 40，扫描器复跑实测）：
    - `core/model_engine/predict.py` 5 处：scaler 失败→未缩放数据算分、
      影子触发丢失（fire-and-forget）、cleaner 统计量缺失→原始输入、
      SHAP 失败→简单特征重要性（dict/array 两条路径）；
    - `services/auto_rollback_service.py` 1 处：回滚 savepoint 失败——
      results 里追加的仍是 should_rollback=True 的原始结果，数据结构
      在说谎，坏金丝雀继续生产服务而调用方无从得知。

    存在性→行为双断言同第一批；行为侧挑两个可确定触发点：
    影子触发（stub self + 必炸 sink）与回滚 savepoint（真 db_session +
      monkeypatch 四件套：锁/心跳/健康检查/回滚）。
    """

    PAIRS = (
        ("core.model_engine.predict.experimental_v121_scaler_fallback", "core/model_engine/predict_structured.py"),
        ("core.model_engine.predict.shadow_predict_trigger_failed", "core/model_engine/predict_text.py"),
        ("core.model_engine.predict.physiological_cleaner_fallback", "core/model_engine/predict_physiological.py"),
        ("core.model_engine.predict.shap_factors_fallback", "core/model_engine/predict_explain.py"),
        ("core.model_engine.predict.shap_factors_array_fallback", "core/model_engine/predict_explain.py"),
        ("services.auto_rollback_service.rollback_savepoint_failed", "services/auto_rollback_service.py"),
    )

    def test_locations_wired_in_code_and_doc(self):
        doc = AUDIT.read_text(encoding="utf-8")
        for loc, rel in self.PAIRS:
            src = (BE / rel).read_text(encoding="utf-8")
            assert f'"{loc}"' in src, f"{rel} 未接线（源码找不到 location 字面量）: {loc}"
            assert loc in doc, f"接线点 {loc} 未登记进审计文档"

    @staticmethod
    def _counter_value(location: str) -> float:
        from app.core.metrics import silent_degradation_total

        for labels, value in silent_degradation_total.collect():
            if labels.get("location") == location:
                return value
        return 0.0

    def test_shadow_trigger_failure_increments_counter(self, monkeypatch):
        """行为：影子 sink 抛异常 → fire-and-forget 样本丢失 → 计数器 +1。"""
        from app.core.config import settings
        from app.core.model_engine.predict import PredictMixin

        class _StubSelf:
            _shadow_sink = None

        class _BoomSink:
            def fire_shadow_predict(self, *args, **kwargs):
                raise RuntimeError("probe: shadow sink broken")

        stub = _StubSelf()
        stub._shadow_sink = _BoomSink()
        monkeypatch.setattr(settings, "shadow_mode_text_enabled", True, raising=False)
        loc = "core.model_engine.predict.shadow_predict_trigger_failed"
        before = self._counter_value(loc)
        # 同步方法（fire-and-forget 调用点无 await），stub self 即可精确打击
        PredictMixin._maybe_fire_shadow_predict(stub, "probe text", {"prediction": 1})
        assert self._counter_value(loc) == before + 1, "影子触发失败未计数（假接线）"

    async def test_rollback_savepoint_failure_increments_counter(
        self, db_session, monkeypatch
    ):
        """行为：execute_rollback 抛异常 → 回滚未发生但结果仍 should_rollback=True → 计数器 +1。"""
        import importlib

        from app.models.monitoring import CanaryRecord, CanaryStatus

        arb = importlib.import_module("app.services.auto_rollback_service")

        canary = CanaryRecord(
            version="v-probe-rollback",
            traffic_percent=50,
            status=CanaryStatus.RUNNING,
            auto_rollback_thresholds={
                "max_fallback_rate": 0.05,
                "max_drift_alerts_per_hour": 10,
                "max_avg_latency_ms": 500.0,
            },
            triggered_by=None,
            started_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        db_session.add(canary)
        await db_session.flush()

        service = arb.AutoRollbackService()

        async def _lock_ok(*args, **kwargs):
            return True

        async def _heartbeat_ok(*args, **kwargs):
            return True

        async def _check_should_rollback(session, canary_id):
            return arb.RollbackCheckResult(
                should_rollback=True,
                reason="probe",
                metrics={},
                canary_id=canary_id,
            )

        async def _rollback_boom(*args, **kwargs):
            raise RuntimeError("probe: rollback savepoint failed")

        # 四件套隔离：只留 savepoint 失败这一条路径为真
        monkeypatch.setattr(arb, "try_acquire_check_lock", _lock_ok)
        monkeypatch.setattr(arb, "publish_check_heartbeat", _heartbeat_ok)
        monkeypatch.setattr(service, "check_canary_health", _check_should_rollback)
        monkeypatch.setattr(service, "execute_rollback", _rollback_boom)

        loc = "services.auto_rollback_service.rollback_savepoint_failed"
        before = self._counter_value(loc)
        results = await service.check_all_canaries(db_session, source="probe")
        assert len(results) == 1
        assert results[0].should_rollback is True, "前置条件失效：结果应仍标记 should_rollback"
        assert self._counter_value(loc) == before + 1, "回滚 savepoint 失败未计数（假接线）"

class TestP235Round13Batch3Wiring:
    """第十三轮第三批：#35 X 桶 5 处真降级接线（tasks/pdf_report.py）。

    接线对象（X 169 / W 45，扫描器复跑实测）——第六批已接 `save_pdf_bytes_failed`
    （写入侧），本批补齐**任务侧其余四个 Redis 存取点 + 进度推送**，
    它们与写入侧同族（Redis 不可用时全部退化为「看不见」）：
    - `save_job_to_redis_failed`：任务状态写失败 → 用户轮询查不到任务；
    - `get_job_from_redis_failed`：读失败返回 None → 与「任务不存在」不可区分（假阴性）；
    - `list_jobs_from_redis_failed`：列表读失败返回 [] → 报告列表页凭空变空（部分数据）；
    - `get_pdf_bytes_failed`：字节读失败 → 下载接口拿不到报告；
    - `websocket_progress_notify_failed`：进度推送 fire-and-forget 丢失 → 进度条永远卡住。

    行为侧一次覆盖四个同步存取点（把 `_get_sync_redis` 换成必炸替身，
    真调四个公开函数），第五个（进度推送，需 ws 会话与 db 查询）
    由存在性断言守住并在此记账。
    """

    PAIRS = (
        ("tasks.pdf_report.save_job_to_redis_failed", "tasks/pdf_report.py"),
        ("tasks.pdf_report.get_job_from_redis_failed", "tasks/pdf_report.py"),
        ("tasks.pdf_report.list_jobs_from_redis_failed", "tasks/pdf_report.py"),
        ("tasks.pdf_report.get_pdf_bytes_failed", "tasks/pdf_report.py"),
        ("tasks.pdf_report.websocket_progress_notify_failed", "tasks/pdf_report.py"),
    )

    def test_locations_wired_in_code_and_doc(self):
        doc = AUDIT.read_text(encoding="utf-8")
        for loc, rel in self.PAIRS:
            src = (BE / rel).read_text(encoding="utf-8")
            assert f'"{loc}"' in src, f"{rel} 未接线（源码找不到 location 字面量）: {loc}"
            assert loc in doc, f"接线点 {loc} 未登记进审计文档"

    @staticmethod
    def _counter_value(location: str) -> float:
        from app.core.metrics import silent_degradation_total

        for labels, value in silent_degradation_total.collect():
            if labels.get("location") == location:
                return value
        return 0.0

    def test_redis_access_failures_increment_counters(self, monkeypatch):
        """行为：Redis 不可用 → 四个存取点各走降级分支 → 对应计数器各 +1。"""
        import importlib

        pdf = importlib.import_module("app.tasks.pdf_report")

        def _boom():
            raise ConnectionError("probe: redis down")

        monkeypatch.setattr(pdf, "_get_sync_redis", _boom)

        locs = (
            "tasks.pdf_report.save_job_to_redis_failed",
            "tasks.pdf_report.get_job_from_redis_failed",
            "tasks.pdf_report.list_jobs_from_redis_failed",
            "tasks.pdf_report.get_pdf_bytes_failed",
        )
        before = {loc: self._counter_value(loc) for loc in locs}

        # 前置条件：降级分支的返回值本身就是「看不见」的形态
        assert pdf.get_job_from_redis("probe-job") is None
        assert pdf.list_jobs_from_redis() == []
        assert pdf.get_pdf_bytes_from_redis("probe-job") is None
        pdf.save_job_to_redis("probe-job", {"status": "running"})

        for loc in locs:
            assert self._counter_value(loc) == before[loc] + 1, f"{loc} 未计数（假接线）"

class TestP235Round13Batch5Wiring:
    """第十三轮第五批：#35 X 桶 5 处接线（app/tasks/model_training.py 任务侧）。

    与第三批 `tasks/pdf_report` 同族（Celery worker 侧 Redis 存取），外加一条
    本批最高价值的点：
    - `artifact_register_failed`：产物已落盘但注册表里没有它 → 该模型无法被激活
      上线，这次训练等于白跑。
    其余四条：任务状态写失败 / 读失败 None（与"任务不存在"不可区分）/ 列表读失败
    []（列表凭空变空）/ 状态更新丢失（进度停在旧值）。

    **调用链已逐个追过**（第四批教训）：四处是叶子级 Redis 调用；`register_training_artifact`
    → `registry.register_model` 也不吞异常 ⇒ 失败确实落在这些 handler 里。
    行为侧把 `_get_sync_redis` 换成必炸替身后真调四个同步存取点；
    产物注册点 patch `model_registry_v2.register_training_artifact` 抛异常。
    """

    PAIRS = (
        ("tasks.model_training.save_job_to_redis_failed", "tasks/model_training.py"),
        ("tasks.model_training.get_job_from_redis_failed", "tasks/model_training.py"),
        ("tasks.model_training.list_jobs_from_redis_failed", "tasks/model_training.py"),
        ("tasks.model_training.update_job_in_redis_failed", "tasks/model_training.py"),
        ("tasks.model_training.artifact_register_failed", "tasks/model_training.py"),
        # 非 except 路径（提前 return）：训练完成但产物目录缺失 → 注册表永远没有它
        ("tasks.model_training.artifact_dir_missing", "tasks/model_training.py"),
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

    def test_all_six_increment_counters(self, monkeypatch, tmp_path):
        """行为：Redis 不可用 / 产物目录缺失 / 注册写入失败 → 六处各 +1。

        产物注册点需要真实存在的 artifact 目录（否则走 `artifact_dir_missing` 的
        提前 return，根本到不了注册调用）——故把 TRAINED_ROOT patch 到 tmp_path，
        分两次调用分别覆盖"目录缺失"与"注册抛异常"两条降级路径。
        """
        import app.core.model_registry_v2 as reg_v2
        import app.services.experiment_trainer as trainer
        import app.tasks.model_training as mt

        def _boom():
            raise ConnectionError("probe: redis down")

        def _reg_boom(*args, **kwargs):
            raise RuntimeError("probe: registry write failed")

        monkeypatch.setattr(mt, "_get_sync_redis", _boom)
        monkeypatch.setattr(reg_v2, "register_training_artifact", _reg_boom)
        monkeypatch.setattr(trainer, "TRAINED_ROOT", tmp_path)

        locs = tuple(loc for loc, _ in self.PAIRS)
        before = {loc: self._counter_value(loc) for loc in locs}

        # 降级返回值形态本身就是"看不见"：None / []
        assert mt.get_job_from_redis("probe-job") is None
        assert mt.list_jobs_from_redis() == []
        mt.save_job_to_redis("probe-job", {"status": "running"})
        mt.update_job_in_redis("probe-job", status="completed")
        # ① 目录不存在 → 提前 return 路径
        mt._register_training_artifact("probe-missing", "probe-ds", 1, 32, 0.01, {})
        # ② 目录存在但注册写入失败 → exception handler 路径
        (tmp_path / "probe-present").mkdir()
        mt._register_training_artifact("probe-present", "probe-ds", 1, 32, 0.01, {})

        for loc in locs:
            assert self._counter_value(loc) == before[loc] + 1, f"{loc} 未计数（假接线）"

class TestP235Round13Batch6Wiring:
    """第十三轮第六批：#35 X 桶 4 处接线（三文件，按第四批纪律先追过调用链）。

    - `services.model_predict.training_jobs.load_failed`：启动快照读失败 →
      TRAINING_JOBS 为空，重启后所有训练任务在管理端"不存在"；
    - `...training_jobs.save_failed`：快照写失败 → 任务状态只在进程内存，重启即丢；
    - `api.alerts.webhook.final_commit_failed`：webhook 末尾 commit 失败 → 本请求
      逐条 savepoint 落库的告警一起回滚，但响应仍 200 且 `failed=0`（逐条计数统计
      不到 commit），**响应与数据结构双双说谎**，告警审计整批丢失；
    - `services.observability.aggregate.lock_stats_unavailable`：dedup_lock 统计读
      失败时回填四个 0，观测页把它当真实数据展示——**假数据比缺数据更危险**。

    同簇的 8 条已记账跳过（理由见 P2_11 附录）：training_jobs 的 get/list/update
    三处失败其实落在第五批刚接线的被调方（`tasks.model_training.*`）或已有
    `storage_degraded` 可见标志；`alerts` 的 detail 解析退化是脏数据且有 warning；
    registry 的 promote 失败以 None 上抛（调用方可见）、quarantine 失败属嵌套清理；
    inference 的 persist 失败下轮自愈（R 型）、Prometheus 上报失败属 S 型。

    运行时覆盖三处（training_jobs 两处用其可注入的 loader/dumper 触发、aggregate
    patch `dedup_lock.get_stats`）；alerts 的 commit 失败**未做运行时断言**——
    它在FastAPI 端点内，测试环境的 `get_db` override 把 `session.commit` 绑成实例
    属性，无法在不伪造整套依赖注入的前提下触发，故只由存在性断言守住并记账。
    """

    PAIRS = (
        ("services.model_predict.training_jobs.load_failed", "services/model_predict/training_jobs.py"),
        ("services.model_predict.training_jobs.save_failed", "services/model_predict/training_jobs.py"),
        ("api.alerts.webhook.final_commit_failed", "api/v1/alerts/__init__.py"),
        ("services.observability.aggregate.lock_stats_unavailable", "services/observability/aggregate.py"),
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

    def test_training_jobs_snapshot_failures_increment(self, monkeypatch, tmp_path):
        """行为：快照读/写失败 → 两个计数器各 +1（用模块自带的可注入 loader/dumper）。"""
        import app.services.model_predict.training_jobs as tj

        snapshot = tmp_path / "training_jobs.json"
        snapshot.write_text("{}", encoding="utf-8")
        monkeypatch.setattr(tj, "_TRAINING_JOBS_FILE", snapshot)

        def _loader_boom(*args, **kwargs):
            raise OSError("probe: snapshot unreadable")

        def _dumper_boom(*args, **kwargs):
            raise OSError("probe: snapshot unwritable")

        locs = (
            "services.model_predict.training_jobs.load_failed",
            "services.model_predict.training_jobs.save_failed",
        )
        before = {loc: self._counter_value(loc) for loc in locs}
        tj._load_training_jobs(load_json=_loader_boom)
        tj._save_training_jobs(dump_json=_dumper_boom)
        for loc in locs:
            assert self._counter_value(loc) == before[loc] + 1, f"{loc} 未计数（假接线）"

    def test_lock_stats_unavailable_increments(self, monkeypatch):
        """行为：dedup_lock 统计读失败 → 计数器 +1（同时验证返回的是全 0 假数据）。"""
        import app.monitoring.dedup_lock as dl
        import app.services.observability.aggregate as agg

        def _boom(*args, **kwargs):
            raise RuntimeError("probe: lock stats unavailable")

        monkeypatch.setattr(dl, "get_stats", _boom)
        loc = "services.observability.aggregate.lock_stats_unavailable"
        before = self._counter_value(loc)
        stats, last_flush = agg._fetch_lock_memory_stats()
        assert stats == {"acquired": 0, "skipped": 0, "fallback": 0, "errors": 0}
        assert last_flush is None
        assert self._counter_value(loc) == before + 1, "锁统计降级未计数（假接线）"

class TestP235Round13Batch7Wiring:
    """第十三轮第七批：#35 X 桶 2 处接线（`core/model_engine/loading.py`）。

    本簇 8 条里 6 条记账跳过（理由见 P2_11 附录）：82（侧车不可读）与 425
    （adapter 加载失败）均已被调用方 `_incr_model_fallback` 计数（M 型）；
    284/290 是 preload 的 critical 日志（loud）；588 是本地无缓存→Hub 下载的
    设计内回退；704 是 sklearn 兼容补丁的 best-effort（失败后下游 transform 可见）。
    剩下这两条是调用链确认过的真沉默：

    - `...loading.audit_path_resolve_failed`：该模型随后被 `skipped`，不仅不进
      `missing` 清单，调用方（preload）还丢弃了整个 summary 返回值——它就这样
      静默逃过完整性审计（锚点是否存在从此无人再问）。触发 `resolve_model_path`
      抛异常即可；
    - `...loading.keras_compat_load_failed`：Keras 二次加载失败后本函数直接
      `return None`，调用方按“没有这个模型”走 fallback（分数通道彻底缺席，却和
      “从未配置”无法区分）。patch `tf.keras.models.load_model` 抛异常即可。
    """

    PAIRS = (
        ("core.model_engine.loading.audit_path_resolve_failed", "core/model_engine/loading.py"),
        ("core.model_engine.loading.keras_compat_load_failed", "core/model_engine/loading.py"),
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

    def test_audit_path_resolve_failure_increments(self, monkeypatch):
        """行为：审计中某模型路径解析失败 → 计数器 +1（该模型被 skipped 静默逃审）。"""
        import app.core.model_engine.loading as ld

        def _boom(*args, **kwargs):
            raise RuntimeError("probe: path resolve failed")

        # loading.py 用 `from app.core.model_registry import ... resolve_model_path`
        # —— 必须 patch 使用方命名空间（ld），patch 定义方（mr）对它不可见。
        monkeypatch.setattr(ld, "resolve_model_path", _boom)
        loc = "core.model_engine.loading.audit_path_resolve_failed"
        before = self._counter_value(loc)
        # 审计遍历所有模型；patch 全局后每个"已启用"模型都在 resolve 处失败并计数。
        enabled = [m for m in ld.MODEL_PATHS if ld.is_model_enabled(m)]
        summary = ld.audit_model_integrity_anchors()
        assert summary["missing_anchors"] == []  # 解析失败者不进 missing 清单
        assert len(enabled) >= 1, "测试前提：至少一个模型处于启用态"
        assert (
            self._counter_value(loc) == before + len(enabled)
        ), "审计路径解析降级未计数（假接线）"

    def test_keras_compat_load_failure_increments(self, monkeypatch, tmp_path):
        """行为：Keras 兼容重载失败 → 计数器 +1（模型返回 None，静默 fallback）。

        真调 `_load_model` 的 .keras 分支：注入探针模型使前置守卫全过；第一次
        `tf.keras.models.load_model` 抛带 quantization_config 的 ValueError 进兼容
        分支，第二次（兼容重载）抛 RuntimeError → 落到新接线。
        """
        import sys
        import threading
        import types

        import app.core.model_engine.loading as ld
        from app.core.model_engine import ModelEngine

        keras_file = tmp_path / "probe.keras"
        keras_file.write_bytes(b"probe")

        calls = {"n": 0}

        def _load_model_router(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ValueError("probe: bad quantization_config payload")
            raise RuntimeError("probe: keras compat reload failed")

        fake_models = types.SimpleNamespace(load_model=_load_model_router)
        fake_tf = types.ModuleType("tensorflow")
        fake_tf.keras = types.SimpleNamespace(models=fake_models)
        monkeypatch.setitem(sys.modules, "tensorflow", fake_tf)

        fake_dense_mod = types.ModuleType("keras.src.layers.core.dense")

        class _DenseStub:
            @classmethod
            def from_config(cls, config):  # noqa: ANN001
                return object()

        fake_dense_mod.Dense = _DenseStub
        monkeypatch.setitem(sys.modules, "keras.src.layers.core.dense", fake_dense_mod)

        # 前置守卫：model_id 在 MODEL_PATHS 且 enabled
        monkeypatch.setitem(ld.MODEL_PATHS, "probe_keras", "probe_keras.pkl")
        monkeypatch.setattr(ld, "is_model_enabled", lambda _mid: True)
        monkeypatch.setattr(
            ModelEngine, "_abs_path", lambda self, _rel: keras_file
        )

        engine = ModelEngine.__new__(ModelEngine)
        engine.models = {}
        engine._cache_lock = threading.Lock()
        engine._cache_maxsize = 10
        engine._cache_evictions = 0
        engine.model_load_stats = {"probe_keras": {"cache_hits": 0}}

        loc = "core.model_engine.loading.keras_compat_load_failed"
        before = self._counter_value(loc)
        assert engine._load_model("probe_keras") is None
        assert calls["n"] == 2, "必须走到第二次 load_model（兼容重载分支）"
        assert (
            self._counter_value(loc) == before + 1
        ), "Keras 兼容重载降级未计数（假接线）"

class TestP235Round13Batch8Wiring:
    """第十三轮第八批：#35 X 桶 4 处接线（`services/anomaly_detection_service.py`）。

    `detect_all` 聚合 4 个安全异常检测器（高频撞库 / 非工作时间 / 异地 / 横向
    越权），每个各自 try/except 吞掉异常并继续。任一检测器失败 → 该类异常**整类
    漏检**，而调用方（Celery `scan_anomalies`）只拿到合并后的 findings 列表，
    "本次没有异常"与"检测器宕机"无法区分 —— 静默安全盲区。四处全部接线。
    """

    PAIRS = (
        ("services.anomaly_detection.high_frequency_detection_failed", "services/anomaly_detection_service.py"),
        ("services.anomaly_detection.off_hours_detection_failed", "services/anomaly_detection_service.py"),
        ("services.anomaly_detection.cross_region_detection_failed", "services/anomaly_detection_service.py"),
        ("services.anomaly_detection.lateral_detection_failed", "services/anomaly_detection_service.py"),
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

    async def test_all_four_detectors_increment_on_failure(self, monkeypatch):
        """行为：四个检测器各抛异常 → 对应计数器各 +1（且 detect_all 仍返回已聚合项）。"""
        import app.services.anomaly_detection_service as mod

        monkeypatch.setattr(mod.settings, "anomaly_detection_enabled", True)

        def _boom(*args, **kwargs):
            raise RuntimeError("probe: detector down")

        monkeypatch.setattr(mod, "detect_high_frequency", _boom)
        monkeypatch.setattr(mod, "detect_off_hours", _boom)
        monkeypatch.setattr(mod, "detect_cross_region", _boom)
        monkeypatch.setattr(mod, "detect_lateral_access", _boom)

        locs = tuple(loc for loc, _ in self.PAIRS)
        before = {loc: self._counter_value(loc) for loc in locs}
        findings = await mod.detect_all(None)
        assert findings == []  # 全部失败仍返回空列表（与"无异常"同形 = 静默所在）
        for loc in locs:
            assert self._counter_value(loc) == before[loc] + 1, f"{loc} 未计数（假接线）"

class TestP235Round13Batch9Wiring:
    """第十三轮第九批：#35 X 桶 2 处接线（`services/canary_fallback_monitor.py`）。

    该模块是 Celery 不可用时的**最后安全网**（金丝雀自动回滚的兜底监控）：
    - `...rollback_check_failed`：接管后 `check_all_canaries` 本体抛异常 → 超阈值
      金丝雀无人回滚（故障扩大），且只记 error 日志。运行时 patch
      `check_all_canaries` 抛异常 + patch 计数器直接推进断言；
    - `...loop_unexpected_error`：循环内未预期异常 → 本轮接管判定/回滚机会错过
      但循环继续。运行时让 `get_check_heartbeat_age` 抛异常即可直达（外层 except）。

    本簇 4 条里余 2 条记账跳过（理由见 P2_11 附录）：67（`_bump_takeover_counter`
    自身失败）是 S 型；88（breaker 快照失败）走附加信号降级为主判据心跳——若连
    心跳也读不到则落在第三批已接线的 `get_check_heartbeat_age` 被调方，不重复计数。
    """

    PAIRS = (
        ("services.canary_fallback_monitor.rollback_check_failed", "services/canary_fallback_monitor.py"),
        ("services.canary_fallback_monitor.loop_unexpected_error", "services/canary_fallback_monitor.py"),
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

    async def test_rollback_check_failure_increments(self, monkeypatch):
        """行为：接管后回滚检查抛异常 → 计数器 +1（超阈值金丝雀无人回滚）。

        接管判定用 breaker 非 closed（不碰 Redis 心跳）；`check_all_canaries`
        是 `auto_rollback_service` **单例的方法**（非模块函数），故 patch
        单例属性。注意 `import ... as ars` 拿到的是被包 `__init__` 同名
        from-import 遮蔽后的单例（见下个测试 docstring），这里正好是要打
        单例，误打误中但语义正确。
        """
        import asyncio

        import app.services.auto_rollback_service as ars_singleton_shadow
        import app.services.canary_fallback_monitor as mod

        async def _boom(*args, **kwargs):
            raise RuntimeError("probe: check_all_canaries failed")

        async def _sleep_once(_secs):
            raise asyncio.CancelledError()

        monkeypatch.setattr(mod.asyncio, "sleep", _sleep_once)
        monkeypatch.setattr(
            ars_singleton_shadow, "check_all_canaries", _boom
        )
        import app.core.celery_breaker as cb

        monkeypatch.setattr(
            cb.celery_breaker, "get_state_snapshot", lambda: {"state": "open"}
        )
        loc = "services.canary_fallback_monitor.rollback_check_failed"
        before = self._counter_value(loc)
        import pytest

        with pytest.raises(asyncio.CancelledError):
            await mod._canary_fallback_loop()
        assert (
            self._counter_value(loc) == before + 1
        ), "兜底回滚检查降级未计数（假接线）"

    async def test_loop_unexpected_error_increments(self, monkeypatch):
        """行为：心跳年龄读取抛异常 → 外层 except → 计数器 +1（本轮canary 不被检查）。

        踩坑：`app.services.__init__` 从 `auto_rollback_service` 模块里
        from-import 了同名单例 `auto_rollback_service`（类实例）并挂到包属性上，
        于是 `import app.services.auto_rollback_service as ars` 拿到的是**实例**
        而非模块。必须用 `importlib.import_module` 拿真模块再 patch。
        """
        import asyncio
        import importlib

        import app.services.canary_fallback_monitor as mod

        async def _boom(*args, **kwargs):
            raise RuntimeError("probe: heartbeat unreadable")

        async def _cancel_immediately(_secs):
            raise asyncio.CancelledError()

        import app.core.celery_breaker as cb

        monkeypatch.setattr(
            cb.celery_breaker, "get_state_snapshot", lambda: {"state": "closed"}
        )
        ars_mod = importlib.import_module("app.services.auto_rollback_service")
        monkeypatch.setattr(ars_mod, "get_check_heartbeat_age", _boom)
        monkeypatch.setattr(mod.asyncio, "sleep", _cancel_immediately)
        loc = "services.canary_fallback_monitor.loop_unexpected_error"
        before = self._counter_value(loc)
        import pytest

        with pytest.raises(asyncio.CancelledError):
            await mod._canary_fallback_loop()
        assert self._counter_value(loc) == before + 1, "兜底循环异常降级未计数（假接线）"

class TestP235Round13Batch10Wiring:
    """第十三轮第十批：#35 X 桶 4 处接线（`services/shadow_comparison_service.py`）。

    影子对拍是训练产物激活前的**质量门**：样本累积 → 一致率 → 激活校验。四处失败
    全部只记 debug/warning 日志，样本或整条管线静默丢失，最终都收敛到同一种失效：
    `is_shadow_acceptable` 恒返回 `(True, "insufficient_samples(...)")` ——
    **证据不足放行**，坏模型可直接激活上线。
    - `...fire_no_event_loop_skipped`：生产路径无事件循环时该样本对拍直接跳过；
    - `...shadow_check_failed`：管线内未预期异常，本样本丢失；
    - `...candidate_load_failed`：候选产物加载失败，该模型对拍管线实质死亡；
    - `...candidate_predict_failed`：候选预测失败，样本以 (None, None) 丢弃。
    """

    PAIRS = (
        ("services.shadow_comparison_service.fire_no_event_loop_skipped", "services/shadow_comparison_service.py"),
        ("services.shadow_comparison_service.shadow_check_failed", "services/shadow_comparison_service.py"),
        ("services.shadow_comparison_service.candidate_load_failed", "services/shadow_comparison_service.py"),
        ("services.shadow_comparison_service.candidate_predict_failed", "services/shadow_comparison_service.py"),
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

    async def test_all_four_shadow_failures_increment(self, monkeypatch):
        """行为：四条失败路径各触发一次 → 对应计数器各 +1。"""
        import asyncio

        import app.services.shadow_comparison_service as mod

        svc = mod.ShadowComparisonService()
        locs = tuple(loc for loc, _ in self.PAIRS)
        before = {loc: self._counter_value(loc) for loc in locs}

        # ① 无事件循环：本测试本身跑在事件循环内（async 测试），直接调 fire
        # 反而会成功建 task。故把调用丢进 worker 线程（无 running loop），
        # create_task 必抛 RuntimeError。sample_rate=1.0 保证不抽样早退。
        import asyncio as _asyncio

        await _asyncio.to_thread(
            svc.fire_shadow_check, "probe_model", {}, {"prediction": 0}, 1.0
        )

        # ② 管线内未预期异常：registry 返回无候选后很难抛——patch _load_candidate
        #    抛异常穿透到 _shadow_check 外层 except（asyncio.to_thread 不介入）。
        def _load_boom(_path):
            raise RuntimeError("probe: load exploded")

        monkeypatch.setattr(svc, "_load_candidate", _load_boom)
        fake_record = type("R", (), {"status": "CANDIDATE", "artifact_path": "x.pkl"})()
        fake_registry = type(
            "G", (), {"get_model": lambda self, _mid: fake_record}
        )()
        import sys
        import types

        fake_v2 = types.ModuleType("app.core.model_registry_v2")
        fake_v2.get_registry = lambda: fake_registry
        fake_v2.ModelStatus = type(
            "MS", (), {"CANDIDATE": "CANDIDATE", "STAGING": "STAGING"}
        )()
        monkeypatch.setitem(sys.modules, "app.core.model_registry_v2", fake_v2)
        await svc._shadow_check("probe_model", {}, {"prediction": 0})
        # 恢复：③ 需要真实的 _load_candidate（上面 patch 的必炸版会干扰）。
        monkeypatch.undo()

        # ③ 候选加载失败：真实走 _load_candidate 的 except（不存在的路径抛异常）。
        #    safe_joblib_load 在缺失路径上行为不定——用目录 + 缺失 phys 文件：
        #    直接给一个损坏的 .pkl 内容抛异常更可靠。
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.pkl"
            bad.write_bytes(b"not-a-pickle\xff\xfe")
            assert svc._load_candidate(str(bad)) is None

        # ④ 候选预测失败：predict 抛异常的对象。
        class _BadModel:
            def predict(self, _x):
                raise RuntimeError("probe: predict exploded")

        assert svc._candidate_predict(_BadModel(), None) == (None, None)

        for loc in locs:
            assert self._counter_value(loc) == before[loc] + 1, f"{loc} 未计数（假接线）"

class TestP235Round13Batch11Wiring:
    """第十三轮第十一批：#35 X 桶 2 处接线（`services/file_security_service.py`）。

    上传安全网的 fail-open 降级放行：`scan_with_clamav` 在依赖缺失/clamd 不可用/
    扫描异常且运维显式开启 `clamav_fail_open` 时返回 `(True, ...)` —— 文件被当作
    "已扫描通过"保留，调用方 `process_uploaded_file` 只看到 True，与"干净"无法
    区分。降级放行只记 warning 日志，无计数。三处 fail-open 分支各一处接线。

    同文件第 118 行（EXIF 剥离失败）与 `excel_export_service.py` 3 处**不接线、
    留档**：前者返回 `(False, ...)`，调用方直接拒绝保留（调用方可⻅的 V 型）；
    后者三处全部返回 `success=False + error_message` 结构化失败，调用方同样
    可见。接线只会给"调用方已处理"的路径加恒 0/恒可见计数，是第四批 silences
    教训的反例，故文档裁。
    """

    PAIRS = (
        ("services.file_security.clamav_dependency_missing_fail_open", "services/file_security_service.py"),
        ("services.file_security.clamav_unavailable_fail_open", "services/file_security_service.py"),
        ("services.file_security.clamav_error_fail_open", "services/file_security_service.py"),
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

    def test_all_three_fail_open_branches_increment(self, monkeypatch, tmp_path):
        """行为：fail-open 开启时依赖缺失/clamd 不可用/扫描异常 → 放行且各 +1。"""
        import sys
        import types

        import app.services.file_security_service as mod

        monkeypatch.setattr(mod.settings, "enable_clamav_scan", True)
        monkeypatch.setattr(mod.settings, "clamav_fail_open", True)
        target = tmp_path / "probe.bin"
        target.write_bytes(b"probe")

        locs = tuple(loc for loc, _ in self.PAIRS)
        before = {loc: self._counter_value(loc) for loc in locs}

        # ① 依赖缺失：本仓默认无 pyclamd，ImportError 分支真实可达。
        ok, msg = mod.scan_with_clamav(target)
        assert ok is True and "fail-open" in msg

        # ②/③ 注入假 clamd：NetworkSocket 建连抛 ConnectionError / scan 抛异常。
        class _FakeConnError(Exception):
            pass

        mode = {"scan_boom": False}

        class _FakeSocket:
            def __init__(self, *args, **kwargs):
                raise _FakeConnError("probe: clamd down")

        class _FakeSocket2:
            def __init__(self, *args, **kwargs):
                pass

            def scan(self, _path):
                if mode["scan_boom"]:
                    raise RuntimeError("probe: scan exploded")
                return {str(_path): ("OK", None)}

        fake = types.ModuleType("clamd")
        fake.ConnectionError = _FakeConnError
        fake.ClamdNetworkSocket = _FakeSocket
        fake.ClamdUnixSocket = _FakeSocket2
        monkeypatch.setitem(sys.modules, "clamd", fake)
        monkeypatch.setattr(mod.settings, "clamav_unix_socket", None)

        # ② clamd 不可用 → fail-open 放行。
        ok, msg = mod.scan_with_clamav(target)
        assert ok is True and "fail-open" in msg

        # ③ 扫描异常 → fail-open 放行。
        fake.ClamdNetworkSocket = _FakeSocket2
        mode["scan_boom"] = True
        ok, msg = mod.scan_with_clamav(target)
        assert ok is True and "fail-open" in msg

        for loc in locs:
            assert self._counter_value(loc) == before[loc] + 1, f"{loc} 未计数（假接线）"

    def test_locations_wired_in_code_and_doc(self):
        doc = AUDIT.read_text(encoding="utf-8")
        for loc, rel in self.PAIRS:
            src = (BE / rel).read_text(encoding="utf-8")
            assert f'"{loc}"' in src, f"{rel} 未接线（源码找不到 location 字面量）: {loc}"
            assert loc in doc, f"接线点 {loc} 未登记进审计文档"

    def test_reclassified_five_have_no_counter(self):
        """反向钉：改判移除的 5 处不得再出现通用计数器接线。

        它们有 `am_sync_failed` OperationLog 落点，计数器恒为 0 会误导运维；
        若将来有人"顺手补个计数"，必须先推翻本裁定。
        """
        src = (BE / "api/v1/silences.py").read_text(encoding="utf-8")
        for loc in (
            "api.silences.create.am_sync_failed",
            "api.silences.update.am_delete_failed",
            "api.silences.update.am_push_failed",
            "api.silences.enable.am_push_failed",
            "api.silences.delete.am_sync_failed",
        ):
            assert f'"{loc}"' not in src, (
                f"{loc} 已改判为 M/V 型（am_sync 内部写 am_sync_failed OperationLog），"
                f"不得再接通用计数器——否则计数器恒为 0 误导运维"
            )

    @staticmethod
    def _counter_value(location: str) -> float:
        from app.core.metrics import silent_degradation_total

        for labels, value in silent_degradation_total.collect():
            if labels.get("location") == location:
                return value
        return 0.0

    def test_rollback_compensation_failure_increments_counter(self, monkeypatch):
        """行为：commit 失败 → 补偿删除再失败（db=None 无 OperationLog）→ 计数器 +1。

        直接调端点函数 + 假 session，不走 HTTP：测试环境的 `get_db` override 把
        `session.commit` **绑成实例属性**（`= session.flush`，见 conftest
        `override_db_dependency`），类级 patch 拦不住，走 HTTP 也无法让 commit 失败
        ——本批首版就是这么写成"假绿"的（响应仍是 200，计数器没动）。
        """
        import asyncio

        import pytest

        import app.monitoring.am_sync as am_sync
        from app.api.v1.silences import SilenceCreate, create_silence

        class _FakeSession:
            def add(self, obj):
                return None

            def begin_nested(self):
                class _CM:
                    async def __aenter__(self):
                        return None

                    async def __aexit__(self, *exc):
                        return False

                return _CM()

            async def commit(self):
                raise RuntimeError("probe: commit failed")

            async def flush(self):
                return None

            async def rollback(self):
                return None

        class _FakeUser:
            id = 1
            role = "admin"

        async def _push_ok(*args, **kwargs):
            return {"silenceID": "probe-am-id"}

        async def _delete_boom(*args, **kwargs):
            raise RuntimeError("probe: AM delete unavailable during rollback")

        monkeypatch.setattr(am_sync, "push_silence", _push_ok)
        monkeypatch.setattr(am_sync, "delete_silence", _delete_boom)

        loc = "api.silences.create.am_rollback_failed"
        before = self._counter_value(loc)
        now = datetime.now(timezone.utc)
        payload = SilenceCreate(
            name="probe-rollback",
            matcher={"alertname": "ProbeAlert"},
            starts_at=now - timedelta(minutes=1),
            ends_at=now + timedelta(hours=2),
        )
        # commit 失败 → 端点按契约把异常抛给调用方；补偿分支已在抛错前执行
        with pytest.raises(RuntimeError, match="probe: commit failed"):
            asyncio.run(
                create_silence(payload, db=_FakeSession(), current_user=_FakeUser())
            )
        assert self._counter_value(loc) == before + 1, "补偿删除失败未计数（假接线）"
