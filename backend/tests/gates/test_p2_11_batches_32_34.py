"""P2.3.x 第十一轮闸门（自 test_p2_11_round11.py 按主题拆出，W2-1b，2026-12-02）。

本文件是 tests/test_p2_11_round11.py 拆分产物之一；拆分约定与守门见 docs/GATES_CONVENTION.md。
原文件头部的反假闸门设计说明见 test_p2_11_core.py 的 docstring。
"""

from __future__ import annotations

import ast
import pathlib

# 拆分后位于 tests/gates/, 目录深度 +1: 原 parents[2] -> parents[3]
REPO = pathlib.Path(__file__).resolve().parents[3]
BEPKG = REPO / "backend"
DOCS = REPO / "docs"
AUDIT = DOCS / "P2_11_ROUND11_AUDIT.md"


class TestP235Round13Batch32Wiring:
    """第三十二批：四簇 15 条 —— 1 条接线 + 14 条不接线。

    簇来源：`tests/tools/probe_p2_35_batch29_unjudged.py` 的**函数名级**零记载
    候选清单（第二十九批确立的口径：裁定记载的检索单位是函数名，不是文件名）。
    四簇的函数名在 P2_10/P2_11/P2_13 三份文档中均零出现：
      - `app/api/v1/metrics_helpers.py`      10 个函数中 9 个零记载
      - `app/core/celery_breaker.py`          4 个函数全部零记载
      - `app/services/user_data_service.py`  10 个函数中 8 个零记载
      - `app/core/idempotency.py`             4 个函数全部零记载

    裁定（分类器现场重算，见 `verify_p2_35_batch32_candidates.py`）：
      - `metrics_helpers.py:116` `_load_json` —— **S → W（本批唯一接线）**。
        判据不是"日志不够响"（那类软理由一律不采），而是**可客断言的同形性**：
        产物损坏与产物不存在在 `_load_json` 返回同一个 `None`，下游
        `_extract_*` 都得到 `{}`，Prometheus 里该模态序列直接消失 ⇒ 调用方
        （Grafana）无法区分"没部署产物"与"产物损坏"。且与同文件
        `collect_ml_quality/drift/canary` 三处**同族**（都是「真实产物读不到
        ⇒ 指标序列消失」），那三处已接线，本处不接就自相矛盾。
      - `celery_breaker.py` 4 条 —— **P 型不可达**。`requirements.txt` 有
        `celery>=5.4.0`/`redis>=5.0.4`，lock 有 celery/kombu/redis ⇒ 四条
        `except ImportError` 在交付形态下永不触发，接线即假设施
        （第二十九批 otel 同族，方向一致：被"依赖齐备"挡住，不是被自己挡住）。
      - `user_data_service.py` 4 条 —— **D 型脏数据**。混合输入实测：脏字段
        只跳过自己，同批正常字段仍全部产出 ⇒ 不是"一个坏字段让整份因子变空"。
      - `idempotency.py` 3 条 —— **W 复核**（已接线，location 字面量齐全）。

    桶计数：W 97→98、S 36→35，总数 334 不变。
    """

    MH_REL = "app/api/v1/metrics_helpers.py"
    CB_REL = "app/core/celery_breaker.py"
    UDS_REL = "app/services/user_data_service.py"
    IDM_REL = "app/core/idempotency.py"

    # (文件, 行号, 所属函数, 裁定桶)
    CANDIDATES = [
        (MH_REL, 116, "_load_json", "W"),
        (MH_REL, 231, "collect_ml_quality_metrics", "W"),
        (MH_REL, 258, "collect_drift_metrics", "W"),
        (MH_REL, 284, "collect_canary_metrics", "W"),
        (CB_REL, 89, "_collect_infra_exceptions", "P"),
        (CB_REL, 97, "_collect_infra_exceptions", "P"),
        (CB_REL, 107, "_collect_infra_exceptions", "P"),
        (CB_REL, 153, "_is_celery_failure", "P"),
        (UDS_REL, 174, "_generate_physio_factors", "D"),
        (UDS_REL, 189, "_generate_physio_factors", "D"),
        (UDS_REL, 206, "_generate_physio_factors", "D"),
        (UDS_REL, 221, "_generate_physio_factors", "D"),
        (IDM_REL, 76, "begin_idempotent_call", "W"),
        (IDM_REL, 98, "settle_idempotent_call", "W"),
        (IDM_REL, 112, "dismiss_idempotent_call", "W"),
    ]

    def _read(self, rel: str) -> str:
        return (BEPKG / rel).read_text(encoding="utf-8")

    @staticmethod
    def _handler_at(rel_path: pathlib.Path, line: int) -> ast.ExceptHandler:
        tree = ast.parse(rel_path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.lineno == line:
                return node
        raise AssertionError(f"{rel_path.name}:{line} 处没有 except handler（行号漂移）")

    @staticmethod
    def _enclosing(rel_path: pathlib.Path, line: int) -> str:
        tree = ast.parse(rel_path.read_text(encoding="utf-8"))
        best: tuple[int, str] | None = None
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.lineno <= line <= (node.end_lineno or node.lineno):
                    if best is None or node.lineno > best[0]:
                        best = (node.lineno, node.name)
        assert best is not None, f"{rel_path.name}:{line} 不在任何函数内"
        return best[1]

    def test_candidates_present_and_enclosing_func(self):
        """15 条候选全部在位且所属函数未漂移（行号以接线后落盘文本为准）。"""
        for rel, line, fn_name, _bucket in self.CANDIDATES:
            p = BEPKG / rel
            handler = self._handler_at(p, line)
            actual = self._enclosing(p, line)
            assert actual == fn_name, (
                f"{rel}:{line} 所属函数漂移：期望 {fn_name}，实际 {actual}"
            )
            assert handler.type is not None, f"{rel}:{line} 裸 except"

    def test_wiring_only_at_load_json_and_three_collectors(self):
        """接线点恰好四处：`_load_json` + 三个 `collect_*`。

        反向钉：celery_breaker 四条与 user_data_service 四条的 handler 内
        **不得**出现 `record_silent_degradation` —— 前者不可达（接线即假设施），
        后者是脏数据跳过（不构成降级）。
        """
        for rel, line, fn_name, _bucket in self.CANDIDATES:
            src = self._read(rel)
            handler = self._handler_at(BEPKG / rel, line)
            seg = ast.get_source_segment(src, handler) or ""
            has = "record_silent_degradation" in seg
            already_wired = (
                "_load_json",
                "collect_ml_quality_metrics",
                "collect_drift_metrics",
                "collect_canary_metrics",
                "begin_idempotent_call",
                "settle_idempotent_call",
                "dismiss_idempotent_call",
            )
            if fn_name in already_wired:
                assert has, f"{rel}:{line} ({fn_name}) 接线消失"
            else:
                assert not has, (
                    f"{rel}:{line} ({fn_name}) 出现了接线 —— "
                    "不可达路径/脏数据路径接线即假设施，裁定需重估"
                )

    def test_load_json_location_literal_pinned(self):
        """`_load_json` 的 location 字面量必须带引号完整匹配。

        第二十六批教训：子串匹配会被 `_typo` 型变异放行。
        """
        src = self._read(self.MH_REL)
        assert 'record_silent_degradation("api.metrics_helpers.load_json")' in src, (
            "`api.metrics_helpers.load_json` 接线 location 消失或被改写"
        )

    def test_celery_breaker_optional_deps_delivered(self):
        """E1 结构钉：kombu / celery / redis 在交付物中齐备 ⇒ 四条 ImportError 不可达。

        第二十九批纪律的反向应用：那里是「依赖没装 ⇒ handler 不可达」被推翻
        （因为 `# via` 是 fastapi），这里是「依赖**已交付** ⇒ ImportError 永不
        触发」。两者都要求查 `requirements.lock` 的真实来源，不凭印象。
        """
        req = self._read("requirements.txt")
        lock = self._read("requirements.lock")
        assert "celery" in req, "requirements.txt 缺 celery ⇒ 可达性判据需重估"
        assert "redis" in req, "requirements.txt 缺 redis ⇒ 可达性判据需重估"
        for pkg in ("celery==", "kombu==", "redis=="):
            assert pkg in lock, f"requirements.lock 缺 {pkg} ⇒ 可达性判据需重估"

    def test_runtime_e1_celery_breaker_imports_succeed(self, monkeypatch):
        """E1 运行时：三条可选 import 在交付形态下全部成功 ⇒ handler 不触发。"""
        import importlib

        cb = importlib.import_module("app.core.celery_breaker")
        for modname, attr in (
            ("kombu.exceptions", "OperationalError"),
            ("celery.exceptions", "TimeoutError"),
            ("redis.exceptions", "ConnectionError"),
            ("redis.exceptions", "BusyLoadingError"),
        ):
            assert hasattr(importlib.import_module(modname), attr), (
                f"{modname}.{attr} 不可导入 ⇒ 对应的 except ImportError 会触发，"
                "P 型裁定需重估"
            )
        names = [t.__name__ for t in cb._INFRA_EXCEPTIONS]
        for want in ("OperationalError", "TimeoutError", "BusyLoadingError"):
            assert any(want in n for n in names), (
                f"{want} 未进 _INFRA_EXCEPTIONS ⇒ except ImportError 触发了"
            )

    def test_runtime_e2_user_data_dirty_field_skips_only_itself(self):
        """E2 运行时：脏字段只跳过自己，同批正常字段仍产出（D 型判据）。

        第二十九批 M3 假绿事故的教训：只投**单个**脏值无法区分 `continue` 与
        `break`，必须投「脏 + 正常」混合输入。
        """
        import importlib

        svc = importlib.import_module("app.services.user_data_service")
        gen = svc.UserDataService._generate_physio_factors

        mixed = gen(
            {"data_quality": "good"},
            {
                "physiological": {
                    "sleep_hours": "睡了很久",  # 脏
                    "heart_rate": 95,  # 正常：>=90
                    "steps": 1000,  # 正常：<3000
                    "exercise_minutes": 5,  # 正常：<15
                }
            },
        )
        feats = [f["feature"] for f in mixed]
        assert len(mixed) == 3, (
            f"脏字段应只跳过自己，其余三项正常字段必须仍产出，实际={feats}"
        )
        assert svc._PHYSIO_FEATURE_LABELS["sleep_hours"] not in feats, (
            f"脏的 sleep_hours 不应产出因子：{feats}"
        )

        poor = gen(
            {"data_quality": "poor"},
            {"physiological": {"sleep_hours": "x", "heart_rate": "y",
                               "steps": "z", "exercise_minutes": "w"}},
        )
        assert poor and poor[0]["feature"] == "数据质量", (
            "data_quality=poor 的兜底因子消失"
        )

    def test_runtime_e3_load_json_failure_shape_is_silent(self, monkeypatch):
        """E3 运行时：`_load_json` 的两种失败对调用方完全同形（接线判据硬证据）。

        产物**损坏**与产物**不存在**都返回 `None`，下游 `_extract_*` 都得到
        `{}` ⇒ Prometheus 序列消失，调用方无从区分。
        """
        import importlib
        import pathlib
        import tempfile

        mh = importlib.import_module("app.api.v1.metrics_helpers")

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            (root / "good.json").write_text(
                '{"test_metrics": {"roc_auc": 0.91}}', encoding="utf-8"
            )
            (root / "corrupt.json").write_text(
                '{"test_metrics": {"roc_auc": 0.', encoding="utf-8"
            )  # 截断 ⇒ JSONDecodeError

            monkeypatch.setattr(mh, "_model_roots", lambda: [root], raising=True)

            assert mh._load_json("good.json") == {"test_metrics": {"roc_auc": 0.91}}, (
                "正常产物应读出 dict（对照：证明不是一律返回空的退化实现）"
            )
            corrupt_out = mh._load_json("corrupt.json")
            missing_out = mh._load_json("nope.json")
            assert corrupt_out is None, "损坏产物应走 except 返回 None"
            assert missing_out is None, "不存在的产物应返回 None"
            assert corrupt_out == missing_out, "两种失败形态返回值必须完全同形"

            monkeypatch.setitem(
                mh._MODALITY_METRIC_SOURCES, "probe", ("corrupt.json",)
            )
            assert mh._extract_modality_metrics("probe") == {}, "损坏 ⇒ 空指标"
            monkeypatch.setitem(
                mh._MODALITY_METRIC_SOURCES, "probe", ("nope.json",)
            )
            assert mh._extract_modality_metrics("probe") == {}, "无产物 ⇒ 空指标"

    def test_idempotency_wiring_locations_pinned(self):
        """E4：idempotency.py 三条已接线，location 字面量带引号完整匹配。"""
        src = self._read(self.IDM_REL)
        for loc in (
            '"core.idempotency.begin_failed_fail_open"',
            '"core.idempotency.settle_failed"',
            '"core.idempotency.dismiss_failed"',
        ):
            assert loc in src, f"idempotency 接线 location 消失: {loc}"

    def test_document_registration(self):
        """文档登记：P2_13「一之三十三」节 + P2_11 附录第三十二批条目。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "## 一之三十三、" in doc13, "P2_13 缺少「一之三十三」节标题"
        for token in (
            "metrics_helpers.py",
            "celery_breaker.py",
            "user_data_service.py",
            "idempotency.py",
            "api.metrics_helpers.load_json",
            "W=98 / X=119",
        ):
            assert token in doc13, f"P2_13 第三十二批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第三十二批" in doc11, "P2_11 附录缺少第三十二批条目"

class TestP235Round13Batch33Wiring:
    """第三十三批：12 个文件 15 条 —— 1 条接线 + 14 条不接线。

    挑簇口径（本批**换信号**）：第二十九批确立的「函数名级零记载」只是粗排 ——
    它把大量已裁残留也算进来（`tasks/pdf_report.py` 的三个函数在第三十二批
    仍报函数名零记载，但该文件早在 §1.9 就被整簇裁过）。本批改用更硬的信号：
    候选文件名的 basename 在 P2_10/P2_11/P2_13 全文**出现 0 次** ⇒ 该文件
    从未被点名裁定过。命中该口径的正好 12 个文件 15 条。

    裁定（分类器现场重算见 `verify_p2_35_batch33_candidates.py`，MISSING=0）：
      - `user_upload.py:162` `_validate_mime_type` —— **G → W（本批唯一接线）**。
        判据是**同形性实测**：libmagic 抛异常时 MIME 校验被跳过，与「校验通过」
        对调用方完全同形（`_process_batch_file` 两种情况下都返回带 url 的
        成功结果），只剩扩展名白名单在兜底。对照组（MIME 与扩展名不匹配）
        会返回 error ⇒ 该同形性断言有区分力，不是恒真。
        **同族互锁**：第十一批已为 `services.file_security.
        clamav_dependency_missing_fail_open` 接线，语义完全相同（安全校验
        fail-open 跳过 = 「未校验按已校验处理」），本处不接即自相矛盾。
        **注意分类器误判**：它按「handler 返回 None」把本条粗判 G（fail-closed），
        实际这是 **fail-open 放行**，与 `_schemas.py:68` 那种真正的
        fail-closed 置 None 截然相反。
        **2026-11 复核（反转）**：安全整改把本处改为 **fail-closed 503 拒绝**
        （与 `clamav_fail_open=False` 同口径）—— handler 内新增 `raise`，扫描器
        排除含 raise 的 handler，故本处不再计入全局静默降级桶（W−1）。接线
        计数器保留：拒绝虽有响应，但「校验设施不可用」仍需可观测。E1 运行时
        见证同步反转为「降级态与成功态不同形」。
      - `fire_forget_metrics.py` 2 条 —— **S 型**。失败的是**可观测设施自身**；
        且 `record_silent_degradation` 同样走 `app.core.metrics`
        （degradation.py:30），metrics 不可用时**两者同时失效** ⇒ 接线即恒 0
        假设施（同源失效实测：阻断后计数 0 → 0）。
      - `db_breaker` 2 / `smtp_breaker` 1 / `ml_breaker` 1 / `drift_detector` 1
        —— **P 型不可达**。sqlalchemy / asyncpg / fastapi / scipy 在交付形态下
        齐备（requirements.txt 顶层 + lock 硬锁 + compose 用 postgresql+asyncpg）。
        与第三十二批 celery_breaker 同族、方向一致。
      - `email_service.py:164` `_send_smtp` —— 分类器按 sleep+retry 粗判 **R**，
        人工裁定 **V**：重试耗尽后 `raise last_exc` 向上传播，上层再转
        `ValueError` ⇒ 失败态与正常态**不同形**。桶计数仍按分类器口径（R 不变），
        分歧在审计文档登记。
      - `logging_config.py:235` —— **S 型**（可观测设施自身启动失败，warning
        文案已显式自报「降级为仅控制台输出」；第二十七批 sentry.py #1 同型）。
      - `_schemas.py` 2 条 / `deps.py:184` —— **G 型 fail-closed**（置 None /
        返回 None ⇒ 上层拒绝）。其中 `_schemas.py:63` 的 `except ValueError:
        pass` 其实是**正常控制流**（域名不是 IP 格式），非降级路径。
      - 两个 job_store 的 `_cleanup_expired` —— **D 型**（混合输入实测：脏
        `created_at` 只跳过自己，其余过期条目照常清理）。

    桶计数：W 98→99、G 8→7，总数 334 不变。
    """

    UU_REL = "app/api/v1/user_upload.py"
    SCHEMAS_REL = "app/api/v1/alerts/_schemas.py"
    DEPS_REL = "app/core/deps.py"
    FFM_REL = "app/core/fire_forget_metrics.py"
    LOG_REL = "app/core/logging_config.py"
    DBB_REL = "app/core/db_breaker.py"
    MLB_REL = "app/core/ml_breaker.py"
    SMB_REL = "app/core/smtp_breaker.py"
    DRIFT_REL = "app/ml/drift_detector.py"
    MAIL_REL = "app/services/email_service.py"
    XJS_REL = "app/services/excel_job_store.py"
    PJS_REL = "app/services/pdf_job_store.py"

    # (文件, 行号, 所属函数, 裁定桶)
    CANDIDATES = [
        (SCHEMAS_REL, 63, "_validate_url_safety", "G"),
        (SCHEMAS_REL, 68, "_validate_url_safety", "G"),
        (UU_REL, 149, "_validate_mime_type", "G"),  # ROUND_35 L-03 抽公共 helper 致 162→149
        (DBB_REL, 100, "_check_exception_is_connection_failure", "P"),
        (DBB_REL, 109, "_check_exception_is_connection_failure", "P"),
        (DEPS_REL, 200, "_role_for_request", "G"),  # W2-6 ROLE_HIERARCHY 下沉 contracts 致 204→200
        (FFM_REL, 41, "record_scheduled", "S"),
        (FFM_REL, 77, "_callback", "S"),
        (LOG_REL, 235, "configure_logging", "S"),
        (MLB_REL, 107, "_is_ml_failure", "P"),
        (SMB_REL, 113, "_is_smtp_failure", "P"),
        (DRIFT_REL, 128, "compute_ks_test", "P"),
        (MAIL_REL, 241, "_send_smtp", "R"),  # 2026-11-03 warning_email 新增 API 致 +77 行
        (XJS_REL, 131, "_cleanup_expired", "D"),
        (PJS_REL, 129, "_cleanup_expired", "D"),
    ]

    WIRED_FUNCS = ("_validate_mime_type",)

    LOCATION = "api.user_upload.validate_mime_type"
    CLAMAV_SIBLING = "services.file_security.clamav_dependency_missing_fail_open"

    def _read(self, rel: str) -> str:
        return (BEPKG / rel).read_text(encoding="utf-8")

    @staticmethod
    def _handler_at(rel_path: pathlib.Path, line: int) -> ast.ExceptHandler:
        tree = ast.parse(rel_path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.lineno == line:
                return node
        raise AssertionError(f"{rel_path.name}:{line} 处没有 except handler（行号漂移）")

    @staticmethod
    def _enclosing(rel_path: pathlib.Path, line: int) -> str:
        tree = ast.parse(rel_path.read_text(encoding="utf-8"))
        best: tuple[int, str] | None = None
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.lineno <= line <= (node.end_lineno or node.lineno):
                    if best is None or node.lineno > best[0]:
                        best = (node.lineno, node.name)
        assert best is not None, f"{rel_path.name}:{line} 不在任何函数内"
        return best[1]

    def test_candidates_present_and_enclosing_func(self):
        """15 条候选全部在位且所属函数未漂移。"""
        for rel, line, fn_name, _bucket in self.CANDIDATES:
            p = BEPKG / rel
            handler = self._handler_at(p, line)
            actual = self._enclosing(p, line)
            assert actual == fn_name, (
                f"{rel}:{line} 所属函数漂移：期望 {fn_name}，实际 {actual}"
            )
            assert handler.type is not None, f"{rel}:{line} 裸 except"

    def test_wiring_only_at_validate_mime_type(self):
        """接线点唯一：`_validate_mime_type`。

        反向钉：其余 14 条的 handler 内**不得**出现 `record_silent_degradation`
        —— 可观测设施自身故障（S）/ 不可达（P）/ fail-closed（G）/ 脏数据（D）
        接线即假设施。
        """
        for rel, line, fn_name, _bucket in self.CANDIDATES:
            src = self._read(rel)
            handler = self._handler_at(BEPKG / rel, line)
            seg = ast.get_source_segment(src, handler) or ""
            has = "record_silent_degradation" in seg
            if fn_name in self.WIRED_FUNCS:
                assert has, f"{rel}:{line} ({fn_name}) 接线消失"
            else:
                assert not has, (
                    f"{rel}:{line} ({fn_name}) 出现了接线 —— "
                    "不可达/自报/脏数据/fail-closed 路径接线即假设施，裁定需重估"
                )

    def test_mime_wiring_location_literal_pinned(self):
        """接线 location 字面量带引号完整匹配（第二十六批 `_typo` 教训）。"""
        src = self._read(self.UU_REL)
        assert f'record_silent_degradation("{self.LOCATION}")' in src, (
            f"`{self.LOCATION}` 接线 location 消失或被改写"
        )

    def test_clamav_sibling_interlock(self):
        """同族互锁：第十一批的 ClamAV fail-open 接线仍在。

        它与本批接线语义完全相同（安全校验被跳过 ⇒ 「未校验按已校验处理」）。
        若它消失，本批接线的互锁锚点就没了，裁定需重估。
        """
        fss = self._read("app/services/file_security_service.py")
        assert f'record_silent_degradation(\n                "{self.CLAMAV_SIBLING}"' in fss or (
            f'"{self.CLAMAV_SIBLING}"' in fss
        ), f"同族互锁锚点 {self.CLAMAV_SIBLING} 消失"

    def test_degradation_and_fire_forget_share_metrics_source(self):
        """结构钉：`record_silent_degradation` 与 fire_forget 同走 app.core.metrics。

        degradation.py 内部就是 `from app.core.metrics import
        silent_degradation_total` ⇒ 当 metrics 子系统不可用时，用它去观测
        「metrics 采集失败」是同源失效（第二十九批禁止的假设施）。
        """
        src = self._read("app/core/degradation.py")
        tree = ast.parse(src)
        imported = False
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "app.core.metrics":
                imported = any(alias.name == "silent_degradation_total" for alias in node.names)
        assert imported, "degradation.py 不再从 app.core.metrics 取计数器 ⇒ S 型判据需重估"

        ffm = self._read(self.FFM_REL)
        tree2 = ast.parse(ffm)
        ffm_imports_metrics = any(
            isinstance(n, ast.ImportFrom) and n.module == "app.core.metrics"
            for n in ast.walk(tree2)
        )
        assert ffm_imports_metrics, "fire_forget_metrics 不再依赖 app.core.metrics ⇒ 判据需重估"

    def test_runtime_e1_mime_unavailable_is_fail_closed(self, monkeypatch):
        """E1 运行时：MIME 校验设施不可用时**拒绝上传**（fail-closed）。

        2026-11 安全整改反转：旧行为是静默跳过并与成功态同形；现要求降级态
        与成功态**明显不同形**（无 url、有 error 且文案指明暂不可用）。
        对照组（MIME 与扩展名不匹配）仍必须被拒 —— 否则断言是恒真的
        （第二十九批 M3 假绿的教训：断言必须能分辨实现差异）。
        """
        import asyncio
        import importlib
        import io
        import tempfile

        mod = importlib.import_module("app.api.v1.user_upload")

        class _FakeUpload:
            def __init__(self, name: str, payload: bytes) -> None:
                self.filename = name
                self._buf = io.BytesIO(payload)

            async def read(self, n: int = -1) -> bytes:
                return self._buf.read(n)

            async def seek(self, offset: int) -> int:
                return self._buf.seek(offset)

        async def _drive() -> dict:
            with tempfile.TemporaryDirectory() as td:
                base = pathlib.Path(td)
                (base / "1").mkdir()
                f = _FakeUpload("a.png", b"\x89PNG\r\n\x1a\n" + b"0" * 64)
                return await mod._process_batch_file(f, "image", base, "1", 1)

        monkeypatch.setattr(
            mod, "process_uploaded_file", lambda path, category: (True, "stub"), raising=True
        )

        monkeypatch.setattr(mod.magic, "from_buffer", lambda *a, **k: "image/png")
        ok_shape = asyncio.run(_drive())

        def _boom(*a, **k):
            raise mod.magic.MagicException("libmagic database unavailable")

        monkeypatch.setattr(mod.magic, "from_buffer", _boom)
        degraded_shape = asyncio.run(_drive())

        monkeypatch.setattr(mod.magic, "from_buffer", lambda *a, **k: "text/plain")
        mismatch = asyncio.run(_drive())

        assert "url" in ok_shape and "error" not in ok_shape, f"正常态应成功：{ok_shape}"
        assert "url" not in degraded_shape and "error" in degraded_shape, (
            f"降级态必须 fail-closed 拒绝（不得返回 url）：{degraded_shape}"
        )
        assert "暂不可用" in degraded_shape["error"], (
            f"降级态文案应指明校验设施不可用：{degraded_shape}"
        )
        assert "error" in mismatch and "url" not in mismatch, (
            f"对照组（MIME 不匹配）必须被拒，否则 E1 是恒真断言：{mismatch}"
        )

    def test_runtime_e2_fire_forget_same_source_failure(self):
        """E2 运行时：metrics 不可用时，接线设施与 fire_forget **同时失效**。

        必须清 `sys.modules` 缓存 —— 只插 `sys.meta_path` 拦截器挡不住已在
        缓存里的 `app.core.metrics`（第三十一批屏蔽法的补充教训）。
        """
        import importlib
        import sys

        ffm = importlib.import_module("app.core.fire_forget_metrics")
        metrics_mod = importlib.import_module("app.core.metrics")
        deg = importlib.import_module("app.core.degradation")
        counter = metrics_mod.silent_degradation_total

        probe_loc = "probe.batch33.same_source"

        def _read() -> float:
            for labels, value in counter.collect():
                if labels.get("location") == probe_loc:
                    return float(value)
            return 0.0

        before = _read()

        class _Blocker:
            def find_spec(self, fullname, path=None, target=None):  # noqa: ANN001
                if fullname == "app.core.metrics":
                    raise ImportError("metrics subsystem unavailable (simulated)")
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
                raise AssertionError("阻断未生效 ⇒ E2 是假证据")

            ffm.record_scheduled("probe")  # 静默（可观测设施自身故障）
            deg.record_silent_degradation(probe_loc)  # 静默（同源失效）
        finally:
            sys.meta_path.remove(blocker)
            sys.modules.update(saved)

        after = _read()
        assert after == before, (
            f"metrics 不可用时接线设施不应产生计数（{before} -> {after}）—— "
            "它与 fire_forget 同走 app.core.metrics，接线即恒 0 假设施"
        )

    def test_runtime_e3_optional_deps_delivered(self):
        """E3 结构钉 + 运行时：P 型五条的可选依赖在交付形态下齐备。"""
        import importlib

        for modname, attr in (
            ("sqlalchemy.exc", "DBAPIError"),
            ("asyncpg", "PostgresConnectionError"),
            ("fastapi", "HTTPException"),
            ("scipy.stats", "ks_2samp"),
        ):
            mod = importlib.import_module(modname)
            assert hasattr(mod, attr), f"{modname}.{attr} 缺失 ⇒ P 型裁定需重估"

        req = self._read("requirements.txt")
        compose = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
        for token in ("asyncpg>=", "sqlalchemy[asyncio]>=", "scipy>="):
            assert token in req, f"requirements.txt 缺 {token} ⇒ P 型判据需重估"
        assert "postgresql+asyncpg://" in compose, "交付形态不用 asyncpg ⇒ 判据需重估"

    def test_runtime_e4_job_store_dirty_skips_only_itself(self):
        """E4 运行时：脏 `created_at` 只跳过自己（D 型，混合输入实测）。"""
        import importlib
        from datetime import datetime, timedelta, timezone

        for modname, job_cls in (
            ("app.services.pdf_job_store", "PdfJob"),
            ("app.services.excel_job_store", "ExcelJob"),
        ):
            mod = importlib.import_module(modname)
            store = mod.__dict__[modname.rsplit(".", 1)[-1] + "_store"] if (
                modname.rsplit(".", 1)[-1] + "_store" in mod.__dict__
            ) else mod.__dict__[modname.rsplit(".", 1)[-1]]
            job = mod.__dict__[job_cls]
            old = (
                datetime.now(timezone.utc) - timedelta(seconds=mod.JOB_TTL_SECONDS + 60)
            ).isoformat()
            fresh = datetime.now(timezone.utc).isoformat()
            store._jobs = {
                "dirty": job("dirty", "completed", "u", 1, "not-a-timestamp"),
                "expired1": job("expired1", "completed", "u", 1, old),
                "expired2": job("expired2", "completed", "u", 1, old),
                "alive": job("alive", "running", "u", 1, fresh),
            }
            store._cleanup_expired()
            left = sorted(store._jobs)
            assert "dirty" in left, f"{modname}: 脏条目应保留"
            assert "expired1" not in left and "expired2" not in left, (
                f"{modname}: 正常过期条目必须被清理，实际剩余={left}"
            )
            assert "alive" in left, f"{modname}: 未过期条目不应被清理"

    def test_runtime_e5_smtp_retry_exhausted_raises(self, monkeypatch):
        """E5 运行时：`_send_smtp` 重试耗尽后**抛**异常（V 型，非自愈后继续）。

        分类器按 sleep+retry 把它粗判 R；但函数末尾 `raise last_exc` 使失败
        显式传播到上层（`send_password_reset_email` 转 `ValueError`）⇒
        失败态与正常态**不同形**，不满足接线判据。
        """
        import asyncio
        import importlib
        import smtplib
        import time
        from email.message import EmailMessage

        mod = importlib.import_module("app.services.email_service")
        svc = mod.EmailService.__new__(mod.EmailService)

        monkeypatch.setattr(mod, "_get_thread_smtp", lambda: None, raising=True)
        monkeypatch.setattr(mod, "_close_thread_smtp", lambda: None, raising=True)

        def _boom():
            raise smtplib.SMTPServerDisconnected("smtp down")

        monkeypatch.setattr(mod, "_create_thread_smtp", _boom, raising=True)
        monkeypatch.setattr(time, "sleep", lambda _s: None, raising=True)

        raised = None
        try:
            svc._send_smtp(EmailMessage())
        except BaseException as exc:  # noqa: BLE001 - 探针
            raised = exc
        assert isinstance(raised, smtplib.SMTPException), (
            f"_send_smtp 重试耗尽后必须把异常抛给上层（V 型），实际={raised!r}"
        )
        asyncio.run(asyncio.sleep(0))  # 保持本用例为同步语义下的事件循环无残留

    def test_document_registration(self):
        """文档登记：P2_13「一之三十四」节 + P2_11 附录第三十三批条目。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "## 一之三十四、" in doc13, "P2_13 缺少「一之三十四」节标题"
        for token in (
            "user_upload.py",
            "fire_forget_metrics.py",
            "db_breaker.py",
            "drift_detector.py",
            "email_service.py",
            self.LOCATION,
            "W=99 / X=119",
        ):
            assert token in doc13, f"P2_13 第三十三批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第三十三批" in doc11, "P2_11 附录缺少第三十三批条目"

class TestP235Round13Batch34Wiring:
    """第三十四批：10 个文件 12 条 —— 1 条接线 + 11 条不接线。

    挑簇口径（本批**再换信号**）：第三十三批用的「basename 在裁定文档 0 次」
    口径已耗尽（剔除当批 12 文件后剩 0 条），且它这次是**反向失效**：
    `cache.py`/`reports.py`/`inference.py` 这类短名被文档别处的同名串命中 ⇒
    假负。本批改用 **函数名级零记载 − 第二十至三十三批已处理簇**，并逐簇
    人工核对，剔除两个大簇（它们函数名级都零记载，但早已整簇裁过）：
      * `core/model_engine/predict.py` 9 条 —— 第十二批接线 3 + 第二十一批
        剩余 6 条全部裁定不接（其中 8 条本来就是 W）。
      * `services/canary_fallback_monitor.py` 5 条 —— 第九批整簇裁过。
    （与第三十三批那次同向验证：`tasks/pdf_report.py` 的三个函数在文档中
    确有记载，故它不应进候选。）

    裁定（分类器现场重算见 `verify_p2_35_batch34_candidates.py`，MISSING=0）：
      - `aggregate.py:38` `_parse_detail_json` —— **X → W（本批唯一接线）**。
        判据全部是可客断言的：
        ① **同形性**：L37 明文 `return _json_loads(detail_json) if detail_json
        else {}` ⇒ 损坏与「本来就没有 detail」返回**完全相同的 `{}`**；
        ② **假数据**：脏条目**没有被跳过**，而是被两个消费点渲染成一条真实
        记录（flush 里是 acquired=0 的假记录、AM 同步里是
        operation=unknown/duration_ms=0 的假行），且 `totals` 被静默低估；
        ③ **可达性**：`OperationLog.detail` 是 `Text, nullable=True` 且**没有
        JSON 合法性 CHECK 约束**（同表其他四列都有 CHECK 作对照）⇒ 非 JSON
        文本可入库（与第二十一批 scaler「模型文件有意不入库」相反）；
        ④ **同族互锁**：同文件 `_fetch_lock_memory_stats` 已于第六批接线，
        语义相同（读失败 ⇒ 0 值假数据被当真实展示）。
      - `aggregate.py:484` `_fetch_lock_memory_stats` —— **W 复核**（第六批）。
      - `dedup.py:97` —— **M 型**：已有专用计数器
        `alert_detail_parse_failed_total.inc(1, stage="dedup")`，且实测真涨
        （第二十五批纪律：M 型裁定前必须运行时实测计数器活着）。
      - `dedup.py:105` —— **S 型**：它保护的是那个专用计数器本身，且该计数器
        走 `app.core.metrics`，与 `record_silent_degradation` **同源** ⇒
        接线即恒 0 假设施。
      - `inference.py:350` `_publish_to_prometheus` —— **P 型不可达**：九个
        Gauge 全部定义在 `metrics.py`（交付形态齐备），唯一残留触发路径是
        「Gauge 被改名/删除」这类代码缺陷；且它内部 `from app.core import
        metrics` 与接线设施同源（第二十九条「环境状态 ≠ 交付形态」的对称用法）。
      - `kill_switch.py:109` `_record_degraded` —— **S 型**：可观测设施自身
        （`kill_switch_degraded_total`），与主判定路径同源。
      - `stop_persist:364` / `stop_auto_rollback_monitor:136` —— **K 型**
        （CancelledError 是预期控制流）。
      - `stop_auto_rollback_monitor:138` —— **C 型**（停止监控的清理路径，
        已有 `logger.warning(..., exc_info=True)` 自报）。
      - `admin.py:619` `_stream_csv` —— **S 型**：审计日志回填失败有
        `logger.exception` + `log_id=` 定位键 ⇒ 服务端有可追溯痕迹。
      - `rate_limit.py:142` —— **F 型**：回退到原始签名是**保守**行为（不是
        「未校验按已校验」的放行），且有 debug 自报。
      - `rate_limit.py:198` —— **正常控制流**：限流正常生效 → 统一 429 响应，
        不是降级。

    桶计数：W 99→100、X 119→118，总数 334 不变。
    """

    AGG_REL = "app/services/observability/aggregate.py"
    DEDUP_REL = "app/monitoring/dedup.py"
    INF_REL = "app/core/model_engine/inference.py"
    KS_REL = "app/core/kill_switch.py"
    RAR_REL = "app/services/registry_auto_rollback.py"
    ADMIN_REL = "app/api/v1/admin.py"
    RL_REL = "app/core/rate_limit.py"

    # (文件, 行号, 所属函数, 裁定桶)
    CANDIDATES = [
        (AGG_REL, 38, "_parse_detail_json", "W"),
        (AGG_REL, 484, "_fetch_lock_memory_stats", "W"),
        (DEDUP_REL, 97, "should_send", "M"),
        (DEDUP_REL, 105, "should_send", "S"),
        (INF_REL, 350, "_publish_to_prometheus", "P"),
        (INF_REL, 364, "stop_persist", "K"),
        (KS_REL, 109, "_record_degraded", "S"),
        (RAR_REL, 136, "stop_auto_rollback_monitor", "K"),
        (RAR_REL, 138, "stop_auto_rollback_monitor", "C"),
        (ADMIN_REL, 619, "_stream_csv", "S"),
        (RL_REL, 142, "decorator", "F"),
        (RL_REL, 198, "__call__", "F"),
    ]

    # 两个 W 项：本批接线 + 第六批复核
    WIRED_LINES = {(AGG_REL, 38), (AGG_REL, 484)}

    LOCATION = "services.observability.aggregate.detail_json_parse_failed"
    SIBLING = "services.observability.aggregate.lock_stats_unavailable"

    # `_publish_to_prometheus` 里被 `set()` 的九个 Gauge（P 型判据的前提）
    INFERENCE_GAUGES = (
        "model_cache_size",
        "model_uptime_seconds",
        "model_high_critical_ratio",
        "model_high_critical_count",
        "model_fallback_count",
        "model_fallback_rate",
        "model_experimental_hit_count",
        "model_experimental_miss_count",
        "model_structured_total",
    )

    # ---- 辅助 ----------------------------------------------------------

    @staticmethod
    def _tree(rel: str) -> ast.AST:
        return ast.parse((BEPKG / rel).read_text(encoding="utf-8"))

    @staticmethod
    def _handler_at(rel: str, line: int) -> ast.ExceptHandler:
        tree = ast.parse((BEPKG / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.lineno == line:
                return node
        raise AssertionError(f"{rel}:{line} 处没有 except handler（行号漂移）")

    @staticmethod
    def _enclosing(rel: str, line: int) -> str:
        tree = ast.parse((BEPKG / rel).read_text(encoding="utf-8"))
        best: tuple[int, str] | None = None
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.lineno <= line <= (node.end_lineno or node.lineno):
                    if best is None or node.lineno > best[0]:
                        best = (node.lineno, node.name)
        assert best is not None, f"{rel}:{line} 不在任何函数内"
        return best[1]

    # ---- 存在性 / 反向钉 ------------------------------------------------

    def test_candidates_present_and_enclosing_func(self):
        """12 条候选全部在位且所属函数未漂移。"""
        for rel, line, fn_name, _bucket in self.CANDIDATES:
            handler = self._handler_at(rel, line)
            actual = self._enclosing(rel, line)
            assert actual == fn_name, (
                f"{rel}:{line} 所属函数漂移：期望 {fn_name}，实际 {actual}"
            )
            assert handler.type is not None, f"{rel}:{line} 裸 except"

    def test_wiring_only_at_the_two_aggregate_handlers(self):
        """块级反向钉：接线只允许出现在本文件这两个 handler 内。

        其余 10 条（M/S/P/K/C/F/正常控制流）接线即假设施或重复计数。
        """
        for rel, line, fn_name, _bucket in self.CANDIDATES:
            src = (BEPKG / rel).read_text(encoding="utf-8")
            handler = self._handler_at(rel, line)
            seg = ast.get_source_segment(src, handler) or ""
            has = "record_silent_degradation" in seg
            if (rel, line) in self.WIRED_LINES:
                assert has, f"{rel}:{line} ({fn_name}) 接线消失"
            else:
                assert not has, (
                    f"{rel}:{line} ({fn_name}) 出现了接线 —— "
                    "M/S/P/K/C/F 路径接线即假设施或重复计数，裁定需重估"
                )

    def test_wiring_location_literal_pinned(self):
        """接线 location 字面量带引号完整匹配（第二十六批 `_typo` 教训）。"""
        src = (BEPKG / self.AGG_REL).read_text(encoding="utf-8")
        assert f'"{self.LOCATION}"' in src, f"`{self.LOCATION}` 接线 location 消失或被改写"

    def test_sibling_interlock_lock_stats_still_wired(self):
        """同族互锁：第六批接线的 `_fetch_lock_memory_stats` 仍在。

        它与本批接线语义完全相同（读失败 ⇒ 0 值假数据被当真实数据展示）。
        """
        src = (BEPKG / self.AGG_REL).read_text(encoding="utf-8")
        assert f'"{self.SIBLING}"' in src, f"同族互锁锚点 {self.SIBLING} 消失"

    # ---- 结构钉（裁定前提）----------------------------------------------

    def test_detail_column_is_unconstrained_text(self):
        """E3 结构钉：`OperationLog.detail` 是无 JSON 约束的 Text 列。

        若有朝一日给它加了 JSON 合法性 CHECK，损坏就不再可达，本批 X→W 的
        判据前提消失 ⇒ 该断言会红，裁定必须重估（对称于第二十一批 scaler）。
        """
        src = (BEPKG / "app/models/admin.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        annotation = None
        checks: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == "OperationLog":
                for stmt in node.body:
                    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                        if stmt.target.id == "detail":
                            annotation = ast.unparse(stmt.annotation)
                    if isinstance(stmt, ast.Assign) and any(
                        isinstance(t, ast.Name) and t.id == "__table_args__"
                        for t in stmt.targets
                    ):
                        for elt in ast.walk(stmt.value):
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                if "ck_operation_logs" in elt.value:
                                    checks.append(elt.value)
        assert annotation is not None and "str | None" in annotation, (
            f"detail 列类型变了：{annotation}"
        )
        assert len(checks) >= 3, f"OperationLog 的 CHECK 约束消失 ⇒ 对照失效：{checks}"
        assert not any("detail" in c.lower() for c in checks), (
            f"detail 列已被 CHECK 约束 ⇒ 损坏不可达，接线判据需重估：{checks}"
        )

    def test_inference_gauges_all_defined_in_metrics(self):
        """P 型结构钉：`_publish_to_prometheus` 依赖的九个 Gauge 全部齐备。

        这是「不可达」判据的**前提**：若某个 Gauge 从 metrics.py 消失，
        `_publish_to_prometheus` 就会抛 AttributeError，P 型裁定必须重估。
        """
        src = (BEPKG / "app/core/metrics.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        defined = {
            t.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign)
            for t in node.targets
            if isinstance(t, ast.Name)
        }
        missing = [g for g in self.INFERENCE_GAUGES if g not in defined]
        assert not missing, (
            f"metrics.py 缺少 Gauge {missing} ⇒ `_publish_to_prometheus` 的 "
            "except 变为可达，P 型裁定需重估"
        )

    def test_dedup_uses_dedicated_counter(self):
        """M 型结构钉：dedup 走专用计数器且形态正确（`inc(1, stage=...)`）。

        自研 Counter 没有 `.labels()` 链式 API；写错会被 except 静默吞掉
        （第二十二批死计数器事故）。
        """
        tree = self._tree(self.DEDUP_REL)
        ok = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "inc" and isinstance(node.func.value, ast.Name):
                    if node.func.value.id == "alert_detail_parse_failed_total":
                        ok = True
        assert ok, "dedup 不再使用专用计数器 ⇒ M 型裁定需重估"

    # ---- 运行时证据 ------------------------------------------------------

    @staticmethod
    def _session(rows):
        class _Result:
            def __init__(self, r):
                self._r = r

            def all(self):
                return self._r

        class _Session:
            def __init__(self, r):
                self._r = r

            async def execute(self, stmt):  # noqa: ANN001 - 桩
                return _Result(self._r)

        return _Session(rows)

    def test_runtime_e1_flush_records_are_fake_and_totals_undercounted(self):
        """E1 运行时：损坏条目 = 0 值假记录 + 累计低估（不是被跳过）。

        对照组（正常条目）必须产出真实值 —— 否则本断言是恒真的
        （第二十九批 M3 假绿教训）。
        """
        import asyncio
        import importlib
        import json as _json
        from datetime import datetime, timezone

        mod = importlib.import_module("app.services.observability.aggregate")
        good = _json.dumps(
            {"acquired": 7, "skipped": 1, "fallback": 2, "errors": 0, "instance_id": "i-1"}
        )
        good2 = _json.dumps(
            {"acquired": 3, "skipped": 0, "fallback": 0, "errors": 1, "instance_id": "i-2"}
        )
        now = datetime.now(timezone.utc)
        flushes, totals = asyncio.run(
            mod._fetch_recent_flushes(
                self._session([("{broken", now), (good, now), (good2, now), (None, now)])
            )
        )

        # (a) 脏条目与「无 detail」条目逐字段同形
        cmp_keys = ("acquired", "skipped", "fallback", "errors", "instance_id")
        blanks = [r for r in flushes if r["instance_id"] is None]
        assert len(blanks) == 2, f"应有损坏+缺失两条 0 值记录，实际 {len(blanks)}"
        for k in cmp_keys:
            assert blanks[0][k] == blanks[1][k], f"损坏/缺失在 {k} 上不同形"

        # (b) 脏条目没有被跳过（D 型反例的分水岭）
        assert len(flushes) == 4, f"脏条目被跳过了？实际 {len(flushes)} 条"

        # (c) 假数据：totals 只统计到正常的两条
        assert totals["acquired"] == 10, f"累计 acquired 应为 10，实际 {totals['acquired']}"

        # (d) 对照组：正常条目输出真实值 ⇒ 断言有区分力
        real = [r for r in flushes if r["instance_id"] == "i-1"][0]
        assert real["acquired"] == 7 and real["fallback"] == 2, f"对照组失真：{real}"

    def test_runtime_e2_failure_rows_are_unknown_fakes(self):
        """E2 运行时：AM 同步消费点渲染出 unknown/0 假行。"""
        import asyncio
        import importlib
        import json as _json
        from datetime import datetime, timezone

        from app.models.admin import OperationLog

        mod = importlib.import_module("app.services.observability.aggregate")
        cond = [OperationLog.action_type == "am_sync_failed"]
        good = _json.dumps(
            {"operation": "sync", "error": "timeout", "duration_ms": 120, "am_silence_id": 9}
        )
        now = datetime.now(timezone.utc)
        out = asyncio.run(
            mod._fetch_am_sync_failures(
                self._session([("{broken", now), (good, now)]), cond, OperationLog.action_type
            )
        )

        fake = [r for r in out if r["operation"] == "unknown"][0]
        assert fake["error"] == "unknown" and fake["duration_ms"] == 0
        real = [r for r in out if r["operation"] == "sync"][0]
        assert real["duration_ms"] == 120 and real["am_silence_id"] == 9

        # 与「本来就没 detail」同形
        only_bad = asyncio.run(
            mod._fetch_am_sync_failures(
                self._session([("{broken", now)]), cond, OperationLog.action_type
            )
        )
        only_none = asyncio.run(
            mod._fetch_am_sync_failures(
                self._session([(None, now)]), cond, OperationLog.action_type
            )
        )
        for k in ("operation", "error", "duration_ms", "am_silence_id"):
            assert only_bad[0][k] == only_none[0][k], f"损坏/缺失在 {k} 上不同形"

    def test_runtime_e3_parser_really_raises_on_broken_input(self):
        """E3 运行时：解析器确实对损坏输入抛 ⇒ except 可达。"""
        import importlib

        common = importlib.import_module("app.services.observability._common")
        raised = None
        try:
            common._json_loads("{broken json")
        except Exception as exc:  # noqa: BLE001 - 探针
            raised = exc
        assert raised is not None, "解析器对损坏输入不抛 ⇒ except 不可达"

    def test_runtime_e4_dedup_counter_really_increments(self):
        """E4 运行时：dedup 的专用计数器真的会涨（M 型的硬前提）。"""
        import importlib

        counter = importlib.import_module("app.core.metrics").alert_detail_parse_failed_total

        def _read() -> float:
            for labels, value in counter.collect():
                if labels.get("stage") == "dedup":
                    return float(value)
            return 0.0

        before = _read()
        counter.inc(1, stage="dedup")
        assert _read() == before + 1, "专用计数器没涨 ⇒ 死计数器，M 型裁定需重估"

    def test_runtime_e5_wiring_counter_really_increments(self):
        """E5 运行时：接线后 `silent_degradation_total` 真的 +1。

        自研 Counter 读值走 `collect()`（无 `.labels()`），按自研形态读。
        """
        import importlib

        metrics = importlib.import_module("app.core.metrics")
        agg = importlib.import_module("app.services.observability.aggregate")
        counter = metrics.silent_degradation_total

        def _read() -> float:
            for labels, value in counter.collect():
                if labels.get("location") == self.LOCATION:
                    return float(value)
            return 0.0

        before = _read()
        assert agg._parse_detail_json("{broken json") == {}
        assert _read() == before + 1, "接线后计数没涨 ⇒ 假设施"

    def test_document_registration(self):
        """文档登记：P2_13「一之三十五」节 + P2_11 附录第三十四批条目。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "## 一之三十五、" in doc13, "P2_13 缺少「一之三十五」节标题"
        for token in (
            "observability/aggregate.py",
            "monitoring/dedup.py",
            "model_engine/inference.py",
            "core/kill_switch.py",
            "registry_auto_rollback.py",
            "api/v1/admin.py",
            "core/rate_limit.py",
            self.LOCATION,
            "W=100 / X=118",
        ):
            assert token in doc13, f"P2_13 第三十四批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第三十四批" in doc11, "P2_11 附录缺少第三十四批条目"
