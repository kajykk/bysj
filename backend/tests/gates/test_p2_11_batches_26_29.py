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
BE = REPO / "backend/app"
BEPKG = REPO / "backend"
DOCS = REPO / "docs"
AUDIT = DOCS / "P2_11_ROUND11_AUDIT.md"

_LOCATOR_PATH = BEPKG / "tests" / "tools" / "p2_11_handler_locator.py"
_spec = importlib.util.spec_from_file_location("_p2_11_handler_locator_26_29", _LOCATOR_PATH)
assert _spec is not None and _spec.loader is not None
_locator = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_locator)
_locate_except_handler = _locator.locate_except_handler


class TestP235Round13Batch26Declined:
    """第十三轮第二十六批：#35 **纯裁定批**（0 接线，W=97 / X=119 不变，
    `app/core/model_engine/loading.py` 收口）。

    挑簇器列 loading.py 7 条。逐条存在性核查后的真实库存：

    - **本批首次书面裁定的 3 条**（往批从未钉过）：
      1. **L244 `_incr_model_fallback` 指标 inc 失败（S 型）**——失败的是
         **指标采集通道自身**；P0 (2026-09-24) 注释已定性：变更前的 debug
         被提到 warning，因为「指标递增失败时 Grafana 降级率曲线会变平
         （运维看到降级率 0%），若日志同时静默则两种情况都不可见」。**日志
         侧盲区已被 2026-10-05 的升级补齐**（warning + exc_info=True）。
         注意此函数是第二批两次接线（L82 侧车 / L429 adapter）的 M 型
         理由来源；它自身失败只影响曲线形状，不改变任何调用方返回值。
      2. **L288 `preload` PermissionError** 3. **L294 `preload` OSError**
         ——**消费点已接线（V/M 混合型）**：`predict_structured` 的模型加载
         try **只捕获 `(FileNotFoundError, ValueError)`**（AST 实测，本文件
         该函数的全部 handler 就这两条），PermissionError / 一般 OSError
         **不被捕获 → 向调用方传播**；而主消费方 `risk_service_assessment`
         对该调用包了 `except Exception` 并已接
         `services.risk_service_assessment.structured_predict_fallback`
         （第二批接线），且返回 dict 自带 `"error": str(exc)` 与
         `"model_used": "heuristic_fallback"`。⇒ 真正导致用户可见结果降级的
         那一刻**已被计数**，预热期再加一次会重复计数。
    - **往批已裁、本批复核维持 4 条**：`_get_expected_hash` L82（V 型，
      P0-6 三态可区分）、`_load_adapter` L429（M 型 + 见证接线
      `adapter.pkl_fallback`）、`_load_model` L596（设计内 Hub 回退 +
      见证接线 `keras_compat_load_failed`）、`_patch_simple_imputer` L712
      （补丁失败后续 transform 可见 AttributeError）——第十九批
      `TestP235Round13Batch19Declined` 已钉，此处只做**记账一致性复核**。

    运行时三条：① preload 内 `_load_model` 抛 PermissionError → 循环继续、
    **零接线调用**（防与消费点重复计数）+ critical 日志文明；② 同型 OSError；
    ③ `predict_structured` 对该异常**真的向上抛**（pytest.raises 实证）。
    """

    LD_REL = "core/model_engine/loading.py"
    RS_REL = "services/risk_service_assessment.py"
    PT_REL = "core/model_engine/predict_structured.py"

    PRELOAD_WIRED_LOCS = (
        "core.model_engine.loading.preload.missing_file",
        "core.model_engine.loading.preload.failed",
    )
    PRELOAD_OS_HANDLERS = (288, 294)
    CONSUMER_LOC = "services.risk_service_assessment.structured_predict_fallback"

    @staticmethod
    def _read(rel: str) -> str:
        return (BE / rel).read_text(encoding="utf-8-sig")

    @staticmethod
    def _handlers_of(src: str, tree, funcname: str) -> dict[int, str]:
        """返回 {handler 起始行: 源码片段}，按 enclosing function 定位。"""
        span = None
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == funcname:
                span = (node.lineno, node.end_lineno or node.lineno)
                break
        assert span is not None, f"找不到函数 {funcname}（锚点漂移 = 闸门失效）"
        out = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and span[0] <= node.lineno <= span[1]:
                out[node.lineno] = ast.get_source_segment(src, node) or ""
        return out

    def test_incr_model_fallback_metric_channel_not_wired(self):
        """L244（S 型）：指标采集通道自身失败不得接线；日志侧盲区必须仍在补位。"""
        src = self._read(self.LD_REL)
        tree = ast.parse(src)
        hs = self._handlers_of(src, tree, "_incr_model_fallback")
        hit = [line for line, seg in hs.items() if "model_fallback_total inc failed" in seg]
        assert len(hit) == 1, f"_incr_model_fallback 目标 handler 数 {len(hit)}，期望 1（锚点漂移）"
        seg = hs[hit[0]]
        assert "record_silent_degradation" not in seg, (
            "_incr_model_fallback 指标 inc 失败已接线 —— S 型裁定须重审"
        )
        # 见证钉：2026-10-05 把 debug 提到 warning 以补齐指标侧盲区 + 堆栈
        assert "logger.warning(" in seg, "warning 级升级消失 —— S 型前提失效"
        assert "exc_info=True" in seg, "exc_info 消失 —— 指标侧盲区失去补位"
        # 见证钉：专用计数器本身仍被调用（M 型理由来源没被拆掉）
        fn_seg = ""
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_incr_model_fallback":
                fn_seg = ast.get_source_segment(src, node) or ""
        assert "model_fallback_total.inc(" in fn_seg, "专用计数器调用消失 —— M 型前提失效"

    def test_preload_oserror_pair_not_wired(self):
        """L288/L294（V/M 混合）：不得接线；两对见证必须仍在。"""
        src = self._read(self.LD_REL)
        tree = ast.parse(src)
        hs = self._handlers_of(src, tree, "preload")
        for line in self.PRELOAD_OS_HANDLERS:
            assert line in hs, f"preload L{line} handler 不在（行号漂移 = 闸门失效）"
            seg = hs[line]
            assert "record_silent_degradation" not in seg, (
                f"preload L{line} 已接线 —— 消费点已接线，重复计数须重审"
            )
            assert "logger.critical(" in seg, f"preload L{line} 的 critical 日志消失"
            assert "NON-RECOVERABLE" in seg, f"preload L{line} 的不可恢复定性消失"
        # 互锁：同函数 FileNotFoundError / 兜底 Exception 两条**仍在接线**
        wired_src = ""
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.lineno in hs:
                s = ast.get_source_segment(src, node) or ""
                if "record_silent_degradation" in s:
                    wired_src += s
        for loc in self.PRELOAD_WIRED_LOCS:
            # 同上：子串匹配会被 `_typo` 变异绕过，按带引号的字面量核对
            assert f'"{loc}"' in wired_src, f"preload 的见证接线 {loc} 消失 —— 精细钉前提失效"

    def test_consumer_already_wired_and_oserror_propagates(self):
        """消费点见证：① `predict_structured` 只捕获 (FileNotFoundError,
        ValueError) ⇒ PermissionError / 一般 OSError 向调用方传播；
        ② 主消费方 `risk_service_assessment` 已对该调用接了专用 location
        并在返回 dict 里显式 error / heuristic_fallback。"""
        # ① 结构证据：该函数全部 handler 的捕获类型
        src = self._read(self.PT_REL)
        tree = ast.parse(src)
        fn_seg = ""
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "predict_structured":
                fn_seg = ast.get_source_segment(src, node) or ""
        assert fn_seg, "找不到 predict_structured（锚点漂移）"
        caught = set()
        for node in ast.walk(ast.parse(fn_seg)):
            if isinstance(node, ast.ExceptHandler) and node.type is not None:
                t = node.type
                names = [e.id for e in t.elts] if isinstance(t, ast.Tuple) else [getattr(t, "id", "")]
                caught.update(names)
        assert caught == {"FileNotFoundError", "ValueError"}, (
            f"predict_structured 捕获类型变为 {sorted(caught)} —— "
            "PermissionError 若被吞，L288/L294 的「向调用方传播」前提失效"
        )

        # ② 消费点接线仍在 + 返回形态显式（定位包住该调用的 Try，再取其 handler）
        rs = self._read(self.RS_REL)
        rs_tree = ast.parse(rs)
        target = None
        for node in ast.walk(rs_tree):
            if not isinstance(node, ast.Try):
                continue
            body = "".join(ast.get_source_segment(rs, s) or "" for s in node.body)
            if "await model_engine.predict_structured(" in body:
                assert len(node.handlers) == 1, "该 try 的 handler 数不为 1（锚点漂移）"
                target = node.handlers[0]
                break
        assert target is not None, (
            "risk_service_assessment 包 predict_structured 的 except Exception 消失 —— "
            "V/M 混合裁定前提失效"
        )
        seg = ast.get_source_segment(rs, target) or ""
        # 注意：必须按**带引号的字面量**核对（子串匹配会被 `_typo` 之类
        # 的变异绕过 —— 第二十六批 M2 实锤）
        assert f'"{self.CONSUMER_LOC}"' in seg, f"消费点接线 {self.CONSUMER_LOC} 消失"
        assert '"model_used": "heuristic_fallback"' in seg, "返回形态不再显式标注降级"
        assert '"error": str(exc)' in seg, "返回结果不再携带 error 字段"

    def test_runtime_preload_oserror_no_double_count(self, caplog):
        """运行时：preload 内 `_load_model` 抛 PermissionError / OSError →
        循环继续（不中断预热）、**零接线调用**（防与消费点重复计数）、
        critical 日志文明。"""
        import importlib
        import logging

        ld = importlib.import_module("app.core.model_engine.loading")
        me_mod = importlib.import_module("app.core.model_engine")

        calls: list[tuple] = []
        orig_sd = ld.record_silent_degradation
        orig_ids = me_mod.model_engine.PRELOAD_IDS

        def _record(*args, **kwargs):  # noqa: ANN002, ANN003
            calls.append((args, kwargs))

        ld.record_silent_degradation = _record  # patch **使用方命名空间**（第七批教训）
        me_mod.model_engine.PRELOAD_IDS = ["probe_model_for_batch26"]
        caplog.set_level(logging.CRITICAL)
        try:
            for exc_cls in (PermissionError, OSError):
                def _boom(self, model_id, _cls=exc_cls):  # noqa: ANN001, ANN002
                    raise _cls("probe: batch26 disk/permission failure")

                setattr(type(me_mod.model_engine), "_load_model", _boom)
                try:
                    me_mod.model_engine.preload()  # 不得抛出
                finally:
                    delattr(type(me_mod.model_engine), "_load_model")
        finally:
            ld.record_silent_degradation = orig_sd
            me_mod.model_engine.PRELOAD_IDS = orig_ids

        assert calls == [], (
            f"preload 的 OSError 族分支调用了通用计数器（{calls}）—— "
            "与消费点 structured_predict_fallback 重复计数，裁定须重审"
        )
        assert any("NON-RECOVERABLE" in r.message for r in caplog.records), (
            "critical 日志未出现 —— 「仍能型号化地notify运维」的前提失效"
        )

    async def test_runtime_oserror_propagates_from_predict(self, monkeypatch):
        """运行时：`predict_structured` 对 PermissionError 不捕获，真的向调用方抛。"""
        import importlib

        pytest = importlib.import_module("pytest")
        me_mod = importlib.import_module("app.core.model_engine")
        engine = me_mod.ModelEngine()

        async def _boom(model_id):  # noqa: ANN001
            raise PermissionError("probe: batch26 permission denied")

        monkeypatch.setattr(engine, "_load_model_async", _boom)
        # 完整 14 特征：否则 routing 会在「信息不足」处提前 return，走不到加载
        features = {
            "age": 22, "gender": 1, "study_year": 3, "cgpa": 3.5,
            "stress_level": 3, "sleep_duration": 7, "social_support": 4,
            "financial_pressure": 2, "family_history": 0,
            "academic_pressure": 3, "exercise_frequency": 2,
            "anxiety": 2, "panic_attack": 0, "treatment_seeking": 1,
        }
        with pytest.raises(PermissionError):
            await engine.predict_structured(features)

    def test_previously_ruled_loading_items_still_unwired(self):
        """记账一致性：第十九批已裁的 loading 4 条仍是未接线状态
        （本批不重复钉，只做跨批口径复核）。"""
        src = self._read(self.LD_REL)
        tree = ast.parse(src)
        # (函数名, 该藏仍需存在的锚点)
        checks = (
            ("_get_expected_hash", "无法解析侧车校验文件"),
            ("_patch_simple_imputer", "SimpleImputer _fill_dtype patch failed"),
            ("_load_adapter", '_incr_model_fallback("v1.24_adapter", "load_failed")'),
            ("_load_model", "无本地缓存"),
        )
        for funcname, anchor in checks:
            fn_seg = ""
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == funcname:
                    fn_seg = ast.get_source_segment(src, node) or ""
                    break
            assert fn_seg, f"找不到 {funcname}（锚点漂移）"
            assert anchor in fn_seg, f"{funcname} 的行为锚点 {anchor!r} 消失"
        # 这四条里只有 _load_adapter/_load_model 的同函数其它路径接线了——
        # 见证必须与第十九批口径一致（不能凭空多出也不能消失）
        for loc in (
            "core.model_engine.loading.adapter.pkl_fallback",
            "core.model_engine.loading.keras_compat_load_failed",
        ):
            assert f'"{loc}"' in src, f"第十九批见证接线 {loc} 消失 —— 跨批口径不一致"

    def test_doc_registered_batch26(self):
        """文档登记：P2_13「一之二十七」节（结构钉）含本批裁定关键标识；
        P2_11 附录含第二十六批条目；纯裁定批账实一致 W=97 / X=119 维持。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "## 一之二十七、" in doc13, (
            "P2_13 缺少第二十六批（一之二十七）**节标题**（结构断言：正文提及不算）"
        )
        for token in (
            "loading.py", "_incr_model_fallback", "preload",
            "structured_predict_fallback", "predict_structured",
            "S 型", "FileNotFoundError, ValueError", "NON-RECOVERABLE",
        ):
            assert token in doc13, f"P2_13 第二十六批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第二十六批" in doc11, "P2_11 附录缺少第二十六批条目"
        assert "loading" in doc11, "P2_11 附录第二十六批条目缺少文件名"
        assert "W=97 / X=119" in doc13, "第二十六批为纯裁定批，累计状态应维持 W=97 / X=119"

class TestP235Round13Batch27Declined:
    """第二十七批：app/core/sentry.py 6 条 + app/api/v1/metrics.py 5 条。

    两簇在往批审计文档中**完全无裁定记载**（sentry 此前只在「scheduler 里的
    Sentry 调用点」语境被裁过，metrics.py 的 5 个 _set_* 采集器从未逐条裁过），
    属真正的新库存而非行号平移。分类器现场重算 11 条全判 S（两文件均在
    SELF_REPORT_FILES 里），本批逐条独立复核后维持不接线，桶计数不变。

    ROUND_39：`init_sentry` docstring 增 5 行（返回值契约），三个 sentry
    handler 行号整体 +5（103/148/163 → 107/153/168）；接线裁定与文案不变。
    """

    SENTRY_REL = "app/core/sentry.py"
    METRICS_REL = "app/api/v1/metrics.py"

    # 裁定不接线的 11 处（文件, 行号, 所属函数）
    TARGETS = (
        (SENTRY_REL, 107, "init_sentry"),
        (SENTRY_REL, 153, "capture_exception"),
        (SENTRY_REL, 168, "capture_message"),
        (SENTRY_REL, 27, "_extract_status_code"),
        (SENTRY_REL, 36, "_extract_status_code"),
        (SENTRY_REL, 47, "_extract_status_code"),
        (METRICS_REL, 84, "_set_breaker_metrics"),
        (METRICS_REL, 96, "_set_db_pool_metrics"),
        (METRICS_REL, 117, "_set_model_fallback_metric"),
        (METRICS_REL, 136, "_set_mttr_metrics"),
        (METRICS_REL, 152, "_set_slo_metrics"),
    )

    def _read(self, rel: str) -> str:
        return (BEPKG / rel).read_text(encoding="utf-8")

    @staticmethod
    def _handler_at(src: str, line: int):
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.lineno == line:
                return node
        return None

    def test_eleven_handlers_exist_and_not_wired(self):
        """存在性核查 + 反向钉：11 处 handler 均在原位且均未接线。"""
        for rel, line, fn_name in self.TARGETS:
            src = self._read(rel)
            handler = self._handler_at(src, line)
            assert handler is not None, f"{rel}:{line} handler 消失或位移"
            seg = ast.get_source_segment(src, handler) or ""
            assert "record_silent_degradation" not in seg, (
                f"{rel}:{line}（{fn_name}）被接线 —— 第二十七批裁定为不接线，"
                "若改判需先更新审计文档并同步桶计数棘轮"
            )
            assert "silent_degradation_total" not in seg, (
                f"{rel}:{line}（{fn_name}）出现直调式 silent_degradation_total 计数"
            )

    def test_sentry_handlers_keep_warning_anchors(self):
        """sentry 三处 SDK 层 handler 的 warning 文案仍在（诊断侧留痕）。"""
        src = self._read(self.SENTRY_REL)
        for line, token in (
            (107, '"sentry_sdk not available, skipping Sentry initialization"'),
            (153, '"sentry_sdk not available, exception not captured"'),
            (168, '"sentry_sdk not available, message not captured"'),
        ):
            handler = self._handler_at(src, line)
            assert handler is not None, f"sentry.py:{line} handler 消失"
            seg = ast.get_source_segment(src, handler) or ""
            assert token in seg, f"sentry.py:{line} 的 warning 文案消失：{token}"

    def test_extract_status_code_keeps_three_paths(self):
        """_extract_status_code 三条 ValueError/TypeError handler 的设计行为见证。

        既有 tests/test_sentry.py::TestExtractStatusCode 已钉「非数值 status code
        → None」，本批复核三条 `pass` 路径未被裁掉（裁掉任一条会让该测试红）。
        """
        src = self._read(self.SENTRY_REL)
        tree = ast.parse(src)
        fn = None
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_extract_status_code":
                fn = node
                break
        assert fn is not None, "_extract_status_code 函数消失"
        handlers = [n for n in ast.walk(fn) if isinstance(n, ast.ExceptHandler)]
        assert len(handlers) == 3, f"_extract_status_code handler 数变为 {len(handlers)}，应为 3"
        for node in handlers:
            types = ast.unparse(node.type)
            assert types == "(ValueError, TypeError)", f"捕获类型漂移为 {types}"
            seg = ast.get_source_segment(src, node) or ""
            assert seg.strip().endswith("pass"), "三条 handler 应为 `pass` 后继续下一路径"
        # 三条路径各自的取值键仍在（按 AST 的字符串实参断言，不受引号风格影响）
        wanted = {"response_status_code", "http.status_code", "http.response.status_code"}
        got = set()
        for node in ast.walk(fn):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                got.add(node.args[0].value)
        assert wanted <= got, f"三条路径的取值键缺失：缺 {sorted(wanted - got)}"
        assert "return None" in ast.unparse(fn), "最终 return None 消失"

    def test_metrics_collectors_keep_warning_anchors(self):
        """metrics.py 五个 _set_* 采集器的 warning 文案仍在。"""
        src = self._read(self.METRICS_REL)
        for line, token in (
            (84, '"%s circuit metric collection failed: %s"'),
            (96, '"db_pool_size metric collection failed: %s"'),
            (117, '"model_fallback_rate metric collection failed: %s"'),
            (136, '"mttr metric collection failed: %s"'),
            (152, '"slo metric collection failed: %s"'),
        ):
            handler = self._handler_at(src, line)
            assert handler is not None, f"metrics.py:{line} handler 消失"
            seg = ast.get_source_segment(src, handler) or ""
            assert token in seg, f"metrics.py:{line} 的 warning 文案消失：{token}"

    def test_redis_collector_keeps_fail_visible_paradigm(self):
        """文件内正确范式互锁：_set_redis_metrics 失败时把状态编码进指标值。

        这是 metrics.py 里唯一「失败被显式编码」的采集器（L108
        `redis_circuit_state.set(2)`），与五处只 warning 的采集器形成对照。
        若有人把 set(2) 改成纯 warning，本钉会红 —— 那会把「Redis 不可达」
        从可观测降为静默。
        """
        src = self._read(self.METRICS_REL)
        tree = ast.parse(src)
        fn = None
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_set_redis_metrics":
                fn = node
                break
        assert fn is not None, "_set_redis_metrics 函数消失"
        handler = None
        for node in ast.walk(fn):
            if isinstance(node, ast.ExceptHandler):
                handler = node
                break
        assert handler is not None, "_set_redis_metrics 的 except handler 消失"
        seg = ast.get_source_segment(src, handler) or ""
        assert "redis_circuit_state.set(2)" in seg, (
            "失败时的 redis_circuit_state.set(2) 消失 —— "
            "Redis 不可达将从可观测退化为静默"
        )
        assert "logger" not in seg, (
            "该 handler 应只设指标不记日志（对照范式），出现 logger 说明形态漂移"
        )

    def test_runtime_init_sentry_failure_records_skipped(self):
        """运行时：SDK 不可导入时 /health/startup 把 init_sentry 记为 skipped。

        ROUND_39 关闭了第二十七批记录的独立待办信号：此前两条降级路径正常
        return，record_step_sync 因此记 ok（运维无法区分「已初始化」与「压根
        没启用」）；现在 init_sentry 返回 False、main._init_sentry 返回 SKIPPED，
        状态如实降为 skipped。批次裁定（S 型、不接 silent_degradation）不变。
        """
        import builtins
        import importlib
        import sys

        ss = importlib.import_module("app.core.startup_status")
        sentry_mod = importlib.import_module("app.core.sentry")
        main_mod = importlib.import_module("app.main")

        real_import = builtins.__import__

        def _blocked(name, *a, **k):
            if name == "sentry_sdk" or name.startswith("sentry_sdk."):
                raise ImportError("probe: sentry_sdk blocked")
            return real_import(name, *a, **k)

        saved = {k: v for k, v in sys.modules.items() if k.startswith("sentry_sdk")}
        for k in saved:
            del sys.modules[k]
        builtins.__import__ = _blocked
        try:
            ss.record_step_sync(
                "init_sentry",
                lambda: main_mod._init_sentry(),
                fatal=False,
            )
        finally:
            builtins.__import__ = real_import
            for k in [m for m in sys.modules if m.startswith("sentry_sdk")]:
                del sys.modules[k]
            sys.modules.update(saved)

        rec = ss.startup_status.components["init_sentry"]
        assert rec.status == "skipped", (
            f"init_sentry 启动状态为 {rec.status!r}，应为 skipped —— "
            "若回到 ok，说明 ROUND_39 的显式降级信号被撤销"
        )
        assert rec.error_type == "", "skipped 不应有 error_type"

    def test_runtime_extract_status_code_non_numeric_returns_none(self):
        """运行时：非数值 status code 三条路径都返回 None（既有设计行为见证）。"""
        import importlib

        sentry_mod = importlib.import_module("app.core.sentry")
        extract = sentry_mod._extract_status_code

        assert extract({"request": {"response_status_code": "not-a-number"}}) is None
        assert extract({"tags": {"http.status_code": "bad"}}) is None
        assert extract(
            {"contexts": {"trace": {"tags": {"http.response.status_code": []}}}}
        ) is None
        # 对照：合法值仍能提取（证明不是「一律返回 None」的退化实现）
        assert extract({"request": {"response_status_code": 500}}) == 500

    def test_existing_sentry_tests_still_pin_design_behavior(self):
        """往批既有测试互锁：三处关键设计行为测试仍在且钉住预期语义。"""
        test_src = (BEPKG / "tests" / "test_sentry.py").read_text(encoding="utf-8")
        for token in (
            "def test_sdk_import_failure_does_not_raise",
            "def test_extract_handles_invalid_code_gracefully",
            "def test_5xx_always_retained",
        ):
            assert token in test_src, f"既有设计行为测试消失：{token}"
        main_src = self._read("app/main.py")
        assert 'record_step_sync("init_sentry", _init_sentry, fatal=False)' in main_src, (
            "main.py 的 init_sentry 启动登记（fatal=False）消失 —— "
            "「不抛出以免阻断启动」的前提失效"
        )
        assert "# R-006: sentry 初始化失败不影响启动 (仅监控降级)" in main_src, (
            "R-006 设计注释消失"
        )

    def test_document_registration(self):
        """文档登记：P2_13「一之二十八」节 + P2_11 附录第二十七批条目。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "## 一之二十八、" in doc13, "P2_13 缺少「一之二十八」节标题"
        for token in (
            "sentry.py",
            "api/v1/metrics.py",
            "init_sentry",
            "_set_redis_metrics",
            "S 型",
        ):
            assert token in doc13, f"P2_13 第二十七批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第二十七批" in doc11, "P2_11 附录缺少第二十七批条目"
        assert "sentry" in doc11, "P2_11 附录第二十七批条目缺少文件名"
        assert "W=97 / X=119" in doc13, "第二十七批为纯裁定批，累计状态应维持 W=97 / X=119"

class TestP235Round13Batch28Declined:
    """第二十八批：`core/model_engine/fallback.py` 5 条 +
    `services/observability_exporter.py` 4 条（新库存）+ `monitoring/notifier.py` 5 条（复核）。

    两簇在 P2_11/P2_13 两份审计文档中**零裁定记载**：
    - `fallback.py` 的 4 个 `_incr_model_fallback` inc 失败点—— M 型先例只裁过
      `model_engine/loading.py` L244 与 `predict.py` 侧调用点，从未裁过 fallback.py 自身；
    - `observability_exporter.py` 全文从未被逐条裁过。
    `notifier.py` 5 条已在 P2_13 §1.25 + §一之十一⑤⑥ 逐条裁过，本批作**复核**。

    分类器现场重算14 条**全部不在 X 桶**（D1 + S5 + K1 + R2 + X5*，其中 notifier
    5 条的 X 是分类器粗排、文档已裁V/C 型），⇒ 纯裁定批，桶计数 W=97/X=119 不变。

    本批最关键的运行时发现（E1）：`fallback.py` 四处外层 except 的**唯一可达路径是
    import 失败**—— `_incr_model_fallback` 内层已`except Exception` 全捕获、自身永不外抛
    （E1b 实测）。故这 4 条不是"S 型自报失败"而是 **P 型（特性探测）/ 运行期不可达**，
    分类器粗排需修正。这是「源码字面量在 ≠ 运行时活着」纪律的又一次应用。
    """

    FB_REL = "app/core/model_engine/fallback.py"
    OE_REL = "app/services/observability_exporter.py"
    NT_REL = "app/monitoring/notifier.py"
    LD_REL = "app/core/model_engine/loading.py"

    # 裁定不接线的 14 处（文件, 行号, 所属函数, 裁定桶）
    TARGETS = (
        #新库存：fallback.py 5 条
        (FB_REL, 81, "_finite", "D"),
        (FB_REL, 171, "_structured_heuristic_fallback", "P"),
        (FB_REL, 199, "_text_heuristic_fallback", "P"),
        (FB_REL, 233, "_anxiety_only_fallback", "P"),
        (FB_REL, 300, "_physiological_heuristic_fallback", "P"),
        # 新库存：observability_exporter.py 4 条
        (OE_REL, 136, "stop", "K"),
        (OE_REL, 150, "_wait_for_db_ready", "R"),
        (OE_REL, 168, "_loop", "R"),
        (OE_REL, 206, "_record_export_failure", "S"),
        # 复核：notifier.py 5 条（P2_13 §1.25 / §一之十一⑤⑥ 已裁）
        (NT_REL, 198, "send", "V"),
        (NT_REL, 287, "send", "V"),
        (NT_REL, 342, "send", "V"),
        (NT_REL, 413, "_dispatch", "V"),
        (NT_REL, 455, "_write_channel_log", "C"),
    )

    def _read(self, rel: str) -> str:
        return (BEPKG / rel).read_text(encoding="utf-8")

    @staticmethod
    def _handler_at(src: str, line: int):
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.lineno == line:
                return node
        return None

    def test_fourteen_handlers_exist_and_not_wired(self):
        """存在性核查 + 块级反向钉：14 处 handler 均在原位且均未接线。"""
        for rel, line, fn_name, bucket in self.TARGETS:
            src = self._read(rel)
            handler = self._handler_at(src, line)
            assert handler is not None, f"{rel}:{line} handler 消失或位移"
            seg = ast.get_source_segment(src, handler) or ""
            assert "record_silent_degradation" not in seg, (
                f"{rel}:{line}（{fn_name}，裁定 {bucket} 型）被接线 —— "
                "第二十八批裁定为不接线，若改判需先更新审计文档并同步桶计数棘轮"
            )
            assert "silent_degradation_total" not in seg, (
                f"{rel}:{line}（{fn_name}）出现直调式 silent_degradation_total 计数"
            )

    def test_fallback_import_line_present_in_four_sites(self):
        """fallback.py 四处 inc 失败点的**唯一可达路径**是 import 失败（E1 判据）。

        每处的 try 块首行必须是 `from app.core.model_engine.loading import
        _incr_model_fallback` —— 这是 E1c 实证的唯一可达入口。若有人把 import
        提到 try 之外（或删除），四处 except 将彻底不可达，本批 P 型判据需重估。
        """
        src = self._read(self.FB_REL)
        tree = ast.parse(src)
        for line in (171, 199, 233, 300):
            handler = self._handler_at(src, line)
            assert handler is not None, f"fallback.py:{line} handler 消失"
            # handler 所属 try 的 body：向上找最近的 Try.body
            owner = None
            for node in ast.walk(tree):
                if isinstance(node, ast.Try) and any(
                    h is handler or h.lineno == handler.lineno for h in node.handlers
                ):
                    owner = node
                    break
            assert owner is not None, f"fallback.py:{line} 找不到所属 try 块"
            first = owner.body[0]
            unparsed = ast.unparse(first)
            assert unparsed == (
                "from app.core.model_engine.loading import _incr_model_fallback"
            ), f"fallback.py:{line} try 块首行漂移为 {unparsed!r}"

    def test_incr_model_fallback_inner_handler_keeps_full_capture(self):
        """loading.py `_incr_model_fallback` 内层必须仍是全捕获（E1b 的判据来源）。

        E1b 实测：把 `model_fallback_total.inc` 打成必炸，`_incr_model_fallback`
        仍未外抛 ⇒ fallback.py 四处外层 except 运行期不可达。本钉锁住「内层全捕获」
        这一前提；若有人把内层 except 改成 `raise`，四处外层 except 变为唯一防线，
        裁定需重估。
        """
        src = self._read(self.LD_REL)
        tree = ast.parse(src)
        fn = None
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_incr_model_fallback":
                fn = node
                break
        assert fn is not None, "_incr_model_fallback 函数消失"
        handlers = [n for n in ast.walk(fn) if isinstance(n, ast.ExceptHandler)]
        assert len(handlers) == 1, f"内层 handler 数变为 {len(handlers)}，应为 1"
        h = handlers[0]
        assert ast.unparse(h.type) == "Exception", (
            f"内层捕获类型漂移为 {ast.unparse(h.type)} —— 非全捕获则外层 except 可达"
        )
        hseg = ast.get_source_segment(src, h) or ""
        assert "logger.warning" in hseg, "内层 warning 消失（指标侧盲区）"
        assert "raise" not in ast.unparse(h), "内层若重新抛出，E1 判据失效"

    def test_runtime_e1_incr_counter_grows_and_never_raises(self):
        """E1 运行时：专用计数器真涨（0.0 → 1.0），且 inc 必炸时不外抛。

        这是第二十二批纪律「M 型裁定前必须运行时实测专用计数器真的活着」的又一次执行：
        `model_fallback_total` 是第二/十九批多条 M 型裁定的「已有专用计数器」前提。
        """
        import importlib

        import pytest

        from app.core.metrics import model_fallback_total

        loading = importlib.import_module("app.core.model_engine.loading")

        def cval(**labels: str) -> float:
            for got, value in model_fallback_total.collect():
                if got == labels:
                    return value
            return 0.0

        before = cval(model="b28_probe", reason="b28_reason")
        loading._incr_model_fallback("b28_probe", "b28_reason")
        after = cval(model="b28_probe", reason="b28_reason")
        assert after == before + 1, (
            f"model_fallback_total 未真涨：{before} -> {after} —— "
            "若恒为 0，所有引用它的 M 型裁定前提失效（第二十二批事故重演）"
        )

        real_inc = model_fallback_total.inc
        model_fallback_total.inc = lambda **kw: (_ for _ in ()).throw(
            RuntimeError("b28: inc boom")
        )
        try:
            loading._incr_model_fallback("b28_probe", "b28_reason")
        except RuntimeError as exc:
            pytest.fail(f"_incr_model_fallback 外抛了 {exc} —— P 型判据失效")
        finally:
            model_fallback_total.inc = real_inc

    def test_runtime_e1c_fallback_survives_blocked_import(self):
        """E1c 运行时：屏蔽 loading import 后四条回退路径仍返回同形结果。

        证明「外层 except 触发时降级链仍完整」—— 返回结构、降级标记均与正常态一致，
        调用方从返回值看不出指标丢失。
        """
        import asyncio
        import builtins
        import importlib

        fallback = importlib.import_module("app.core.model_engine.fallback")
        fb = fallback.FallbackMixin()

        class _Analyzer:
            def analyze(self, text: str):
                return {"heuristic_sentiment_score": -0.3}

        fb.text_analyzer = _Analyzer()  # type: ignore[attr-defined]
        fb._score_to_level = lambda s: "low"  # type: ignore[attr-defined]
        fb._incr_fallback = lambda: None  # type: ignore[attr-defined]

        real_import = builtins.__import__

        def _blocked(name, *a, **k):
            if name == "app.core.model_engine.loading":
                raise ImportError("b28: loading blocked")
            return real_import(name, *a, **k)

        builtins.__import__ = _blocked
        try:
            out = fb._text_heuristic_fallback("我今天心情很好")
        finally:
            builtins.__import__ = real_import

        assert out["prediction"] in (0, 1), f"返回结构应与正常态同形，实际={out}"
        assert out["model_used"] == "text_heuristic_fallback", "降级标记应保留"
        # 对照：正常态仍能算（证明不是「一律返回 None」的退化实现）
        normal = fb._text_heuristic_fallback("我今天心情很好")
        assert normal["model_used"] == out["model_used"]
        assert normal["sentiment_score"] == out["sentiment_score"]

    def test_runtime_e2_backoff_does_not_lose_counter_delta(self):
        """E2 运行时：退避重试期间新增的告警不会永久丢失（R 型判据的硬证据）。

        `_safe_set_alert_total` 失败时**不推进** `_prev_total_fired`，故下轮
        delta = total_fired - prev 把跳过期间一并计入。这是第二十四批 R 型
        判据（「自愈是否丢失外部输入」）在 exporter 上的应用。
        """
        import asyncio
        import importlib
        import importlib.util

        obs = importlib.import_module("app.services.observability")
        # conftest 的 autouse fixture 把模块属性 ObservabilityExporter 换成了
        # MagicMock（避免真实 60s 调度）⇒ 按文件路径重新加载一份拿真类。
        spec = importlib.util.spec_from_file_location(
            "_b28_exporter_real",
            BEPKG / "app" / "services" / "observability_exporter.py",
        )
        assert spec is not None and spec.loader is not None
        real_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(real_mod)
        from app.core.metrics import observability_alert_total

        def cval(**labels: str) -> float:
            for got, value in observability_alert_total.collect():
                if got == labels:
                    return value
            return 0.0

        exp = real_mod.ObservabilityExporter()
        exp._counter_initialized = True
        exp._prev_total_fired = 100
        real_trend = obs._compute_trend

        async def _boom(*a, **k):
            raise RuntimeError("b28: trend failed")

        obs._compute_trend = _boom
        try:
            before = cval(severity="total")
            asyncio.run(exp._safe_set_alert_total(None, None, None))  # type: ignore[arg-type]
            assert exp._prev_total_fired == 100, (
                f"失败轮不应推进基线，实际={exp._prev_total_fired} —— "
                "若推进了，退避期间的告警增量将永久丢失，R 型判定需推翻"
            )
            assert cval(severity="total") == before, "失败轮不应递增 Counter"
        finally:
            obs._compute_trend = real_trend

        async def _ok(*a, **k):
            return {"by_status": {"firing": 130, "resolved": 0}}

        obs._compute_trend = _ok
        try:
            before = cval(severity="total")
            asyncio.run(exp._safe_set_alert_total(None, None, None))  # type: ignore[arg-type]
            delta = cval(severity="total") - before
            assert delta == 30, (
                f"恢复轮 delta={delta}，应为 30 —— 小于 30 说明退避期间新增告警丢失"
            )
        finally:
            obs._compute_trend = real_trend
            exp._counter_initialized = False

    def test_exporter_backoff_and_no_advance_baseline_pinned(self):
        """结构钉：`_safe_set_alert_total` 的基线推进必须在失败点之后（E2 的源码形态）。

        若有人把 `self._prev_total_fired = total_fired` 提到 `_compute_trend` 之前，
        失败轮会推进基线 ⇒ 退避期间的告警增量永久丢失（本钉会红）。
        """
        src = self._read(self.OE_REL)
        tree = ast.parse(src)
        fn = None
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.AsyncFunctionDef)
                and node.name == "_safe_set_alert_total"
            ):
                fn = node
                break
        assert fn is not None, "_safe_set_alert_total 函数消失"
        trend_line = None
        assign_line = None
        for node in ast.walk(fn):
            if isinstance(node, ast.Call):
                func = node.func
                name = getattr(func, "attr", None) or getattr(func, "id", None)
                if name == "_compute_trend" and trend_line is None:
                    trend_line = node.lineno
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if (
                        isinstance(tgt, ast.Attribute)
                        and tgt.attr == "_prev_total_fired"
                        and assign_line is None
                    ):
                        assign_line = node.lineno
        assert trend_line is not None, "找不到 _compute_trend 调用"
        assert assign_line is not None, "找不到 _prev_total_fired 赋值"
        assert trend_line < assign_line, (
            f"_compute_trend（L{trend_line}）应早于基线赋值（L{assign_line}）—— "
            "顺序颠倒会让失败轮推进基线"
        )
        # 失败计数走专用计数器 observability_export_errors_total（S 型自报）
        seg = ast.get_source_segment(src, fn) or ""
        assert "self._record_export_failure(" in seg, "失败计数落点消失"
        rec = self._read(self.OE_REL)
        assert 'metrics.observability_export_errors_total.inc(metric=metric)' in rec, (
            "专用失败计数器 observability_export_errors_total 调用消失"
        )

    def test_runtime_e3_notifier_failure_is_explicit_and_audited(
        self, monkeypatch
    ):
        """E3 运行时：通道失败既进 results（False）又落 alert_channel_failed 审计。

        这是 notifier.py 5 条复核的 V 型判据（③）与 C 型判据（⑤）的硬证据：
        失败被如实呈现给调用方，不是静默。

        注意必须用 monkeypatch 替换 `notifier.record_audit`：直接赋值不还原会
        污染同进程后续测试（实测会让 tests/test_notifier.py 四条通道审计用例红）。
        """
        import asyncio
        import importlib

        notifier = importlib.import_module("app.monitoring.notifier")

        calls: list[dict] = []

        async def _fake_record_audit(db, **kw):
            calls.append(kw)

        monkeypatch.setattr(notifier, "record_audit", _fake_record_audit)

        class _Boom:
            name = "probe"

            def is_configured(self) -> bool:
                return True

            def send(self, payload) -> bool:
                raise RuntimeError("b28: channel boom")

        payload = notifier.AlertPayload(
            rule="B28Rule", severity="P1", status="firing", message="probe"
        )
        results = asyncio.run(
            notifier.CompositeNotifier([_Boom()]).send(payload, db=object())  # type: ignore[arg-type]
        )

        assert results == {"probe": False}, f"results 应显式携带失败，实际={results}"
        assert len(calls) == 1, f"应写 1 条通道审计，实际={len(calls)}"
        assert calls[0]["action"] == "alert_channel_failed", (
            f"审计动作漂移为 {calls[0]['action']}"
        )
        detail = calls[0]["detail"]
        assert detail["channel"] == "probe"
        assert detail["error"] == "b28: channel boom", "错误信息未落审计 detail"

    def test_notifier_review_keeps_callers_explicit(self):
        """复核钉：notifier 两个调用点仍显式处理失败（不因本批复核而被改写）。

        - `escalation._escalate_alert` 的 send except 已接
          `record_silent_degradation("monitoring.escalation.notify_failed")`
          （第二十四批接线），本批复核确认该接线仍在；
        - `alerts._handle_active_alert` 的 send except 返回 `notify_failed=1`
          并由 webhook 响应 `notify_failed` 字段承载（V 型）。
        """
        esc = self._read("app/monitoring/escalation.py")
        assert (
            'record_silent_degradation("monitoring.escalation.notify_failed")' in esc
        ), "escalation.notify_failed 接线消失（第二十四批已接，本批复核）"
        al = self._read("app/api/v1/alerts/__init__.py")
        assert "notify_failed" in al, "webhook notify_failed 显式计数消失"
        assert "return 1, 0, 1" in al, "_handle_active_alert 的失败返回形态漂移"
        nt = self._read(self.NT_REL)
        assert 'action_type = "alert_channel_sent" if success else "alert_channel_failed"' in nt, (
            "通道审计的成功/失败二态消失"
        )

    def test_document_registration(self):
        """文档登记：P2_13「一之二十九」节 + P2_11 附录第二十八批条目。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "## 一之二十九、" in doc13, "P2_13 缺少「一之二十九」节标题"
        for token in (
            "model_engine/fallback.py",
            "observability_exporter.py",
            "monitoring/notifier.py",
            "P 型",
            "E1b",
            "E2",
        ):
            assert token in doc13, f"P2_13 第二十八批登记缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "第十三轮第二十八批" in doc11, "P2_11 附录缺少第二十八批条目"
        assert "fallback.py" in doc11, "P2_11 附录第二十八批条目缺少文件名"
        assert "W=97 / X=119" in doc13, "第二十八批为纯裁定批，累计状态应维持 W=97 / X=119"

class TestP235Round13Batch29Declined:
    """第二十九批：`app/core/otel.py` 7 条 + `app/api/v1/model_predict/_common.py` 6 条。

    两簇在 P2_10/P2_11/P2_13 三份审计文档中**函数名级零记载**（口径见
    `tests/tools/probe_p2_35_batch29_unjudged.py`：以「函数名是否被文档登记」
    为裁定单位——比文件名更细，也不受短名误命中影响）：otel.py 的
    `_check_otel_available` / `init_otel` / `_instrument_fastapi` /
    `_instrument_sqlalchemy` / `_instrument_redis` / `instrument_app` /
    `shutdown_otel` 七个名字一次都没出现过；_common.py 的五个
    `_generate_*_factors` / `_save_assessment_sync` 同样零记载。

    分类器现场重算13 条：S 3 + P 4 + D 5 + **W 1**（`_common.py:193`
    `_save_assessment_sync` 已由第六批接线，本批复核）⇒ 纯裁定批，
    桶计数 W=97/X=119 不变。

    本批最关键的两条发现（均为**部署形态优先**判据的应用）：
    - **E1 `otel_enabled` 是死配置**（第二十九批时点的事实，**ROUND_42 已接线
      改判**）：当时全仓 AST 零消费点，`main.py:_init_otel` 只透传
      `settings.otlp_endpoint`（默认 `""`），从不读 `otel_enabled`。
      ROUND_42 给 `init_otel` 新增 `enabled` 形参并在装配前判定，main 透传
      `enabled=settings.otel_enabled`；本类 E1 钉同步反转为「消费点集合
      恰好等于唯一交付位置」，见 `test_otel_enabled_consumers_locked`。
    - **E2 依赖门在交付形态下是「开」的**（第三十批修正）。`requirements.lock`
      里 `opentelemetry-api==1.45.0` 的 `# via` 是 **fastapi** ⇒ 任何装了
      fastapi 的环境（含 CI）`import opentelemetry` 都成功，
      `_check_otel_available()` 返回 **True**。真正的默认阻断是
      `otlp_endpoint` 默认空串 ⇒ `init_otel` 在 endpoint 空分支提前 return。
      **一旦运维显式配置 endpoint，外层 except 真实可达**
      （sdk/exporter 缺失 ⇒ ImportError 被 `except Exception` 捕获）。
      ⇒ 7 条裁定修正为：**外层 except = V 型可达**（返回 FAILED + warning，
      失败如实上报），**其余 6 条 = P 型不可达**（三处 `_instrument_*`
      在 `_otel_initialized = True` 之后才调用；`instrument_app` /
      `shutdown_otel` 被 `if not _otel_initialized: return` 闸门保护）。
      **ROUND_42 前提重估**：开关默认 False 后，main 路径的默认阻断前移到
      `enabled` 判定；endpoint 空分支在 main 路径下退化为不可达，但库级
      直接调用（`enabled` 默认 True）仍可达。依赖门与可达性结论不变。
    - **E3** `main.py:_init_otel` 丢弃 `init_otel` 返回值 ⇒
      `/health/startup` 把失败记为 `ok`（与第二十七批 `init_sentry` 同型，
      第二次出现该信号）。**ROUND_40 已修复**：三态契约 + 模块级映射，
      本类运行时见证已反转为 failed / skipped（见下文）。
    """

    OTEL_REL = "app/core/otel.py"
    COMMON_REL = "app/api/v1/model_predict/_common.py"
    MAIN_REL = "app/main.py"
    CFG_REL = "app/core/config.py"

    # 裁定明细13 处（文件, 行号, 所属函数, 裁定桶）
    TARGETS = (
        (OTEL_REL, 193, "init_otel", "S"),  # ROUND_42 +43（enabled/资源属性）
        (OTEL_REL, 211, "_instrument_fastapi", "P"),
        (OTEL_REL, 226, "_instrument_sqlalchemy", "P"),
        (OTEL_REL, 240, "_instrument_redis", "P"),
        (OTEL_REL, 263, "instrument_app", "P"),
        (OTEL_REL, 265, "instrument_app", "S"),
        (OTEL_REL, 288, "shutdown_otel", "S"),
        (COMMON_REL, 193, "_save_assessment_sync", "W"),  # 第六批已接，复核（2026-11 最新评估锁改造后 −8 行）
        (COMMON_REL, 270, "_generate_structured_factors", "D"),
        (COMMON_REL, 326, "_generate_physio_factors", "D"),
        (COMMON_REL, 342, "_generate_physio_factors", "D"),
        (COMMON_REL, 358, "_generate_physio_factors", "D"),
        (COMMON_REL, 374, "_generate_physio_factors", "D"),
    )

    # 复核维持「已接线」的 1 处（第六批）
    WIRED_TARGET = (COMMON_REL, 193)

    # 同函数存在多个历史候选/额外 handler 时，用裁定行为锚点消歧。
    ANCHORS = {
        (OTEL_REL, 263): "except ImportError",
        (OTEL_REL, 265): "FastAPI instrumentation failed",
        (COMMON_REL, 193): "assessment_save_schedule_failed",
        (COMMON_REL, 270): "continue",
    }

    def _read(self, rel: str) -> str:
        return (BEPKG / rel).read_text(encoding="utf-8")

    def _handler(self, rel: str, line: int, fn_name: str):
        peers = [
            old_line
            for candidate_rel, old_line, candidate_fn, _bucket in self.TARGETS
            if candidate_rel == rel and candidate_fn == fn_name
        ]
        return _locate_except_handler(
            BEPKG / rel,
            line,
            fn_name,
            peer_lines=peers,
            anchors=self.ANCHORS.get((rel, line), ()),
        )

    def test_thirteen_handlers_exist(self):
        """存在性核查：13 处候选均能按函数语义与顺序/锚点找到。"""
        assert len(self.TARGETS) == 13
        for rel, line, fn_name, bucket in self.TARGETS:
            handler = self._handler(rel, line, fn_name)
            assert handler is not None, (
                f"{rel}:{line}（{fn_name}）handler 消失或位移"
            )

    def test_twelve_declined_handlers_not_wired(self):
        """块级反向钉：裁定不接线的 12 处均无接线（含直调式计数器禁现）。

        `WIRED_TARGET`（`_common.py:193`）不在此列——它已由第六批接线。
        """
        declined = [
            target for target in self.TARGETS
            if (target[0], target[1]) != self.WIRED_TARGET
        ]
        assert len(declined) == 12
        for rel, line, fn_name, bucket in declined:
            src = self._read(rel)
            handler = self._handler(rel, line, fn_name)
            seg = ast.get_source_segment(src, handler) or ""
            assert "record_silent_degradation" not in seg, (
                f"{rel}:{line}（{fn_name}，裁定 {bucket} 型）被接线 —— "
                "第二十九批裁定为不接线，若改判需先更新审计文档并同步桶计数棘轮"
            )
            assert "silent_degradation_total" not in seg, (
                f"{rel}:{line}（{fn_name}）出现直调式 silent_degradation_total 计数"
            )

    def test_common_schedule_failure_stays_wired(self):
        """互锁钉：`_common.py:193` 的第六批接线仍在且location 字面量完整。

        接线判据（第六批）：fire-and-forget 调度失败 ⇒ 评估结果永久丢失，
        调用方早已返回 200、用户侧无感 ⇒ 真降级，必须计数。
        """
        src = self._read(self.COMMON_REL)
        handler = self._handler(
            self.WIRED_TARGET[0], self.WIRED_TARGET[1], "_save_assessment_sync"
        )
        assert handler is not None, "_save_assessment_sync 的 handler 消失"
        seg = ast.get_source_segment(src, handler) or ""
        assert (
            '"api.model_predict._common.assessment_save_schedule_failed"' in seg
        ), (
            "第六批接线点的完整 location 字面量消失 —— "
            "子串匹配会被 _typo 型变异放行（第二十六批 M2 实锤）"
        )
        assert "Failed to schedule assessment save" in seg, "该handler 的 error 日志消失"

    def test_otel_enabled_consumers_locked(self):
        """E1 结构钉（ROUND_42 反转）：消费点集合**恰好**等于预期位置集合。

        第二十九批此处钉「零消费」—— 那是当时的事实；ROUND_42 接线后必然红，
        改判为等价的**反弱化**钉：交付路径上只有两处读取开关 ——
        `main.py` 的 `enabled=settings.otel_enabled` 透传，以及
        `otel.py:init_otel` 体内对 `enabled` 形参的首个判定。其它任何位置
        出现 `otel_enabled` 消费点、或这两处被删/被短路，都必须红。
        """
        consumers: list[str] = []
        for p in (BEPKG / "app").rglob("*.py"):
            if "__pycache__" in p.parts:
                continue
            try:
                tree = ast.parse(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            for n in ast.walk(tree):
                if isinstance(n, ast.Attribute) and n.attr == "otel_enabled":
                    rel = p.relative_to(BEPKG).as_posix()
                    consumers.append(f"{rel}:{n.lineno}")
        files = sorted({c.rsplit(":", 1)[0] for c in consumers})
        assert files == [self.MAIN_REL], (
            f"otel_enabled 消费点漂移：{consumers} —— "
            "预期仅 main.py 的 enabled=settings.otel_enabled 一处"
        )
        assert len(consumers) == 1, (
            f"otel_enabled 在 main.py 出现 {len(consumers)} 个消费点：{consumers}"
        )
        cfg = self._read(self.CFG_REL)
        assert "otel_enabled: bool = False" in cfg, "otel_enabled 配置定义消失"
        main_src = self._read(self.MAIN_REL)
        assert "enabled=settings.otel_enabled," in main_src, (
            "main.py 未透传 otel_enabled —— 开关重新变成死配置"
        )
        assert "otlp_endpoint=settings.otlp_endpoint," in main_src, (
            "main.py 的参数透传形态漂移"
        )
        # otel.py 侧：形参存在且是装配前的首个判定（开关语义在库级可断言）
        otel_src = self._read(self.OTEL_REL)
        fn = next(
            n
            for n in ast.parse(otel_src).body
            if isinstance(n, ast.FunctionDef) and n.name == "init_otel"
        )
        assert "enabled" in [a.arg for a in fn.args.args], (
            "init_otel 缺少 enabled 形参"
        )
        assert any(
            isinstance(n, ast.If)
            and isinstance(n.test, ast.UnaryOp)
            and isinstance(n.test.op, ast.Not)
            and isinstance(n.test.operand, ast.Name)
            and n.test.operand.id == "enabled"
            for n in ast.walk(fn)
        ), "init_otel 不再读取 enabled 形参（开关判定被删）"
        assert "resource_attributes=settings.otel_resource_attributes," in main_src, (
            "main.py 未透传 otel_resource_attributes"
        )

    def test_otel_dependency_not_delivered(self):
        """E2 结构钉：交付物中**只有** `opentelemetry-api`，无 sdk/exporter/instrumentation。

        第三十批修正此判据的**推理链**（结论「sdk 未交付」不变，链条变了）：
        `requirements.lock` 里 `opentelemetry-api==1.45.0` 的 `# via` 是
        **fastapi** ⇒ 任何装了 fastapi 的环境 `import opentelemetry` 成功
        ⇒ `_check_otel_available()` 在交付形态下返回 **True**，依赖门是
        「开」的（第二十九批据本机 venv 断言它 False，CI 实锤红）。

        所以不可达性**不**由依赖门决定，而由两处结构决定：
        ① 交付形态下 `otel_enabled` 默认 False（ROUND_42 起 main 路径的
           默认阻断；`otlp_endpoint` 空分支因此在 main 路径退化为不可达，
           但库级直调且 `enabled` 默认 True 时仍可达 —— 见
           `test_runtime_e2_otel_unavailable_and_returns_false`）；
        ② 成功需要 sdk/exporter（lock 无）⇒ `_otel_initialized` 永不为 True
           ⇒ 六条 P 型 handler 不可达（见
           `test_instrument_calls_only_on_success_path` 与
           `test_instrument_app_and_shutdown_gated_by_initialized_flag`）。

        本测试钉的是**交付物事实 + 依赖门是顶层包检查**这两点。
        """
        req = self._read("requirements.txt")
        lock = self._read("requirements.lock")
        assert "opentelemetry" not in req.lower(), (
            "requirements.txt 出现 opentelemetry 条目 ⇒ handler 可达性判据需重估"
        )
        for pkg in (
            "opentelemetry-sdk",
            "opentelemetry-exporter",
            "opentelemetry-instrumentation",
            "opentelemetry-distro",
        ):
            assert pkg not in lock, f"requirements.lock 出现 {pkg} ⇒ 可达性判据需重估"
        # 钉住 api 的来源：fastapi 传递依赖 ⇒ 依赖门在交付形态下是开的
        # （ROUND_42 后这与开关默认值无关：默认阻断前移到 enabled 判定）
        assert "opentelemetry-api" in lock, (
            "requirements.lock 不再含 opentelemetry-api ⇒ 需重新核算依赖门"
        )
        api_line = lock.index("opentelemetry-api==")
        via_block = lock[api_line : api_line + 200]
        assert "fastapi" in via_block, (
            "opentelemetry-api 的 `# via` 不再是 fastapi ⇒ "
            "「依赖门在交付形态下开着」这条前提需重估"
        )
        otel_src = self._read(self.OTEL_REL)
        assert "def _check_otel_available() -> bool:" in otel_src, (
            "_check_otel_available 函数消失"
        )
        # 依赖门只 import 顶层包（这是它「在 api 存在时即开」的根本原因）
        gate = otel_src[
            otel_src.index("def _check_otel_available() -> bool:") : otel_src.index(
                "def init_otel("
            )
        ]
        assert "import opentelemetry  # noqa: F401" in gate, (
            "_check_otel_available 不再只 import 顶层包 ⇒ "
            "依赖门语义变化，E2/E2b 可达性结论需重估"
        )
        assert "opentelemetry packages not installed" in otel_src, (
            "未安装提示文案消失（运维唯一可见线索）"
        )

    def test_otel_handlers_keep_warning_anchors(self):
        """otel 三处 Exception handler 的 warning 文案仍在（诊断侧留痕）。

        三条 `_instrument_*` 的 ImportError 分支是 `logger.debug`
        （instrumentation 是可选增强，不是故障），不在此列。
        """
        src = self._read(self.OTEL_REL)
        fn_by_line = {
            line: fn_name
            for rel, line, fn_name, _bucket in self.TARGETS
            if rel == self.OTEL_REL
        }
        for line, token in (
            (193, '"STAB-P2-009: OpenTelemetry initialization failed, "'),
            (265, '"STAB-P2-009: FastAPI instrumentation failed: %s"'),
            (288, '"STAB-P2-009: OpenTelemetry shutdown failed: %s"'),
        ):
            handler = self._handler(self.OTEL_REL, line, fn_by_line[line])
            assert handler is not None, f"otel.py:{line} handler 消失"
            seg = ast.get_source_segment(src, handler) or ""
            assert token in seg, f"otel.py:{line} 的 warning 文案消失：{token}"
            assert "logger" in seg, f"otel.py:{line} 应保留日志（对比 _instrument_* 的纯 debug）"

    def test_instrument_import_errors_stay_debug_only(self):
        """`_instrument_*` 三处 ImportError 保持 debug 且不打metrics。

        instrumentation 缺失只是少一段 trace，不构成故障 ⇒ 判P 型不接线。
        若有人把它升级成 warning/error，说明运维要把它当故障看，判据需重估。
        """
        src = self._read(self.OTEL_REL)
        fn_by_line = {
            line: fn_name
            for rel, line, fn_name, _bucket in self.TARGETS
            if rel == self.OTEL_REL
        }
        for line, token in (
            (211, '"STAB-P2-009: opentelemetry-instrumentation-fastapi not installed, "'),
            (226, '"STAB-P2-009: opentelemetry-instrumentation-sqlalchemy not installed, "'),
            (240, '"STAB-P2-009: opentelemetry-instrumentation-redis not installed, "'),
        ):
            handler = self._handler(self.OTEL_REL, line, fn_by_line[line])
            assert handler is not None, f"otel.py:{line} handler 消失"
            seg = ast.get_source_segment(src, handler) or ""
            assert token in seg, f"otel.py:{line} 的 debug 文案消失：{token}"
            assert "logger.debug" in seg, f"otel.py:{line} 应保持 debug 级别"
            assert "record_silent_degradation" not in seg, (
                f"otel.py:{line} 出现接线 —— P 型不接线裁定被改"
            )

    def test_runtime_e1_otel_enabled_switch_effective(self, monkeypatch):
        """E1 运行时（ROUND_42 反转）：开关关 → SKIPPED；开关开 + endpoint 空 → SKIPPED。

        开关关闭时**不得探测依赖、不得装配**（否则「关」仍可能产生追踪）；
        两条 SKIPPED 路径都不得置 `_otel_initialized`。默认形参保持 True，
        以维持库级直接调用的既有行为。
        """
        import importlib

        from app.core.config import Settings

        s = Settings()
        assert s.otel_enabled is False, "otel_enabled 默认值不再是 False"
        assert s.otlp_endpoint == "", (
            "otlp_endpoint 默认值不再是空串 ⇒ E2「提前 return」前提需重估"
        )
        otel = importlib.import_module("app.core.otel")
        monkeypatch.setattr(otel, "_otel_initialized", False)
        monkeypatch.setattr(
            otel,
            "_check_otel_available",
            lambda: (_ for _ in ()).throw(
                AssertionError("开关关闭时不应探测依赖")
            ),
        )
        assert (
            otel.init_otel(
                "b29_probe",
                otlp_endpoint="http://collector.invalid:4317",
                enabled=False,
            )
            is otel.OtelInit.SKIPPED
        ), "otel_enabled=False 时 init_otel 必须返回 SKIPPED"
        assert otel._otel_initialized is False, "关闭路径不得置初始化标记"

        monkeypatch.setattr(otel, "_check_otel_available", lambda: True)
        assert (
            otel.init_otel("b29_probe", otlp_endpoint="", enabled=True)
            is otel.OtelInit.SKIPPED
        ), "开关开但 endpoint 未配置时应返回 SKIPPED"
        assert otel._otel_initialized is False, "空 endpoint 不得置初始化标记"
        assert (
            otel.init_otel("b29_probe", otlp_endpoint="") is otel.OtelInit.SKIPPED
        ), "enabled 默认形参应为 True（库级直调既有行为）"

    def test_runtime_e2_otel_unavailable_and_returns_false(self):
        """E2 运行时：**在自造的 CI 等价环境下**验证可达性判据。

        第三十批修正：第二十九批此断言写成 `_check_otel_available() is False`
        —— 那是**本机 venv 的环境状态**断言（本机恰好没装 opentelemetry-api），
        而 `requirements.lock` 里 `opentelemetry-api==1.45.0` 的来源是
        **fastapi** ⇒ CI 环境里顶层包可导入，断言必红（实锤：CI 1 failed /
        6901 passed）。

        教训：**判据不能钉环境，要钉交付形态**。此处改为在 tempdir 里造出
        「顶层 opentelemetry 可导入、sdk/exporter/instrumentation 全缺」的
        交付形态，断言真正的两条结论：
        1. `_check_otel_available()` 在该环境下为 **True**（依赖门是开的）；
        2. 空 endpoint 时 `init_otel` 返回 SKIPPED（库级直调，`enabled`
           默认 True ⇒ 走到 endpoint 空分支；ROUND_42 后 main 路径的
           默认阻断前移到开关）。
        这两条与运行环境无关，任何装了 fastapi 的机器都成立。
        """
        import importlib
        import pathlib
        import sys
        import tempfile

        otel = importlib.import_module("app.core.otel")

        saved_path = list(sys.path)
        for key in list(sys.modules):
            if key.split(".")[0] == "opentelemetry":
                del sys.modules[key]

        with tempfile.TemporaryDirectory() as td:
            pkg = pathlib.Path(td) / "opentelemetry"
            pkg.mkdir(parents=True)
            (pkg / "__init__.py").write_text("", encoding="utf-8")
            (pkg / "trace.py").write_text(
                "def set_tracer_provider(p):\n    pass\n\n\n"
                "def get_tracer_provider():\n    class _P:\n"
                "        def shutdown(self):\n            pass\n    return _P()\n",
                encoding="utf-8",
            )
            sys.path.insert(0, td)
            try:
                available = otel._check_otel_available()
                assert available is True, (
                    f"交付形态（顶层 opentelemetry 可导入）下依赖门应为 True，"
                    f"实际={available}"
                )
                otel._otel_initialized = False
                assert (
                    otel.init_otel("b29_probe", otlp_endpoint="")
                    is otel.OtelInit.SKIPPED
                ), (
                    "空 endpoint 时 init_otel 应返回 SKIPPED（库级直调走 endpoint "
                    "空分支，不是依赖门）"
                )
                assert otel._otel_initialized is False, "otel 不应被本测试初始化"
            finally:
                sys.path[:] = saved_path
                for key in list(sys.modules):
                    if key.split(".")[0] == "opentelemetry":
                        del sys.modules[key]

    def test_runtime_e2b_l133_reachable_when_endpoint_configured(self):
        """E2b 运行时（第三十批新增）：配了 endpoint 后 **外层 except 真实可达**。

        这是对第二十九批「7 条全部不可达」判据的**反向钉**：钉住
        `init_otel` 在 sdk/exporter 缺失时**仍然走外层 except 并
        返回 FAILED + warning**（V 型：失败如实上报，无需接线）。
        若哪天有人把 sdk 依赖补齐，本断言会红 —— 那正是「该 handler
        在交付形态下不再可达」的信号，应据实重估裁定而非改断言。

        ROUND_42 起 main 路径默认被 `otel_enabled=False` 挡在装配前，
        本用例走**库级直调**（`enabled` 默认 True）以继续见证该分支。
        """
        import importlib
        import logging
        import pathlib
        import sys
        import tempfile

        otel = importlib.import_module("app.core.otel")

        records: list[logging.LogRecord] = []

        class _Cap(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                records.append(record)

        saved_path = list(sys.path)
        for key in list(sys.modules):
            if key.split(".")[0] == "opentelemetry":
                del sys.modules[key]

        cap = _Cap()
        with tempfile.TemporaryDirectory() as td:
            pkg = pathlib.Path(td) / "opentelemetry"
            pkg.mkdir(parents=True)
            (pkg / "__init__.py").write_text("", encoding="utf-8")
            (pkg / "trace.py").write_text(
                "def set_tracer_provider(p):\n    pass\n",
                encoding="utf-8",
            )
            sys.path.insert(0, td)
            otel.logger.addHandler(cap)
            otel.logger.setLevel(logging.DEBUG)
            try:
                otel._otel_initialized = False
                out = otel.init_otel(
                    "b29_probe", otlp_endpoint="http://collector.invalid:4317"
                )
            finally:
                otel.logger.removeHandler(cap)
                sys.path[:] = saved_path
                for key in list(sys.modules):
                    if key.split(".")[0] == "opentelemetry":
                        del sys.modules[key]
                otel._otel_initialized = False

        assert out is otel.OtelInit.FAILED, (
            "sdk/exporter 缺失时 init_otel 应返回 FAILED（配置了但初始化失败）"
        )
        msgs = [r.getMessage() for r in records if r.levelno >= logging.WARNING]
        assert any("initialization failed" in m for m in msgs), (
            f"L150 外层 except 未触发 ⇒ 该 handler 在交付形态下不可达，"
            f"P 型可成立；实际日志={msgs}"
        )
        assert otel._otel_initialized is False, "失败后不得置 _otel_initialized"

    def test_instrument_calls_only_on_success_path(self):
        """第三十批新增结构钉：三处 `_instrument_*` 调用在 `_otel_initialized=True` 之后。

        它们各自的 `except ImportError`（L168/L183/L197）因此只在 init
        **成功**后才可能触发，而成功需要 sdk+exporter（lock 无）⇒ P 型不可达。
        结构钉锁住这个顺序，防止将来有人把调用提到成功之前。
        """
        otel_src = (REPO / BEPKG / self.OTEL_REL).read_text(encoding="utf-8")
        init_body = otel_src[
            otel_src.index("def init_otel(") : otel_src.index("def _instrument_fastapi(")
        ]
        assert "        _otel_initialized = True" in init_body, (
            "init_otel 的成功标记行消失，顺序钉失去锚点"
        )
        idx_success = init_body.index("        _otel_initialized = True")
        for name in (
            "_instrument_fastapi",
            "_instrument_sqlalchemy",
            "_instrument_redis",
        ):
            assert f"    {name}()" in init_body, f"init_otel 体内不再调用 {name}"
            assert init_body.index(f"    {name}()") > idx_success, (
                f"{name}() 被提到 _otel_initialized=True 之前 ⇒ "
                "失败路径也会触发，L{}/L{}/L{} 的 P 型不成立".format(211, 226, 240)
            )

    def test_instrument_app_and_shutdown_gated_by_initialized_flag(self):
        """第三十批新增结构钉：`instrument_app` / `shutdown_otel` 都有
        `if not _otel_initialized: return` 闸门 ⇒ L220/L222/L245 不可达。

        运行时用**探针调用计数**反证闸门生效，而不数日志条数。
        第三十一批修正：初版数日志（`_otel_initialized=True` 时必须 >0 条），
        那又依赖「本机没装 opentelemetry」这一**环境状态**——CI 里
        `opentelemetry-api` 经 fastapi 已安装 ⇒ `from opentelemetry import
        trace` 成功 ⇒ 走 `hasattr(provider, "shutdown")` 分支，而
        ProxyTracerProvider 无 `shutdown` ⇒ **零日志**，断言必红
        （CI 实锤：1 failed / 6904 passed）。

        探针法与环境无关：自造 `opentelemetry` 包，其 `trace.get_tracer_provider`
        记录被调用次数。闸门若生效，`_otel_initialized=False` 时**一次都不该
        被调用**；置 `True` 时**必须被调用**。两条在装/不装 otel 的机器上都成立。
        """
        import importlib
        import pathlib
        import sys
        import tempfile

        otel_src = (REPO / BEPKG / self.OTEL_REL).read_text(encoding="utf-8")
        for func_name, line_no in (("instrument_app", 247), ("shutdown_otel", 271)):
            body = otel_src[otel_src.index(f"def {func_name}(") :]
            body = body[: body.index("\ndef ") if "\ndef " in body else None]
            assert "if not _otel_initialized:" in body, (
                f"{func_name} 的 _otel_initialized 闸门消失 ⇒ "
                f"otel.py:{line_no} 变为可达，裁定需重估"
            )
            assert "    return" in body, f"{func_name} 闸门后缺 return"

        otel = importlib.import_module("app.core.otel")

        probes: list[str] = []
        saved_path = list(sys.path)
        for key in list(sys.modules):
            if key.split(".")[0] == "opentelemetry":
                del sys.modules[key]

        with tempfile.TemporaryDirectory() as td:
            pkg = pathlib.Path(td) / "opentelemetry"
            pkg.mkdir(parents=True)
            (pkg / "__init__.py").write_text("", encoding="utf-8")
            # 探针 provider **故意没有** shutdown 方法 ⇒ 若断言改成数日志就会红，
            # 但探针调用与「provider 有无 shutdown」无关。
            (pkg / "trace.py").write_text(
                "def set_tracer_provider(p):\n    pass\n\n\n"
                "def get_tracer_provider():\n"
                "    import sys\n"
                "    sys.modules['__otel_probe__'].append('get_tracer_provider')\n"
                "    class _P:\n        pass\n    return _P()\n",
                encoding="utf-8",
            )
            sys.modules["__otel_probe__"] = probes
            sys.path.insert(0, td)
            try:
                # 闸门生效：未初始化时 provider 一次都不该被取
                otel._otel_initialized = False
                otel.instrument_app(object())
                otel.shutdown_otel()
                assert probes == [], (
                    f"_otel_initialized=False 时闸门未拦住，provider 被取用 {probes} ⇒ "
                    "L220/L222/L245 在未初始化时也会进入，裁定需重估"
                )

                # 反证：闸门一旦放行，provider 必须被取用（证明上面不是假通过）
                otel._otel_initialized = True
                otel.instrument_app(object())
                otel.shutdown_otel()
                assert "get_tracer_provider" in probes, (
                    f"闸门放行后 provider 仍未被取用（probes={probes}）⇒ "
                    "闸门反证不成立，可达性判据需重估"
                )
            finally:
                sys.path[:] = saved_path
                sys.modules.pop("__otel_probe__", None)
                for key in list(sys.modules):
                    if key.split(".")[0] == "opentelemetry":
                        del sys.modules[key]
                otel._otel_initialized = False

    def test_runtime_e3_startup_status_exposes_failed(self, monkeypatch):
        """E3 运行时（ROUND_40 反转）：失败不再被丢弃成 `ok`。

        修复前本测试断言 `ok`——那正是被修掉的缺陷。现在驱动**生产函数**
        `main._init_otel`：FAILED → record_step_sync 记 failed 且不阻断；
        SKIPPED → 记 skipped。/health/startup 由此可区分三态。
        """
        import importlib

        import pytest

        main_mod = importlib.import_module("app.main")
        ss = importlib.import_module("app.core.startup_status")
        otel = importlib.import_module("app.core.otel")

        monkeypatch.setattr(main_mod, "init_otel", lambda **kw: otel.OtelInit.FAILED)
        with pytest.raises(main_mod.OTelInitError):
            main_mod._init_otel()
        assert (
            ss.record_step_sync("init_otel", main_mod._init_otel, fatal=False) is None
        ), "fatal=False 的失败必须被包装器吞掉，不得阻断启动"
        rec = ss.startup_status.components["init_otel"]
        assert rec.status == "failed", (
            f"init_otel 启动状态仍为 {rec.status!r} —— 失败信号又被吞掉了"
        )
        assert rec.error_type == "OTelInitError"
        assert "init_otel" in ss.startup_status.failed_components

        monkeypatch.setattr(main_mod, "init_otel", lambda **kw: otel.OtelInit.SKIPPED)
        assert main_mod._init_otel() is ss.SKIPPED
        ss.record_step_sync("init_otel", main_mod._init_otel, fatal=False)
        assert ss.startup_status.components["init_otel"].status == "skipped"
        assert "init_otel" not in ss.startup_status.failed_components

        # main.py 的真实接线形态仍在（模块级函数 + fatal=False）
        main_src = self._read(self.MAIN_REL)
        assert 'record_step_sync("init_otel", _init_otel, fatal=False)' in main_src, (
            "main.py 的 init_otel 启动登记消失"
        )
        assert "\ndef _init_otel() -> SkippedStep | None:" in main_src, (
            "main._init_otel 不再是模块级函数（无法独立见证）"
        )
        assert (
            "# OTel 初始化失败不影响启动 (仅追踪降级, 与 Sentry 一致)" in main_src
        ), "main.py 的设计注释消失（R-006 同型前提失效）"

    def test_structured_dirty_data_must_continue_not_break(self):
        """结构钉：结构化因子的脏数据分支必须是 `continue`（不得掐断整轮循环）。

        `_generate_structured_factors` 遍历 `STRUCTURED_FEATURE_LABELS`（有序），
        遇脏特征只能跳过**该特征**。若改成 `break` / `return`，排在脏特征之后的
        正常特征将一并丢失 —— 表现为「一个坏字段让整份风险因子变空」，
        调用方从返回值看不出。这是第二十九批 M3 变异暴露的假绿，必须钉住。
        """
        src = self._read(self.COMMON_REL)
        # 旧行号 270 仅为 TARGETS 中的稳定 ID；按函数与 continue 行为定位。
        handler = self._handler(self.COMMON_REL, 270, "_generate_structured_factors")
        assert handler is not None, "_generate_structured_factors 的脏数据 handler 消失"
        seg = ast.get_source_segment(src, handler) or ""
        assert ast.unparse(handler.type) == "(TypeError, ValueError)", (
            f"捕获类型漂移为 {ast.unparse(handler.type)}"
        )
        unparsed = ast.unparse(handler)
        assert "continue" in unparsed, (
            f"handler 应为 `continue` 跳过该特征，实际语句为 {unparsed!r} —— "
            "改成 break/return 会让后续正常特征一并丢失"
        )
        assert "break" not in unparsed, "handler 出现 break —— 会掐断整轮特征遍历"
        assert "return" not in unparsed, "handler 出现 return —— 会提前退出整个函数"

    def test_reachability_conclusions_hold_in_both_env_shapes(self):
        """第三十一批新增（防再犯）：可达性结论必须在**两种环境形态**下都成立。

        事故复盘：第三十批修好 E2 后，E5 又用「日志数 > 0」反证闸门生效，
        再次把**环境状态**当判据 —— 本机未装 otel ⇒ import 失败 ⇒ 1 条 warning；
        CI 经 fastapi 装了 api ⇒ import 成功且 ProxyTracerProvider 无
        `shutdown` ⇒ **零日志** ⇒ CI 红（1 failed / 6904 passed）。

        本测试在同一进程内构造两种形态，逐条比对结论：
          - 形态 A：opentelemetry 完全不可导入（本机 venv 的样子）
          - 形态 B：顶层可导入、sdk/exporter/instrumentation 全缺（**交付形态**）

        实测（本测试自身的输出即证据）：
          - 「空 endpoint ⇒ init_otel 返回 SKIPPED」：**两形态一致**
            （环境无关不变量）
          - 「配 endpoint ⇒ 命中 L150 / 返回 FAILED」：**只有形态 B 成立** ——
            形态 A 里 `_check_otel_available()` 返回 False，直接走 L86
            提前 return，L150 根本进不去（返回 SKIPPED）。

        ⇒ 「L150 可达」是**以交付形态为前提的条件结论**，不是无条件结论。
        前提已由 `test_otel_dependency_not_delivered` 钉住（lock 里
        `opentelemetry-api==1.45.0` 的 `# via` 是 `fastapi`，故顶层包必然可导入）。
        若哪天 fastapi 版本变更把 api 移出依赖闭包，形态 B 不再成立，
        L133 将退化为不可达 ⇒ 本测试的形态 B 段会红，裁定需据实重估。
        """
        import importlib
        import logging
        import pathlib
        import sys
        import tempfile

        otel = importlib.import_module("app.core.otel")

        def _purge() -> None:
            for key in list(sys.modules):
                if key.split(".")[0] == "opentelemetry":
                    del sys.modules[key]

        def _probe(label: str) -> dict[str, object]:
            """配 endpoint 后是否命中 L150；空 endpoint 是否返回 SKIPPED。"""
            records: list[logging.LogRecord] = []

            class _Cap(logging.Handler):
                def emit(self, record: logging.LogRecord) -> None:
                    records.append(record)

            cap = _Cap()
            otel.logger.addHandler(cap)
            otel.logger.setLevel(logging.DEBUG)
            try:
                available = otel._check_otel_available()
                otel._otel_initialized = False
                empty = otel.init_otel("shape_probe", otlp_endpoint="")
                otel._otel_initialized = False
                records.clear()
                with_ep = otel.init_otel(
                    "shape_probe", otlp_endpoint="http://probe.invalid:4317"
                )
            finally:
                otel.logger.removeHandler(cap)
                otel._otel_initialized = False
            msgs = [r.getMessage() for r in records if r.levelno >= logging.WARNING]
            hit = any("initialization failed" in m for m in msgs)
            print(f"    [{label}] 依赖门={available}  empty->{empty}  "
                  f"with_endpoint->{with_ep}  L133命中={hit}")
            return {
                "available": available,
                "empty": empty,
                "with_endpoint": with_ep,
                "l133_hit": hit,
            }

        results: dict[str, dict[str, object]] = {}
        saved_path = list(sys.path)

        # 形态 A：opentelemetry 完全不可导入。
        # 注意：不能用「过滤 site-packages」这种办法 —— 第三十一批自验证实锤，
        # 那样只能屏蔽装在 site-packages 里的包，屏蔽不了 PYTHONPATH 注入的
        # （CI 仿真就是这么注入的）。必须用 meta_path 拦截器，与安装位置无关。
        class _BlockOtel:
            def find_spec(self, fullname, path=None, target=None):  # noqa: ANN001
                if fullname.split(".")[0] == "opentelemetry":
                    raise ImportError(f"PROBE: {fullname} blocked")
                return None

        blocker = _BlockOtel()
        _purge()
        sys.meta_path.insert(0, blocker)
        try:
            results["A_无otel"] = _probe("A_无otel")
        finally:
            sys.meta_path.remove(blocker)
            _purge()

        # 形态 B：顶层可导入、sdk/exporter/instrumentation 全缺（CI 形态）
        with tempfile.TemporaryDirectory() as td:
            pkg = pathlib.Path(td) / "opentelemetry"
            pkg.mkdir(parents=True)
            # 不写 __init__.py ⇒ 命名空间包，与真实 opentelemetry-api 安装一致
            (pkg / "trace.py").write_text(
                "def set_tracer_provider(p):\n    pass\n",
                encoding="utf-8",
            )
            _purge()
            sys.path.insert(0, td)
            try:
                results["B_有顶层包"] = _probe("B_有顶层包")
            finally:
                sys.path[:] = saved_path
                _purge()

        # 不变量 1：空 endpoint ⇒ SKIPPED，两形态必须一致（环境无关）
        for key, res in results.items():
            assert res["empty"] is otel.OtelInit.SKIPPED, (
                f"{key}: 空 endpoint 应返回 SKIPPED"
            )
        # 配置了 endpoint 后：形态 A（依赖门关）仍 SKIPPED；
        # 形态 B（交付形态，sdk 缺失）才是 FAILED —— 三态必须可分。
        assert results["A_无otel"]["with_endpoint"] is otel.OtelInit.SKIPPED, (
            "形态 A 依赖门关，配置 endpoint 也应止于 SKIPPED"
        )
        assert results["B_有顶层包"]["with_endpoint"] is otel.OtelInit.FAILED, (
            "交付形态配了 endpoint 却未返回 FAILED —— 失败与未启用混为一谈"
        )

        # 不变量 2：两种形态的依赖门必须真的不同（证明形态构造有效）
        assert results["A_无otel"]["available"] is False, (
            "形态 A 的依赖门应为 False —— 形态构造失效，本测试失去意义"
        )
        assert results["B_有顶层包"]["available"] is True, (
            "形态 B 的依赖门应为 True —— 形态构造失效，本测试失去意义"
        )

        # 交付形态（B）下 L133 必须命中 ⇒ 「L133 可达（V 型）」成立
        assert results["B_有顶层包"]["l133_hit"] is True, (
            "交付形态下配了 endpoint 却未命中 L133 ⇒ "
            "「L133 可达（V 型）」判据不成立，需重估为 P 型"
        )
        # 对照：形态 A 下 L133 进不去（因为依赖门就 return 了）
        assert results["A_无otel"]["l133_hit"] is False, (
            "形态 A（完全未装）下不应命中 L133 —— 若命中说明提前 return 消失，"
            "可达性链条变了"
        )

    def test_runtime_e4_dirty_data_same_shape(self):
        """E4 运行时：_common.py 五处脏数据 handler —— 返回结构与正常态同形。

        关键用例是「脏 + 正常」混合输入：`continue` 只跳过脏特征，
        排在它之后的正常特征仍须产出因子（若实现退化成 `break`，此断言会红）。
        """
        import importlib

        common = importlib.import_module("app.api.v1.model_predict._common")

        good = common._generate_structured_factors(
            {"features": {"stress_level": 5, "anxiety": 4}},
            {"features": {"stress_level": 5, "anxiety": 4}},
        )
        dirty = common._generate_structured_factors(
            {"features": {"stress_level": "abc", "anxiety": None}},
            {"features": {"stress_level": "abc", "anxiety": None}},
        )
        assert isinstance(dirty, list), "返回类型应仍是 list"
        assert dirty == [], "全脏数据时应无因子（continue 跳过）"
        assert good, "对照：正常数据应产出因子（证明不是一律返回空的退化实现）"

        # 混合输入：stress_level（脏，排第一）之后的 anxiety（正常）必须仍被产出
        mixed = common._generate_structured_factors(
            {"features": {"stress_level": "abc", "anxiety": 5}},
            {"features": {"stress_level": "abc", "anxiety": 5}},
        )
        print(f"[E4b] mixed(dirty stress_level + normal anxiety) -> {mixed}")
        assert mixed, "混合输入下排在脏特征之后的正常特征被丢弃 —— continue 退化成 break 了"
        assert any(f["feature"] == "焦虑程度" for f in mixed), (
            f"正常特征 anxiety 未被产出：{mixed}"
        )

        for field in ("sleep_hours", "heart_rate", "steps", "exercise_minutes"):
            out = common._generate_physio_factors({"physiological_data": {field: "坏值"}}, {})
            assert isinstance(out, list), f"{field} 脏值返回类型异常"
            assert out == [], f"{field} 脏值应被跳过，实际={out}"

        poor = common._generate_physio_factors(
            {"physiological_data": {}, "data_quality": "poor"}, {}
        )
        assert poor and poor[0]["feature"] == "数据质量", (
            "data_quality=poor 的兜底因子消失"
        )

    def test_document_registration(self):
        """文档登记：P2_13「一之三十」节 + 「一之三十一」节 + P2_11 附录两条目。"""
        doc13 = (DOCS / "P2_13_ROUND13_AUDIT.md").read_text(encoding="utf-8")
        assert "## 一之三十、" in doc13, "P2_13 缺少「一之三十」节标题"
        for token in (
            "app/core/otel.py",
            "model_predict/_common.py",
            "otel_enabled",
            "死配置",
            "双重不可达",
        ):
            assert token in doc13, f"P2_13 第二十九批登记缺少关键标识: {token}"
        # 第三十批：CI 红事故复盘节
        assert "## 一之三十一、" in doc13, "P2_13 缺少「一之三十一」节标题"
        for token in (
            "第三十批",
            "第三十批更正",
            "# via` 是 **`fastapi`**",
            "环境状态",
            "交付形态",
            "L133 可达",
        ):
            assert token in doc13, f"P2_13 第三十批登记缺少关键标识: {token}"
        # 第三十二批（第三十一批修第三十批 CI 红）
        assert "## 一之三十二、" in doc13, "P2_13 缺少「一之三十二」节标题"
        for token in (
            "第三十一批",
            "探针调用计数",
            "C 轮",
            "条件结论",
            "sys.meta_path",
        ):
            assert token in doc13, f"P2_13 第三十一批登记缺少关键标识: {token}"
        # ROUND_42：一之三十九 改判节（add-only，不删既有 token）
        assert "## 一之三十九、" in doc13, "P2_13 缺少「一之三十九」改判节标题"
        for token in (
            "ROUND_42",
            "otel_resource_attributes",
            "真开关",
            "行为变更",
            "7,689",
        ):
            assert token in doc13, f"P2_13 ROUND_42 改判节缺少关键标识: {token}"
        doc11 = AUDIT.read_text(encoding="utf-8")
        assert "附：ROUND_42" in doc11, "P2_11 附录缺少 ROUND_42 条目"
        for token in ("otel_enabled", "改判", "other_raise=356"):
            assert token in doc11, f"P2_11 ROUND_42 条目缺少关键标识: {token}"
        # ROUND_43：一之四十 配置消费节（add-only，不删既有 token）
        assert "## 一之四十、" in doc13, "P2_13 缺少「一之四十」配置消费节标题"
        for token in (
            "ROUND_43",
            "route_lite_min_text_length",
            "registry_auto_rollback_window_seconds",
            "7,705",
        ):
            assert token in doc13, f"P2_13 ROUND_43 节缺少关键标识: {token}"
        assert "附：ROUND_43" in doc11, "P2_11 附录缺少 ROUND_43 条目"
        for token in ("配置消费", "棘轮", "other_raise=356"):
            assert token in doc11, f"P2_11 ROUND_43 条目缺少关键标识: {token}"
        # ROUND_44：一之四十一 配置来源唯一性节（add-only，不删既有 token）
        assert "## 一之四十一、" in doc13, "P2_13 缺少「一之四十一」配置来源节标题"
        for token in (
            "ROUND_44",
            "structured_default_model",
            "model_dir",
            "ALLOWLIST",
            "7,720",
        ):
            assert token in doc13, f"P2_13 ROUND_44 节缺少关键标识: {token}"
        assert "附：ROUND_44" in doc11, "P2_11 附录缺少 ROUND_44 条目"
        for token in ("配置来源", "兜底默认值", "other_raise=356"):
            assert token in doc11, f"P2_11 ROUND_44 条目缺少关键标识: {token}"
        assert "第十三轮第二十九批" in doc11, "P2_11 附录缺少第二十九批条目"
        assert "otel.py" in doc11, "P2_11 附录第二十九批条目缺少文件名"
        assert "第十三轮第三十批" in doc11, "P2_11 附录缺少第三十批条目"
        assert "第十三轮第三十一批" in doc11, "P2_11 附录缺少第三十一批条目"
        for token in ("环境状态", "交付形态", "V 型可达"):
            assert token in doc11, f"P2_11 附录第三十批条目缺少关键标识: {token}"
        assert "W=97 / X=119" in doc13, "第二十九批为纯裁定批，累计状态应维持 W=97 / X=119"
