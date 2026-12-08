"""P2 第十一轮闸门：#39 死代码拆分裁定 + #33/#35 第一批 + #32 矛盾裁定 + #34 分类表同步。

反假闸门设计（沿用前几轮教训）：
- **不断言"文件/函数存在"，断言"不可达函数体消失 + 保留物仍在"**（#39 是拆分裁定，
  只判存在会把"保留"和"漏删"混为一谈 —— 第十轮复核正是这么判错的）。
- **计数棘轮必须同步审计文档**：断言里写死的数与 `docs/P2_11_ROUND11_AUDIT.md`
  中的登记数逐字比对，任一侧改动必须同时改另一侧（#38 范式）。
- **异常断言带 match**：本文件无异常断言；但所有"必须不存在"的判据都给出
  可定位的 file:line，避免"找不到"与"没扫到"混淆。
- **扫描器先自证**：`TestScannerSelfProof` 用临时违规文本证明判据能命中，
  防止"报 0 型假闸门"。

[W2-1b 2026-12-02] 本文件为 tests/test_p2_11_round11.py 按主题拆分的产物之一（core 组），
拆分约定与守门见 docs/GATES_CONVENTION.md。"""

from __future__ import annotations

import ast
import pathlib
import re

# 拆分后位于 tests/gates/, 目录深度 +1: 原 parents[2] -> parents[3]
REPO = pathlib.Path(__file__).resolve().parents[3]
BE = REPO / "backend/app"
BEPKG = REPO / "backend"
FE = REPO / "frontend/src"
DOCS = REPO / "docs"
AUDIT = DOCS / "P2_11_ROUND11_AUDIT.md"
REGISTRY = DOCS / "RETENTION_REGISTRY.md"


def _scan_operation_log_calls() -> int:
    """生产代码里 `OperationLog(` 构造点数量（排除 helper 本体与测试）。"""
    n = 0
    for p in (BEPKG / "app").rglob("*.py"):
        if "__pycache__" in p.parts:
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        except Exception:
            continue
        rel = p.relative_to(BEPKG).as_posix()
        if rel == "app/core/audit.py":
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                if name == "OperationLog":
                    n += 1
    return n


def _count_degradation_wirings() -> int:
    """`record_silent_degradation(` 调用点数量（生产代码）。"""
    n = 0
    for p in (BEPKG / "app").rglob("*.py"):
        if "__pycache__" in p.parts or p.name == "degradation.py":
            continue
        try:
            t = p.read_text(encoding="utf-8")
        except Exception:
            continue
        n += len(re.findall(r"record_silent_degradation\(", t))
    return n


_AUDITED_ORPHANS = {
    "components/charts/ModelPerformanceChart.vue",
    "components/charts/RiskTrendChart.vue",
    "components/charts/SystemHealthChart.vue",
    "components/common/illustrations/EmptyAssessment.vue",
    "components/common/illustrations/EmptyReport.vue",
    "components/common/illustrations/EmptyUser.vue",
    "components/common/illustrations/EmptyWarning.vue",
    "components/common/LanguageSelector.vue",
    "components/common/LazyImage.vue",
    "components/common/ThemeSwitcher.vue",
}


# [W2-1b 拆分定点修正] 原行引用 tests/tools/, 拆分后目录深度 +1
class TestP239DeadCodeSplitRuling:
    """#39：保留 UX 常量 ≠ 保留不可达函数体。两侧都要断言。"""

    def test_bert_ux_constant_retained(self):
        # 保留侧：禁用态 + 解释文案仍在（RES-P2-039-01）
        t = (FE / "views/user/components/ExperimentTab.vue").read_text(encoding="utf-8")
        assert "const bertDisabled = true" in t, "BERT 下线 UX 常量应保留（有登记决议）"
        assert ":disabled=\"bertDisabled\"" in t, "禁用态应保留"
        assert "RES-P2-039-01" in t, "代码注释必须指向保留决议编号"

    def test_unreachable_bert_handlers_removed(self):
        # 移除侧：trainBert / evaluateBert 两个不可达函数体必须不存在
        t = (FE / "views/user/components/ExperimentTab.vue").read_text(encoding="utf-8")
        for fn in ("const trainBert", "const evaluateBert", "applyTrainResult", "applyEvaluateResult"):
            assert fn not in t, f"不可达函数体 {fn} 应已移除（F-32）"
        for click in ("@click=\"trainBert\"", "@click=\"evaluateBert\""):
            assert click not in t, f"禁用按钮不应再挂处理函数: {click}"

    def test_import_and_compare_buttons_guarded(self):
        # F-32 另一半：导入/对比按钮必须带 experimentLoading 守卫
        t = (FE / "views/user/components/ExperimentTab.vue").read_text(encoding="utf-8")
        assert t.count(':disabled="experimentLoading"') == 2, (
            "导入/对比两个按钮应各有 1 处 :disabled=\"experimentLoading\""
        )

    def test_bottomnav_dead_component_removed(self):
        assert not (FE / "components/common/BottomNav.vue").exists(), (
            "BottomNav.vue 已按 #39 处置结论删除（死组件：无 import 方、不在构建图）"
        )
        dts = (FE / "components.d.ts").read_text(encoding="utf-8")
        assert "BottomNav" not in dts, "components.d.ts 中的 BottomNav 声明应同步删除"

    def test_retention_registry_has_res_p1_004_body(self):
        # RES-P1-004 此前全仓只有"引用"没有正文 —— 第十一轮补登记册
        assert REGISTRY.exists(), "docs/RETENTION_REGISTRY.md 应存在"
        t = REGISTRY.read_text(encoding="utf-8")
        assert "RES-P1-004" in t
        for field in ("保留理由", "复核触发条件", "正文出处"):
            assert field in t, f"登记条目缺字段: {field}"
        assert "RES-P2-039-01" in t, "第十一轮的 BERT 拆分裁定应一并登记"

    def test_flushed_buffer_comment_matches_retention_decision(self):
        # 根因④活标本：注释必须与"有意保留"决策一致，否则下轮还会被当死代码扫出
        src = (BE / "services/observability_service.py").read_text(encoding="utf-8")
        doc = __import__("importlib").import_module(
            "app.services.observability_service"
        ).ObservabilityCollector.consume_flushed_logs.__doc__ or ""
        assert "RES-P1-004" in doc
        assert "有意保留" in doc, "docstring 必须写明'有意保留'，不能只写'死缓冲区'"
        assert "RETENTION_REGISTRY" in doc, "docstring 必须指向登记册正文"
        # 代码仍在（保留），不是被删
        assert "_flushed_buffer" in src

class TestOrphanComponentRatchet:
    """孤儿组件（无任何引用方的 .vue）棘轮：只降不升。

    BottomNav 是本轮删掉的那个；扫描发现仓库里还有 9 个其它孤儿组件
    （图表/插画/LanguageSelector 等），它们的处置属于产品决策，本轮**不删**，
    但用棘轮锁住"不得新增"，并在审计文档登记清单。

    ROUND_35 / M-28+L-16：业务卡片 views/.../RiskTrendChart.vue 改名为
    RiskTrendCard.vue 后，本闸门按 basename 判引用的旧 `<RiskTrendChart>`
    标签消失，使通用组件 components/charts/RiskTrendChart.vue 显形为孤儿。
    这两个文件同名，此前业务卡片的标签把另一个文件误判为「有引用方」；
    通用组件一直无真实引用方，属**既有漏报**而非本轮新增死代码。
    基线 9→10 是修正漏报口径，此后仍严格「只降不升」。
    """

    ORPHAN_BASELINE = 10

    def _orphans(self) -> list[str]:
        comps = sorted(
            p for p in (FE / "components").rglob("*.vue")
        )
        texts = []
        for p in (FE).rglob("*"):
            if p.suffix in {".vue", ".ts", ".tsx", ".js"} and ".test." not in p.name:
                try:
                    texts.append((p, p.read_text(encoding="utf-8")))
                except Exception:
                    pass

        def kebab(s: str) -> str:
            return re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", s).lower()

        out = []
        for c in comps:
            base = c.stem
            k = kebab(base)
            used = False
            for f, t in texts:
                if f == c:
                    continue
                if re.search(rf"from ['\"].*{re.escape(base)}['\"]", t):
                    used = True
                    break
                if re.search(rf"<{re.escape(base)}[\s/>]", t):
                    used = True
                    break
                if re.search(rf"<{re.escape(k)}[\s/>]", t):
                    used = True
                    break
                if f"'{base}'" in t or f'"{base}"' in t:
                    used = True
                    break
            if not used:
                out.append(c.relative_to(FE).as_posix())
        return out

    def test_orphan_count_not_increased(self):
        got = self._orphans()
        assert len(got) <= self.ORPHAN_BASELINE, (
            f"孤儿组件数 {len(got)} 超过棘轮 {self.ORPHAN_BASELINE}；"
            f"新增孤儿: {[g for g in got if g not in _AUDITED_ORPHANS]}"
        )

    def test_orphan_list_synced_with_audit_doc(self):
        got = set(self._orphans())
        assert AUDIT.exists(), "审计文档缺失，无法同步孤儿清单"
        doc = AUDIT.read_text(encoding="utf-8")
        for o in sorted(got):
            assert o in doc, f"孤儿组件 {o} 未登记进 {AUDIT.name}"

class TestP233AuditHelperRatchet:
    """#33 第一批：8 个手写审计点已迁 `record_audit`，构造点总数必须下降。"""

    BASELINE_BEFORE = 62  # 第十一轮开工实测（AST 口径，见审计文档）
    AFTER_BATCH1 = 54
    AFTER_BATCH2 = 51  # 第十二轮第二批：counselor.py 3 处（查看类审计日志）
    AFTER_BATCH3 = 44  # 第十二轮第三批：gdpr 2 + auth 助手 1 + uploads 1 + user_upload 2 + user_risk 1
    AFTER_BATCH4 = 37  # 第十二轮第四批：admin 2 + alerts 2 + helpers 1 + analytics 1 + reports 1（helpers 助手计入；扫描器口径不含 helper 本体）
    AFTER_BATCH5 = 34  # 第十二轮第五批：warning_service 3（服务层穿参打样：request/tenant 可选关键字，API 端点传入）
    AFTER_BATCH6 = 0  # 第十二轮第六批：余 24 全部收敛（counselor 3 服务 6 + admin_service 4 + monitoring 4 + 任务层 2 + gdpr 1 + user_intervention 1 + tenant_admin 4 + branding/export 2），app/ 下手写构造归零

    def test_operation_log_construct_sites_decreased(self):
        got = _scan_operation_log_calls()
        assert got == self.AFTER_BATCH6, (
            f"OperationLog( 生产构造点应为 {self.AFTER_BATCH6}，实际 {got}"
        )
        assert (
            got
            < self.AFTER_BATCH5
            < self.AFTER_BATCH4
            < self.AFTER_BATCH3
            < self.AFTER_BATCH2
            < self.AFTER_BATCH1
            < self.BASELINE_BEFORE
        )

    def test_migrated_files_no_longer_construct_operation_log(self):
        for rel in (
            "api/v1/silences.py",
            "api/v1/model_kill_switch.py",
            "api/v1/counselor.py",
            "api/v1/gdpr.py",
            "api/v1/auth.py",
            "api/v1/uploads.py",
            "api/v1/user_upload.py",
            "api/v1/user_risk.py",
            "api/v1/admin.py",
            "api/v1/alerts/__init__.py",
            "api/v1/alerts/_helpers.py",
            "api/v1/analytics_events.py",
            "api/v1/reports.py",
            "services/warning_service.py",
            "services/review_service.py",
            "services/intervention_service.py",
            "services/counselor_service_binding.py",
            # ── 第十二轮第六批（余 24 收敛，构造点 24 → 0）──
            "services/counselor_service_warning.py",
            "services/counselor_service_consultation.py",
            "services/counselor_service_group.py",
            "services/admin_service_config.py",
            "services/admin_service_threshold.py",
            "services/admin_service_template.py",
            "services/gdpr_service_anonymize.py",
            "monitoring/am_sync.py",
            "monitoring/dedup_lock.py",
            "monitoring/notifier.py",
            "monitoring/escalation.py",
            "tasks/anomaly_detection.py",
            "tasks/scheduler_warning.py",
            "api/v1/user_intervention.py",
            "api/v1/tenant_admin.py",
            "api/v1/tenant_branding.py",
            "api/v1/tenant_export.py",
        ):
            t = (BE / rel).read_text(encoding="utf-8")
            assert "OperationLog(" not in t, f"{rel} 仍有手写 OperationLog 构造"
            assert "record_audit(" in t, f"{rel} 应改调 record_audit"

    @staticmethod
    def _record_audit_calls(rel: str) -> list[dict[str, str]]:
        """AST 提取文件内全部 record_audit 调用（解决正则无法处理嵌套括号截断）。

        背景：admin 导出调用的 detail 里含三元表达式括号，非贪婪正则
        会在内层右括号处提前截断，把 request=request 漏在匹配区之外 → 假红。
        AST 按关键字取，天然完整。返回每处调用的 {kwarg: 源码}。
        """
        import ast as _ast

        t = (BE / rel).read_text(encoding="utf-8")
        tree = _ast.parse(t)
        out: list[dict[str, str]] = []
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Call):
                continue
            fn = node.func
            nm = getattr(fn, "id", None) or getattr(fn, "attr", None)
            if nm != "record_audit":
                continue
            out.append({kw.arg or "*": _ast.unparse(kw.value) for kw in node.keywords})
        return out

    def test_migration_records_ip_from_request(self):
        # 迁移前这些点完全没有 ip_address；迁移后必须把 request 传进 helper。
        # webhook 系统路径（alerts 二处）无 request 可传，显式 request=None，
        # 由 test_system_paths_use_explicit_none 把守，不在此表。
        for rel in ("api/v1/silences.py", "api/v1/content_governance.py", "api/v1/model_kill_switch.py", "api/v1/counselor.py", "api/v1/gdpr.py", "api/v1/auth.py", "api/v1/uploads.py", "api/v1/user_upload.py", "api/v1/user_risk.py", "api/v1/admin.py", "api/v1/analytics_events.py", "api/v1/reports.py", "services/warning_service.py"):
            calls = self._record_audit_calls(rel)
            assert calls, f"{rel} 未找到 record_audit 调用"
            for c in calls:
                assert c.get("request") == "request", f"{rel} 的 record_audit 调用缺 request=request"
                assert "tenant_id" in c, f"{rel} 的 record_audit 调用缺 tenant_id（必填关键字）"

    def test_system_paths_use_explicit_none(self):
        # webhook 系统路径：无 user、无 request、无 tenant，必须显式三 None，
        # 禁止"忘记传"被 sentinel 误判为漏传 TypeError，也禁止手填 ip。
        # alerts/__init__.py 含 ack（有 request，走正常表）+ silenced（系统，走此表），
        # 故只断言"至少一处系统调用"，不断言全部。
        silenced = self._record_audit_calls("api/v1/alerts/__init__.py")
        sys_calls = [c for c in silenced if c.get("request") == "None"]
        assert sys_calls, "alerts silenced 路径必须有显式 request=None 的系统调用"
        for c in sys_calls:
            assert c.get("tenant_id") == "None"
        t = (BE / "api/v1/alerts/_helpers.py").read_text(encoding="utf-8")
        calls = self._record_audit_calls("api/v1/alerts/_helpers.py")
        assert calls, "alerts/_helpers.py 未找到 record_audit 调用"
        # helper 签名自带 operator_role="system" 默认，调用处透传形参，
        # 故此处只锁 request/tenant 双 None，不锁字面 role。
        assert 'operator_role: str = "system"' in t, "alerts/_helpers.py 系统角色默认值被改动"
        for c in calls:
            assert c.get("request") == "None", "alerts/_helpers.py 系统路径必须显式 request=None"
            assert c.get("tenant_id") == "None", "alerts/_helpers.py 系统路径必须显式 tenant_id=None"

class TestP235SilentDegradationRatchet:
    """#35 第一批：8 个真降级点接上 `record_silent_degradation`。"""

    BASELINE = 8

    def test_wiring_count(self):
        got = _count_degradation_wirings()
        assert got >= self.BASELINE, f"接线点 {got} < 棘轮 {self.BASELINE}"

    def test_helper_swallows_metric_failure(self):
        # helper 自身绝不能把 metrics 故障反弹给主流程（那是它存在的全部前提）
        import app.core.degradation as deg

        deg.record_silent_degradation("test.probe")  # 不得抛
        import unittest.mock as mock

        with mock.patch.dict("sys.modules", {"app.core.metrics": None}):
            deg.record_silent_degradation("test.probe.broken")  # 仍不得抛

    def test_wired_locations_documented(self):
        doc = AUDIT.read_text(encoding="utf-8")
        for loc in (
            "core.ws.publish_to_user",
            "core.ws.broadcast",
            "core.event_bus.publish",
            "core.pii_crypto.process_result_value",
            "api.metrics_helpers.collect_ml_quality",
            "api.metrics_helpers.collect_drift",
            "api.metrics_helpers.collect_canary",
        ):
            assert loc in doc, f"接线点 {loc} 未登记进审计文档"

    def test_batch6_bucket_counts_pinned(self):
        """第十二轮第六批 #35 收尾：候选清单**逐条裁定**后的桶计数棘轮。

        口径见 `tests/tools/classify_p2_35_batch6.py` 文档字符串（规则本身是
        交付物的一部分）。计数一变即红 → 强制重新跑扫描器+分类器并更新
        审计文档，防止「新增了一个静默降级却被静默放过」。

        桶含义（与分类器文档一致）：
          W 已接线 / P ImportError 特性探测 / S 自报失败 / D 脏数据探测 /
          C 清理路径 / H 检查型 / K 任务取消 / R 自恢复 / M 已有专用计数器 /
          G fail-closed 安全 / V 显式失败上报 / X 真降级留档（后续批待接）
        """
        import importlib.util

        tools = pathlib.Path(__file__).resolve().parents[1] / "tools"
        spec = importlib.util.spec_from_file_location(
            "classify_p2_35_batch6", tools / "classify_p2_35_batch6.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[attr-defined]
        # 直接使用本次 scan 的内存返回值：既保证不是陈旧快照，
        # 也避免测试调用 main() 重写已跟踪的 scan_p2_35_batch6_result.json。
        scan_spec = importlib.util.spec_from_file_location(
            "scan_p2_35_batch6", tools / "scan_p2_35_batch6.py"
        )
        scan_mod = importlib.util.module_from_spec(scan_spec)
        scan_spec.loader.exec_module(scan_mod)  # type: ignore[attr-defined]
        result = scan_mod.scan()
        counts: dict[str, int] = {}
        for rec in result["real_list"] + result["probe_list"]:
            p_ = BEPKG / rec["file"]
            try:
                src = p_.read_text(encoding="utf-8")
                tree = ast.parse(src)
            except Exception:
                continue
            target = None
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler) and node.lineno == rec["line"]:
                    target = node
                    break
            if target is None:
                continue
            fn_name = mod.enclosing(target, tree)
            body_src = mod.unparse(target)
            func_src = ""
            for fn in ast.walk(tree):
                if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name == fn_name:
                    if fn.lineno <= target.lineno <= (fn.end_lineno or fn.lineno):
                        func_src = mod.unparse(fn)
            bucket = mod.classify(rec, body_src, func_src)
            counts[bucket] = counts.get(bucket, 0) + 1

        expected = {
            "W": 112,  # 已接线（含第十一轮直调风格 2 处 + 第十二轮第五/六批 10 + 第十三轮前二十三批净 70：
                       # 第十九批纯裁定 +0，第二十批 alerts history detail 解析失败 +1，
                       # 第二十四批 ws 订阅循环崩溃重启窗口丢消息 +1，
                       # 第三十二批 metrics_helpers `_load_json` 产物损坏读不出 +1，
                       # 第三十三批 user_upload `_validate_mime_type` libmagic 不可用
                       # ⇒ MIME 校验被静默跳过（与校验通过完全同形）+1，
                       # 第三十四批 observability `_parse_detail_json` 审计详情
                       # JSON 损坏⇒渲染成 0 值假记录（与「无 detail」同形）+1，
                       # 第三十六批 2 处：text_m2_bert_predictor 推理失败⇒对拍
                       # 样本静默消失（与第十六批 compare_failed 同链同语义）
                       # +1、log_sanitizer 脱敏失败⇒未脱敏 PII 无痕放行
                       # （exc_info=实例 ⇒ len() TypeError 实测可达）+1，
                       # 第三十七批 1 处：model_predict.fusion canary 事件落库
                       # 失败⇒回滚率判据缺样本（生产中唯一落库的 INFERENCE/
                       # FALLBACK 写入方）+1）
            # 2026-11 安全整改：user_upload `_validate_mime_type` 由 fail-open
            # 跳过校验改为 fail-closed 503 拒绝（handler 内新增 raise）。扫描器
            # 排除含 raise 的 handler ⇒ 不再计为可静默降级候选，W 109→108；
            # 同批新增 1 处未接线 handler（D 型）⇒ D 22→23。总数 342 不变。
            # 2026-11-03 来访者预警邮件（warning_email）3 处接线：收件人解析失败、
            # 投递失败、事件 payload 异常均记 services.warning_email.* 降级计数
            # ⇒ W 108→111。
            # 2026-12 账号会话撤销：WS 定期账号状态复核的 DB 查询失败接入
            # core.ws.auth_recheck_db_failed，W 111→112；不改变数据库撤销结果，
            # 下一周期继续复核。
            # REV-2026-10-20：S2/S5/S6 修复新增 6 处降级接线（review 关键词容错解析、
            # PDF CJK 字体注册失败、预警提交失败、干预生成失败 ×3 调用链），
            # W 103→109、总数 334→340。
            "P": 15,   # ImportError 特性探测（第十一批首次把探针记录本身接线：file_security
                        # 的 ImportError 探针分支 wired=True → W，P 16→15；总数 334 不变）
            "S": 34,   # 自报失败（metrics/sentry/otel/gauge；第三十二批
                       # metrics_helpers `_load_json` 由 S 改判接线 ⇒ 36→35；
                       # 第三十六批 log_sanitizer 脱敏失败实测可达（exc_info=实例）
                       # ⇒ 35→34）
            "D": 23,   # 脏数据探测（2026-11：+1 条未接线 handler，见上方 W 注释）
            "C": 8,    # 清理路径（2026-12：正常 WS 断线由 G 粗判改归 C，+1）
            "H": 6,    # 检查型
            "K": 11,   # 任务取消
            "R": 4,    # 自恢复（第二十四批把 ws pubsub 循环崩溃从 R 改判接线：见下；
                       # 2026-12 WS 接收超时后 continue 驱动下一轮复核，+1）
            "M": 7,    # 已有专用计数器（2026-11-03：scheduler_support._notify_warning 邮件
                       # 通道异常与 WebSocket 共用 warning_notify_failed_total 口径
                       # ⇒ M 6→7）
            "G": 8,    # fail-closed 安全（第三十三批：user_upload `_validate_mime_type`
                       # 原被分类器粗判 G，但它是**fail-open 放行**（跳过校验继续
                       # 上传）而非 fail-closed 拒绝，故改判接线 ⇒ G 8→7。
                       # ROUND_18 M2：core/ws.py `websocket_endpoint` 撤销检查
                       # 基础设施不可用 ⇒ 关闭码 4503 拒绝建连（fail-closed 拒绝，
                       # 非降级）⇒ G 7→8，总数 340→341。
                       # 2026-12 账号会话撤销：正常断线/接收超时先用窄规则
                       # 分别归 C/R，定期 DB 复核失败已接 W；G 仍为 8。）
            "V": 2,    # 显式失败上报
            "F": 2,    # 保守 fail-safe（宁可少清理/不发）
            "X": 122,  # 真降级留档（ROUND_35 +1，见本注释末段；第十九批纯裁定不变；第二十批 1 处实记录 X→W：
                       # 告警 history detail JSON 解析失败 → 空壳 item 照常入列表；
                       # 故 X 120→119、W 95→96；总数 334 不变。
                       # 第二十三批纯裁定不变；第二十四批接线的 ws pubsub 循环
                       # 崩溃原分类为 R（sleep+restart 自愈启发式），非 X，
                       # 故 X 维持 119、W 96→97、R 4→3。
                       # 第三十二/三十三批接线的两条原分类为 S/G，非 X，
                       # 故 X 维持 119；第三十四批接线的
                       # `_parse_detail_json` 原分类为 X ⇒ X 119→118、W 99→100。
                       # 第三十六批 text_m2_bert_predictor 推理失败原分类为 X
                       # ⇒ X 118→117、W 100→101（同批 log_sanitizer 原分类为 S）。
                       # 第三十七批 model_predict.fusion canary 事件落库失败
                       # 原分类为 X ⇒ X 117→116、W 102→103。
                       # 2026-11-02 工作树 +1：auto_rollback_service.release_check_lock
                       # 的 CAS 释放失败（warning + return False，调用方不检查，
                       # 锁靠 TTL 兜底）来自既存未提交的分令牌锁改动，非本批
                       # 来源纠偏所加；仍为 X（未接线），总数 341→342。
                       # 2026-11-03：auth_service 验证码重置尝试计数账本不可用
                       # （CacheUnavailableError，fe5b117 引入）仅 error 日志后继续
                       # ⇒ X 117→118；同批 warning_email 3 处已接
                       # record_silent_degradation（见 W 注），不计入 X；
                       # 本轮 M+1/W+3/X+1 ⇒ 总数 342→347。
                       # 前序口径：第十八批 3 处 X→W（金丝雀检查失败洗白 /
                       # 训练任务 Redis 列表回退 / 训练任务 Redis 更新失败），
                       # X 126→123→120、W 89→92→95；
                       # 第十七批 X 126→123、W 89→92；第十六批 X 130→126、W 85→89。）
                       # ROUND_35（2026-11-06）：M-08 EXIF 清洗改为 img.save 重编码后，
                       # 新增「临时文件清理失败静默忽略」handler
                       # （file_security_service.strip_image_exif 内
                       #  tmp_path.unlink(missing_ok=True) 的 except Exception: pass）。
                       # 分类器 C 桶只认 aclose/close/stop/cancel，且只检查 handler
                       # 体内文本（此处仅 pass），故如实判 X；不改动分类器以免牵动
                       # 331 条历史裁定。真降级候选 331→332、X 118→119、W 111 不变。
                       # 2026-12 账号会话撤销新增 3 条 X：撤销通知发送失败、
                       # 撤销关闭失败（均继续幂等 disconnect），以及提交后
                       # revoke_user_connections 整体通知失败（DB 撤销已提交，
                       # 跨节点即时通知可能缺失，30 秒状态复核兜底）。X 119→122，
                       # 候选总数 348→354；逐条位置与风险见审计附录。
        }
        assert counts == expected, (
            "#35 候选裁定桶计数发生变化，必须重跑 tests/tools/scan_p2_35_batch6.py "
            "+ classify_p2_35_batch6.py 并更新审计文档：\n"
            f"  got={dict(sorted(counts.items()))}\n  exp={dict(sorted(expected.items()))}"
        )

    def test_batch6_locations_wired_in_code_and_doc(self):
        """第十二轮第六批 4 个新接线点：源码与审计文档**双向**核对。

        只查文档会漏"登记了但没接线"，只查源码会漏"接了但没登记"，故两侧都要。
        """
        pairs = (
            (
                "services.risk_service_assessment.structured_predict_fallback",
                "services/risk_service_assessment.py",
            ),
            (
                "services.drift_monitoring_service.resolve_canary_version_failed",
                "services/drift_monitoring_service.py",
            ),
            (
                "services.shadow_comparison_service.commit_shadow_stats_failed",
                "services/shadow_comparison_service.py",
            ),
            (
                "api.validation.job_store.create.redis_fallback",
                "api/v1/validation.py",
            ),
            # ── 第十二轮第六批新增 5 个（含第五批漏登记的 4 个，一并收口）──
            (
                "core.model_engine.predict.text_ml_all_unavailable",
                "core/model_engine/predict_text.py",
            ),
            (
                "core.model_engine.predict.physiological_model_not_found",
                "core/model_engine/predict_physiological.py",
            ),
            (
                "core.model_engine.predict.physiological_prediction_failed",
                "core/model_engine/predict_physiological.py",
            ),
            (
                "tasks.scheduler.upload_reference_query_failed",
                "tasks/scheduler_cleanup.py",
            ),
            (
                "tasks.pdf_report.save_pdf_bytes_failed",
                "tasks/pdf_report.py",
            ),
            (
                "api.model_predict._common.assessment_save_schedule_failed",
                "api/v1/model_predict/_common.py",
            ),
        )
        doc = AUDIT.read_text(encoding="utf-8")
        for loc, rel in pairs:
            src = (BE / rel).read_text(encoding="utf-8")
            assert f'"{loc}"' in src, f"{rel} 未接线（源码找不到 location 字面量）: {loc}"
            assert loc in doc, f"接线点 {loc} 未登记进审计文档"

class TestP235WiringIsNotDeadCode:
    """全仓闸门：接线语句**不得位于 except handler 内 return/raise 之后**。

    第五批踩中：脚本按"logger.warning 块 + return"做锚点插入时，两处接线被插到
    `return None` / `return []` **之后** —— 语法合法、py_compile 通过、位置断言也能
    找到字面量，但**运行时永远执行不到**（假接线，与第四批的 am_sync 同族）。
    ⇒ 用 AST 扫全仓：handler 体里一旦出现过 return/raise，其后的接线即判死。
    读文件用 utf-8-sig：app/api/v1/__init__.py 带 BOM，直接 utf-8 读会解析失败。
    """

    def test_no_wiring_after_return_or_raise(self):
        bad: list[str] = []
        for f in sorted(BE.rglob("*.py")):
            if "__pycache__" in f.parts:
                continue
            try:
                tree = ast.parse(f.read_text(encoding="utf-8-sig"))
            except SyntaxError as exc:  # pragma: no cover - 语法错由 py_compile 抓
                raise AssertionError(f"{f.as_posix()} 解析失败: {exc}") from exc
            for node in ast.walk(tree):
                if not isinstance(node, ast.ExceptHandler):
                    continue
                terminated = False
                for stmt in node.body:
                    for sub in ast.walk(stmt):
                        if isinstance(sub, ast.Call) and (
                            getattr(sub.func, "id", None) or getattr(sub.func, "attr", None)
                        ) == "record_silent_degradation":
                            if terminated:
                                bad.append(f"{f.relative_to(REPO).as_posix()}:{sub.lineno}")
                    if isinstance(stmt, (ast.Return, ast.Raise)):
                        terminated = True
        assert not bad, (
            "以下接线位于 return/raise 之后 = 永远执行不到的死接线: " + ", ".join(bad)
        )

class TestP232ModelMetadataContradictionRecorded:
    """#32 模型元数据：审计结论（"无第二定义处"）与审查原文（3 份）硬矛盾。

    本轮**只裁定不合并**：三份定义处实测都还在，用事实锁固定；将来任一份被合并或
    删除，本测试会红 → 强制同步审计文档，防止"悄悄改了但文档还写着没改"。
    """

    def test_four_definition_sites_still_exist(self):
        # 实测：模型元数据有 **4 处**定义（审查原文说 3 份，第九轮审计说"无第二定义处"）
        reg = (BE / "core/model_registry.py").read_text(encoding="utf-8")
        compat = (BE / "core/model_compatibility.py").read_text(encoding="utf-8")
        v2 = (BE / "core/model_registry_v2.py").read_text(encoding="utf-8")
        assert "MODEL_PATHS: dict[str, str]" in reg, "MODEL_PATHS 定义处应仍在"
        assert "MODEL_REGISTRY: dict[str, ModelMetadata]" in reg, "MODEL_REGISTRY 定义处应仍在"
        assert (
            "MODEL_COMPATIBILITY_REGISTRY: dict[str, ModelCompatibilityInfo]" in compat
        ), "MODEL_COMPATIBILITY_REGISTRY 定义处应仍在"
        assert "class ModelRegistryV2" in v2, "registry_v2 定义处应仍在"

    def test_risk_label_duality_still_exists(self):
        # low/medium（契约输出） vs mild/moderate（分档阈值键）两套标签并存
        risk = (BE / "core/model_engine/risk.py").read_text(encoding="utf-8")
        thr = (BE / "core/risk_thresholds.py").read_text(encoding="utf-8")
        assert '"medium"' in risk, "risk.py 仍应返回 medium 标签（契约输出）"
        assert "mild" in thr and "moderate" in thr, "risk_thresholds 仍用 mild/moderate"

    def test_filename_sanitizers_exemption_still_exists(self):
        """#32 文件名清洗：3 实现语义不等价、不合并（审计豁免）。

        三个实现的语义差异（实测，勿凭印象）：
        - `admin.py::_sanitize_filename` / `user_risk.py::_sanitize_filename`：
          正则 `[^A-Za-z0-9_\\-.]` → 保留下划线/连字符/点号，**无长度限制**；
        - `reports.py::_safe_export_filename`：仅 ASCII 字母数字（`_-.` 也替换），
          **有长度截断**（`_MAX_SAFE_NAME_LEN`）+ 空值兜底 "export"。

        合并会改变至少一个调用方的文件名契约 → 业务决策，不合并；
        书面依据见 `docs/RETENTION_REGISTRY.md` 的 RES-P2-032-03。
        任一处被删/被合并，本测试红 → 强制同步登记册与审计文档。
        """
        admin = (BE / "api/v1/admin.py").read_text(encoding="utf-8")
        user_risk = (BE / "api/v1/user_risk.py").read_text(encoding="utf-8")
        reports = (BE / "api/v1/reports.py").read_text(encoding="utf-8")
        assert r're.sub(r"[^A-Za-z0-9_\-.]", "_", name)' in admin, (
            "admin.py 的 _sanitize_filename 正则应仍在（豁免对象）"
        )
        assert r're.sub(r"[^A-Za-z0-9_\-.]", "_", name)' in user_risk, (
            "user_risk.py 的 _sanitize_filename 正则应仍在（豁免对象）"
        )
        assert "_MAX_SAFE_NAME_LEN" in reports, (
            "reports.py 的长度限制应仍在（与另两处语义不同的证据）"
        )

    def test_exemptions_registered_in_retention_registry(self):
        """#32 三项裁定的书面保留必须登记进 RETENTION_REGISTRY.md。

        只写在审计文档里 = 口头依据（建册动因同型）；登记册是机器可追溯的落点。
        """
        reg = (DOCS / "RETENTION_REGISTRY.md").read_text(encoding="utf-8")
        for entry in ("RES-P2-032-01", "RES-P2-032-02", "RES-P2-032-03"):
            assert entry in reg, f"{entry} 未登记进保留登记册（#32 收尾要求书面保留）"

    def test_contradiction_ruling_appended(self):
        # 裁定必须以"追加"方式落到 P2_09 审计文档，不得删改原文
        t = (DOCS / "P2_09_ROUND9_AUDIT.md").read_text(encoding="utf-8")
        assert "追加更正" in t
        assert "MODEL_COMPATIBILITY_REGISTRY" in t or "model_registry_v2" in t, (
            "模型元数据矛盾裁定应追加进 P2_09 审计文档"
        )

class TestP234RaiseClassificationSynced:
    """#34 分类表与审计文档同步（棘轮 + 文档同步，#38 范式）。"""

    def _classify(self) -> dict[str, int]:
        buckets: dict[str, int] = {}
        for p in (BE).rglob("*.py"):
            if "__pycache__" in p.parts:
                continue
            try:
                tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            except Exception:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Raise) or not isinstance(node.exc, ast.Call):
                    continue
                fn = node.exc.func
                name = getattr(fn, "id", None) or getattr(fn, "attr", None) or "other"
                key = "HTTPException" if name == "HTTPException" else (
                    "ServiceError" if str(name).endswith("ServiceError") else "other_raise"
                )
                buckets[key] = buckets.get(key, 0) + 1
        return buckets

    def test_classification_counts_synced_with_doc(self):
        got = self._classify()
        doc = AUDIT.read_text(encoding="utf-8")
        for k, v in sorted(got.items()):
            token = f"{k}={v}"
            assert token in doc, (
                f"#34 分类计数 {token} 未与 {AUDIT.name} 同步；"
                f"改了源码就必须同步审计文档（棘轮）"
            )

class TestScannerSelfProof:
    """扫描器自证：判据必须能命中已知违规，否则是"报 0 型假闸门"。"""

    def test_operation_log_detector_hits_known_violation(self):
        src = "from app.models.admin import OperationLog\nlog = OperationLog(operator_id=1)\n"
        tree = ast.parse(src)
        hits = [
            n for n in ast.walk(tree)
            if isinstance(n, ast.Call)
            and (getattr(n.func, "id", None) or getattr(n.func, "attr", None)) == "OperationLog"
        ]
        assert len(hits) == 1, "OperationLog 判据失效（应命中 1 处）"

    def test_orphan_detector_distinguishes_used_from_orphan(self):
        # 构造：A 组件被 import，B 组件无人引用 —— 判据应只把 B 判为孤儿
        used = "import C from '@/components/common/A.vue'\n"
        assert re.search(r"from ['\"].*A\.vue['\"]", used)
        assert not re.search(r"from ['\"].*ZzzOrphan\.vue['\"]", used)

class TestModuleLevelNamesDefined:
    """本轮真事故的回归闸：给已有文件加 `logger.warning` 却没定义 `logger`。

    教训（第十一轮 CI 红，backend-coverage 6 failed / 6730 passed）：
    `fusion.py` 原本没有 `logger`，我加 `logger.warning(...)` 时只跑了
    `py_compile`（只查语法、不查名字绑定）→ 模块 import 不报错，运行时才
    `NameError: name 'logger' is not defined`，把 6 个融合测试打红。

    判据：按作用域收集定义（模块级 + 每个函数/类/推导式内的局部名 +
    函数参数 + 异常处理器名 + global/nonlocal 声明 + import 绑定 + builtins），
    再检查每个 `Name(ctx=Load)` 是否在**其所在作用域链**上可解析。
    解析不到 ⇒ 模块 import 不报错但运行期 NameError，正是本事故的形态。
    """

    # 本轮改动过、且新增了 logger/record_audit 等调用的文件 —— 逐个核对
    TARGETS = [
        "core/model_engine/fusion.py",
        "core/ws.py",
        "core/event_bus.py",
        "core/pii_crypto.py",
        "core/degradation.py",
        "core/audit.py",
        "api/v1/silences.py",
        "api/v1/content_governance.py",
        "api/v1/model_kill_switch.py",
        "api/v1/metrics_helpers.py",
        "services/observability_service.py",
    ]

    @staticmethod
    def _scope_names(node: ast.AST) -> set[str]:
        """收集 node 直接作用域内的定义名（不进入嵌套函数/类）。"""
        names: set[str] = set()

        def add_target(t_: ast.AST) -> None:
            for n in ast.walk(t_):
                if isinstance(n, ast.Name):
                    names.add(n.id)

        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.Lambda, ast.ClassDef)):
            raw = getattr(node, "body", [])
            if isinstance(raw, list):
                body = list(raw)
            elif raw is None:
                body = []
            else:
                body = []  # Lambda.body 是单个表达式，无语句级定义
            if isinstance(node, ast.Lambda):
                body = []  # lambda 体是单表达式，参数已单列
            for stmt in body:
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    names.add(stmt.name)
                elif isinstance(stmt, ast.Assign):
                    for t_ in stmt.targets:
                        add_target(t_)
                elif isinstance(stmt, (ast.AnnAssign, ast.AugAssign)):
                    add_target(stmt.target)
                elif isinstance(stmt, (ast.For, ast.AsyncFor)):
                    add_target(stmt.target)
                elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                    for item in stmt.items:
                        if item.optional_vars is not None:
                            add_target(item.optional_vars)
                elif isinstance(stmt, ast.Import):
                    for a in stmt.names:
                        names.add(a.asname or a.name.split(".")[0])
                elif isinstance(stmt, ast.ImportFrom):
                    for a in stmt.names:
                        if a.name != "*":
                            names.add(a.asname or a.name)
                elif isinstance(stmt, ast.ExceptHandler) and stmt.name:
                    names.add(stmt.name)
                elif isinstance(stmt, (ast.Global, ast.Nonlocal)):
                    names.update(stmt.names)
                elif isinstance(stmt, ast.ExceptHandler):
                    pass  # except ... : 无名绑定不贡献名字
                # 控制流块继续向下（if/try/for/while 与所在作用域同名）
                for sub in ast.walk(stmt):
                    if sub is stmt:
                        continue
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                                        ast.Lambda)):
                        continue  # 嵌套作用域单独处理
                    if isinstance(sub, (ast.Global, ast.Nonlocal)):
                        names.update(sub.names)
                    elif isinstance(sub, ast.ExceptHandler):
                        if sub.name:
                            names.add(sub.name)
                    elif isinstance(sub, (ast.For, ast.AsyncFor)):
                        add_target(sub.target)
                    elif isinstance(sub, (ast.With, ast.AsyncWith)):
                        for item in sub.items:
                            if item.optional_vars is not None:
                                add_target(item.optional_vars)
                    elif isinstance(sub, (ast.AnnAssign, ast.AugAssign)):
                        add_target(sub.target)
                    elif isinstance(sub, ast.Assign):
                        for t_ in sub.targets:
                            add_target(t_)
                    elif isinstance(sub, (ast.AnnAssign, ast.AugAssign)):
                        add_target(sub.target)
                    elif isinstance(sub, (ast.For, ast.AsyncFor)):
                        add_target(sub.target)
                    elif isinstance(sub, (ast.With, ast.AsyncWith)):
                        for item in sub.items:
                            if item.optional_vars is not None:
                                add_target(item.optional_vars)
                    elif isinstance(sub, ast.ExceptHandler) and sub.name:
                        names.add(sub.name)

        # 函数/类/lambda 参数
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            a = node.args
            for arg in (list(a.posonlyargs) + list(a.args) + list(a.kwonlyargs)
                        + ([a.vararg] if a.vararg else []) + ([a.kwarg] if a.kwarg else [])):
                names.add(arg.arg)
        # 推导式/生成器表达式的循环变量与条件作用域（Python 3 中它们有独立作用域，
        # 但其绑定对同一推导式内部可见 —— 近似：把本节点子树里所有推导式的 target 收进来）
        for sub in ast.walk(node):
            if isinstance(sub, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                for gen in sub.generators:
                    for n in ast.walk(gen.target):
                        if isinstance(n, ast.Name):
                            names.add(n.id)
        # 函数体内的 import（本仓大量使用函数内延迟 import）：
        # 只在**本作用域内**的 import 才算本作用域可见，故按行号范围过滤。
        if not isinstance(node, ast.Module):
            lo = getattr(node, "lineno", 0)
            hi = getattr(node, "end_lineno", 0)
            for sub in ast.walk(node):
                if isinstance(sub, (ast.Import, ast.ImportFrom)):
                    if lo <= getattr(sub, "lineno", 0) <= hi:
                        if isinstance(sub, ast.Import):
                            for a in sub.names:
                                names.add(a.asname or a.name.split(".")[0])
                        else:
                            for a in sub.names:
                                if a.name != "*":
                                    names.add(a.asname or a.name)
        return names

    def test_used_names_are_defined_or_imported(self):
        import builtins as _b

        bad: list[str] = []
        for rel in self.TARGETS:
            src = (BE / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)

            # 建作用域链：每个函数/类/模块节点 -> 定义名集合
            scopes: list[tuple[ast.AST, set[str]]] = [(tree, self._scope_names(tree))]
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                    scopes.append((node, self._scope_names(node)))
            # 按包含关系建父子链（用 col_offset/lineno 近似嵌套深度）
            def parents(node: ast.AST) -> list[set[str]]:
                chain: list[set[str]] = []
                for scope_node, names in scopes:
                    if scope_node is node:
                        continue
                    if isinstance(scope_node, ast.Module):
                        chain.append(names)
                        continue
                    if isinstance(node, ast.AST) and isinstance(scope_node, ast.AST):
                        # node 的行号 >= scope 起始行 且 < scope 结束行 视为嵌套
                        if (getattr(node, "lineno", 0) >= getattr(scope_node, "lineno", 0)
                                and getattr(node, "end_lineno", 0) <= getattr(scope_node, "end_lineno", 0)):
                            chain.append(names)
                return chain

            for node in ast.walk(tree):
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                    if node.id in self._scope_names(tree):
                        continue
                    chain = parents(node)
                    if any(node.id in names for names in chain):
                        continue
                    if node.id in dir(_b) or node.id in {"__file__", "__name__", "__path__"}:
                        continue
                    bad.append(f"{rel}:{node.lineno} {node.id}")
        assert not bad, "引用了未定义/未导入的名字（运行期 NameError 形态）:\n" + "\n".join(
            sorted(set(bad))[:20]
        )
