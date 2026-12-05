from __future__ import annotations

import asyncio
import os
import sys
from datetime import date
from pathlib import Path

# Fix Windows DLL issues with sklearn/pandas/numpy
# Must be set BEFORE importing any scientific computing libraries
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
os.environ.setdefault("OMP_NUM_THREADS", "1")

import pytest
import pytest_asyncio
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

# pytest-asyncio 配置
pytestmark = pytest.mark.asyncio(loop_scope="function")

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
# 仓库根 scripts/ 与 backend/scripts/ 都是命名空间包，部分历史测试还直接导入
# scripts 下的同级模块。显式补齐两个路径，避免这些用例仅因其他测试先修改
# sys.path 才被收集/执行（单文件或分组运行时曾整模块 skip）。
for _script_path in (REPO_ROOT, REPO_ROOT / "scripts"):
    if str(_script_path) not in sys.path:
        sys.path.append(str(_script_path))

# AUDIT-2026-09-30-P1-6: 原值 "test-secret-key-for-ci-only" 仅 27 字符，
# 在模拟 APP_ENV=production 的用例中会撞上新增的密钥强度下限（≥32 字符 / ≥2 类字符）。
# 测试密钥本身也应当是"强密钥"——这样既不会掩盖生产校验，也不会因放宽校验而失真。
os.environ.setdefault(
    "JWT_SECRET_KEY", "test-secret-key-for-ci-only-2026-not-for-production"
)
# P1-SEC-001 修复：为测试环境提供 PII 加密密钥（仅用于单元测试，非生产密钥）
os.environ.setdefault(
    "PII_ENCRYPTION_KEY", "test-pii-key-for-unit-tests-only-not-for-production"
)
# H-Core-7 修复：seed.py 在模块导入时读取 E2E_*_PASSWORD，必须在 app 导入前设置
os.environ.setdefault("E2E_ADMIN_PASSWORD", "TestAdminPwd-2024-Secure!")
os.environ.setdefault("E2E_COUNSELOR_PASSWORD", "TestCounselorPwd-2024-Secure!")
os.environ.setdefault("E2E_USER_PASSWORD", "TestUserPwd-2024-Secure!")

# CI 环境 DATABASE_URL 可能指向 PostgreSQL, 但测试引擎默认用 SQLite (TEST_DATABASE_URL 未设置).
# 覆盖 DATABASE_URL 确保 settings.database_url 与测试引擎一致, 避免 _is_sqlite 误判
# (monitoring.py 的 to_char vs strftime 选择) 和模块级 engine 事件循环不匹配.
# W1-1 (2026-11-29): pytest-xdist 并行时每个 worker 必须用自己的库文件, 否则多个 worker
# 同时写同一个 SQLite 会撞库 (历史文档因此一直禁止并发跑后端测试)。串行时 worker 为 main,
# 文件名退化为 test_app_main.db; 分库文件名已被 .gitignore 的 test_app_*.db 覆盖.
# ⚠ 本文件下方第 296 行附近的测试引擎与 app 引擎必须指向**同一个**文件: 两处共用
# _TEST_DB_URL, 不能各自硬编码, 否则 setup_schema 建表写 A 文件、走 app/settings 引擎的
# fixture 连 B 文件, 全量 no such table。
_xdist_worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
# 显式 TEST_DATABASE_URL 优先；同时同步 DATABASE_URL，确保夹具引擎与 app
# 运行时引擎指向同一个库。否则只设置前者时，建表/清表在 A 库、API 请求
# 却可能查 B 库，出现间歇性 no such table。未显式指定时保持原有按 worker
# 分库行为（包括覆盖外部 DATABASE_URL 的既有测试口径）。
_TEST_DB_URL = os.environ.get("TEST_DATABASE_URL") or (
    f"sqlite+aiosqlite:///./test_app_{_xdist_worker}.db"
)
os.environ["DATABASE_URL"] = _TEST_DB_URL


def _bootstrap_libmagic() -> bool:
    """把 python-magic 自带的 libmagic 注入 PATH/MAGIC（必须在导入 app 之前）。

    Windows 上 python-magic 依赖 ``site-packages/magic/libmagic`` 下的
    ``libmagic.dll`` + ``magic.mgc``，两者都不在宿主 PATH 时 ``import magic``
    会失败、上传接口随后 503。这里探测并显式设置，避免依赖开发者手工配环境变量。

    Returns:
        True = 已找到并注入；False = 未找到（此时注入替身模块，上传用例在
        collection 阶段被明确 skip，而不是以 503 失败）。
    """
    import importlib.machinery
    import importlib.util
    import types

    # 本 conftest 可能被以不同模块名重复导入（例如 tests/contract/conftest.py
    # 里的 ``from tests.conftest import ...`` 会再执行一遍本文件的模块级代码）。
    # 若替身已在 sys.modules 里，直接返回：既不重复设置 PATH/MAGIC，也避免
    # find_spec() 遇到 __spec__ is None 的 ModuleType 时抛 ValueError。
    # 2026-11-09 CI contract-test 279 errors (magic.__spec__ is None) 根因。
    existing = sys.modules.get("magic")
    if getattr(existing, "_BYSJ_LIBMAGIC_STUB", False):
        return False

    candidates: list[Path] = []
    try:
        spec = importlib.util.find_spec("magic")
    except (ImportError, ValueError):
        # __spec__ 为 None 的模块（含第三方替身）同样按「找不到」处理。
        spec = None
    if spec and spec.submodule_search_locations:
        candidates.extend(
            Path(location) / "libmagic"
            for location in spec.submodule_search_locations
        )
    # venv 兜底路径（find_spec 在部分布局下拿不到子目录）
    candidates.append(
        Path(sys.prefix) / "Lib" / "site-packages" / "magic" / "libmagic"
    )

    for lib_dir in candidates:
        mgc = lib_dir / "magic.mgc"
        if not mgc.is_file():
            continue
        os.environ["PATH"] = f"{lib_dir}{os.pathsep}" + os.environ.get("PATH", "")
        os.environ.setdefault("MAGIC", str(mgc))
        return True

    # 找不到 libmagic 时不能让整个 app 导入失败（import magic 会抛 OSError），
    # 注入替身保证其余用例可运行；上传用例由 collection hook 明确 skip。
    stub = types.ModuleType("magic")

    class MagicException(RuntimeError):
        """与 python-magic 的异常类型兼容，供上传 fail-closed 分支捕获。"""

    def _unavailable(*_args, **_kwargs):
        raise MagicException(
            "libmagic 不可用：未找到 site-packages/magic/libmagic/magic.mgc。"
            "Windows 安装方式见 docs/test-overview.md#windows-libmagic"
        )

    stub.MagicException = MagicException  # type: ignore[attr-defined]
    stub.from_buffer = _unavailable  # type: ignore[attr-defined]
    stub.from_file = _unavailable  # type: ignore[attr-defined]
    # 给替身一个合法的 __spec__：任何后续 importlib.util.find_spec("magic")
    # 或 importlib.reload() 都不会再因 __spec__ is None 抛 ValueError。
    stub.__spec__ = importlib.machinery.ModuleSpec("magic", loader=None)
    stub._BYSJ_LIBMAGIC_STUB = True  # type: ignore[attr-defined]
    sys.modules["magic"] = stub
    return False


LIBMAGIC_AVAILABLE = _bootstrap_libmagic()
LIBMAGIC_SKIP_REASON = (
    "libmagic 不可用（未找到 magic/libmagic/magic.mgc）；上传用例跳过。"
    "Windows 安装方式见 docs/test-overview.md#windows-libmagic"
)


def pytest_collection_modifyitems(config, items) -> None:
    """libmagic 缺失时明确 skip 上传类用例，而不是让其以 503 失败。"""
    if LIBMAGIC_AVAILABLE:
        return
    for item in items:
        if "upload" in item.path.name.lower():
            item.add_marker(pytest.mark.skip(reason=LIBMAGIC_SKIP_REASON))


from starlette.requests import Request as StarletteRequest

from app.core.database import get_db
from app.core.deps import get_current_user, oauth2_scheme
from app.core.security import get_password_hash
from app.main import app
from app.models import Base
from app.models.admin import EducationContent, ModelFeedback
from app.models.intervention import (
    InterventionPlan,
    InterventionTask,
    InterventionTemplate,
    TaskExecution,
)
from app.models.risk import RiskAssessment, WarningNotification
from app.models.user import User, UserCounselorBinding

Request = StarletteRequest

# v1.39 R3 RISK-4: autouse mock ObservabilityExporter, 避免 60s 调度干扰测试时长
from unittest.mock import AsyncMock
from unittest.mock import MagicMock as _MagicMock


def pytest_configure(config):
    """注册自定义 marker（P1 可复现性：needs_redis fail-fast）。"""
    config.addinivalue_line(
        "markers", "needs_redis: 需要真实 Redis，缺失时快速失败而非挂起"
    )


_REDIS_PROBE: bool | None = None


def _probe_redis_available(timeout: float = 2.0) -> bool:
    """探测 REDIS_URL 是否可连（短超时），结果缓存，避免每个测试重复探测。

    P1 修复：此前 Redis 未启动时测试挂起而非快速失败。本探测只做 TCP 连通性
    判断，不抛异常；是否阻断由下方的 needs_redis 自动 fixture 决定。
    """
    global _REDIS_PROBE
    if _REDIS_PROBE is not None:
        return _REDIS_PROBE
    import socket
    from urllib.parse import urlparse

    url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    try:
        parts = urlparse(url)
        host, port = parts.hostname or "localhost", parts.port or 6379
        with socket.create_connection((host, port), timeout=timeout):
            _REDIS_PROBE = True
    except OSError:
        _REDIS_PROBE = False
    return _REDIS_PROBE


@pytest.fixture(autouse=True)
def _redis_fail_fast(request):
    """P1: 标记为 needs_redis 的测试在 Redis 不可用时快速失败（2s 内），而非挂起。

    未标记的测试不受影响（保持现有行为）。
    """
    if request.node.get_closest_marker("needs_redis") is None:
        return
    if not _probe_redis_available():
        pytest.fail(
            "Redis 不可用（REDIS_URL="
            + os.environ.get("REDIS_URL", "redis://localhost:6379/0")
            + "），已快速失败。请先启动 redis（docker compose up -d redis）后重跑。",
            pytrace=False,
        )


@pytest.fixture(autouse=True)
def mock_observability_exporter(monkeypatch):
    """v1.39: 自动 mock ObservabilityExporter.start/stop, 避免真实 60s 调度."""
    mock_exporter = _MagicMock()
    mock_exporter.start = AsyncMock()
    mock_exporter.stop = AsyncMock()
    monkeypatch.setattr(
        "app.services.observability_exporter.ObservabilityExporter",
        lambda: mock_exporter,
    )
    return mock_exporter


@pytest.fixture(autouse=True)
def _allow_app_logger_propagate_for_caplog():
    """测试基础设施修复: 让 app logger 临时传播到 root, 使 pytest caplog 可捕获.

    背景: logging_config.py 中 ``app`` logger 配置 ``propagate=False`` 以避免
    root logger 重复打印. 但 pytest 的 ``caplog`` fixture 默认只在 root logger
    上挂载 LogCaptureHandler, 故当 configure_logging() 已被某次 TestClient
    启动调用后, app.* 模块的日志不再进入 caplog, 导致依赖 caplog 断言的测试
    在合并运行时集体失败 (单文件运行时 configure_logging 未触发, 仍走默认 propagate=True).

    本 fixture 在测试期间临时将 propagate 改为 True, 测试结束后恢复原值,
    不影响生产环境日志配置.
    """
    import logging

    app_logger = logging.getLogger("app")
    original_propagate = app_logger.propagate
    app_logger.propagate = True
    try:
        yield
    finally:
        app_logger.propagate = original_propagate


@pytest.fixture(autouse=True)
def _reset_global_executors():
    """每个测试前重置全局线程池/资源，防止前一个 TestClient lifespan shutdown 关闭的资源影响后续测试.

    背景: TestClient 关闭时触发 lifespan shutdown, 调用 ``shutdown_pdf_executor()``
    关闭 ``risk_service._pdf_executor`` 全局线程池. 后续不使用 ``client`` fixture
    的测试 (如直接调用 ``RiskService.export_risk()``) 会因 executor 已关闭而抛
    ``RuntimeError: cannot schedule new futures after shutdown``.
    """
    from concurrent.futures import ThreadPoolExecutor

    try:
        import app.services.risk_service as _rs

        if _rs._pdf_executor._shutdown:
            _rs._pdf_executor = ThreadPoolExecutor(
                max_workers=4, thread_name_prefix="pdf_gen"
            )
    except Exception:
        pass
    # 重置全局 event_bus, 防止跨测试 event loop 的 handler/queue 泄漏
    try:
        from app.core.event_bus import event_bus

        event_bus.reset()
    except Exception:
        pass
    # PB-09 修复: 重置全局 metrics Counter/Histogram/Gauge, 防止跨测试污染.
    # 背景: app/core/metrics.py 的 http_requests_total 等是模块级全局单例,
    # FastAPI 中间件每次 HTTP 请求都会递增 http_requests_total.
    # test_stab_p2_011_slo 中 _compute_availability() 读取全局 Counter 计算 SLI,
    # 若前序测试通过 TestClient 发起过 HTTP 请求, 残留计数会让
    # test_no_requests_returns_1 的 availability != 1.0 (8项失败).
    try:
        from app.core.metrics import reset_registry

        reset_registry()
    except Exception:
        pass
    yield


SQLALCHEMY_DATABASE_URL = _TEST_DB_URL
# 测试夹具用多个 asyncio.run() 分别建连、清理和关闭；若使用默认连接池，
# 连接会跨事件循环复用，既可能带入前一循环的事务状态，也会在会话结束时
# 遗留 aiosqlite worker。NullPool 让连接在每次 close 后真正释放。
engine = create_async_engine(SQLALCHEMY_DATABASE_URL, future=True, poolclass=NullPool)
# P2-31：与生产引擎（app/core/database.py）同步安装租户隔离执行层闸门。
# 测试引擎不装，「绕过机制即红」的反向闸门就没有被测对象。
from app.core.tenant_guard import install_tenant_guard  # noqa: E402

install_tenant_guard(engine)
SessionFactory = async_sessionmaker(
    bind=engine, expire_on_commit=False, class_=AsyncSession
)
TestingSessionLocal = SessionFactory

CURRENT_USER = {"id": 1, "role": "user", "tenant_id": 1}


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(scope="session", autouse=True)
def setup_schema() -> None:
    async def _setup() -> None:
        async with engine.begin() as conn:
            # checkfirst=True: 避免因残留 test_app.db 中表不存在导致 DROP TABLE 报错
            # (场景: 之前运行的 test_app.db 文件残留但 schema 不完整)
            await conn.run_sync(Base.metadata.drop_all, checkfirst=True)
            await conn.run_sync(Base.metadata.create_all)

    run(_setup())


@pytest_asyncio.fixture
def db_connection() -> AsyncConnection:
    async def _connect() -> AsyncConnection:
        conn = await engine.connect()
        await conn.begin()
        return conn

    conn = run(_connect())
    try:
        yield conn
    finally:

        async def _close() -> None:
            await conn.rollback()
            await conn.close()

        run(_close())


@pytest_asyncio.fixture
def db_session(db_connection: AsyncConnection) -> AsyncSession:
    """每个测试独立的数据库 session.

    将 session.commit 替换为 session.flush, 使 SQL 发送到数据库但不提交外层事务.
    外层事务在 db_connection teardown 时 rollback, 确保数据不跨测试泄漏.
    """
    session = SessionFactory(bind=db_connection)
    # Monkey-patch: commit -> flush, 防止提交外层事务
    session.commit = session.flush  # type: ignore[method-assign]

    # 清理可能被 AsyncSessionLocal 直接提交到 SQLite 文件的残留数据
    # (SQLite 延迟事务在首次读取时才获取快照, 无法隔离其他连接的已提交数据)
    # 清理所有 seed 相关表 (FK 反序), 防止多测试共享同一事务时 UNIQUE 冲突.
    from sqlalchemy import text

    async def _cleanup():
        # FK 反序: 先清依赖表, 再清父表.
        # PB-09 修复: 之前只清理 15 张表, 实际数据库有 39 张表.
        # 缺失表导致跨测试数据污染:
        #   - education_contents 未清 → test_content_service 计数错乱 (11项失败)
        #   - warning_notifications 未清 → test_counselor_service 计数错乱 (5项失败)
        #   - model_feedbacks 未清 → test_admin_service 计数错乱 (2项失败)
        # 此处补充全量表清理 (按 FK 反序), tenants 故意不清 (multi-tenant 测试需要).
        for tbl in [
            # 1. 操作日志/告警归档 (FK -> users)
            "operation_logs",
            "alert_silences",
            "alert_archives",
            # 2. 监控/漂移/金丝雀 (FK -> users, model_registry)
            "monitoring_logs",
            "canary_records",
            "validation_results",
            "drift_alerts",
            # 3. 复核任务 (FK -> users)
            "review_tasks",
            # 4. 危机事件 (FK -> users, risk_assessments)
            "crisis_events",
            # 5. 干预相关 (FK: task_executions -> intervention_tasks -> intervention_plans)
            "task_executions",
            "intervention_tasks",
            "intervention_plans",
            "intervention_templates",
            # 6. 认证 (FK -> users)
            "refresh_token_sessions",
            # 7. 咨询师/咨询预约 (FK -> users, counselor_profiles)
            "client_group_members",
            "client_groups",
            "user_counselor_bindings",
            "consultation_records",
            "consultation_appointments",
            "counselor_profiles",
            # 8. 评估数据 (FK -> users)
            "data_drafts",
            "structured_assessments",
            "text_entries",
            "physiological_records",
            # 9. 风险/告警 (FK -> users)
            "risk_assessments",
            "warning_notifications",
            "warning_thresholds",
            "warning_settings",
            # 10. 教育内容相关 (FK -> users, education_contents)
            "content_view_histories",
            "meditation_logs",
            "user_favorites",
            "education_contents",
            # 11. 模型反馈/注册 (FK -> users)
            "model_feedbacks",
            "model_registry",
            # 12. 系统配置
            "system_configs",
            # 13. 紧急联系人/用户档案 (FK -> users)
            "emergency_contacts",
            "user_profiles",
            # 14. 父表 (最后)
            "user_data_records",  # legacy 表名, 已不存在, try/except 忽略
            "warnings",  # legacy 表名, 已不存在, try/except 忽略
            "users",
            # tenants 故意不清: session-scope seed, multi-tenant 测试依赖 tenant_id=1
        ]:
            try:
                await session.execute(text(f"DELETE FROM {tbl}"))
            except Exception:
                # 表可能不存在 (SQLite schema 差异), 忽略
                pass

    run(_cleanup())
    # flush 让 DELETE 对同一 connection 的其他 session (get_db override) 可见
    run(session.flush())

    try:
        yield session
    finally:
        run(session.close())


@pytest_asyncio.fixture(autouse=True)
def override_db_dependency(db_connection: AsyncConnection, monkeypatch):
    def _make_test_session():
        """创建绑定到测试连接且 commit->flush 的 session."""
        session = SessionFactory(bind=db_connection)
        session.commit = session.flush  # type: ignore[method-assign]
        return session

    async def _override_get_db():
        session = _make_test_session()
        try:
            yield session
        finally:
            await session.close()

    app.dependency_overrides[get_db] = _override_get_db

    # Override AsyncSessionLocal for code that bypasses get_db (e.g., WebSocket endpoint)
    from app.core import database as _db_module
    from app.core import ws as _ws_module

    monkeypatch.setattr(_db_module, "AsyncSessionLocal", _make_test_session)
    monkeypatch.setattr(_ws_module, "AsyncSessionLocal", _make_test_session)

    CURRENT_USER["id"] = 1
    CURRENT_USER["role"] = "user"
    CURRENT_USER["tenant_id"] = 1

    from app.core.rate_limit import limiter

    _original_enabled = getattr(limiter, "_enabled", True)
    limiter.enabled = False
    yield
    limiter.enabled = _original_enabled
    app.dependency_overrides.pop(get_db, None)


@pytest_asyncio.fixture(autouse=True)
def override_user_dependency():
    async def _override_get_current_user(
        request: Request,
        token=Depends(oauth2_scheme),
        db=Depends(get_db),
    ) -> User:
        role = CURRENT_USER["role"]
        user_id = CURRENT_USER["id"]
        tenant_id = CURRENT_USER.get("tenant_id", 1)
        return User(
            id=user_id,
            username=f"{role}_tester",
            email=f"{role}@test.com",
            role=role,
            status="active",
            password_hash="x",
            tenant_id=tenant_id,
        )

    app.dependency_overrides[get_current_user] = _override_get_current_user
    yield
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture(scope="session")
def app_lifespan():
    """会话级 lifespan：ML 模型/事件总线只启动一次。

    背景: 早期 function-scope 每用例进入 lifespan startup，2118+ 用例导致
    Windows 页面文件耗尽（WinError 1455）且 model_engine 重复 preload 会挂起；
    因此 startup/shutdown 必须保持“整个会话一次”。

    该 TestClient 只由本 fixture 独占持有，**不交给用例**，避免任何用例提前
    关闭共享 portal 后把后续用例连带打断（RuntimeError: This portal is not running）。
    """
    with TestClient(app) as session_client:

        async def _wait_model_preload() -> None:
            """等待后台 model_preload 完成，避免首个预测用例撞上加载窗口（503）。

            lifespan 把 model_preload 放进后台任务且 ``started=True`` 先于其完成；
            整套运行中先执行的预测用例可能因此拿到 "模型推理超时/服务不可用" 的
            503。这是时序问题，不是业务失败，这里在会话启动阶段一次性等待预热。
            """
            preload_task = getattr(app.state, "_model_preload_task", None)
            if preload_task is None:
                return
            try:
                await asyncio.wait_for(asyncio.shield(preload_task), timeout=90)
            except Exception:  # noqa: BLE001 - 预热失败不应阻断测试会话，保持原有行为
                return

        async def _warmup_inference() -> None:
            """预热一次文本推理，规避首个用例在覆盖率插桩下超过 5s 推理超时。

            ``ml_inference_timeout`` 默认 5s；整套运行里第一个预测用例（
            test_crisis_audit）会同时承担 jieba/向量器首次初始化的开销，
            开启 coverage 后可能 >5s → 端点返回 503「模型推理超时」。
            这里在会话启动阶段直接调用模型（绕过熔断/超时包装）完成预热。
            """
            from app.core.model_engine import model_engine

            try:
                await model_engine.predict_text("预热文本：最近压力有点大")
            except Exception:  # noqa: BLE001 - 预热失败不影响测试判定
                return

        session_client.portal.call(_wait_model_preload)
        session_client.portal.call(_warmup_inference)
        yield session_client.portal


@pytest.fixture
def client(app_lifespan) -> TestClient:
    """每个用例独立的 TestClient 实例（复用会话级 portal，不重复触发 lifespan）。

    - 每个用例 new 一个 TestClient，headers/cookies/内部状态互不影响；
    - portal 由 ``app_lifespan`` 独占，用例拿到的是借用引用，
      用例结束只 close 自己的 httpx transport，不会关闭共享 portal；
    - lifespan 仍只执行一次，ML 模型不会重复加载。
    """
    test_client = TestClient(app)
    test_client.portal = app_lifespan  # type: ignore[assignment]
    try:
        yield test_client
    finally:
        test_client.close()


@pytest.fixture(autouse=True)
def _bind_module_level_testclients(request):
    """兼容历史模块级 TestClient：绑定到会话级 portal。

    ``tests/api/test_model_predict_v116.py`` 在模块顶层创建了
    ``client = TestClient(app)``，这类 client 没有进入上下文，每个请求都会
    临时 ``start_blocking_portal``；在模型推理路径上关闭临时 portal 时
    可能卡在 ``thread.join()``（Windows 实测整套运行挂起）。
    这里在用例执行前把这类 client.portal 指向会话级 portal，复用统一事件循环。
    """
    orphan_clients = [
        value
        for value in vars(request.module).values()
        if isinstance(value, TestClient) and value.portal is None
    ]
    if not orphan_clients:
        return
    portal = request.getfixturevalue("app_lifespan")
    for orphan in orphan_clients:
        orphan.portal = portal  # type: ignore[assignment]


@pytest.fixture(autouse=True)
def deterministic_alert_dedup(request, monkeypatch, db_connection):
    """让告警发送用例不受"跨批次"去重窗口影响（重跑结果一致）。

    背景:
    - ``try_acquire_lock`` 的 key 在真实 Redis 中保留 5 分钟，同一批次立即重跑
      会命中日志 ``[dedup_lock] held by other instance``，通知被抑制，
      用例表现为 send 调用次数 0（随机失败）。
    - SQL 降级路径的 ``alert_fired`` 行会被持久化到 test_app.db，跨批次重跑
      同样命中 5 分钟窗口。

    处理（仅 tests/api/test_alerts_webhook.py）:
    1) Redis 锁函数替换为"总是获取成功"（Redis 去重语义由单测单独覆盖）；
    2) 清掉测试库中历史 alert_fired/alert_resolved 日志，使 SQL 窗口从零开始。
    不改用例断言，也不触碰业务代码。
    """
    if request.node.path.name != "test_alerts_webhook.py":
        return

    from app.monitoring import dedup_lock

    async def _always_acquired(*_args, **_kwargs) -> bool:
        return True

    async def _noop_release(*_args, **_kwargs) -> bool:
        return True

    monkeypatch.setattr(dedup_lock, "try_acquire_lock", _always_acquired)
    monkeypatch.setattr(dedup_lock, "release_lock", _noop_release)

    from sqlalchemy import text

    async def _purge_alert_logs() -> None:
        await db_connection.execute(
            text(
                "DELETE FROM operation_logs "
                "WHERE action_type IN ('alert_fired', 'alert_resolved')"
            )
        )

    run(_purge_alert_logs())


@pytest.fixture
def memory_blocklist(monkeypatch):
    """让 token 撤销检查走内存后端（单进程部署形态）。

    ROUND_18（审查报告 M2）之后，WebSocket 握手会校验 jti 是否已被撤销。
    测试环境的 ``redis_url`` 指向 localhost，而跑测试时通常没有 Redis 实例，
    于是 ``is_token_revoked`` 抛 ``CacheUnavailableError``、握手按 fail-closed
    关闭 4503 —— 这会把"应当建连成功"的协议用例判红，失败原因却与本用例要
    验证的行为无关。

    本 fixture 只改「缓存后端选型」，不替换 ``is_token_revoked`` 本身；
    fail-closed 语义由
    ``tests/unit/test_websocket_auth.py::test_websocket_fails_closed_when_blocklist_unavailable``
    单独把守。
    """
    from app.core import cache as cache_module

    monkeypatch.setattr(cache_module, "_get_redis_url", lambda: None)


@pytest.fixture
def as_role():
    def _set(role: str, user_id: int = 1, tenant_id: int = 1) -> None:
        CURRENT_USER["role"] = role
        CURRENT_USER["id"] = user_id
        CURRENT_USER["tenant_id"] = tenant_id

    return _set


@pytest_asyncio.fixture
def seeded_user_id(db_session: AsyncSession) -> int:
    async def _seed() -> int:
        # 幂等: 同一事务内多测试共享, 避免重复插入 UNIQUE 冲突
        from sqlalchemy import select

        existing = (
            await db_session.execute(select(User).where(User.id == 1))
        ).scalar_one_or_none()
        if existing is not None:
            return 1

        # 使用正确的密码哈希，使登录测试可用
        test_password_hash = get_password_hash("testpass123")
        # P1-E 修复：User 模型新增 email_hash（nullable=False），需在 fixture 中提供
        from app.core.pii_crypto import compute_blind_index

        db_session.add_all(
            [
                User(
                    id=1,
                    username="seed_user",
                    email="seed@test.com",
                    email_hash=compute_blind_index("seed@test.com", "email"),
                    password_hash=test_password_hash,
                    role="user",
                    status="active",
                ),
                User(
                    id=2,
                    username="counselor",
                    email="c@test.com",
                    email_hash=compute_blind_index("c@test.com", "email"),
                    password_hash=test_password_hash,
                    role="counselor",
                    status="active",
                ),
                User(
                    id=3,
                    username="admin",
                    email="a@test.com",
                    email_hash=compute_blind_index("a@test.com", "email"),
                    password_hash=test_password_hash,
                    role="admin",
                    status="active",
                ),
            ]
        )
        await db_session.commit()
        return 1

    return run(_seed())


@pytest.fixture
def in_memory_token_blocklist(monkeypatch):
    """把 token_blocklist 换成进程内内存实现，取消对 Redis 的硬依赖。

    P0-FIX-2026-10-11: ``auth_service.reset_password`` 现在会校验重置令牌的 jti
    是否已被核销，而 ``is_token_revoked`` / ``revoke_token`` 走 ``app.core.cache``
    的 strict 模式 —— 本机与 CI 若未起 Redis，请求会以「失败关闭」抛
    ``CacheUnavailableError``，把**与令牌无关**的用例（如邮箱大小写兼容、
    邮箱匹配）一起打红。

    本 fixture 只替换撤销状态的存取介质，**语义与真实实现一致**（同样按 jti、
    同样失败时抛 CacheUnavailableError），因此不会掩盖撤销逻辑本身的缺陷；
    需要验证真实 Redis 行为的用例请标记 ``needs_redis``（见 conftest 顶部
    的 fail-fast fixture）。

    注意：这是**非 autouse** fixture —— 不默认作用于全量测试，避免让那些
    真正想验证 blocklist 撤销语义的用例失去真实环境。
    """
    from app.core import token_blocklist as tb

    _store: dict[str, int] = {}

    async def _fake_is_revoked(jti: str) -> bool:
        if not jti:
            return False
        return jti in _store

    async def _fake_revoke(jti: str, ttl: int) -> bool:
        if not jti or ttl <= 0:
            return False
        _store[jti] = ttl
        return True

    monkeypatch.setattr(tb, "is_token_revoked", _fake_is_revoked)
    monkeypatch.setattr(tb, "revoke_token", _fake_revoke)
    # 返回内核销表本身，便于用例直接断言「该 jti 已被写入」
    return _store


@pytest.fixture
def user_token() -> str:
    return "test-token"


@pytest.fixture
def auth_headers(user_token: str) -> dict:
    return {"Authorization": f"Bearer {user_token}"}


@pytest_asyncio.fixture
def seed_risk_and_content(db_session: AsyncSession, seeded_user_id: int) -> None:
    async def _seed() -> None:
        db_session.add(
            RiskAssessment(
                user_id=seeded_user_id,
                risk_score=78,
                risk_level=3,
                structured_score=78,
                models_used=["mock"],
                risk_factors=[{"feature": "stress_level", "importance": 0.8}],
                assessment_type="structured",
            )
        )
        db_session.add_all(
            [
                EducationContent(
                    title="情绪调节训练",
                    content_type="article",
                    category="emotion",
                    content="x",
                    summary="s",
                    status="active",
                ),
                EducationContent(
                    title="睡眠恢复指导",
                    content_type="audio",
                    category="stress",
                    content="x",
                    summary="s",
                    status="active",
                ),
            ]
        )
        await db_session.commit()

    run(_seed())


@pytest_asyncio.fixture
def seed_intervention_for_user(db_session: AsyncSession, seeded_user_id: int) -> int:
    async def _seed() -> int:
        plan = InterventionPlan(
            user_id=seeded_user_id,
            plan_name="测试计划",
            risk_level=3,
            status="active",
            start_date=date.today(),
            end_date=date.today(),
        )
        db_session.add(plan)
        await db_session.flush()
        task = InterventionTask(
            plan_id=plan.id,
            task_name="呼吸训练",
            task_type="meditation",
            description="desc",
            schedule="daily",
            duration_minutes=10,
            sort_order=0,
        )
        db_session.add(task)
        await db_session.flush()
        db_session.add(
            TaskExecution(
                task_id=task.id,
                user_id=seeded_user_id,
                scheduled_date=date.today(),
                status="pending",
            )
        )
        await db_session.commit()
        return task.id

    return run(_seed())


@pytest_asyncio.fixture
def seed_counselor_data(db_session: AsyncSession, seeded_user_id: int) -> None:
    async def _seed() -> None:
        db_session.add(
            UserCounselorBinding(
                user_id=1, counselor_id=2, bind_code="B001", status="active"
            )
        )
        db_session.add(
            RiskAssessment(
                user_id=1,
                risk_score=66,
                risk_level=3,
                structured_score=66,
                models_used=["m"],
                risk_factors=[],
                assessment_type="structured",
            )
        )
        await db_session.flush()
        db_session.add(
            WarningNotification(
                user_id=1,
                counselor_id=2,
                current_level=3,
                previous_level=2,
                trigger_reason="risk up",
            )
        )
        await db_session.commit()

    run(_seed())


@pytest_asyncio.fixture
def seed_admin_data(db_session: AsyncSession, seeded_user_id: int) -> None:
    async def _seed() -> None:
        db_session.add(
            InterventionTemplate(
                template_name="模板A",
                applicable_levels=[2, 3],
                task_list=[{"task_name": "a", "task_type": "meditation"}],
                estimated_weeks=4,
                status="active",
            )
        )
        db_session.add(
            ModelFeedback(
                counselor_id=2, user_id=1, assessment_id=None, agreed=True, reason="ok"
            )
        )
        await db_session.commit()

    run(_seed())
